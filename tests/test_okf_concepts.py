"""Unit tests for OKF concept notes (concept-notes S1/S2).

Run: .venv/bin/python3 -m unittest tests/test_okf_concepts.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
if str(HELPERS) not in sys.path:
    sys.path.insert(0, str(HELPERS))

import parva_io  # noqa: E402
from validators import okf_concepts as oc  # noqa: E402
from validators import static_checks as sc  # noqa: E402
from validators import ontology  # noqa: E402


class ConceptNotesTests(unittest.TestCase):
    def test_roster_tie_and_modes(self):
        records = oc.expected_records()
        want = (
            len(ontology.NODE_TYPES)
            + len(ontology.EDGE_TYPES)
            + len(ontology.SECTION_KINDS)
            + len(ontology.CITATION_KINDS)
            + len(ontology.APPARATUS_KINDS)
            + len(parva_io.PARVA_SHORTS)
            + len(parva_io.UPAPARVA_SLUGS)
        )
        self.assertEqual(len(records), want)
        self.assertEqual(len(records), want)
        self.assertEqual(
            {r["mode"] for r in records if r["scheme"] == "upaparva"},
            {"upaparva"},
        )
        self.assertTrue(
            all(
                "parva: " in r["mapped_store"]
                for r in records
                if r["scheme"] == "upaparva"
            )
        )
        self.assertEqual({r["mode"] for r in records}, set(oc.MODE_ORDER))
        paths = {oc.concept_relpath(r).as_posix() for r in records}
        self.assertEqual(len(paths), len(records))
        for rec in records:
            self.assertEqual(rec["generated"], {"by": "okf_concepts.py/v1"})
            self.assertEqual(oc.validate_concept_record(rec), [])

    def test_schema_rejects_unknown_mode_and_extra_key(self):
        rec = oc.expected_records()[0]
        bad = dict(rec, mode="other")
        self.assertTrue(oc.validate_concept_record(bad))
        bad = dict(rec, extra="nope")
        self.assertTrue(oc.validate_concept_record(bad))

    def test_apply_is_deterministic_and_prunes(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "concepts"
            written, pruned = oc.apply_concept_notes(out)
            self.assertEqual(len(written), len(oc.expected_records()))
            self.assertEqual(pruned, [])
            first = {
                p.relative_to(out).as_posix(): p.read_bytes()
                for p in out.rglob("*.md")
            }
            stale = out / "katha" / "obsolete" / "old.md"
            stale.parent.mkdir(parents=True)
            stale.write_text("stale", encoding="utf-8")
            written2, pruned2 = oc.apply_concept_notes(out)
            self.assertEqual(len(written2), len(oc.expected_records()))
            self.assertEqual(pruned2, [stale])
            self.assertFalse(stale.exists())
            self.assertFalse(stale.parent.exists())
            second = {
                p.relative_to(out).as_posix(): p.read_bytes()
                for p in out.rglob("*.md")
            }
            self.assertEqual(first, second)
            self.assertEqual(oc.check_concept_notes(out), [])

    def test_missing_directory_is_silent_skip(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "absent"
            self.assertEqual(oc.check_concept_notes(out), [])

    def test_missing_extra_invalid_duplicate_and_drift(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "concepts"
            oc.apply_concept_notes(out)
            verse = out / "shloka" / "node_type" / "verse.md"
            verse.unlink()
            self.assertTrue(
                any(
                    "missing concept note" in e and "verse.md" in e
                    for e in oc.check_concept_notes(out)
                )
            )
            oc.apply_concept_notes(out)

            extra = out / "katha" / "node_type" / "unexpected.md"
            extra.write_text(verse.read_text(encoding="utf-8"), encoding="utf-8")
            errs = oc.check_concept_notes(out)
            self.assertTrue(any("duplicate concept identity" in e for e in errs))
            self.assertTrue(any("unexpected extra concept note" in e for e in errs))
            extra.unlink()

            story = out / "katha" / "node_type" / "story.md"
            story.write_text(
                story.read_text(encoding="utf-8").replace("story", "stroy", 1),
                encoding="utf-8",
            )
            errs = oc.check_concept_notes(out)
            self.assertTrue(any("concept drift" in e or "story.md" in e for e in errs))
            oc.apply_concept_notes(out)

            verse.write_text(
                verse.read_text(encoding="utf-8").replace("source_ref:", "source_ref_typo:"),
                encoding="utf-8",
            )
            errs = oc.check_concept_notes(out)
            self.assertTrue(any("source_ref_typo" in e for e in errs))

    def test_static_check_wiring_and_key_doc(self):
        labels = [label for label, _fn in sc.CHECKS]
        self.assertIn("OKF concept notes", labels)
        doc = oc.emit_doc()
        self.assertIn("`mode`", doc)
        self.assertIn("`permalink`", doc)
        self.assertIn("`generated`", doc)
        schema = json.loads(oc.SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(
            schema["properties"]["mode"]["enum"], list(oc.MODE_ORDER)
        )


if __name__ == "__main__":
    unittest.main()
