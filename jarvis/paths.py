"""Filesystem roots that work from source and from the frozen exe.

PyInstaller onefile extracts bundled files to a temporary folder
(``sys._MEIPASS``) that is deleted when the app exits. Anything the user
must keep — config.json with their API keys, the SQLite database,
screenshots, exports — must therefore live next to JARVIS.exe, never
under ``__file__``. Bundled read-only resources (the HUD) are the
opposite: they live under ``sys._MEIPASS`` in the exe and in the project
tree when running from source.
"""
from __future__ import annotations

import sys
from pathlib import Path


def app_root(
    *,
    frozen: bool | None = None,
    executable: str | Path | None = None,
    module_file: str | Path | None = None,
) -> Path:
    """Writable root: folder containing JARVIS.exe, or the project root."""
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        exe = Path(executable if executable is not None else sys.executable)
        return exe.resolve().parent
    here = Path(module_file if module_file is not None else __file__).resolve()
    # jarvis/paths.py -> jarvis/ -> project root
    return here.parent.parent


def resource_root(
    *,
    meipass: str | Path | None = None,
    module_file: str | Path | None = None,
) -> Path:
    """Read-only bundled resources root (HUD etc.)."""
    bundled = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled).resolve()
    here = Path(module_file if module_file is not None else __file__).resolve()
    return here.parent.parent
