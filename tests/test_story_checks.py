"""Unit tests for story quality checks (proposal story_quality_checks S2).

Run: .venv/bin/python3 -m unittest discover -s tests
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import story_quotes  # noqa: E402
from validators import static_checks as sc  # noqa: E402


class StoryQuotesTests(unittest.TestCase):
    def test_normalize_collapses_whitespace_and_strips_marker(self):
        self.assertEqual(
            story_quotes.normalize_verse("अयं मां  क्षुद्रः।\n\nक्लिश्नाति ॥ १२ ॥"),
            "अयं मां क्षुद्रः। क्लिश्नाति",
        )

    def test_parse_splits_speaker_and_uses_trailing_marker(self):
        body = (
            "## 1.2.3 — test\n\n"
            "> भीम उवाच।\n\n"
            "> एष ज्येष्ठो मम भ्राता ॥ ४ ॥\n"
        )
        quotes = story_quotes.parse_story_quotes(body, {})
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].key, (1, 2, 4))
        self.assertEqual(quotes[0].marked_verse, 4)

    def test_parse_keeps_attached_speaker_prefix(self):
        body = "## 1.2.3 — test\n\n> तपत्युवाच। नाहमीशः ॥ ३ ॥\n"
        quotes = story_quotes.parse_story_quotes(body, {})
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0].key, (1, 2, 3))

    def test_audit_reports_mismatch_and_honors_exception(self):
        body = "## 1.2.3 — test\n\n> बुद्द्धिमोहेन ॥ ३ ॥\n"
        cells = {(1, 2, 3): "बुद्धिमोहेन ॥ ३ ॥"}
        mismatches = story_quotes.audit_story_quotes(body, cells)
        self.assertEqual(len(mismatches), 1)
        exceptions = {
            ("test.md", (1, 2, 3)): story_quotes.QuoteException(
                printed_render=story_quotes.normalize_verse("बुद्द्धिमोहेन ॥ ३ ॥"),
                store=story_quotes.normalize_verse("बुद्धिमोहेन ॥ ३ ॥"),
                reason="WBW printed/read",
            )
        }
        self.assertEqual(
            story_quotes.audit_story_quotes(
                body, cells, filename="test.md", exceptions=exceptions
            ),
            [],
        )


class VerbatimSpotAuditTests(unittest.TestCase):
    def _fixture(self, body: str, cells: dict, manifest: dict | None = None):
        td = tempfile.TemporaryDirectory(dir=ROOT, prefix=".tmp_static_test_")
        base = Path(td.name)
        stories = base / "Parvas/Adi_Parva/stories"
        stories.mkdir(parents=True)
        path = stories / "test_1_1_1-1.md"
        path.write_text(body, encoding="utf-8")
        if manifest is not None:
            (base / "Parvas/Adi_Parva/story_quote_exceptions.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
        return td, path

    def test_spot_audit_pass(self):
        td, path = self._fixture("## 1.1.1 — test\n\n> तेजः ॥ १ ॥\n", {(1, 1, 1): "तेजः ॥ १ ॥"})
        try:
            with mock.patch.object(sc, "_load_sanskrit_cells", return_value={(1, 1, 1): "तेजः ॥ १ ॥"}):
                self.assertEqual(sc.check_verbatim_spot_audit({path}), [])
        finally:
            td.cleanup()

    def test_spot_audit_fails_on_drift(self):
        td, path = self._fixture("## 1.1.1 — test\n\n> बुद्द्धिः ॥ १ ॥\n", {(1, 1, 1): "बुद्धिः ॥ १ ॥"})
        try:
            with mock.patch.object(sc, "_load_sanskrit_cells", return_value={(1, 1, 1): "बुद्धिः ॥ १ ॥"}):
                failures = sc.check_verbatim_spot_audit({path})
            self.assertEqual(len(failures), 1)
            self.assertIn("blockquote drift at 1.1.1", failures[0])
        finally:
            td.cleanup()

    def test_spot_audit_honors_manifest_exception(self):
        body = "## 1.1.1 — test\n\n> बुद्द्धिः ॥ १ ॥\n"
        manifest = {
            "version": 1,
            "parva": 1,
            "exceptions": [
                {
                    "file": "test_1_1_1-1.md",
                    "verse": "1.1.1",
                    "printed_render": "बुद्द्धिः",
                    "store": "बुद्धिः",
                    "reason": "documented printed reading",
                }
            ],
        }
        td, path = self._fixture(body, {}, manifest)
        try:
            with mock.patch.object(sc, "_load_sanskrit_cells", return_value={(1, 1, 1): "बुद्धिः ॥ १ ॥"}):
                self.assertEqual(sc.check_verbatim_spot_audit({path}), [])
        finally:
            td.cleanup()


class ReservedFileRulesTests(unittest.TestCase):
    def test_reserved_rules_pass(self):
        with tempfile.TemporaryDirectory() as td:
            stories = Path(td) / "Parvas/Adi_Parva/stories"
            stories.mkdir(parents=True)
            (stories / "COVERAGE.md").write_text(
                "| Range | Status | File |\n|---|---|---|\n| 1.1.1–1 | ✅ | test_1_1_1-1.md |\n",
                encoding="utf-8",
            )
            (stories / "test_1_1_1-1.md").write_text("x\n", encoding="utf-8")
            self.assertEqual(sc.check_reserved_file_rules(None, Path(td)), [])

    def test_reserved_rules_fail_no_newline_bad_table_stray(self):
        with tempfile.TemporaryDirectory() as td:
            stories = Path(td) / "Parvas/Adi_Parva/stories"
            stories.mkdir(parents=True)
            (stories / "COVERAGE.md").write_text(
                "| Range | Status | File |\n| 1.1.1–1 | ✅ |",
                encoding="utf-8",
            )
            (stories / "stray.txt").write_text("x\n", encoding="utf-8")
            (stories / "subdir").mkdir()
            failures = sc.check_reserved_file_rules(None, Path(td))
            text = "\n".join(failures)
            self.assertIn("file does not end with a newline", text)
            self.assertIn("pipe-table column count", text)
            self.assertIn("stray file in stories/", text)
            self.assertIn("unexpected directory in stories/", text)


if __name__ == "__main__":
    unittest.main()
