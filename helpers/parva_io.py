#!/usr/bin/env python3
"""Parva path conventions & shared IO for the sanathanam pipeline.

Centralizes the per-parva paths (PDF, md pipeline, OCR slices, duckdb).
All parvas live under <ROOT>/Parvas/<Name>_Parva/.

Conventions (parva number N, name e.g. "sabha"):
  PDF:       <SRC>/<Name> Parva/<file>.pdf        (source scan, outside repo)
  MD:        <PARVAS>/<Name>_Parva/pdf_pipeline/<md>
  OCR:       <PARVAS>/<Name>_Parva/ocr_sanskrit/even_*.txt
  DB:        <PARVAS>/<Name>_Parva/<short>.duckdb
where <short> is the lowercased parva name (adi, sabha, vana, …) and
<PARVAS> = <ROOT>/Parvas.
"""
from pathlib import Path

ROOT = Path("/home/arun/Research/sanathanam")
PARVAS = ROOT / "Parvas"
SRC_BOOKS = Path("/mnt/scratch/sync/Books/Sanskrit/MahaBharatha")

# unified verse store (merge_verses_db.py): one table, parva column.
# Per-parva <short>.duckdb files remain as frozen merge inputs.
SHLOKAS_DB = PARVAS / "database" / "shlokas.duckdb"

# full 18-parva registry: number → (dir name, short db name). The OKF story
# and apparatus schemas derive their full parva enum from this table.
PARVA_REGISTRY = {
    1: ("Adi Parva", "adi"),
    2: ("Sabha Parva", "sabha"),
    3: ("Vana Parva", "vana"),
    4: ("Virata Parva", "virata"),
    5: ("Udyoga Parva", "udyoga"),
    6: ("Bhishma Parva", "bhishma"),
    7: ("Drona Parva", "drona"),
    8: ("Karna Parva", "karna"),
    9: ("Shalya Parva", "shalya"),
    10: ("Sauptika Parva", "sauptika"),
    11: ("Stri Parva", "stri"),
    12: ("Shanti Parva", "shanti"),
    13: ("Anushasana Parva", "anushasana"),
    14: ("Ashvamedhika Parva", "ashvamedhika"),
    15: ("Ashramavasika Parva", "ashramavasika"),
    16: ("Mausala Parva", "mausala"),
    17: ("Mahaprasthanika Parva", "mahaprasthanika"),
    18: ("Svargarohana Parva", "svargarohana"),
}
PARVA_SHORTS = tuple(short for _name, short in PARVA_REGISTRY.values())

# Observed upaparva slugs (story-frontmatter / filename prefix form) for the
# currently ingested parvas. Extend when a new parva's story arc lands; the
# OKF concept-note and ontology roster checks treat this as live truth.
UPAPARVA_REGISTRY = {
    "adi": (
        "anukramanika",
        "parvasangraha",
        "pauloma",
        "astika",
        "sambhava",
        "poushya",
        "pancaka",
        "svayamvara",
        "caitraratha",
        "viduragamanarajyalabha",
        "arjunavanavasa",
        "khandavadaha",
    ),
    "sabha": (
        "anudyutaparva",
        "dyutaparva",
        "jarasandhavadhaparva",
        "digvijayaparva",
        "sisupalavadhaparva",
        "arghaharanaparva",
        "mantraparva",
    ),
    "vana": (
        "kirmiravadhaparva",
        "arjunabhigamanaparva",
        "kairataparva",
        "indralokabhigamanparva",
        "nalopakhyanaparva",
        "tirthayatratparva",
        "jatasuravadhaparva",
        "yaksayuddhaparva",
        "nivatakavacayuddhaparva",
        "ajagaraparva",
        "markandeyasamasyaparva",
        "draupadisatyabhamasamvadaparva",
        "ghosayatratparva",
        "mrgasvapnodabhavaparva",
        "vrihidraunikaparva",
        "draupadiharanaparva",
        "ramopakhyanaparva",
        "kundalaharanaparva",
        "araneyaparva",
    ),
    "virata": (
        "gograhanaparva",
        "kicakavadhaparva",
        "pandavapravesaparva",
        "vaivahikapava",
        "virata",
    ),
    "udyoga": (
        "senodyogaparva",
        "sanjayayanaparva",
        "prajagaraparva",
        "sanatsujataparva",
        "yanasandhiparva",
        "bhagavadyanaparva",
        "sainyaniryapanaparva",
        "ulukadutagamanaparva",
        "rathatirathasankhyanaparva",
        "ambopakhyanaparva",
    ),
    "bhishma": (
        "jambukhandavinirmanaparva",
        "bhumiparva",
        "bhagavadgitaparva",
        "bhishmavadhaparva",
    ),
    "drona": (
        "dronabhishekaparva",
        "samsaptakavadhaparva",
        "abhimanyuvadhaparva",
        "pratijnaparva",
        "jayadrathavadhaparva",
        "ghatotkacavadhaparva",
        "dronavadhaparva",
        "narayanastramoksaparva",
    ),
}
UPAPARVA_SLUGS = tuple(slug for slugs in UPAPARVA_REGISTRY.values() for slug in slugs)

# Legacy prose/diacritic frontmatter strings in older Virata/Bhishma renders
# map to their canonical slug for ontology/roster parity without rewriting
# those story files (rewriting would invalidate bulk-judge ledger hashes).
UPAPARVA_LEGACY_ALIASES = {
    "Bhīṣmavadhaparva": "bhishmavadhaparva",
    "Gograhaṇaparva (Kīcakavadha arc tail)": "gograhanaparva",
    "Gograhaṇaparva (wedding close)": "gograhanaparva",
}
# Legacy frontmatter also carries numeric/titled parva values in these files.
PARVA_KEY_ALIASES = {str(n): short for n, (_name, short) in PARVA_REGISTRY.items()}
PARVA_KEY_ALIASES["Bhīṣma"] = "bhishma"


def upaparva_slug(name: str) -> str:
    """Canonical story slug: lowercase alphanumerics, any other run -> '-'."""
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def upaparva_parva(slug: str) -> str | None:
    """Parva short name owning an observed upaparva slug (registry truth)."""
    for parva, slugs in UPAPARVA_REGISTRY.items():
        if slug in slugs:
            return parva
    return None


def observed_upaparvas() -> dict[str, set[str]]:
    """parva short -> upaparva slugs actually present in story frontmatter."""
    import yaml

    out: dict[str, set[str]] = {}
    for path in sorted((PARVAS).glob("*/stories/*.md")):
        if path.name == "COVERAGE.md":
            continue
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        end = text.find("\n---", 3)
        if end == -1:
            continue
        try:
            meta = yaml.safe_load(text[3:end]) or {}
        except yaml.YAMLError:
            continue
        parva, slug = meta.get("parva"), meta.get("upaparva")
        if parva and slug:
            parva = str(parva)
            parva = PARVA_KEY_ALIASES.get(parva, parva)
            slug = str(slug)
            slug = UPAPARVA_LEGACY_ALIASES.get(slug, slug)
            out.setdefault(parva, set()).add(slug)
    return out

# parva number → (dir name, short db name) for the currently ingested parvas
# (paths/DB loops use PARVA_MAP; schema/ontology checks use PARVA_REGISTRY).
PARVA_MAP = {n: PARVA_REGISTRY[n] for n in (1, 2, 3, 4, 5, 6, 7)}


def parva_info(parva: int) -> tuple[str, Path, Path]:
    """Return (short_name, parva_dir, db_path) for a parva number."""
    if parva not in PARVA_MAP:
        raise KeyError(
            f"parva {parva} not registered in PARVA_MAP (helpers/parva_io.py)"
        )
    name, short = PARVA_MAP[parva]
    # names already end in "Parva" — don't double-append
    stem = name.replace(" ", "_")
    if stem.lower().endswith("_parva"):
        parva_dir = PARVAS / stem
    else:
        parva_dir = PARVAS / f"{stem}_Parva"
    return short, parva_dir, parva_dir / f"{short}.duckdb"


def md_path(parva: int, parva_dir: Path | None = None):
    """Path to the pdf_pipeline markdown for a parva."""
    _short, pdir, _ = parva_info(parva)
    pdir = parva_dir or pdir
    mds = sorted((pdir / "pdf_pipeline").glob("*.md"))
    if not mds:
        raise FileNotFoundError(f"no md found under {pdir / 'pdf_pipeline'}")
    return mds[0]


def ocr_dir(parva: int, parva_dir: Path | None = None):
    """Path to the OCR slice directory for a parva."""
    _, pdir, _ = parva_info(parva)
    return (parva_dir or pdir) / "ocr_sanskrit"


def find_pdf(parva: int):
    """Locate the source PDF under SRC_BOOKS for a parva (first match)."""
    entry = PARVA_MAP.get(parva)
    if not entry:
        return None
    name, _ = entry
    folder = SRC_BOOKS / name
    if not folder.exists():
        return None
    pdfs = sorted(folder.glob("*.pdf"))
    return pdfs[0] if pdfs else None
