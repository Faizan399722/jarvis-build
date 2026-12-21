"""Screen understanding: capture, OCR and optional AI description."""
from __future__ import annotations

from ..ai.brain import Brain
from ..pc.operations import PCOperations


class ScreenUnderstanding:
    def __init__(self, pc: PCOperations, brain: Brain):
        self.pc = pc
        self.brain = brain

    def capture(self) -> str:
        return self.pc.screenshot()

    def read_text(self) -> str:
        path = self.pc.screenshot("ocr_temp.png")
        if not path.lower().endswith(".png"):
            return path
        text = self.pc.ocr(path)
        return text or "(no text detected on screen)"

    def describe(self, question: str = "What is on the screen?") -> str:
        path = self.pc.screenshot()
        if not path.lower().endswith(".png"):
            return path
        text = self.pc.ocr(path)
        if not text.strip():
            return "Screen captured but OCR found no readable text (install Tesseract OCR for text understanding)."
        prompt = f"Screen OCR text:\n{text[:4000]}\n\nQuestion: {question}"
        return self.brain.respond(prompt)
