"""Package the complete project into one distributable ZIP and verify its integrity."""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "JARVIS-Ultimate-AI-Assistant.zip"

EXCLUDE_DIRS = {"__pycache__", ".venv", "venv", "data", "backups", "screenshots", "media_output", "models", ".git"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".zip"}
EXCLUDE_FILES = {"config.json"}


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return False
    if path.name in EXCLUDE_FILES or path.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    return True


def main() -> int:
    files = [p for p in sorted(ROOT.rglob("*")) if p.is_file() and included(p)]
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for file in files:
            archive.write(file, Path("JARVIS") / file.relative_to(ROOT))
    with zipfile.ZipFile(OUT) as archive:
        bad = archive.testzip()
        names = archive.namelist()
    size = OUT.stat().st_size / 1024
    print(f"Created: {OUT.name} ({size:.1f} KB, {len(names)} files)")
    print(f"Integrity: {'OK' if bad is None else 'CORRUPT at ' + str(bad)}")
    for name in names:
        print(f"  {name}")
    return 0 if bad is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
