import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Dsh(unittest.TestCase):
    def test_confirm_dialog_describes_derived_requests_and_storage(self):
        from argparse import ArgumentParser

        from docspec import driver

        parser = ArgumentParser()
        sub = parser.add_subparsers()
        driver.register(sub)
        for name in ("dsh-run", "dsh-extract", "dsh-bench"):
            help_text = sub.choices[name].format_help()
            for term in ("标题", "会话", "留存", "路由"):
                self.assertIn(term, help_text)

    def test_confirmation_required(self):
        from docspec.driver import run

        with patch("subprocess.run") as proc, self.assertRaises(ValueError):
            run("sensitive", confirm=False)
        proc.assert_not_called()

    @unittest.skipIf(os.name == "nt", "fake executable is POSIX")
    def test_stdin_read_only_no_echo_on_failure_or_truncation(self):
        from docspec.driver import run

        with tempfile.TemporaryDirectory() as root:
            bin = Path(root) / "dsh"
            bin.write_text(
                """#!/usr/bin/env python3
import sys,os
assert 'headless' in sys.argv and 'read-only' in sys.argv and sys.argv[-1]=='-'
assert not os.listdir('.')
content=sys.stdin.read()
if content=='failure':
    sys.stderr.write('SECRET')
    sys.exit(12)
if content != 'empty':
    print(content)
""",
                encoding="utf8",
            )
            bin.chmod(stat.S_IRWXU)
            with patch.dict(os.environ, {"PATH": root + os.pathsep + os.environ["PATH"]}):
                self.assertEqual(run("无 shell $(false)", confirm=True).strip(), "无 shell $(false)")
                for text in ("failure", "empty"):
                    with self.assertRaises(ValueError) as error:
                        run(text, confirm=True)
                    self.assertNotIn("SECRET", str(error.exception))


class Batch(unittest.TestCase):
    def test_stale_and_partial_runs(self):
        from docspec import bench, driver

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            cases = root / "cases" / "x"
            cases.mkdir(parents=True)
            for name in ("original.md", "facts.md"):
                (cases / name).write_text("test", encoding="utf8")
            (cases / "case.json").write_text(
                json.dumps(dict(task="task", template="x", original="original.md", facts="facts.md")),
                encoding="utf8",
            )
            (cases / "holdout.json").write_text('{"rules":["keep"],"required":[]}', encoding="utf8")
            for kind in ("pack", "input"):
                (root / kind).mkdir()
            lab = root / "lab"
            bench.prepare(root, root / "cases", lab, inputs=lambda w, c: ("common", "raw", "new"))
            with patch.object(driver, "run", side_effect=["ok", ValueError("failure")]):
                with self.assertRaises(ValueError):
                    driver.batch(lab, "model", "config", True)
            self.assertTrue((lab / "answers/0001.txt").exists())
            with patch.object(driver, "run", return_value="done") as fake:
                with self.assertRaises(ValueError):
                    driver.batch(lab, "modelB", "config", True)
                fake.assert_not_called()
                driver.batch(lab, "model", "config", True)
                fake.assert_called_once()
            self.assertEqual((lab / "answers/0001.txt").read_text(encoding="utf8"), "ok")
            bench.blind(lab)
