# Analyse Trading Multi-Agent v3.3 (Stand 28.11.2026)

Grundlage: kompletter Code (~8.300 Zeilen), Testsuite (`pytest`: 90 passed, 3 xfailed),
Dashboard-Stand vom 28.11.2026 und ein **neuer 10-Jahres-Backtest** der Live-Regeln
(`tools/backtest_10j.py`, 414 Trades auf EUR/USD, Gold, S&P 500, BTC).

Die Oktober-Analyse (`ANALYSE_2026-10.md`) bleibt gültig; hier geht es um das, was
seitdem neu dazukommt, und um die Frage: **Hat die Strategie überhaupt einen Vorteil?**

---

## 0. Kurzfassung

1. **Die 8 Demo-Trades sagen noch nichts aus.** 4 Gewinne aus 6 abgeschlossenen
   Trades sind statistisch mit einer echten Trefferquote zwischen ~30 % und ~90 %
   vereinbar. +4,7 % ROI ist bei dieser Stichprobe Zufall, im Guten wie im Schlechten.
2. **Nach Finanzierungskosten ist die Strategie im Backtest knapp bei null**
   (Ø +0,07 R pro Trade, 95 %-Konfidenzintervall −0,06 … +0,20 R). Vor Kosten +0,23 R.
   Die Übernacht-Finanzierung frisst rund zwei Drittel des Vorteils.
3. **Fast der ganze Gewinn kommt von BTC**, und dort hat er in den letzten 5 Jahren
   stark nachgelassen (+0,57 R → +0,01 R netto).
4. **EUR/USD verliert netto signifikant** (−0,28 R pro Trade, KI komplett unter null).
   **Shorts auf Gold und S&P 500 verlieren schon vor Kosten** (−0,27 R bzw. −0,24 R).
5. **Drei neue Code-Befunde mit direkter Wirkung:** Das Live-Signal um 07:00 wird aus
   einer *unfertigen* Tageskerze berechnet (der Backtest nimmt fertige Kerzen), eine
   verpasste 07:00-Analyse (Redeploy, Neustart) wird nie nachgeholt, und
   unrealisierte Verluste offener Trades sind für den Drawdown-Schutz unsichtbar.

---

## 1. Was das Dashboard (28.11.2026) wirklich sagt

| Kennzahl | Wert | Einordnung |
|---|---|---|
| Kapital | €1.046,91 (+4,69 %) | 6 abgeschlossene Trades, Ø +0,98 R |
| Win-Rate | 66,7 % (4/6) | 95 %-Intervall grob 30–90 % → **keine Aussage möglich** |
| Max. Drawdown | 4,73 % | bei 2 % Risiko pro Trade = gut 2 Verluste in Folge, normal |
| KI-Vetos | 9 (6 laufen), 3 wären gewonnen / 0 verloren | blockierte Trades bisher **besser** (Ø +1,91 R) als ausgeführte – bei n = 3 aber ebenfalls Zufall |
| Offenes Risiko | 3,9 % / 15 % | Schutz greift korrekt |

**Wie viele Trades braucht man für ein Urteil?** Die Streuung pro Trade liegt bei
etwa 1,3 R. Um einen echten Vorteil von +0,2 R pro Trade sicher (95 %) von null zu
unterscheiden, braucht es rund **160 Trades**, für +0,1 R über 600. Das System macht
mit den Portfolio-Limits real ca. 25–35 Trades pro Jahr. **Die Demo allein kann die
Strategie also erst in mehreren Jahren bestätigen oder widerlegen.** Die Bewertung
muss über einen sauberen Backtest (Abschnitt 2 und 5.3) laufen, die Demo dient der
Kontrolle, dass live dasselbe passiert wie im Backtest.

---

## 2. 10-Jahres-Backtest der Live-Regeln

**Methode:** `tools/backtest_10j.py` lädt 10 Jahre Tageskurse von Yahoo Finance und
schickt sie durch genau den Code, der live entscheidet (`indicators.py`,
`handelsregeln.py`, `backtest.trades_aus_signalen`): ATR-Stops 3×/6×, Stop-Nachzug
nach 14 Tagen ab +1 R, Timeout 45 Tage, Mindest-Confluence 6. „Netto“ zieht die
Finanzierung mit den Sätzen aus `config.py` ab. 95 %-KI per Bootstrap.

> Einschränkung: Yahoo ≠ Capital.com-CFD (Gold = Future, S&P = Index, kein Spread).
> Die Richtung der Ergebnisse ist belastbar, die zweite Nachkommastelle nicht.

### 2.1 Basis = so wie live heute

| Asset | Trades | Ø R brutto | Ø R netto | 95 %-KI netto | 1. Hälfte netto | 2. Hälfte netto |
|---|---:|---:|---:|---|---:|---:|
| EUR/USD | 70 | +0,03 | **−0,28** | −0,51 … −0,05 | −0,32 | −0,24 |
| Gold | 89 | +0,15 | −0,02 | −0,28 … +0,25 | −0,23 | +0,20 |
| S&P 500 | 80 | +0,05 | −0,10 | −0,35 … +0,15 | −0,09 | −0,11 |
| BTC | 175 | +0,43 | **+0,33** | +0,12 … +0,54 | +0,57 | **+0,01** |
| **Portfolio** | **414** | **+0,23** | **+0,07** | −0,06 … +0,20 | | |

Mit 2 % Risiko pro Trade wären das (vor Portfolio-Limits) EUR/USD −25 %,
S&P −10 %, Gold +2 %, BTC +197 % in 10 Jahren – BTC trägt alles.

### 2.2 Wo der Vorteil herkommt und wo er verloren geht

* **Finanzierung ist der größte Kostenblock.** Sie fällt auf das Nominal an
  (= Einsatz / SL %). Bei EUR/USD ist der Stop eng (Tages-ATR ~0,5 % → SL ~1,5 %),
  das Nominal also ~67× der Einsatz, und die Trades laufen im Median 36 Handelstage.
  Ergebnis: ~0,3 R Kosten pro Trade bei einem Brutto-Vorteil von 0,03 R.
* **Shorts auf Assets mit Aufwärtsdrift verlieren:** Gold −0,27 R, S&P −0,24 R
  brutto. Bei BTC sind Shorts knapp positiv, Longs aber viermal besser.
* **RSI-Gegentrend-Signale sind selten und uneinheitlich:** 26 Trades in 10 Jahren
  über alle Assets. S&P 0 von 6 gewonnen, BTC 7 von 10. Zu wenig für eine eigene
  Regel, aber sie werden heute genauso gemanagt wie Trend-Trades (2 R Ziel,
  Wochen Haltedauer), was zu einem Gegentrend-Einstieg nicht passt.
* **Confluence 8 (Trend + MACD + RSI- oder Bollinger-Bestätigung) ist deutlich
  besser als Confluence 7:** +0,48 R vs. +0,13 R brutto.
* **Gap-Stops:** 12 SL-Treffer in 10 Jahren lagen hinter einer Kurslücke, der echte
  Ausstieg wäre bei Ø −1,05 bis −1,10 R gewesen statt der gebuchten −1,00 R.

### 2.3 Varianten (alle netto, Portfolio)

| Variante | Trades | Ø R netto | 95 %-KI |
|---|---:|---:|---|
| Basis (live heute) | 414 | +0,07 | −0,06 … +0,20 |
| nur Confluence ≥ 8 | 264 | +0,15 | −0,01 … +0,31 |
| Long-only | 272 | +0,18 | **+0,02 … +0,34** |
| EMA200-Filter (nur mit dem langen Trend) | 390 | +0,04 | −0,08 … +0,16 |

**Wichtig:** Diese Varianten wurden auf denselben Daten gefunden, auf denen sie
gemessen werden. Das ist genau die Kurvenanpassung, vor der `optimiere_parameter`
warnt. „Long-only für Gold und S&P“ hat eine wirtschaftliche Begründung (langfristige
Aufwärtsdrift plus Finanzierung) und ist deshalb glaubwürdiger als „Confluence ≥ 8“.
Gold profitiert dabei stark vom Bullenmarkt der letzten Jahre, das ist kein
Naturgesetz.

---

## 3. Neue Code-Befunde

| # | Befund | Ort | Wirkung |
|---|---|---|---|
| **N1** | **Live-Signal aus unfertiger Tageskerze.** Um 07:00 ist die letzte DAY-Kerze erst wenige Stunden alt. RSI, MACD, EMA, Bollinger und ATR werden mit diesem Zwischenstand berechnet. Der Backtest rechnet mit fertigen Kerzen, live läuft also ein anderes (verrauschteres) System. Steht in `backtest.py` als „nicht abgebildet“, wurde aber nie behoben. | `agents._marktdaten_holen`, `agents.regel_signal` | Signale flackern, Backtest gilt nur eingeschränkt |
| **N2** | **Verpasste Analyse wird nie nachgeholt.** APScheduler 3.x hat `misfire_grace_time=1 s`, der Jobstore liegt im Speicher. Ein Redeploy oder Absturz um 07:00 = Tag ohne Analyse, ohne Meldung. Der 4h-Ergebnis-Check startet nach jedem Deploy neu bei 4 h. | `main.lifespan` | stille Lücken in der Demo |
| **N3** | **Gap-Stops werden zu günstig gebucht.** Öffnet eine Kerze bereits hinter dem SL (Wochenende, Nachrichten), bucht `kerze_trifft` trotzdem exakt −1 R. Live und Backtest gleichermaßen. | `handelsregeln.kerze_trifft`, `bewerte_position` | Verluste ~5–10 % unterschätzt bei Gap-Trades |
| **N4** | **Drawdown-Schutz sieht offene Verluste nicht.** Kapital und Drawdown kommen nur aus geschlossenen Trades. Laufen 6 offene Trades je fast bis zum SL, steht der Schutz noch auf NORMAL, obwohl real ~12 % weg sind. | `demo_tracker.get_statistik` | Schutz greift zu spät |
| **N5** | **Finanzierung ist geschätzt und richtungsblind.** Pauschale Sätze je Asset, für Long und Short gleich. Da sie über Gewinn oder Verlust entscheidet (Abschnitt 2), muss sie stimmen. | `config.FINANZIERUNG_SAETZE` | Ergebnis ±0,1–0,3 R je Trade unsicher |
| **N6** | **`/status` ist offen und liefert zu viel:** komplette Config, Kapital, Veto-Statistik. Der Railway-Healthcheck braucht nur „lebt“. | `main.status`, `OFFENE_PFADE` | Info-Leck (Demo, aber trotzdem) |
| **N7** | **Kelly rechnet mit dem geplanten R:R** (`tp/sl` = 2,0). Durch Stop-Nachzug und Timeout ist der echte Ø-Gewinn kleiner, Kelly setzt also zu viel. | `money_management._mode_kelly` | nur relevant, wenn Kelly gewählt wird |
| **N8** | **Signaltyp und Confluence werden nicht gespeichert.** Ob ein Trade aus dem Trend- oder dem RSI-Zweig kam, steht nur im Freitext. Ohne Spalte lässt sich live nicht getrennt auswerten. | `demo_tracker.signal_oeffnen` | Auswertung erschwert |
| **N9** | **Veraltetes Modell + SDK.** Default `claude-haiku-4-5-20251001`, `anthropic==0.34.0`. Für den Veto-Prüfer (Websuche, Termine erkennen) lohnt ein aktuelles Modell; `pause_turn` wird weiterhin nicht behandelt (alt M7). | `agents.AGENT_MODEL`, `requirements.txt` | Veto-Qualität, leere Antworten |
| **N10** | **Dashboard pollt `/status` alle 15 s**, jeder Aufruf liest die komplette Excel-Datei synchron im Event-Loop. Mit mehreren offenen Tabs/Geräten summiert sich das. | `dashboard.html:1276`, `main.status` | Last, Hänger (alt M4) |

### Noch offen aus der Oktober-Analyse

* **K1–K4** (Live-Order-Pfad: LONG/SHORT statt BUY/SELL, Euro als Kontraktgröße,
  Auto-Trade ignoriert Veto + Schutz, dealReference statt dealId). Solange
  `ORDERS_ENABLED=false` bleibt, harmlos. **Vor Echtgeld Pflicht.**
* **M2** Veto-Zuordnung über exakten Asset-String (xfail-Test vorhanden).
* **M4** Excel als Datenbank, **M5** doppelte Epic-Mappings, **M6** Veto-Urteil
  ab 10 Trades, **M7** `pause_turn`.

---

## 4. Verbesserungsvorschläge – Schritt für Schritt

### Stufe 1 – sofort, klein, kein Strategie-Eingriff

1. **Nur fertige Tageskerzen verwenden (N1).** In `agents._marktdaten_holen` die
   letzte Kerze verwerfen, wenn ihr Datum = heute ist. Dann rechnen Live und Backtest
   exakt gleich. Einstieg bleibt 07:00 zum aktuellen Kurs.
2. **Scheduler robust machen (N2).** `misfire_grace_time=3600, coalesce=True` für
   alle Jobs, und beim Start prüfen: Werktag, nach 07:00, vor 12:00 und heute noch
   keine Analyse → sofort nachholen.
3. **Signaltyp + Confluence als Excel-Spalten (N8).** Kostet nichts, macht jede
   spätere Auswertung möglich.
4. **Veto-Zuordnung normalisieren (M2).** `_norm_asset` + Epic-Alias, der xfail-Test
   ist schon da.
5. **`/status` auf `{"status": "running"}` reduzieren (N6)**, den Rest in einen
   geschützten Endpoint.

### Stufe 2 – Strategie, auf Basis des Backtests

6. **EUR/USD vorerst aus `TRADING_ASSETS` nehmen** oder erst mit echten
   Finanzierungssätzen wieder rein. Netto im Backtest klar negativ.
7. **Long-only für Gold und S&P 500.** Shorts verlieren dort schon vor Kosten.
   Umsetzung als Env-Variable, z. B. `NUR_LONG=XAU/USD,US500`.
8. **Echte Finanzierungssätze (N5).** Von Capital.com je Markt und Richtung holen
   (Markt-Details-Endpoint, Feldnamen vorher gegen die API-Doku prüfen) und in
   Demo und Backtest verwenden.
9. **Gap-Stops realistisch buchen (N3):** liegt die Eröffnung der Kerze bereits
   hinter dem Stop, zum Eröffnungskurs schließen. `kerze_trifft` braucht dafür `open`.
10. **Drawdown auf Equity inkl. offener Positionen (N4).** Der 4h-Check kennt den
    Kurs ohnehin, der unrealisierte P&L kann dort mitgeschrieben und im Schutz
    berücksichtigt werden.
11. **Confluence ≥ 8 nicht sofort scharf schalten**, sondern als Schatten-Statistik
    mitlaufen lassen (dank Spalte aus Punkt 3 einfach): echte Trades weiter ab 6,
    getrennte Auswertung 6/7/8.

### Stufe 3 – Auswertung ehrlich machen

12. **Walk-forward-Backtest:** Parameter auf Jahr 1–5 wählen, auf Jahr 6–10 prüfen,
    dann rollierend. Nur was außerhalb der Lerndaten hält, wird übernommen.
13. **Konfidenzintervalle überall:** Dashboard-„Urteil“ und Veto-Vergleich mit
    95 %-Intervall statt fester 0,1-R-Schwelle, frühestens ab ~30 Trades je Gruppe (M6).
14. **Live gegen Backtest abgleichen:** Für jeden Demo-Trade festhalten, ob der
    Backtest am selben Tag dasselbe Signal gegeben hätte. Weichen sie ab, ist
    irgendwo ein Fehler (N1 wäre so aufgefallen).
15. **Mehr unabhängige Märkte statt mehr Parameter:** Die Stichprobe wächst nur über
    mehr Trades. Weitere Indizes/Rohstoffe erst nach eigenem Backtest, und der
    Richtungsdeckel (`MAX_GLEICHE_RICHTUNG`) bleibt wichtig.

### Stufe 4 – vor echtem Geld

16. K1–K4 beheben, Integrationstest gegen das Capital.com-Demokonto.
17. Aktuelles Modell für den Veto-Prüfer per `AGENT_MODEL` (z. B. `claude-sonnet-5-5`,
    günstiger `claude-haiku-5-5`), `anthropic` aktualisieren, `pause_turn` behandeln (N9).
18. GitHub-Action, die `pytest` bei jedem Push laufen lässt.
19. Mittelfristig SQLite statt Excel, Excel nur noch als Export (M4, N10).

---

## 5. Realistische Erwartung

Mit den heutigen Regeln und Kostenannahmen liegt der Erwartungswert bei etwa
+0,07 R pro Trade. Bei 2 % Risiko und ~30 Trades pro Jahr wären das rund **+4 % pro
Jahr bei Drawdowns von 15–25 %** – und das Intervall schließt null ein. Mit Punkt 6
und 7 (ohne EUR/USD, Long-only bei Gold/S&P) steigt der Backtest-Wert auf ~+0,2 R,
das muss sich aber erst außerhalb der Lerndaten bestätigen (Punkt 12).

Der aktuelle Demo-Stand (+4,7 %) ist erfreulich, aber noch kein Beleg. Das Ziel der
nächsten Monate sollte sein, dass Live und Backtest **dasselbe** messen (Stufe 1)
und die Kosten stimmen (Punkt 8). Dann sagt jeder weitere Demo-Trade etwas aus.

---

## 6. Umgesetzt (28.11.2026)

| Punkt | Änderung |
|---|---|
| N1 / 1 | Nur fertige Kerzen: `agents.nur_abgeschlossene` verwirft die laufende Tageskerze. |
| N2 / 2 | Scheduler mit `misfire_grace_time=3600`, `coalesce`; fehlende Morgen-Analyse wird nach Neustart bis 12:00 nachgeholt; Ergebnis-Check zu festen Uhrzeiten. |
| N8 / 3 | Excel-Spalten `Signaltyp`, `Confluence`, `Klasse`. |
| M2 / 4 | Veto-Zuordnung über `maerkte.norm` (EURUSD = EUR/USD = eurusd). |
| M5 | Ein Markt-Katalog (`maerkte.py`) statt zwei Epic-Mappings. |
| 6 / 7 | Handelsliste aus dem Backtest (ohne Devisen), Long-only für Indizes/Metalle/Energie - auch im Backtest-Endpoint. |
| neu | Komplette Marktanalyse über 18 Märkte jeden Morgen (ohne KI-Kosten), Dashboard-Tabelle, Klassen-Deckel `MAX_PRO_KLASSE`, stärkste Signale zuerst. |

Backtest der zusätzlichen Märkte (10 Jahre, netto, mit Richtungsregel):
US100 +0,35 · ETH +0,22 · Silber +0,11 · Öl +0,12 · J225 +0,08 · Erdgas +0,06 ·
US30 +0,05 · Kupfer +0,03 · US500 ±0 · DE40 −0,04 · GBP/USD −0,17 · AUD/USD −0,23 ·
USD/JPY −0,25 · UK100 −0,27 · USD/CHF −0,30.
