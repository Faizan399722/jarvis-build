"""Three integrated interfaces modelled on the JARVIS mockups.

1. AI Operating System  (Command Center dashboard)
2. AI Command Layer     (conversation, task plans, governance)
3. JARVIS Core          (brain, memory, agents, calendar, market, config, logs)

Everything shares one application state and one event bus.
"""
from __future__ import annotations

import datetime
import math
import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Any, Callable

from . import theme as T

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover
    psutil = None  # type: ignore


class Gauge:
    """Circular percentage gauge drawn on a canvas."""

    def __init__(self, parent: tk.Widget, label: str, color: str, size: int = 74):
        self.size = size
        self.label = label
        self.color = color
        self.value = -1.0
        self.canvas = tk.Canvas(parent, width=size, height=size + 20, bg=T.PANEL, highlightthickness=0)
        self.canvas.pack(side="left", padx=2)
        self.set(0)

    def set(self, value: float) -> None:
        value = max(0.0, min(100.0, float(value)))
        if abs(value - self.value) < 0.5:
            return
        self.value = value
        c, s, pad = self.canvas, self.size, 10
        c.delete("all")
        box = (pad, pad, s - pad, s - pad)
        c.create_oval(*box, outline=T.GRID, width=6)
        if value >= 1:
            c.create_arc(*box, start=90, extent=-value * 3.6, style="arc", outline=self.color, width=6)
        c.create_text(s / 2, s / 2 - 3, text=f"{value:.0f}%", fill=T.TEXT, font=("Consolas", 10, "bold"))
        c.create_text(s / 2, s + 6, text=self.label, fill=T.MUTED, font=("Consolas", 7))


class JarvisUI:
    COMMAND_PLACEHOLDER = "Ask anything. Automate anything…"

    def __init__(self, app: Any):
        self.app = app
        self.state = app.state
        self.state.ui_attached = True
        self.root = tk.Tk()
        self.root.title("J.A.R.V.I.S. — Just A Rather Very Intelligent System")
        self.root.geometry("1440x900")
        self.root.minsize(1180, 720)
        T.configure(self.root)

        self._running = True
        self._angle = 0
        self._dialogs: dict[str, tk.Toplevel] = {}
        self._started = time.time()
        self._stats = {"commands": 0, "tasks": 0, "agents": 0}
        self._done_task_ids: set[str] = set()
        self._focus_mode = False
        self._speak_saved = True
        self.preferred_agent = ""
        self._latest_processes: list[dict[str, Any]] = []
        self._suggestions: list[dict[str, Any]] = []
        self._screen = "os"
        self._core_section = "brain"

        self._build_header()
        self._build_bottom_bar()
        self._build_body()
        self._build_all_screens()

        self.state.subscribe(lambda event: None)  # UI reads the event queue itself
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(120, self._poll_events)
        self.root.after(80, self._animate)
        self.root.after(2500, self._slow_refresh)
        threading.Thread(target=self._metrics_loop, daemon=True, name="jarvis-metrics").start()

    # =====================================================================
    # Building blocks
    # =====================================================================
    def _panel(self, parent: tk.Widget, title: str, accent: str = T.CYAN) -> tuple[tk.Frame, tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=T.PANEL, highlightbackground=T.GRID, highlightthickness=1)
        head = tk.Frame(outer, bg=T.PANEL)
        head.pack(fill="x", padx=9, pady=(5, 0))
        tk.Label(head, text=title, bg=T.PANEL, fg=accent,
                 font=("Consolas", 9, "bold")).pack(side="left")
        body = tk.Frame(outer, bg=T.PANEL)
        body.pack(fill="both", expand=True, padx=6, pady=5)
        return outer, body, head

    def _button(self, parent: tk.Widget, text: str, command: Callable[[], Any],
                fg: str = T.CYAN, bg: str = T.PANEL_2, width: int | None = None,
                font: tuple = ("Consolas", 8, "bold")) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg, activebackground=T.GRID,
            activeforeground=T.CYAN, relief="flat", font=font, cursor="hand2",
            padx=8, pady=3, width=width or 0, bd=0,
        )

    def _text_box(self, parent: tk.Widget, height: int = 8, wrap: str = "word") -> tk.Text:
        frame = tk.Frame(parent, bg=T.PANEL)
        frame.pack(fill="both", expand=True)
        widget = tk.Text(
            frame, height=height, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
            font=("Consolas", 8), relief="flat", wrap=wrap, padx=8, pady=6, bd=0,
        )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=scroll.set)
        widget.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for tag, color in (("user", T.CYAN), ("assistant", T.TEXT), ("system", T.MUTED),
                           ("error", T.RED), ("success", T.GREEN), ("warn", T.AMBER)):
            widget.tag_configure(tag, foreground=color)
        widget.configure(state="normal")
        return widget

    def _tree(self, parent: tk.Widget, columns: tuple[str, ...],
              widths: dict[str, int], height: int = 7) -> ttk.Treeview:
        frame = tk.Frame(parent, bg=T.PANEL)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=height)
        for col in columns:
            tree.heading(col, text=col.upper())
            tree.column(col, width=widths.get(col, 100), anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    @staticmethod
    def _append(widget: tk.Text, text: str, tag: str = "assistant", limit: int = 12000) -> None:
        widget.insert("end", text.rstrip() + "\n", tag)
        widget.see("end")
        try:
            if int(widget.index("end-1c").split(".")[0]) > limit // 60:
                widget.delete("1.0", "300.0")
        except Exception:  # noqa: BLE001
            pass

    def _bg(self, fn: Callable[[], Any], done: Callable[[Any], None] | None = None) -> None:
        def runner() -> None:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                result = f"Error: {exc}"
            if done is not None:
                self.root.after(0, lambda: done(result))
        threading.Thread(target=runner, daemon=True).start()

    @staticmethod
    def _placeholder(entry: tk.Entry, text: str) -> None:
        entry.insert(0, text)
        entry.config(fg=T.MUTED)

        def focus_in(_event: Any) -> None:
            if entry.get() == text:
                entry.delete(0, "end")
                entry.config(fg=T.TEXT)

        def focus_out(_event: Any) -> None:
            if not entry.get().strip():
                entry.delete(0, "end")
                entry.insert(0, text)
                entry.config(fg=T.MUTED)

        entry.bind("<FocusIn>", focus_in)
        entry.bind("<FocusOut>", focus_out)

    # =====================================================================
    # Header / sidebar / footer
    # =====================================================================
    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=T.PANEL, height=64, highlightbackground=T.GRID, highlightthickness=1)
        header.pack(fill="x", side="top")

        logo = tk.Frame(header, bg=T.PANEL)
        logo.pack(side="left", padx=(14, 18), pady=8)
        badge = tk.Canvas(logo, width=40, height=40, bg=T.PANEL, highlightthickness=0)
        badge.pack(side="left", padx=(0, 8))
        badge.create_oval(4, 4, 36, 36, outline=T.CYAN, width=2)
        badge.create_oval(12, 12, 28, 28, outline=T.CYAN_DIM, width=1)
        badge.create_text(20, 20, text="J", fill=T.CYAN, font=("Consolas", 15, "bold"))
        names = tk.Frame(logo, bg=T.PANEL)
        names.pack(side="left")
        tk.Label(names, text="JARVIS", fg=T.CYAN, bg=T.PANEL, font=("Consolas", 16, "bold")).pack(anchor="w")
        tk.Label(names, text="COMMAND CENTER", fg=T.MUTED, bg=T.PANEL,
                 font=("Consolas", 7)).pack(anchor="w")

        self.clock_label = tk.Label(header, text="", fg=T.TEXT, bg=T.PANEL, font=("Consolas", 10, "bold"))
        self.clock_label.pack(side="left", padx=10)
        self.header_status = tk.Label(header, text="● SYSTEM STATUS  OPTIMAL", fg=T.GREEN,
                                      bg=T.PANEL, font=("Consolas", 8, "bold"))
        self.header_status.pack(side="left", padx=10)

        right = tk.Frame(header, bg=T.PANEL)
        right.pack(side="right", padx=10)
        self.search_var = tk.StringVar()
        search = tk.Entry(right, textvariable=self.search_var, bg=T.PANEL_2, fg=T.TEXT,
                          insertbackground=T.CYAN, font=("Consolas", 9), relief="flat", width=20)
        search.pack(side="left", ipady=4, padx=4)
        self._placeholder(search, "Search / command…")
        search.bind("<Return>", lambda _e: self._header_search(search))
        self.mic_header = self._button(right, "MIC: OFF", self._toggle_mic, fg=T.MUTED)
        self.mic_header.pack(side="left", padx=3)
        self._button(right, "EMERGENCY STOP", self._emergency, fg=T.RED, bg="#3a0d18").pack(side="left", padx=3)
        self._button(right, "RESET STOP", self._reset_stop, fg=T.AMBER).pack(side="left", padx=3)
        tk.Label(right, text="OPERATOR", fg=T.MUTED, bg=T.PANEL,
                 font=("Consolas", 7)).pack(side="left", padx=(10, 0))
        self._tick_clock()

    def _header_search(self, entry: tk.Entry) -> None:
        text = self.search_var.get().strip()
        if not text or text == "Search / command…":
            return
        self.search_var.set("")
        self._send(text)

    def _build_body(self) -> None:
        self.body = tk.Frame(self.root, bg=T.BG)
        self.body.pack(fill="both", expand=True)
        self._build_sidebar(self.body)
        self.content = tk.Frame(self.body, bg=T.BG)
        self.content.pack(side="left", fill="both", expand=True, padx=(4, 8), pady=6)

    def _build_sidebar(self, parent: tk.Widget) -> None:
        side = tk.Frame(parent, bg=T.PANEL, width=206, highlightbackground=T.GRID, highlightthickness=1)
        side.pack(side="left", fill="y", padx=(8, 4), pady=6)
        side.pack_propagate(False)

        self.nav_buttons: dict[str, tk.Button] = {}

        def nav(key: str, text: str, command: Callable[[], Any]) -> None:
            btn = tk.Button(
                side, text=text, command=command, anchor="w", bg=T.PANEL, fg=T.MUTED,
                activebackground=T.PANEL_2, activeforeground=T.CYAN, relief="flat",
                font=("Consolas", 9), padx=14, pady=4, bd=0, cursor="hand2",
            )
            btn.pack(fill="x", pady=1)
            self.nav_buttons[key] = btn

        nav("os", "▣  Command Center", lambda: self._show_screen("os"))
        nav("command", "◈  AI Command Layer", lambda: self._show_screen("command"))
        nav("core", "◎  JARVIS Core", lambda: self._show_screen("core"))
        tk.Frame(side, bg=T.GRID, height=1).pack(fill="x", padx=10, pady=6)
        nav("brain", "◉  AI Core", lambda: self._goto_core("brain"))
        nav("agents", "⬡  Agents", lambda: self._goto_core("agents"))
        nav("tasks", "☰  Tasks", lambda: self._show_screen("command"))
        nav("calendar", "▦  Calendar", lambda: self._goto_core("calendar"))
        nav("memory", "▤  Memory", lambda: self._goto_core("memory"))
        nav("conversations", "▭  Conversations", lambda: self._show_screen("command"))
        nav("knowledge", "◈  Knowledge Base", lambda: self._goto_core("memory"))
        nav("tools", "⚙  Tools & Skills", lambda: self._goto_core("agents"))
        nav("workflows", "⟳  Workflows", lambda: self._show_screen("command"))

        tk.Frame(side, bg=T.GRID, height=1).pack(fill="x", padx=10, pady=6)
        tk.Label(side, text="OPERATING MODE", fg=T.MUTED, bg=T.PANEL,
                 font=("Consolas", 7, "bold")).pack(anchor="w", padx=14)
        self.mode_buttons: dict[str, tk.Button] = {}
        for key, label in (("assistant", "Assistant"), ("serious", "Serious"), ("pc_operator", "PC Operator")):
            btn = self._button(side, label, lambda k=key: self._set_mode(k), fg=T.MUTED, bg=T.PANEL)
            btn.pack(fill="x", padx=10, pady=1)
            self.mode_buttons[key] = btn
        self._style_modes(self.state.mode)

        voice_panel = tk.Frame(side, bg=T.PANEL)
        voice_panel.pack(side="bottom", fill="x", padx=6, pady=8)
        head = tk.Frame(voice_panel, bg=T.PANEL)
        head.pack(fill="x", padx=4)
        tk.Label(head, text="VOICE STATUS", fg=T.CYAN, bg=T.PANEL, font=("Consolas", 8, "bold")).pack(side="left")
        self.voice_state_label = tk.Label(head, text="MIC OFF", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 7))
        self.voice_state_label.pack(side="right")
        self.side_wave = tk.Canvas(voice_panel, height=30, bg=T.PANEL, highlightthickness=0)
        self.side_wave.pack(fill="x", padx=4, pady=3)
        self.mic_canvas = tk.Canvas(voice_panel, width=100, height=100, bg=T.PANEL, highlightthickness=0)
        self.mic_canvas.pack(pady=2)
        self.mic_canvas.bind("<Button-1>", lambda _e: self._toggle_mic())
        self.mic_caption = tk.Label(voice_panel, text="Tap to Speak", fg=T.MUTED, bg=T.PANEL,
                                    font=("Consolas", 8))
        self.mic_caption.pack()
        self.focus_btn = self._button(voice_panel, "Focus Mode", self._toggle_focus, fg=T.CYAN, bg=T.PANEL_2)
        self.focus_btn.pack(fill="x", padx=8, pady=(6, 0))

        self._style_primary_nav()

    def _style_primary_nav(self) -> None:
        for key, btn in self.nav_buttons.items():
            active = key == self._screen
            btn.config(fg=T.CYAN if active else T.MUTED, bg=T.PANEL_2 if active else T.PANEL)

    def _style_modes(self, mode: str) -> None:
        for key, btn in self.mode_buttons.items():
            active = key == mode
            btn.config(fg="#00131c" if active else T.MUTED, bg=T.CYAN if active else T.PANEL)

    def _build_bottom_bar(self) -> None:
        bar = tk.Frame(self.root, bg=T.PANEL, height=54, highlightbackground=T.GRID, highlightthickness=1)
        bar.pack(fill="x", side="bottom")

        left = tk.Frame(bar, bg=T.PANEL)
        left.pack(side="left", padx=14)
        self.host_label = tk.Label(left, text="THIS PC", fg=T.CYAN, bg=T.PANEL, font=("Consolas", 8, "bold"))
        self.host_label.pack(anchor="w")
        self.net_label = tk.Label(left, text="LOCAL-FIRST · OLLAMA: checking", fg=T.MUTED,
                                  bg=T.PANEL, font=("Consolas", 7))
        self.net_label.pack(anchor="w")

        right = tk.Frame(bar, bg=T.PANEL)
        right.pack(side="right", padx=14)
        self._button(right, "Executive Briefing", self._briefing, fg=T.CYAN).pack()

        center = tk.Frame(bar, bg=T.PANEL)
        center.pack(side="left", fill="x", expand=True, padx=20)
        self.wave_canvas = tk.Canvas(center, height=30, bg=T.PANEL, highlightthickness=0)
        self.wave_canvas.pack(fill="x")
        row = tk.Frame(center, bg=T.PANEL)
        row.pack()
        self.talk_label = tk.Label(row, text="TALK TO JARVIS", fg=T.CYAN, bg=T.PANEL,
                                   font=("Consolas", 9, "bold"))
        self.talk_label.pack(side="left", padx=6)
        self.talk_sub = tk.Label(row, text="I am listening…", fg=T.MUTED, bg=T.PANEL,
                                 font=("Consolas", 7))
        self.talk_sub.pack(side="left")

        self.status_label = tk.Label(bar, text="SYSTEM READY", fg=T.GREEN, bg=T.PANEL,
                                     font=("Consolas", 8))
        self.status_label.pack(side="left", padx=6)

    # =====================================================================
    # Screens
    # =====================================================================
    def _build_all_screens(self) -> None:
        self.screen_frames: dict[str, tk.Frame] = {}
        for key in ("os", "command", "core"):
            frame = tk.Frame(self.content, bg=T.BG)
            self.screen_frames[key] = frame
        self._build_os_screen(self.screen_frames["os"])
        self._build_command_screen(self.screen_frames["command"])
        self._build_core_screen(self.screen_frames["core"])
        self._show_screen("os")

    def _show_screen(self, key: str) -> None:
        for name, frame in self.screen_frames.items():
            if name == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self._screen = key
        self._style_primary_nav()

    def _goto_core(self, section: str) -> None:
        self._show_screen("core")
        self._show_core_section(section)

    # ---------------------------------------------------------------- OS
    def _build_os_screen(self, root: tk.Frame) -> None:
        root.grid_columnconfigure(0, weight=0, minsize=248)
        root.grid_columnconfigure(1, weight=1)
        root.grid_columnconfigure(2, weight=0, minsize=318)
        root.grid_rowconfigure(0, weight=3)
        root.grid_rowconfigure(1, weight=2)
        root.grid_rowconfigure(2, weight=2)

        # AI CORE OVERVIEW
        overview, obody, _ = self._panel(root, "AI CORE OVERVIEW")
        overview.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.overview_values: dict[str, tk.Label] = {}
        for icon, color, label in (
            ("AI", T.CYAN, "AI Core"), ("M", T.BLUE, "Memory"), ("V", T.GREEN, "Voice"),
            ("A", T.AMBER, "Agents"), ("L", T.CYAN, "LLMs"), ("S", T.GREEN, "System"),
        ):
            row = tk.Frame(obody, bg=T.PANEL_2, highlightbackground=T.GRID, highlightthickness=1)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=icon, fg=color, bg=T.PANEL_2, font=("Consolas", 9, "bold"),
                     width=3).pack(side="left", padx=(6, 2), pady=3)
            tk.Label(row, text=label, fg=T.TEXT, bg=T.PANEL_2, font=("Consolas", 8)).pack(side="left")
            value = tk.Label(row, text="…", fg=T.MUTED, bg=T.PANEL_2, font=("Consolas", 7))
            value.pack(side="right", padx=6)
            self.overview_values[label] = value

        # Reactor
        reactor, rbody, _ = self._panel(root, "JARVIS AI CORE")
        reactor.grid(row=0, column=1, sticky="nsew", padx=6, pady=(0, 6))
        self.reactor_canvas = tk.Canvas(rbody, bg=T.PANEL, highlightthickness=0)
        self.reactor_canvas.pack(fill="both", expand=True)

        # Live feed / processes / LLM
        feed_frame, fbody, _ = self._panel(root, "LIVE INTELLIGENCE")
        feed_frame.grid(row=0, column=2, sticky="nsew", padx=(6, 0), pady=(0, 6))
        self.feed_nb = ttk.Notebook(fbody)
        self.feed_nb.pack(fill="both", expand=True)
        tab_feed = tk.Frame(self.feed_nb, bg=T.PANEL)
        tab_proc = tk.Frame(self.feed_nb, bg=T.PANEL)
        tab_llm = tk.Frame(self.feed_nb, bg=T.PANEL)
        self.feed_nb.add(tab_feed, text="FEED")
        self.feed_nb.add(tab_proc, text="PROCESSES")
        self.feed_nb.add(tab_llm, text="LLM")
        self.feed_text = self._text_box(tab_feed, height=10)
        self.process_tree = self._tree(tab_proc, ("pid", "name", "cpu", "mem"),
                                       {"pid": 50, "name": 130, "cpu": 50, "mem": 50}, height=10)
        self.llm_text = self._text_box(tab_llm, height=10)

        # ACTIVE AGENTS
        agents_panel, abody, _ = self._panel(root, "ACTIVE AGENTS")
        agents_panel.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=(0, 6), pady=6)
        self.agent_cards: dict[str, dict[str, Any]] = {}
        for idx, agent in enumerate(self.app.agents.list()):
            card = tk.Frame(abody, bg=T.PANEL_2, highlightbackground=T.GRID, highlightthickness=1)
            card.grid(row=idx // 3, column=idx % 3, sticky="nsew", padx=3, pady=3)
            abody.grid_columnconfigure(idx % 3, weight=1)
            top = tk.Frame(card, bg=T.PANEL_2)
            top.pack(fill="x", padx=6, pady=(5, 0))
            dot = tk.Label(top, text="●", fg=T.CYAN_DIM, bg=T.PANEL_2, font=("Consolas", 9))
            dot.pack(side="left")
            tk.Label(top, text=agent["name"].replace(" Agent", ""), fg=T.TEXT, bg=T.PANEL_2,
                     font=("Consolas", 8, "bold")).pack(side="left", padx=4)
            status = tk.Label(card, text="standby", fg=T.MUTED, bg=T.PANEL_2,
                              font=("Consolas", 7), anchor="w")
            status.pack(fill="x", padx=10)
            bar = tk.Canvas(card, height=4, bg=T.PANEL_2, highlightthickness=0)
            bar.pack(fill="x", padx=10, pady=(2, 6))
            self.agent_cards[agent["key"]] = {"dot": dot, "status": status, "bar": bar, "level": 0}

        # MISSION TIMELINE
        mission, mbody, _ = self._panel(root, "MISSION TIMELINE")
        mission.grid(row=1, column=2, sticky="nsew", padx=(6, 0), pady=6)
        self.timeline_text = self._text_box(mbody, height=6)

        # SYSTEM MONITOR
        monitor, mobody, _ = self._panel(root, "SYSTEM MONITOR")
        monitor.grid(row=2, column=0, sticky="nsew", padx=(0, 6), pady=(6, 0))
        gauges = tk.Frame(mobody, bg=T.PANEL)
        gauges.pack(fill="both", expand=True)
        self.gauge_cpu = Gauge(gauges, "CPU", T.CYAN, size=70)
        self.gauge_ram = Gauge(gauges, "RAM", T.BLUE, size=70)
        self.gauge_disk = Gauge(gauges, "DISK", T.GREEN, size=70)
        self.gpu_label = tk.Label(mobody, text="GPU: detecting…", fg=T.MUTED, bg=T.PANEL,
                                  font=("Consolas", 7), anchor="w", wraplength=230, justify="left")
        self.gpu_label.pack(fill="x")

        # MEMORY INSIGHTS
        insights, ibody, _ = self._panel(root, "MEMORY INSIGHTS")
        insights.grid(row=2, column=1, sticky="nsew", padx=6, pady=(6, 0))
        self.memory_canvas = tk.Canvas(ibody, height=86, bg=T.PANEL_2, highlightthickness=0)
        self.memory_canvas.pack(fill="x")
        self.memory_stats_label = tk.Label(ibody, text="…", fg=T.MUTED, bg=T.PANEL,
                                           font=("Consolas", 7), justify="left", anchor="w")
        self.memory_stats_label.pack(fill="x", pady=3)

        # QUICK COMMANDS
        quick, qbody, _ = self._panel(root, "QUICK COMMANDS")
        quick.grid(row=2, column=2, sticky="nsew", padx=(6, 0), pady=(6, 0))
        for text, cmd in (
            ("+  Start New Task", self._focus_command),
            ("▦  Open Calendar", lambda: self._goto_core("calendar")),
            ("◉  Start Voice Chat", self._toggle_mic),
            ("⟳  Run Workflow", self._run_workflow),
        ):
            self._button(qbody, text, cmd, fg=T.CYAN).pack(fill="x", pady=2)

    # --------------------------------------------------------- command layer
    def _build_command_screen(self, root: tk.Frame) -> None:
        root.grid_columnconfigure(0, weight=3)
        root.grid_columnconfigure(1, weight=2)
        root.grid_rowconfigure(3, weight=1)

        title = tk.Frame(root, bg=T.BG)
        title.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        tk.Label(title, text="AI COMMAND LAYER", fg=T.CYAN, bg=T.BG,
                 font=("Consolas", 14, "bold")).pack(side="left")
        tk.Label(title, text="  Your AI. Your data. Your rules.", fg=T.MUTED, bg=T.BG,
                 font=("Consolas", 8)).pack(side="left", pady=(6, 0))

        chips = tk.Frame(root, bg=T.BG)
        chips.grid(row=1, column=0, columnspan=2, sticky="ew", pady=2)
        self.agent_chip_buttons: dict[str, tk.Button] = {}
        for key, label in (("", "AUTO"), ("research", "RESEARCH"), ("market_analyst", "MARKET"),
                           ("product_hunter", "PRODUCT"), ("marketing", "MARKETING"),
                           ("media", "MEDIA"), ("meeting", "MEETING"), ("coding", "CODING")):
            btn = self._button(chips, label, lambda k=key: self._pick_agent(k), fg=T.MUTED, bg=T.PANEL)
            btn.pack(side="left", padx=2)
            self.agent_chip_buttons[key] = btn
        self._style_agent_chips()

        bar = tk.Frame(root, bg=T.PANEL, highlightbackground=T.CYAN_DIM, highlightthickness=1)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=6)
        tk.Label(bar, text="✦", fg=T.CYAN, bg=T.PANEL, font=("Consolas", 13)).pack(side="left", padx=(10, 4))
        self.command_var = tk.StringVar()
        self.command_entry = tk.Entry(bar, textvariable=self.command_var, bg=T.PANEL, fg=T.TEXT,
                                      insertbackground=T.CYAN, font=("Consolas", 10), relief="flat")
        self.command_entry.pack(side="left", fill="x", expand=True, ipady=7)
        self._placeholder(self.command_entry, self.COMMAND_PLACEHOLDER)
        self.command_entry.bind("<Return>", lambda _e: self._send_input())
        self._button(bar, "▶", self._send_input, fg=T.CYAN, bg=T.PANEL).pack(side="left", padx=2)
        self._button(bar, "MIC", self._toggle_mic, fg=T.CYAN, bg=T.PANEL).pack(side="left", padx=(0, 8))

        # left: stream + history
        left = tk.Frame(root, bg=T.BG)
        left.grid(row=3, column=0, sticky="nsew", padx=(0, 6))
        chat_panel, cbody, _ = self._panel(left, "COMMAND & RESPONSE STREAM")
        chat_panel.pack(fill="both", expand=True)
        self.chat_text = self._text_box(cbody, height=18)
        self._append(self.chat_text, "J.A.R.V.I.S. online. Awaiting command.", "system")
        hist_panel, hbody, _ = self._panel(left, "COMMAND HISTORY")
        hist_panel.pack(fill="x", pady=(6, 0))
        self.history_list = tk.Listbox(hbody, bg=T.PANEL_2, fg=T.TEXT, font=("Consolas", 8),
                                       height=4, selectbackground=T.GRID, relief="flat", bd=0)
        self.history_list.pack(fill="x")
        self.history_list.bind("<Double-Button-1>", self._replay_history)

        # right: workspace + governance
        right = tk.Frame(root, bg=T.BG)
        right.grid(row=3, column=1, sticky="nsew", padx=(6, 0))
        self.workspace = ttk.Notebook(right)
        self.workspace.pack(fill="both", expand=True)
        tab_plan = tk.Frame(self.workspace, bg=T.PANEL)
        tab_out = tk.Frame(self.workspace, bg=T.PANEL)
        tab_agents = tk.Frame(self.workspace, bg=T.PANEL)
        self.workspace.add(tab_plan, text="TASK PLAN")
        self.workspace.add(tab_out, text="OUTPUT")
        self.workspace.add(tab_agents, text="AGENTS")
        self.plan_tree = self._tree(tab_plan, ("n", "step", "status"),
                                    {"n": 30, "step": 300, "status": 80}, height=8)
        self.task_progress = ttk.Progressbar(tab_plan, mode="determinate", maximum=100)
        self.task_progress.pack(fill="x", padx=8, pady=4)
        self.task_status_label = tk.Label(tab_plan, text="TASK: idle", fg=T.MUTED, bg=T.PANEL,
                                          font=("Consolas", 8), anchor="w")
        self.task_status_label.pack(fill="x", padx=8)
        row = tk.Frame(tab_plan, bg=T.PANEL)
        row.pack(fill="x", padx=6, pady=4)
        self._button(row, "Cancel Task", self._cancel_task, fg=T.RED, bg="#3a0d18").pack(side="left")
        self._button(row, "Explain Plan", self._explain_plan).pack(side="left", padx=4)
        self.document_text = self._text_box(tab_out, height=10)
        self.agent_text = self._text_box(tab_agents, height=10)

        bottom = tk.Frame(right, bg=T.BG)
        bottom.pack(fill="x", pady=(6, 0))
        gov, gbody, _ = self._panel(bottom, "TRUST & GOVERNANCE")
        gov.pack(side="left", fill="both", expand=True, padx=(0, 3))
        self.governance_text = self._text_box(gbody, height=7)
        usage, ubody, _ = self._panel(bottom, "AI USAGE REPORT")
        usage.pack(side="left", fill="both", expand=True, padx=(3, 0))
        self.usage_text = self._text_box(ubody, height=7)

        # workflow strip
        flow = tk.Frame(root, bg=T.PANEL, highlightbackground=T.GRID, highlightthickness=1)
        flow.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        tk.Label(flow, text="AUTOMATION WORKFLOW", fg=T.MUTED, bg=T.PANEL,
                 font=("Consolas", 7)).pack(side="left", padx=10)
        self.workflow_labels: dict[str, tk.Label] = {}
        stages = ["COMMAND", "PLAN", "EXECUTE", "VERIFY", "REPORT"]
        for i, stage in enumerate(stages):
            label = tk.Label(flow, text=stage, fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8, "bold"),
                             padx=8, pady=4)
            label.pack(side="left")
            self.workflow_labels[stage] = label
            if i < len(stages) - 1:
                tk.Label(flow, text="→", fg=T.CYAN_DIM, bg=T.PANEL,
                         font=("Consolas", 10)).pack(side="left")

    # ---------------------------------------------------------------- Core
    def _build_core_screen(self, root: tk.Frame) -> None:
        nav = tk.Frame(root, bg=T.PANEL, width=190, highlightbackground=T.GRID, highlightthickness=1)
        nav.pack(side="left", fill="y", padx=(0, 6))
        nav.pack_propagate(False)
        tk.Label(nav, text="JARVIS CORE", fg=T.CYAN, bg=T.PANEL,
                 font=("Consolas", 12, "bold")).pack(anchor="w", padx=12, pady=(12, 8))
        self.core_nav_buttons: dict[str, tk.Button] = {}
        for key, label in (
            ("brain", "◉  AI Brain"), ("memory", "▤  Memory"), ("agents", "⬡  Agents"),
            ("calendar", "▦  Calendar"), ("market", "▥  Market & Trading"),
            ("config", "⚙  Config & Security"), ("logs", "☰  Logs & Improvement"),
        ):
            btn = tk.Button(nav, text=label, command=lambda k=key: self._show_core_section(k),
                            anchor="w", bg=T.PANEL, fg=T.MUTED, activebackground=T.PANEL_2,
                            activeforeground=T.CYAN, relief="flat", font=("Consolas", 9),
                            padx=12, pady=5, bd=0, cursor="hand2")
            btn.pack(fill="x", pady=1)
            self.core_nav_buttons[key] = btn

        self.core_container = tk.Frame(root, bg=T.BG)
        self.core_container.pack(side="left", fill="both", expand=True)
        self.core_frames: dict[str, tk.Frame] = {}
        builders = {
            "brain": self._build_brain_section, "memory": self._build_memory_section,
            "agents": self._build_agents_section, "calendar": self._build_calendar_section,
            "market": self._build_market_section, "config": self._build_config_section,
            "logs": self._build_logs_section,
        }
        for key, builder in builders.items():
            frame = tk.Frame(self.core_container, bg=T.BG)
            self.core_frames[key] = frame
            builder(frame)
        self._show_core_section("brain")

    def _show_core_section(self, key: str) -> None:
        self._core_section = key
        for name, frame in self.core_frames.items():
            if name == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for name, btn in self.core_nav_buttons.items():
            active = name == key
            btn.config(fg=T.CYAN if active else T.MUTED, bg=T.PANEL_2 if active else T.PANEL)
        if key == "memory":
            self._refresh_memory()
        elif key == "agents":
            self._refresh_agents()
        elif key == "calendar":
            self._refresh_calendar()
        elif key == "market":
            self._refresh_journal()
        elif key == "logs":
            self._refresh_suggestions()
        elif key == "brain":
            self._refresh_brain()

    # ---- core: brain
    def _build_brain_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "AI BRAIN STATUS")
        panel.pack(fill="x", padx=4, pady=(4, 6))
        self.brain_status_text = self._text_box(body, height=9)
        row = tk.Frame(body, bg=T.PANEL)
        row.pack(fill="x", pady=4)
        tk.Label(row, text="Model:", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(side="left")
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(row, textvariable=self.model_var, state="readonly", width=34)
        self.model_combo.pack(side="left", padx=6)
        self._button(row, "Refresh", self._refresh_models).pack(side="left", padx=2)
        self._button(row, "Set Model", self._set_model).pack(side="left", padx=2)
        deps_panel, dbody, _ = self._panel(root, "DEPENDENCY STATUS")
        deps_panel.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.deps_text = self._text_box(dbody, height=12)

    # ---- core: memory
    def _build_memory_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "STORED MEMORIES (SQLITE)")
        panel.pack(fill="both", expand=True, padx=4, pady=4)
        self.memory_tree = self._tree(body, ("id", "category", "key", "value"),
                                      {"id": 50, "category": 110, "key": 170, "value": 500}, height=12)
        form = tk.Frame(body, bg=T.PANEL)
        form.pack(fill="x", pady=4)
        self.mem_cat = tk.StringVar(value="preference")
        self.mem_key = tk.StringVar()
        self.mem_val = tk.StringVar()
        for var, label, width in ((self.mem_cat, "Category", 13), (self.mem_key, "Key", 18),
                                  (self.mem_val, "Value", 44)):
            tk.Label(form, text=label, fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(side="left", padx=(6, 2))
            tk.Entry(form, textvariable=var, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                     font=("Consolas", 8), width=width, relief="flat").pack(side="left", padx=2)
        self._button(form, "Save", self._memory_save).pack(side="left", padx=4)
        self._button(form, "Delete", self._memory_delete, fg=T.RED, bg="#3a0d18").pack(side="left", padx=2)
        self._button(form, "Refresh", self._refresh_memory).pack(side="left", padx=2)

    # ---- core: agents
    def _build_agents_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "SPECIALIST AGENTS")
        panel.pack(fill="both", expand=True, padx=4, pady=4)
        self.agent_tree = self._tree(body, ("key", "name", "role", "tools"),
                                     {"key": 110, "name": 150, "role": 330, "tools": 300}, height=7)
        run = tk.Frame(body, bg=T.PANEL)
        run.pack(fill="x", pady=4)
        self.agent_task_var = tk.StringVar()
        tk.Entry(run, textvariable=self.agent_task_var, bg=T.PANEL_2, fg=T.TEXT,
                 insertbackground=T.CYAN, font=("Consolas", 8), relief="flat").pack(
            side="left", fill="x", expand=True, ipady=4)
        self._button(run, "Run Selected Agent", self._run_agent).pack(side="left", padx=6)
        self.agent_output = self._text_box(body, height=10)

    # ---- core: calendar
    def _build_calendar_section(self, root: tk.Frame) -> None:
        top = tk.Frame(root, bg=T.BG)
        top.pack(fill="both", expand=True, padx=4, pady=4)
        left, lbody, _ = self._panel(top, "CALENDAR EVENTS")
        left.pack(side="left", fill="both", expand=True, padx=(0, 3))
        self.calendar_tree = self._tree(lbody, ("id", "when", "title", "remind"),
                                       {"id": 40, "when": 150, "title": 220, "remind": 60}, height=10)
        row = tk.Frame(lbody, bg=T.PANEL)
        row.pack(fill="x", pady=4)
        self._button(row, "Add Event", self._add_event_dialog).pack(side="left", padx=2)
        self._button(row, "Delete", self._delete_event, fg=T.RED, bg="#3a0d18").pack(side="left", padx=2)
        self._button(row, "Export ICS", self._export_ics, fg=T.GREEN).pack(side="left", padx=2)
        self._button(row, "Refresh", self._refresh_calendar).pack(side="left", padx=2)
        right, rbody, _ = self._panel(top, "MEETING NOTES")
        right.pack(side="left", fill="both", expand=True, padx=(3, 0))
        self.notes_tree = self._tree(rbody, ("id", "title", "created"),
                                     {"id": 40, "title": 240, "created": 120}, height=10)
        row2 = tk.Frame(rbody, bg=T.PANEL)
        row2.pack(fill="x", pady=4)
        self._button(row2, "New Notes", self._new_note_dialog).pack(side="left", padx=2)
        self._button(row2, "Summarize", self._summarize_note).pack(side="left", padx=2)
        self._button(row2, "Refresh", self._refresh_calendar).pack(side="left", padx=2)
        self.calendar_output = self._text_box(root, height=6)

    # ---- core: market
    def _build_market_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "MARKET ANALYSIS & PAPER TRADING")
        panel.pack(fill="both", expand=True, padx=4, pady=4)
        form = tk.Frame(body, bg=T.PANEL)
        form.pack(fill="x", pady=3)
        self.market_symbol = tk.StringVar(value="BTC-USD")
        self.market_qty = tk.StringVar(value="1")
        tk.Label(form, text="Symbol", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(side="left")
        tk.Entry(form, textvariable=self.market_symbol, bg=T.PANEL_2, fg=T.TEXT,
                 insertbackground=T.CYAN, font=("Consolas", 8), width=12, relief="flat").pack(side="left", padx=4)
        tk.Label(form, text="Qty", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(side="left")
        tk.Entry(form, textvariable=self.market_qty, bg=T.PANEL_2, fg=T.TEXT,
                 insertbackground=T.CYAN, font=("Consolas", 8), width=7, relief="flat").pack(side="left", padx=4)
        for text, cmd in (("Analyze", self._market_analyze), ("News", self._market_news),
                          ("Backtest", self._market_backtest), ("Paper Buy", lambda: self._paper_trade("buy")),
                          ("Paper Sell", lambda: self._paper_trade("sell"))):
            self._button(form, text, cmd, fg=T.CYAN).pack(side="left", padx=2)
        self.market_output = self._text_box(body, height=9)
        self.trade_tree = self._tree(body, ("id", "symbol", "side", "qty", "price", "pnl"),
                                     {"id": 40, "symbol": 90, "side": 60, "qty": 60, "price": 90, "pnl": 80}, height=6)
        row = tk.Frame(body, bg=T.PANEL)
        row.pack(fill="x", pady=3)
        self._button(row, "Refresh Journal", self._refresh_journal).pack(side="left", padx=2)
        self._button(row, "Close Trade", self._close_trade).pack(side="left", padx=2)
        self._button(row, "Performance", self._market_performance).pack(side="left", padx=2)
        self.market_note = tk.Label(
            body, text="Paper trading only. Data may be delayed/historical or illustrative. No broker, no real money.",
            fg=T.AMBER, bg=T.PANEL, font=("Consolas", 7), anchor="w",
        )
        self.market_note.pack(fill="x")

    # ---- core: config/security
    def _build_config_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "CONFIGURATION")
        panel.pack(fill="x", padx=4, pady=(4, 6))
        self.config_vars: dict[str, tk.StringVar] = {}
        grid = tk.Frame(body, bg=T.PANEL)
        grid.pack(fill="x")
        fields = [
            ("ai", "ollama_url", "Ollama URL", 30), ("ai", "model", "Model", 22),
            ("voice", "wake_word", "Wake word", 14), ("voice", "speech_rate", "Speech rate", 10),
            ("voice", "speech_volume", "Volume", 10), ("ai", "fallback_model", "Fallback model", 22),
        ]
        for i, (section, key, label, width) in enumerate(fields):
            var = tk.StringVar(value=str(self.app.config.get(section, key, "")))
            self.config_vars[f"{section}.{key}"] = var
            tk.Label(grid, text=label, fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).grid(
                row=i, column=0, sticky="w", padx=8, pady=3)
            tk.Entry(grid, textvariable=var, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                     font=("Consolas", 8), width=width, relief="flat").grid(
                row=i, column=1, sticky="w", padx=4)
        self._button(grid, "Save Configuration", self._save_config, fg=T.GREEN).grid(
            row=len(fields), column=1, sticky="w", padx=4, pady=6)

        sec, sbody, _ = self._panel(root, "PERMISSIONS — APPLICATION ALLOWLIST")
        sec.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.allow_list = tk.Listbox(sbody, bg=T.PANEL_2, fg=T.TEXT, font=("Consolas", 8),
                                     selectbackground=T.GRID, relief="flat", bd=0)
        self.allow_list.pack(side="left", fill="both", expand=True)
        side = tk.Frame(sbody, bg=T.PANEL)
        side.pack(side="left", fill="y", padx=6)
        self.allow_var = tk.StringVar()
        tk.Entry(side, textvariable=self.allow_var, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                 font=("Consolas", 8), width=20, relief="flat").pack(pady=4)
        self._button(side, "Add App", self._add_app, width=14).pack(pady=2)
        self._button(side, "Remove", self._remove_app, fg=T.RED, bg="#3a0d18", width=14).pack(pady=2)
        self._button(side, "Backup Data", self._backup, fg=T.GREEN, width=14).pack(pady=2)
        self._button(side, "Emergency Reset", self._reset_stop, fg=T.AMBER, width=14).pack(pady=2)

    # ---- core: logs / improvement
    def _build_logs_section(self, root: tk.Frame) -> None:
        panel, body, _ = self._panel(root, "AI DECISION LOG")
        panel.pack(fill="both", expand=True, padx=4, pady=(4, 6))
        self.log_text = self._text_box(body, height=10)
        imp, ibody, _ = self._panel(root, "SELF-IMPROVEMENT (REQUIRES APPROVAL)")
        imp.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.self_text = self._text_box(ibody, height=8)
        row = tk.Frame(ibody, bg=T.PANEL)
        row.pack(fill="x", pady=3)
        self._button(row, "Scan & Test", self._self_scan).pack(side="left", padx=2)
        self._button(row, "Refresh Suggestions", self._refresh_suggestions).pack(side="left", padx=2)
        self._button(row, "Apply Selected Patch", self._apply_patch, fg=T.RED, bg="#3a0d18").pack(side="left", padx=2)
        self.suggestion_list = tk.Listbox(ibody, bg=T.PANEL_2, fg=T.TEXT, font=("Consolas", 8),
                                          height=4, selectbackground=T.GRID, relief="flat", bd=0)
        self.suggestion_list.pack(fill="x")

    # =====================================================================
    # Commands & actions
    # =====================================================================
    def _focus_command(self) -> None:
        self._show_screen("command")
        self.command_entry.focus_set()

    def _send_input(self) -> None:
        text = self.command_var.get().strip()
        if not text or text == self.COMMAND_PLACEHOLDER:
            return
        self.command_var.set("")
        self._send(text)

    def _send(self, text: str, preferred_agent: str | None = None) -> None:
        text = text.strip()
        if not text:
            return
        self._stats["commands"] += 1
        agent = self.preferred_agent if preferred_agent is None else preferred_agent
        self._append(self.chat_text, f"YOU: {text}", "user")
        self._bg(lambda: self.app.process(text, "text", preferred_agent=agent), self._show_reply)

    def _show_reply(self, reply: Any) -> None:
        text = str(reply)
        self._append(self.chat_text, f"J.A.R.V.I.S.: {text}", "assistant")
        if len(text) > 80:
            self._append(self.document_text, text, "assistant")

    def _replay_history(self, _event: Any) -> None:
        selection = self.history_list.curselection()
        if selection:
            self._send(self.history_list.get(selection[0]))

    def _pick_agent(self, key: str) -> None:
        self.preferred_agent = key
        self._style_agent_chips()
        label = "AUTO" if not key else key.upper()
        self.status_label.config(text=f"AGENT ROUTING: {label}", fg=T.CYAN)

    def _style_agent_chips(self) -> None:
        for key, btn in self.agent_chip_buttons.items():
            active = key == self.preferred_agent
            btn.config(fg="#00131c" if active else T.MUTED, bg=T.CYAN if active else T.PANEL)

    def _set_mode(self, mode: str) -> None:
        self._bg(lambda: self.app.set_mode(mode), lambda result: self._on_mode(str(result), mode))

    def _on_mode(self, result: str, mode: str) -> None:
        self._style_modes(mode if mode in self.mode_buttons else "assistant")
        self._append(self.chat_text, f"SYSTEM: {result}", "system")
        self.status_label.config(text=result.upper(), fg=T.GREEN)

    def _toggle_mic(self) -> None:
        if self.state.mic_enabled:
            self.app.voice.stop()
            self._update_mic(False)
        else:
            self._bg(self.app.toggle_mic, lambda ok: self._update_mic(bool(ok)))

    def _update_mic(self, enabled: bool) -> None:
        self.mic_header.config(text="MIC: ON" if enabled else "MIC: OFF", fg=T.GREEN if enabled else T.MUTED)
        self.voice_state_label.config(text="MIC ON" if enabled else "MIC OFF",
                                      fg=T.GREEN if enabled else T.MUTED)
        self.mic_caption.config(text="Listening…" if enabled else "Tap to Speak")
        if not enabled:
            self.talk_sub.config(text="Type a command or enable the mic")
        self._append(self.chat_text,
                     "SYSTEM: Microphone enabled (wake word active)" if enabled
                     else "SYSTEM: Microphone disabled", "system")

    def _toggle_focus(self) -> None:
        self._focus_mode = not self._focus_mode
        if self._focus_mode:
            self._speak_saved = bool(self.app.config.get("voice", "speak_responses", True))
            self.app.config.set("voice", "speak_responses", False)
            self.focus_btn.config(text="Focus Mode: ON", fg="#00131c", bg=T.CYAN)
            self.status_label.config(text="FOCUS MODE — SPOKEN RESPONSES MUTED", fg=T.AMBER)
        else:
            self.app.config.set("voice", "speak_responses", self._speak_saved)
            self.focus_btn.config(text="Focus Mode", fg=T.CYAN, bg=T.PANEL_2)
            self.status_label.config(text="FOCUS MODE OFF", fg=T.GREEN)

    def _emergency(self) -> None:
        if messagebox.askyesno("EMERGENCY STOP", "Halt all autonomous JARVIS actions?", icon="warning"):
            self.app.security.emergency_stop()
            self.status_label.config(text="EMERGENCY STOP ACTIVE", fg=T.RED)
            self.header_status.config(text="● SYSTEM STATUS  HALTED", fg=T.RED)
            self._append(self.chat_text, "SYSTEM: EMERGENCY STOP engaged", "error")

    def _reset_stop(self) -> None:
        self.app.security.reset_stop()
        self.status_label.config(text="EMERGENCY STOP RESET", fg=T.GREEN)
        self._append(self.chat_text, "SYSTEM: emergency stop reset", "system")

    def _cancel_task(self) -> None:
        self._append(self.chat_text, f"SYSTEM: {self.app.tasks.cancel()}", "system")

    def _explain_plan(self) -> None:
        task = self.state.task
        if not task.steps:
            self._append(self.chat_text, "No active plan to explain.", "system")
            return
        lines = [f"{i}. {s.get('step', '')}" for i, s in enumerate(task.steps, 1)]
        self._append(self.chat_text, "PLAN:\n" + "\n".join(lines), "system")

    def _run_workflow(self) -> None:
        self._show_screen("command")
        self._send("System health check: report CPU, memory, disk, active agents and next calendar events")

    def _briefing(self) -> None:
        info = self.app.pc.system_info()
        events = self.app.calendar.events(upcoming_only=True)[:3]
        status = self.app.status()
        hour = datetime.datetime.now().hour
        greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        lines = [
            f"{greeting}, sir. Executive briefing:",
            f"• System: CPU {info.get('cpu_percent', 0)}%, RAM {info.get('ram_percent', 0)}%, "
            f"disk {info.get('disk_percent', 0)}% used.",
            f"• AI: {'online with ' + status['model'] if status['online'] else 'offline rules mode'} "
            f"(mode: {status['mode']}).",
            f"• Upcoming events: " + (", ".join(
                f"{datetime.datetime.fromtimestamp(e['start_time']):%a %H:%M} {e['title']}" for e in events
            ) if events else "none scheduled."),
            f"• Memory: {self.app.memory.stats()['total']} stored items. "
            f"Agents: {len(self.app.agents.agents)} ready.",
        ]
        text = "\n".join(lines)
        self._append(self.chat_text, text, "assistant")
        self.app.speak(text)
        self.status_label.config(text="EXECUTIVE BRIEFING DELIVERED", fg=T.CYAN)

    def _prompt_find(self) -> None:
        value = simpledialog.askstring("J.A.R.V.I.S.", "File name to find:")
        if value:
            self._send(f"find file {value}")

    # =====================================================================
    # Event handling
    # =====================================================================
    def _poll_events(self) -> None:
        for event in self.state.drain_events():
            kind = event["type"]
            if kind == "log":
                level = str(event.get("level", "info"))
                tag = "error" if level in ("error", "critical") else "warn" if level == "warning" else "system"
                message = str(event.get("message", ""))
                self._append(self.chat_text, f"[{level.upper()}] {message}", tag)
                self._append(self.feed_text, f"{time.strftime('%H:%M:%S')}  {message}", tag)
                self._append(self.log_text, f"[{time.strftime('%H:%M:%S')} {level}] {message}", tag)
                if level in ("error", "critical"):
                    self.status_label.config(text=message[:90], fg=T.RED)
            elif kind == "notification":
                self._append(self.feed_text, f"{time.strftime('%H:%M')}  {event.get('title')}: {event.get('message')}",
                             "warn")
            elif kind == "task_update":
                self._update_task(event.get("task", {}))
            elif kind == "task_result":
                result = str(event.get("result", ""))
                self._append(self.chat_text, f"J.A.R.V.I.S.: {result}", "assistant")
                self._append(self.document_text, result, "assistant")
                self._stats["tasks"] += 1
            elif kind == "agent_activity":
                status = str(event.get("status", "info"))
                self._append(self.agent_text,
                             f"{event.get('agent', '')}  {event.get('action', '')}  [{status}]",
                             "success" if status == "done" else "error" if status == "error" else "system")
                if status == "done":
                    self._stats["agents"] += 1
                self._update_agent_card(str(event.get("agent", "")), status)
            elif kind == "confirm_request":
                self._show_confirm(event)
            elif kind == "voice_status":
                if "mic" in event:
                    self._update_mic(bool(event["mic"]))
                if event.get("listening"):
                    self.talk_sub.config(text="I am listening…")
                    self.status_label.config(text="LISTENING…", fg=T.CYAN)
            elif kind == "voice_text":
                self._append(self.chat_text, f"MIC: {event.get('text', '')}", "system")

        history = self.state.history[:10]
        if history and [h["user"] for h in history] != list(self.history_list.get(0, "end")):
            self.history_list.delete(0, "end")
            for item in history:
                self.history_list.insert("end", item["user"])
        self.root.after(120, self._poll_events)

    def _update_task(self, task: dict[str, Any]) -> None:
        status = str(task.get("status", "idle"))
        self.task_status_label.config(text=f"TASK: {status.upper()} | {str(task.get('text', ''))[:70]}")
        self.task_progress["value"] = float(task.get("progress", 0)) * 100
        for item in self.plan_tree.get_children():
            self.plan_tree.delete(item)
        for i, step in enumerate(task.get("steps", []), 1):
            self.plan_tree.insert("", "end", values=(i, step.get("step", ""), step.get("status", "pending")))
        self._highlight_workflow(status, float(task.get("progress", 0)))
        if status == "done":
            self.status_label.config(text="TASK COMPLETE", fg=T.GREEN)
        elif status == "failed":
            self.status_label.config(text="TASK FAILED", fg=T.RED)
        elif status == "running":
            self.status_label.config(text="TASK RUNNING…", fg=T.CYAN)

    def _highlight_workflow(self, status: str, progress: float) -> None:
        active = "COMMAND"
        if status in ("planning",):
            active = "PLAN"
        elif status in ("running", "waiting_approval"):
            active = "VERIFY" if progress > 0.75 else "EXECUTE"
        elif status in ("done", "failed", "cancelled"):
            active = "REPORT"
        for stage, label in self.workflow_labels.items():
            if stage == active:
                label.config(fg="#00131c", bg=T.CYAN if status != "failed" else T.RED)
            else:
                label.config(fg=T.MUTED, bg=T.PANEL)

    def _update_agent_card(self, name: str, status: str) -> None:
        for key, card in self.agent_cards.items():
            agent = self.app.agents.get(key)
            if not agent or agent.name != name:
                continue
            color = T.GREEN if status == "done" else T.RED if status == "error" else T.CYAN
            card["dot"].config(fg=color)
            card["status"].config(text=status, fg=color)
            card["level"] = 100 if status == "done" else 65 if status == "running" else 20
            bar = card["bar"]
            bar.delete("all")
            width = max(bar.winfo_width(), 110)
            bar.create_rectangle(0, 1, width, 3, fill=T.GRID, outline="")
            bar.create_rectangle(0, 1, width * card["level"] / 100, 3, fill=color, outline="")

    def _show_confirm(self, event: dict[str, Any]) -> None:
        cid = str(event.get("id", ""))
        if cid in self._dialogs:
            return
        win = tk.Toplevel(self.root)
        win.title("J.A.R.V.I.S. — Authorization Required")
        win.configure(bg=T.PANEL)
        win.geometry("580x360")
        win.attributes("-topmost", True)
        tk.Label(win, text=event.get("title", "Confirm action"), fg=T.AMBER, bg=T.PANEL,
                 font=("Consolas", 12, "bold")).pack(pady=(16, 6))
        text = tk.Text(win, bg=T.PANEL_2, fg=T.TEXT, font=("Consolas", 9), height=11,
                       relief="flat", wrap="word", padx=8, pady=6)
        text.insert("1.0", str(event.get("details", "")))
        text.config(state="disabled")
        text.pack(fill="both", expand=True, padx=16, pady=6)
        row = tk.Frame(win, bg=T.PANEL)
        row.pack(pady=10)

        def decide(approved: bool) -> None:
            self.state.resolve_confirmation(cid, approved)
            self._dialogs.pop(cid, None)
            win.destroy()

        self._button(row, "APPROVE", lambda: decide(True), fg=T.GREEN, bg="#0d3b2a", width=14).pack(side="left", padx=10)
        self._button(row, "DENY", lambda: decide(False), fg=T.RED, bg="#3a0d18", width=14).pack(side="left", padx=10)
        win.protocol("WM_DELETE_WINDOW", lambda: decide(False))
        self._dialogs[cid] = win

    # =====================================================================
    # Slow refresh
    # =====================================================================
    def _slow_refresh(self) -> None:
        try:
            self._refresh_os_panels()
            self._refresh_governance()
            self._refresh_usage()
            self._refresh_net_label()
        except Exception as exc:  # noqa: BLE001
            print(f"[ui] slow refresh error: {exc}")
        self.root.after(2500, self._slow_refresh)

    def _refresh_net_label(self) -> None:
        online = self.state.ai_status == "online"
        self.net_label.config(
            text=f"LOCAL-FIRST · OLLAMA: {'ONLINE' if online else 'OFFLINE'} · MIC: {'ON' if self.state.mic_enabled else 'OFF'}",
            fg=T.GREEN if online else T.AMBER,
        )
        if self.state.emergency_stop:
            self.header_status.config(text="● SYSTEM STATUS  HALTED", fg=T.RED)
        elif online:
            self.header_status.config(text="● SYSTEM STATUS  OPTIMAL", fg=T.GREEN)
        else:
            self.header_status.config(text="● SYSTEM STATUS  LOCAL RULES", fg=T.AMBER)

    def _refresh_os_panels(self) -> None:
        metrics = self.state.metrics
        if metrics:
            cpu = float(metrics.get("cpu_percent", 0) or 0)
            ram = float(metrics.get("ram_percent", 0) or 0)
            disk = float(metrics.get("disk_percent", 0) or 0)
            self.gauge_cpu.set(cpu)
            self.gauge_ram.set(ram)
            self.gauge_disk.set(disk)
            self.gpu_label.config(text="GPU: " + str(metrics.get("gpu", "not detected"))[:160])

        status = self.app.status()
        stats = self.app.memory.stats()
        self.overview_values["AI Core"].config(
            text="Active" if status["online"] else "Rules mode", fg=T.GREEN if status["online"] else T.AMBER)
        self.overview_values["Memory"].config(text=f"{stats['total']} stored", fg=T.CYAN)
        self.overview_values["Voice"].config(
            text="Online" if status["voice"] else "Offline", fg=T.GREEN if status["voice"] else T.RED)
        self.overview_values["Agents"].config(text=f"{len(self.app.agents.agents)} ready", fg=T.CYAN)
        self.overview_values["LLMs"].config(
            text=f"{len(status['models'])} local", fg=T.CYAN if status["online"] else T.AMBER)
        self.overview_values["System"].config(text="Optimal", fg=T.GREEN)

        self.llm_text.delete("1.0", "end")
        lines = [
            f"OLLAMA      {'CONNECTED' if status['online'] else 'OFFLINE'}",
            f"MODEL       {status.get('model') or 'none installed'}",
            f"FALLBACK    {'installed' if status.get('fallback') else 'not installed'}",
            f"AVAILABLE   {', '.join(status.get('models', [])) or 'none'}",
            f"VOICE TTS   {'ready' if status['voice'] else 'unavailable'}",
            f"SPEECH STT  {'ready' if status['stt'] else status.get('stt_diagnosis', 'unavailable')}",
            f"SEARCH      DuckDuckGo (free, no key)",
            f"FFMPEG      {'ready' if status['ffmpeg'] else 'missing'}",
        ]
        self._append(self.llm_text, "\n".join(lines), "system")

        # Mission timeline: upcoming events + recent tasks
        self.timeline_text.delete("1.0", "end")
        events = self.app.calendar.events(upcoming_only=True)[:5]
        for event in events:
            when = datetime.datetime.fromtimestamp(event["start_time"]).strftime("%H:%M")
            self._append(self.timeline_text, f"{when}  {event['title']}", "assistant")
        recent = self.app.db.query("SELECT text,status FROM tasks ORDER BY created_at DESC LIMIT 3")
        for task in recent:
            self._append(self.timeline_text, f"[{task['status']}] {task['text'][:60]}", "system")
        if not events and not recent:
            self._append(self.timeline_text, "No events or tasks yet.", "system")

        # Memory insights
        self._draw_memory_map(stats)

        # Processes
        self.process_tree.delete(*self.process_tree.get_children())
        for proc in self._latest_processes:
            self.process_tree.insert("", "end", values=(proc["pid"], proc["name"], proc["cpu"], proc["mem"]))

    def _draw_memory_map(self, stats: dict[str, Any]) -> None:
        canvas = self.memory_canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 240)
        height = 86
        palette = [T.CYAN, T.BLUE, T.GREEN, T.AMBER, T.RED, T.CYAN_DIM]
        rows = self.app.memory.all()[:60]
        for i, row in enumerate(rows):
            seed = (int(row["id"]) * 2654435761) % 1000
            x = 12 + (seed % 97) / 97 * (width - 24)
            y = 10 + ((seed // 7) % 89) / 89 * (height - 20)
            color = palette[hash(row["category"]) % len(palette)]
            canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
        canvas.create_line(10, height - 8, width - 10, height - 8, fill=T.GRID)
        cats = ", ".join(f"{k}:{v}" for k, v in list(stats["categories"].items())[:6]) or "none"
        self.memory_stats_label.config(
            text=f"TOTAL {stats['total']}  ·  CATEGORIES {len(stats['categories'])}\n{cats}")

    def _refresh_governance(self) -> None:
        allow = self.app.config.get("security", "allowlist_apps", [])
        lines = [
            f"Confirm destructive : YES",
            f"Software installs   : CONFIRM",
            f"System settings     : CONFIRM",
            f"Allowed apps        : {len(allow)}",
            f"Blocked paths       : {len(self.app.config.get('security', 'blocked_paths', []))}",
            f"Microphone          : {'ON' if self.state.mic_enabled else 'OFF'}",
            f"Screenshot privacy  : CONFIRM",
            f"Emergency stop      : {'ACTIVE' if self.state.emergency_stop else 'armed'}",
        ]
        self.governance_text.delete("1.0", "end")
        self._append(self.governance_text, "\n".join(lines), "system")

    def _refresh_usage(self) -> None:
        uptime = int(time.time() - self._started)
        lines = [
            f"Session uptime : {uptime // 3600}h {(uptime % 3600) // 60:02d}m",
            f"Commands       : {self._stats['commands']}",
            f"Tasks complete : {self._stats['tasks']}",
            f"Agent runs     : {self._stats['agents']}",
            f"Memories       : {self.app.memory.stats()['total']}",
            f"AI engine      : {self.state.ai_status}",
        ]
        self.usage_text.delete("1.0", "end")
        self._append(self.usage_text, "\n".join(lines), "system")

    # =====================================================================
    # Core actions
    # =====================================================================
    def _refresh_brain(self) -> None:
        status = self.app.status()
        lines = [
            f"AI engine      : {'ONLINE (Ollama)' if status['online'] else 'OFFLINE (local rules)'}",
            f"Active model   : {status.get('model') or 'none'}",
            f"Operating mode : {status['mode']}",
            f"Fallback model : {'installed' if status.get('fallback') else 'not installed'}",
            f"Text-to-speech : {'available' if status['voice'] else 'unavailable'}",
            f"Speech input   : {'available' if status['stt'] else 'unavailable'}",
            f"STT diagnosis  : {status.get('stt_diagnosis', '')}",
            f"Models local   : {', '.join(status.get('models', [])) or 'none'}",
        ]
        self.brain_status_text.delete("1.0", "end")
        self._append(self.brain_status_text, "\n".join(lines), "system")
        from .. import deps
        self.deps_text.delete("1.0", "end")
        self._append(self.deps_text, deps.describe(), "system")

    def _refresh_models(self) -> None:
        self._bg(self.app.ollama.list_models, self._set_models)

    def _set_models(self, models: Any) -> None:
        models = list(models or [])
        self.model_combo["values"] = models
        if models:
            self.model_var.set(models[0])
        self._refresh_brain()

    def _set_model(self) -> None:
        model = self.model_var.get().strip()
        if not model:
            return
        self.app.config.set("ai", "model", model)
        self.app.config.save()
        self._append(self.brain_status_text, f"Model preference saved: {model}", "success")

    def _refresh_memory(self) -> None:
        self.memory_tree.delete(*self.memory_tree.get_children())
        for row in self.app.memory.all():
            self.memory_tree.insert("", "end", values=(
                row["id"], row["category"], row["key"], str(row["value"])[:300]))

    def _memory_save(self) -> None:
        key, value = self.mem_key.get().strip(), self.mem_val.get().strip()
        if not key or not value:
            messagebox.showwarning("Memory", "Key and value are required.")
            return
        self.app.memory.remember(key, value, category=self.mem_cat.get().strip() or "general")
        self.mem_key.set("")
        self.mem_val.set("")
        self._refresh_memory()

    def _memory_delete(self) -> None:
        selection = self.memory_tree.selection()
        if not selection:
            return
        values = self.memory_tree.item(selection[0], "values")
        if messagebox.askyesno("Delete memory", f"Delete memory #{values[0]} — {values[2]}?"):
            self.app.memory.forget(int(values[0]))
            self._refresh_memory()

    def _refresh_agents(self) -> None:
        self.agent_tree.delete(*self.agent_tree.get_children())
        for agent in self.app.agents.list():
            self.agent_tree.insert("", "end", values=(agent["key"], agent["name"], agent["role"], agent["tools"]))

    def _run_agent(self) -> None:
        selection = self.agent_tree.selection()
        task = self.agent_task_var.get().strip()
        if not selection or not task:
            messagebox.showwarning("Agent", "Select an agent and enter a task.")
            return
        key = str(self.agent_tree.item(selection[0], "values")[0])
        self._append(self.agent_output, f">>> {key}: {task}", "user")
        self._bg(lambda: self.app.agents.run(task, preferred=key).output,
                 lambda out: self._append(self.agent_output, str(out), "assistant"))

    def _refresh_calendar(self) -> None:
        self.calendar_tree.delete(*self.calendar_tree.get_children())
        for event in self.app.calendar.events(upcoming_only=False):
            when = datetime.datetime.fromtimestamp(event["start_time"]).strftime("%a %d %b %H:%M")
            self.calendar_tree.insert("", "end", values=(
                event["id"], when, event["title"], f"{event['reminder_minutes']}m"))
        self.notes_tree.delete(*self.notes_tree.get_children())
        for note in self.app.calendar.notes():
            created = datetime.datetime.fromtimestamp(note["created_at"]).strftime("%d %b %H:%M")
            self.notes_tree.insert("", "end", values=(note["id"], note["title"], created))

    def _add_event_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Add Calendar Event")
        win.configure(bg=T.PANEL)
        win.geometry("360x300")
        fields: dict[str, tk.StringVar] = {}
        defaults = [
            ("Title", ""),
            ("Date (YYYY-MM-DD)", datetime.date.today().isoformat()),
            ("Time (HH:MM)", "09:00"),
            ("Duration (min)", "60"),
            ("Reminder (min)", "10"),
        ]
        for i, (label, default) in enumerate(defaults):
            tk.Label(win, text=label, fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).grid(
                row=i, column=0, sticky="w", padx=10, pady=4)
            var = tk.StringVar(value=default)
            fields[label] = var
            tk.Entry(win, textvariable=var, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                     font=("Consolas", 9), width=26, relief="flat").grid(row=i, column=1, padx=6, pady=4)

        def save() -> None:
            try:
                start = datetime.datetime.strptime(
                    f"{fields['Date (YYYY-MM-DD)'].get()} {fields['Time (HH:MM)'].get()}", "%Y-%m-%d %H:%M")
                duration = int(fields["Duration (min)"].get() or 60)
                reminder = int(fields["Reminder (min)"].get() or 10)
                title = fields["Title"].get().strip() or "Untitled event"
                self.app.calendar.add_event(title, start, start + datetime.timedelta(minutes=duration),
                                            reminder_minutes=reminder)
                self._refresh_calendar()
                win.destroy()
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("Calendar", f"Invalid input: {exc}")

        self._button(win, "Save Event", save, fg=T.GREEN).grid(row=6, column=1, sticky="w", padx=6, pady=8)

    def _delete_event(self) -> None:
        selection = self.calendar_tree.selection()
        if not selection:
            return
        eid = int(self.calendar_tree.item(selection[0], "values")[0])
        if messagebox.askyesno("Delete event", "Delete the selected calendar event?"):
            self.app.calendar.delete_event(eid)
            self._refresh_calendar()

    def _export_ics(self) -> None:
        self._append(self.calendar_output, self.app.calendar.export_ics(), "success")

    def _new_note_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("New Meeting Notes")
        win.configure(bg=T.PANEL)
        win.geometry("460x420")
        tk.Label(win, text="Title", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(anchor="w", padx=10)
        title_var = tk.StringVar()
        tk.Entry(win, textvariable=title_var, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                 font=("Consolas", 9), relief="flat").pack(fill="x", padx=10, pady=3)
        tk.Label(win, text="Agenda", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(anchor="w", padx=10)
        agenda = tk.Text(win, height=5, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                         font=("Consolas", 8), relief="flat")
        agenda.pack(fill="x", padx=10, pady=3)
        tk.Label(win, text="Notes", fg=T.MUTED, bg=T.PANEL, font=("Consolas", 8)).pack(anchor="w", padx=10)
        notes = tk.Text(win, height=8, bg=T.PANEL_2, fg=T.TEXT, insertbackground=T.CYAN,
                        font=("Consolas", 8), relief="flat")
        notes.pack(fill="both", expand=True, padx=10, pady=3)

        def save() -> None:
            self.app.calendar.add_note(title_var.get().strip() or "Meeting",
                                       agenda=agenda.get("1.0", "end").strip(),
                                       notes=notes.get("1.0", "end").strip())
            self._refresh_calendar()
            win.destroy()

        self._button(win, "Save Notes", save, fg=T.GREEN).pack(anchor="e", padx=10, pady=8)

    def _summarize_note(self) -> None:
        selection = self.notes_tree.selection()
        if not selection:
            return
        nid = int(self.notes_tree.item(selection[0], "values")[0])
        row = self.app.db.one("SELECT * FROM meeting_notes WHERE id=?", (nid,))
        if not row:
            return
        prompt = f"Summarize this meeting. Title: {row['title']}\nAgenda: {row['agenda']}\nNotes: {row['notes']}"
        self._bg(lambda: self.app.brain.respond(prompt),
                 lambda out: self._append(self.calendar_output, str(out), "assistant"))

    def _refresh_journal(self) -> None:
        self.trade_tree.delete(*self.trade_tree.get_children())
        for row in self.app.market.journal():
            self.trade_tree.insert("", "end", values=(
                row["id"], row["symbol"], row["side"], row["qty"], row["price"], row["pnl"]))

    def _market_action(self, fn: Callable[[], str]) -> None:
        self._append(self.market_output, "Working…", "system")
        self._bg(fn, lambda out: self._append(self.market_output, str(out), "assistant"))

    def _market_analyze(self) -> None:
        symbol = self.market_symbol.get().strip() or "BTC-USD"
        self._market_action(lambda: self.app.market.analyze(symbol))

    def _market_news(self) -> None:
        symbol = self.market_symbol.get().strip() or "BTC-USD"
        self._market_action(lambda: self.app.market.news_sentiment(symbol, self.app.research))

    def _market_backtest(self) -> None:
        symbol = self.market_symbol.get().strip() or "BTC-USD"

        def run() -> str:
            result = self.app.market.backtest(symbol)
            return "\n".join(f"{k}: {v}" for k, v in result.items())
        self._market_action(run)

    def _paper_trade(self, side: str) -> None:
        try:
            qty = float(self.market_qty.get())
        except ValueError:
            qty = 1.0
        symbol = self.market_symbol.get().strip() or "BTC-USD"
        self._market_action(lambda: self.app.market.paper_trade(symbol, side, qty))
        self.root.after(600, self._refresh_journal)

    def _close_trade(self) -> None:
        selection = self.trade_tree.selection()
        if not selection:
            return
        tid = int(self.trade_tree.item(selection[0], "values")[0])
        price = simpledialog.askfloat("Close paper trade", "Exit price (illustrative):")
        if price:
            self._append(self.market_output, self.app.market.close_paper_trade(tid, price), "success")
            self._refresh_journal()

    def _market_performance(self) -> None:
        self._append(self.market_output, self.app.market.performance(), "assistant")

    def _save_config(self) -> None:
        for name, var in self.config_vars.items():
            section, key = name.split(".", 1)
            self.app.config.set(section, key, var.get())
        self.app.config.save()
        self.app.tts.apply_settings()
        messagebox.showinfo("Configuration", "Configuration saved. Some changes apply on next task.")

    def _refresh_allowlist(self) -> None:
        self.allow_list.delete(0, "end")
        for item in self.app.config.get("security", "allowlist_apps", []):
            self.allow_list.insert("end", item)

    def _add_app(self) -> None:
        value = self.allow_var.get().strip()
        if value:
            self.app.security.add_allowed_app(value)
            self.allow_var.set("")
            self._refresh_allowlist()
            self._refresh_governance()

    def _remove_app(self) -> None:
        selection = self.allow_list.curselection()
        if not selection:
            return
        value = self.allow_list.get(selection[0])
        allow = [a for a in self.app.config.get("security", "allowlist_apps", []) if a != value]
        self.app.config.set("security", "allowlist_apps", allow)
        self.app.config.save()
        self._refresh_allowlist()
        self._refresh_governance()

    def _backup(self) -> None:
        import shutil
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent.parent
        stamp = time.strftime("%Y%m%d_%H%M%S")
        dest = root / "backups" / f"jarvis_backup_{stamp}"
        dest.mkdir(parents=True, exist_ok=True)
        copied = []
        for source in (root / "data" / "jarvis.db", root / "config.json"):
            if source.exists():
                shutil.copy2(source, dest / source.name)
                copied.append(source.name)
        messagebox.showinfo("Backup", f"Backup created: {dest}\nCopied: {', '.join(copied) or 'nothing'}")

    def _self_scan(self) -> None:
        self._append(self.self_text, "Scanning and compiling…", "system")

        def done(report: Any) -> None:
            self.self_text.delete("1.0", "end")
            self._append(self.self_text, str(report), "system")

        self._bg(self.app.self_improve.summary, done)

    def _refresh_suggestions(self) -> None:
        self.suggestion_list.delete(0, "end")
        self._suggestions = self.app.self_improve.suggestions()
        for suggestion in self._suggestions:
            self.suggestion_list.insert("end", f"#{suggestion['id']} {suggestion['title']}")

    def _apply_patch(self) -> None:
        selection = self.suggestion_list.curselection()
        if not selection or not self._suggestions:
            return
        sid = int(self._suggestions[selection[0]]["id"])
        self._append(self.self_text, "Applying patch (approval dialog may appear)…", "system")
        self._bg(lambda: self.app.self_improve.apply_patch(sid),
                 lambda out: (self._append(self.self_text, str(out), "success"),
                              self._refresh_suggestions()))

    # =====================================================================
    # Animation
    # =====================================================================
    def _animate(self) -> None:
        self._angle = (self._angle + 2) % 360
        try:
            self._draw_reactor()
            self._draw_waveform(self.wave_canvas, amplitude=18 if self.state.speaking else 12 if self.state.listening else 4)
            self._draw_waveform(self.side_wave, amplitude=14 if self.state.listening else 6 if self.state.speaking else 2)
            self._draw_mic()
        except Exception as exc:  # noqa: BLE001
            print(f"[ui] animation error: {exc}")
        self.root.after(80, self._animate)

    def _draw_reactor(self) -> None:
        canvas = self.reactor_canvas
        canvas.delete("all")
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 60 or h < 60:
            return
        cx, cy = w / 2, h / 2
        radius = min(w, h) * 0.36
        color = T.GREEN if self.state.ai_status == "online" else T.CYAN
        for i, factor in enumerate((1.22, 1.12, 1.02)):
            shade = T.blend(T.PANEL, color, 0.10 + i * 0.07)
            canvas.create_oval(cx - radius * factor, cy - radius * factor,
                               cx + radius * factor, cy + radius * factor, outline=shade, width=2)
        for k in range(1, 6):
            ry = radius * 0.18 * k
            canvas.create_oval(cx - radius, cy - ry, cx + radius, cy + ry,
                               outline=T.blend(T.PANEL, T.CYAN_DIM, 0.55), width=1)
        for k in range(1, 5):
            rx = radius * 0.22 * k
            canvas.create_oval(cx - rx, cy - radius, cx + rx, cy + radius,
                               outline=T.blend(T.PANEL, T.CYAN_DIM, 0.42), width=1)
        rx, ry = radius * 1.15, radius * 0.30
        canvas.create_oval(cx - rx, cy - ry, cx + rx, cy + ry,
                           outline=T.blend(T.PANEL, T.CYAN, 0.5), width=1)
        for k in range(12):
            angle = math.radians(self._angle * 2 + k * 30)
            x, y = cx + rx * math.cos(angle), cy + ry * math.sin(angle)
            size = 1.6 + (math.sin(angle) + 1) * 1.4
            canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline="")
        rx2, ry2 = radius * 3.0, radius * 0.9
        for k in range(8):
            angle = math.radians(-self._angle + k * 45)
            x, y = cx + rx2 * math.cos(angle), cy + ry2 * math.sin(angle)
            canvas.create_oval(x - 1.5, y - 1.5, x + 1.5, y + 1.5, fill=T.CYAN_DIM, outline="")
        canvas.create_oval(cx - radius * 0.5, cy - radius * 0.5, cx + radius * 0.5, cy + radius * 0.5,
                           fill=T.blend(T.PANEL, T.CYAN, 0.08), outline="")
        canvas.create_text(cx, cy - 16, text="JARVIS", fill=color, font=("Consolas", 22, "bold"))
        canvas.create_text(cx, cy + 10, text="AI CORE", fill=T.MUTED, font=("Consolas", 8))
        canvas.create_text(cx, cy + 26, text="v1.0.0", fill=T.CYAN_DIM, font=("Consolas", 7))
        canvas.create_text(cx, h - 8, text=self.state.mode.upper(), fill=color, font=("Consolas", 7))

    def _draw_waveform(self, canvas: tk.Canvas, amplitude: int) -> None:
        canvas.delete("all")
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 30 or h < 10:
            return
        cy = h / 2
        bars = max(10, int(w // 9))
        color = T.CYAN if not self.state.speaking else T.GREEN
        for i in range(bars):
            value = (math.sin(self._angle * 0.22 + i * 0.65) + 1) / 2
            bar = 1.5 + value * amplitude
            x = 6 + i * (w - 12) / bars
            canvas.create_line(x, cy - bar, x, cy + bar, fill=color, width=2, capstyle="round")

    def _draw_mic(self) -> None:
        canvas = self.mic_canvas
        canvas.delete("all")
        cx, cy = 50, 44
        listening = self.state.mic_enabled
        color = T.GREEN if listening else T.CYAN_DIM
        pulse = (math.sin(self._angle * 0.1) + 1) / 2
        if listening:
            for k in range(2):
                rr = 30 + k * 9 + pulse * 3
                canvas.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                                   outline=T.blend(T.PANEL, T.GREEN, 0.35 - k * 0.12), width=1)
        canvas.create_oval(cx - 26, cy - 26, cx + 26, cy + 26,
                           outline=T.blend(T.PANEL, color, 0.5), width=1)
        canvas.create_oval(cx - 8, cy - 22, cx + 8, cy + 12, outline=color, width=2)
        canvas.create_arc(cx - 17, cy - 10, cx + 17, cy + 21, start=180, extent=180,
                          style="arc", outline=color, width=2)
        canvas.create_line(cx, cy + 21, cx, cy + 30, fill=color, width=2)
        canvas.create_line(cx - 9, cy + 30, cx + 9, cy + 30, fill=color, width=2)

    def _tick_clock(self) -> None:
        self.clock_label.config(text=time.strftime("%A, %d %B %Y   %I:%M:%S %p"))
        self.root.after(1000, self._tick_clock)

    def _metrics_loop(self) -> None:
        counter = 0
        while self._running:
            try:
                self.app.pc.system_info()
                if counter % 2 == 0:
                    self._latest_processes = self.app.pc.processes(12)
            except Exception:  # noqa: BLE001
                pass
            counter += 1
            time.sleep(2)

    # =====================================================================
    # Lifecycle
    # =====================================================================
    def run(self) -> None:
        self.host_label.config(text=f"THIS PC · {socket.gethostname().upper()}")
        self._refresh_brain()
        self._refresh_memory()
        self._refresh_agents()
        self._refresh_calendar()
        self._refresh_journal()
        self._refresh_allowlist()
        self._refresh_suggestions()
        self._refresh_governance()
        self._refresh_usage()
        self.root.mainloop()

    def close(self) -> None:
        self._running = False
        self.state.ui_attached = False
        try:
            self.app.shutdown()
        finally:
            self.root.destroy()
