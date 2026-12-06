from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_REFERENCE = re.compile(r"""(?:href|src)=["']([^"']+)["']|url\(([^)]+)\)""")
_GENERATED = {
    "discovery.json",
    "validation.json",
    "topology_coordinates.json",
    "pt_wiring_manifest.json",
    "pt_script_commands.txt",
}


def _local_references(base: Path) -> set[str]:
    refs: set[str] = set()
    for path in base.rglob("*"):
        if not path.is_file() or path.suffix not in {".html", ".css", ".js"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in _REFERENCE.findall(text):
            raw = (match[0] or match[1]).strip().strip("\"'")
            if raw and not raw.startswith(("http:", "https:", "#", "data:", "mailto:")):
                refs.add(raw.split("?")[0])
    return refs


def test_site_and_web_local_references_resolve():
    for bundle in ("site", "web"):
        base = ROOT / bundle
        missing = [ref for ref in sorted(_local_references(base)) if not (base / ref).exists()]
        assert missing == [], f"{bundle} has broken references: {missing}"


def test_docs_reference_existing_paths():
    docs = (
        "README.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "site/README.md",
        "examples/README.md",
    )
    prefixes = ("src/", "tests/", "web/", "site/", "examples/", ".github/")
    known_files = {"pyproject.toml", "README.md", "LICENSE", "CONTRIBUTING.md", "SECURITY.md"}
    # Paths the reader is told to create, not files shipped in the repository.
    created_by_reader = {"web/topology.json"}
    for name in docs:
        text = (ROOT / name).read_text(encoding="utf-8")
        for token in re.findall(r"`([A-Za-z0-9_./-]+)`", text):
            if token in created_by_reader:
                continue
            if token.startswith(prefixes) or token in known_files:
                assert (ROOT / token).exists(), f"{name} references missing path {token}"


def test_bundles_have_no_generated_scan_outputs():
    for bundle in ("site", "web"):
        base = ROOT / bundle
        found = [str(path.relative_to(ROOT)) for path in base.rglob("*") if path.name in _GENERATED]
        assert found == [], f"{bundle} contains generated outputs: {found}"
