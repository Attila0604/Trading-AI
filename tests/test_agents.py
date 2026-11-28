import asyncio
import math

import pytest

import agents
from conftest import kerzen_aus_closes, trend_closes
from utils.json_parser import parse_agent_json


def test_parse_json_varianten():
    assert agents.parse_json('{"a": 1}', None) == {"a": 1}
    assert agents.parse_json('Hier ist das Ergebnis: {"a": {"b": 2}} Danke', None) == {"a": {"b": 2}}
    assert agents.parse_json('Text [1, 2] Text', None) == [1, 2]
    assert agents.parse_json("kein json", "fb") == "fb"
    assert agents.parse_json("", "fb") == "fb"


def test_parse_agent_json_codeblock():
    assert parse_agent_json('```json\n{"x": 1}\n```') == {"x": 1}
    assert parse_agent_json("nix") is None


def test_regel_signal_aufwaertstrend():
    r = agents.regel_signal("EUR/USD", kerzen_aus_closes(trend_closes()))
    assert r["signal"] == "long" and r["confluence"] >= agents.REGEL_MIN_CONFLUENCE


def test_regel_pipeline_ohne_signal_ruft_keine_ki(monkeypatch):
    aufgerufen = []
    monkeypatch.setattr(agents, "veto_agent", lambda s: aufgerufen.append(s))
    # Seitwärts-Welle an einer Stelle ohne Trend (Kurs zwischen EMA20 und EMA50)
    flach = kerzen_aus_closes([100 + 2 * math.sin(i / 4) for i in range(240)])
    res = asyncio.run(agents._regel_pipeline(["EUR/USD"], {"EUR/USD": flach}))
    assert not aufgerufen
    assert res["decisions"][0]["action"] == "hold"


def test_regel_pipeline_veto_wird_angewendet(monkeypatch):
    monkeypatch.setattr(agents, "veto_agent", lambda s: {
        "pruefungen": {"EUR/USD": {"veto": True, "grund": "EZB", "ereignis": "EZB 30.10."}},
        "marktlage": "", "fehler": False})
    res = asyncio.run(agents._regel_pipeline(["EUR/USD"], {"EUR/USD": kerzen_aus_closes(trend_closes())}))
    d = res["decisions"][0]
    assert d["veto"] is True and d["status"] == "rejected" and d["direction"] == "long"


def test_veto_agent_kaputte_antwort_heisst_kein_veto(monkeypatch):
    monkeypatch.setattr(agents, "call_claude", lambda *a, **k: "Entschuldigung, keine Daten.")
    r = agents.veto_agent([{"asset": "EUR/USD", "direction": "long", "indikatoren": {}}])
    assert r["fehler"] is True and r["pruefungen"] == {}


# M2 behoben: Asset-Namen werden über maerkte.norm normalisiert
def test_veto_robust_gegen_asset_schreibweise(monkeypatch):
    monkeypatch.setattr(agents, "call_claude", lambda *a, **k:
                        '{"pruefungen":[{"asset":"EURUSD","veto":true,"grund":"EZB","ereignis":"EZB"}],'
                        '"marktlage":""}')
    monkeypatch.setattr(agents, "veto_agent", agents.veto_agent)
    res = asyncio.run(agents._regel_pipeline(["EUR/USD"], {"EUR/USD": kerzen_aus_closes(trend_closes())}))
    assert res["decisions"][0]["veto"] is True


def test_pipeline_ueberspringt_offene_assets(monkeypatch):
    """Offener Trade: Markt wird noch analysiert (Übersicht), aber keine Entscheidung, keine KI."""
    monkeypatch.setattr(agents, "veto_agent", lambda s: (_ for _ in ()).throw(AssertionError("keine KI")))
    kerzen = kerzen_aus_closes(trend_closes())

    class Client:
        def is_connected(self):
            return True

        async def get_historical_prices(self, epic, res, n):
            return kerzen

    res = asyncio.run(agents.run_pipeline(["EUR/USD"], capital_client=Client(),
                                          skip_assets=["EUR/USD"]))
    assert res["decisions"] == [] and res["uebersprungen"] == ["EUR/USD"]
    zeile = res["marktuebersicht"]["zeilen"][0]
    assert zeile["asset"] == "EUR/USD" and zeile["status"] == "Trade offen"


def test_pipeline_scannt_alle_maerkte_handelt_nur_auswahl(monkeypatch):
    gepruefte = []
    monkeypatch.setattr(agents, "veto_agent", lambda s: gepruefte.extend(x["asset"] for x in s) or
                        {"pruefungen": {}, "marktlage": "", "fehler": False})
    kerzen = kerzen_aus_closes(trend_closes())

    class Client:
        def is_connected(self):
            return True

        async def get_historical_prices(self, epic, res, n):
            return kerzen

    res = asyncio.run(agents.run_pipeline(["BTC/USD"], capital_client=Client(),
                                          scan_assets=["EUR/USD", "GOLD", "US100"]))
    assert [d["asset"] for d in res["decisions"]] == ["BTC/USD"]
    assert gepruefte == ["BTC/USD"]                     # KI nur für Handels-Märkte
    zeilen = {z["asset"]: z for z in res["marktuebersicht"]["zeilen"]}
    assert set(zeilen) == {"BTC/USD", "EUR/USD", "XAU/USD", "US100"}
    assert zeilen["EUR/USD"]["status"] == "Signal (nur beobachtet)"
    assert "Marktbreite" in res["marketOverview"]


def test_nur_abgeschlossene_kerzen():
    from datetime import datetime
    k = [{"time": "2026-11-26T00:00:00", "close": 1}, {"time": "2026-11-27T00:00:00", "close": 2},
         {"time": "2026-11-28T00:00:00", "close": 3}]
    jetzt = datetime(2026, 11, 28, 6, 0)                # 07:00 Wien: Tageskerze erst 6 h alt
    assert [c["close"] for c in agents.nur_abgeschlossene(k, "DAY", jetzt)] == [1, 2]
    assert len(agents.nur_abgeschlossene(k, "DAY", datetime(2026, 11, 29, 0, 1))) == 3


def test_nur_long_unterdrueckt_shorts():
    abwaerts = kerzen_aus_closes([400 - c for c in trend_closes()])   # gespiegelter Trend
    assert agents.regel_signal("BTC/USD", abwaerts)["signal"] == "short"
    r = agents.regel_signal("US100", abwaerts)            # Index: nur Long
    assert r["signal"] is None and "nur Long" in r["grund"]
