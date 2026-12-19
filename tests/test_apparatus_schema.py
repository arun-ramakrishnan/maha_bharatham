"""Unit tests for the chapter apparatus metadata contract (store-quality S3/S4).

Run: .venv/bin/python3 -m unittest discover -s tests
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

from validators import apparatus_schema as aps  # noqa: E402


def chapter_record(**overrides):
    rec = {
        "type": "addendum",
        "kind": "chapter",
        "parva": "adi",
        "upaparva": "ANUKRAMAṆIKĀPARVA",
        "adhyaya": 1,
        "verse_start": None,
        "verse_end": None,
        "title": "Chapter overview",
        "status": "stable",
    }
    rec.update(overrides)
    return rec


def commentary_record(**overrides):
    rec = {
        "type": "addendum",
        "kind": "commentary",
        "parva": "vana",
        "upaparva": "ARJUNAVANAVĀSAPARVA",
        "adhyaya": 12,
        "verse_start": 3,
        "verse_end": 3,
        "title": "Verse note",
        "status": "stable",
    }
    rec.update(overrides)
    return rec


class ApparatusSchemaTests(unittest.TestCase):
    def test_chapter_record_passes(self):
        self.assertEqual(aps.validate_record(chapter_record()), [])

    def test_commentary_and_spread_records_pass(self):
        self.assertEqual(aps.validate_record(commentary_record()), [])
        self.assertEqual(
            aps.validate_record(
                commentary_record(kind="spread", verse_start=4, verse_end=9)
            ),
            [],
        )

    def test_record_from_row_maps_db_shape(self):
        rec = aps.record_from_row(
            {
                "parva": 1,
                "kind": "chapter",
                "adhyaya": 1,
                "verse_lo": None,
                "verse_hi": None,
                "upaparva": "ANUKRAMAṆIKĀPARVA",
                "title": "Chapter overview",
            }
        )
        self.assertEqual(rec["parva"], "adi")
        self.assertEqual(rec["type"], "addendum")
        self.assertEqual(rec["status"], "stable")
        self.assertIsNone(rec["verse_start"])
        self.assertEqual(aps.validate_record(rec), [])

    def test_chapter_with_verse_range_fails(self):
        errs = aps.validate_record(chapter_record(verse_start=1, verse_end=2))
        self.assertTrue(any(f"verse_start" in e for e in errs))
        self.assertTrue(any(f"verse_end" in e for e in errs))

    def test_commentary_with_null_range_fails(self):
        errs = aps.validate_record(
            commentary_record(verse_start=None, verse_end=None)
        )
        self.assertTrue(any("verse_start" in e for e in errs))
        self.assertTrue(any("verse_end" in e for e in errs))

    def test_missing_required_and_extra_key_fail(self):
        missing = chapter_record()
        del missing["title"]
        self.assertTrue(any("title" in e for e in aps.validate_record(missing)))
        extra = chapter_record()
        extra["note"] = "unexpected"
        self.assertTrue(
            any("Additional properties" in e for e in aps.validate_record(extra))
        )

    def test_reversed_range_fails(self):
        errs = aps.validate_record(commentary_record(verse_start=10, verse_end=4))
        self.assertIn("verse_end: must be >= verse_start", errs)


if __name__ == "__main__":
    unittest.main()
