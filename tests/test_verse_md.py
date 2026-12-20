"""Unit tests for shared markdown verse-block joiner (S1).

Run: .venv/bin/python3 -m unittest tests/test_verse_md.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import normalize_verses  # noqa: E402
import verse_md  # noqa: E402

MD = """\
_p1_img1

ADHYĀYA 1

**[1.1.1]** first line of the verse
continuation with a gloss ( _gloss_ )
and a final line?

**[1.1.2]** short complete verse

**[1.1.3]** tagged line
इति श्रीमद्भारते ॥ ३ ॥
must not be joined

**[1.1.4–5]** ranged verse
continued [BORI CE 1.1.6] with apparatus ref
"""


class VerseMdTests(unittest.TestCase):
    def test_stop_rules(self):
        self.assertTrue(verse_md.stops_continuation("ADHYĀYA 2"))
        self.assertTrue(verse_md.stops_continuation("_ [BORI CE 1.2.3]"))
        self.assertTrue(verse_md.stops_continuation("Textual notes"))
        self.assertTrue(verse_md.stops_continuation("## heading"))
        self.assertTrue(verse_md.stops_continuation("इति श्रीमद्भारते ॥ ३ ॥"))
        self.assertFalse(verse_md.stops_continuation("plain continuation"))
        self.assertFalse(verse_md.stops_continuation(""))

    def test_normalize_joins_wrapped_lines_and_stops(self):
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "Adhyayas_1_1.md"
            md.write_text(MD, encoding="utf-8")
            rows = normalize_verses.parse(md, 1)
        by_key = {(r[1], r[2]): r for r in rows}
        self.assertEqual(set(by_key), {(1, 1), (1, 2), (1, 3), (1, 4)})
        en1 = by_key[(1, 1)][4]
        self.assertIn("first line of the verse", en1)
        self.assertIn("continuation with a gloss", en1)
        self.assertIn("and a final line?", en1)
        self.assertEqual(by_key[(1, 2)][4], "**[1.1.2]** short complete verse")
        self.assertNotIn("must not be joined", by_key[(1, 3)][4])
        self.assertEqual(by_key[(1, 4)][3], 5)
        self.assertIn("[BORI CE 1.1.6]", by_key[(1, 4)][4])
        self.assertIn("with apparatus ref", by_key[(1, 4)][4])

    def test_normalize_parse_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "Adhyayas_1_1.md"
            md.write_text(MD, encoding="utf-8")
            self.assertEqual(
                normalize_verses.parse(md, 1),
                normalize_verses.parse(md, 1),
            )


if __name__ == "__main__":
    unittest.main()
