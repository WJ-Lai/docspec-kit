"""Corpus-scale company-neutral fixtures and late acceptance regressions."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_builder import dump, invoke


class Scale(unittest.TestCase):
    def test_equal_visible_xml_caption_keeps_old_status(self):
        from docspec.lint import compare

        original = "<fig><title>查看<ph>资源</ph>&#x3002;</title></fig>"
        edited = original.replace("&#x3002;", "。")
        rules = [dict(id="c", text="图题", severity="error", check={"kind": "caption_end"})]
        self.assertEqual(len(compare(original, edited, rules, "xml")["historical"]), 1)
        self.assertEqual(len(compare(original, edited.replace("资源", "用量"), rules, "xml")["new"]), 1)

    def test_experiment_rejects_unknown_format(self):
        from docspec import bench

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            dump(
                path / "case.json",
                dict(task="x", template="y", format="xhtml", original="orig", facts="f"),
            )
            dump(path / "holdout.json", dict(rules=["a"], required=[]))
            for name in ("orig", "f"):
                (path / name).write_bytes(b"text")
            with self.assertRaises(ValueError):
                bench._case(path)

    def test_four_standards_24_examples_with_interrupted_batch(self):
        import json

        from docspec import driver, pipeline

        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            work = Path(folder) / "private"
            invoke("init", work)
            for key, n in [("standards", 4), ("templates", 24)]:
                for i in range(n):
                    (work / "input" / key / f"{key}-{i}.md").write_text(
                        f"{key}{i} 原文", encoding="utf8"
                    )
            pipeline.prepare(work)
            jobs = json.loads((work / "extract/manifest.json").read_bytes())["jobs"]
            responses = []
            for job in jobs:
                quote = job["key"].replace("-", "")
                if job["kind"] == "standard":
                    data = {
                        "rules": [
                            dict(
                                quote=quote,
                                text="检查" + quote,
                                scope="正文",
                                exceptions="无",
                                severity="warning",
                                check={"kind": "manual"},
                            )
                        ]
                    }
                else:
                    data = dict(quote=quote, purpose=quote, advice=["写法" + quote], sections=["结构"])
                responses.append(json.dumps(data))
            with patch.object(driver, "run", side_effect=responses[:10] + [ValueError("断开")]):
                with self.assertRaises(ValueError):
                    driver.extract(work, True, 60)
            with patch.object(driver, "run", side_effect=responses[10:]) as retry:
                driver.extract(work, True, 60)
                self.assertEqual(retry.call_count, 18)
            pipeline.collect(work)
            pack = pipeline.inspect(work)
            self.assertEqual(len(pack["rules"]), 4)
            self.assertEqual(len(pack["templates"]), 24)
            pipeline.build(work, pack["proposal_sha"][:16])
            case = dict(task="写作", original="", facts="事实说明", template="templates-5", format="md")
            _, raw, compiled = pipeline.experiment_inputs(work, case)
            self.assertIn("templates23", raw)
            self.assertNotIn("templates23", compiled)
            self.assertIn("写法templates5", compiled)
