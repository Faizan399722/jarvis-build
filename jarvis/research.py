"""Web research using free search endpoints. Sources are never fabricated."""
from __future__ import annotations

import html
import re
import urllib.parse
import urllib.request
from typing import Any

from .ai.brain import Brain
from .config import Config
from .db import Database
from .state import State

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JARVIS/1.0 (+local assistant)"


def fetch(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = response.read(400_000)
        charset = response.headers.get_content_charset() or "utf-8"
        return data.decode(charset, errors="replace")


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style|nav|footer|header).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


class ResearchEngine:
    def __init__(self, config: Config, db: Database, state: State, brain: Brain):
        self.config = config
        self.db = db
        self.state = state
        self.brain = brain

    def search(self, query: str, limit: int = 8) -> list[dict[str, str]]:
        self.state.emit("log", level="info", message=f"Searching web: {query}")
        # Preferred: duckduckgo-search package if installed.
        try:
            from duckduckgo_search import DDGS  # type: ignore
            with DDGS() as ddgs:
                hits = list(ddgs.text(query, max_results=limit))  # type: ignore[attr-defined]
            if hits:
                return [
                    {"title": str(h.get("title", "")), "url": str(h.get("href", "")), "snippet": str(h.get("body", ""))}
                    for h in hits
                ]
        except Exception:  # noqa: BLE001
            pass
        # Fallback: DuckDuckGo HTML endpoint, no API key required.
        try:
            url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
            page = fetch(url)
            results = []
            for block in re.findall(r'(?s)<div class="result results_links.*?</div>\s*</div>', page):
                m = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
                if not m:
                    continue
                link = html.unescape(m.group(1))
                if "uddg=" in link:
                    link = urllib.parse.unquote(re.search(r"uddg=([^&]+)", link).group(1))  # type: ignore[union-attr]
                snippet_match = re.search(r'class="result__snippet"[^>]*>(.*?)</', block, re.S)
                results.append({
                    "title": strip_html(m.group(2)),
                    "url": link,
                    "snippet": strip_html(snippet_match.group(1)) if snippet_match else "",
                })
                if len(results) >= limit:
                    break
            if not results:
                results = self._search_lite(query, limit)
            return results
        except Exception as exc:  # noqa: BLE001
            self.state.emit("log", level="warning", message=f"Web search unavailable: {exc}")
            return []

    def _search_lite(self, query: str, limit: int) -> list[dict[str, str]]:
        url = "https://lite.duckduckgo.com/lite/?q=" + urllib.parse.quote(query)
        page = fetch(url)
        results = []
        for m in re.finditer(
            r'<a rel="nofollow" href="([^"]+)" class="result-link">(.*?)</a>', page, re.S
        ):
            link = html.unescape(m.group(1))
            results.append({"title": strip_html(m.group(2)), "url": link, "snippet": ""})
            if len(results) >= limit:
                break
        return results

    def collect(self, results: list[dict[str, str]], max_pages: int = 5) -> str:
        chunks = []
        for item in results[:max_pages]:
            if self.state.cancelled():
                break
            if not item.get("url", "").startswith("http"):
                continue
            try:
                text = strip_html(fetch(item["url"], timeout=10))
                chunks.append(f"SOURCE: {item.get('title', '')}\nURL: {item['url']}\n{text[:2500]}")
            except Exception as exc:  # noqa: BLE001
                chunks.append(
                    f"SOURCE: {item.get('title','')}\nURL: {item['url']}\n"
                    f"(page fetch failed: {exc}; search snippet: {item.get('snippet','')})"
                )
        return "\n\n---\n\n".join(chunks)

    def sources_text(self, results: list[dict[str, str]]) -> str:
        if not results:
            return "(No sources retrieved — web access unavailable.)"
        return "\n".join(f"- {r['title']} — {r['url']}" for r in results)

    def research(self, topic: str, deep: bool = False) -> dict[str, Any]:
        results = self.search(topic, limit=10 if deep else 6)
        raw = self.collect(results, max_pages=7 if deep else 4)
        data = {
            "topic": topic,
            "results": results,
            "sources_text": self.sources_text(results),
            "raw": raw,
        }
        self.db.log("info", "web_research", f"topic={topic}; sources={len(results)}", approved=True)
        return data

    def report(self, topic: str, deep: bool = False) -> str:
        data = self.research(topic, deep=deep)
        if not data["results"]:
            return (
                f"## Research: {topic}\n\nWeb access is unavailable right now, so no sources could be retrieved. "
                "I will not invent citations. Check your internet connection or configure a free search provider."
            )
        if not self.brain.online:
            excerpts = []
            for item in data["results"][:6]:
                excerpt = (item.get("snippet") or "").strip()
                excerpts.append(f"- {item['title']}\n  {item['url']}\n  {excerpt or '(no snippet available)'}")
            return (
                f"# {topic}\n\n"
                "AI summarization is offline (Ollama not connected), so this report contains the "
                "retrieved source excerpts without generated interpretation:\n\n"
                + "\n".join(excerpts)
                + f"\n\n## Sources\n{data['sources_text']}"
            )
        prompt = (
            f"Topic: {topic}\n\nCollected source excerpts:\n{data['raw'][:9000]}\n\n"
            "Write a structured report with: Executive Summary, Key Findings, Evidence, "
            "Uncertainties, and Next Steps. Cite source URLs inline. Do not invent facts."
        )
        body = self.brain.respond(prompt)
        return f"# {topic}\n\n{body}\n\n## Sources\n{data['sources_text']}"
