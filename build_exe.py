"""Build JARVIS.exe with PyInstaller (run on Windows).

Usage:  py build_exe.py
Produces: dist/JARVIS.exe  (onefile, CONSOLE first build for diagnosability, HTML HUD bundled)

This script only *prepares* the build. Nothing is uploaded anywhere;
publishing the exe is a separate, explicitly approved step.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HUD = ROOT / "jarvis" / "ui" / "jarvis-hud.html"


def main() -> int:
    if not HUD.exists():
        print(f"Missing HUD file: {HUD}")
        return 1
    sep = ";" if sys.platform.startswith("win") else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--console", "--noconfirm", "--clean",
        "--name", "JARVIS",
        "--add-data", f"{HUD}{sep}jarvis/ui",
        # Optional integrations are imported lazily; collect what exists.
        "--hidden-import", "webview",
        "--hidden-import", "psutil",
        "--hidden-import", "PIL",
        "--hidden-import", "pyttsx3",
        "--hidden-import", "jarvis.ai.api_client",
        "--hidden-import", "jarvis.ai.brain",
        "--hidden-import", "jarvis.ai.intents",
        "--hidden-import", "jarvis.ai.ollama_client",
        "--hidden-import", "jarvis.ui.html_app",
        "--hidden-import", "jarvis.ui.app",
        "--hidden-import", "jarvis.ui.theme",
        "--hidden-import", "jarvis.voice.tts",
        "--hidden-import", "jarvis.voice.stt",
        "--hidden-import", "jarvis.agents.manager",
        "--hidden-import", "jarvis.agents.specialist",
        "--hidden-import", "jarvis.agents.base",
        "--hidden-import", "jarvis.pc.operations",
        "--hidden-import", "jarvis.vision.screen",
        "--hidden-import", "jarvis.app",
        "--hidden-import", "jarvis.config",
        "--hidden-import", "jarvis.paths",
        "--hidden-import", "jarvis.db",
        "--hidden-import", "jarvis.state",
        "--hidden-import", "jarvis.tasks",
        "--hidden-import", "jarvis.memory",
        "--hidden-import", "jarvis.calendar_manager",
        "--hidden-import", "jarvis.communication",
        "--hidden-import", "jarvis.messaging",
        "--hidden-import", "jarvis.deps",
        "--hidden-import", "jarvis.market",
        "--hidden-import", "jarvis.marketing",
        "--hidden-import", "jarvis.media",
        "--hidden-import", "jarvis.product",
        "--hidden-import", "jarvis.research",
        "--hidden-import", "jarvis.security",
        "--hidden-import", "jarvis.self_improve",
        str(ROOT / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
