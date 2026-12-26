"""对抗样本全部虚构。所有模型答卷和耗时都是测试数据。"""

import argparse
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def read(path):
    return path.read_text(encoding="utf-8")


class BenchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.output = self.work / "trial"
        self.cases = self.work / "cases"
        self.case = self.cases / "cache"
        self.case.mkdir(parents=True)
        self.spec = dict(
            task="新增容量", template="guide", format="md", original="before.md", facts="design.md"
        )
        save(self.case / "case.json", self.spec)
        (self.case / "before.md").write_text("缓存", encoding="utf-8")
        (self.case / "design.md").write_text("1 GB", encoding="utf-8")
        save(
            self.case / "holdout.json",
            dict(rules=["单位有空格"], required=["写出容量"], notes="SECRET-RUBRIC"),
        )
        self.raw = self.work / "input" / "standards" / "one.md"
        self.pack = self.work / "pack" / "docs" / "rules.md"
        for path in (self.raw, self.pack):
            path.parent.mkdir(parents=True)
            path.write_text("frozen", encoding="utf-8")
        from docspec import bench

        self.bench = bench

    def inputs(self, work, case):
        self.assertEqual(work, self.work)
        self.assertEqual(case, dict(self.spec, id="cache", original="缓存", facts="1 GB"))
        return "同一任务\n缓存\n1 GB\n统一格式", "原规范+24 个模板", "整理规则+选中模板"

    def prepare(self, **kwargs):
        return self.bench.prepare(self.work, self.cases, self.output, inputs=self.inputs, **kwargs)

    def submit(self, **kwargs):
        self.prepare(**kwargs)
        self.csv = self.output / "runs.csv"
        with self.csv.open(encoding="utf-8", newline="") as stream:
            self.rows = list(csv.reader(stream))
        self.assertEqual(self.rows[0], ["run", "model", "settings", "seconds"])
        for index, row in enumerate(self.rows[1:], 1):
            self.assertEqual(row, [f"{index:04d}", "", "", ""])
            name = f"{row[0]}.txt"
            raw = "原规范" in read(self.output / "prompts" / name)
            answer = "单击保存。" if raw else "请选择保存。"
            (self.output / "answers" / name).write_text(answer, encoding="utf-8")
            row[1:] = ["DEMO", "fixed, t=0", "2" if raw else "3"]
        self.write_rows(self.rows)

    def write_rows(self, rows):
        with self.csv.open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerows(rows)

    def grade(self, **kwargs):
        self.submit(**kwargs)
        self.bench.blind(self.output)
        self.review = self.output / "review"
        self.file = self.review / "grades.json"
        self.grades = json.loads(read(self.file))
        self.assertEqual(len(self.grades), len(self.rows) - 1)
        for rid, grade in self.grades.items():
            sheet = read(self.review / f"{rid}.txt")
            self.assertIn("SECRET-RUBRIC", sheet)
            self.assertIn("统一格式", sheet)
            self.assertEqual(sum(text in sheet for text in ("单击保存。", "请选择保存。")), 1)
            self.assertNotRegex(sheet, r"原规范|整理规则|DEMO|fixed|000[12]\.txt")
            self.assertEqual(grade["rules"], [None])
            self.assertEqual(grade["required"], [None])
            raw = "单击保存。" in sheet
            grade.update(
                rules=[int(raw)],
                required=[1],
                suggestions=0,
                noise=0,
                out_of_scope=int(not raw),
                review_seconds=5,
                evidence="测试依据",
            )
        save(self.file, self.grades)

    def test_prompt_isolation_balanced_order_and_replay(self):
        self.prepare(seed=9, repeats=4)

        def prompts(out):
            return [read(p) for p in sorted((out / "prompts").glob("*.txt"))]

        first = prompts(self.output)
        self.assertEqual(len(first), 8)
        common = "同一任务\n缓存\n1 GB\n统一格式\n\n"
        for i in range(0, 8, 2):
            self.assertCountEqual(
                first[i : i + 2], [common + "原规范+24 个模板", common + "整理规则+选中模板"]
            )
        self.assertEqual(sum("原规范" in p for p in first[::2]), 2)
        with self.assertRaises(ValueError):
            self.prepare()
        self.output = self.work / "again"
        self.prepare(seed=9, repeats=4)
        self.assertEqual(first, prompts(self.output))

    def test_holdout_file_cannot_be_passed_as_facts(self):
        secret = self.case / "holdout.json"
        for path in ("holdout.json", "../cache/holdout.json", str(secret), "alias", "link"):
            if path == "alias":
                (self.case / path).hardlink_to(secret)
            if path == "link":
                (self.case / path).symlink_to(secret)
            save(self.case / "case.json", dict(self.spec, facts=path))
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(self.output.exists())
            if path in ("alias", "link"):
                (self.case / path).unlink()

    def test_private_output_cannot_land_in_software_directory(self):
        with patch("docspec.common.__file__", str(self.work / "docspec" / "common.py")):
            with self.assertRaises(ValueError):
                self.prepare()
        self.assertFalse(self.output.exists())

    def test_binary_answer_rejected_before_review(self):
        self.submit()
        (self.output / "answers" / "0001.txt").write_bytes(b"\x00\x00")
        with self.assertRaises(ValueError):
            self.bench.blind(self.output)
        self.assertFalse((self.output / "review").exists())

    def test_cross_contamination_and_invalid_repeats(self):
        with self.assertRaises(ValueError):
            self.prepare(repeats=0)
        for target in (self.work / "input" / "trial", self.work / "pack" / "trial", self.case / "test"):
            self.output = target
            with self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(self.output.exists())

    def test_empty_missing_extraneous_or_changed_submissions(self):
        self.submit()
        answer = self.output / "answers" / "0001.txt"
        other = answer.with_name("unknown.txt")
        answer.rename(other)
        with self.assertRaises(ValueError):
            self.bench.blind(self.output)
        other.rename(answer)
        original = read(answer)
        answer.write_text("   ", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.bench.blind(self.output)
        answer.write_text(original, encoding="utf-8")
        for path in (
            self.output / "prompts" / answer.name,
            self.raw,
            self.pack,
            self.case / "holdout.json",
        ):
            saved = read(path)
            path.write_text("changed", encoding="utf-8")
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.bench.blind(self.output)
            self.assertFalse((self.output / "review").exists())
            path.write_text(saved, encoding="utf-8")

    def test_run_metadata_is_complete_matched_and_finite(self):
        self.submit()
        for rows in (self.rows[:-1], self.rows + self.rows[1:2]):
            self.write_rows(rows)
            with self.assertRaises(ValueError):
                self.bench.blind(self.output)
        for index, bad in [
            (0, "9999"),
            (1, "model2"),
            (2, "t=1"),
            (3, "nan"),
            (3, "-1"),
            (3, "inf"),
            (3, ""),
        ]:
            rows = [row[:] for row in self.rows]
            rows[1][index] = bad
            self.write_rows(rows)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.bench.blind(self.output)
        self.assertFalse((self.output / "review").exists())

    def test_row_order_cannot_break_the_randomization(self):
        self.submit()
        self.write_rows([self.rows[0], self.rows[2], self.rows[1]])
        with self.assertRaises(ValueError):
            self.bench.blind(self.output)
        self.assertFalse((self.output / "review").exists())

    def test_long_experiment_numbers_sort_in_scheduled_order(self):
        ids = [self.bench._run_id(i, 10000) for i in (1, 999, 1000, 9999, 10000)]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 5)

    def test_post_blind_changes_and_duplicate_grading(self):
        self.grade()
        with self.assertRaises(ValueError):
            self.bench.blind(self.output)
        for p in (self.output / "answers" / "0001.txt", self.csv, next(self.review.glob("*.txt"))):
            original = read(p)
            p.write_text(original + " ", encoding="utf-8")
            with self.subTest(path=p), self.assertRaises(ValueError):
                self.bench.report(self.output)
            p.write_text(original, encoding="utf-8")
        key = next(iter(self.grades))
        self.file.write_text('{"' + key + '":{},' + read(self.file)[1:], encoding="utf-8")
        with self.assertRaises(ValueError):
            self.bench.report(self.output)
        self.assertFalse((self.output / "report.json").exists())

    def test_refuse_incomplete_or_wrong_grades(self):
        self.grade()
        key = next(iter(self.grades))
        for incorrect in ({}, dict(self.grades, unknown=self.grades[key])):
            save(self.file, incorrect)
            with self.assertRaises(ValueError):
                self.bench.report(self.output)
        for field, bad in (
            ("required", []),
            ("rules", [None]),
            ("rules", [True]),
            ("rules", [2]),
            ("noise", 1),
            ("suggestions", -1),
            ("out_of_scope", False),
            ("review_seconds", 0),
            ("review_seconds", float("inf")),
            ("evidence", " "),
        ):
            save(self.file, {**self.grades, key: {**self.grades[key], field: bad}})
            with self.subTest(field=field, value=bad), self.assertRaises(ValueError):
                self.bench.report(self.output)
        self.assertFalse((self.output / "report.md").exists())

    def test_blind_mapping_pair_differences_zero_denominator_and_demo_warning(self):
        self.grade(seed=4, repeats=2, setup_a_seconds=1, setup_b_seconds=90)
        self.bench.report(self.output)
        data = json.loads(read(self.output / "report.json"))
        self.assertEqual(data["cases"], 1)
        self.assertEqual(len(data["pairs"]), 2)
        self.assertEqual(data["setup_seconds"], {"A": 1, "B": 90})
        for arm, failures in [("A", 0), ("B", 2)]:
            scores = data["arms"][arm]
            self.assertEqual(scores["rules"], 2)
            self.assertEqual(scores["violations"], failures)
            self.assertEqual(scores["violation_rate"], failures / 2)
            self.assertEqual(scores["out_of_scope"], failures)
            self.assertEqual(scores["review_seconds"], 10)
            self.assertIsNone(scores["noise_rate"])
            self.assertGreater(scores["prompt_bytes"], scores["prompt_chars"])
        self.assertEqual(data["differences"]["violations"]["higher"], 2)
        self.assertEqual(data["differences"]["omissions"]["equal"], 2)
        self.assertEqual(data["differences"]["seconds"]["mean_delta"], 1)
        self.assertIn("模拟", read(self.output / "report.md"))
        self.assertIn("不适用", read(self.output / "report.md"))

    def test_cli_registers_all_three_steps(self):
        parser = argparse.ArgumentParser()
        self.bench.register(parser.add_subparsers())
        for command in (
            ["bench-prepare", "work", "cases", "out", "--seed", "7", "--repeats", "3"],
            ["bench-blind", "out"],
            ["bench-report", "out"],
        ):
            self.assertTrue(callable(parser.parse_args(command).func))

    def test_no_applicable_rule_is_not_a_pass(self):
        save(self.case / "holdout.json", dict(rules=[], required=["写出容量"]))
        self.submit()
        grades = self.bench.blind(self.output)
        for grade in grades.values():
            self.assertEqual(grade["rules"], [])
            grade.update(
                required=[0],
                suggestions=1,
                noise=1,
                out_of_scope=0,
                review_seconds=1,
                evidence="仅检查遗漏",
            )
        save(self.output / "review" / "grades.json", grades)
        data = self.bench.report(self.output)
        for arm in data["arms"].values():
            self.assertEqual(arm["eligible"], 0)
            self.assertIsNone(arm["failed_rate"])
            self.assertIsNone(arm["violation_rate"])
            self.assertEqual(arm["omission_rate"], 1)
            self.assertEqual(arm["noise_rate"], 1)
