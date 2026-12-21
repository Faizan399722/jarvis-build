"""Trading intelligence: historical/delayed data, indicators, backtests and paper trading.

No real-money trading and no broker connections are implemented by design.
"""
from __future__ import annotations

import math
import re
import time
from typing import Any

from .config import Config
from .db import Database
from .state import State

NAME_MAP = {
    "bitcoin": "BTC-USD", "btc": "BTC-USD", "ethereum": "ETH-USD", "eth": "ETH-USD",
    "apple": "AAPL", "tesla": "TSLA", "microsoft": "MSFT", "nvidia": "NVDA",
    "google": "GOOGL", "amazon": "AMZN",
}


class MarketEngine:
    def __init__(self, config: Config, db: Database, state: State):
        self.config = config
        self.db = db
        self.state = state

    STOP_WORDS = {
        "analyze", "analyse", "price", "stock", "crypto", "market", "news", "trade",
        "paper", "buy", "sell", "of", "the", "for", "how", "is", "what", "a", "an",
        "and", "please", "quote", "technical", "analysis", "history", "chart", "risk",
    }

    @classmethod
    def extract_symbol(cls, text: str) -> str:
        found = re.findall(r"\b([A-Za-z]{1,6}(?:-USD)?)\b", text)
        candidates: list[str] = []
        for token in found:
            key = token.lower()
            if key in NAME_MAP:
                return NAME_MAP[key]
            if token.isupper() and len(token) <= 6:
                return token.upper()
            if key not in cls.STOP_WORDS and 2 <= len(token) <= 5:
                candidates.append(token.upper())
        return candidates[-1] if candidates else "BTC-USD"

    def fetch_history(self, symbol: str, days: int = 180) -> tuple[list[float], str]:
        """Return (closes, data_note). Never claim live data."""
        try:
            import yfinance  # type: ignore
            ticker = yfinance.Ticker(symbol)
            hist = ticker.history(period=f"{days}d", auto_adjust=False)
            closes = [float(v) for v in hist["Close"].dropna().tolist()]
            if closes:
                return closes, "Historical data via yfinance (may be delayed; not live quotes)."
        except Exception:  # noqa: BLE001
            pass
        # Deterministic illustrative series so the feature still works offline.
        base = 100.0
        closes = [round(base + 12 * math.sin(i / 9) + i * 0.18, 2) for i in range(days)]
        return closes, (
            "ILLUSTRATIVE SYNTHETIC DATA — yfinance not installed or offline. "
            "These numbers are NOT real market prices and must not be used for decisions."
        )

    @staticmethod
    def sma(values: list[float], window: int) -> list[float | None]:
        out: list[float | None] = []
        for i in range(len(values)):
            if i + 1 < window:
                out.append(None)
            else:
                out.append(round(sum(values[i + 1 - window:i + 1]) / window, 4))
        return out

    @staticmethod
    def rsi(values: list[float], period: int = 14) -> list[float | None]:
        out: list[float | None] = [None] * len(values)
        if len(values) <= period:
            return out
        gains, losses = [], []
        for i in range(1, period + 1):
            change = values[i] - values[i - 1]
            gains.append(max(change, 0.0))
            losses.append(max(-change, 0.0))
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        out[period] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
        for i in range(period + 1, len(values)):
            change = values[i] - values[i - 1]
            avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
            avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
            out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
        return [None if v is None else round(v, 2) for v in out]

    def analyze(self, symbol: str) -> str:
        closes, note = self.fetch_history(symbol)
        sma20 = self.sma(closes, 20)
        sma50 = self.sma(closes, 50)
        rsi14 = self.rsi(closes, 14)
        last = closes[-1]
        trend = "up" if (sma20[-1] or 0) > (sma50[-1] or 0) else "down"
        rsi_now = rsi14[-1]
        rsi_note = "neutral"
        if rsi_now is not None:
            rsi_note = "overbought" if rsi_now > 70 else "oversold" if rsi_now < 30 else "neutral"
        report = (
            f"Symbol: {symbol}\n"
            f"Data note: {note}\n"
            f"Observations: {len(closes)}\n"
            f"Last close: {last}\n"
            f"SMA(20): {sma20[-1]} | SMA(50): {sma50[-1]}\n"
            f"Trend (SMA crossover): {trend}\n"
            f"RSI(14): {rsi_now} ({rsi_note})\n"
            f"Risk: volatility and drawdown not guaranteed; position sizing is your responsibility.\n"
            f"Hours/days of data are historical, not live. No real trades are placed."
        )
        self.state.emit("log", level="info", message=f"Market analysis: {symbol}")
        return report

    def backtest(self, symbol: str, short: int = 20, long: int = 50) -> dict[str, Any]:
        closes, note = self.fetch_history(symbol, days=365)
        s = self.sma(closes, short)
        l = self.sma(closes, long)
        cash, position, equity_curve, trades = 1000.0, 0.0, [], 0
        for i in range(len(closes)):
            if s[i] is None or l[i] is None or s[i - 1] is None or l[i - 1] is None:
                equity_curve.append(cash)
                continue
            if s[i - 1] <= l[i - 1] and s[i] > l[i] and cash > 0:
                position = cash / closes[i]
                cash = 0.0
                trades += 1
            elif s[i - 1] >= l[i - 1] and s[i] < l[i] and position > 0:
                cash = position * closes[i]
                position = 0.0
                trades += 1
            equity_curve.append(cash + position * closes[i])
        final = equity_curve[-1] if equity_curve else 1000.0
        return {
            "symbol": symbol, "note": note, "starting_cash": 1000.0,
            "ending_equity": round(final, 2), "return_pct": round((final / 1000 - 1) * 100, 2),
            "trades": trades, "illustrative": "yfinance unavailable" in note or "ILLUSTRATIVE" in note,
        }

    def paper_trade(self, symbol: str, side: str, qty: float) -> str:
        closes, note = self.fetch_history(symbol, days=5)
        price = closes[-1]
        self.db.insert("trading_journal", {
            "symbol": symbol.upper(), "side": side.upper(), "qty": qty, "price": price,
            "note": f"PAPER TRADE ONLY — {note}", "pnl": 0.0, "created_at": time.time(),
        })
        return (
            f"Recorded PAPER trade: {side.upper()} {qty} {symbol.upper()} @ {price}. "
            "No real order was placed. No broker connection exists."
        )

    def journal(self, limit: int = 20) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM trading_journal ORDER BY id DESC LIMIT ?", (limit,))

    def close_paper_trade(self, trade_id: int, exit_price: float) -> str:
        row = self.db.one("SELECT * FROM trading_journal WHERE id=?", (trade_id,))
        if not row:
            return "Trade not found."
        sign = 1 if row["side"].upper() == "BUY" else -1
        pnl = sign * (exit_price - row["price"]) * row["qty"]
        self.db.update(
            "trading_journal",
            {"pnl": round(pnl, 2), "note": f"{row['note']} | closed @ {exit_price} (illustrative)"},
            "id=?", (trade_id,),
        )
        return f"Closed paper trade #{trade_id}, illustrative P&L {pnl:.2f}"

    def performance(self) -> str:
        rows = self.journal(500)
        if not rows:
            return "No paper trades recorded yet."
        pnl = sum(float(r["pnl"] or 0) for r in rows)
        wins = sum(1 for r in rows if float(r["pnl"] or 0) > 0)
        return (
            f"Paper trading performance (illustrative only)\n"
            f"Trades: {len(rows)} | Wins: {wins} | Total P&L: {pnl:.2f}\n"
            "All figures are simulated. No real money is involved."
        )

    def news_sentiment(self, symbol: str, research=None) -> str:
        if not research:
            return "News sentiment requires the research module."
        results = research.search(f"{symbol} stock news", limit=6)
        if not results:
            return "No news retrieved — will not guess sentiment."
        text = " ".join(r["snippet"] for r in results).lower()
        pos = sum(text.count(w) for w in ("growth", "beat", "rise", "gain", "strong", "profit"))
        neg = sum(text.count(w) for w in ("loss", "fall", "drop", "miss", "risk", "decline"))
        return (
            f"Crude keyword sentiment for {symbol}: positive signals={pos}, negative signals={neg}. "
            "This is a simple heuristic from search snippets, not verified financial advice. "
            f"Sources:\n{research.sources_text(results)}"
        )
