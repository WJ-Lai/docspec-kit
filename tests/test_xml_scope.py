"""Try to turn explicitly local XML requirements into global false alarms."""

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from docspec import lint, pipeline

SRC = Path(__file__).resolve().parents[1] / "examples/xml"


def rule(check=None, **options):
    qty = {"kind": "unit_gap", "units": ["GB"]}
    check = {"kind": "manual", "probe": qty} if check is None else check
    return dict(
        id="G",
        text="空隙",
        severity="error",
        templates=["*"],
        formats=["xml"],
        check={**check, "xml_in": ["p", "entry"], **options},
    )


class XMLScope(unittest.TestCase):
    def test_nested_caption_blocks_keep_distinct_scopes_and_one_title_end(self):
        outer = dict(rule({"kind": "forbid", "term": "旧名"}, xml_in=["caption", "title"]), id="outer")
        inner = dict(rule({"kind": "forbid", "term": "旧名"}, xml_in=["p"]), id="inner")
        global_rule = dict(inner, id="global", check={"kind": "forbid", "term": "旧名"})
        punctuation = dict(inner, id="end", check={"kind": "caption_end", "marks": "。"})
        for box in ("caption", "title"):
            xml = f"<fig><{box}>旧名<p>旧<b>名</b> 8GB。</p>备注<code>旧名</code>。</{box}></fig>"
            items = lint.lint(xml, [outer, inner, global_rule, punctuation, rule()], "xml")
            self.assertCountEqual(
                [x["id"] for x in items], ["outer", "inner", "G", "end", "global", "global"]
            )
            self.assertEqual(
                [x["column"] for x in items if x["id"] == "inner"], [xml.index("旧<b>") + 1]
            )
            self.assertEqual([x["column"] for x in items if x["id"] == "end"], [xml.rindex("。") + 1])
        doc = "<caption><p>旧名</p></caption>"
        self.assertEqual([x["id"] for x in lint.lint(doc, [inner, outer], "xml")], ["inner"])

    def test_no_scope_drift_across_namespaces_inline_text_and_mixed_content(self):
        src = """<topic xmlns:d="urn:doc">
<title>选择 32GB 档位</title>
<d:p id="9GB">大小 2<b>GB</b>，示例 <code>3GB</code>。</d:p>
<p>1GB<aside>4GB</aside>5GB</p>
<entry>容量 7GB。</entry>8GB
</topic>"""
        hits = lint.lint(src, [rule()], "xml")
        self.assertEqual([x["match"] for x in hits], ["2GB", "1GB", "5GB", "7GB"])
        self.assertTrue(all(x["severity"] == "warning" for x in hits))
        self.assertEqual(hits[0]["line"], 3)
        self.assertFalse(lint.lint("1GB", [rule()], "md"))
        original = rule()
        del original["check"]["xml_in"]
        self.assertIn("32GB", [h["match"] for h in lint.lint(src, [original], "xml")])

    def test_scope_changes_and_history(self):
        base = "<topic>\n<title>每晚 21：15 封卷</title>\n<p>容量 2GB</p>\n</topic>"
        new = base.replace("</topic>", "<entry>容量 32GB</entry>\n</topic>")
        time = dict(rule({"kind": "manual", "probe": {"kind": "time_colon"}}), id="T")
        diff = lint.compare(base, new, [rule(), time], "xml")
        self.assertEqual([x["match"] for x in diff["historical"]], ["2GB"])
        self.assertEqual([x["match"] for x in diff["new"]], ["32GB"])
        self.assertCountEqual(diff["manual"], ["T", "G"])
        self.assertEqual(len(lint.compare(base, base.replace("title", "p"), [time], "xml")["new"]), 1)

    def test_scoped_word_never_globalized_in_prose_or_in_guidance(self):
        r = rule({"kind": "forbid", "term": "抢先"}, xml_in=["p", "title"])
        text = "<topic><title>抢先</title><p>抢<b>先</b><code>抢先</code></p><desc>抢先</desc></topic>"
        self.assertEqual(len(lint.lint(text, [r], "xml")), 2)
        payload = pipeline.guidance(
            dict(templates={"g": []}, rules=[r]),
            "g",
            dict(task="禁用抢先", facts="", original=text, format="xml"),
        )
        hints = json.loads(payload)["正文提示（节选，完整机械检查在本地运行）"]
        self.assertEqual(len(hints), 1)
        self.assertIn("p", hints[0])
        self.assertIn("title", hints[0])

    def test_reject_accidental_global_scope_and_invalid_combinations(self):
        for value in [
            [],
            None,
            "p",
            ["p", "p"],
            ["#text"],
            ["a:b"],
            ["*"],
            ["p/entry"],
            ["code"],
            ["ph"],
            [[]],
            ["p"] * 50,
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                lint.validate_check(rule(xml_in=value)["check"])
        for check in [
            {"kind": "manual"},
            {"kind": "manual", "probe": {"kind": "heading_end", "marks": "。"}},
            {"kind": "caption_end"},
            {"kind": "xml_attr", "tag": "image", "attr": "href"},
            {"kind": "manual", "probe": 12},
        ]:
            with self.subTest(check=check), self.assertRaises(ValueError):
                lint.validate_check(rule(check)["check"])

    def test_scope_requires_explicit_xml_and_versioned_prompts(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            for name in ["standards", "templates"]:
                shutil.copytree(SRC / name, w / "input" / name)
            manifest, chunks = pipeline.plan(w, 12000)
            self.assertEqual(manifest["version"], 4)
            self.assertIn("xml_in", chunks["part-0001"][0])
            self.assertNotIn("xml_in", pipeline.plan(w, 12000, version=3)[1]["part-0001"][0])
            frozen = json.loads((SRC / "answers.json").read_bytes())["responses"]
            items = copy.deepcopy(frozen)
            proposal = dict(source_sha=manifest["source_sha"], items=items)
            r = next(
                r
                for r in items["part-0001"]["rules"]
                if r["check"].get("probe", {}).get("kind") == "unit_gap"
            )
            r["check"]["xml_in"] = ["p", "entry"]
            r["formats"] = ["xml"]
            pipeline.compile_review(proposal, manifest, chunks)
            r["formats"] = ["md", "xml"]
            with self.assertRaisesRegex(ValueError, "格式"):
                pipeline.compile_review(proposal, manifest, chunks)
            r["formats"] = ["xml"]
            r["check"]["xml_in"] = ["title"]
            with self.assertRaisesRegex(ValueError, "examples"):
                pipeline.compile_review(proposal, manifest, chunks)
