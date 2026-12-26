"""离线盲评表的分发、注入防护和回填校验，材料及答卷均为虚构。"""

import base64
import csv
import hashlib
import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from docspec import bench, blindform, prompts
from docspec.common import dump, read


class SheetParser(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.forms, self.scripts, self.tags = {}, [], set()
        self.rid, self.script = None, False
        self.feed(page)

    def handle_starttag(self, tag, pairs):
        self.tags.add(tag)
        attrs = dict(pairs)
        if tag == "form":
            self.rid = attrs["data-id"]
            self.forms[self.rid] = {"fields": [], "text": []}
        if self.rid and tag in ("input", "textarea"):
            self.forms[self.rid]["fields"].append(attrs)
        if tag == "script":
            self.script = True

    def handle_endtag(self, tag):
        if tag == "form":
            self.rid = None
        if tag == "script":
            self.script = False

    def handle_data(self, data):
        if self.rid:
            self.forms[self.rid]["text"].append(data)
        if self.script:
            self.scripts.append(data)


class BlindFormTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        self.lab = work / "lab"
        self.page = self.lab / "review" / "grades.html"
        self.attack = '</pre></form><script>throw 9</script><img src=x onerror="throw 8">&你好'
        case = work / "cases" / "internal-only"
        dump(case / "case.json", dict(task="核对", template="guide", original="old", facts="facts"))
        (case / "old").write_text("", encoding="utf-8")
        (case / "facts").write_text("参数", encoding="utf-8")
        dump(
            case / "holdout.json",
            dict(rules=[], required=["写出下限", "写出上限" + self.attack], notes="判据" + self.attack),
        )
        bench.prepare(
            work,
            work / "cases",
            self.lab,
            inputs=lambda *_: ("任务" + self.attack, "raw-private", "pack-private"),
        )
        with (self.lab / "runs.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(bench.COLUMNS)
            for run in ("0001", "0002"):
                writer.writerow((run, "hidden-model", "hidden-settings", 3))
                (self.lab / "answers" / f"{run}.txt").write_text(
                    "答卷" + run + self.attack, encoding="utf-8"
                )
        self.grades = bench.blind(self.lab)

    def test_anonymous_form_matches_text_sheets_and_blank_grades(self):
        page = read(self.page)
        self.assertNotRegex(page, "raw-private|pack-private|internal-only|hidden-model|hidden-settings")
        self.assertIn("grades.json", page)
        parsed = SheetParser(page)
        self.assertEqual(parsed.forms.keys(), self.grades.keys())
        for rid, form in parsed.forms.items():
            text = "".join(form["text"])
            for prefix in ("任务", "写出上限", "判据"):
                self.assertIn(prefix + self.attack, text)
            for run in ("0001", "0002"):
                answer = "答卷" + run + self.attack
                self.assertEqual(answer in text, answer in read(self.page.with_name(rid + ".txt")))
            fields = form["fields"]
            self.assertFalse(any("checked" in f for f in fields))
            self.assertCountEqual(
                [f["value"] for f in fields if f.get("type") == "radio"], ["0", "1", "0", "1"]
            )
            self.assertCountEqual(
                [f["name"] for f in fields if f.get("type") != "radio"],
                ["suggestions", "noise", "out_of_scope", "review_seconds", "evidence"],
            )

    def test_data_cannot_become_script_or_external_resource(self):
        page = read(self.page)
        parsed = SheetParser(page)
        self.assertFalse(parsed.tags & {"img", "iframe", "link", "object"})
        self.assertEqual(len(parsed.scripts), 1)
        signature = base64.b64encode(hashlib.sha256(parsed.scripts[0].encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{signature}'", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("innerHTML", parsed.scripts[0])

    def test_show_task_and_facts_before_model_instructions(self):
        common = prompts.task_prompt(
            dict(
                task="增加参数甲" + self.attack,
                template="guide",
                format="md",
                facts="范围为 1 至 3",
                original="原始内容",
            )
        )
        page = blindform.render([("R1", common, {"rules": ["标题"], "required": []}, "答卷")])
        parsed = SheetParser(page)
        text = "".join(parsed.forms["R1"]["text"])
        self.assertLess(text.index("增加参数甲"), text.index(prompts.BOUNDARY))
        self.assertIn("增加参数甲" + self.attack, text)
        self.assertLess(text.index("范围为 1 至 3"), text.index(prompts.BOUNDARY))
        self.assertIn("原始内容", text)
        self.assertNotIn("img", parsed.tags)
        self.assertEqual(len(parsed.scripts), 1)

    def test_modified_form_blocks_report_even_with_valid_scores(self):
        for grade in self.grades.values():
            grade.update(
                required=[1, 0],
                suggestions=0,
                noise=0,
                out_of_scope=0,
                review_seconds=0.25,
                evidence="遗漏上限",
            )
        self.page.with_name("grades.json").write_text(json.dumps(self.grades), encoding="utf-8")
        self.page.write_text("已换卷", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "表单"):
            bench.report(self.lab)
        self.assertFalse((self.lab / "report.json").exists())
