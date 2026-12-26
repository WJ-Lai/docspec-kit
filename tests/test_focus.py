"""Acceptance cases based on an independent author's first run."""

import json
import tempfile
import unittest
from pathlib import Path

from test_builder import RULE, TEMPLATE, dump, invoke


class Focus(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.work = self.base / "w"
        invoke("demo", self.work)
        self.skill = self.work / "pack/docspec-writing"
        self.before = self.work / "cases/add-row/original.md"
        self.case = dict(
            template="guide",
            task="只改配额",
            format="md",
            original="配额为 4 GB。",
            facts="配额变为 8 GB。",
        )

    def test_one_number_edit_has_no_irrelevant_manual_checks(self):
        from docspec import lint, pipeline

        rules = pipeline.load_rules(self.work, "guide")
        report = lint.compare("配额为 4 GB。", "配额为 8GB。", rules, "md")
        self.assertEqual(len(report["new"]), 1)
        self.assertEqual(report["manual"], [])
        context = pipeline.experiment_inputs(self.work, self.case)[2]
        self.assertNotIn("href", context)
        self.assertNotIn("缺事实待确认", context)
        self.assertIn("GB", context)
        self.assertEqual(len(lint.compare("", "| 参数 | 默认值 |", rules, "md")["manual"]), 2)
        self.assertEqual(len(lint.compare("", "<p><image/></p>", rules, "xml")["new"]), 1)

    def test_high_frequency_not_a_dictionary_dump(self):
        from docspec.pipeline import guidance, load_pack

        pack = load_pack(self.work)
        for i in range(500):
            name = f"旧称{i:03}"
            pack["rules"].append(
                dict(
                    RULE,
                    id=name,
                    text=name + "禁用",
                    templates=["*"],
                    check={"kind": "forbid", "term": name},
                )
            )
        data = guidance(pack, "guide", dict(self.case, facts="现有旧称012。"))
        self.assertLess(len(data), 1500)
        self.assertIn("旧称012", data)
        self.assertNotIn("旧称488", data)

    def test_format_and_template_conflicts(self):
        from docspec.pipeline import compile_review

        jobs = [
            dict(id=str(i), file=str(i), key=str(i), first=1, last=1, kind=kind)
            for i, kind in enumerate(("standard", "template", "template"))
        ]
        manifest = dict(jobs=jobs, source_sha="s")
        items = {
            "0": {
                "rules": [
                    RULE,
                    dict(
                        RULE,
                        templates=["1"],
                        check={"kind": "unit_space", "units": ["GB", "KB"], "space": False},
                    ),
                ]
            },
            "1": TEMPLATE,
            "2": TEMPLATE,
        }
        proposal = dict(items=items, source_sha="s")
        chunks = {str(i): ("", "安装演示 " + RULE["quote"]) for i in range(3)}
        with self.assertRaisesRegex(ValueError, "冲突"):
            compile_review(proposal, manifest, chunks)
        items["0"]["rules"][0] = dict(RULE, templates=["2"])
        compile_review(proposal, manifest, chunks)
        items["0"]["rules"][0] = dict(RULE, formats=["xml"])
        items["0"]["rules"][1]["formats"] = ["md"]
        compile_review(proposal, manifest, chunks)
        items["0"]["rules"][1]["formats"] = ["unknown"]
        with self.assertRaises(ValueError):
            compile_review(proposal, manifest, chunks)

    def test_demo_apply_and_portable_boundary(self):
        review = self.work / "review"
        form = json.loads((review / "decisions.json").read_bytes())
        self.assertEqual(len(form["decisions"]), 2)
        form.update(manual_checked=True, decisions=dict(zip(form["decisions"], ["approve", "reject"])))
        dump(review / "decisions.json", form)
        target = self.base / "out.md"
        invoke("apply", self.work, self.before, review, target, "--template", "guide")
        body = target.read_bytes().decode()
        self.assertIn("容量上限", body)
        self.assertIn("旧日志上限为 5GB", body)
        self.assertNotIn("当前配置", body)
        script = self.skill / "scripts/docspec.py"
        self.assertNotIn("dsh-bench", invoke("--help", script=script))
        self.assertFalse((self.skill / "scripts/docspec/bench.py").exists())

    def test_no_case_material_inside_software_or_portable(self):
        script = self.skill / "scripts/docspec.py"
        invoke(
            "check",
            self.skill,
            self.before,
            "--template",
            "guide",
            "--out",
            self.skill / "secret.json",
            script=script,
            success=False,
        )
        self.assertFalse((self.skill / "secret.json").exists())
        invoke(
            "design",
            self.skill,
            "--original",
            self.before,
            "--facts",
            self.before,
            "--task",
            "test",
            "--template",
            "guide",
            "--out",
            self.skill / "p.txt",
            script=script,
            success=False,
        )
        self.assertFalse((self.skill / "p.txt").exists())

    def test_omitted_or_new_conditional_checks(self):
        from docspec import lint

        rules = [
            dict(RULE, id="1", check={"kind": "manual", "when": "figure"}),
            dict(RULE, id="2", check={"kind": "manual"}, formats=["xml"]),
            dict(RULE, id="3", check={"kind": "manual"}),
        ]
        self.assertEqual(lint.compare("", "图 1 示例", rules, "md")["manual"], ["1", "3"])
        self.assertEqual(lint.compare("", "<p/>", rules, "xml")["manual"], ["2", "3"])
        self.assertEqual(lint.compare("<fig/>", "<p/>", rules, "xml")["manual"], ["1", "2", "3"])
        with self.assertRaises(ValueError):
            lint.validate_check({"kind": "manual", "when": "arbitrary"})

    def test_title_change_rechecks_end_mark_instead_of_grandfathering_it(self):
        from docspec import lint, pipeline

        rules = pipeline.load_rules(self.work, "guide")
        for fmt, text in [
            ("md", "图 1 查看资源。"),
            ("xml", "<fig><title>查<b>看</b>资源。</title></fig>"),
            ("xml", "<table><title>更早的文字资源" + "同" * 30 + "。</title></table>"),
        ]:
            with self.subTest(fmt=fmt):
                self.assertEqual(len(lint.compare(text, text, rules, fmt)["historical"]), 1)
                self.assertEqual(
                    len(lint.compare(text, text.replace("资源", "用量"), rules, fmt)["new"]), 1
                )
