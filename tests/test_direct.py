"""A minimal route with no extraction or silent fallback from a compiled project."""

import json
import tempfile
import unittest
from pathlib import Path

from test_builder import dump, invoke


def load(p):
    return json.loads(p.read_bytes())


class Direct(unittest.TestCase):
    def test_direct_explains_no_automatic_coverage_or_facts_copy(self):
        self.review()
        page = (self.rev / "review.html").read_text(encoding="utf8")
        self.assertIn("原文模式", page.split("<section>")[0])
        self.assertIn("未启用自动风格检查", page)
        self.assertNotIn("程序未检出新增问题", page)
        self.assertIn("只写第一行", page)
        self.assertIn("依据文件", page)
        self.assertNotIn("产品要求", page)
        r = json.loads(invoke("check", self.q, self.orig))
        self.assertCountEqual(r["manual_sources"].values(), ["standards/a.md", "standards/b.xml"])
        self.assertIn("standards/a.md", invoke("check", self.q, self.orig, "--brief"))

    def test_quick_recognizes_current_directory_and_original_xml(self):
        import os

        from docspec import pipeline

        cwd = Path.cwd()
        try:
            os.chdir(self.q)
            self.assertEqual(pipeline.load_pack(Path("."))["mode"], "originals")
        finally:
            os.chdir(cwd)
        orig = self.base / "x.xml"
        orig.write_text("<p>旧</p>", encoding="utf8")
        bad = self.base / "copy.txt"
        bad.write_text("<p>新", encoding="utf8")
        r = json.loads(invoke("check", self.q, bad, "--original", orig, success=False))
        self.assertEqual(r["new"][0]["id"], "XML_PARSE")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.w = self.base / "资料"
        self.q = self.w / "quick"
        invoke("init", self.w)
        self.s = self.w / "input/standards/a.md"
        self.s.write_text("正式规则原文有空格。", encoding="utf-8")
        (self.w / "input/standards/b.xml").write_text("<d>另有一条</d>", encoding="utf-8")
        self.t = self.w / "input/templates/用户指南.md"
        self.t.write_text("# 本篇范文", encoding="utf-8")
        (self.w / "input/templates/其他.md").write_text("# 其他范文不应出现在任务中", encoding="utf-8")
        self.orig = self.base / "原稿.md"
        self.orig.write_bytes("第一行\n第二行\n".encode())
        self.facts = self.base / "依据"
        self.facts.write_bytes("产品要求".encode())
        self.task = self.base / "task.txt"
        self.rev = self.base / "r"

    def design(self, *extra, success=True):
        return invoke(
            "design",
            self.q,
            "--template",
            "用户指南",
            "--original",
            self.orig,
            "--facts",
            self.facts,
            "--task",
            "只写第一行",
            "--out",
            self.task,
            "--allow-lines",
            "1",
            *extra,
            success=success,
        )

    def review(self):
        self.design()
        dump(
            self.base / "answer",
            dict(design="沿用两列", candidate="第一处\n第二处\n", risks=[], pending=[]),
        )
        d = self.base / "draft"
        invoke("unpack", self.base / "answer", d, "--prompt", self.task)
        invoke("review", self.q, self.orig, d / "candidate.md", self.rev, "--template", "用户指南")

    def test_raw_once_one_template_two_standards_and_no_copy(self):
        self.assertIn("原文模式", self.design())
        body = self.task.read_text(encoding="utf8")
        for text in ["正式规则原文有空格。", "另有一条", "# 本篇范文", "产品要求"]:
            self.assertEqual(body.count(text), 1)
        self.assertNotIn("其他范文", body)
        self.assertIn("偏好", body)
        self.assertIn("核对", body)
        self.assertTrue((self.q / "SKILL.md").is_file())
        for p in self.q.rglob("*"):
            if p.is_file():
                self.assertNotIn("正式规则原文", p.read_text(encoding="utf8"))
                self.assertNotIn("本篇范文", p.read_text(encoding="utf8"))
        self.assertFalse((self.w / "pack").exists())
        self.assertFalse((self.w / "extract").exists())
        self.assertIn("用户指南", invoke("list", self.q))
        self.assertIn(
            "原文模式", load_text(invoke("check", self.q, self.orig, "--template", "用户指南"))
        )
        invoke("list", self.w, success=False)

    def test_writing_cannot_overwrite_raw_source_or_silently_truncate(self):
        self.design("--max-chars", "5", success=False)
        self.assertFalse(self.task.exists())
        self.assertFalse(Path(str(self.task) + ".task.json").exists())
        invoke(
            "check",
            self.q,
            self.orig,
            "--template",
            "用户指南",
            "--out",
            self.w / "input/standards/other.json",
            success=False,
        )
        self.assertFalse((self.w / "input/standards/other.json").exists())
        self.design()

    def test_update_or_missing_approval_prevents_export(self):
        self.review()
        p = self.rev / "decisions.json"
        x = load(p)
        self.assertFalse(x["manual_checked"])
        plan = load(self.rev / "changes.json")
        self.assertEqual(len(plan["changes"]), 2)
        self.assertTrue(plan["changes"][1]["outside"])
        self.assertIn("原文模式", (self.rev / "review.html").read_text(encoding="utf8"))
        self.assertIn("standards/b.xml", str(plan["manual"]))
        for c in plan["changes"]:
            x["decisions"][c["id"]] = "approve"
        cmd = ("apply", self.q, self.orig, self.rev, self.base / "copy.md", "--template", "用户指南")
        dump(p, x)
        invoke(*cmd, success=False)
        x["manual_checked"] = True
        dump(p, x)
        invoke(*cmd, success=False)
        x["decisions"][plan["changes"][1]["id"]] = "reject"
        dump(p, x)
        for path in [self.t, self.s, self.facts, self.orig]:
            old = path.read_bytes()
            path.write_bytes(old + b"x")
            invoke(*cmd, success=False)
            path.write_bytes(old)
        self.assertFalse((self.base / "copy.md").exists())
        invoke(*cmd)
        self.assertEqual((self.base / "copy.md").read_bytes(), "第一处\n第二行\n".encode())

    def test_quick_marker_never_overrides_regular_packages(self):
        invoke("quick", self.w, success=False)
        invoke("list", self.w, success=False)
        if self.q.exists():
            (self.q / "mode.json").write_text('{"mode":"invalid"}', encoding="utf8")
        self.design(success=False)
        self.assertFalse(self.task.exists())

    def test_baseline_selected_is_the_actual_quick_material(self):
        demo = self.base / "demo"
        invoke("demo", demo)
        out = self.base / "trial"
        invoke("bench-prepare", demo, demo / "cases", out, "--baseline", "selected")
        plan = load(out / "plan.json")
        self.assertEqual(plan["baseline"], "selected")
        target = next(
            (out / "prompts" / (rid + ".txt"))
            for rid, r in plan["runs"].items()
            if r["arm"] == "A" and r["case"] == "add-row"
        )
        body = target.read_text(encoding="utf8")
        self.assertIn("归档周期", body)
        self.assertNotIn("清理临时目录的实践", body)
        self.assertIn("半角空格", body)
        self.assertIn(
            "清理临时目录的实践",
            "".join(f.read_text(encoding="utf8") for f in (demo / "lab/prompts").glob("*.txt")),
        )
        invoke("bench-prepare", demo, demo / "cases", out, "--baseline", "bad", success=False)


def load_text(s):
    return json.loads(s)["coverage_warning"]
