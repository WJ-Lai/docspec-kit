"""Executable contracts for approved, offline documentation checks."""

import json
import unittest


def rule(kind, *, severity="error", **options):
    return {
        "id": kind,
        "severity": severity,
        "text": "核对 " + kind,
        "check": {"kind": kind, **options},
    }


CAP = rule("caption_end")
UNIT = rule("unit_space")
COMMA = rule("ascii_punct")
ATTR = rule("xml_attr", tag="image", attr="href")
HUMAN = rule("manual")
TERM = rule("forbid", term="旧称", severity="warning")


class LintTests(unittest.TestCase):
    def test_markdown_bom_preserves_fence_and_physical_columns(self):
        text = "\ufeff```sh\r\n4GB\r\n```\r\n大小 8GB。\r\n"
        hits = self.engine.lint(text, [UNIT])
        self.assertEqual([(h["line"], h["match"]) for h in hits], [(4, "8GB")])
        text = "\ufeff表 1 大小为 2GB。"
        hits = self.engine.lint(text, [UNIT, CAP])
        self.assertEqual([h["column"] for h in hits], [text.index("2GB") + 1, text.index("。") + 1])

    def setUp(self):
        from docspec import lint

        self.engine = lint

    def test_invalid_or_unknown_check_cannot_silently_pass(self):
        for check in [
            None,
            "manual",
            {},
            {"kind": []},
            {"kind": "regex", "pattern": ".*"},
            {"kind": "manual", "exec": "pass"},
            {"kind": "unit_space", "space": 1},
            {"kind": "unit_space", "units": []},
            {"kind": "unit_space", "units": [""]},
            {"kind": "unit_space", "units": "GB"},
            {"kind": "caption_end", "marks": ""},
            {"kind": "ascii_punct", "marks": "，"},
            {"kind": "forbid", "term": "\n"},
            {"kind": "xml_attr", "tag": "image"},
            {"kind": "xml_attr", "tag": "*", "attr": "id"},
        ]:
            with self.subTest(check=check), self.assertRaises(ValueError):
                self.engine.validate_check(check)
        with self.assertRaises(ValueError):
            self.engine.lint("内容", [], "pdf")
        with self.assertRaises(ValueError):
            self.engine.lint("内容", [rule("unknown")])

    def test_literal_disallow_is_not_a_pattern_or_a_set(self):
        finding = rule("forbid", term="a.*(b)", severity="warning")
        rows = self.engine.lint("aXXXb\r\na.*(b) a.*(b)", [finding])
        self.assertEqual([(r["line"], r["column"]) for r in rows], [(2, 1), (2, 8)])
        for row in rows:
            self.assertEqual(row["id"], "forbid")
            self.assertEqual(row["severity"], "warning")
            self.assertIn("a.*(b)", row["sample"])
            self.assertEqual(row["message"], finding["text"])

    def test_units_decimals_whitespace_boundaries_and_custom_direction(self):
        text = "有1GB至2.5MB，3  GB、4\tMB、5\u00a0GB。6 MB 7 GB SKU8GB 9GBps"
        rows = self.engine.lint(text, [UNIT])
        self.assertEqual([r["match"] for r in rows], ["1GB", "2.5MB", "3  GB", "4\tMB", "5\u00a0GB"])
        custom = rule("unit_space", space=False, units=["MiB", "B+"])
        rows = self.engine.lint("10 GB 5MiB 6 MiB 7 B+ 8 B", [custom])
        self.assertEqual([r["match"] for r in rows], ["6 MiB", "7 B+"])

    def test_md_captions_are_distinct_from_prose_and_heading_text(self):
        text = (
            "# 设置。\n请参见图 2。\n图像。\n图 2-1 设置。  \n表1：总览.\t\n"
            "**图 3 输入。**\nFigure 12: Setup.\n图1描述设置。\n表 2 无句号"
        )
        self.assertEqual([r["line"] for r in self.engine.lint(text, [CAP])], [4, 5, 6, 7])
        only = rule("caption_end", marks="。")
        self.assertEqual([r["line"] for r in self.engine.lint(text, [only])], [4, 6])

    def test_md_code_fences_inline_code_comments_ui_and_destinations(self):
        text = (
            "~~~text\n图 1 旧称,1GB。\n~~~\n````sh\n```\n旧称 2MB\n````\n"
            "    旧称,3MB\n ``旧称,`4GB` ``\n"
            "<!-- 旧称\n5GB --> <kbd>旧称,6MB</kbd>\n"
            "[链接](https://example.test/旧称?q=7GB) `旧称,8GB`\n"
            "图 2 输入`旧称,9GB。`\n图 3 输入`ok`。\n普通文字,10MB"
        )
        rows = self.engine.lint(text, [CAP, COMMA, UNIT, TERM])
        self.assertEqual([(r["line"], r["match"]) for r in rows], [(14, "。"), (15, ","), (15, "10MB")])

    def test_punctuation_checks_han_context_and_masks_urls(self):
        text = "English, OK! 中文,测试? 继续:完成! 1,024 请见https://example.test/路径?q=2GB。"
        self.assertEqual([r["match"] for r in self.engine.lint(text, [COMMA, UNIT])], [","])
        more = rule("ascii_punct", marks=",?!:")
        self.assertEqual([r["match"] for r in self.engine.lint(text, [more])], [",", "?", ":", "!"])

    def test_xml_multiple_titles_mixed_nodes_tail_entities_and_namespace(self):
        xml = """<book xmlns:f="urn:example">
<title>章题。</title>
<f:fig><f:title>目<b>录。</b>  </f:title></f:fig><fig><title>第二幅.</title></fig>
<table><title>测试<ph>内容</ph>&#x3002;
  </title></table>
<figure><title>操作。<uicontrol>旧称。</uicontrol></title></figure>
<caption><i>导出</i>。   </caption>
<p>说明。</p></book>"""
        rows = self.engine.lint(xml, [CAP, TERM], "xml")
        self.assertEqual(
            [(r["line"], r["match"]) for r in rows], [(3, "。"), (3, "."), (4, "。"), (7, "。")]
        )
        self.assertEqual(rows[2]["column"], xml.splitlines()[3].index("&") + 1)

    def test_xml_protected_nodes_and_attributes_do_not_hide_tails(self):
        xml = """<book title="旧称,1GB">
<!-- 旧称,2GB --><p><codeph>旧称,3MB</codeph><uicontrol><b>旧称,4GB</b></uicontrol>旧称,5GB</p>
<p><cmdname>旧称,6MB</cmdname><filepath>旧称,7MB</filepath>请看<ph>提</ph>示,8<b>GB</b>。</p>
<p>&amp;正文&#44;使用9MB。</p></book>"""
        rows = self.engine.lint(xml, [TERM, COMMA, UNIT], "xml")
        self.assertEqual(
            [(r["line"], r["match"]) for r in rows],
            [(2, "旧称"), (2, ","), (2, "5GB"), (3, ","), (3, "8GB"), (4, ","), (4, "9MB")],
        )
        self.assertEqual(rows[-1]["column"], xml.splitlines()[-1].index("9MB") + 1)

    def test_xml_resource_attributes_must_be_nonempty_on_every_node(self):
        xml = """<doc xmlns:x="urn:example">
<x:image x:href="valid.png"/>
<image href="  "/><x:image id="a"/>
<image alt="href='not-an-attribute'"/>
<!-- <image/> --><imagery/></doc>"""
        rows = self.engine.lint(xml, [ATTR], "xml")
        self.assertEqual([r["line"] for r in rows], [3, 3, 4])
        self.assertNotEqual(rows[0]["column"], rows[1]["column"])

    def test_bad_xml_and_external_or_internal_entities_fail_closed(self):
        for xml in (
            "<root><p>9GB</p>\n</wrong>",
            "<root>",
            "",
            '<!DOCTYPE r SYSTEM "https://example.invalid/schema"><r/>',
            '<!DOCTYPE r [<!ENTITY foo "1GB">]><r>&foo;</r>',
        ):
            with self.subTest(xml=xml):
                rows = self.engine.lint(xml, [UNIT], "xml")
                self.assertEqual([(r["id"], r["severity"]) for r in rows], [("XML_PARSE", "error")])
                self.assertGreaterEqual(rows[0]["line"], 1)
                self.assertNotIn("example.invalid", json.dumps(rows))

    def test_failed_draft_never_marks_old_problems_resolved(self):
        report = self.engine.compare("<p>2GB</p>", "<broken>", [UNIT, ATTR, HUMAN], "xml")
        self.assertEqual([r["id"] for r in report["new"]], ["XML_PARSE"])
        self.assertFalse(report["resolved"])
        self.assertEqual(report["manual"], ["unit_space", "xml_attr", "manual"])
        report = self.engine.compare("<broken>", "<broken>", [], "xml")
        self.assertEqual([r["id"] for r in report["new"]], ["XML_PARSE"])

    def test_no_baseline_and_unavailable_checks(self):
        report = self.engine.compare("", "<image/>", [ATTR, HUMAN], "xml")
        self.assertEqual([r["id"] for r in report["new"]], ["xml_attr"])
        self.assertFalse(report["resolved"])
        self.assertEqual(report["manual"], ["manual"])
        self.assertEqual(
            self.engine.compare("", "无须修改", [ATTR, HUMAN, UNIT]),
            {"new": [], "historical": [], "resolved": [], "manual": ["xml_attr", "manual"]},
        )

    def test_shifted_lines_and_repeated_issues_retain_multiplicity(self):
        old = "前言\r\n旧称 旧称\r\n正文\r\n旧称\r\n结束"
        new = "说明\n前言\n旧称 旧称\n正文\n旧称\n结束\n旧称"
        report = self.engine.compare(old, new, [TERM])
        self.assertEqual([r["line"] for r in report["historical"]], [3, 3, 5])
        self.assertEqual([r["line"] for r in report["new"]], [7])
        self.assertEqual(report["resolved"], [])
        json.dumps(report)

    def test_fixed_and_new_same_token_on_different_lines_do_not_cancel(self):
        old = "甲项 5GB\n中段不动\n乙项 5 GB"
        new = "甲项 5 GB\n中段不动\n乙项 5GB"
        report = self.engine.compare(old, new, [UNIT])
        self.assertFalse(report["historical"])
        self.assertEqual([r["line"] for r in report["resolved"]], [1])
        self.assertEqual([r["line"] for r in report["new"]], [3])

    def test_changed_line_maps_surviving_occurrence_without_hiding_new_one(self):
        old = "甲 5GB；乙 5GB；丙 5 GB"
        new = "甲 5 GB；乙 5GB；丙 5GB"
        report = self.engine.compare(old, new, [UNIT])
        self.assertEqual([r["column"] for r in report["resolved"]], [old.index("5GB") + 1])
        self.assertEqual([r["column"] for r in report["historical"]], [new.index("5GB") + 1])
        self.assertEqual([r["column"] for r in report["new"]], [new.rindex("5GB") + 1])

    def test_same_line_text_reclassified_when_code_fence_changes(self):
        report = self.engine.compare("```\n旧称\n```", "旧称", [TERM])
        self.assertEqual([r["id"] for r in report["new"]], ["forbid"])
        self.assertFalse(report["historical"])

    def test_moved_identical_line_cannot_cross_a_stable_heading(self):
        old = "# 甲\n旧称\n# 乙\n新称"
        new = "# 甲\n新称\n# 乙\n旧称"
        for before, after in [(old, new), (new, old)]:
            with self.subTest(before=before):
                report = self.engine.compare(before, after, [TERM])
                self.assertFalse(report["historical"])
                self.assertEqual(len(report["new"]), 1)
                self.assertEqual(len(report["resolved"]), 1)

    def test_insertions_can_shift_even_a_document_of_issues(self):
        report = self.engine.compare("5GB\n6GB", "新行\n5GB\n6GB", [UNIT])
        self.assertEqual([r["line"] for r in report["historical"]], [2, 3])
        self.assertFalse(report["new"])

    def test_xml_new_resource_id_does_not_inherit_previous_issue(self):
        report = self.engine.compare('<image id="old"/>', '<image id="new"/>', [ATTR], "xml")
        self.assertEqual([r["id"] for r in report["new"]], ["xml_attr"])
        self.assertEqual([r["id"] for r in report["resolved"]], ["xml_attr"])

    def test_md_inline_triple_backtick_is_not_an_open_fence(self):
        rows = self.engine.lint("```cmd 1GB``` 2GB\n3MB", [UNIT])
        self.assertEqual([r["match"] for r in rows], ["2GB", "3MB"])

    def test_multiple_xml_captions_swapping_the_same_error_on_one_line(self):
        old = "<doc><fig><title>甲。</title></fig><fig><title>乙</title></fig></doc>"
        new = "<doc><fig><title>甲</title></fig><fig><title>乙。</title></fig></doc>"
        report = self.engine.compare(old, new, [CAP], "xml")
        self.assertEqual([r["column"] for r in report["new"]], [new.index("。") + 1])
        self.assertEqual([r["column"] for r in report["resolved"]], [old.index("。") + 1])
