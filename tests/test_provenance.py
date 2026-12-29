"""Cross-stage regression cases. All approvals here are synthetic test fixtures."""

import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path


class LinkedReview(unittest.TestCase):
    def test_wrong_source_before_unpack_must_not_match_prompt(self):
        from docspec.common import digest

        data = json.loads(self.task.read_bytes())
        self.facts.write_bytes(b"changed")
        data["facts_sha256"] = digest(self.facts.read_bytes())
        self.task.write_text(json.dumps(data), encoding="utf8")
        self.unpack(code=2)
        self.assertFalse(self.draft.exists())

    def test_design_visible_and_inert_in_signed_review(self):
        data = json.loads(self.answer.read_bytes())
        data["design"] = (
            "沿用两列，备选三列。\\n</pre><script>document.body.replaceChildren()</script>".replace(
                "\\n", "\n"
            )
        )
        data["risks"] = ["需确认跨区是否收费"]
        self.answer.write_text(json.dumps(data), encoding="utf8")
        self.unpack()
        self.review()
        html = (self.folder / "review.html").read_text(encoding="utf8")
        self.assertIn("沿用两列，备选三列", html)
        self.assertIn("需确认跨区是否收费", html)
        self.assertNotIn("<script>document.body", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("设计说明", html)
        self.approve()
        (self.folder / "review.html").write_text(html.replace("备选三列", "改用三列"), encoding="utf8")
        self.apply(code=2)

    def invoke(self, *argv, code=0):
        from docspec.cli import main

        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            result = main(list(map(str, argv)))
            self.assertEqual(result, code, (argv, out.getvalue(), err.getvalue()))
        return out.getvalue()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.work = self.base / "演示"
        self.invoke("demo", self.work)
        self.orig = self.work / "cases/add-row/original.md"
        self.facts = self.work / "cases/add-row/facts.md"
        self.sample = self.work / "sample/candidate.md"
        self.prompt = self.base / "任务.txt"
        self.task = self.base / "任务.txt.task.json"
        self.answer = self.base / "答复.json"
        self.draft = self.base / "设计稿"
        self.candidate = self.draft / "candidate.md"
        self.folder = self.base / "评审"
        self.output = self.base / "通过.md"
        self.invoke(
            "design",
            self.work,
            "--original",
            self.orig,
            "--template",
            "guide",
            "--task",
            "增补上限",
            "--facts",
            self.facts,
            "--out",
            self.prompt,
        )
        self.write_answer([])

    def write_answer(self, pending):
        data = dict(
            design="变更说明",
            pending=pending,
            risks=[],
            candidate=self.sample.read_text(encoding="utf-8"),
        )
        self.answer.write_text(json.dumps(data), encoding="utf-8")

    def unpack(self, code=0):
        self.invoke("unpack", self.answer, self.draft, "--prompt", self.prompt, code=code)

    def review(self, candidate=None, template="guide", code=0):
        self.invoke(
            "review",
            self.work,
            self.orig,
            candidate or self.candidate,
            self.folder,
            "--template",
            template,
            code=code,
        )
        self.assertEqual(self.folder.exists(), code == 0)

    def approve(self):
        path = self.folder / "decisions.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["decisions"] = dict.fromkeys(data["decisions"], "approve")
        data["manual_checked"] = True
        path.write_text(json.dumps(data), encoding="utf-8")

    def apply(self, work=None, code=0):
        self.invoke(
            "apply",
            work or self.work,
            self.orig,
            self.folder,
            self.output,
            "--template",
            "guide",
            code=code,
        )
        self.assertEqual(self.output.exists(), code == 0)

    def test_pending_blocks_even_renamed_draft(self):
        self.write_answer(["未明确默认值"])
        self.invoke("unpack", self.answer, self.draft)
        incomplete = self.draft / "incomplete.txt"
        self.review(incomplete, code=2)
        incomplete.rename(self.candidate)
        self.review(code=2)

    def test_cross_pack_replay_rejected_even_with_identical_rules(self):
        self.review(self.sample)
        self.approve()
        other = self.base / "新版"
        self.invoke("init", other)
        shutil.copytree(self.work / "input", other / "input", dirs_exist_ok=True)
        with (other / "input/templates/guide.md").open("a", encoding="utf-8") as f:
            f.write("\n新增栏目\n")
        self.invoke("prepare", other)
        shutil.copytree(
            self.work / "extract/responses", other / "extract/responses", dirs_exist_ok=True
        )
        self.invoke("collect", other)
        token = self.invoke("inspect", other).split()[-1]
        self.invoke("build", other, "--approve", token)
        self.apply(other, code=2)
        self.apply()
        self.assertEqual(self.output.read_bytes(), self.sample.read_bytes())

    def test_new_xml_cannot_be_reviewed_as_text_by_accident(self):
        original = self.base / "empty.txt"
        original.write_bytes(b"")
        self.orig = original
        xml = self.base / "broken.xml"
        xml.write_bytes(b"<p>broken")
        self.review(xml, code=2)

    def test_wrong_format_or_modified_prompt_leaves_no_draft(self):
        self.invoke(
            "unpack", self.answer, self.draft, "--prompt", self.prompt, "--format", "xml", code=2
        )
        self.assertFalse(self.draft.exists())
        self.prompt.write_bytes(b"changed")
        self.unpack(code=2)
        self.assertFalse(self.draft.exists())

    def test_unlinked_draft_still_checks_design_and_candidate(self):
        self.invoke("unpack", self.answer, self.draft)
        (self.draft / "design.md").write_bytes(b"changed")
        self.review(code=2)

    def test_check_before_review_then_before_export(self):
        self.unpack()
        self.review(template="practice", code=2)
        for f in (
            self.orig,
            self.facts,
            self.prompt,
            self.task,
            self.draft / "design.md",
            self.draft / "draft.json",
            self.candidate,
        ):
            with self.subTest(stage="review", path=f):
                data = f.read_bytes()
                f.write_bytes(data + b"changed")
                self.review(code=2)
                f.write_bytes(data)
        self.review()
        self.approve()
        for f in (
            self.orig,
            self.facts,
            self.prompt,
            self.task,
            self.draft / "design.md",
            self.draft / "draft.json",
            self.candidate,
        ):
            with self.subTest(stage="apply", path=f):
                data = f.read_bytes()
                f.unlink()
                self.apply(code=2)
                f.write_bytes(data)
        self.apply(self.work / "pack/docspec-writing")
        self.assertEqual(self.output.read_bytes(), self.sample.read_bytes())
        for f in (self.task, self.draft / "draft.json", self.folder / "changes.json"):
            self.assertNotIn(str(self.base), f.read_text(encoding="utf-8"))
