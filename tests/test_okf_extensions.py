"""Unit tests for OKF ontology extensions (S1/S2/S4 vocab + backfill).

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

import parva_io  # noqa: E402
from validators import frontmatter_schema as fs  # noqa: E402
from validators import okf_backfill as ob  # noqa: E402
from validators import ontology  # noqa: E402
from validators import static_checks as sc  # noqa: E402
from validators import story_citations as cit  # noqa: E402


def story_record(**overrides):
    rec = {
        "type": "story",
        "parva": "adi",
        "upaparva": "test",
        "adhyaya": 1,
        "verse_start": 1,
        "verse_end": 2,
        "status": "stable",
        "generated": {"by": "render_extract.py/v1", "at": "2026-12-16T00:00:00Z"},
        "sources": [
            {
                "id": "story",
                "resource": "Parvas/Adi_Parva/stories/test_1_1_1-2.md",
                "title": "test_1_1_1-2.md",
            }
        ],
    }
    rec.update(overrides)
    return rec


class SchemaS1Tests(unittest.TestCase):
    def test_future_parva_and_missing_model_pass(self):
        rec = story_record(parva="svargarohana")
        self.assertEqual(fs.validate_frontmatter(rec), [])
        rec["generated"]["model"] = "opencode-go/muse-ember-1.1"
        self.assertEqual(fs.validate_frontmatter(rec), [])

    def test_invalid_parva_and_model_fail(self):
        self.assertTrue(fs.validate_frontmatter(story_record(parva="notaparva")))
        rec = story_record()
        rec["generated"]["model"] = "bad model!"
        self.assertTrue(fs.validate_frontmatter(rec))

    def test_full_parva_registry_matches_schema(self):
        schema = json.loads((ROOT / "doc/okf/story.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(
            schema["properties"]["parva"]["enum"], list(parva_io.PARVA_SHORTS)
        )
        self.assertEqual(len(parva_io.PARVA_SHORTS), 18)
        self.assertEqual(set(parva_io.PARVA_MAP), {1, 2, 3})

    def test_citations_schema_valid_and_invalid(self):
        rec = story_record(
            citations=[
                {
                    "parva": "sabha",
                    "adhyaya": 2,
                    "verse_start": 3,
                    "verse_end": 4,
                    "kind": "claim",
                }
            ]
        )
        self.assertEqual(fs.validate_frontmatter(rec), [])
        rec["citations"][0]["kind"] = "bogus"
        self.assertTrue(fs.validate_frontmatter(rec))
        rec["citations"][0]["kind"] = "claim"
        rec["citations"][0]["extra"] = 1
        self.assertTrue(fs.validate_frontmatter(rec))


class CitationDerivationTests(unittest.TestCase):
    def setUp(self):
        self.keys = {
            (2, 1, 5),
            (2, 1, 6),
            (2, 1, 7),
            (2, 1, 8),
            (2, 2, 1),
            (2, 2, 3),
            (2, 2, 4),
        }
        self.path = Path("demo_2_1_5-8.md")
        self.body = """---
type: story
---
# Demo

## Story Analysis
The battle echoes 2.2.3–4.
BORI CE 2.2.5 should skip; in-range 2.1.6; missing 2.1.99.

### Recension note
BORI CE 2.2.6 is apparatus prose.

## 2.1.5–8 — Demo
> ब्रह्म ॥ ६ ॥

## 2.2.1 — Elsewhere
> फल ॥ १ ॥
"""

    def test_derive_primary_quoted_claim_and_skips(self):
        entries, stats = cit.derive_citations(self.body, self.path, self.keys)
        by_kind = {e["kind"]: e for e in entries}
        self.assertEqual(len(entries), 3)
        self.assertEqual(by_kind["primary"]["verse_start"], 5)
        self.assertEqual(by_kind["primary"]["verse_end"], 8)
        self.assertEqual(by_kind["quoted"]["parva"], "sabha")
        self.assertEqual(by_kind["quoted"]["verse_start"], 1)
        self.assertEqual(by_kind["claim"]["verse_start"], 3)
        self.assertEqual(by_kind["claim"]["verse_end"], 4)
        self.assertEqual(stats["quoted"], 1)
        self.assertEqual(stats["claim"], 1)
        self.assertGreaterEqual(stats["recension_skipped"], 1)
        self.assertEqual(stats["in_range_skipped"], 1)
        self.assertEqual(stats["unresolved_skipped"], 1)

    def test_validate_citations_semantics(self):
        entries, _ = cit.derive_citations(self.body, self.path, self.keys)
        rec = story_record(parva="sabha", citations=entries)
        self.assertEqual(cit.validate_citations(rec, self.path, self.keys), [])
        bad = json.loads(json.dumps(rec))
        bad["citations"][0]["verse_end"] = 7
        errs = cit.validate_citations(bad, self.path, self.keys)
        self.assertTrue(any("does not match file range" in e for e in errs))
        bad = json.loads(json.dumps(rec))
        bad["citations"][2]["verse_end"] = 2  # reversed vs 3
        errs = cit.validate_citations(bad, self.path, self.keys)
        self.assertTrue(any("must be >= verse_start" in e for e in errs))
        bad = json.loads(json.dumps(rec))
        bad["citations"][2]["verse_start"] = 99
        bad["citations"][2]["verse_end"] = 99
        errs = cit.validate_citations(bad, self.path, self.keys)
        self.assertTrue(any("does not resolve" in e for e in errs))
        ext = json.loads(json.dumps(rec))
        ext["citations"].append(
            {
                "parva": "vana",
                "adhyaya": 99,
                "verse_start": 1,
                "verse_end": 1,
                "kind": "claim",
                "external": True,
            }
        )
        self.assertEqual(cit.validate_citations(ext, self.path, self.keys), [])

    def test_derive_edges_rows(self):
        raw = self.body.replace(
            "---\n# Demo",
            "citations:\n- parva: sabha\n  adhyaya: 2\n  verse_start: 3\n  verse_end: 4\n  kind: claim\n---\n# Demo",
        )
        edges = cit.derive_citation_edges(raw, "Parvas/Sabha_Parva/stories/demo.md")
        fm_rows = [e for e in edges if e[1] is None]
        bq_rows = [e for e in edges if e[1] is not None]
        self.assertEqual(fm_rows, [("Parvas/Sabha_Parva/stories/demo.md", None, 2, 2, 3, 4, "claim")])
        self.assertTrue(all(e[6] == "quoted" for e in bq_rows))
        self.assertTrue(all(e[1] == "translation" for e in bq_rows))
        self.assertEqual({(e[2], e[3], e[4]) for e in bq_rows}, {(2, 1, 6), (2, 2, 1)})


class BackfillTransformTests(unittest.TestCase):
    def test_extract_model_conservative(self):
        raw = (
            "---\ntype: story\n---\n## X\n### Pipeline note\n"
            "Subagent (lane x) render (model `opencode-go/muse-ember-1.1` "
            "(Muse Ember); files 2.97.1–60 of this lane were authored on "
            "`inception/mercury-3`).\n"
        )
        self.assertEqual(ob.extract_model(raw), ("opencode-go/muse-ember-1.1", "found"))
        plain = "---\n---\n### Pipeline note\nRendered in the main session.\n"
        self.assertIsNone(ob.extract_model(plain)[0])
        ambiguous = (
            "---\n---\n### Pipeline note\n(model `a/one`) and (model `b/two`).\n"
        )
        slug, reason = ob.extract_model(ambiguous)
        self.assertIsNone(slug)
        self.assertTrue(reason.startswith("ambiguous:"))

    def test_insert_model_and_citations_preserve_bytes(self):
        raw = (
            "---\n"
            "type: story\n"
            "parva: sabha\n"
            "generated:\n"
            "  by: agent.render/v1\n"
            "  at: 2026-12-16T10:02:00Z\n"
            "sources:\n"
            "- id: story\n"
            "  resource: Parvas/Sabha_Parva/stories/demo_2_1_5-8.md\n"
            "  title: demo_2_1_5-8.md\n"
            "---\n\n"
            "## Story Analysis\n"
            "Cites 2.2.3.\n"
        )
        entries = [
            {
                "parva": "sabha",
                "adhyaya": 1,
                "verse_start": 5,
                "verse_end": 8,
                "kind": "primary",
            }
        ]
        out = ob.insert_model(raw, "inception/mercury-3")
        out = ob.insert_citations(out, entries)
        self.assertIn("  at: 2026-12-16T10:02:00Z\n", out)
        self.assertIn("  model: inception/mercury-3\n", out)
        fm = fs.parse_frontmatter(out)
        self.assertEqual(fm["generated"]["model"], "inception/mercury-3")
        self.assertEqual(fm["citations"], entries)
        self.assertIn("Cites 2.2.3.\n", out)


class OntologyRosterTests(unittest.TestCase):
    def test_real_docs_pass_and_roster_drift_fails(self):
        text = (ROOT / "doc/okf/ontology.md").read_text(encoding="utf-8")
        self.assertEqual(sc.ontology_roster_failures(text), [])
        bad = text.replace("`storyline`", "`storylines`", 1)
        errs = sc.ontology_roster_failures(bad)
        self.assertTrue(any("section_kinds" in e for e in errs))

    def test_roster_parser_and_schema_drift_fixture(self):
        text = """<!-- roster: node_types -->\n`a`, `b`\n<!-- /roster: node_types -->\n"""
        self.assertEqual(ontology.parse_rosters(text), {"node_types": ["a", "b"]})
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "story.v1.json").write_text(
                json.dumps({"properties": {"parva": {"enum": ["adi"]}}}),
                encoding="utf-8",
            )
            (d / "apparatus.v1.json").write_text(
                json.dumps({"properties": {"parva": {"enum": ["adi"]}}}),
                encoding="utf-8",
            )
            errs = sc.ontology_roster_failures(
                (ROOT / "doc/okf/ontology.md").read_text(encoding="utf-8"), d
            )
            self.assertTrue(any("story.v1.json parva enum" in e for e in errs))

    def test_classification_vocabulary(self):
        self.assertEqual(ontology.classify_section_kind("Storyline"), "storyline")
        self.assertEqual(ontology.classify_section_kind("Story Analysis"), "story_analysis")
        self.assertEqual(ontology.classify_section_kind("Themes"), "story_analysis")
        self.assertEqual(ontology.classify_section_kind("2.1.1–2 — Foo"), "translation")
        self.assertEqual(ontology.classify_section_kind("1–3 — The Wedding"), "translation")
        self.assertEqual(ontology.classify_section_kind("The human moment"), "human_moment")
        self.assertEqual(ontology.classify_section_kind("Embedding-confirmed resonances"), "resonance")
        self.assertEqual(ontology.classify_section_kind("Recension note"), "recension")
        self.assertEqual(ontology.classify_section_kind("Pipeline note"), "pipeline")
        self.assertEqual(ontology.classify_section_kind("Appendix"), "other")



class KathaExtensionsTests(unittest.TestCase):
    def test_parse_verse_spec_and_scope_kind(self):
        import katha_query as kq

        self.assertEqual(kq.parse_verse_spec("2.1.20"), (2, 1, 20))
        with self.assertRaises(ValueError):
            kq.parse_verse_spec("2.1")
        conds, params = kq._scope(2, "mantraparva", 1, "mantra", "translation")
        self.assertEqual(conds[-1], "section_kind = ?")
        self.assertEqual(params[-1], "translation")

    def test_expected_citation_edges_fixture_count(self):
        import katha_fresh as kf

        body = (
            "---\n"
            "type: story\n"
            "parva: sabha\n"
            "adhyaya: 1\n"
            "generated:\n  model: inception/mercury-3\n"
            "citations:\n"
            "- parva: sabha\n  adhyaya: 1\n  verse_start: 5\n  verse_end: 8\n  kind: primary\n"
            "- parva: sabha\n  adhyaya: 2\n  verse_start: 3\n  verse_end: 4\n  kind: claim\n"
            "---\n\n"
            "## 2.1.5–8 — Demo\n"
            "> ब्रह्म ॥ ६ ॥\n"
        )
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            rel = "Parvas/Sabha_Parva/stories/demo_2_1_5-8.md"
            path = base / rel
            path.parent.mkdir(parents=True)
            path.write_text(body, encoding="utf-8")
            with mock.patch.object(kf, "ROOT", base), mock.patch.object(
                kf, "discover_stories", return_value=[(2, rel)]
            ), mock.patch.object(
                kf, "_store_cells", return_value={(2, 1, 6): "ब्रह्म ॥ ६ ॥"}
            ):
                edges = kf.expected_citation_edges()
        self.assertEqual(len(edges), 3)
        self.assertEqual(
            {(e[1], e[6]) for e in edges},
            {(None, "primary"), (None, "claim"), ("translation", "quoted")},
        )


if __name__ == "__main__":
    unittest.main()
