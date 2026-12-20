"""Unit tests for the store-vs-md English fidelity census (S2).

Run: .venv/bin/python3 -m unittest tests/test_ingest_fidelity.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import ingest_check  # noqa: E402
import repair_english_saturation as repair  # noqa: E402


class EnglishFidelityTests(unittest.TestCase):
    def test_prefix_fails_exact_short_passes(self):
        rows = [
            (1, 1, "**[1.1.1]** Come!", "इति"),
            (1, 2, "**[1.1.2]** first printed line", "श्लोकः"),
        ]
        md = {(1, 1): "Come!", (1, 2): "first printed line and its continuation"}
        out, sample = ingest_check.english_fidelity(rows, md)
        self.assertEqual(out["english_exact"], 1)
        self.assertEqual(out["english_prefix"], 1)
        self.assertEqual(out["english_md_prefix"], 0)
        self.assertEqual([(a, v) for a, v, _sl, _ml in sample], [(1, 2)])
        full = dict.fromkeys(ingest_check.GATED, 0)
        got = dict(full)
        got.update(out)
        self.assertEqual(
            ingest_check.regressed(full, got),
            ["english_prefix 0→1"],
        )

    def test_md_prefix_is_multiverse_not_saturation(self):
        rows = [(1, 1, "**[1.1.1]** one **[1.1.2]** two", "श्लोकः")]
        md = {(1, 1): "one"}
        out, _ = ingest_check.english_fidelity(rows, md)
        self.assertEqual(out["english_prefix"], 0)
        self.assertEqual(out["english_md_prefix"], 1)
        self.assertEqual(out["english_multi_marker"], 1)
        full = dict.fromkeys(ingest_check.GATED, 0)
        got = dict(full)
        got.update(out)
        self.assertEqual(ingest_check.regressed(full, got), [])

    def test_divergent_missing_and_colophon(self):
        rows = [
            (1, 1, "**[1.1.1]** entirely different", "श्लोकः"),
            (1, 2, "**[1.1.2]** no md entry", "श्लोकः"),
            (1, 3, "**[1.1.3]** [Thus ends] the chapter", "सत्यं श्लोकः"),
            (1, 4, "**[1.1.4]** [Thus ends] the chapter", "इति अध्यायः ॥"),
        ]
        md = {(1, 1): "another text", (1, 3): "x", (1, 4): "y"}
        out, _ = ingest_check.english_fidelity(rows, md)
        self.assertEqual(out["english_divergent"], 3)
        self.assertEqual(out["english_missing_md"], 1)
        self.assertEqual(out["english_colophon_mismatch"], 1)

    def test_saturation_repair_plan_is_prefix_only(self):
        rows = [
            (3, 1, 1, "**[3.1.1]** first line", "श्लोकः"),
            (3, 1, 2, "**[3.1.2]** one **[3.1.3]** glued", "श्लोकः"),
            (3, 1, 4, "**[3.1.4]** complete text", "श्लोकः"),
        ]
        md = {
            (1, 1): "first line and the full continuation",
            (1, 2): "one and more",
            (1, 4): "complete text",
        }
        updates, skipped = repair.plan_repairs(rows, md)
        self.assertEqual(
            updates,
            [(3, 1, 1, "**[3.1.1]** first line and the full continuation")],
        )
        self.assertEqual(
            dict(skipped),
            {"3.1.2": "multi_marker", "3.1.4": "not_prefix"},
        )

    def test_trailing_page_marker_is_not_saturation(self):
        rows = [(1, 1, "**[1.1.1]** complete sentence.", "श्लोकः")]
        md = {(1, 1): "complete sentence. **3386**"}
        out, _ = ingest_check.english_fidelity(rows, md)
        self.assertEqual(out["english_exact"], 1)
        self.assertEqual(out["english_prefix"], 0)

    def test_prefix_tolerance_is_zero(self):
        rows = [(1, 1, "**[1.1.1]** ending", "श्लोकः")]
        md = {(1, 1): "ending."}
        out, _ = ingest_check.english_fidelity(rows, md)
        self.assertEqual(out["english_prefix"], 1)
        updates, _ = repair.plan_repairs([(1, 1, 1, "**[1.1.1]** ending", "श्लोकः")], md)
        self.assertEqual(updates, [(1, 1, 1, "**[1.1.1]** ending.")])

    def test_store_body_strips_key_and_dagger(self):
        self.assertEqual(
            ingest_check.store_english_body("_†_ **[3.1.1]** hello  world"),
            "hello world",
        )


if __name__ == "__main__":
    unittest.main()
