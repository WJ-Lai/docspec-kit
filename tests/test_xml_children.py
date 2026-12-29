"""Negative examples for explicitly scoped direct-child checks."""

import json
import tempfile
import unittest
from pathlib import Path

from test_signals import advice, compile_items, rule_for_build

from docspec import lint, review, trial

OP = dict(kind="xml_children", tag="fig", sequence=["title", "image"], allow_more=False)
EXAMPLE = dict(
    format="xml", bad="<fig><title>甲</title></fig>", good="<fig><title>甲</title><image/></fig>"
)


def rule(**overrides):
    return dict(advice({**OP, **overrides}), formats=["xml"])


def hits(text, **overrides):
    return lint.lint(text, [rule(**overrides)], "xml")


def proposal(**overrides):
    return dict(
        rule_for_build(OP, [EXAMPLE]), formats=["xml"], text="图中按顺序放标题和图片", **overrides
    )


class Children(unittest.TestCase):
    def test_children_not_descendants_and_no_ad_hoc_approval(self):
        self.assertFalse(hits("<fig><title/><image/></fig>"))
        for bad in (
            "<fig/>",
            "<fig><image/><title/></fig>",
            "<fig><box><title/></box><image/></fig>",
            "<fig><title/><title/><image/></fig>",
            "<fig><![CDATA[<title/>]]><image/></fig>",
        ):
            self.assertEqual(len(hits(bad)), 1)
            issue = hits(bad)[0]
            self.assertEqual((issue["line"], issue["column"]), (1, 1))
            self.assertEqual((issue["probe"], issue["severity"]), ("xml_children", "warning"))
            self.assertIn("image", issue["suggestion"])
        bad = "<fig/>"
        self.assertFalse(lint.lint(bad, [], "xml"))
        self.assertFalse(lint.lint(bad, [rule()], "md"))
        self.assertEqual(lint.compare("", bad, [rule()], "xml")["manual"], ["xml_children"])

    def test_direct_namespaces_comments_declarations_and_rows(self):
        ok = (
            "<topic xmlns:s='urn:doc'><s:fig><!-- <image/> -->字<?pi ok?>"
            "<s:title/><s:image/></s:fig><p>&lt;fig/&gt;</p></topic>"
        )
        self.assertFalse(hits(ok))
        extra = ok.replace("</s:fig>", "\r\n   <s:image/>\r</s:fig>")
        self.assertEqual([(x["line"], x["column"]) for x in hits(extra)], [(2, 4)])
        self.assertEqual(len(hits("<fig><title><fig/></title><image/></fig>")), 1)
        nested = "<r>\n<fig>\n<fig/>\n</fig>\n</r>"
        self.assertEqual([x["line"] for x in hits(nested)], [2, 3])
        for invalid in ("<r><fig/>", "<!DOCTYPE fig><fig/>"):
            self.assertEqual([x["id"] for x in hits(invalid)], ["XML_PARSE"])
        self.assertFalse(hits("<f><v/><v/></f>", tag="f", sequence=["v", "v"]))

    def test_prefix_is_not_an_unordered_set(self):
        opt = dict(sequence=["title"], tag="section", allow_more=True)
        self.assertFalse(hits("<section><title/><q/><p/></section>", **opt))
        self.assertTrue(hits("<section><p/><title/></section>", **opt))
        self.assertTrue(hits("<section/>", **opt))
        self.assertEqual(len(hits("<section><title/><p/></section>", **dict(opt, allow_more=False))), 1)
        src = "<fig><title/><image/>" + "<extra/>" * 10000 + "</fig>"
        self.assertEqual(len(hits(src)), 1)
        self.assertLess(len(hits(src)[0]["sample"]), 500)

    def test_old_and_new_can_share_the_same_unchanged_opening_tag(self):
        old = "<r>\n<fig>\n<x/>\n</fig>\n</r>"
        same = old.replace("<fig>", "<p/>\n<fig>").replace("<x/>", "<x>正文</x>")
        result = lint.compare(old, same, [rule()], "xml")
        self.assertEqual([x["line"] for x in result["historical"]], [3])
        self.assertFalse(result["new"])
        changed = same.replace("<x>正文</x>", "<y/>")
        report = lint.compare(old, changed, [rule()], "xml")
        self.assertEqual((len(report["new"]), len(report["resolved"])), (1, 1))
        self.assertFalse(report["historical"])
        fixed = old.replace("<x/>", "<title/><image/>")
        self.assertEqual(len(lint.compare(old, fixed, [rule()], "xml")["resolved"]), 1)

    def test_refuse_invalid_schema_or_probe_interactions(self):
        lint.validate_check(rule()["check"])
        for change in [
            {"tag": "title|p"},
            {"tag": "*"},
            {"tag": "n:fig"},
            {"tag": "."},
            {"tag": True},
            {"sequence": "title"},
            {"sequence": []},
            {"sequence": [{}]},
            {"sequence": [""]},
            {"sequence": ["p"] * 17},
            {"sequence": ["../p"]},
            {"sequence": ["m:title"]},
            {"allow_more": 1},
            {"allow_more": "yes"},
            {"more": True},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                lint.validate_check(rule(**change)["check"])
        for change in (dict(xml_in=["fig"]), dict(when="table")):
            with self.assertRaises(ValueError):
                lint.validate_check(dict(rule()["check"], **change))
        with self.assertRaises(ValueError):
            lint.validate_check(
                {
                    "kind": "manual",
                    "probe": {"kind": "xml_children", "tag": "fig", "sequence": ["title"]},
                }
            )

    def test_compile_requires_approved_xml_scope_samples_and_one_sequence(self):
        good = proposal()
        self.assertEqual(len(compile_items([good])["rules"]), 1)
        for entry in (
            dict(good, formats=["xml", "md"]),
            dict(good, formats=["md"]),
            dict(good, examples=[]),
            {k: v for k, v in good.items() if k != "formats"},
            dict(good, examples=[dict(EXAMPLE, good="<fig/>")]),
            dict(good, examples=[dict(EXAMPLE, good="<p/>")]),
        ):
            with self.assertRaises(ValueError):
                compile_items([entry])
        clash = dict(
            good,
            text="图中仅保留标题",
            check=rule(sequence=["title"])["check"],
            examples=[dict(format="xml", bad="<fig/>", good="<fig><title/></fig>")],
        )
        with self.assertRaisesRegex(ValueError, "冲突|重复"):
            compile_items([good, clash])

    def test_trial_requires_the_target_parent_and_no_unrelated_changes(self):
        pack = compile_items([proposal()])

        def grade(fragment, correct, target=None, tail=""):
            head = "<r>示例\n"
            case = dict(
                id="struct",
                template="1",
                format="xml",
                kind="xml_children",
                before="",
                bad=head + fragment + "</r>",
                good=head + correct + tail + "</r>",
                target=target or fragment,
            )
            return trial._run_case(pack, case)["pass"]

        fragment = '<fig id="a&gt;b">\n<image/>\n</fig>'
        good = fragment.replace("<image/>", "<title/><image/>")
        self.assertTrue(grade(fragment, good))
        self.assertTrue(grade("<fig/>", "<fig><title/><image/></fig>"))
        self.assertFalse(grade(fragment, good, fragment.splitlines()[0]))
        self.assertFalse(grade(fragment, good, tail="<p/>"))
        self.assertFalse(grade(fragment, "<p/>"))
        self.assertFalse(grade(fragment, ""))
        self.assertFalse(grade(fragment, good.replace("a&gt;b", "x")))
        self.assertFalse(grade(good.replace("</fig>", "<image/></fig>"), good, "<image/></fig>"))
        self.assertTrue(grade(good.replace("</fig>", "<image/></fig>"), good))
        self.assertFalse(grade(EXAMPLE["bad"], EXAMPLE["good"]))

    def test_reject_new_warnings_from_partial_composition_only(self):
        before = "<fig>\n<title/>\n<!-- keep -->\n<image/>\n</fig>"
        after = "<fig>\n<title/><image id='n'/>\n<!-- keep -->\n\n</fig>"
        with tempfile.TemporaryDirectory() as root:

            def decide(folder, src, dst, values):
                review.review(src, dst, [rule()], "xml", folder)
                path = folder / "decisions.json"
                d = json.loads(path.read_bytes())
                self.assertEqual(len(values), len(d["decisions"]))
                d.update(decisions=dict(zip(d["decisions"], values)), manual_checked=True)
                path.write_text(json.dumps(d), encoding="utf8")
                return review.apply(src, [rule()], folder)

            tmp = Path(root)
            with self.assertRaisesRegex(ValueError, "重新|重审"):
                decide(tmp / "half", before, after, ["approve", "reject"])
            self.assertEqual(decide(tmp / "both", before, after, ["approve", "approve"]), after)
            self.assertEqual(decide(tmp / "seen", before, "<fig/>", ["approve"]), "<fig/>")
