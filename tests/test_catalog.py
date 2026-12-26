import json
import tempfile
import unittest
from pathlib import Path

from test_builder import dump, invoke


class Catalog(unittest.TestCase):
    def test_preview_matches_version_and_renders_untrusted_text(self):
        with tempfile.TemporaryDirectory() as root:
            w = Path(root) / "demo"
            invoke("demo", w)
            self.assertTrue((w / "proposal.html").exists())
            self.assertIn("两列", (w / "sample/设计说明.md").read_text(encoding="utf8"))
            prop = w / "proposal.json"
            data = json.loads(prop.read_bytes())
            first = data["items"]["part-0001"]
            first["notes"] = "</div><script>bad()</script>"
            dump(prop, data)
            preview = w / "v2.html"
            code = invoke("inspect", w, "--html", preview).strip().split()[-1]
            text = preview.read_text(encoding="utf8")
            for term in [
                code,
                "standards/writing.md",
                "guide",
                "practice",
                "unit_space",
                "&lt;script&gt;bad()",
                "GB",
                "人工",
                "Content-Security-Policy",
                "筛选",
                "模板",
                "出处",
                "例外",
            ]:
                self.assertIn(term, text)
            self.assertNotIn("<script>bad()", text)
            self.assertNotIn(str(w), text)
            self.assertNotIn(code, (w / "proposal.html").read_text(encoding="utf8"))
            invoke("inspect", w, "--html", preview, success=False)

    def test_attached_preview_may_not_be_public(self):
        with tempfile.TemporaryDirectory() as root:
            w = Path(root) / "demo"
            invoke("demo", w)
            p = w / "pack/docspec-writing/proposal.html"
            invoke("inspect", w, "--html", p, success=False)
            self.assertFalse(p.exists())
