"""Adversarial design-review contract. All material is synthetic."""

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MANUAL = {"id": "M-1", "severity": "warning", "text": "核对处理顺序", "check": {"kind": "manual"}}
FORBID = {
    "id": "W-1",
    "severity": "error",
    "text": "避免旧词",
    "check": {"kind": "forbid", "term": "旧词"},
}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        from docspec import review

        self.api = review
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "review"
        self.form = self.folder / "decisions.json"

    def prepare(self, before="旧\n", after="新\n", rules=None, fmt="md"):
        self.before, self.rules = before, rules or []
        self.api.review(before, after, self.rules, fmt, self.folder)
        return json.loads(self.form.read_text(encoding="utf-8"))

    def answer(self, form, *values):
        self.assertEqual(len(values), len(form["decisions"]))
        form["decisions"] = dict(zip(form["decisions"], values))
        self.form.write_text(json.dumps(form), encoding="utf-8")

    def export(self):
        return self.api.apply(self.before, self.rules, self.folder)

    def test_identical_file_has_no_implicit_edits(self):
        form = self.prepare("# 标题\r\n", "# 标题\r\n")
        self.assertEqual(form["decisions"], {})
        self.assertEqual((self.folder / "changes.diff").read_bytes(), b"")
        self.assertEqual(self.export(), self.before)

    def test_exact_review_and_partial_replay_insert_replace_delete(self):
        before = "\ufeff抬头\r\n甲\n旧行\n乙\r\n要删"
        after = "\ufeff抬头\r\n新增\r\n甲\n新行\n乙\r\n"
        form = self.prepare(before, after)
        self.assertEqual(list(form["decisions"].values()), ["pending"] * 3)
        for name in ("review.md", "review.html", "changes.diff", "changes.json"):
            text = (self.folder / name).read_text(encoding="utf-8")
            for part in ("新增", "旧行", "新行", "要删"):
                self.assertIn(part, text)
        self.assertEqual((self.folder / "candidate.txt").read_bytes(), after.encode())
        self.answer(form, "approve", "reject", "approve")
        self.assertEqual(self.export(), "\ufeff抬头\r\n新增\r\n甲\n旧行\n乙\r\n")
        self.answer(form, "approve", "approve", "approve")
        self.assertEqual(self.export(), after)
        self.answer(form, "reject", "reject", "reject")
        self.assertEqual(self.export(), before)

    def test_missing_extra_pending_stale_duplicate_and_unknown_approvals(self):
        form = self.prepare()
        (cid,) = form["decisions"]
        for values in (
            {},
            {"fake": "approve"},
            {cid: "approve", "extra": "reject"},
            {cid: True},
            {cid: "pending"},
            {cid: "yes"},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.form.write_text(json.dumps(dict(form, decisions=values)), encoding="utf-8")
                self.export()
        form["review_id"] = "stale"
        self.answer(form, "approve")
        with self.assertRaises(ValueError):
            self.export()
        self.form.write_text('{"decisions":{},"decisions":{}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "重复|duplicate"):
            self.export()

    def test_manual_rules_require_a_real_boolean_attestation(self):
        form = self.prepare(rules=[MANUAL])
        self.assertIs(form["manual_checked"], False)
        self.assertIn(MANUAL["text"], (self.folder / "review.html").read_text(encoding="utf-8"))
        for checked in (False, 1, "true", None):
            form["manual_checked"] = checked
            self.answer(form, "approve")
            with self.assertRaises(ValueError):
                self.export()
        form["manual_checked"] = True
        self.answer(form, "approve")
        self.assertEqual(self.export(), "新\n")

    def test_manual_checks_include_applicability_exceptions_and_reference(self):
        rule = dict(
            MANUAL,
            scope="仅限操作步骤",
            exceptions="撤销操作例外",
            source={"file": "guideline.md", "line": 28},
        )
        self.prepare(rules=[rule])
        for name in ("review.html", "review.md"):
            page = (self.folder / name).read_text(encoding="utf-8")
            for term in ("仅限操作步骤", "撤销操作例外", "guideline.md", "L28"):
                self.assertIn(term, page)

    def test_reject_changed_original_rule_snapshot_and_rendered_proposals(self):
        form = self.prepare(rules=[FORBID])
        self.answer(form, "approve")
        with self.assertRaises(ValueError):
            self.api.apply("旧\r\n", [FORBID], self.folder)
        with self.assertRaises(ValueError):
            self.api.apply(self.before, [dict(FORBID, text="修订版")], self.folder)
        for name in ("changes.json", "changes.diff", "candidate.txt", "review.md", "review.html"):
            path = self.folder / name
            raw = path.read_bytes()
            self.assertIn("新".encode(), raw)
            path.write_bytes(raw.replace("新".encode(), "伪".encode()))
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.export()
            path.write_bytes(raw)
        self.assertEqual(self.export(), "新\n")

    def test_historical_error_does_not_mask_new_error_or_force_rewrite(self):
        form = self.prepare("旧词\n锚点\n", "旧词\n锚点\n引入旧词\n", [FORBID])
        self.answer(form, "approve")
        with self.assertRaisesRegex(ValueError, "W-1"):
            self.export()
        self.answer(form, "reject")
        self.assertEqual(self.export(), self.before)

    def test_html_script_tags_and_fences_are_data(self):
        payload = "</pre><script>window.evil=true</script>\n````text\n<img src=x>\n````\n"
        form = self.prepare("", payload)
        page = (self.folder / "review.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>window.evil", page)
        self.assertNotIn("<img src=x>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("https://", page)
        self.answer(form, "approve")
        self.assertEqual(self.export(), payload)

    def test_new_xml_and_repeated_runs_have_stable_identifiers(self):
        after = '<root id="a">文本</root>\n'
        form = self.prepare("", after, fmt="xml")
        self.api.review("", after, [], "xml", self.root / "second")
        second = json.loads((self.root / "second" / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(form, second)
        self.answer(form, "approve")
        self.assertEqual(self.export(), after)

    def test_xml_condition_reference_or_id_change_needs_human_confirmation(self):
        before = '<p id="a" href="#a" audience="basic">甲</p>'
        after = '<p id="b" href="#b" audience="all">乙</p>'
        form = self.prepare(before, after, fmt="xml")
        self.answer(form, "approve")
        with self.assertRaises(ValueError):
            self.export()
        form["manual_checked"] = True
        self.answer(form, "approve")
        self.assertEqual(self.export(), after)

    def test_partially_applied_valid_xml_can_be_malformed(self):
        form = self.prepare("<a>\n正文\n</a>", "<b>\n正文\n</b>", fmt="xml")
        form["manual_checked"] = True
        self.answer(form, "approve", "reject")
        with self.assertRaisesRegex(ValueError, "XML"):
            self.export()

    def test_partial_code_fence_insertion_is_rejected(self):
        form = self.prepare("首行\n正文\n尾行", "首行\n~~~\n正文\n~~~\n尾行")
        self.answer(form, "approve", "reject")
        with self.assertRaises(ValueError):
            self.export()

    def test_malformed_and_dtd_inputs_leave_no_review_to_approve(self):
        for text in ("<p>", '<!DOCTYPE p [<!ENTITY a "unexpected">]><p>&a;</p>'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.prepare("<p/>", text, fmt="xml")
            self.assertFalse(self.folder.exists())

    def test_declared_xml_encoding_matches_utf8_export(self):
        for encoding in ("UTF-16", "ISO-8859-1"):
            source = f'<?xml version="1.0" encoding="{encoding}"?><p>命令</p>'
            with self.subTest(encoding=encoding), self.assertRaises(ValueError):
                self.prepare("", source, fmt="xml")
            self.assertFalse(self.folder.exists())

    def test_invisible_formatting_edits_can_be_inspected_without_being_rewritten(self):
        proposed = "选项\u200b\u202e1\u202c\n"
        form = self.prepare("选项1\n", proposed)
        for name in ("review.html", "review.md"):
            page = (self.folder / name).read_text(encoding="utf-8")
            self.assertIn(r"\u200b\u202e1\u202c", page)
        self.answer(form, "approve")
        self.assertEqual(self.export(), proposed)

    def test_template_change_invalidates_approval_even_when_rule_lists_match(self):
        parser = argparse.ArgumentParser()
        self.api.register(parser.add_subparsers())
        source = self.root / "source.md"
        draft = self.root / "draft.md"
        dest = self.root / "copy.md"
        source.write_bytes(b"A")
        draft.write_bytes(b"B")
        pack = dict(rules=[], templates={"guide": [], "reference": []})
        with patch("docspec.pipeline.load_pack", return_value=pack):
            args = parser.parse_args(
                [
                    "review",
                    str(self.root),
                    str(source),
                    str(draft),
                    str(self.folder),
                    "--template",
                    "guide",
                ]
            )
            args.func(args)
            self.answer(json.loads(self.form.read_text(encoding="utf-8")), "approve")
            for extra in ([], ["--template", "reference"]):
                args = parser.parse_args(
                    ["apply", str(self.root), str(source), str(self.folder), str(dest), *extra]
                )
                with self.assertRaises(ValueError):
                    args.func(args)
                self.assertFalse(dest.exists())

    def test_cli_template_stale_candidate_and_no_overwrite_even_through_symlink(self):
        parser = argparse.ArgumentParser()
        self.api.register(parser.add_subparsers())
        original, candidate, dest = [self.root / name for name in ("a.md", "b.md", "copy.md")]
        original.write_bytes(b"A\r\n")
        candidate.write_bytes(b"B\r\n")

        def run(command, *paths):
            args = parser.parse_args(
                [command, str(self.root), str(original), *map(str, paths), "--template", "sample"]
            )
            args.func(args)

        pack = dict(rules=[], templates={"sample": []})
        with patch("docspec.pipeline.load_pack", return_value=pack) as load:
            run("review", candidate, self.folder)
            load.assert_called_with(self.root)
            with self.assertRaises(FileExistsError):
                run("review", candidate, self.folder)
            form = json.loads(self.form.read_text(encoding="utf-8"))
            # A pack without applicable rules now requires an explicit acknowledgment.
            self.assertIs(form["manual_checked"], False)
            form["manual_checked"] = True
            self.answer(form, "approve")
            candidate.write_bytes(b"B\n")
            with self.assertRaises(ValueError):
                run("apply", self.folder, dest)
            self.assertFalse(dest.exists())
            candidate.write_bytes(b"B\r\n")
            dest.symlink_to(original)
            for existing in (dest, original, candidate):
                with self.assertRaises(FileExistsError):
                    run("apply", self.folder, existing)
            approved = self.root / "decisions.approved.json"
            self.form.rename(approved)
            run("apply", self.folder, self.root / "new.md", "--decisions", approved)
            load.assert_called_with(self.root)
            self.assertEqual((self.root / "new.md").read_bytes(), candidate.read_bytes())
            self.assertEqual(original.read_bytes(), b"A\r\n")
