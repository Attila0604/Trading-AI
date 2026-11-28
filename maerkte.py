"""
maerkte.py — Markt-Katalog: alles, was das System kennt.
────────────────────────────────────────────────────────────
Eine Quelle für Epic (Capital.com), Anlageklasse, Wochenend-Handel,
Finanzierungssatz und Richtungs-Regel je Markt. Vorher gab es zwei Mappings
(main.asset_to_epic und agents.EPIC_MAP), die nicht übereinstimmten.

Zwei Listen sind zu unterscheiden:
  SCAN      = Märkte, die jeden Morgen analysiert werden (Marktübersicht)
  HANDEL    = Märkte, auf denen Demo-Trades eröffnet werden (Dashboard-Auswahl)

Die Vorauswahl für HANDEL stammt aus dem 10-Jahres-Backtest
(docs/ANALYSE_2026-11.md, tools/backtest_10j.py): alle Devisenpaare verlieren
dort NACH Übernacht-Finanzierung, sie werden deshalb nur beobachtet.
Achtung: diese Auswahl ist auf denselben Daten getroffen, auf denen sie
gemessen wurde - sie muss sich in der Demo erst bestätigen.
"""

import os

# richtung: "beide" oder "long" (nur Long-Trades). Default "long" bei Märkten mit
# langfristiger Aufwärtsdrift: dort verloren Shorts im Backtest schon VOR Kosten.
# swap: Übernacht-Finanzierung in % pro Tag auf das Nominal (Richtwert).
# suche: Suchbegriff, falls das Epic bei Capital.com anders heißt (Fallback).
KATALOG = {
    # ── Devisen ──
    "EUR/USD": {"epic": "EURUSD", "klasse": "Devisen", "swap": 0.015, "richtung": "beide", "suche": "EUR/USD", "yahoo": "EURUSD=X"},
    "GBP/USD": {"epic": "GBPUSD", "klasse": "Devisen", "swap": 0.015, "richtung": "beide", "suche": "GBP/USD", "yahoo": "GBPUSD=X"},
    "USD/JPY": {"epic": "USDJPY", "klasse": "Devisen", "swap": 0.015, "richtung": "beide", "suche": "USD/JPY", "yahoo": "JPY=X"},
    "AUD/USD": {"epic": "AUDUSD", "klasse": "Devisen", "swap": 0.015, "richtung": "beide", "suche": "AUD/USD", "yahoo": "AUDUSD=X"},
    "USD/CHF": {"epic": "USDCHF", "klasse": "Devisen", "swap": 0.015, "richtung": "beide", "suche": "USD/CHF", "yahoo": "CHF=X"},
    # ── Indizes ──
    "US500":   {"epic": "US500",  "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "US 500",      "yahoo": "^GSPC"},
    "US100":   {"epic": "US100",  "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "US Tech 100", "yahoo": "^NDX"},
    "US30":    {"epic": "US30",   "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "US 30",       "yahoo": "^DJI"},
    "DE40":    {"epic": "DE40",   "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "Germany 40",  "yahoo": "^GDAXI"},
    "UK100":   {"epic": "UK100",  "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "UK 100",      "yahoo": "^FTSE"},
    "J225":    {"epic": "J225",   "klasse": "Indizes", "swap": 0.015, "richtung": "long", "suche": "Japan 225",   "yahoo": "^N225"},
    # ── Metalle ──
    "XAU/USD": {"epic": "GOLD",   "klasse": "Metalle", "swap": 0.020, "richtung": "long", "suche": "Gold",   "yahoo": "GC=F"},
    "XAG/USD": {"epic": "SILVER", "klasse": "Metalle", "swap": 0.020, "richtung": "long", "suche": "Silver", "yahoo": "SI=F"},
    "COPPER":  {"epic": "COPPER", "klasse": "Metalle", "swap": 0.020, "richtung": "long", "suche": "Copper", "yahoo": "HG=F"},
    # ── Energie ──
    "OIL":     {"epic": "OIL_CRUDE",  "klasse": "Energie", "swap": 0.020, "richtung": "long", "suche": "Crude Oil",   "yahoo": "CL=F"},
    "NATGAS":  {"epic": "NATURALGAS", "klasse": "Energie", "swap": 0.020, "richtung": "long", "suche": "Natural Gas", "yahoo": "NG=F"},
    # ── Krypto (auch am Wochenende handelbar) ──
    "BTC/USD": {"epic": "BTCUSD", "klasse": "Krypto", "swap": 0.060, "richtung": "beide", "suche": "Bitcoin",  "yahoo": "BTC-USD", "wochenende": True},
    "ETH/USD": {"epic": "ETHUSD", "klasse": "Krypto", "swap": 0.060, "richtung": "beide", "suche": "Ethereum", "yahoo": "ETH-USD", "wochenende": True},
}

# Alte Schreibweisen aus Configs / KI-Antworten
ALIAS = {
    "GOLD": "XAU/USD", "SILVER": "XAG/USD", "SILBER": "XAG/USD", "SPX": "US500", "SP500": "US500",
    "NASDAQ": "US100", "USTEC": "US100", "DAX": "DE40", "GER40": "DE40", "FTSE": "UK100",
    "NIKKEI": "J225", "WTI": "OIL", "OIL_CRUDE": "OIL", "CRUDE": "OIL", "NATURALGAS": "NATGAS",
    "BITCOIN": "BTC/USD", "ETHEREUM": "ETH/USD",
}

# Vorauswahl HANDEL: im 10-Jahres-Backtest netto > +0,1 R pro Trade (mit der
# Richtungsregel oben). Stand 28.11.2026, Ø R netto:
#   US100 +0,35 | BTC +0,33 | ETH +0,22 | Gold +0,18 | Öl +0,12 | Silber +0,11
# Nur beobachtet: alle Devisen (-0,17 … -0,30), US500 ±0, DE40 -0,04, UK100 -0,27,
# US30 +0,05, J225 +0,08, Kupfer +0,03, Erdgas +0,06.
STANDARD_HANDEL = ["BTC/USD", "ETH/USD", "XAU/USD", "XAG/USD", "OIL", "US100"]


def _liste(name: str, default: list) -> list:
    roh = os.getenv(name, "").strip()
    if not roh:
        return list(default)
    return [norm(a) for a in roh.split(",") if a.strip()]


def norm(asset) -> str:
    """Beliebige Schreibweise -> Katalog-Name (unbekannte bleiben, nur getrimmt/groß)."""
    a = str(asset or "").strip().upper().replace(" ", "")
    if a in KATALOG:
        return a
    if a in ALIAS:
        return ALIAS[a]
    # EURUSD -> EUR/USD
    for name, info in KATALOG.items():
        if a == name.replace("/", "") or a == info["epic"]:
            return name
    return a


def info(asset) -> dict:
    return KATALOG.get(norm(asset), {})


# Zur Laufzeit gefundene Epics (Fallback über die Capital.com-Suche)
_epic_cache: dict = {}


def epic(asset) -> str:
    a = norm(asset)
    if a in _epic_cache:
        return _epic_cache[a]
    if a in KATALOG:
        return KATALOG[a]["epic"]
    return a.replace("/", "")


def epic_merken(asset, neues_epic: str):
    _epic_cache[norm(asset)] = neues_epic


def klasse(asset) -> str:
    return info(asset).get("klasse", "Sonstige")


def wochenende_handelbar(asset) -> bool:
    return bool(info(asset).get("wochenende"))


# NUR_LONG überschreibt die Katalog-Regel: "aus" = überall beide Richtungen,
# sonst Komma-Liste der Märkte mit Long-only.
_NUR_LONG_ENV = os.getenv("NUR_LONG", "").strip()


def nur_long(asset) -> bool:
    if _NUR_LONG_ENV.lower() in ("aus", "off", "false", "nein", "0"):
        return False
    if _NUR_LONG_ENV:
        return norm(asset) in {norm(x) for x in _NUR_LONG_ENV.split(",") if x.strip()}
    return info(asset).get("richtung") == "long"


def swap_satz(asset, standard: float):
    return info(asset).get("swap", standard)


def scan_liste() -> list:
    """Alle Märkte, die jeden Morgen analysiert werden (Env MARKT_SCAN, sonst ganzer Katalog)."""
    return _liste("MARKT_SCAN", list(KATALOG.keys()))


def katalog_api(handel: list) -> list:
    """Für Dashboard / API."""
    h = {norm(a) for a in handel}
    return [{"asset": n, "klasse": i["klasse"], "epic": epic(n),
             "richtung": "long" if nur_long(n) else "beide",
             "wochenende": bool(i.get("wochenende")), "handel": n in h}
            for n, i in KATALOG.items()]
