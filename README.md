# Trading Multi-Agent v3.3 🤖📈

KI-gestütztes Trading-System mit 6 Claude-Agenten, Capital.com API-Integration und WhatsApp-Benachrichtigungen.

---

## 🏗️ Architektur

```
📡 News Sentinel    → Web-Suche + Sentiment-Analyse
📊 Tech Analyst     → RSI, MACD, EMA 20/50/200, Bollinger Bands
🌐 Macro Scout      → Fed/EZB, VIX, DXY, Risikoappetit
🛡️ Risk Guardian    → Position Sizing, SL/TP Berechnung
🎯 Strategy AI      → Strategie-Auswahl & Optimierung
⚡ Executor         → Capital.com API Orders
🧠 Orchestrator     → Master-Koordination & finale Entscheidungen
```

---

## 🚀 Deployment: GitHub → Railway

### Schritt 1: GitHub Repository

1. Gehe zu **github.com** → **New Repository**
2. Name: `trading-agent` (Private empfohlen)
3. Lade alle Dateien hoch (Upload Files):
   - `main.py`
   - `agents.py`
   - `capital_client.py`
   - `excel_tracker.py`
   - `whatsapp.py`
   - `requirements.txt`
   - `railway.toml`

### Schritt 2: Railway Setup

1. **railway.app** → **New Project** → **Deploy from GitHub repo**
2. Repository auswählen: `trading-agent`
3. Railway erkennt automatisch Python/FastAPI

### Schritt 3: Volume erstellen (für Excel-Persistenz)

1. Railway Dashboard → **Add Volume**
2. Mount Path: `/app/data`
3. Name: `trading-data`

### Schritt 4: Environment Variables

Railway Dashboard → **Variables** → folgende eintragen:

```env
# Pflicht
ANTHROPIC_API_KEY=sk-ant-...

# Capital.com (Demo-Account)
CAPITAL_EMAIL=deine@email.com
CAPITAL_PASSWORD=deinPasswort
CAPITAL_API_KEY=           # optional, falls vorhanden
CAPITAL_DEMO=true          # false für Live-Account

# WhatsApp (CallMeBot)
CALLMEBOT_PHONE=4312345678   # Österreich: 43 + Nummer ohne 0
CALLMEBOT_APIKEY=123456

# Trading-Konfiguration
TRADING_ASSETS=BTC/USD,ETH/USD,XAU/USD,XAG/USD,OIL,US100   # optional, Standard aus maerkte.py
TRADING_STRATEGY=adaptive
MAX_RISK_PCT=2
STOP_LOSS_PCT=1.5
TAKE_PROFIT_PCT=3.0
POSITION_SIZE_EUR=1000
AUTO_TRADE=false           # true = vollautomatisch

# System
DATA_DIR=/app/data
```

### Schritt 5: Deploy

Railway deployt automatisch nach dem GitHub-Push.

---

## 📱 WhatsApp (CallMeBot) einrichten

1. Sende eine WhatsApp-Nachricht an **+34 644 59 78 13**:
   ```
   I allow callmebot to send me messages
   ```
2. Du bekommst einen API Key zurück
3. Trage Phone + API Key in Railway Variables ein

---

## 🌐 API Endpoints

| Method | Endpoint | Beschreibung |
|--------|----------|--------------|
| GET  | `/` | Dashboard (HTML) |
| POST | `/analyze` | Analyse-Pipeline starten |
| POST | `/trade` | Trade manuell platzieren |
| GET  | `/positions` | Offene Positionen |
| POST | `/close/{deal_id}` | Position schließen |
| GET  | `/balance` | Kontostand |
| GET  | `/signals` | Letzte Signale |
| GET  | `/history` | Trade-History |
| GET  | `/status` | System-Status |
| POST | `/connect` | Capital.com verbinden |

---

## 📊 Analyse starten

```bash
# Via curl
curl -X POST https://deine-app.railway.app/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "assets": ["EUR/USD", "BTC/USD", "XAU/USD"],
    "strategy": "adaptive",
    "risk_pct": 2,
    "sl_pct": 1.5,
    "tp_pct": 3.0,
    "auto_execute": false
  }'

# Trade manuell platzieren
curl -X POST https://deine-app.railway.app/trade \
  -H "Content-Type: application/json" \
  -d '{
    "asset": "EUR/USD",
    "direction": "long",
    "size": 1000
  }'
```

---

## 📈 Verfügbare Strategien

| ID | Name | Zeitrahmen | Risiko |
|----|------|-----------|--------|
| `trend` | Trend Following | 4H–1D | MITTEL |
| `reversion` | Mean Reversion | 1H–4H | NIEDRIG |
| `news_play` | News Catalyst | 5M–1H | HOCH |
| `breakout` | Breakout Hunter | 1H–4H | MITTEL |
| `scalping` | Scalp Modus | 1M–5M | HOCH |
| `adaptive` | KI Adaptiv | Dynamisch | VARIABEL |

---

## 📁 Excel Tracker

Wird automatisch in `/app/data/Trading_Tracker.xlsx` gespeichert.

**Sheets:**
- `Analyse-Log` – Alle Analyse-Ergebnisse
- `Trades` – Ausgeführte Orders
- `Positionen` – Offene Positionen
- `Performance` – P&L Tracking
- `Einstellungen` – System-Konfiguration

---

## ⚠️ Wichtige Hinweise

- **IMMER** zuerst mit Demo-Account (`CAPITAL_DEMO=true`) testen!
- `AUTO_TRADE=false` lassen bis das System vollständig getestet ist
- Capital.com Demo-API: `https://demo-api-capital.backend.capital`
- Capital.com Live-API: `https://api-capital.backend.capital`
- Die Frontend-App (React) kann mit dem Backend via `/analyze` und `/trade` kommunizieren

---

## 🔗 Links

- Capital.com API Docs: https://open-api.capital.com
- CallMeBot: https://www.callmebot.com/blog/free-api-whatsapp-messages/
- Railway Docs: https://docs.railway.app

## Portfolio-Schutz (v3.1, Backend)

Greift in `demo_tracker.get_risiko_status()` **vor** jedem Demo-Trade – nicht nur im Dashboard:

| Env-Variable | Default | Wirkung |
|---|---|---|
| `DD_PAUSE_PCT` | 10 | Aktueller Drawdown vom Kapital-Hoch ≥ X % → keine neuen Trades |
| `DD_VORSICHT_PCT` | 5 | Drawdown ≥ X % → Einsatz × `DD_VORSICHT_FAKTOR` |
| `DD_VORSICHT_FAKTOR` | 0.5 | Einsatz-Faktor in der Vorsicht-Zone (und beim Neustart nach der Pause) |
| `DD_PAUSE_TAGE` | 14 | X Tage nach dem letzten Verlust im Pause-Bereich: vorsichtiger Neustart mit Einsatz × `DD_VORSICHT_FAKTOR`. Jeder weitere Verlust startet die Wartezeit neu. 0 = Pause hebt sich nie von selbst auf |
| `MAX_RISK_PCT` | 2 | Einsatz pro Trade in % des Kapitals (Modus `fixed_percent`). Der Regler „Max Risiko / Trade“ im Dashboard überschreibt den Wert |
| `MAX_EXPOSURE_PCT` | 15 | Summe offener Einsätze max. X % des Kapitals |
| `MAX_OFFENE_TRADES` | 6 | Max. gleichzeitig offene Demo-Trades |
| `EIN_TRADE_PRO_ASSET` | true | Kein zweiter Trade (auch nicht gegenläufig) im selben Asset |
| `ZEITZONE` | Europe/Vienna | Alle Zeitstempel (Excel, Timeout, Logs) |
| `BREAKEVEN_NACH_TAGEN` | 14 | Erst nach X Tagen Stop nachziehen. 0 = aus |
| `BREAKEVEN_AB_R` | 1.0 | Mindestgewinn in R, bevor nachgezogen wird (verhindert Nachziehen bei Rauschen) |
| `BREAKEVEN_STOP_R` | 0.3 | Wo der Stop dann liegt, in R — nicht auf dem Entry, sondern im Gewinn |
| `MAX_TRADE_TAGE` | 45 | Danach Schließen zum Marktpreis (Wochen-Horizont) |
| `MAX_GLEICHE_RICHTUNG` | 4 | Max. offene Positionen in dieselbe Richtung (Klumpenrisiko) |
| `MAX_PRO_KLASSE` | 2 | Max. offene Positionen je Anlageklasse (z. B. BTC + ETH, Gold + Silber) |

### Märkte & komplette Marktanalyse (seit 28.11.2026)

Alle Märkte stehen in `maerkte.py` (Epic, Anlageklasse, Finanzierung, Richtungsregel).
Jeden Morgen werden **alle 18 Märkte** analysiert (Devisen, Indizes, Metalle, Energie,
Krypto), gehandelt wird nur auf der Auswahl im Dashboard (Konfiguration → Assets).
Die Marktübersicht steht im Tab *Signale* und als Zusammenfassung in der WhatsApp.

* Standard-Handelsliste aus dem 10-Jahres-Backtest (`docs/ANALYSE_2026-11.md`):
  BTC, ETH, Gold, Silber, Öl, US100. Devisen verlieren dort nach Finanzierung und
  werden nur beobachtet.
* Indizes, Metalle und Energie werden **nur Long** gehandelt (Shorts verloren im
  Backtest schon vor Kosten). `NUR_LONG=aus` schaltet das ab, `NUR_LONG=US500,GOLD`
  setzt eine eigene Liste.
* `MARKT_SCAN` (Komma-Liste) begrenzt die Analyse, Standard ist der ganze Katalog.
* Heißt ein Epic bei Capital.com anders, wird der Markt automatisch über die Suche
  gefunden (Log: „Epic per Suche gefunden“).
* Signale werden nur aus **fertigen** Kerzen berechnet (die laufende Tageskerze um
  07:00 wird verworfen) - genau wie im Backtest.
* Verpasste 07:00-Analyse (Redeploy, Neustart) wird bis 12:00 automatisch nachgeholt.
* Neue Excel-Spalten: `Signaltyp` (trend/rsi), `Confluence`, `Klasse`.

### Volatilitäts-adaptive SL/TP

Fester Stop = bei jedem Asset etwas anderes: 2 % sind bei EUR/USD (~0,5 % Tagesbewegung) vier Tagesbewegungen weit weg, bei BTC (~3 %) weniger als eine. Deshalb SL/TP als Vielfaches des Tages-ATR.

| Env-Variable | Default | Wirkung |
|---|---|---|
| `VOLA_ADAPTIV` | true | ATR-basierte SL/TP statt fester Prozentsätze |
| `ATR_SL_FAKTOR` | 3.0 | SL = 3 × Tages-ATR (≈ 1,5 Wochen-ATR) |
| `ATR_TP_FAKTOR` | 6.0 | TP = 6 × Tages-ATR → R:R 2,0 |
| `ATR_SL_MIN_PCT` / `ATR_SL_MAX_PCT` | 1 / 10 | Unter-/Obergrenze gegen ATR-Ausreißer |
| `KERZEN_AUFLOESUNG` | DAY | Kerzenbasis der Analyse (vorher HOUR_4) |

Ein weiterer Stop kostet **kein** zusätzliches Euro-Risiko: der Einsatz *ist* der maximale Verlust, `sl_pct` bestimmt nur die Preisdistanz und damit die (kleinere) Position.

### Übernacht-Finanzierung

| Env-Variable | Default | Wirkung |
|---|---|---|
| `FINANZIERUNG_AN` | true | Swap-Kosten beim Schließen abziehen |
| `SWAP_FX_PCT` / `SWAP_INDEX_PCT` | 0.015 | % pro Tag auf das Nominal (= Einsatz / SL%) |
| `SWAP_GOLD_PCT` | 0.020 | " |
| `SWAP_CRYPTO_PCT` | 0.060 | " |

Manuelles Schließen im Dashboard: **💱 Markt** = zum aktuellen Kurs (echter P&L, mit Vorschau), ✅/❌ = voller TP/SL.
API: `GET /demo/trade/{id}/markt` (Vorschau), `POST /demo/trade/{id}/schliessen?ergebnis=markt|gewonnen|verloren|breakeven`.

Status: `GET /demo/risiko`, außerdem in `/status` und `/selftest`.

### Signalquelle: Regeln + KI-Veto (v3.3)

Die Handelsrichtung kommt aus festen Regeln (`indicators.py`, exakt dieselbe Logik
wie `backtest.py`). Die KI darf einen Trade nur noch **blockieren**, wenn ein
konkretes Ereignis ansteht (Fed/EZB, CPI, NFP …) oder die Nachrichtenlage klar
dagegen spricht. Vorschlagen oder umdrehen kann sie nichts.

Jedes blockierte Signal wird als **V-Zeile** (`V0001` …) ins Excel geschrieben und
im 4-Stunden-Check mitverfolgt, als wäre es gehandelt worden, aber ohne Kapital.
Das Dashboard vergleicht das Ø-Ergebnis in R von ausgeführten und blockierten
Signalen. Ab je 10 abgeschlossenen gibt es ein Urteil, ob das Veto hilft.

Assets mit offenem Trade werden gar nicht erst analysiert. Gibt es kein
Regel-Signal, fällt der KI-Aufruf ganz weg.

| Env-Variable | Default | Wirkung |
|---|---|---|
| `SIGNAL_QUELLE` | regeln | `regeln` = Regeln + KI-Veto, `ki` = alter Ablauf mit sechs Agenten |
| `AGENT_MODEL` | claude-haiku-4-5-20251001 | Modell für alle KI-Aufrufe |
| `REGEL_MIN_CONFLUENCE` | 6 | Mindest-Confluence eines Regel-Signals (wie im Backtest) |

Hinweis: Auch Regel-Signale laufen durch den Konfidenz-Filter im Dashboard
(Konfidenz = Confluence × 10). Min. Konfidenz 60 % entspricht Confluence 6
(`MIN_CONFIDENCE`, Default 60 – vorher 70, damit fielen alle reinen RSI-Signale weg).

**Confluence (seit 10.10.2026):** Basis 5. Trend + MACD in dieselbe Richtung +2,
ein RSI-Extrem in **dieselbe** Richtung +1 (Gegenrichtung zählt nicht mehr),
Bollinger-Ausbruch +1 nur in Signalrichtung (beim reinen RSI-Signal: auf der
überdehnten Seite). Reines RSI-Signal = 6. Bei völlig flachem Kurs ist der RSI
jetzt 50 statt 100 (vorher entstand daraus ein Short-Signal). Backtest und Live
nutzen dieselbe Logik, alte Backtest-Ergebnisse sind damit nicht mehr direkt
vergleichbar.

### Neuer Abschnitt (Tracker-Reset)

`POST /demo/reset?bestaetigung=RESET` — benennt die laufende `Trading_Tracker.xlsx` in
`Trading_Tracker_archiv_<Zeitstempel>.xlsx` um und startet die Statistik bei 0.
**Es wird nichts gelöscht.** Geht nur, wenn kein Trade mehr offen ist (sonst 409).
Knopf dafür im Konfigurations-Tab.

Gedacht für einen sauberen Schnitt zwischen zwei Parameter-Generationen: stehen
Trades mit alten und neuen SL/TP-Regeln in derselben Statistik, lässt sich hinterher
nicht mehr sagen, woran ein Ergebnis lag.

### Zugriffsschutz (`API_TOKEN`)

Ist `API_TOKEN` gesetzt, verlangen **alle** Endpoints den Header `X-API-Token`,
außer dem Dashboard (`/`) und `/status` (Railway-Healthcheck). Das Dashboard
fragt einmal nach dem Token und merkt ihn sich im Browser. Ohne `API_TOKEN`
bleibt alles offen, nur echte Orders (`/trade`, `/close/...`) sind dann gesperrt
(403).

Texte von KI und Server werden im Dashboard escaped, eingeschleustes HTML aus
Websuche-Ergebnissen wird nur noch als Text angezeigt.

### Backtest = Live-Logik (seit 10.10.2026)

SL/TP aus dem ATR, nachgezogener Stop, Timeout und Einstieg (Long zum Ask,
Short zum Bid) stehen in `handelsregeln.py`. Live-Check, Veto-Schattentrades und
Backtest rufen dieselben Funktionen auf. Der Backtest nutzt ATR-Stops, solange
`VOLA_ADAPTIV=true` ist und im Aufruf kein fester `sl_pct` steht. Er zeigt
zusätzlich das Ø-Ergebnis in R pro Trade und wie die Trades enden (Ziel, Stop,
nachgezogener Stop, Timeout). Nicht abgebildet sind Portfolio-Limits über
mehrere Assets und das KI-Veto.

### Datensicherheit

Excel-Dateien und `config.json` werden atomar geschrieben (erst Temp-Datei, dann
Austausch). Ein Absturz mitten im Speichern kann die Datei damit nicht mehr
zerstören. Zusätzlich legt der Tracker einmal pro Tag eine Kopie in
`<DATA_DIR>/backup/` ab, die letzten 14 bleiben erhalten. Ist die Excel trotzdem
unlesbar, bricht jeder Schreibversuch ab, statt die Datei mit einer leeren
Historie zu überschreiben.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Tests mit `xfail` dokumentieren bekannte, noch offene Fehler (siehe
`docs/ANALYSE_2026-10.md`).
