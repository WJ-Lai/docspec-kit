"""An independent approval-free diagnostic with explicit unknowns and protected controls."""

import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from test_builder import RULE, TEMPLATE, dump, invoke
from test_signals import FIXTURE, rule_for_build

from docspec.cli import main
from docspec.common import get_json

GOOD = dict(
    id="u",
    kind="unit_gap",
    format="md",
    template="guide",
    before="历史 1GB。",
    bad="历史 1GB。\n大小 8GB。",
    good="历史 1GB。\n大小 8 GB。",
    target="8GB",
)


class Trial(unittest.TestCase):
    def test_different_template_cannot_reuse_the_same_control(self):
        from docspec import trial, pipeline

        pack = pipeline.inspect(self.work)
        pack["templates"]["other"] = pack["templates"]["guide"]
        with self.assertRaisesRegex(ValueError, "重复"):
            trial._controls(pack, [self.control(), self.control(id="2", template="other")], [])
        with self.assertRaisesRegex(ValueError, "重复"):
            trial._controls(pack, [self.control(template="other", good=GOOD["good"])], [GOOD])

    def control(self, **overrides):
        row = dict(
            id="c",
            template="guide",
            format="md",
            kind="unit_gap",
            before="旧值 2GB。",
            good="旧值 2GB。\n命令 `c=5GB`。",
            why="保留命令 <script> 和历史写法。",
        )
        return {**row, **overrides}

    def test_controls_have_distinct_denominators_and_keep_uncovered_cases(self):
        dump(
            self.casefile,
            {
                "cases": [GOOD],
                "controls": [
                    self.control(),
                    self.control(id="noisy", before="", good="固定文本 24GB、28GB。"),
                    self.control(id="not-active", kind="forbid", good="旧值 2GB。\n合法词。"),
                ],
            },
        )
        self.run_cli("trial", self.work, "--cases", self.casefile, "--out", self.out, code=1)
        r = get_json(self.out / "trial.json")
        self.assertEqual(r["passed"], 1)
        self.assertEqual(r["control_summary"], {"flagged": 1, "total": 3, "alerts": 2, "uncovered": 1})
        self.assertEqual(len(r["controls"][0]["history"]), 1)
        self.assertTrue(r["controls"][0]["coverage"])
        self.assertFalse(r["controls"][2]["coverage"])
        html = (self.out / "trial.html").read_text(encoding="utf8")
        self.assertIn("合规稿被提醒 1 / 3", html)
        self.assertIn("未覆盖 1", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)

    def test_control_only_is_not_a_measure_of_defect_detection(self):
        dump(self.casefile, {"controls": [self.control()]})
        self.run_cli("trial", self.work, "--cases", self.casefile, "--out", self.out)
        r = get_json(self.out / "trial.json")
        self.assertIsNone(r["passed"])
        self.assertIn("不能判断漏报", (self.out / "trial.html").read_text(encoding="utf8"))

    def test_invalid_controls_cannot_dilute_false_alarms(self):
        for bad in [
            self.control(id="u"),
            self.control(id="d", good=GOOD["good"]),
            self.control(why=" "),
            self.control(format="xml", good="<topic>"),
            self.control(good=FIXTURE["good"]),
            self.control(good=FIXTURE["bad"]),
            self.control(kind="manual"),
            self.control(extra="forged"),
            self.control(before=None),
        ]:
            dump(self.casefile, {"cases": [GOOD], "controls": [bad]})
            self.run_cli("trial", self.work, "--cases", self.casefile, "--out", self.out, code=2)
            self.assertFalse(self.out.exists())
        dump(self.casefile, {"controls": [self.control(), self.control(id="t")]})
        self.run_cli("trial", self.work, "--cases", self.casefile, "--out", self.out, code=2)
        self.assertFalse(self.out.exists())

    def test_partial_target_and_reclassified_value_do_not_pass(self):
        too_short = dict(
            GOOD, id="short", before="", bad="缓存 89GB。", good="缓存 89 GB。", target="8"
        )
        changed = dict(
            GOOD,
            id="role",
            before="默认值：8GB",
            bad="缓存 9GB。磁盘 8GB。",
            good="缓存 9 GB。磁盘 8GB。",
            target="9GB",
        )
        r = self.run_trial(too_short, changed, code=1)
        self.assertEqual(r["passed"], 0)
        self.assertEqual(r["cases"][1]["good_hits"][0]["match"], "8GB")

    def test_no_score_for_duplicate_same_bad_or_multiple_changes(self):
        own = dict(
            GOOD,
            id="copy",
            before="",
            bad="  " + FIXTURE["bad"] + "\n",
            good="大小为 5 GB。",
            target="5GB",
        )
        broad = dict(
            GOOD,
            id="two",
            before="",
            bad="配额 9GB，备份 7TB。",
            good="配额 9 GB，备份 7 TB。",
            target="配额 9GB，备份 7TB",
        )
        historic = dict(
            GOOD,
            id="old",
            before="旧上限 12GB。",
            bad="旧上限 24GB。",
            good="旧上限 12GB。",
            target="24GB",
        )
        fake = dict(
            GOOD, id="wrongvalue", before="", bad="上限 3GB。", good="上限 5 GB。", target="3GB"
        )
        result = self.run_trial(GOOD, dict(GOOD, id="alias"), own, broad, historic, fake, code=1)
        self.assertEqual([c["pass"] for c in result["cases"]], [True] + [False] * 5)
        self.assertIn("重复", result["cases"][1]["reason"])
        self.assertTrue(result["cases"][2]["reused"])
        self.assertTrue(result["cases"][4]["good_history"])

    def test_protect_inputs_for_library_and_nested_pack(self):
        from docspec import trial

        dst = self.work / "input/disallowed"
        dump(self.casefile, {"cases": [GOOD]})
        with self.assertRaises(ValueError):
            trial.run(self.work, dst, cases=self.casefile)
        self.assertFalse(dst.exists())
        code = self.run_cli("inspect", self.work).strip().split()[-1]
        self.run_cli("build", self.work, "--approve", code)
        pkg = self.work / "pack/docspec-writing"
        self.run_cli("trial", pkg, "--out", dst, "--cases", self.casefile, code=2)
        self.assertFalse(dst.exists())

    def setUp(self):
        wd = tempfile.TemporaryDirectory()
        self.addCleanup(wd.cleanup)
        self.base = Path(wd.name)
        self.work = self.base / "work"
        self.casefile = self.base / "suite.json"
        self.out = self.base / "report"
        self.run_cli("init", self.work)
        (self.work / "input/standards/s.md").write_text(RULE["quote"], encoding="utf8")
        (self.work / "input/templates/guide.md").write_text(TEMPLATE["quote"], encoding="utf8")
        self.run_cli("prepare", self.work)
        part = self.work / "extract/responses"
        dump(part / "part-0001.json", dict(rules=[rule_for_build()]))
        dump(part / "part-0002.json", TEMPLATE)
        self.run_cli("collect", self.work)
        self.frozen = (self.work / "proposal.json").read_bytes()

    def run_cli(self, *args, code=0):
        with redirect_stdout(StringIO()) as log, redirect_stderr(StringIO()) as errors:
            result = main([str(x) for x in args])
        self.assertEqual(result, code, (errors.getvalue(), log.getvalue()))
        return log.getvalue()

    def run_trial(self, *rows, code=0):
        dump(self.casefile, {"cases": list(rows)})
        self.run_cli("trial", self.work, "--cases", self.casefile, "--out", self.out, code=code)
        if code == 2:
            self.assertFalse(self.out.exists())
            return
        self.assertEqual((self.work / "proposal.json").read_bytes(), self.frozen)
        self.assertFalse((self.work / "pack").exists())
        self.assertFalse((self.out / "decisions.json").exists())
        return get_json(self.out / "trial.json")

    def test_only_independent_positions_count(self):
        mismatch = dict(GOOD, id="错位", bad="大小 8GB，后端名称 `7GB`。", target="7GB")
        missed = dict(GOOD, id="漏报", bad="大小为 5TB。", good="大小为 5 TB。", target="5TB")
        extra = dict(GOOD, id="误报", good="按钮【8GB】")
        unrelated = dict(GOOD, id="不相干", kind="heading_end")
        reused = dict(
            GOOD, id="自证", before="", bad=FIXTURE["bad"], good=FIXTURE["good"], target="5GB"
        )
        literal = dict(GOOD, id="待判", bad="默认值：8GB")
        r = self.run_trial(GOOD, mismatch, missed, extra, unrelated, reused, literal, code=1)
        self.assertEqual(r["passed"], 1)
        self.assertEqual(len(r["cases"]), 7)
        self.assertTrue(r["cases"][0]["pass"])
        self.assertEqual(r["cases"][0]["bad_hits"][0]["line"], 2)
        self.assertTrue(r["cases"][5]["reused"])
        self.assertTrue(all(x["reason"] for x in r["cases"]))
        self.assertEqual(r["stage"], "proposal")

    def test_unknown_format_never_earns_credit(self):
        sample = dict(GOOD, format="xml", before="<d/>", bad="<d>8GB</d>", good="<d>8 GB</d>")
        r = self.run_trial(sample, code=1)
        self.assertIn("未覆盖", r["cases"][0]["reason"])

    def test_reject_invalid_sources_and_ambiguous_targets(self):
        for row in [
            dict(GOOD, target="x"),
            dict(GOOD, target="GB"),
            dict(GOOD, id=""),
            dict(GOOD, run=True),
            dict(GOOD, template="no"),
            dict(GOOD, kind="custom"),
            dict(GOOD, format="xml", bad="<p>8GB"),
            dict(GOOD, before=None),
            dict(GOOD, good=GOOD["bad"]),
            dict(GOOD, format={}),
        ]:
            with self.subTest(row=row):
                self.run_trial(row, code=2)
        self.run_trial(GOOD, GOOD, code=2)
        self.run_trial(code=2)

    def test_scan_separates_history_and_eligibility_no_grades_for_an_unlabelled_draft(self):
        old = self.base / "old.md"
        draft = self.base / "new.md"
        old.write_text("旧 2GB。", encoding="utf8")
        draft.write_text("旧 2GB。\n默认值：4GB\n正文 8GB。", encoding="utf8")
        cmd = [
            "trial",
            self.work,
            "--out",
            self.out,
            "--template",
            "guide",
            "--candidate",
            draft,
            "--original",
            old,
        ]
        self.run_cli(*cmd)
        r = get_json(self.out / "trial.json")
        self.assertIsNone(r["passed"])
        doc = r["document"]
        self.assertEqual(doc["coverage"], {"applicable": 1, "automatic": 0, "partial": 1, "manual": 1})
        self.assertEqual(len(doc["result"]["new"]), 2)
        self.assertEqual(len(doc["result"]["historical"]), 1)
        self.assertIn("standards/s.md", str(doc["rules"]))
        h = (self.out / "trial.html").read_text(encoding="utf8")
        for s in ["没有标准答案", "核准", "局部提醒", "历史", "取值", "standards/s.md", "8 GB"]:
            self.assertIn(s, h)
        self.run_cli(*cmd, code=2)
        self.assertEqual(h, (self.out / "trial.html").read_text(encoding="utf8"))

    def test_inert_html_and_portable_support(self):
        marker = "</summary><script>run()</script>"
        r = self.run_trial(dict(GOOD, id=marker))
        self.assertEqual(r["passed"], 1)
        body = (self.out / "trial.html").read_text(encoding="utf8")
        self.assertNotIn(marker, body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("default-src 'none'", body)
        self.assertIn("写作", body)
        code = self.run_cli("inspect", self.work).strip().split()[-1]
        self.run_cli("build", self.work, "--approve", code)
        pkg = self.work / "pack/docspec-writing"
        script = pkg / "scripts/docspec.py"
        dst = self.base / "portable"
        invoke("trial", pkg, "--out", dst, "--cases", self.casefile, script=script)
        self.assertEqual(get_json(dst / "trial.json")["stage"], "pack")
        self.assertEqual(get_json(dst / "trial.json")["passed"], 1)

    def test_never_runs_on_invalid_proposal_or_creates_files_on_bad_xml(self):
        p = self.work / "proposal.json"
        data = get_json(p)
        data["items"]["part-0001"]["rules"][0]["quote"] = "捏造"
        dump(p, data)
        self.run_trial(GOOD, code=2)
        p.write_bytes(self.frozen)
        x = self.base / "bad.xml"
        x.write_text("<p>abc", encoding="utf8")
        self.run_cli(
            "trial", self.work, "--template", "guide", "--candidate", x, "--out", self.out, code=2
        )
        self.assertFalse(self.out.exists())
        self.run_cli("trial", self.work, "--out", self.out, code=2)


class Preview(unittest.TestCase):
    def test_preview_keeps_two_columns_and_demonstrates_a_miss(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp) / "作者预览"
            invoke("preview", w)
            self.assertTrue((w / "index.html").is_file())
            self.assertIn("review/review.html", (w / "index.html").read_text(encoding="utf8"))
            result = get_json(w / "trial/trial.json")
            self.assertEqual(result["control_summary"], dict(total=2, uncovered=0, alerts=0, flagged=0))
            self.assertGreater(result["passed"], 0)
            self.assertLess(result["passed"], len(result["cases"]))
            review = get_json(w / "review/changes.json")
            self.assertIn("table_row_after", review["guard"])
            self.assertEqual(len(review["changes"]), 2)
            self.assertEqual(sum(bool(h.get("outside")) for h in review["changes"]), 1)
            self.assertIn("原表", (w / "review/review.html").read_text(encoding="utf8"))
            self.assertTrue(review["draft"]["linked"])
            self.assertFalse((w / "approved.md").exists())
            form = get_json(w / "review/decisions.json")
            for h in review["changes"]:
                form["decisions"][h["id"]] = "reject" if h.get("outside") else "approve"
            form["manual_checked"] = True
            dump(w / "choices.json", form)
            invoke(
                "apply",
                w,
                w / "original.md",
                w / "review",
                w / "approved.md",
                "--template",
                "guide",
                "--decisions",
                w / "choices.json",
            )
            self.assertEqual(
                len((w / "approved.md").read_text(encoding="utf8").splitlines()),
                len((w / "original.md").read_text(encoding="utf8").splitlines()) + 1,
            )
            self.assertTrue(
                (w / "approved.md")
                .read_text(encoding="utf8")
                .endswith((w / "original.md").read_text(encoding="utf8").splitlines()[-1] + "\n")
            )
            invoke("preview", w, success=False)
