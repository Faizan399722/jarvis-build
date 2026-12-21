"""Central theme definition — restyle here to match your mockups."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Arc-reactor palette. Change these values to re-skin all three interfaces.
BG = "#050b14"
PANEL = "#0a1626"
PANEL_2 = "#0d1e33"
GRID = "#12324d"
CYAN = "#43e8ff"
CYAN_DIM = "#1f7f96"
BLUE = "#2a7fff"
GREEN = "#3dff9e"
AMBER = "#ffc14d"
RED = "#ff4d6d"
TEXT = "#d8f4ff"
MUTED = "#6d93a8"

FONT_MAIN = ("Consolas", 10)
FONT_BOLD = ("Consolas", 11, "bold")
FONT_TITLE = ("Consolas", 16, "bold")
FONT_SMALL = ("Consolas", 9)


def blend(c1: str, c2: str, t: float) -> str:
    """Linear blend between two #rrggbb colours (t=0 → c1, t=1 → c2)."""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def configure(root: tk.Tk) -> ttk.Style:
    root.configure(bg=BG)
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("TLabel", background=BG, foreground=TEXT, font=FONT_MAIN)
    style.configure("Panel.TLabel", background=PANEL, foreground=TEXT, font=FONT_MAIN)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=FONT_SMALL)
    style.configure("Title.TLabel", background=BG, foreground=CYAN, font=FONT_TITLE)
    style.configure("Accent.TLabel", background=BG, foreground=CYAN, font=FONT_BOLD)
    style.configure("TButton", background=PANEL_2, foreground=TEXT, font=FONT_MAIN,
                    borderwidth=1, focuscolor=CYAN)
    style.map("TButton", background=[("active", GRID)], foreground=[("active", CYAN)])
    style.configure("TEntry", fieldbackground=PANEL_2, foreground=TEXT, insertcolor=CYAN)
    style.configure("TCombobox", fieldbackground=PANEL_2, foreground=TEXT)
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                    font=FONT_SMALL, rowheight=22, borderwidth=0)
    style.configure("Treeview.Heading", background=PANEL_2, foreground=CYAN, font=FONT_BOLD)
    style.map("Treeview", background=[("selected", GRID)])
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=PANEL_2, foreground=MUTED, font=FONT_BOLD,
                    padding=(14, 6))
    style.map("TNotebook.Tab", background=[("selected", GRID)], foreground=[("selected", CYAN)])
    style.configure("Horizontal.TProgressbar", background=CYAN, troughcolor=PANEL_2,
                    thickness=8, borderwidth=0)
    return style
