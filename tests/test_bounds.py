"""A human decision cannot accidentally authorize a change outside a declared scope."""

import json
import tempfile
import unittest
from pathlib import Path

from test_builder import dump, invoke

from docspec import bounds, review


class BoundedReview(unittest.TestCase):
    def test_optional_indent_uses_xml_opening_line_even_for_multiline_anchor(self):
        old = '\ufeff<table xmlns="urn:doc"><tbody>\r\n\t <row>\r\n  <entry>甲</entry>\r\n </row>\r\n</tbody></table>'

        def insert(prefix):
            return old.replace(
                "</tbody>", prefix + "<row>\r\n   <entry>乙</entry>\r\n</row>\r\n</tbody>"
            )

        self.plan(old, insert("  "), "xml", table_row_after=4)
        self.assertEqual(self.export("approve"), insert("  "))
        for prefix in ("", " ", "  ", "         ", " \t"):
            p = self.plan(old, insert(prefix), "xml", table_row_after=4, keep_row_indent=True)
            self.assertIn("缩进", p["changes"][0]["outside"])
            with self.assertRaisesRegex(ValueError, "缩进"):
                self.export("approve")
            self.assertEqual(self.export("reject"), old)
        self.plan(old, insert("\t "), "xml", table_row_after=4, keep_row_indent=True)
        self.assertEqual(self.export("approve"), insert("\t "))

    def test_indentation_only_for_scoped_xml_additions_and_exact_authorization(self):
        s = "<table>\n  <row><entry>A</entry></row>\n</table>"
        for fmt, opts in [("xml", {}), ("xml", dict(insert_after=2)), ("md", dict(table_row_after=2))]:
            with self.assertRaises(ValueError):
                bounds.make(s, fmt, keep_row_indent=True, **opts)
        with self.assertRaises(ValueError):
            bounds.make(s, "xml", table_row_after=2, keep_row_indent=1)
        g = bounds.make(s, "xml", table_row_after=2, keep_row_indent=True)
        self.assertIn("缩进", bounds.describe(g))
        with self.assertRaisesRegex(ValueError, "缩进"):
            bounds.assemble(s, "xml", g, [{"line": 2, "text": " <row><entry>B</entry></row>"}])
        exact = bounds.assemble(s, "xml", g, [{"line": 2, "text": "  <row><entry>B</entry></row>"}])
        self.assertEqual(exact, s.replace("</table>", "  <row><entry>B</entry></row>\n</table>"))
        plan = self.plan(s, exact, "xml", table_row_after=2, keep_row_indent=True)
        self.assertEqual(plan["guard"], g)
        del plan["guard"]["keep_row_indent"]
        dump(self.folder / "changes.json", plan)
        with self.assertRaises(ValueError):
            self.export("approve")

    def test_design_flag_included_in_standalone_build(self):
        work = self.root / "demo"
        invoke("demo", work)
        kit = work / "pack/docspec-writing"
        script = kit / "scripts/docspec.py"
        original = self.root / "before.xml"
        original.write_text("<table>\n <row><entry>A</entry></row>\n</table>", encoding="utf-8")
        out = self.root / "task"
        invoke(
            "design",
            kit,
            "--template",
            "guide",
            "--original",
            original,
            "--facts",
            original,
            "--task",
            "新增归档行",
            "--table-row-after",
            "2",
            "--keep-row-indent",
            "--edits-only",
            "--out",
            out,
            script=script,
        )
        self.assertIn("缩进", out.read_text(encoding="utf-8"))
        info = json.loads((self.root / "task.task.json").read_bytes())
        self.assertTrue(info["guard"]["keep_row_indent"])

    def test_initial_bom_never_changes_markdown_scope_or_export_bytes(self):
        source = "\ufeff| 参数 | 说明 |\r\n| --- | --- |\r\n| A | 旧值 |\r\n"
        newer = source + "| B | 新值 |\r\n"
        self.plan(source, newer, table_row_after=3)
        self.assertEqual(self.export("approve"), newer)
        source = "\ufeff```sh\r\n4GB\r\n```\r\n大小 8GB。\r\n"
        self.plan(source, source.replace("8GB", "9GB"), allow_lines="4")
        self.assertEqual(self.export("approve"), source.replace("8GB", "9GB"))

    def test_partial_move_may_duplicate_an_identifier(self):
        old = '<p>\n<ph id="s">注意</ph>\n请先备份。\n然后关机。\n</p>'
        new = '<p>\n请先备份。\n然后关机。\n<ph id="s">注意</ph>\n</p>'
        self.plan(old, new, "xml")
        with self.assertRaisesRegex(ValueError, "结构"):
            self.export("reject", "approve")
        self.assertEqual(self.export("approve", "approve"), new)

    def test_approval_cannot_merge_a_protected_blank_line_into_crlf(self):
        self.plan("a\n\nb\n", "A\rX\nb\n", allow_lines="1")
        with self.assertRaisesRegex(ValueError, "行"):
            self.export("approve", "reject")
        self.assertEqual(self.export("reject", "reject"), "a\n\nb\n")

    def test_partial_xml_must_not_add_a_structure_nobody_reviewed(self):
        old = "<root>\n<p>A</p>\n固定\nB\n</root>"
        new = "<root>\nA\n固定\n<p>B</p>\n</root>"
        self.plan(old, new, "xml", allow_lines="2,4")
        with self.assertRaisesRegex(ValueError, "结构"):
            self.export("approve", "reject")
        with self.assertRaisesRegex(ValueError, "结构"):
            self.export("reject", "approve")
        self.assertEqual(self.export("approve", "approve"), new)
        self.assertEqual(self.export("reject", "reject"), old)

    def test_extra_xml_content_explains_the_actual_reason(self):
        original = "<table>\n<row><entry>旧</entry></row>\n</table>"
        more = original.replace("</table>", "<row><entry>新</entry></row>\n<p>其他</p>\n</table>")
        p = self.plan(original, more, "xml", table_row_after=2)
        self.assertIn("新增", p["changes"][0]["outside"])
        self.assertNotIn("请指定", p["changes"][0]["outside"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "review"
        self.key = 0

    def plan(self, source, target, fmt="md", **kwargs):
        self.key += 1
        self.before = source
        self.folder = self.root / str(self.key)
        self.guard = bounds.make(source, fmt, **kwargs)
        return review.review(source, target, [], fmt, self.folder, guard=self.guard)

    def export(self, *votes):
        file = self.folder / "decisions.json"
        form = json.loads(file.read_bytes())
        if "manual_checked" in form:
            form["manual_checked"] = True
        form["decisions"] = dict(zip(form["decisions"], votes, strict=True))
        dump(file, form)
        return review.apply(self.before, [], self.folder)

    def test_limited_replace_forbids_nearby_cleanup_even_with_approval(self):
        old = "标题\r\n旧正文\r\n中间\r\n不改它\r\n"
        new = "标题\r\n新正文\r\n中间\r\n润色它\r\n"
        p = self.plan(old, new, allow_lines="2")
        self.assertEqual(len(p["changes"]), 2)
        self.assertIn("超出", (self.folder / "review.html").read_text(encoding="utf8"))
        with self.assertRaisesRegex(ValueError, "范围"):
            self.export("approve", "approve")
        self.assertEqual(self.export("approve", "reject"), old.replace("旧正文", "新正文"))
        self.assertEqual(self.export("reject", "reject"), old)

    def test_adjacent_keeps_allowed_and_disallowed_changes_separate(self):
        plan = self.plan("a\nb\nc\n", "a\nB\nC\n", allow_lines="2")
        self.assertEqual(len(plan["changes"]), 2)
        self.assertEqual(self.export("approve", "reject"), "a\nB\nc\n")
        old = "重复行\n" * 254
        new = "重复行\n" * 100 + "新写行\n" + "重复行\n" * 153
        self.plan(old, new, allow_lines="101")
        self.assertEqual(self.export("approve"), new)

    def test_xml_multiline_insert_anchored_even_for_identical_tags(self):
        old = "<table><tbody>\n<row>\n<entry>A</entry>\n</row>\n<row>\n<entry>C</entry>\n</row>\n</tbody></table>"
        new = old.replace("<entry>C", "<entry>B</entry>\n</row>\n<row>\n<entry>C")
        for key in ("table_row_after", "insert_after"):
            p = self.plan(old, new, "xml", **{key: 4})
            self.assertEqual(p["changes"][0]["start"], 4)
            self.assertEqual(self.export("approve"), new)

    def test_block_example_is_not_a_real_table(self):
        for prefix, suffix, pad in [
            ("```md\n", "```\n", ""),
            ("<!--\n", "-->\n", ""),
            ("\n", "", "    "),
        ]:
            source = prefix + "".join(pad + x + "\n" for x in ("|表|B|", "|---|---|", "|A|B|")) + suffix
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                bounds.make(source, "md", table_row_after=4)

    def test_previous_xml_spanning_rows_do_not_define_a_simple_column_count(self):
        xml = (
            '<table><tbody>\n<tr><td rowspan="2">A</td><td>A1</td></tr>\n'
            "<tr><td>B1</td></tr>\n</tbody></table>"
        )
        for source in [xml, xml.replace(' rowspan="2"', "")]:
            with self.assertRaises(ValueError):
                bounds.make(source, "xml", table_row_after=3)

    def test_do_not_add_comment_boundaries_or_table_escape_into_md(self):
        source = "| 字段 | 值 |\n| --- | --- |\n| 甲 | 乙 |\n"
        for row in ["| 名称 | <!-- 注释 |\n", "| 名称 | `a+b` | c |\n", "| 项 | 值 \\\\| 额外列 |\n"]:
            with self.subTest(row=row):
                self.plan(source, source + row, table_row_after=3)
                with self.assertRaises(ValueError):
                    self.export("approve")

    def test_disallow_invalid_limits(self):
        for x in ["0", "3-1", "4", "-1", "1,,2", "one", "1-3:1", "1-2,0", "1,", "1.1", "1-", ""]:
            with self.subTest(x=x), self.assertRaises(ValueError):
                bounds.make("a\nb\nc\n", "md", allow_lines=x)
        for opt in [
            dict(keep_xml_structure=True),
            dict(insert_after=-1),
            dict(insert_after=2),
            dict(insert_after=1, allow_lines="1"),
            dict(table_row_after=1, insert_after=1),
        ]:
            with self.assertRaises(ValueError):
                bounds.make("one\n", "md", **opt)

    def test_only_in_place_changes_no_injected_newlines(self):
        for text in ["a\nc\n", "a\nnew\nadded\nc\n", "a\nb\nadded\nc\n"]:
            self.plan("a\nb\nc\n", text, allow_lines="2")
            with self.assertRaises(ValueError):
                self.export("approve")
        self.plan("a\nb\nc\n", "x\ny\nz\n", allow_lines="1,2-3")
        self.assertEqual(self.export("approve"), "x\ny\nz\n")

    def test_specific_insertion_point(self):
        old = "甲\n乙\n丙"
        for n, text in [(0, "序\n甲\n乙\n丙"), (1, "甲\n序\n乙\n丙")]:
            self.plan(old, text, insert_after=n)
            self.assertEqual(self.export("approve"), text)
            self.plan(old, text, insert_after=n + 1)
            with self.assertRaises(ValueError):
                self.export("approve")

    def test_single_markdown_row_after_a_table_row(self):
        before = "前言\n\n| 参数 | 解释 |\n| :--- | ---: |\n| A | A1 |\n| C | C1 |\n"
        for row, ok in [
            ("| B | B1 |", True),
            ("| B | 文本\\|值 |", True),
            ("| B | B1 | 缺省 |", False),
            ("B", False),
            ("| B | B1 |\n| D | D1 |", False),
            ("| --- | --- |", False),
        ]:
            after = before.replace("| C | C1 |", row + "\n| C | C1 |")
            with self.subTest(row=row):
                self.plan(before, after, table_row_after=5)
                if ok:
                    self.assertEqual(self.export("approve"), after)
                else:
                    with self.assertRaises(ValueError):
                        self.export("approve")

    def test_xml_row_insertions_under_namespaces(self):
        old = (
            '<table xmlns="urn:doc"><tbody>\n'
            "<row><entry>A</entry><entry>B</entry></row>\n"
            "</tbody></table>"
        )
        for addition, ok in [
            ("<row>\n<entry>C</entry><entry><ph>D</ph></entry>\n</row>", True),
            ("<row><entry>C</entry></row>", False),
            ("<row><entry><entry>C</entry></entry><entry>D</entry></row>", False),
            ("<row><entry>C</entry><entry>D</entry></row><p/>", False),
            ("<row><entry>C</entry><entry>D</entry></row>尾随", False),
            ('<row><entry namest="a">C</entry><entry>D</entry></row>', False),
            ("<other><entry>C</entry><entry>D</entry></other>", False),
        ]:
            candidate = old.replace("</tbody>", addition + "\n</tbody>")
            with self.subTest(addition=addition):
                self.plan(old, candidate, "xml", table_row_after=2)
                if ok:
                    self.assertEqual(self.export("approve"), candidate)
                else:
                    with self.assertRaises(ValueError):
                        self.export("approve")

    def test_keep_xml_structure_rechecks_selected_subset(self):
        old = '<book>\n<p id="a">甲</p>\n<p>旧</p>\n<image href="a.png"/>\n</book>'
        new = old.replace("甲", "乙").replace("a.png", "b.png")
        self.plan(old, new, "xml", keep_xml_structure=True)
        self.assertEqual(self.export("approve", "reject"), old.replace("甲", "乙"))
        with self.assertRaisesRegex(ValueError, "XML"):
            self.export("approve", "approve")
        self.plan(old, old.replace("甲", "<i>乙</i>"), "xml", keep_xml_structure=True)
        with self.assertRaises(ValueError):
            self.export("approve")

    def test_forged_manifest_cannot_expand_existing_limit(self):
        old = "a\nb\nc"
        self.plan(old, "x\nb\nc", allow_lines="2")
        file = self.folder / "changes.json"
        manifest = json.loads(file.read_bytes())
        self.assertEqual(manifest["guard"], self.guard)
        manifest["guard"] = bounds.make(old, "md", allow_lines="1")
        dump(file, manifest)
        with self.assertRaises(ValueError):
            self.export("approve")

    def test_design_links_guard_and_disallows_later_override_portable(self):
        work = self.root / "demo"
        invoke("demo", work)
        kit = work / "pack/docspec-writing"
        script = kit / "scripts/docspec.py"
        orig = self.root / "before.md"
        orig.write_text("甲\n乙\n丙\n", encoding="utf8")
        task = self.root / "task"
        invoke(
            "design",
            kit,
            "--template",
            "guide",
            "--original",
            orig,
            "--facts",
            orig,
            "--task",
            "仅第二行",
            "--allow-lines",
            "2",
            "--out",
            task,
            script=script,
        )
        self.assertIn("改动边界", task.read_text(encoding="utf8"))
        answer = self.root / "answer"
        dump(answer, dict(design="修改", candidate="越界\n乙\n丙\n", pending=[], risks=[]))
        draft = self.root / "draft"
        sidecar = self.root / "task.task.json"
        original = sidecar.read_bytes()
        altered = json.loads(original)
        for g in (None, {"allow_lines": "1"}):
            dump(sidecar, dict(altered, guard=g))
            invoke("unpack", answer, draft, "--prompt", task, script=script, success=False)
            self.assertFalse(draft.exists())
        sidecar.write_bytes(original)
        invoke("unpack", answer, draft, "--prompt", task, script=script)
        cand = draft / "candidate.md"
        invoke(
            "review",
            kit,
            orig,
            cand,
            self.folder,
            "--template",
            "guide",
            "--allow-lines",
            "1",
            script=script,
            success=False,
        )
        invoke("review", kit, orig, cand, self.folder, "--template", "guide", script=script)
        form = json.loads((self.folder / "decisions.json").read_bytes())
        form["decisions"] = dict.fromkeys(form["decisions"], "approve")
        dump(self.folder / "decisions.json", form)
        invoke(
            "apply",
            kit,
            orig,
            self.folder,
            self.root / "out",
            "--template",
            "guide",
            script=script,
            success=False,
        )
        self.assertFalse((self.root / "out").exists())
