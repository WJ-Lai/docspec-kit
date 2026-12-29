"""Audit the replay, including apparent ties, missed cases and unfavourable outcomes."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
SCRIPT = KIT / "examples/xml/audit.py"


class AuditReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "审阅 结果"

    def run_replay(self, code=0, script=SCRIPT):
        p = subprocess.run(
            [sys.executable, "-B", script, self.out],
            capture_output=True,
            text=True,
            cwd=self.root,
            timeout=70,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(p.returncode, code, p.stdout[-400:] + p.stderr[-400:])
        self.assertNotIn("Traceback", p.stderr)
        return p

    def test_replay_positions_not_just_averages(self):
        self.run_replay()
        result = json.loads((self.out / "scores.json").read_bytes())
        for name, n in [("mixed", 18), ("revision", 24), ("fresh", 16)]:
            record = result[name]
            self.assertEqual(len(record["rows"]), n)
            self.assertEqual(record["before"]["manual"], record["after"]["manual"])
            for arm in ("before", "after"):
                self.assertEqual(
                    record[arm]["correct"] + len(record[arm]["miss"]) + len(record[arm]["false"]), n
                )
        old = result["mixed"]
        for condition in ("S", "Y", "H"):
            self.assertEqual(old[condition]["correct"], 18)
            self.assertEqual(old[condition]["hits"], 24)
            self.assertEqual(old[condition]["extra"], 0)
        self.assertEqual(old["before"]["hits"], 7)
        self.assertEqual(old["after"]["hits"], 12)
        self.assertEqual(len(old["after"]["miss"]), 4)
        self.assertEqual(result["revision"]["after"]["hits"], 11)
        self.assertEqual(len(result["revision"]["after"]["miss"]), 1)
        page = (self.out / "index.html").read_text(encoding="utf8")
        for t in ("人工核对", "退回率", "T10", "S05", "原稿", "拟稿", "新题", "同系列", "24", "回归"):
            self.assertIn(t, page)
        self.assertIn("&lt;topic", page)
        self.assertNotIn("<topic", page)
        self.assertNotIn("<script", page)
        self.assertNotIn(str(self.root), page)
        self.assertFalse(list(self.out.rglob("compiled.json")))
        self.assertFalse(list(self.out.rglob("decisions.json")))
        self.run_replay(2)

    def test_tampered_inputs_in_a_copy(self):
        root = self.root / "软件"
        shutil.copytree(KIT / "docspec", root / "docspec", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(
            SCRIPT.parent, root / "examples/xml", ignore=shutil.ignore_patterns("__pycache__")
        )
        path = root / "examples/xml/audit.json"
        path.write_text("{}", encoding="utf8")
        res = self.run_replay(2, path.with_name("audit.py"))
        self.assertIn("存档", res.stderr)
        self.assertFalse(self.out.exists())

    def test_position_scoring(self):
        code = """from audit import score
ref=[{'line':4,'rule':'03.2'}]
bad=[{'line':7,'rule':'03.2'}]
rows=[{'id':k,'gold':v,'A':p} for k,v,p in [
('a',ref,bad),('b',ref,[]),('c',[],bad),('d',[],[]),('e',ref,ref)]]
s=score(rows,'A')
assert s['correct']==3 and s['miss']==['b'] and s['false']==['c']
assert s['hits']==1 and s['lost']==2 and s['extra']==2
try:
    score(rows+[rows[0]],'A')
except ValueError:
    pass
else:
    raise ValueError('counted a duplicate')
"""
        p = subprocess.run(
            [sys.executable, "-B", "-c", code], cwd=SCRIPT.parent, capture_output=True, text=True
        )
        self.assertEqual(p.returncode, 0, p.stderr)
