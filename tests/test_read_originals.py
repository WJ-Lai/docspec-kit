"""The optional input choice must never select a different approval system."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from test_builder import dump, invoke

from docspec import review


def data(path):
    return json.loads(path.read_bytes())


class ReadOriginals(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.w = self.d / "审核 范例"
        self.direct = self.w / "quick"
        self.pack = self.w / "pack/docspec-writing"
        invoke("demo", self.w)
        self.orig = self.d / "original.md"
        self.orig.write_text("保留\n", encoding="utf8")
        self.facts = self.d / "facts.md"
        self.facts.write_text("容量 8GB", encoding="utf8")
        self.prompt = self.d / "任务"
        self.out = self.d / "提案"
        self.review = self.d / "评审"

    def design(self, work, *extra, success=True):
        return invoke(
            "design",
            work,
            "--template",
            "guide",
            "--task",
            "增加容量",
            "--original",
            self.orig,
            "--facts",
            self.facts,
            "--insert-after",
            "1",
            "--out",
            self.prompt,
            *extra,
            success=success,
        )

    def generate(self, after):
        msg = self.design(self.w, "--read-originals")
        self.assertIn("原文起草", msg)
        self.assertIn("提炼", msg)
        payload = self.prompt.read_text(encoding="utf8")
        self.assertIn("原文起草", payload)
        self.assertIn("配置参数须写清", payload)
        self.assertNotIn("人工判断列", payload)
        self.assertNotIn(str(self.d), payload)
        self.assertNotIn("未启用自动风格检查", payload)
        self.assertNotIn("不做自动风格检查", payload)
        self.assertNotIn(str(self.d), str(data(self.d / "任务.task.json")))
        dump(
            self.d / "a.json",
            dict(design="新增一个容量", pending=[], risks=[], candidate="保留\n" + after),
        )
        invoke("unpack", self.d / "a.json", self.out, "--prompt", self.prompt)
        args = (self.orig, self.out / "candidate.md", self.review, "--template", "guide")
        invoke("review", self.direct, *args, success=False)
        invoke("review", self.w, *args)
        page = (self.review / "review.html").read_text(encoding="utf8")
        self.assertIn("原文起草", page)
        self.assertIn("核准包", page)
        form = data(self.review / "decisions.json")
        form["decisions"] = {k: "approve" for k in form["decisions"]}
        if "manual_checked" in form:
            form["manual_checked"] = True
        dump(self.review / "decisions.json", form)

    def apply(self, work, success=False):
        invoke(
            "apply",
            work,
            self.orig,
            self.review,
            self.d / "final.md",
            "--template",
            "guide",
            success=success,
        )

    def test_raw_content_does_not_cancel_an_approved_error(self):
        self.generate("容量 8GB。\n")
        plan = data(self.review / "changes.json")
        self.assertIn("error", [e["severity"] for e in plan["issues"]["new"]])
        self.apply(self.direct)
        self.apply(self.w)
        self.assertFalse((self.d / "final.md").exists())

    def test_missing_source_reference_cannot_switch_material_type(self):
        self.design(self.w, "--read-originals", "--edits-only")
        marker = self.d / "任务.task.json"
        task = data(marker)
        del task["source_work"]
        dump(marker, task)
        dump(self.d / "a.json", dict(design="不改", edits=[], risks=[], pending=[]))
        invoke("unpack", self.d / "a.json", self.out, "--prompt", self.prompt, success=False)
        self.assertFalse(self.out.exists())

    def test_reference_data_stays_bound_even_with_an_identical_portable_copy(self):
        self.generate("容量 8 GB。\n")
        portable = self.d / "copy"
        shutil.copytree(self.pack, portable)
        policy = next((self.w / "input/standards").glob("**/*.md"))
        text = policy.read_bytes()
        policy.write_bytes(text + b"_")
        self.apply(portable)
        self.apply(self.w)
        policy.write_bytes(text)
        self.apply(self.w, success=True)
        self.assertEqual((self.d / "final.md").read_bytes(), "保留\n容量 8 GB。\n".encode())

    def test_no_implicit_raw_input_or_inheritance_from_parent(self):
        for location in (self.direct, self.pack):
            self.design(location, "--read-originals", success=False)
        self.design(self.w, "--read-originals", "--max-chars", "80", success=False)
        self.assertFalse(self.prompt.exists())
        self.assertFalse((self.d / "任务.task.json").exists())
        message = self.design(self.w)
        self.assertIn("人工判断列", self.prompt.read_text(encoding="utf8"))
        self.assertIn("--read-originals", message)
        self.assertNotIn("source_work", data(self.d / "任务.task.json"))


class ManualDisplay(unittest.TestCase):
    def test_exact_quotes_survive_same_line_grouping(self):
        rules = [
            dict(
                id=f"R{i}",
                text=f"核对 {i}",
                severity="error",
                check={"kind": "manual"},
                source={"file": "a", "line": 5},
                quote=f"第{i}条原文 <p>。",
            )
            for i in range(2)
        ]
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "r"
            review.review("旧", "新", rules, "md", folder)
            for i in range(2):
                self.assertIn(
                    f"第{i}条原文 &lt;p&gt;。", (folder / "review.html").read_text(encoding="utf8")
                )
                self.assertIn(f"第{i}条原文 <p>。", (folder / "review.md").read_text(encoding="utf8"))

    def test_group_on_exact_source_location_only_and_keep_all_obligations(self):
        rules = []
        for i, (file, line) in enumerate(
            [("a<.md", 2), ("b.md", 2), ("a<.md", 2), ("a<.md", 3), ("", None)]
        ):
            row = dict(
                id=f"R{i}",
                templates=["*"],
                text=f"条款 {i}",
                check={"kind": "manual"},
                scope="段落",
                exceptions=f"例外-{i}",
                severity="error",
            )
            if file:
                row["source"] = dict(file=file, line=line)
            rules.append(row)
        with tempfile.TemporaryDirectory() as temp:
            rev = Path(temp) / "R"
            plan = review.review("<p>旧</p>", "<p><b>新</b></p>", rules, "xml", rev)
            page = (rev / "review.html").read_text(encoding="utf8")
            self.assertIn("3 个来源位置", page)
            self.assertIn("a&lt;.md L2", page)
            self.assertNotIn("a<.md", page)
            for i in range(5):
                self.assertIn(f"例外-{i}", page)
            self.assertIn("XML 层级", page)
            self.assertEqual(len(plan["manual"]), 6)
            self.assertIs(data(rev / "decisions.json")["manual_checked"], False)
