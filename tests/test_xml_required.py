"""A required direct child is an existence check, not an inferred content model."""

import unittest

from test_signals import advice, compile_items, rule_for_build
from test_xml_children import rule

from docspec import lint, trial

ONE = dict(kind="xml_required", tag="section", one_of=["p", "fig", "table"])
EXAMPLE = dict(format="xml", bad="<section/>", good="<section><p/></section>")


def required(**changes):
    return dict(advice({**ONE, **changes}), formats=["xml"])


class Required(unittest.TestCase):
    def test_presence_is_not_order_or_body_text(self):
        r = required()
        for x in (
            "<section><p/></section>",
            "<section><title/><fig/></section>",
            "<d:section xmlns:d='urn:d'><d:table/></d:section>",
            "<section>" + "<other/>" * 1000 + "<p/></section>",
        ):
            self.assertFalse(lint.lint(x, [r], "xml"))
        for x in (
            "<section/>",
            "<section>p<table1/></section>",
            "<section><!-- <fig/> --><note><p/></note></section>",
            "<section><title><![CDATA[<p/>]]></title></section>",
        ):
            (hit,) = lint.lint(x, [r], "xml")
            self.assertEqual(
                (hit["probe"], hit["severity"], hit["line"]), ("xml_required", "warning", 1)
            )
            self.assertIn("fig", hit["suggestion"])
        self.assertFalse(lint.lint("<section/>", [r], "md"))
        self.assertFalse(lint.lint("<p/>", [r], "xml"))

    def test_prefix_and_presence_can_both_apply(self):
        rows = [rule(tag="section", sequence=["title"], allow_more=True), required()]
        old = "<r>\n<section>\n<title/>\n</section>\n</r>"
        now = old.replace("<title/>", "<title/><section><p/></section>")
        result = lint.compare(old, now, rows, "xml")
        self.assertEqual([h["probe"] for h in result["new"]], ["xml_children"])
        self.assertEqual([h["probe"] for h in result["historical"]], ["xml_required"])
        good = old.replace("<title/>", "<title/><p/>")
        self.assertFalse(lint.lint(good, rows, "xml"))

    def test_preserve_explicit_figure_and_table_filters(self):
        a = rule()
        a["check"]["when"] = "figure"
        b = required(tag="tbody", one_of=["row"])
        b["check"]["when"] = "table"
        rows = [a, b]
        self.assertEqual(lint.compare("", "<p/>", rows, "xml")["manual"], [])
        empty = "<r xmlns:a-b='urn:test'><a-b:tbody/></r>"
        report = lint.compare("", empty, rows, "xml")
        self.assertEqual(report["manual"], [b["id"]])
        self.assertEqual(len(report["new"]), 1)
        self.assertEqual(lint.compare("<fig/>", "<p/>", rows, "xml")["manual"], [a["id"]])
        for bad in (
            dict(b["check"], when="figure"),
            dict(a["check"], when="parameter"),
            dict(b["check"], xml_in=["tbody"]),
        ):
            with self.assertRaises(ValueError):
                lint.validate_check(bad)

    def test_validate_configuration_and_examples(self):
        lint.validate_check(required()["check"])
        for wrong in ([""], ["a"] * 2, [], ["x:y"], True, "row", [None], [f"x{n}" for n in range(17)]):
            with self.assertRaises(ValueError):
                lint.validate_check(required(one_of=wrong)["check"])
        item = dict(rule_for_build(ONE, [EXAMPLE]), formats=["xml"])
        pack = compile_items([item])
        for wrong in (dict(item, formats=["md", "xml"]), dict(item, examples=[])):
            with self.assertRaises(ValueError):
                compile_items([wrong])
        with self.assertRaisesRegex(ValueError, "冲突|重复"):
            compile_items([item, dict(item, text="其他要求")])
        bad = "<section><title/></section>"
        case = dict(
            id="presence",
            format="xml",
            template="1",
            kind="xml_required",
            before="",
            bad=bad,
            target=bad,
            good=bad.replace("</section>", "<p/></section>"),
        )
        self.assertTrue(trial._run_case(pack, case)["pass"])
        self.assertFalse(trial._run_case(pack, dict(case, good="<p/>"))["pass"])
