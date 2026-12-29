"""Counterexamples for advisory checks. The examples are artificial."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from test_builder import RULE, TEMPLATE, dump, invoke

from docspec import lint, pipeline


def advice(probe, label=None):
    return dict(
        RULE,
        id=label or probe["kind"],
        text="核对本条",
        check=dict(kind="manual", probe=probe),
    )


NUMBER = advice(dict(kind="quantity_group", min_digits=5))
UNIT = advice(dict(kind="unit_gap", units=["GB", "MB", "ms", "s", "KiB"]))
HEADING = advice(dict(kind="heading_end", marks="。；：，"))
TIME = advice(dict(kind="time_colon"))
DROP = advice(dict(kind="drop_multiple"))
PUNCT = advice(dict(kind="ascii_punct", marks=",;:"))
FIXTURE = dict(format="md", bad="上限为 5GB。", good="上限为 5 GB，命令 `x=5GB`。")


def matches(source, *rules, fmt="md"):
    return [x["match"] for x in lint.lint(source, list(rules), fmt)]


def compile_items(rules):
    jobs = [
        dict(id=str(i), file=f"{i}.md", key=str(i), first=1, last=1, kind=kind)
        for i, kind in enumerate(("standard", "template"))
    ]
    manifest = dict(jobs=jobs, source_sha="s")
    proposal = dict(items={"0": dict(rules=rules), "1": TEMPLATE}, source_sha="s")
    return pipeline.compile_review(
        proposal, manifest, dict.fromkeys(["0", "1"], ("", "安装演示 " + RULE["quote"]))
    )


def rule_for_build(probe=None, examples=None):
    return dict(
        RULE,
        formats=["md"],
        check=dict(kind="manual", probe=probe or UNIT["check"]["probe"]),
        examples=[FIXTURE] if examples is None else examples,
    )


class Signals(unittest.TestCase):
    def test_coincident_quantity_and_unit_require_same_value_decision(self):
        for text in ["默认值：50000GB", "| 默认值 | 50000GB |", "<p>默认值：50000GB</p>"]:
            items = lint.lint(text, [NUMBER, UNIT], "xml" if text.startswith("<") else "md")
            self.assertEqual(len(items), 2)
            self.assertTrue(all(r.get("verify_value") for r in items))

    def test_switching_the_role_of_a_value_rechecks_it(self):
        for fmt in ("md", "xml"):
            tag = "<p>{}</p>" if fmt == "xml" else "{}"
            a, b = tag.format("默认值：8GB"), tag.format("缓存为 8GB。")
            for left, right in ((a, b), (b, a)):
                result = lint.compare(left, right, [UNIT], fmt)
                self.assertEqual([h["match"] for h in result["new"]], ["8GB"])
                self.assertEqual(result["historical"], [])

    def test_pack_with_no_xml_rules_cannot_appear_fully_checked(self):
        from docspec import review

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "review"
            pack = compile_items([rule_for_build()])
            prompt = pipeline.guidance(
                pack, "1", dict(original="", facts="", task="新章", format="xml")
            )
            self.assertIn("没有适用规则", prompt)
            result = review.review("<p/>", "<p>正文</p>", pack["rules"], "xml", p, pack_sha="sample")
            self.assertTrue(any("没有适用规则" in text for text in result["manual"]))
            self.assertIn("没有适用规则", (p / "review.html").read_text(encoding="utf8"))
            self.assertFalse(json.loads((p / "decisions.json").read_bytes())["manual_checked"])

    def test_value_checks_grouped_separately_from_specific_suggestions(self):
        from docspec import review

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "review"
            review.review("", "默认值：2GB\n容量为 8GB。", [UNIT], "md", p)
            text = (p / "review.html").read_text(encoding="utf8")
            self.assertIn("先确认取值含义 · 1", text)
            self.assertIn("8 GB", text)
            self.assertNotIn("2 GB", text)
            self.assertIn("完整人工核对清单", text)

    def test_new_extractions_do_not_silently_activate_partial_punctuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "w"
            invoke("init", w)
            phrase = "中文逗号一般应全角。"
            (w / "input/standards/x.md").write_text(phrase, encoding="utf8")
            (w / "input/templates/book.md").write_text(TEMPLATE["quote"], encoding="utf8")
            invoke("prepare", w)
            version = json.loads((w / "extract/manifest.json").read_bytes())["version"]
            self.assertEqual(version, 4)
            self.assertIn(
                "默认不启用", (w / "extract/prompts/part-0001.txt").read_text(encoding="utf8")
            )
            self.assertNotIn("默认不启用", pipeline.plan(w, 12000, version=2)[1]["part-0001"][0])
            r = dict(
                rule_for_build(
                    {"kind": "ascii_punct", "marks": ","},
                    [dict(format="md", bad="甲,乙", good="甲，乙")],
                ),
                quote=phrase,
                text=phrase,
            )
            original = w / "extract/responses/part-0001.json"
            dump(original, dict(rules=[r]))
            dump(w / "extract/responses/part-0002.json", TEMPLATE)
            self.assertIn("标点", invoke("collect", w))
            pack = pipeline.inspect(w)
            self.assertEqual(pack["rules"][0]["check"], {"kind": "manual"})
            self.assertNotIn("examples", pack["rules"][0])
            self.assertIn("ascii_punct", str(pack["notes"]))
            self.assertEqual(json.loads(original.read_bytes())["rules"][0], r)
            revised = json.loads((w / "proposal.json").read_bytes())
            revised["items"]["part-0001"]["rules"][0] = r
            dump(w / "proposal.json", revised)
            self.assertIn("probe", pipeline.inspect(w)["rules"][0]["check"])
            self.assertNotEqual(pack["proposal_sha"], pipeline.inspect(w)["proposal_sha"])

    def test_config_defaults_have_different_evidence_from_prose(self):
        for s in [
            "+ 默认值: 8MB",
            " - 默认：3ms",
            "  1. 默认值：**25GB**",
            "缺省值: 0.5s",
            "预设值：20000",
            "默认值：50000",
            "| 默认值 | 25GB |",
            "<p>默认值：6GB</p>",
        ]:
            with self.subTest(s=s):
                hits = lint.lint(s, [UNIT, NUMBER], "xml" if s.startswith("<") else "md")
                self.assertEqual(len(hits), 1)
                self.assertTrue(hits[0]["verify_value"])
                self.assertEqual(hits[0]["severity"], "warning")
                self.assertIn("配置原值", hits[0]["suggestion"])
                self.assertNotIn("8 MB", hits[0]["suggestion"])
        for s in [
            "每台实例的默认值是 6GB。",
            "- 默认值为 6GB，建议按需调整。",
            "- 默认：6GB，不支持并发修改。",
            "| 每月赠送 | 6GB |",
            "命令 `DB=5GB` 之外还有 6GB。",
        ]:
            with self.subTest(s=s):
                self.assertEqual(matches(s, UNIT), ["6GB"])
                self.assertFalse(lint.lint(s, [UNIT])[0].get("verify_value"))
        self.assertEqual(matches("默认值：5GB", dict(RULE, id="hard")), ["5GB"])
        self.assertEqual(matches("默认值：`5GB`", UNIT), [])

    def test_markup_is_not_a_chinese_punctuation_defect(self):
        rule = advice(dict(kind="ascii_punct", marks=",;:!?."))
        s = "单击![示意图](img.png)后继续,确认。\\n若选中&amp;符号，则保留&#62;原文和&#x3e;示例。".replace(
            "\\n", "\n"
        )
        self.assertEqual(matches(s, rule), [","])
        self.assertEqual(
            matches("重复...内容。普通冒号: 核对!保留? 续写;下一步。", rule), [":", "!", "?", ";"]
        )
        self.assertEqual(matches("普通正文! 明确结束.", rule), ["!", "."])
        self.assertEqual(matches("计算 A&B;不属于真实转义。", rule), [";"])
        self.assertEqual(matches("<p>标记![说明]。</p>", rule, fmt="xml"), ["!"])
        hard = dict(RULE, id="hard", check={"kind": "ascii_punct", "marks": "!"})
        self.assertEqual(matches("单击![示意图](img.png)。", hard, rule), ["!"])

    def test_escaped_end_of_range_vs_real_paths(self):
        self.assertEqual(matches(r"范围是\[0, 3GB\]，常规 5MB\~8MB。", UNIT), ["3GB", "5MB", "8MB"])
        self.assertEqual(matches(r"文件 3GB\folder 和 D:\5MB\back。", UNIT), [])
        self.assertEqual(matches("<p>例如 8GB\\~记录。</p>", UNIT, fmt="xml"), [])

    def test_aligned_nested_prose_is_advisory_only(self):
        s = "2.  设置\\n    -   配额说明\\n\\n        容量为 8GB。\\n\\n            示例为 9GB。".replace(
            "\\n", "\n"
        )
        self.assertEqual(matches(s, UNIT), ["8GB"])
        self.assertEqual(matches(s, dict(RULE, id="hard")), [])
        self.assertEqual(matches("- 示例\\n\\n    使用 6GB。".replace("\\n", "\n"), UNIT), [])

    def test_emphasis_and_quantities_do_not_exempt_identifiers(self):
        s = "本月处理 **52506** 条，低峰消耗 __25MB__，工单 **31752**，端口 **64430**。"
        out = lint.lint(s, [NUMBER, UNIT])
        self.assertEqual([r["match"] for r in out], ["52506", "25MB"])
        self.assertEqual([r["column"] for r in out], [s.index("52506") + 1, s.index("25MB") + 1])
        self.assertEqual(
            matches("项目 ID __10008__，标识符 Job__25MB__，`**50320** 条`。", NUMBER, UNIT), []
        )
        self.assertEqual(
            matches("**上限**为 24061，队列并发数小于 55555。", NUMBER), ["24061", "55555"]
        )

    def test_comparison_and_ranges_need_count_evidence(self):
        for s in [
            "单批大小 | 可用 | 2000～30000",
            "节点数量在 20 至 30000 之间。",
            "行数若大于 30000 则中止。",
            "<p>记录数小于 <b>30000</b> 时可继续。</p>",
        ]:
            with self.subTest(s=s):
                self.assertEqual(
                    matches(s, NUMBER, fmt="xml" if s.startswith("<") else "md"), ["30000"]
                )
        for s in [
            "端口号大于 48211。",
            "编号 11200～81019。",
            "工单号小于 88531。",
            "数量不足，端口范围为 2000～55000。",
            "运行次数不足，ID 是 81937。",
        ]:
            with self.subTest(s=s):
                self.assertEqual(matches(s, NUMBER), [])

    def test_summary_measurements_and_assignments(self):
        self.assertEqual(matches("- Read latency = 4.25ms，估算值仅供参考。", UNIT), ["4.25ms"])
        self.assertEqual(matches("Set timeout = 4.25ms，latency = 5ms，x.y = 7ms。", UNIT), [])
        self.assertEqual(matches("`Read latency = 4.25ms`", UNIT), [])

    def test_protected_nested_lists_stay_out_of_observations(self):
        for marker in [
            "<!--\n      - 5GB\n  -->",
            "<code>\n      - 5GB\n  </code>",
            "\n    ```sh\n      - 5GB\n    ```",
            "\n    ~~~\n      - 5GB\n    ~~~",
        ]:
            with self.subTest(marker=marker):
                text = "- 示例 " + marker + "\n\n正文 8GB。"
                self.assertEqual(matches(text, UNIT), ["8GB"])

    def test_rate_before_chinese_prose_is_not_a_path(self):
        self.assertEqual(
            matches("速率为 8GB/s时，样例为 2GB/min左右。文件 8GB/sys。", UNIT), ["8GB", "2GB"]
        )

    def test_review_visible_markdown_titles_even_with_literal_or_link(self):
        self.assertEqual(matches("# [设置。](target)\n## [设置。](abc)`code`", HEADING), ["。"])
        self.assertEqual(len(lint.compare("# 配置 `A`。", "# 配置 `B`。", [HEADING])["new"]), 1)
        self.assertEqual(matches("# 设置。 `foo`", HEADING), [])

    def test_advisory_scope_cannot_obscure_other_hard_checks(self):
        hard = [
            dict(RULE, id="unit"),
            dict(RULE, id="label", check={"kind": "forbid", "term": "参数_"}),
        ]
        for text in [
            "# 参数_",
            "- 示例\n\n      - <code>\n\n正文 5GB。",
            "- 示例\n\n     - <!--\n\n正文 5GB。",
        ]:
            for rules in (hard, hard + [HEADING]):
                with self.subTest(text=text):
                    self.assertEqual(len(lint.lint(text, rules)), 1)

    def test_advisory_anchors_do_not_move_errors_across_sections(self):
        old = "# 主机\n默认容量 5GB。\n# 备机。"
        new = "# 主机\n# 备机。\n默认容量 5GB。"
        hard = dict(RULE, id="strict")
        base = lint.compare(old, new, [hard])
        self.assertEqual(len(base["new"]), 1)
        extended = lint.compare(old, new, [HEADING, hard])
        for key in ("new", "historical", "resolved"):
            self.assertEqual([r for r in extended[key] if r["id"] == "strict"], base[key])

    def test_historical_pair_cannot_match_a_different_object(self):
        old = "备机不限制\n主机额度 5GB。"
        new = "备机额度 5GB。"
        self.assertEqual(len(lint.compare(old, new, [UNIT])["new"]), 1)
        for x, y, fmt in [
            ("| 节点 B | 不限制 |\n| 节点 A | 5GB |", "| 节点 B | 5GB |", "md"),
            (
                '<d>\n<p id="b">不限</p>\n<p id="a">容量 5GB。</p>\n</d>',
                '<d>\n<p id="b">容量 5GB。</p>\n</d>',
                "xml",
            ),
        ]:
            with self.subTest(fmt=fmt):
                self.assertEqual(len(lint.compare(x, y, [UNIT], fmt)["new"]), 1)

    def test_ports_files_and_versions_with_quantity_like_context(self):
        value = "访问 10.0.0.1:12345 连接服务。主机 nodeA:12345 连接服务。至少 20241001 版。"
        self.assertFalse(matches(value, NUMBER))
        self.assertEqual(matches("上限:12345 条。", NUMBER), ["12345"])
        self.assertFalse(matches("软件包 4GB.zip，路径 5GB/a。", UNIT))
        self.assertEqual(matches("传输率是 4GB/s。时间为 7ms。", UNIT), ["4GB", "7ms"])

    def test_conditional_guide_recognizes_caption_markers(self):
        for trigger, mark in [
            ("table", "表题应保持简洁。"),
            ("table", "## Table 1. Configuration"),
            ("figure", "## Figure 1. Architecture"),
        ]:
            rule = dict(RULE, id="x", check={"kind": "manual", "when": trigger})
            self.assertEqual(lint.compare("", mark, [rule])["manual"], ["x"])

    def test_markdown_closing_syntax_does_not_apply_to_xml_titles(self):
        self.assertEqual(matches("<doc><title>警示。 ###</title></doc>", HEADING, fmt="xml"), [])
        self.assertEqual(matches("# 警示。 ###", HEADING), ["。"])
        self.assertEqual(matches("# 名称" + " " * 600 + "准确。", HEADING), ["。"])

    def test_changing_only_the_example_does_not_create_a_second_check(self):
        rule = rule_for_build(
            {"kind": "time_colon"}, [dict(format="md", bad="当日 12：51", good="当日 12:51")]
        )
        other = dict(rule, examples=[dict(format="md", bad="当日 08：55", good="当日 08:55")])
        with self.assertRaisesRegex(ValueError, "重复"):
            compile_items([rule, other])

    def test_same_line_id_and_actual_count(self):
        text = "达到 87492 条，见 [#77320](https://example.org/issues/77320) 及 #32419。"
        self.assertEqual(matches(text, NUMBER), ["87492"])
        rows = lint.lint(text, [NUMBER])
        self.assertEqual(rows[0]["suggestion"], "87,492")
        self.assertEqual(rows[0]["column"], text.index("87492") + 1)
        self.assertEqual(rows[0]["severity"], "warning")
        self.assertEqual(rows[0]["probe"], "quantity_group")
        self.assertEqual(rows[0]["id"], NUMBER["id"])

    def test_digits_are_not_interchangeable_with_names_and_ports(self):
        text = (
            "端口号为 45001。编号 12345。ID: 82944。工单号：71232。"
            "日期 20250801。服务 abc-82379。访问 10.1.2.3:45112。版本 v8.1.24512。\n"
            "访问 /opt/jobs/12345/log。型号 ab123456，键 k_812345。正常 4096 个，已设 23,456 条。"
        )
        self.assertFalse(matches(text, NUMBER))
        self.assertEqual(matches("最多 12345 个，同时 20480 行。", NUMBER), ["12345", "20480"])
        self.assertFalse(
            matches("上限为 54321 个。", advice(dict(kind="quantity_group", min_digits=6)))
        )

    def test_unit_uses_whole_value_never_a_substring(self):
        body = (
            "使用 UTF8MB4、Model-4GB、SKU3GB 或 20GBps。公用 /data/8MB/f 与 https://x.test/7MB。\n"
            "正文上限为 120MB，另有 1.25GB。超时 20ms。支持 3\u00a0GB 和 4  GB。"
        )
        rows = lint.lint(body, [UNIT])
        self.assertEqual([r["match"] for r in rows], ["120MB", "1.25GB", "20ms"])
        self.assertEqual([r["suggestion"] for r in rows], ["120 MB", "1.25 GB", "20 ms"])
        self.assertTrue(all(r["line"] == 2 for r in rows))
        self.assertEqual(matches("SSLv3，utf8mb4，HostA4s，⾸次为 10s。", UNIT), ["10s"])

    def test_fixing_grouping_or_gap_does_not_hide_another_defect(self):
        self.assertCountEqual(matches("系统保留 12345GB容量。", UNIT, NUMBER), ["12345", "12345GB"])
        self.assertEqual(matches("系统保留 12,345GB容量。", UNIT, NUMBER), ["12,345GB"])
        self.assertEqual(matches("系统保留 12345 GB容量。", UNIT, NUMBER), ["12345"])
        self.assertEqual(matches("系统保留 12,345 GB容量。", UNIT, NUMBER), [])
        self.assertEqual(matches("保存 1,234.50GB，速率 12345GBps", UNIT, NUMBER), ["1,234.50GB"])

    def test_protected_text_keeps_nearby_quantities_visible(self):
        text = (
            "`命令 15GB`，批量 49001 条。<kbd>倒计时 20s</kbd> 正文 7MB。\n"
            "```sh\n记录共 24680 条。2MB\n```\n"
            "    命令 9GB\n\n- 建议\n"
            "      - 分批导入 12500 条，每次 5GB。\n"
            "说明[总计 28000 个](./12345/issue?out=6GB)。"
        )
        self.assertEqual(matches(text, NUMBER, UNIT), ["49001", "7MB", "12500", "5GB", "28000"])

    def test_indented_code_that_looks_like_a_list_is_not_prose(self):
        self.assertEqual(matches("说明\n\n    - 命令 12450 条，5GB\n", NUMBER, UNIT), [])
        self.assertEqual(matches("    - 5GB", dict(RULE, id="old")), [])

    def test_ambiguous_historical_pair_never_excuses_new_occurrences(self):
        old = "这里是旧文，包含 5GB。"
        out = lint.compare(old, "这里是甲文，包含 5GB。\n这里是乙文，包含 5GB。", [UNIT])
        self.assertEqual(len(out["new"]), 2)
        out = lint.compare(old, "这里只是附录\n这里是旧文，包含 5GB。新文本。", [UNIT])
        self.assertEqual(len(out["historical"]), 1)

    def test_semantic_list_in_legacy_does_not_change_hard_gates(self):
        self.assertEqual(matches("- a\n      - 6GB", dict(RULE, id="old")), [])

    def test_v1_prompt_reconstruction(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "private"
            invoke("init", w)
            (w / "input/standards/a.md").write_text(RULE["quote"], encoding="utf8")
            (w / "input/templates/book.md").write_text(TEMPLATE["quote"], encoding="utf8")
            manifest, chunks = pipeline.plan(w, 12000, version=1)
            self.assertNotIn("unit_gap", chunks["part-0001"][0])
            dump(w / "extract/manifest.json", manifest)
            (w / "extract/responses").mkdir()
            (w / "extract/prompts").mkdir()
            for name, (prompt, _) in chunks.items():
                (w / "extract/prompts" / (name + ".txt")).write_text(prompt, encoding="utf8")
            self.assertEqual(pipeline.verify(w)[0], manifest)

    def test_incremental_probes_retain_manual_duty_and_locations(self):
        old = "旧上限为 5GB，同机 8 GB。"
        out = lint.compare(old, "说明\n旧上限为 5GB，同机 8GB。", [UNIT, NUMBER])
        self.assertEqual(out["manual"], ["unit_gap", "quantity_group"])
        self.assertEqual([x["match"] for x in out["historical"]], ["5GB"])
        self.assertEqual([x["match"] for x in out["new"]], ["8GB"])
        self.assertEqual(lint.compare(old, old, [UNIT])["manual"], ["unit_gap"])

    def test_xml_mixed_text_attributes_entities_and_tails(self):
        text = (
            '<d xmlns:f="urn:test"><f:p id="12345">限额 2<b>4</b>GB，正文 25&#48;00 个。'
            "<codeph>25GB</codeph>等待 2ms。<uicontrol>8MB</uicontrol>"
            "端口 40000。<xref href='xx'>#95024</xref>新增 18998 条。</f:p></d>"
        )
        rows = lint.lint(text, [UNIT, NUMBER], "xml")
        self.assertEqual([r["match"] for r in rows], ["24GB", "25000", "2ms", "18998"])
        self.assertEqual(
            [r["column"] for r in rows], [text.index(s) + 1 for s in ["2<b>", "25&#", "2ms", "18998"]]
        )
        self.assertEqual(matches("<d><p>等待 6ms</d>", UNIT, fmt="xml"), [""])

    def test_heading_probes_keep_caption_rules_separate_and_recheck_changes(self):
        old = "# 客户端：\n## **操作。**\n普通正文。\n## 图 1 示例。\n> ### 说明， ###"
        self.assertEqual(matches(old, HEADING), ["：", "。", "，"])
        updated = old.replace("客户端", "服务端")
        self.assertEqual([x["line"] for x in lint.compare(old, updated, [HEADING])["new"]], [1])
        xml = "<doc><title>开<b>始</b>。</title><fig><title>插图。</title></fig><p>完成。</p></doc>"
        self.assertEqual(matches(xml, HEADING, fmt="xml"), ["。"])
        cap = dict(RULE, id="cap", check={"kind": "caption_end"})
        self.assertEqual(
            [r["id"] for r in lint.lint(xml, [cap, HEADING], "xml")], ["heading_end", "cap"]
        )

    def test_other_partial_rules(self):
        self.assertEqual(
            matches("于 09：32 开始，10:04：52 结束。比例 12：35。`10：00`", TIME),
            ["09：32", "10:04：52"],
        )
        self.assertEqual(matches("不是 45：76，时间为 13:52。", TIME), [])
        self.assertEqual(
            matches("耗时降低了 2 倍，流量减少三倍。增加了 5 倍。", DROP), ["降低了 2 倍", "减少三倍"]
        )
        self.assertEqual(matches("前置条件: 已配置，12:05。", PUNCT), [":"])

    def test_no_pattern_or_unrecognized_scope(self):
        for spec in [
            {},
            "unit_gap",
            {"kind": "regex"},
            {"kind": "manual"},
            {"kind": "unit_gap", "units": ["GB", "A.*"]},
            {"kind": "unit_gap", "units": ["GB", "GB"]},
            {"kind": "unit_gap", "units": []},
            {"kind": "unit_gap"},
            {"kind": "quantity_group", "min_digits": True},
            {"kind": "quantity_group", "min_digits": -1},
            {"kind": "heading_end", "marks": "名称"},
            {"kind": "time_colon", "run": True},
        ]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                lint.validate_check({"kind": "manual", "probe": spec})
        with self.assertRaises(ValueError):
            lint.validate_check(dict(kind="manual", when="figure", probe={"kind": "time_colon"}))

    def test_compile_runs_pairs_for_each_format_and_rejects_ambiguous_examples(self):
        c = rule_for_build()
        check = compile_items([c])["rules"][0]
        self.assertEqual(check["severity"], "error")
        self.assertEqual(check["examples"], [FIXTURE])
        self.assertEqual(lint.lint("新建 24GB", [check])[0]["severity"], "warning")
        both = dict(
            c,
            formats=["md", "xml"],
            examples=[FIXTURE, dict(format="xml", bad="<p>限额 3GB。</p>", good="<p>限额 3 GB。</p>")],
        )
        compile_items([both])
        for problem in [
            dict(c, examples=[]),
            dict(c, formats=["xml", "md"]),
            dict(c, examples=[dict(FIXTURE, bad="没有示例")]),
            dict(c, examples=[dict(FIXTURE, good="仍然是 2GB。")]),
            dict(c, examples=[dict(FIXTURE, exec="x")]),
            dict(c, examples="test"),
            dict(both, examples=[FIXTURE, dict(format="xml", bad="<p>容量 3GB", good="<p/>")]),
            dict(both, examples=[FIXTURE, dict(format="xml", bad="<p>3GB</p>", good="<bad")]),
            dict(c, check={"kind": "manual"}),
        ]:
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                compile_items([problem])
        with self.assertRaisesRegex(ValueError, "冲突"):
            compile_items(
                [c, dict(RULE, check={"kind": "unit_space", "units": ["GB"], "space": False})]
            )

    def test_portable_fixtures_and_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d) / "w"
            invoke("init", w)
            (w / "input/standards/a.md").write_text(RULE["quote"], encoding="utf8")
            (w / "input/templates/book.md").write_text(TEMPLATE["quote"], encoding="utf8")
            invoke("prepare", w)
            self.assertIn("unit_gap", (w / "extract/prompts/part-0001.txt").read_text(encoding="utf8"))
            dump(w / "extract/responses/part-0001.json", dict(rules=[rule_for_build()]))
            dump(w / "extract/responses/part-0002.json", TEMPLATE)
            invoke("collect", w)
            view = w / "checks.html"
            code = invoke("inspect", w, "--html", view).strip().split()[-1]
            self.assertIn("5GB", (view).read_text(encoding="utf8"))
            invoke("build", w, "--approve", code)
            skill = w / "pack/docspec-writing"
            doc = w / "doc.md"
            doc.write_text("容量 5GB。", encoding="utf8")
            report = json.loads(invoke("check", skill, doc, script=skill / "scripts/docspec.py"))
            self.assertTrue(report["manual"])
            self.assertEqual(report["new"][0]["severity"], "warning")
            data = json.loads((w / "proposal.json").read_bytes())
            revised = copy.deepcopy(data)
            revised["items"]["part-0001"]["rules"][0]["examples"][0]["good"] = "变更为 8GB"
            dump(w / "proposal.json", revised)
            invoke("check", w, doc, success=False)
