"""Optional dependency detection.

JARVIS degrades gracefully: if an optional package is missing the relevant
feature is disabled and clearly reported instead of pretending to work.
"""
from __future__ import annotations

import importlib.util
import shutil
from dataclasses import dataclass


@dataclass
class Dep:
    name: str
    import_name: str
    required: bool
    purpose: str

    @property
    def installed(self) -> bool:
        return importlib.util.find_spec(self.import_name) is not None


CATALOG = [
    Dep("psutil", "psutil", False, "System monitoring (ctypes fallback used)"),
    Dep("Pillow", "PIL", False, "Screenshots + image editing"),
    Dep("pyttsx3", "pyttsx3", False, "Text to speech (Windows SAPI fallback used)"),
    Dep("vosk", "vosk", False, "Offline speech recognition"),
    Dep("sounddevice", "sounddevice", False, "Microphone capture for Vosk"),
    Dep("pyautogui", "pyautogui", False, "Approved mouse/keyboard automation"),
    Dep("pytesseract", "pytesseract", False, "OCR of screenshots"),
    Dep("yfinance", "yfinance", False, "Market data (historical/delayed)"),
    Dep("duckduckgo-search", "duckduckgo_search", False, "Web search"),
    Dep("ffmpeg", "ffmpeg", False, "Media editing (system binary checked separately)"),
]


def status() -> dict[str, bool | str]:
    result: dict[str, bool | str] = {}
    for dep in CATALOG:
        if dep.name == "ffmpeg":
            result[dep.name] = shutil.which("ffmpeg") is not None
        else:
            result[dep.name] = dep.installed
    return result


def available(name: str) -> bool:
    return bool(status().get(name, False))


def describe() -> str:
    lines = []
    for name, ok in status().items():
        lines.append(f"  [{'OK' if ok else '--'}] {name}")
    return "\n".join(lines)
