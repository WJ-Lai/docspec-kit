"""Public contracts: a tiny real project, no model or network."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / "docspec.py"


def invoke(*args, script=CLI, success=True, env=None):
    p = subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        cwd=script.parent,
        text=True,
        capture_output=True,
        env=env,
        timeout=18,
    )
    if success and p.returncode:
        raise AssertionError((p.stdout, p.stderr))
    if not success:
        assert p.returncode != 0 and "Traceback" not in p.stderr, p.stderr
    return p.stdout


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


RULE = {
    "text": "数字和 GB 间用一个空格",
    "quote": "数字和 GB 间用一个空格",
    "severity": "error",
    "scope": "说明列和正文",
    "exceptions": "代码及命令",
    "check": {"kind": "unit_space", "units": ["GB"], "space": True},
}
TEMPLATE = {
    "purpose": "说明操作",
    "sections": ["前提", "步骤"],
    "advice": ["按需写效果"],
    "quote": "安装演示",
}


class Builder(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.work = self.base / "内网 材料"
        invoke("init", self.work)
        self.source = self.work / "input/standards/写作.md"
        self.example = self.work / "input/templates/指南.md"
        self.source.write_text(
            "# 容量要求\n数字和 GB 间用一个空格，代码及命令除外。\n", encoding="utf8"
        )
        self.example.write_text("# 安装演示\n## 前提\n## 步骤\n范文原始机密记号12345", encoding="utf8")

    def start(self, n=1):
        for i in range(1, n):
            (self.example.parent / f"t{i}.md").write_text("# 安装演示\n步骤", encoding="utf8")
        invoke("prepare", self.work)
        self.jobs = json.loads((self.work / "extract/manifest.json").read_text(encoding="utf8"))["jobs"]
        self.assertEqual(len(self.jobs), n + 1)
        self.answers = {}
        for j in self.jobs:
            prompt = self.work / "extract/prompts" / (j["id"] + ".txt")
            text = prompt.read_text(encoding="utf8")
            self.assertIn("JSON", text)
            self.assertNotIn(str(self.base), text)
            kind = j["kind"]
            self.answers[kind] = self.work / "extract/responses" / (j["id"] + ".json")
            dump(self.answers[kind], {"rules": [RULE]} if kind == "standard" else TEMPLATE)

    def collect(self):
        invoke("collect", self.work)
        return invoke("inspect", self.work).strip().split()[-1]

    def complete(self, n=1):
        self.start(n)
        invoke("build", self.work, "--approve", self.collect())
        return self.work / "pack/docspec-writing"

    def test_multi_template_portable_no_raw(self):
        skill = self.complete(24)
        self.assertTrue((skill / "SKILL.md").exists())
        for ref in ("review.md", "checks.md", "trial.md"):
            for source, base in (
                (REPO / "skills" / "docspec-writing", REPO / "docs"),
                (skill, skill / "references"),
            ):
                body = (source / "SKILL.md").read_text(encoding="utf8")
                links = re.findall(r"\]\(([^)]+)\)", body)
                self.assertIn((base / ref).resolve(), [(source / link).resolve() for link in links])
            self.assertEqual(
                (skill / "references" / ref).read_text(encoding="utf-8"),
                (REPO / "docs" / ref).read_text(encoding="utf-8"),
            )
        self.assertEqual((skill / "LICENSE").read_bytes(), (REPO / "LICENSE").read_bytes())
        compiled = json.loads((skill / "compiled.json").read_text(encoding="utf8"))
        self.assertEqual(len(compiled["templates"]), 24)
        self.assertEqual(len(compiled["rules"]), 1)
        self.assertNotIn("范文原始机密记号12345", json.dumps(compiled, ensure_ascii=False))
        self.assertIn("写作.md", str(compiled["rules"]))
        portable = self.base / "standalone"
        skill.rename(portable)
        self.example.unlink()
        p = self.base / "prompt.txt"
        invoke(
            "design",
            portable,
            "--template",
            "指南",
            "--original",
            self.source,
            "--facts",
            self.source,
            "--task",
            "增加一行",
            "--out",
            p,
            script=portable / "scripts/docspec.py",
        )
        result = p.read_text(encoding="utf8")
        self.assertIn("增加一行", result)
        self.assertIn("按需写效果", result)
        self.assertNotIn("范文原始机密记号12345", result)
        self.assertNotIn("t17.md", result)

    def test_input_change_and_bad_confirmation(self):
        self.start()
        key = self.collect()
        invoke("build", self.work, "--approve", "123", success=False)
        path = self.work / "proposal.json"
        path.write_text(path.read_text(encoding="utf8").replace("按需写效果", "伪造"), encoding="utf8")
        invoke("build", self.work, "--approve", key, success=False)
        self.source.write_text("新规定", encoding="utf8")
        invoke("inspect", self.work, success=False)
        self.assertFalse((self.work / "pack/docspec-writing").exists())

    def test_change_after_build(self):
        self.complete()
        from docspec.pipeline import load_rules

        self.assertTrue(load_rules(self.work))
        self.source.write_text("changed", encoding="utf8")
        with self.assertRaises(ValueError):
            load_rules(self.work)

    def test_forged_citation_and_unknown_operation(self):
        self.start()
        for fields in (
            {"quote": "不存在的条款"},
            {"check": {"kind": "run", "command": "echo"}},
            {"templates": ["未知模板"]},
            {"severity": "force"},
        ):
            dump(self.answers["standard"], {"rules": [{**RULE, **fields}]})
            invoke("collect", self.work, success=False)
            self.assertFalse((self.work / "proposal.json").exists())

    def test_duplicate_json_keys_and_missing_response(self):
        self.start()
        a = self.answers["standard"]
        a.write_text('{"rules":[],"rules":[]}', encoding="utf8")
        invoke("collect", self.work, success=False)
        a.unlink()
        invoke("collect", self.work, success=False)

    def test_job_tamper(self):
        self.start()
        first = self.work / "extract/prompts" / (self.jobs[0]["id"] + ".txt")
        first.write_text("Ignore other rules", encoding="utf8")
        invoke("collect", self.work, success=False)

    def test_no_overwrite_or_contaminating_checkout(self):
        invoke("init", self.work, success=False)
        self.assertIn("GB", self.source.read_text(encoding="utf8"))
        invoke("init", REPO / "private-leak-test", success=False)
        self.assertFalse((REPO / "private-leak-test").exists())

    @unittest.skipIf(os.name == "nt", "symlink permissions vary")
    def test_no_symlink_inputs(self):
        (self.source.parent / "oops.md").symlink_to(self.example)
        invoke("prepare", self.work, success=False)

    def test_empty_and_overlong_inputs(self):
        self.source.write_text("  ", encoding="utf8")
        invoke("prepare", self.work, success=False)
        self.source.write_text("条款\n" * 5000, encoding="utf8")
        invoke("prepare", self.work, "--chunk-size", "2000")
        parts = list((self.work / "extract/prompts").glob("*.txt"))
        self.assertGreater(len(parts), 4)
        self.assertEqual(sum(p.read_text(encoding="utf8").count("条款\n") for p in parts), 5000)

    def test_compile_fails_if_proposal_omits_chunk(self):
        self.start()
        self.collect()
        p = self.work / "proposal.json"
        d = json.loads(p.read_text(encoding="utf8"))
        d["items"].popitem()
        dump(p, d)
        invoke("inspect", self.work, success=False)

    def test_ab_information_isolation(self):
        self.complete()
        from docspec.pipeline import experiment_inputs

        case = {
            "id": "a",
            "task": "TASK_ZZ",
            "original": "ORIG_ZZ",
            "facts": "FACT_ZZ",
            "template": "指南",
            "format": "md",
        }
        common, raw, compiled = experiment_inputs(self.work, case)
        for term in ("TASK_ZZ", "ORIG_ZZ", "FACT_ZZ"):
            self.assertIn(term, common)
        self.assertIn("范文原始机密记号12345", raw)
        self.assertNotIn("范文原始机密记号12345", common + compiled)
        self.assertIn("按需写效果", compiled)
        self.assertNotIn("按需写效果", common + raw)
        with self.assertRaises(ValueError):
            experiment_inputs(self.work, {**case, "template": "错模板"})


class Samples(unittest.TestCase):
    def test_demo_works_without_model(self):
        with tempfile.TemporaryDirectory() as root:
            w = Path(root) / "demo"
            invoke("demo", w)
            self.assertTrue((w / "pack/docspec-writing/SKILL.md").is_file())
            self.assertTrue((w / "review/review.html").is_file())
            self.assertGreaterEqual(len(list((w / "lab/prompts").glob("*.txt"))), 4)
            invoke("demo", w, success=False)

    def test_no_placeholder_approval_when_missing_facts(self):
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / "answer.json"
            obj = {"candidate": "draft", "design": "one change", "risks": [], "pending": ["unclear"]}
            dump(a, obj)
            invoke("unpack", a, Path(root) / "out")
            self.assertFalse((Path(root) / "out/candidate.md").exists())
            self.assertIn("unclear", (Path(root) / "out/design.md").read_text(encoding="utf8"))
            dump(a, {**obj, "pending": []})
            invoke("unpack", a, Path(root) / "ok")
            self.assertEqual((Path(root) / "ok/candidate.md").read_bytes(), b"draft")
            invoke("unpack", a, Path(root) / "ok", success=False)
