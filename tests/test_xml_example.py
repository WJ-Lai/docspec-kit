"""An operator can replay fixed, adversarial XML fixtures without auto-approving copy."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SCRIPT = HERE / "examples/xml/replay.py"


def load(file):
    return json.loads(file.read_bytes())


class XMLReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.out = self.base / "内网 演练"

    def run_script(self, code, script=SCRIPT):
        result = subprocess.run(
            [sys.executable, "-B", script, self.out],
            text=True,
            capture_output=True,
            timeout=40,
            cwd=self.base,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_replay(self):
        self.run_script(0)
        page = (self.out / "index.html").read_text(encoding="utf8")
        trial = load(self.out / "trial/trial.json")
        self.assertEqual(trial["passed"], 10)
        self.assertEqual([r["id"] for r in trial["cases"] if not r["pass"]], ["WG02", "WG11"])
        for case in ("row", "new"):
            for arm in ("quick", "pack"):
                rel = f"runs/{case}/{arm}/review/review.html"
                self.assertIn(rel, page)
                folder = self.out / "runs" / case / arm
                review = folder / "review"
                self.assertTrue((self.out / rel).is_file())
                item = load(review / "changes.json")
                self.assertTrue(item["draft"]["linked"])
                self.assertEqual(item["format"], "xml")
                self.assertEqual(len(item["changes"]), 1)
                form = load(review / "decisions.json")
                self.assertFalse(form["manual_checked"])
                self.assertEqual(list(form["decisions"].values()), ["pending"])
                if case == "row":
                    self.assertNotIn("outside", item["changes"][0])
                    self.assertEqual(item["changes"][0]["start"], 13)
                    self.assertEqual(len(item["issues"]["historical"]), int(arm == "pack"))
        self.assertFalse(list(self.out.rglob("*approved*")))
        self.assertIn("10 / 12", page)
        self.assertNotIn("https://", page)

    def test_never_refill_a_work_directory(self):
        self.out.mkdir()
        mark = self.out / "original.xml"
        mark.write_bytes(b"original")
        self.run_script(2)
        self.assertEqual(list(self.out.iterdir()), [mark])
        self.assertEqual(mark.read_bytes(), b"original")

    def test_line_response_experiment_reproduces_prompt_sizes_without_approval(self):
        script = SCRIPT.with_name("edits.py")
        self.run_script(0, script)
        report = load(self.out / "report.json")
        self.assertEqual(len(report), 8)
        for short, expected in [(False, (16861, 5587)), (True, (17521, 2222))]:
            group = [r for r in report.values() if r["only"] == short]
            self.assertEqual(len(group), 4)
            self.assertEqual(
                (sum(r["input_chars"] for r in group), sum(r["output_chars"] for r in group)), expected
            )
            for row in group:
                self.assertTrue(row["exact"])
                review = self.out / row["review"]
                self.assertTrue(review.is_file())
                form = load(review.with_name("decisions.json"))
                self.assertTrue(all(v == "pending" for v in form["decisions"].values()))
                self.assertFalse(form["manual_checked"])
        self.assertFalse(list(self.out.rglob("*approved*")))
        self.assertIn("60.2%", (self.out / "index.html").read_text(encoding="utf8"))
        self.run_script(2, script)

    def test_independent_quality_report_uses_both_denominators(self):
        script = SCRIPT.with_name("compare.py")
        self.run_script(0, script)
        report = load(self.out / "scores.json")
        self.assertEqual(list(report), ["base", "fresh", "scope"])
        for arm, result in report.items():
            trial = load(self.out / arm / "trial/trial.json")
            self.assertEqual(len(trial["cases"]), 20)
            self.assertEqual(len(result["negative"]), 28)
            self.assertEqual(result["passed"], sum(c["pass"] for c in trial["cases"]))
            alerts = [r["hits"] for r in result["negative"]]
            self.assertEqual(result["flagged"], sum(bool(v) for v in alerts))
            self.assertEqual(result["alerts"], sum(map(len, alerts)))
            self.assertEqual(len(result["by_kind"]), 7)
            self.assertFalse((self.out / arm / "pack").exists())
        self.assertEqual(report["scope"]["total"], report["base"]["total"])
        self.assertFalse(list(self.out.rglob("decisions.json")))
        self.run_script(2, script)

    def test_cannot_repurpose_as_approval_for_unreviewed_input(self):
        root = self.base / "工具"
        path = root / "examples/xml"
        shutil.copytree(SCRIPT.parent, path)
        shutil.copytree(HERE / "docspec", root / "docspec")
        (path / "tasks.json").write_text('{"row":{}}', encoding="utf8")
        res = self.run_script(2, path / "replay.py")
        self.assertIn("演练材料", res.stderr)
        self.assertFalse(self.out.exists())
