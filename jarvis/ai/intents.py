"""Local rule-based intent detection.

This keeps JARVIS genuinely useful even when Ollama is not installed:
core computer-control commands still work fully offline with zero API calls.
"""
from __future__ import annotations

import re
from typing import Any


def detect(text: str) -> dict[str, Any]:
    """Return {'intent': name, ...params}. Unknown -> {'intent': 'conversation'}."""
    t = text.strip()
    low = t.lower()
    result: dict[str, Any] = {"intent": "conversation", "raw": t}

    patterns: list[tuple[str, str, Any]] = [
        # Free messaging to Faizan's own phone (deterministic, no LLM).
        ("send_whatsapp", r"\bwhatsapp\s+(?:par\s+|pe\s+|per\s+)?(?:message\s+)?(?:bhejo|bhej\s+do|bhej|send(?:\s+karo)?|kar\s+do)\s*[:\-]?\s*(.+)$", "text"),
        ("send_whatsapp", r"\bsend\s+(?:a\s+)?(?:whatsapp\s+message|message\s+on\s+whatsapp)\s*[:\-]?\s*(.+)$", "text"),
        ("send_telegram", r"\btelegram\s+(?:par\s+|pe\s+|per\s+)?(?:message\s+)?(?:bhejo|bhej\s+do|bhej|send(?:\s+karo)?|kar\s+do)\s*[:\-]?\s*(.+)$", "text"),
        ("send_telegram", r"\bsend\s+(?:a\s+)?(?:telegram\s+message|message\s+on\s+telegram)\s*[:\-]?\s*(.+)$", "text"),
        ("send_ntfy", r"\b(?:phone\s+(?:par\s+|pe\s+)?notification\s+(?:bhejo|bhej\s+do|send(?:\s+karo)?)|notification\s+(?:bhejo|bhej\s+do|send(?:\s+karo)?)|ntfy\s+(?:par\s+|pe\s+)?(?:bhejo|bhej\s+do|send(?:\s+karo)?))\s*[:\-]?\s*(.+)$", "text"),
        ("emergency_stop", r"\b(emergency stop|stop everything|kill all tasks|abort all)\b", None),
        ("cancel_task", r"\b(cancel|stop|abort)\s+(the\s+)?(current|active|running)?\s*task\b", None),
        ("system_status", r"\b(system status|system info|how is (the )?(pc|computer|system)|cpu|ram|memory usage|disk space|gpu)\b", None),
        ("open_app", r"\b(open|launch|start|run)\s+(?:the\s+)?([\w\.\- ]+?)(?:\s+app(lication)?)?$", "app"),
        ("open_folder", r"\b(open|show)\s+(?:folder|directory)\s+(.+)$", "path"),
        ("open_file", r"\b(open|show)\s+(?:file\s+)?(.+\.[a-z0-9]{1,6})$", "path"),
        ("find_file", r"\b(find|search for|locate)\s+(?:file\s+)?(.+)$", "query"),
        ("create_folder", r"\b(create|make)\s+(?:a\s+)?(?:folder|directory)\s+(.+)$", "path"),
        ("delete_file", r"\b(delete|remove)\s+(?:file\s+|folder\s+)?(.+)$", "path"),
        ("read_file", r"\b(read|show contents of|cat)\s+(.+)$", "path"),
        ("screenshot", r"\b(take|capture|grab)\s+(a\s+)?(screenshot|screen shot|screen)\b", None),
        ("ocr_screen", r"\b(read|ocr|extract text from)\s+(the\s+)?screen\b", None),
        ("reminder", r"\b(remind me|set (a )?reminder|reminder to)\s+(.+)$", "text"),
        ("note", r"\b(take (a )?note|note that|write (a )?note)\s*(.*)$", "text"),
        ("meeting_notes", r"\b(meeting notes|summarize (the )?meeting|agenda for (the )?meeting)\b", None),
        ("web_search", r"\b(search (the )?(web|internet)|google|look up|find online)\s+(.+)$", "query"),
        ("research", r"\b(research|deep research|investigate)\s+(.+)$", "topic"),
        ("market_price", r"\b(price of|stock price|crypto price|quote for|how is)\s+([a-z0-9\.\-]{1,12})\b", "symbol"),
        ("market_analysis", r"\b(analy[sz]e|analyse|technical analysis of)\s+([a-z0-9\.\-]{1,12})\b", "symbol"),
        ("paper_trade", r"\b(paper trade|simulate (a )?trade|buy|sell)\s+(\d+)\s+([a-z0-9\.\-]{1,12})\b", "trade"),
        ("run_command", r"\b(run (a )?(safe )?(terminal|shell|cmd|command)|execute command)\s+(.+)$", "command"),
        ("mouse_click", r"\b(click|press)\s+(?:at\s+)?(\d+)\s*[, ]\s*(\d+)\b", "coords"),
        ("type_text", r"\b(type|write)\s+(?:this\s+)?[\"'](.+)[\"']\b", "text"),
        ("set_mode", r"\b(switch to|use|enter|set mode to)\s+(assistant|serious|pc operator|operator)\s+mode\b", "mode"),
        ("remember", r"\b(remember|keep in mind|note for later)\s+(?:that\s+)?(.+)$", "text"),
        ("forget", r"\b(forget|remove from memory)\s+(.+)$", "text"),
        ("list_memory", r"\b(show|list|what.*in)\s+(my\s+)?(memories|memory)\b", None),
        ("list_agents", r"\b(show|list)\s+(all\s+)?agents\b", None),
        ("delegate", r"\b(ask|tell|have)\s+(research|market|product|marketing|media|meeting|coding)\s+agent\s+(.+)$", "agent_task"),
        ("help", r"\b(help|what can you do|commands|capabilities)\b", None),
        ("toggle_mic", r"\b(mute|unmute|turn off mic|turn on mic|disable mic|enable mic|stop listening|start listening)\b", None),
        ("stop_speaking", r"\b(stop speaking|quiet|shut up|be silent)\b", None),
        ("product_research", r"\b(product (idea|opportunity|research)|find (a )?product (idea|opportunity))\s*(.*)$", "text"),
        ("marketing", r"\b(marketing (plan|strategy|copy|post)|write (an? )?ad|social media post)\s*(.*)$", "text"),
        ("media_edit", r"\b(trim|merge|crop|resize|thumbnail|subtitle|extract audio from)\s+(.+)$", "text"),
    ]

    # Order matters: more specific first.
    priority = [
        "send_whatsapp", "send_telegram", "send_ntfy",
        "emergency_stop", "cancel_task", "stop_speaking", "toggle_mic", "set_mode",
        "system_status", "screenshot", "ocr_screen", "list_memory", "list_agents",
        "help", "delegate", "market_price", "market_analysis", "paper_trade",
        "product_research", "marketing", "media_edit", "meeting_notes",
        "web_search", "research", "reminder", "note", "find_file",
        "create_folder", "delete_file", "open_folder", "open_file", "read_file",
        "run_command", "open_app", "mouse_click", "type_text", "remember", "forget",
    ]
    by_name: dict[str, list[tuple[str, Any]]] = {}
    for name, pat, group in patterns:
        by_name.setdefault(name, []).append((pat, group))
    for name in priority:
        m = None
        group = None
        for pat, grp in by_name[name]:
            m = re.search(pat, t, re.IGNORECASE)
            if m:
                group = grp
                break
        if not m:
            continue
        result["intent"] = name
        last = m.group(m.lastindex) if m.lastindex else ""
        if group == "app":
            result["app"] = m.group(2).strip()
        elif group == "path":
            result["path"] = m.group(m.lastindex or 1).strip().strip("\"'")
        elif group == "query":
            result["query"] = last.strip()
        elif group == "topic":
            result["topic"] = last.strip()
        elif group == "symbol":
            result["symbol"] = last.strip().upper()
        elif group == "text":
            result["text"] = last.strip()
        elif group == "command":
            result["command"] = last.strip()
        elif group == "coords":
            result["x"], result["y"] = int(m.group(1)), int(m.group(2))
        elif group == "mode":
            val = m.group(2).lower() if (m.lastindex or 0) >= 2 else m.group(1).lower()
            result["mode"] = "pc_operator" if "operator" in val else val
        elif group == "agent_task":
            result["agent"] = m.group(2)
            result["task"] = m.group(3).strip()
        elif group == "trade":
            result["qty"] = float(m.group(m.lastindex - 1))
            result["symbol"] = m.group(m.lastindex).upper()
        return result
    return result
