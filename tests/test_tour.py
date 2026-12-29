"""The one-command demo only replays packaged examples and leaves decisions pending."""

import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]


class TourTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.out = self.temp / "演示 目录"

    def command(self, dst, status, kit=KIT):
        p = subprocess.run(
            [sys.executable, "-B", kit / "examples/tour.py", dst],
            cwd=self.temp,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(p.returncode, status, str(p.stdout + p.stderr)[-800:])
        self.assertNotIn("Traceback", p.stderr)
        self.assertIn("index.html" if not status else "演练停止", p.stdout + p.stderr)

    def test_from_another_directory(self):
        self.command(self.out, 0)
        page = (self.out / "index.html").read_text(encoding="utf8")
        landing = (self.out / "quickstart/index.html").read_text(encoding="utf8")
        example = re.search(r"<code>(python3 docspec\.py apply [^<]*)</code>", landing)[1]
        command = shlex.split(example.replace("DEMO", str(self.out / "quickstart")))
        self.assertEqual(command[3], str(self.out / "quickstart"))
        self.assertEqual(command[-1], str(self.out / "quickstart") + "/decisions.approved.json")
        self.assertNotIn(str(self.temp), page)
        self.assertNotIn("<script", page)
        links = re.findall(r'href="([^"]+)"', page)
        for folder in ("quickstart", "xml", "accuracy", "edits", "audit"):
            self.assertIn(folder + "/index.html", links)
        for link in links:
            p = self.out / link
            self.assertTrue(p.resolve().is_relative_to(self.out) and p.is_file(), link)
        for item in ("3 / 4", "10 / 12", "4 / 28", "0 / 28", "17 / 20", "60.2%", "12.1%", "退回率"):
            self.assertIn(item, page)
        decisions = list(self.out.rglob("decisions.json"))
        self.assertEqual(len(decisions), 13)
        for path in decisions:
            data = json.loads(path.read_bytes())
            self.assertFalse(data.get("manual_checked"))
            self.assertFalse(any(s in ("approve", "reject") for s in data["decisions"].values()))
        self.assertFalse(list(self.out.rglob("*.approved.json")))

    def test_existing_input_left_alone(self):
        self.out.mkdir()
        secret = self.out / "example.xml"
        secret.write_text("example", encoding="utf8")
        self.command(self.out, 2)
        self.assertEqual(list(self.out.iterdir()), [secret])
        self.assertEqual(secret.read_bytes(), b"example")
        self.command(KIT / "examples", 2)

    def test_changed_answers_abort_before_success_page(self):
        root = self.temp / "副本"
        for folder in ("docspec", "examples", "skills", "docs"):
            shutil.copytree(KIT / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(KIT / "docspec.py", root / "docspec.py")
        path = root / "examples/xml/answers.json"
        path.write_bytes(b"{}")
        self.command(self.out, 2, root)
        self.assertFalse((self.out / "index.html").exists())
        self.assertEqual(path.read_bytes(), b"{}")
