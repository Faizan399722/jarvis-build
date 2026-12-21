"""Approved computer-control operations. Nothing destructive without confirmation."""
from __future__ import annotations

import csv
import ctypes
import io
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from ..config import Config
from ..db import Database
from ..security import SecurityManager
from ..state import State

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore

try:
    from PIL import ImageGrab  # type: ignore
except ImportError:  # pragma: no cover
    ImageGrab = None  # type: ignore

try:
    import pyautogui  # type: ignore
except ImportError:  # pragma: no cover
    pyautogui = None  # type: ignore

try:
    import pytesseract  # type: ignore
except ImportError:  # pragma: no cover
    pytesseract = None  # type: ignore

ROOT = Path(__file__).resolve().parent.parent.parent
SCREENSHOT_DIR = ROOT / "screenshots"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_ulong), ("dwHighDateTime", ctypes.c_ulong)]

    def value(self) -> int:
        return (self.dwHighDateTime << 32) | self.dwLowDateTime


class PCOperations:
    _gpu_cache: str | None = None

    def __init__(self, config: Config, db: Database, state: State, security: SecurityManager):
        self.config = config
        self.db = db
        self.state = state
        self.security = security
        self._cpu_prev: tuple[int, int] | None = None
        self._proc_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])

    # ---------- system ----------
    def _memory(self) -> tuple[float, float, float]:
        """Return (percent, used_gb, total_gb) using psutil or Win32 ctypes."""
        if psutil:
            vm = psutil.virtual_memory()
            return vm.percent, vm.used / (1024 ** 3), vm.total / (1024 ** 3)
        if os.name == "nt":
            stat = _MemoryStatus()
            stat.dwLength = ctypes.sizeof(_MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total = stat.ullTotalPhys
                used = total - stat.ullAvailPhys
                return used / total * 100, used / (1024 ** 3), total / (1024 ** 3)
        return 0.0, 0.0, 0.0

    def _cpu_percent(self) -> float:
        if psutil:
            return float(psutil.cpu_percent(interval=0.1))
        if os.name != "nt":
            return 0.0
        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        if not ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return 0.0
        total = kernel.value() + user.value()
        busy = total - idle.value()
        prev = self._cpu_prev
        self._cpu_prev = (busy, total)
        if prev is None or total <= prev[1]:
            return 0.0
        return max(0.0, min(100.0, (busy - prev[0]) / (total - prev[1]) * 100))

    @staticmethod
    def _uptime_seconds() -> int:
        if psutil:
            return int(time.time() - psutil.boot_time())
        if os.name == "nt":
            return int(ctypes.windll.kernel32.GetTickCount64() / 1000)
        return 0

    def system_info(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "os": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": platform.python_version(),
        }
        ram_percent, ram_used, ram_total = self._memory()
        disk = shutil.disk_usage(str(ROOT))
        info.update({
            "cpu_percent": round(self._cpu_percent(), 1),
            "cpu_cores": os.cpu_count(),
            "ram_percent": round(ram_percent, 1),
            "ram_used_gb": round(ram_used, 2),
            "ram_total_gb": round(ram_total, 2),
            "disk_percent": round(disk.used / disk.total * 100, 1),
            "disk_free_gb": round(disk.free / (1024 ** 3), 2),
            "disk_total_gb": round(disk.total / (1024 ** 3), 2),
            "uptime_seconds": self._uptime_seconds(),
            "process_count": len(self.processes(500)),
        })
        try:
            gpu = self._gpu_info()
            if gpu:
                info["gpu"] = gpu
        except Exception:  # noqa: BLE001
            pass
        self.state.metrics = info
        return info

    @classmethod
    def _gpu_info(cls) -> str:
        if cls._gpu_cache is not None:
            return cls._gpu_cache
        result = ""
        if shutil.which("nvidia-smi"):
            try:
                result = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"],
                    capture_output=True, text=True, timeout=10, check=False,
                    creationflags=_NO_WINDOW,
                ).stdout.strip()
            except Exception:  # noqa: BLE001
                result = ""
        if not result and os.name == "nt" and shutil.which("powershell"):
            try:
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name"],
                    capture_output=True, text=True, timeout=15, check=False,
                    creationflags=_NO_WINDOW,
                ).stdout.strip()
            except Exception:  # noqa: BLE001
                result = ""
        cls._gpu_cache = result or "No GPU information available"
        return cls._gpu_cache

    def processes(self, limit: int = 12) -> list[dict[str, Any]]:
        if psutil:
            procs = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
                try:
                    procs.append({
                        "pid": p.info["pid"],
                        "name": p.info["name"],
                        "cpu": round(float(p.info["cpu_percent"] or 0), 1),
                        "mem": round(float(p.info["memory_percent"] or 0), 1),
                    })
                except Exception:  # noqa: BLE001
                    continue
            return sorted(procs, key=lambda x: x["cpu"] + x["mem"], reverse=True)[:limit]
        now = time.time()
        if now - self._proc_cache[0] < 5:
            return self._proc_cache[1][:limit]
        rows: list[dict[str, Any]] = []
        try:
            out = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                timeout=15, check=False, creationflags=_NO_WINDOW,
            ).stdout
            for parts in csv.reader(io.StringIO(out)):
                if len(parts) < 5:
                    continue
                try:
                    mem_mb = float(parts[4].replace(",", "").replace(" K", "")) / 1024
                except ValueError:
                    mem_mb = 0.0
                rows.append({"pid": parts[1], "name": parts[0], "cpu": 0.0, "mem": round(mem_mb, 1)})
        except Exception:  # noqa: BLE001
            rows = []
        rows.sort(key=lambda x: x["mem"], reverse=True)
        self._proc_cache = (now, rows)
        return rows[:limit]

    # ---------- applications ----------
    def open_app(self, name: str) -> str:
        name = (name or "").strip()
        if not name:
            return "No application specified."
        exe = name if name.lower().endswith(".exe") else f"{name}.exe"
        if not self.security.app_allowed(exe):
            if not self.security.confirm(
                "allow_application", exe,
                "This application is not in the allowlist. Approve adding it and launching it?",
            ):
                return f"Launch of '{exe}' denied by security policy."
            self.security.add_allowed_app(exe)
        if not self.security.confirm("open_application", exe, "Opening an approved application."):
            return "Launch cancelled."
        try:
            subprocess.Popen(exe, shell=True)
            return f"Launched {exe}"
        except Exception as exc:  # noqa: BLE001
            return f"Could not launch {exe}: {exc}"

    def close_app(self, name: str) -> str:
        if not self.security.confirm("close_application", name, "The application will be asked to close."):
            return "Close cancelled."
        if psutil:
            count = 0
            for p in psutil.process_iter(["name"]):
                try:
                    if name.lower() in (p.info["name"] or "").lower():
                        p.terminate()
                        count += 1
                except Exception:  # noqa: BLE001
                    continue
            return f"Requested close for {count} process(es) matching '{name}'."
        return "psutil required to close applications."

    # ---------- files ----------
    def open_path(self, path: str) -> str:
        ok, reason = self.security.path_allowed(path)
        if not ok:
            return f"Blocked: {reason}"
        p = Path(path).expanduser()
        if not p.exists():
            return f"Path does not exist: {p}"
        try:
            if p.is_dir():
                os.startfile(str(p))  # type: ignore[attr-defined]
            else:
                os.startfile(str(p))  # type: ignore[attr-defined]
            return f"Opened {p}"
        except Exception as exc:  # noqa: BLE001
            return f"Could not open {p}: {exc}"

    def find_files(self, query: str, roots: list[str] | None = None, limit: int = 25) -> list[str]:
        roots = roots or self.config.get("security", "allowed_roots", []) or [str(Path.home())]
        found: list[str] = []
        for root in roots:
            base = Path(root)
            if not base.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")][:200]
                for fn in filenames:
                    if query.lower() in fn.lower():
                        found.append(os.path.join(dirpath, fn))
                        if len(found) >= limit:
                            return found
        return found

    def create_folder(self, path: str) -> str:
        ok, reason = self.security.path_allowed(path)
        if not ok:
            return f"Blocked: {reason}"
        p = Path(path).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
            return f"Folder ready: {p}"
        except Exception as exc:  # noqa: BLE001
            return f"Could not create folder: {exc}"

    def read_file(self, path: str, max_chars: int = 6000) -> str:
        ok, reason = self.security.path_allowed(path)
        if not ok:
            return f"Blocked: {reason}"
        p = Path(path).expanduser()
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            return text[:max_chars] + ("\n…[truncated]" if len(text) > max_chars else "")
        except Exception as exc:  # noqa: BLE001
            return f"Could not read file: {exc}"

    def delete_path(self, path: str) -> str:
        ok, reason = self.security.path_allowed(path)
        if not ok:
            return f"Blocked: {reason}"
        p = Path(path).expanduser()
        if not self.security.confirm(
            "delete_file", str(p),
            "This is destructive. The item will be moved to the recycle bin where possible.",
        ):
            return "Deletion cancelled by user."
        try:
            try:
                from send2trash import send2trash  # type: ignore
                send2trash(str(p))
                return f"Moved to recycle bin: {p}"
            except ImportError:
                if p.is_file():
                    p.unlink()
                else:
                    shutil.rmtree(p)
                return f"Permanently deleted (send2trash not installed): {p}"
        except Exception as exc:  # noqa: BLE001
            return f"Delete failed: {exc}"

    def organize_folder(self, path: str) -> str:
        """Group files into folders by extension. Non-destructive (moves only)."""
        ok, reason = self.security.path_allowed(path)
        if not ok:
            return f"Blocked: {reason}"
        base = Path(path).expanduser()
        if not base.is_dir():
            return "Not a folder."
        if not self.security.confirm("organize_files", str(base), "Files will be moved into type-based subfolders."):
            return "Organization cancelled."
        moved = 0
        for f in base.iterdir():
            if f.is_file():
                folder = base / (f.suffix[1:].lower() or "other")
                folder.mkdir(exist_ok=True)
                shutil.move(str(f), str(folder / f.name))
                moved += 1
        return f"Organized {moved} file(s) in {base}"

    # ---------- screenshot + OCR ----------
    def screenshot(self, name: str = "") -> str:
        if self.config.get("security", "screenshot_privacy_confirm", True):
            if not self.security.confirm("screenshot", "desktop", "Capturing the entire screen."):
                return "Screenshot cancelled by user."
        if not ImageGrab:
            return "Screenshot unavailable: install Pillow (pip install pillow)."
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        filename = name or f"jarvis_{time.strftime('%Y%m%d_%H%M%S')}.png"
        path = SCREENSHOT_DIR / filename
        try:
            ImageGrab.grab().save(str(path))
            self.state.emit("log", level="info", message=f"Screenshot saved: {path}")
            return str(path)
        except Exception as exc:  # noqa: BLE001
            return f"Screenshot failed: {exc}"

    def ocr(self, image_path: str) -> str:
        if not pytesseract or not shutil.which("tesseract"):
            return (
                "OCR unavailable: install pytesseract and the Tesseract OCR binary "
                "(https://github.com/tesseract-ocr/tesseract)."
            )
        try:
            from PIL import Image  # type: ignore
            return pytesseract.image_to_string(Image.open(image_path))
        except Exception as exc:  # noqa: BLE001
            return f"OCR failed: {exc}"

    def ocr_screen(self) -> str:
        path = self.screenshot("ocr_temp.png")
        if not path.endswith(".png") or "cancelled" in path.lower() or "unavailable" in path.lower():
            return path
        return self.ocr(path)

    # ---------- automation ----------
    def click(self, x: int, y: int) -> str:
        if not pyautogui:
            return "Mouse control unavailable: install pyautogui."
        if not self.security.confirm("mouse_click", f"{x},{y}", "JARVIS will move the cursor and click."):
            return "Click cancelled."
        pyautogui.click(x, y)
        return f"Clicked at ({x}, {y})"

    def type_text(self, text: str) -> str:
        if not pyautogui:
            return "Keyboard control unavailable: install pyautogui."
        if not self.security.confirm("keyboard_input", "active window", "JARVIS will type text into the active window."):
            return "Typing cancelled."
        pyautogui.write(text, interval=0.02)
        return f"Typed {len(text)} characters"

    # ---------- terminal ----------
    def run_command(self, command: str) -> str:
        if not self.security.command_allowed(command):
            return "Command blocked: only a small read-only allowlist is permitted (no pipes/redirects)."
        if not self.security.confirm("terminal_command", command, "Running a read-only allowlisted command."):
            return "Command cancelled."
        try:
            out = subprocess.run(
                command, shell=True, capture_output=True, text=True, timeout=30, check=False
            )
            return (out.stdout or out.stderr or "(no output)")[:6000]
        except Exception as exc:  # noqa: BLE001
            return f"Command failed: {exc}"

    def workflow(self, steps: list[dict[str, Any]]) -> list[str]:
        """Run a sequence of approved operations. Used by PC Operator mode."""
        results = []
        for i, step in enumerate(steps, 1):
            if self.state.cancelled():
                results.append(f"[{i}] cancelled by emergency stop")
                break
            results.append(f"[{i}] {step.get('description', 'step')}: {step.get('result', 'pending')}")
        return results
