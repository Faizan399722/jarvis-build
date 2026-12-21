#!/usr/bin/env python3
"""J.A.R.V.I.S. entry point.

Usage:
    py main.py             Launch the desktop app (HTML interface if
                           pywebview is installed, else Tkinter)
    py main.py --tk        Force the classic Tkinter interface
    py main.py --cli       Headless command-line mode (great for testing)
    py main.py --check     Print dependency/diagnostic report and exit
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(ROOT))

from jarvis import APP_NAME, __version__  # noqa: E402
from jarvis.config import CONFIG_PATH, Config  # noqa: E402
from jarvis import deps  # noqa: E402


def ensure_config() -> None:
    if CONFIG_PATH.exists():
        return
    from jarvis.paths import resource_root

    example = resource_root() / "config.example.json"
    if example.exists():
        shutil.copy2(example, CONFIG_PATH)
    else:
        Config().save()


def check() -> int:
    print(f"{APP_NAME} v{__version__} diagnostics")
    print("=" * 46)
    print("Dependencies:")
    print(deps.describe())
    print("\nOllama models (if running):")
    try:
        from jarvis.ai.ollama_client import OllamaClient
        client = OllamaClient(Config())
        models = client.list_models()
        print("  " + ("\n  ".join(models) if models else "none detected — app will use offline rules engine"))
    except Exception as exc:  # noqa: BLE001
        print(f"  unavailable: {exc}")
    print("\nAPI brain (keys masked):")
    try:
        from jarvis.ai.api_client import provider_status
        for name, info in provider_status(Config()).items():
            if name == "custom" and not info["linked"]:
                continue
            if info.get("no_public_api") and not info["linked"]:
                print(f"  {info['label']}: {info['note']}")
                continue
            via = f" via {info['via']}" if info.get("via") else ""
            state = f"linked {info['key_hint']} · {info['model']}{via}" \
                if info["linked"] else "not linked (no key in config.json)"
            print(f"  {info['label']}: {state}")
    except Exception as exc:  # noqa: BLE001
        print(f"  unavailable: {exc}")
    print("\nElevenLabs voice:")
    try:
        from jarvis.state import State
        from jarvis.voice.tts import TextToSpeech
        info = TextToSpeech(Config(), State()).elevenlabs_status()
        print("  linked " + info["key_hint"] + f" · voice {info['voice_id']}"
              if info["linked"] else "  not linked (no key in config.json)")
    except Exception as exc:  # noqa: BLE001
        print(f"  unavailable: {exc}")
    print("\nFree messaging (secrets masked):")
    try:
        from jarvis.messaging import Messaging
        for name, info in Messaging(Config()).channel_status().items():
            hint = info.get("key_hint") or info.get("token_hint") \
                or info.get("topic_hint") or ""
            print(f"  {name}: " + (f"linked {hint}" if info["linked"]
                                   else "not set up (Settings)")
                  + ("" if info["enabled"] else " [turned off]"))
    except Exception as exc:  # noqa: BLE001
        print(f"  unavailable: {exc}")
    print("\nVosk STT:")
    try:
        from jarvis.voice.stt import VoiceListener
        from jarvis.state import State
        print("  " + VoiceListener(Config(), State(), lambda *_: None).diagnose())
    except Exception as exc:  # noqa: BLE001
        print(f"  {exc}")
    return 0


def cli() -> int:
    from jarvis.app import JarvisApp
    app = JarvisApp()
    app.config.set("voice", "speak_responses", False)  # keep the terminal quiet

    def headless_confirm(title: str, details: str) -> bool:
        print(f"\n[CONFIRMATION REQUIRED] {title}\n{details}\n")
        try:
            return input("Approve? [y/N]: ").strip().lower() in ("y", "yes")
        except EOFError:
            return False

    app.state.headless_confirm = headless_confirm
    print(f"{APP_NAME} v{__version__} — CLI mode. Type 'exit' to quit, 'help' for commands.")
    try:
        while True:
            try:
                text = input("JARVIS> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                continue
            if text.lower() in ("exit", "quit"):
                break
            if text.lower() == "status":
                print(app.status())
                continue
            print(app.process(text, source="cli"))
    finally:
        app.shutdown()
    return 0


def gui(force_tk: bool = False) -> int:
    from jarvis.app import JarvisApp

    if not force_tk:
        try:
            from jarvis.ui.html_app import run_html_ui
        except Exception as exc:  # noqa: BLE001
            print(f"HTML interface unavailable ({exc}); using Tkinter interface.")
        else:
            app = JarvisApp()
            try:
                return run_html_ui(app)
            except ImportError:
                print("pywebview is not installed, so the HTML interface cannot "
                      "open. Falling back to the Tkinter interface.")
                print("Install it with:  py -m pip install pywebview")
                try:
                    app.shutdown()
                except Exception:  # noqa: BLE001
                    pass
    try:
        import tkinter  # noqa: F401
    except ImportError:
        print("Tkinter is required for the desktop UI but is not installed.")
        print("On Windows, reinstall Python with 'tcl/tk and IDLE' selected.")
        return 1
    from jarvis.ui.app import JarvisUI
    app = JarvisApp()
    ui = JarvisUI(app)
    ui.run()
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} desktop AI assistant")
    parser.add_argument("--cli", action="store_true", help="Run in headless CLI mode")
    parser.add_argument("--check", action="store_true", help="Print diagnostics and exit")
    parser.add_argument("--tk", action="store_true",
                        help="Force the classic Tkinter interface instead of HTML")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ensure_config()
    if args.check:
        return check()
    if args.cli:
        return cli()
    return gui(force_tk=args.tk)


if __name__ == "__main__":
    sys.exit(main())
