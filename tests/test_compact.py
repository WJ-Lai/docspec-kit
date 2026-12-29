"""Measure the payload, not downstream approval, and keep every applicable field."""

import json
import tempfile
import unittest
from pathlib import Path

from test_builder import RULE, invoke

from docspec import pipeline
from docspec.prompts import task_prompt


class Compact(unittest.TestCase):
    def setUp(self):
        self.case = dict(original="说明", facts="4 GB", template="book", task="改数字", format="md")
        self.rules = [
            dict(
                RULE,
                id=f"R-{i:012d}",
                scope=f"范围 {i}",
                text=f'指引 {i} \\ " |: \n单独复核。',
                exceptions=("未说明" if i % 2 else "日志和原值"),
                check={"kind": "manual"},
                severity=("warning" if i % 3 else "error"),
                templates=["*"],
            )
            for i in range(79)
        ]
        self.pack = dict(
            rules=self.rules
            + [
                dict(self.rules[0], id="skip", templates=["other"]),
                dict(self.rules[0], id="xml-only", formats=["xml"]),
            ],
            templates=dict(
                book=[dict(purpose="演示", sections=["安装"], advice=["以同类范文为准"])],
                other=[dict(purpose="不要加载", sections=[], advice=[])],
            ),
        )

    def test_manual_rows_are_exactly_recoverable_not_top_k(self):
        body = pipeline.guidance(self.pack, "book", self.case)
        obj = json.loads(body)
        fields = ["id", "text", "scope", "exceptions", "severity"]
        self.assertEqual(obj["人工判断列"], fields)
        expected = [{k: r[k] for k in fields} for r in self.rules]
        got = [dict(zip(fields, row, strict=True)) for row in obj["人工判断"]]
        self.assertEqual(got, expected)
        self.assertNotIn("不要加载", body)
        self.assertLess(len(body), len(json.dumps(expected, ensure_ascii=False, indent=2)) * 0.6)
        self.assertNotIn("skip", body)

    def test_never_truncate_a_single_sensitive_pattern(self):
        longterm = "旧标识" * 46
        self.pack["rules"] = [dict(self.rules[0], check={"kind": "forbid", "term": longterm})]
        obj = json.loads(pipeline.guidance(self.pack, "book", dict(self.case, facts=longterm)))
        hints = obj["正文提示（节选，完整机械检查在本地运行）"]
        self.assertFalse(hints and longterm not in "".join(hints))

    def test_budget_stops_before_writing_and_is_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "w"
            invoke("demo", w)
            f = w / "sample/candidate.md"
            out = w / "task"
            args = [
                "design",
                w,
                "--original",
                f,
                "--facts",
                f,
                "--template",
                "guide",
                "--task",
                "保留原表，只改说明",
                "--out",
                out,
            ]
            invoke(*args, "--max-chars", "100", success=False)
            self.assertFalse(out.exists())
            self.assertFalse((w / "task.task.json").exists())
            invoke(*args, "--max-chars", "100000")
            q = out.read_text(encoding="utf-8")
            case = dict(
                original=f.read_text(encoding="utf-8"),
                facts=f.read_text(encoding="utf-8"),
                template="guide",
                task="保留原表，只改说明",
                format="md",
            )
            self.assertTrue(q.startswith(task_prompt(case)))
            self.assertIn("人工判断列", q)

    def test_brief_is_not_an_escape_hatch_or_history_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "w"
            invoke("demo", w)
            a, b = w / "a.md", w / "b.md"
            a.write_text("老值为 2GB。旧料隐私。\n", encoding="utf8")
            b.write_text(a.read_text(encoding="utf8") + "新值为 8GB。\n" * 18, encoding="utf8")
            out = w / "all.json"
            msg = invoke(
                "check",
                w,
                b,
                "--original",
                a,
                "--template",
                "guide",
                "--brief",
                "--out",
                out,
                success=False,
            )
            self.assertNotIn("旧料隐私", msg)
            self.assertIn("18", msg)
            self.assertIn("历史", msg)
            self.assertIn("standards/writing.md", msg)
            self.assertLess(msg.count("8GB"), 8)
            detail = json.loads(out.read_bytes())
            self.assertEqual(len(detail["new"]), 18)
            self.assertEqual(len(detail["historical"]), 1)
            rid = detail["new"][0]["id"]
            one = json.loads(invoke("rules", w, "--template", "guide", "--id", rid))
            self.assertEqual([r["id"] for r in one], [rid])
            invoke("rules", w, "--template", "guide", "--id", "not-found", success=False)
