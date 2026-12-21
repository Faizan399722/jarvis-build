"""Media editing with FFmpeg and Pillow. Missing tools are reported, never faked."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import Config
from .db import Database
from .state import State

ROOT = Path(__file__).resolve().parent.parent.parent
MEDIA_OUT = ROOT / "media_output"

try:
    from PIL import Image, ImageEnhance  # type: ignore
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageEnhance = None  # type: ignore


class MediaAssistant:
    def __init__(self, config: Config, db: Database, state: State):
        self.config = config
        self.db = db
        self.state = state
        MEDIA_OUT.mkdir(parents=True, exist_ok=True)

    @property
    def ffmpeg(self) -> str | None:
        return shutil.which("ffmpeg")

    def capabilities(self) -> str:
        return (
            f"FFmpeg: {'available' if self.ffmpeg else 'MISSING (install ffmpeg and add to PATH)'}\n"
            f"Pillow: {'available' if Image else 'MISSING (pip install pillow)'}\n"
            "Supported: trim, extract audio, merge, subtitles, colour adjust, thumbnail, resize, enhance, basic background removal.\n"
            "Not supported without extra models: object removal / advanced inpainting."
        )

    def _run_ffmpeg(self, args: list[str]) -> str:
        if not self.ffmpeg:
            return "Unavailable: FFmpeg is not installed. Download it from https://ffmpeg.org and add it to PATH."
        cmd = [self.ffmpeg, "-y", *args]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=900, check=False)
            if result.returncode != 0:
                return f"FFmpeg failed: {result.stderr[-1200:]}"
            return f"Done. Output: {args[-1]}"
        except Exception as exc:  # noqa: BLE001
            return f"FFmpeg error: {exc}"

    # ---------- video/audio ----------
    def trim(self, src: str, start: str, duration: str, out: str = "") -> str:
        out = out or str(MEDIA_OUT / f"trim_{Path(src).stem}.mp4")
        return self._run_ffmpeg(["-ss", start, "-i", src, "-t", duration, "-c", "copy", out])

    def extract_audio(self, src: str, out: str = "") -> str:
        out = out or str(MEDIA_OUT / f"{Path(src).stem}.mp3")
        return self._run_ffmpeg(["-i", src, "-vn", "-acodec", "libmp3lame", out])

    def merge(self, files: list[str], out: str = "") -> str:
        out = out or str(MEDIA_OUT / "merged.mp4")
        if not self.ffmpeg:
            return "Unavailable: FFmpeg not installed."
        listfile = MEDIA_OUT / "concat_list.txt"
        listfile.write_text("".join(f"file '{str(Path(f).resolve())}'\n" for f in files), encoding="utf-8")
        return self._run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(listfile), "-c", "copy", out])

    def subtitles(self, src: str, srt: str, out: str = "") -> str:
        out = out or str(MEDIA_OUT / f"sub_{Path(src).stem}.mp4")
        return self._run_ffmpeg(["-i", src, "-i", srt, "-c", "copy", "-c:s", "mov_text", out])

    def transition(self, a: str, b: str, out: str = "", seconds: float = 1.0) -> str:
        out = out or str(MEDIA_OUT / "transition.mp4")
        filter_ = f"[0:v][1:v]xfade=transition=fade:duration={seconds}:offset=1[v]"
        return self._run_ffmpeg(["-i", a, "-i", b, "-filter_complex", filter_, "-map", "[v]", out])

    def color_adjust(self, src: str, brightness: float = 0.1, contrast: float = 1.1, out: str = "") -> str:
        out = out or str(MEDIA_OUT / f"color_{Path(src).stem}.mp4")
        return self._run_ffmpeg(["-i", src, "-vf", f"eq=brightness={brightness}:contrast={contrast}", out])

    def thumbnail(self, src: str, at: str = "00:00:05", out: str = "") -> str:
        out = out or str(MEDIA_OUT / f"{Path(src).stem}_thumb.jpg")
        return self._run_ffmpeg(["-ss", at, "-i", src, "-frames:v", "1", "-q:v", "2", out])

    # ---------- images ----------
    def resize_image(self, src: str, width: int, height: int | None = None, out: str = "") -> str:
        if not Image:
            return "Unavailable: Pillow not installed."
        try:
            img = Image.open(src)
            h = height or int(img.height * width / img.width)
            out = out or str(MEDIA_OUT / f"{Path(src).stem}_resized.png")
            img.resize((width, h)).save(out)
            return f"Resized image saved: {out}"
        except Exception as exc:  # noqa: BLE001
            return f"Resize failed: {exc}"

    def enhance_image(self, src: str, factor: float = 1.4, out: str = "") -> str:
        if not Image or not ImageEnhance:
            return "Unavailable: Pillow not installed."
        try:
            img = Image.open(src)
            img = ImageEnhance.Contrast(img).enhance(factor)
            img = ImageEnhance.Sharpness(img).enhance(factor)
            out = out or str(MEDIA_OUT / f"{Path(src).stem}_enhanced.png")
            img.save(out)
            return f"Enhanced image saved: {out}"
        except Exception as exc:  # noqa: BLE001
            return f"Enhance failed: {exc}"

    def background_remove(self, src: str, tolerance: int = 40, out: str = "") -> str:
        """Basic chroma/luminance-based background removal — not AI segmentation."""
        if not Image:
            return "Unavailable: Pillow not installed."
        try:
            img = Image.open(src).convert("RGBA")
            px = img.load()
            corner = px[0, 0][:3]
            for y in range(img.height):
                for x in range(img.width):
                    r, g, b, _ = px[x, y]
                    if abs(r - corner[0]) + abs(g - corner[1]) + abs(b - corner[2]) < tolerance:
                        px[x, y] = (r, g, b, 0)
            out = out or str(MEDIA_OUT / f"{Path(src).stem}_nobg.png")
            img.save(out)
            return f"Basic background removal saved: {out} (colour-based, not AI segmentation)"
        except Exception as exc:  # noqa: BLE001
            return f"Background removal failed: {exc}"

    def object_remove(self, src: str, x: int, y: int, radius: int) -> str:
        return (
            "Unavailable: object removal needs an inpainting model (e.g. OpenCV Telea or a diffusion model). "
            "This build does not include it, so no change was made."
        )

    # ---------- routing ----------
    def assist(self, task: str, files: list[str] | None = None) -> str:
        files = files or []
        low = task.lower()
        if "capabilit" in low or "what can" in low:
            return self.capabilities()
        src = files[0] if files else ""
        if "object remov" in low:
            return self.object_remove(src, 0, 0, 0)
        if "background" in low:
            return self.background_remove(src) if src else "Provide an image file path."
        if "enhance" in low:
            return self.enhance_image(src) if src else "Provide an image file path."
        if "resize" in low or "crop" in low:
            nums = re.findall(r"\d+", low)
            w = int(nums[0]) if nums else 800
            h = int(nums[1]) if len(nums) > 1 else None
            return self.resize_image(src, w, h) if src else "Provide an image file path."
        if "thumbnail" in low:
            return self.thumbnail(src) if src else "Provide a video file path."
        if "audio" in low or "extract" in low:
            return self.extract_audio(src) if src else "Provide a video file path."
        if "subtitle" in low or "caption" in low:
            srt = files[1] if len(files) > 1 else ""
            return self.subtitles(src, srt) if src and srt else "Provide a video and an .srt file."
        if "merge" in low or "join" in low:
            return self.merge(files) if len(files) >= 2 else "Provide at least two files to merge."
        if "colour" in low or "color" in low or "brightness" in low:
            return self.color_adjust(src) if src else "Provide a video file path."
        if "transition" in low:
            return self.transition(files[0], files[1]) if len(files) >= 2 else "Provide two videos."
        if "trim" in low or "cut" in low:
            numbers = re.findall(r"\d+", low)
            start = numbers[0] if numbers else "0"
            dur = numbers[1] if len(numbers) > 1 else "10"
            return self.trim(src, start, dur) if src else "Provide a video file path."
        return (
            "I couldn't map that to a media operation. Available: trim, extract audio, merge, subtitles, "
            "colour adjust, thumbnail, resize, enhance, basic background removal. "
            "Pass the file path and include it in the command."
        )
