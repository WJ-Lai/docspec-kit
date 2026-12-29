"""Never ask the writer to retype protected lines when an exact edit boundary is known."""

import json
import tempfile
import unittest
from pathlib import Path

from test_builder import dump, invoke

from docspec import bounds


def entry(line, text):
    return dict(line=line, text=text)


class LocalAssembly(unittest.TestCase):
    def test_bom_by_itself_is_not_a_document(self):
        with self.assertRaises(ValueError):
            self.run_edits("\ufeff", [entry(1, "新")], allow_lines="1")

    def test_unicode_separators_do_not_renumber_physical_lines(self):
        from docspec import review

        for delimiter in ("\u2028", "\u2029", "\x85"):
            with self.subTest(delimiter=delimiter), tempfile.TemporaryDirectory() as temp:
                source = f"<topic><p>甲{delimiter}受保护</p>\n<p>可改</p>\r\n</topic>"
                guard = bounds.make(source, "xml", allow_lines="2", keep_xml_structure=True)
                wanted = source.replace("可改", "新")
                self.assertEqual(bounds.assemble(source, "xml", guard, [entry(2, "<p>新</p>")]), wanted)
                with self.assertRaises(ValueError):
                    bounds.assemble(source, "xml", guard, [entry(2, "改写</p>")])
                path = Path(temp)
                invalid = review.review(
                    source, source.replace("受保护", "改写"), [], "xml", path / "bad", guard=guard
                )
                self.assertTrue(invalid["changes"][0].get("outside"))
                plan = review.review(source, wanted, [], "xml", path / "good", guard=guard)
                self.assertEqual(plan["changes"][0]["start"], 1)
                form = json.loads((path / "good/decisions.json").read_bytes())
                form["decisions"] = {k: "approve" for k in form["decisions"]}
                dump(path / "good/decisions.json", form)
                self.assertEqual(review.apply(source, [], path / "good"), wanted)

    def run_edits(self, source, edits, fmt="md", **kw):
        return bounds.assemble(source, fmt, bounds.make(source, fmt, **kw), edits)

    def test_mixed_terminators_repeated_text_bom_and_last_line(self):
        src = "\ufeff旧\r\n旧\n旧\r末"
        self.assertEqual(
            self.run_edits(src, [entry(4, "尾"), entry(1, "新")], allow_lines="1,4"),
            "\ufeff新\r\n旧\n旧\r尾",
        )
        self.assertEqual(self.run_edits(src, [], allow_lines="2"), src)
        self.assertEqual(
            self.run_edits("一\r\n二", [entry(0, "文首")], insert_after=0), "文首\r\n一\r\n二"
        )
        self.assertEqual(
            self.run_edits(src, [entry(3, "新增"), entry(3, "")], insert_after=3),
            "\ufeff旧\r\n旧\n旧\r新增\r\r末",
        )

    def test_edits_cannot_inject_more_lines_or_change_the_contract(self):
        for change in [
            None,
            {},
            [True],
            [entry(1.0, "x")],
            [entry(True, "x")],
            [entry(2, "x")],
            [entry(1, "a"), entry(1, "b")],
            [dict(line=1, text="x", file="/other")],
            [entry(1, None)],
            [entry(1, "")],
            *[[entry(1, "x" + c + "y")] for c in "\n\r\0\v\f\x1c\x85\u2028\u2029\ufeff"],
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.run_edits("一", change, allow_lines="1")
        for spec in [{}, {"insert_after": 1}, {"allow_lines": "1"}]:
            with self.assertRaises(ValueError):
                self.run_edits("一\n二\n", [entry(2, "x")], **spec)
        with self.assertRaises(ValueError):
            self.run_edits("\ufeff一\n", [entry(0, "文首")], insert_after=0)

    def test_wrong_position_row_structure_and_code(self):
        base = "| 名 | 值 |\n|---|---|\n| h | d |\n\n题注\n"
        for edits in [
            [entry(2, "| x | q |")],
            [entry(3, "| x |")],
            [entry(3, "| x | q | z |")],
            [entry(3, "| a | b |")] * 2,
            [entry(3, "| --- | --- |")],
        ]:
            with self.assertRaises(ValueError):
                self.run_edits(base, edits, table_row_after=3)
        self.assertEqual(
            self.run_edits(base, [entry(3, "| x | q |")], table_row_after=3),
            base.replace("\n\n", "\n| x | q |\n\n"),
        )
        xml = "<table>\n<row><entry>a</entry></row>\n</table>"
        for row in [
            "<row/>",
            "<p>q</p>",
            "<row><entry>1</entry><entry>2</entry></row>",
            "<row><entry>1</entry></row><!--extra-->",
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.run_edits(xml, [entry(2, row)], "xml", table_row_after=2)
        with self.assertRaises(ValueError):
            self.run_edits(
                '<p id="q">旧</p>',
                [entry(1, '<p id="x">新</p>')],
                "xml",
                allow_lines="1",
                keep_xml_structure=True,
            )


class LineWorkflow(unittest.TestCase):
    def test_start_anchor_in_prompt(self):
        self.design("--insert-after", "0")
        self.assertIn("line 填 0", self.p.read_text(encoding="utf8"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.w = self.d / "工作区"
        invoke("init", self.w)
        (self.w / "input/standards/规则.md").write_text("沿用格式。", encoding="utf8")
        (self.w / "input/templates/guide.xml").write_text("<p>介绍</p>", encoding="utf8")
        self.q = self.w / "quick"
        self.src = self.d / "old.xml"
        self.before = "<topic>\r\n<p>开</p>\n<p>保持</p>\r\n<p>合</p>\r\n</topic>"
        self.src.write_bytes(self.before.encode())
        self.facts = self.d / "facts"
        self.facts.write_text("两个调整", encoding="utf8")
        self.p = self.d / "task.txt"
        self.a = self.d / "response.json"
        self.draft = self.d / "d"
        self.body = self.draft / "candidate.xml"
        self.rev = self.d / "r"
        self.answer = dict(
            design="更换两行。",
            pending=[],
            risks=[],
            edits=[entry(2, "<p>开始</p>"), entry(4, "<p>结束</p>")],
        )

    def design(self, *opts, success=True):
        invoke(
            "design",
            self.q,
            "--original",
            self.src,
            "--facts",
            self.facts,
            "--task",
            "替换两行",
            "--template",
            "guide",
            "--out",
            self.p,
            "--edits-only",
            *opts,
            success=success,
        )

    def unpack(self, answer, success=True, prompt=True):
        dump(self.a, answer)
        args = ["--prompt", self.p] if prompt else []
        invoke("unpack", self.a, self.draft, "--format", "xml", *args, success=success)

    def test_partial_approval_replays_real_bytes(self):
        self.design("--allow-lines", "2,4", "--keep-xml-structure")
        text = self.p.read_text(encoding="utf8")
        self.assertIn('"edits"', text)
        self.assertNotIn("candidate", text)
        self.unpack(self.answer)
        self.assertEqual(
            self.body.read_bytes(), self.before.replace("开", "开始").replace("合", "结束").encode()
        )
        invoke("review", self.q, self.src, self.body, self.rev, "--template", "guide")
        self.assertIn("本地重建", (self.rev / "review.html").read_text(encoding="utf8"))
        form = json.loads((self.rev / "decisions.json").read_bytes())
        self.assertEqual(len(form["decisions"]), 2)
        form["decisions"] = dict(zip(form["decisions"], ["reject", "approve"], strict=True))
        form["manual_checked"] = True
        dump(self.rev / "decisions.json", form)
        out = self.d / "copy.xml"
        invoke("apply", self.q, self.src, self.rev, out, "--template", "guide")
        self.assertEqual(out.read_bytes(), self.before.replace("合", "结束").encode())
        self.assertEqual(self.src.read_bytes(), self.before.encode())

    def test_missing_bounds_empty_source_or_mode_switch_do_not_make_a_draft(self):
        self.design(success=False)
        self.design("--keep-xml-structure", success=False)
        self.src.write_bytes(b"")
        self.design("--insert-after", "0", success=False)
        self.src.write_bytes(self.before.encode())
        self.design("--allow-lines", "2,4")
        self.unpack(self.answer, prompt=False, success=False)
        self.unpack(dict(design="变更", candidate=self.before, pending=[], risks=[]), success=False)
        self.unpack(dict(self.answer, edits=[entry(3, "<p>越界</p>")]), success=False)
        self.unpack(dict(self.answer, edits=[entry(2, "<p>")]), success=False)
        self.src.write_bytes(self.before.encode() + b"\n")
        self.unpack(self.answer, success=False)
        self.assertFalse(self.draft.exists())

    def test_pending_or_zero_edits(self):
        self.design("--allow-lines", "2")
        self.unpack(dict(self.answer, edits=[], pending=["缺事实"]))
        self.assertTrue((self.draft / "incomplete.txt").exists())
        self.assertFalse(self.body.exists())
        self.draft = self.d / "d2"
        self.unpack(dict(self.answer, edits=[]))
        self.assertEqual((self.draft / "candidate.xml").read_bytes(), self.src.read_bytes())
