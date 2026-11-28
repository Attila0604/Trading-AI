"""
tools/backtest_10j.py — Live-Regeln über 10 Jahre Tageskurse (Yahoo Finance).

Nutzt EXAKT den Code des Live-Systems (indicators.py, handelsregeln.py,
backtest.trades_aus_signalen) und rechnet die Ergebnisse je Trade in R,
brutto und netto nach Übernacht-Finanzierung (Sätze aus config.py).

Achtung: Yahoo-Daten sind NICHT die Capital.com-CFD-Kurse (Gold = Future,
US500 = S&P-500-Index, kein Spread). Für eine Richtungsaussage reicht das,
für exakte Zahlen nicht.

    DATA_DIR=/tmp/ta python tools/backtest_10j.py
"""
import json
import os
import random
import statistics
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import logging  # noqa: E402
logging.disable(logging.CRITICAL)

import backtest as bt                          # noqa: E402
from config import FINANZIERUNG_SAETZE         # noqa: E402
from indicators import calculate_all_indicators, ema   # noqa: E402

ASSETS = {"EUR/USD": "EURUSD=X", "XAU/USD": "GC=F", "US500": "^GSPC", "BTC/USD": "BTC-USD"}


def lade(symbol: str) -> list:
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?range=10y&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        j = json.load(r)["chart"]["result"][0]
    q = j["indicators"]["quote"][0]
    out = []
    for i, t in enumerate(j["timestamp"]):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c) or h <= 0:
            continue
        out.append({"time": t, "open": o, "high": h, "low": l, "close": c, "spread": 0})
    return out


def signale(c: list, warmup: int = 50) -> list:
    closes = [x["close"] for x in c]
    s = []
    for i in range(warmup, len(c)):
        ind = calculate_all_indicators(c[max(0, i - 199):i + 1])
        if "error" in ind:
            continue
        sig = ind["signal"]
        a = "long" if sig in ("buy", "strong buy") else ("short" if sig in ("sell", "strong sell") else None)
        if not a:
            continue
        trend_ok = (a == "long" and ind["trend"] == "uptrend") or (a == "short" and ind["trend"] == "downtrend")
        e200 = ema(closes[max(0, i - 399):i + 1], 200)
        s.append({"i": i, "action": a, "conf": ind["confluenceScore"], "vola": 0,
                  "atr_pct": ind["atrPct"], "close": c[i]["close"],
                  "typ": "trend" if trend_ok and ind["confluenceScore"] >= 7 else "rsi",
                  "ema200_ok": e200 is None or (a == "long") == (closes[i] > e200)})
    return s


def netto_r(t: dict, asset: str) -> float:
    tage = t["exit_i"] - t["entry_i"]
    if asset != "BTC/USD":
        tage *= 7 / 5                      # Handelstage -> Kalendertage
    return t["r"] - FINANZIERUNG_SAETZE.get(asset, 0.02) * tage / t["sl_pct"]


def ki(rs: list, n: int = 4000) -> tuple:
    if len(rs) < 3:
        return (None, None)
    random.seed(1)
    m = sorted(statistics.mean(random.choices(rs, k=len(rs))) for _ in range(n))
    return round(m[int(.025 * n)], 2), round(m[int(.975 * n)], 2)


def zeile(label: str, tr: list) -> str:
    if not tr:
        return f"  {label:24s} n=0"
    b = [t["r"] for t in tr]
    n = [t["netto"] for t in tr]
    wr = sum(1 for r in n if r > 0) / len(n) * 100
    return (f"  {label:24s} n={len(tr):3d}  WR {wr:4.1f}%  ØR brutto {statistics.mean(b):+.2f}  "
            f"netto {statistics.mean(n):+.2f}  95%-KI {ki(n)}")


VARIANTEN = {
    "Basis (live heute)":  lambda s: True,
    "nur Confluence >= 8": lambda s: s["conf"] >= 8,
    "Long-only":           lambda s: s["action"] == "long",
    "EMA200-Filter":       lambda s: s["ema200_ok"],
}

if __name__ == "__main__":
    gesamt = {v: [] for v in VARIANTEN}
    for name, sym in ASSETS.items():
        c = lade(sym)
        sig = signale(c)
        half = len(c) // 2
        print(f"\n=== {name}: {len(c)} Tageskerzen ===")
        for vn, f in VARIANTEN.items():
            tr = bt.trades_aus_signalen(c, [s for s in sig if f(s)], min_confluence=6,
                                        stops="atr", resolution="DAY")
            typ = {s["i"]: s["typ"] for s in sig}
            for t in tr:
                t["netto"] = netto_r(t, name)
                t["typ"] = typ[t["entry_i"]]
            gesamt[vn] += tr
            print(zeile(vn, tr))
            if vn.startswith("Basis"):
                print(zeile("  davon Short", [t for t in tr if t["action"] == "short"]))
                print(zeile("  davon RSI-Signale", [t for t in tr if t["typ"] == "rsi"]))
                print(zeile("  1. Hälfte", [t for t in tr if t["entry_i"] < half]))
                print(zeile("  2. Hälfte", [t for t in tr if t["entry_i"] >= half]))
    print("\n=== PORTFOLIO ===")
    for vn, tr in gesamt.items():
        print(zeile(vn, tr))
