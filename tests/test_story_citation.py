"""Unit tests for story citation/prose consistency checks.

Run: .venv/bin/python3 -m unittest tests/test_story_citation.py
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

import story_citation_check as scc  # noqa: E402


class CitationCheckerTests(unittest.TestCase):
    def _run(self, name: str, body: str, cells: dict, keys: set):
        with tempfile.TemporaryDirectory(
            dir=ROOT, prefix=".tmp_citation_test_"
        ) as td:
            path = Path(td) / name
            path.write_text(body, encoding="utf-8")
            return scc.check_story(path, cells, keys)[0]

    def test_what_next_out_of_range_full_ref_is_allowed(self):
        keys = {(1, 28, v) for v in range(1, 21)} | {(1, 28, v) for v in range(21, 26)}
        cells = {k: "श्लोकः" for k in keys}
        findings = self._run(
            "astika_1_28_21-25.md",
            "## What Comes Next\n\nThe next file covers 1.28.1–20.\n",
            cells,
            keys,
        )
        self.assertEqual([f.kind for f in findings], [])

    def test_local_parenthetical_outside_range_still_warns(self):
        keys = {(1, 33, v) for v in range(19, 27)}
        cells = {k: "श्लोकः" for k in keys}
        findings = self._run(
            "astika_1_33_21-26.md",
            "## Story Analysis\n\nRāma appears (19).\n",
            cells,
            keys,
        )
        self.assertEqual([f.kind for f in findings], ["outside_range"])

    def test_snippet_ellipsis_across_cited_cells(self):
        cells = {
            (1, 247, 83): "जातकर्माण्यानुपूर्व्याद्यूडोपनयनानि च। चकार विधिवन्द्धौम्यस्तेषां भरतसत्तम ॥ ८३ ॥",
            (1, 247, 84): "कृत्वा च वेदाध्ययनं ततः सुचरितव्रताः। जगृहुः सर्वमिष्वसत्रमर्जुनादिव्यमानुषम् ॥ ८४ ॥",
        }
        keys = set(cells)
        body = (
            "## Themes\n\n"
            "“जातकर्माण्यानुपूर्व्या … वेदाध्ययनं” (1.247.83–84).\n"
        )
        findings = self._run(
            "arjunavanavasa_1_247_81-85.md", body, cells, keys
        )
        self.assertEqual([f.kind for f in findings], [])

    def test_snippet_not_in_cited_cells_still_warns(self):
        cells = {(1, 247, 83): "अन्यः श्लोकः ॥ ८३ ॥"}
        keys = set(cells)
        findings = self._run(
            "arjunavanavasa_1_247_81-85.md",
            "## Themes\n\n“न वेदाध्ययनं” (1.247.83).\n",
            cells,
            keys,
        )
        self.assertEqual([f.kind for f in findings], ["snippet_mismatch"])


if __name__ == "__main__":
    unittest.main()
