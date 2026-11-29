# Trading Multi-Agent v3.3 - Update 25.09.2026 (Regeln + KI-Veto)
from fastapi import FastAPI, BackgroundTasks, HTTPException, Header, Depends, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from contextlib import asynccontextmanager
import asyncio, os, sys, json, logging
from datetime import datetime

from config import (jetzt, BREAKEVEN_NACH_TAGEN, BREAKEVEN_AB_R,
                    BREAKEVEN_STOP_R, VOLA_ADAPTIV, ATR_SL_FAKTOR, ATR_TP_FAKTOR,
                    ATR_SL_MIN_PCT, ATR_SL_MAX_PCT)

from agents import run_pipeline, SIGNAL_QUELLE, AGENT_MODEL
from capital_client import CapitalClient
from excel_tracker import ExcelTracker
from whatsapp import send_whatsapp
from demo_tracker import (
    signal_oeffnen, trade_schliessen, tages_snapshot,
    get_offene_trades, get_statistik, generiere_tages_report, pnl_aus_preis,
    get_risiko_status, breakeven_aktivieren, tracker_zuruecksetzen,
    veto_protokollieren, veto_schliessen, get_offene_vetos,
)
from money_management import get_modi, MODI
from backtest import vergleiche_modi, optimiere_parameter
from indicators import calculate_all_indicators
import handelsregeln as hr
from utils.dateien import atomar_schreiben

# stream=sys.stdout: vorher ging alles auf stderr und Railway markierte JEDE
# Zeile als "error" (943 von 1001 Log-Zeilen). Jetzt nur echte Fehler rot.
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
                    stream=sys.stdout, force=True)
log = logging.getLogger(__name__)

import maerkte
# Handels-Märkte aus config.py (Standard: Backtest-Auswahl in maerkte.py).
# Analysiert wird jeden Morgen zusätzlich der ganze Katalog (maerkte.scan_liste).
from config import TRADING_ASSETS as ASSETS

# Alle aus config.py - EINE Quelle der Wahrheit. Eigene os.getenv-Zeilen mit
# abweichenden Defaults sind hier schon einmal zum Problem geworden.
from config import (TRADING_STRATEGY as STRATEGY, MAX_RISK_PCT, STOP_LOSS_PCT,
                    TAKE_PROFIT_PCT, POSITION_SIZE, AUTO_TRADE, DATA_DIR,
                    MIN_CONFIDENCE, MM_MODUS)
# Schreibschutz: nur aktiv, wenn API_TOKEN gesetzt ist (sonst offen wie bisher)
API_TOKEN       = os.getenv("API_TOKEN", "").strip()
# Wie lange darf ein Trade laufen, bevor er zum Marktpreis geschlossen wird?
# WICHTIG: Der Backtest kennt KEINE Zeitbegrenzung - Trades laufen dort bis SL
# oder TP. Ein zu kurzer Timeout kappt die Gewinner (die brauchen länger als die
# Verlierer) und macht die Live-Ergebnisse systematisch schlechter als den
# Backtest. Bei Tages-Kerzen dauert ein Trade im Schnitt ~12 Tage.
# Aus config.py, NICHT nochmal aus der Env lesen: hier stand ein eigener
# Default von 14 Tagen, der den Config-Wert stillschweigend ausgehebelt hat.
from config import MAX_TRADE_TAGE
DASHBOARD_URL   = os.getenv("DASHBOARD_URL", "https://trading-ai-production-5cca.up.railway.app")


os.makedirs(DATA_DIR, exist_ok=True)

capital = CapitalClient()
tracker = ExcelTracker(DATA_DIR)

latest_signals   = []
latest_analysis  = {}
pipeline_running = False
schedule_log     = []

active_config = {
    "assets":   ASSETS.copy(),
    "strategy": STRATEGY,
    "risk_pct": MAX_RISK_PCT,
    "sl_pct":   STOP_LOSS_PCT,
    "tp_pct":   TAKE_PROFIT_PCT,
    "size":     POSITION_SIZE,
    "conf":     MIN_CONFIDENCE,
    "mode":     "semi",
    "mm_modus": MM_MODUS,
    # Version der gespeicherten Config. Version 2 = Markt-Katalog: alte
    # config.json-Dateien hatten die feste 4er-Liste (inkl. EUR/USD, das im
    # Backtest netto verliert) und werden einmalig auf die neue Auswahl gehoben.
    "config_version": 2,
}
CONFIG_VERSION = 2

# ─── Config-Persistenz ───────────────────────────────────────────────────────
# Ohne das fällt die Config bei JEDEM Neustart auf die Code-Defaults zurück.
# Liegt im DATA_DIR (Railway-Volume), überlebt also Deployments.
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")


def config_laden():
    """Gespeicherte Config beim Start einlesen (nur bekannte Keys übernehmen)."""
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                gespeichert = json.load(f)
            alt = int(gespeichert.get("config_version") or 1) < CONFIG_VERSION
            for k, v in gespeichert.items():
                if k in active_config and v is not None and k != "config_version":
                    active_config[k] = v
            if alt:
                vorher = active_config["assets"]
                active_config["assets"] = ASSETS.copy()
                log.info(f"⚙️ Config auf Version {CONFIG_VERSION} gehoben: Märkte {vorher} → {active_config['assets']}")
            active_config["assets"] = list(dict.fromkeys(maerkte.norm(a) for a in active_config["assets"]))
            log.info(f"⚙️ Config geladen: {CONFIG_FILE}")
            if alt:
                config_speichern_datei()
        else:
            log.info("⚙️ Keine gespeicherte Config - Defaults aktiv")
    except Exception as e:
        log.error(f"Config laden fehlgeschlagen: {e} - Defaults aktiv")


def config_speichern_datei():
    """Aktuelle Config auf Platte schreiben."""
    try:
        def schreiben(pfad):
            with open(pfad, "w", encoding="utf-8") as f:
                json.dump(active_config, f, ensure_ascii=False, indent=2)
        atomar_schreiben(CONFIG_FILE, schreiben)   # nie eine halbe config.json
        log.info(f"⚙️ Config gespeichert: {CONFIG_FILE}")
        return True
    except Exception as e:
        log.error(f"Config speichern fehlgeschlagen: {e}")
        return False


config_laden()
# ─────────────────────────────────────────────────────────────────────────────


# ─── Zugriffsschutz ──────────────────────────────────────────────────────────
# Gilt für ALLE Endpoints außer dem Dashboard selbst und /status (Railway-
# Healthcheck). Vorher waren nur schreibende Endpoints geschützt - Kontostand,
# Positionen und der komplette Excel-Download waren für jeden mit der URL offen.
#
# Ohne API_TOKEN bleibt alles offen wie bisher (man kann sich nicht
# versehentlich aussperren) - AUSSER echten Orders: /trade und /close/...
# verlangen einen gesetzten Token.
OFFENE_PFADE = {"/", "/status"}


def pruefe_token(request: Request, x_api_token: str = Header(default="")):
    pfad = request.url.path
    if pfad in OFFENE_PFADE:
        return True
    if not API_TOKEN:
        if pfad == "/trade" or pfad.startswith("/close/"):
            raise HTTPException(status_code=403,
                                detail="Echte Orders erst nach Setzen von API_TOKEN möglich")
        return True   # Schutz nicht konfiguriert -> alles erlaubt
    if x_api_token != API_TOKEN:
        log.warning("🔒 Zugriff abgelehnt: falscher/fehlender API-Token")
        raise HTTPException(status_code=401, detail="Nicht autorisiert - API-Token fehlt oder ist falsch")
    return True
# ─────────────────────────────────────────────────────────────────────────────

scheduler = BackgroundScheduler(timezone="Europe/Vienna")


# ── Wochenende Check ──────────────────────────────────────────────────────────
def ist_wochenende() -> bool:
    """Samstag=5, Sonntag=6"""
    return jetzt().weekday() >= 5

def asset_handelbar(asset: str) -> bool:
    """Prüft ob ein Asset aktuell handelbar ist."""
    if ist_wochenende():
        handelbar = maerkte.wochenende_handelbar(asset)
        if not handelbar:
            log.info(f"⚠️ Wochenende → {asset} nicht handelbar")
        return handelbar
    return True


# ── Jobs ──────────────────────────────────────────────────────────────────────
LETZTE_ANALYSE_DATEI = os.path.join(DATA_DIR, "letzte_analyse.txt")


def letzte_analyse_datum() -> str:
    try:
        with open(LETZTE_ANALYSE_DATEI, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def analyse_nachholen_noetig(jetzt_=None) -> bool:
    """
    Nach einem Neustart/Redeploy: Werktag, zwischen 07:00 und 12:00, und heute
    lief noch keine Morgen-Analyse -> nachholen. Vorher ging so ein Tag still
    verloren (APScheduler verwirft verpasste Läufe, der Jobstore liegt im RAM).
    """
    j = jetzt_ or jetzt()
    if j.weekday() >= 5 or not (7 <= j.hour < 12):
        return False
    return letzte_analyse_datum() != j.strftime("%Y-%m-%d")


def morgen_analyse_job(trigger: str = "07:00 Morgen-Analyse"):
    log.info(f"🌅 Morgen-Analyse | {jetzt().strftime('%d.%m.%Y %H:%M')} | {trigger}")
    schedule_log.append({"time": jetzt().isoformat(), "trigger": trigger})
    def schreiben(pfad):
        with open(pfad, "w", encoding="utf-8") as f:
            f.write(jetzt().strftime("%Y-%m-%d"))
    try:
        atomar_schreiben(LETZTE_ANALYSE_DATEI, schreiben)
    except Exception as e:
        log.warning(f"Letzte-Analyse-Datum nicht gespeichert: {e}")
    asyncio.run(run_analysis_pipeline(AnalyzeRequest(
        assets=active_config["assets"],
        strategy=active_config["strategy"],
        risk_pct=active_config["risk_pct"],
        sl_pct=active_config["sl_pct"],
        tp_pct=active_config["tp_pct"],
        position_size=active_config["size"],
        auto_execute=AUTO_TRADE,
    )))


def tages_report_job():
    log.info("📊 Tages-Report...")
    tages_snapshot()
    report = generiere_tages_report()
    send_whatsapp(report)


def ergebnis_check_job():
    offene = get_offene_trades()
    if offene:
        log.info(f"🔍 Ergebnis-Check: {len(offene)} offene Trades")
        asyncio.run(_check_trade_results(offene))
    # Blockierte Signale mitverfolgen: was HÄTTEN sie gebracht?
    vetos = get_offene_vetos()
    if vetos:
        log.info(f"⛔ Veto-Schattencheck: {len(vetos)} blockierte Signal(e)")
        asyncio.run(_pruefe_vetos(vetos))


def _zeit(wert):
    try:
        s = str(wert or "").strip()
        return datetime.fromisoformat(s) if s else None
    except Exception:
        return None


async def _markt_lage(asset: str, action: str) -> tuple:
    """Momentanpreis der Schließ-Seite (Long: Bid, Short: Ask) + Stundenkerzen."""
    epic  = asset_to_epic(asset)
    preis = await capital.get_prices(epic)
    if hr.ist_long(action):
        kurs = preis.get("bid") or preis.get("ask")
    else:
        kurs = preis.get("ask") or preis.get("bid")
    try:
        kerzen = await capital.get_historical_prices(epic, "HOUR", 200)
    except Exception as ce:
        log.warning(f"Kerzen-Fetch {asset} fehlgeschlagen: {ce}")
        kerzen = []
    return (float(kurs) if kurs else None), kerzen


def _bewerte_zeile(z: dict, kurs, kerzen) -> dict:
    """Excel-Zeile (Trade oder Veto) -> handelsregeln.bewerte_position."""
    return hr.bewerte_position(
        entry=float(z.get("Entry-Price", 0) or 0),
        action=str(z.get("Action", "buy")).lower(),
        sl_pct=float(z.get("SL %", STOP_LOSS_PCT) or STOP_LOSS_PCT),
        tp_pct=float(z.get("TP %", TAKE_PROFIT_PCT) or TAKE_PROFIT_PCT),
        einsatz=float(z.get("Einsatz", 0) or 0),
        geoeffnet=_zeit(z.get("Geöffnet am")),
        be_seit=_zeit(z.get("BE-Seit")),
        be_stop=float(z.get("BE-Stop", 0) or 0),
        kerzen=kerzen, kurs=kurs, jetzt_=jetzt(),
    )


async def _pruefe_vetos(vetos: list):
    """
    Rechnet für jedes blockierte Signal aus, was es gebracht HÄTTE - mit exakt
    derselben Logik wie bei echten Trades (handelsregeln.bewerte_position),
    inklusive nachgezogenem Stop. Vorher fehlte der Stop-Nachzug bei den Vetos,
    der Vergleich "Veto hilft / schadet" war dadurch verzerrt.
    Keine Wirkung auf Kapital.
    """
    if not capital.is_connected():
        await capital.connect()
    for v in vetos:
        vid = v.get("ID", "?")
        try:
            if float(v.get("Entry-Price", 0) or 0) <= 0 or float(v.get("Einsatz", 0) or 0) <= 0:
                continue
            kurs, kerzen = await _markt_lage(str(v.get("Asset", "")).strip(), str(v.get("Action", "buy")))
            b = _bewerte_zeile(v, kurs, kerzen)
            if b["ergebnis"]:
                veto_schliessen(vid, b["ergebnis"], b["pnl"], b["exit"])
            elif b["be_stop_neu"]:
                breakeven_aktivieren(vid, b["be_stop_neu"])
        except Exception as e:
            log.error(f"Veto-Schattencheck Fehler [{vid}]: {e}")


async def _check_trade_results(offene: list):
    """Prüft offene Demo-Trades: SL/TP, nachgezogener Stop, Timeout (handelsregeln.py)."""
    if not capital.is_connected():
        await capital.connect()

    for trade in offene:
        try:
            # Excel-Spalten-Keys (nicht lowercase!)
            asset = str(trade.get("Asset", "")).strip()
            if not asset:
                continue
            trade_id    = trade.get("ID", "Unbekannt")
            entry_price = float(trade.get("Entry-Price", 0) or 0)
            action      = str(trade.get("Action", "buy")).lower()
            einsatz     = float(trade.get("Einsatz", 0) or 0)

            current_price, kerzen = await _markt_lage(asset, action)
            if not current_price:
                log.warning(f"Kein Preis für {asset}")
                continue
            if entry_price <= 0:
                kerzen = []          # ohne Entry nichts zu scannen

            b = _bewerte_zeile(trade, current_price, kerzen)
            alter_std = b["alter_tage"] * 24
            log.info(f"🔍 {trade_id} | {asset} | Entry: {entry_price} | Aktuell: {current_price} | {alter_std:.1f}h")

            # Trades ohne Einstiegspreis (z.B. aus einer Verbindungsstörung) sind
            # nicht auswertbar -> als "abgebrochen" schließen, NICHT als Verlust
            # werten, sonst verfälschen sie die Win-Rate.
            if entry_price <= 0:
                if alter_std > 4:
                    trade_schliessen(trade_id, "abgebrochen", 0.0)
                    log.info(f"🗑️ {trade_id} ohne Entry-Price → abgebrochen (zählt nicht in der Statistik)")
                continue

            # Stop nachziehen (nach BREAKEVEN_NACH_TAGEN und ab BREAKEVEN_AB_R im Plus)
            if b["be_stop_neu"]:
                neuer_stop = b["be_stop_neu"]
                breakeven_aktivieren(trade_id, neuer_stop)
                unreal    = einsatz * (b["unreal_r"] or 0)
                gesichert = BREAKEVEN_STOP_R * einsatz
                log.info(f"⚖️ {trade_id} nach {b['alter_tage']:.1f} Tagen bei €{unreal:.2f} "
                         f"→ Stop auf {neuer_stop:.5f}")
                send_whatsapp(
                    f"⚖️ *Stop nachgezogen*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📊 {trade_id} | {asset} | {action.upper()}\n"
                    f"📈 Entry: {entry_price:.5f} | Aktuell: {current_price:.5f}\n"
                    f"💰 Unrealisiert: +€{unreal:.2f} nach {b['alter_tage']:.1f} Tagen\n"
                    f"🔒 Stop auf {neuer_stop:.5f} - mindestens +€{gesichert:.2f} gesichert"
                )

            ergebnis = b["ergebnis"]
            if ergebnis:
                grund_txt = {"tp": "✅ TP", "sl": "❌ SL", "be": "⚖️ Nachgezogener Stop",
                             "timeout": f"⏰ Timeout nach {MAX_TRADE_TAGE:.0f} Tagen"}[b["grund"]]
                log.info(f"{grund_txt} {trade_id} | {asset} | Exit {b['exit']:.5f} | P&L €{b['pnl']:.2f}")
                # Volle TP/SL-Treffer über die gespeicherten Beträge buchen, alles andere zum Preis
                pnl_override = None if b["grund"] in ("tp", "sl") else b["pnl"]
                geschlossen = trade_schliessen(trade_id, ergebnis, pnl_override)
                stats       = get_statistik()
                pnl_wert    = float(geschlossen.get("P&L", 0) or 0)
                ergebnis    = geschlossen.get("Status", ergebnis)
                emoji = {"gewonnen": "✅", "verloren": "❌", "breakeven": "⚖️"}.get(ergebnis, "🗑️")
                send_whatsapp(
                    f"{emoji} *Demo-Trade {ergebnis.upper()}*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📊 {asset} | {action.upper()}\n"
                    f"📈 Entry: {entry_price:.5f}\n"
                    f"📉 Aktuell: {current_price:.5f}\n"
                    f"💰 P&L: {'+' if pnl_wert >= 0 else ''}€{pnl_wert:.2f}\n"
                    f"💼 Kapital: €{stats['aktuelles_kapital']:.2f}\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"🌐 {DASHBOARD_URL}"
                )

        except Exception as e:
            log.error(f"Ergebnis-Check Fehler [{trade.get('ID', 'Unbekannt')}]: {e}")


# ── Lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # misfire_grace_time: APScheduler 3.x verwirft einen Lauf, der mehr als 1 s
    # zu spät dran ist. coalesce: mehrere verpasste Läufe = einer.
    robust = {"misfire_grace_time": 3600, "coalesce": True, "max_instances": 1}
    scheduler.add_job(morgen_analyse_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=7, minute=0, timezone="Europe/Vienna"),
        id="morgen_analyse", replace_existing=True, **robust)
    scheduler.add_job(tages_report_job,
        trigger=CronTrigger(hour=20, minute=0, timezone="Europe/Vienna"),
        id="tages_report", replace_existing=True, **robust)
    # Feste Uhrzeiten statt "alle 4 h ab Start": sonst verschiebt jeder Redeploy den Check
    scheduler.add_job(ergebnis_check_job,
        trigger=CronTrigger(hour="1,5,9,13,17,21", minute=10, timezone="Europe/Vienna"),
        id="ergebnis_check", replace_existing=True, **robust)
    if analyse_nachholen_noetig():
        log.info("⏰ Heutige Morgen-Analyse fehlt (Neustart?) → wird in 60 s nachgeholt")
        from datetime import timedelta
        scheduler.add_job(morgen_analyse_job, trigger="date",
                          run_date=datetime.now() + timedelta(seconds=60),
                          kwargs={"trigger": "Nachgeholt nach Neustart"},
                          id="morgen_analyse_nachholen", replace_existing=True, **robust)
    scheduler.start()

    try:
        connected = await capital.connect()
        log.info(f"Capital.com: {'✅ Verbunden' if connected else '❌ Getrennt'}")
    except Exception as e:
        log.warning(f"Capital.com Fehler: {e}")

    tages_snapshot()
    send_whatsapp(
        f"🤖 *Trading-Agent gestartet*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Analyse: täglich 07:00 Uhr\n"
        f"🌍 Marktanalyse: {len(maerkte.scan_liste())} Märkte\n"
        f"💹 Gehandelt: {', '.join(active_config['assets'])}\n"
        f"🎯 Signale: {'Regeln + KI-Veto' if SIGNAL_QUELLE == 'regeln' else 'KI (' + active_config['strategy'] + ')'}\n"
        f"💵 Money-Mgmt: {MODI.get(active_config['mm_modus'], {}).get('name', active_config['mm_modus'])}\n"
        f"⚡ Auto-Trade: {'AN' if AUTO_TRADE else 'AUS'}\n"
        f"🔗 Capital.com: {'✅ Verbunden' if capital.is_connected() else '❌ Getrennt'}\n"
        f"📅 Tages-Report: 20:00 Uhr\n"
        f"🔍 Ergebnis-Check: alle 4h (01:10, 05:10 … 21:10)\n"
        f"🛡️ Portfolio-Schutz: aktiv (Backend)\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🌐 {DASHBOARD_URL}"
    )
    yield
    scheduler.shutdown()


app = FastAPI(title="Trading Multi-Agent v3.4", lifespan=lifespan,
              dependencies=[Depends(pruefe_token)])


# ── Models ────────────────────────────────────────────────────────────────────
class TradeRequest(BaseModel):
    asset: str
    direction: str
    size: float = POSITION_SIZE
    stop_loss_pct: float = STOP_LOSS_PCT
    take_profit_pct: float = TAKE_PROFIT_PCT


class AnalyzeRequest(BaseModel):
    assets: list[str] = ASSETS
    strategy: str = STRATEGY
    risk_pct: float = MAX_RISK_PCT
    sl_pct: float = STOP_LOSS_PCT
    tp_pct: float = TAKE_PROFIT_PCT
    position_size: float = POSITION_SIZE
    auto_execute: bool = AUTO_TRADE


class BacktestRequest(BaseModel):
    asset: str = None
    resolution: str = "DAY"      # Wochen-Horizont -> Tageskerzen
    count: int = 500
    sl_pct: float = None
    tp_pct: float = None
    min_confluence: int = 6
    startkapital: float = 1000.0


class ConfigRequest(BaseModel):
    assets: list[str] = None
    strategy: str = None
    risk_pct: float = None
    sl_pct: float = None
    tp_pct: float = None
    size: float = None
    conf: int = None
    mode: str = None
    mm_modus: str = None


# ── Pipeline ──────────────────────────────────────────────────────────────────
async def run_analysis_pipeline(req: AnalyzeRequest):
    global latest_signals, latest_analysis, pipeline_running
    if pipeline_running:
        log.warning("Pipeline bereits aktiv")
        return
    pipeline_running = True
    try:
        ts = jetzt().strftime("%d.%m.%Y %H:%M")
        wochenende = ist_wochenende()
        log.info(f"PIPELINE START | {ts} | {req.strategy} | {req.assets} | Wochenende: {wochenende}")

        # Assets mit offenem Trade gar nicht erst analysieren (spart KI-Aufrufe)
        offen_assets = sorted({str(t.get("Asset", "")).strip() for t in get_offene_trades()})
        result = await run_pipeline(
            assets=req.assets, strategy=req.strategy,
            risk_pct=req.risk_pct, sl_pct=req.sl_pct,
            tp_pct=req.tp_pct, position_size=req.position_size,
            capital_client=capital,   # eine Sitzung statt zwei
            skip_assets=offen_assets,
            scan_assets=maerkte.scan_liste(),   # komplette Marktanalyse
        )

       # ── SL/TP festlegen — die KI entscheidet NICHT über Risk-Settings ──
        # Neu: volatilitätsabhängig je Asset statt fest für alle.
        # Ein fester 2%-Stop ist bei EUR/USD (~0.5% Tagesbewegung) rund vier
        # Tagesbewegungen weit weg, bei BTC (~3%) dagegen WENIGER als eine -
        # der Trade wird vom normalen Rauschen ausgestoppt. Genau das zeigten
        # die Daten: BTC 4/11 Gewinner mit SL-Treffer nach im Median 11
        # Stunden, EUR/USD ausschließlich Timeouts ohne je SL oder TP zu
        # erreichen.
        atr_lookup = result.get("atr_pct", {}) or {}
        sl_tp_log  = []
        for decision in result.get("decisions", []):
            a       = decision.get("asset", "")
            atr_val = atr_lookup.get(a)
            # dieselbe Rechnung wie im Backtest (handelsregeln.sl_tp_prozent)
            sl, tp, mit_atr = hr.sl_tp_prozent(atr_val, active_config["sl_pct"], active_config["tp_pct"])
            decision["stopLoss"]   = sl
            decision["takeProfit"] = tp
            decision["riskReward"] = round(tp / sl, 2) if sl > 0 else 0
            if mit_atr:
                sl_tp_log.append(f"{a}: ATR {atr_val:.2f}% → SL {sl:.2f}% / TP {tp:.2f}%")
            else:
                if VOLA_ADAPTIV:
                    sl_tp_log.append(f"{a}: kein ATR → fest {active_config['sl_pct']}%/{active_config['tp_pct']}%")
        if sl_tp_log:
            log.info("[SL/TP] " + " | ".join(sl_tp_log))
        # ─────────────────────────────────────────────────────────────────

        latest_analysis = result
        decisions       = result.get("decisions", [])
        # Stärkste Signale zuerst: sind mehr Signale da als freie Plätze
        # (Limits je Klasse/Richtung/Exposure), kommen die besten zum Zug.
        all_signals     = sorted([d for d in decisions if d.get("action") != "hold"],
                                 key=lambda d: (bool(d.get("veto")), -int(d.get("confluence") or 0),
                                                -float(d.get("confidence") or 0)))
        latest_signals  = all_signals
        tracker.save_analysis(result)

        # Demo-Trades öffnen
        trades_geoeffnet = 0
        trades_übersprungen = 0
        trades_abgelehnt = []          # (asset, grund) - vom Portfolio-Schutz blockiert
        vetos_protokolliert = []       # (asset, grund) - von der KI blockiert

        # ── Portfolio-Schutz (NEU): Drawdown, Exposure, offene Trades ─────────
        # Das war bisher NUR im Dashboard als Anzeige - das Backend hat trotzdem
        # jeden Trade geöffnet. Jetzt entscheidet demo_tracker.get_risiko_status().
        risiko = get_risiko_status()
        if not risiko["neue_trades_erlaubt"]:
            log.warning(f"🛡️ Portfolio-Schutz {risiko['stufe']}: {'; '.join(risiko['gruende'])} → keine neuen Trades")
        elif risiko["einsatz_faktor"] < 1.0:
            log.info(f"🛡️ Portfolio-Schutz {risiko['stufe']}: Einsatz × {risiko['einsatz_faktor']:g}")
        # ───────────────────────────────────────────────────────────────────────

        # ── Volatilität pro Asset aus den Tech-Reports (für volatility-Modus) ──
        # Echte Bollinger-Bandbreite aus der Pipeline (Rohindikatoren).
        vola_lookup = result.get("volatility", {}) or {}
        # ───────────────────────────────────────────────────────────────────────

        # ── Risk Guardian: greift jetzt wirklich (vorher nur kosmetisch) ──────
        risk_report = result.get("agentReports", {}).get("risk", {})
        risk_ok     = risk_report.get("approved", True)
        if not risk_ok:
            log.warning(f"🛡️ Risk Guardian NICHT freigegeben ({risk_report.get('message','')}) → keine Trades")
        # ───────────────────────────────────────────────────────────────────────

        # ── Trading-Modus durchsetzen (war bisher wirkungslos!) ──────────
        # "analyse" = nur Signale anzeigen, KEINE Demo-Trades öffnen
        # Das Dashboard speichert "analysis", ältere Configs "analyse" -
        # vorher wurde nur "analyse" erkannt, der Knopf war also wirkungslos.
        modus = active_config.get("mode", "semi")
        nur_analyse = modus in ("analyse", "analysis")
        if nur_analyse and all_signals:
            log.info(f"📊 Modus 'Nur Analyse': {len(all_signals)} Signal(e) angezeigt, keine Trades geöffnet")
        # ─────────────────────────────────────────────────────────────────

        for signal in all_signals:
            if not risk_ok:
                continue
            if nur_analyse:
                trades_übersprungen += 1
                continue
            if signal.get("confidence", 0) < active_config["conf"]:
                continue

            asset = signal.get("asset", "")

            # Bei Veto wird trotz Portfolio-Sperre protokolliert (kostet nichts,
            # und die Veto-Auswertung braucht jedes blockierte Signal)
            if not risiko["neue_trades_erlaubt"] and not signal.get("veto"):
                trades_abgelehnt.append((asset, risiko["stufe"]))
                continue

            # ── Wochenende Check ──────────────────────────────────────────
            if not asset_handelbar(asset):
                trades_übersprungen += 1
                log.info(f"⏭ {asset} übersprungen → Wochenende")
                continue
            # ─────────────────────────────────────────────────────────────

            # ── Entry-Price mit Retry ─────────────────────────────────────
            entry_price = 0
            for versuch in range(3):
                try:
                    epic       = asset_to_epic(asset)
                    if not epic:
                        continue
                    price_data = await capital.get_prices(epic)
                    # Long wird zum Ask eröffnet, Short zum Bid (vorher immer Ask:
                    # das hat jedem Short einen Spread geschenkt)
                    if hr.ist_long(signal.get("action") or signal.get("direction")):
                        entry_price = float(price_data.get("ask") or price_data.get("bid") or 0)
                    else:
                        entry_price = float(price_data.get("bid") or price_data.get("ask") or 0)
                    if entry_price > 0:
                        log.info(f"✅ Entry-Price [{asset}]: {entry_price} (Versuch {versuch+1})")
                        break
                    await asyncio.sleep(2)
                except Exception as pe:
                    log.warning(f"Entry-Price Versuch {versuch+1} [{asset}]: {pe}")
                    await asyncio.sleep(2)

            if entry_price == 0:
                # Ohne Einstiegspreis lässt sich später kein Ergebnis und kein
                # P&L berechnen -> Trade GAR NICHT öffnen statt Karteileiche anlegen.
                log.warning(f"⚠️ Kein Entry-Price für {asset} nach 3 Versuchen - Trade übersprungen")
                trades_übersprungen += 1
                continue
            # ─────────────────────────────────────────────────────────────

            # ── KI-Veto: nicht handeln, nur als Schatten-Trade mitschreiben ──
            if signal.get("veto"):
                veto_protokollieren({
                    **signal,
                    "entry_price":    entry_price,
                    "strategyUsed":   result.get("strategyUsed", req.strategy),
                    "mm_modus":       active_config["mm_modus"],
                    "mm_params":      {"risk_pct": active_config["risk_pct"]},
                    "volatility_pct": vola_lookup.get(asset, 0),
                    "sessionScore":   result.get("sessionScore", 0),
                })
                vetos_protokolliert.append((asset, signal.get("vetoGrund") or ""))
                continue
            # ─────────────────────────────────────────────────────────────

            demo_trade = signal_oeffnen({
                **signal,
                "entry_price":    entry_price,
                "strategyUsed":   result.get("strategyUsed", req.strategy),
                "mm_modus":       active_config["mm_modus"],
                "mm_params":      {"risk_pct": active_config["risk_pct"]},
                "volatility_pct": vola_lookup.get(asset, 0),
                "sessionScore":   result.get("sessionScore", 0),
            })

            # --- Sichere ID nach Trade-Erstellung / Ablehnung durch Schutz ---
            if not isinstance(demo_trade, dict):
                demo_trade = {}
            if demo_trade.get("abgelehnt"):
                trades_abgelehnt.append((asset, demo_trade["abgelehnt"]))
                continue
            trades_geoeffnet += 1
            
            trade_id = demo_trade.get("ID", "Unbekannt")
            log.info(f"Demo-Trade: {trade_id} | {asset} | Entry: {entry_price} | SL: {signal.get('stopLoss')}% | TP: {signal.get('takeProfit')}%")
            # -----------------------------------------------------------------------

        score      = result.get("sessionScore", 0)
        overview   = result.get("marketOverview", "")
        demo_stats = get_statistik()

        quelle = result.get("signalQuelle", "ki")
        msg = (
            f"📊 *TRADING ANALYSE*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🕐 {ts}\n"
            f"🎯 Score: *{score}/100*\n"
            f"🔧 {'Regeln + KI-Veto' if quelle == 'regeln' else 'Strategie: *' + req.strategy + '*'}\n"
        )
        if result.get("uebersprungen"):
            msg += f"⏭ Trade offen (keine neue Entscheidung): {', '.join(result['uebersprungen'])}\n"

        if wochenende:
            msg += f"📅 _Wochenende: nur BTC/ETH handelbar_\n"
        if trades_übersprungen > 0:
            msg += f"⏭ {trades_übersprungen} Signal(e) nicht gehandelt ({'Modus Nur Analyse' if nur_analyse else 'Wochenende'})\n"

        msg += f"💡 {overview[:600]}\n\n"
        beobachtet = [z for z in (result.get("marktuebersicht") or {}).get("zeilen", [])
                      if z.get("signal") and not z.get("handel")]
        if beobachtet:
            msg += "👀 *Signale nur beobachtet* (nicht in der Handelsliste):\n"
            for z in beobachtet[:6]:
                msg += f"  • {z['asset']} {str(z['signal']).upper()} (Confluence {z.get('confluence')})\n"
            msg += "\n"

        for s in all_signals:
            arrow = "🟢 LONG" if s["action"] == "buy" else "🔴 SHORT"
            star  = "⭐ " if s.get("confidence", 0) >= active_config["conf"] else ""
            handelbar = asset_handelbar(s.get("asset",""))
            skip = "" if handelbar else " _(Wochenende - übersprungen)_"
            # SL/TP sind jetzt je Asset verschieden -> aus dem Signal lesen
            s_sl = float(s.get("stopLoss", active_config["sl_pct"]) or active_config["sl_pct"])
            s_tp = float(s.get("takeProfit", active_config["tp_pct"]) or active_config["tp_pct"])
            s_atr = atr_lookup.get(s.get("asset", ""))
            atr_txt = f" _(ATR {s_atr:.2f}%)_" if s_atr else ""
            if s.get("veto"):
                arrow = "⛔ " + arrow
            msg  += (
                f"{arrow} *{star}{s['asset']}* | {s['confidence']}%{skip}\n"
                f"SL: {s_sl:.1f}% | TP: {s_tp:.1f}%{atr_txt}\n"
                f"_{s.get('summary', '')[:100]}_\n\n"
            )

        if not all_signals:
            msg += "⏸ Keine Signale - Markt beobachten.\n"

        if not risk_ok:
            msg += f"🛡️ _Risk Guardian: Setup nicht freigegeben – keine Trades eröffnet._\n"

        if trades_abgelehnt:
            msg += f"🛡️ *Portfolio-Schutz:* {len(trades_abgelehnt)} Trade(s) nicht eröffnet\n"
            for a, g in trades_abgelehnt[:4]:
                msg += f"  • {a}: _{str(g)[:70]}_\n"
        if risiko["stufe"] != "NORMAL":
            msg += (f"📉 DD aktuell {risiko['aktueller_drawdown']:.1f}% | offen "
                    f"{risiko['offene_exposure_pct']:.1f}% ({risiko['offen']} Trades)\n")
        if vetos_protokolliert:
            msg += f"⛔ *KI-Veto:* {len(vetos_protokolliert)} Signal(e) blockiert (werden mitverfolgt)\n"
            for a, g in vetos_protokolliert[:4]:
                msg += f"  • {a}: _{str(g)[:80]}_\n"
        msg += f"✅ Demo-Trades eröffnet: {trades_geoeffnet}\n"

        msg += (
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"💰 Demo-Kapital: *€{demo_stats['aktuelles_kapital']:.2f}*\n"
            f"📈 ROI: *{'+' if demo_stats['statistik']['roi'] >= 0 else ''}{demo_stats['statistik']['roi']:.1f}%*\n"
            f"🎯 Win Rate: *{demo_stats['statistik']['win_rate']:.1f}%*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🌐 {DASHBOARD_URL}"
        )

        send_whatsapp(msg.strip())

        if req.auto_execute:
            strong = [s for s in all_signals if s.get("confidence", 0) >= active_config["conf"] and asset_handelbar(s.get("asset",""))]
            if strong:
                await auto_execute_signals(strong, req.position_size)

    except Exception as e:
        log.error(f"Pipeline-Fehler: {e}")
        send_whatsapp(f"❌ Pipeline-Fehler: {str(e)[:200]}")
    finally:
        pipeline_running = False


async def auto_execute_signals(signals: list, size: float):
    if not capital.is_connected():
        if not await capital.connect():
            send_whatsapp("❌ Capital.com nicht verbunden!")
            return
    executed = failed = 0
    for sig in signals:
        try:
            result = await capital.create_position(
                epic=asset_to_epic(sig["asset"]),
                direction=sig["direction"].upper(),
                size=size,
                # je Asset aus dem Signal, nicht mehr pauschal aus der Config
                stop_loss_pct=float(sig.get("stopLoss") or active_config["sl_pct"]),
                take_profit_pct=float(sig.get("takeProfit") or active_config["tp_pct"]),
            )
            if result.get("dealId"):
                tracker.save_trade({**sig, "dealId": result["dealId"], "size": size, "status": "auto"})
                executed += 1
            else:
                failed += 1
        except Exception as e:
            log.error(f"Order-Fehler {sig['asset']}: {e}")
            failed += 1
    send_whatsapp(f"⚡ Auto-Trade: {executed} ausgeführt | {failed} fehlgeschlagen")


def asset_to_epic(asset: str) -> str:
    """Capital.com-Epic aus dem Markt-Katalog (maerkte.py)."""
    if not asset:
        return ""
    return maerkte.epic(asset)


# ── Endpoints ─────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def dashboard():
    html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.post("/analyze")
async def analyze(req: AnalyzeRequest = None, background_tasks: BackgroundTasks = None):
    if req is None:
        req = AnalyzeRequest()
    if pipeline_running:
        raise HTTPException(status_code=429, detail="Pipeline bereits aktiv")
    background_tasks.add_task(asyncio.run, run_analysis_pipeline(req))
    return {"status": "gestartet", "assets": req.assets, "strategy": req.strategy}

@app.post("/config/speichern")
async def config_speichern(req: ConfigRequest):
    alte_strategie = active_config["strategy"]
    if req.assets   is not None:
        active_config["assets"] = list(dict.fromkeys(maerkte.norm(a) for a in req.assets if str(a).strip()))
    if req.strategy is not None: active_config["strategy"] = req.strategy
    if req.risk_pct is not None: active_config["risk_pct"] = req.risk_pct
    if req.sl_pct   is not None: active_config["sl_pct"]   = req.sl_pct
    if req.tp_pct   is not None: active_config["tp_pct"]   = req.tp_pct
    if req.size     is not None: active_config["size"]      = req.size
    if req.conf     is not None: active_config["conf"]      = req.conf
    if req.mode     is not None: active_config["mode"]      = req.mode
    if req.mm_modus is not None and req.mm_modus in MODI:
        active_config["mm_modus"] = req.mm_modus
    log.info(f"Config gespeichert: {active_config}")
    config_speichern_datei()   # persistent -> überlebt Neustarts/Deployments
    if req.strategy and req.strategy != alte_strategie:
        send_whatsapp(
            f"⚙️ *Strategie geändert*\n"
            f"Alt: {alte_strategie}\n"
            f"Neu: *{req.strategy}*\n"
            f"Nächste Analyse: morgen 07:00 Uhr"
        )
    return {"status": "gespeichert", "config": active_config}

@app.get("/config/aktiv")
async def config_aktiv():
    return active_config

@app.get("/maerkte")
async def maerkte_liste():
    """Markt-Katalog: alle bekannten Märkte, Klasse, Richtungsregel, ob gehandelt wird."""
    return {"maerkte": maerkte.katalog_api(active_config["assets"]),
            "handel": active_config["assets"], "scan": maerkte.scan_liste(),
            "standard_handel": maerkte.STANDARD_HANDEL}


@app.get("/markt/uebersicht")
async def markt_uebersicht():
    """Komplette Marktanalyse der letzten Pipeline (alle gescannten Märkte)."""
    u = latest_analysis.get("marktuebersicht") or {}
    return {"zeit": latest_analysis.get("timestamp"), **u}


@app.get("/mm/modi")
async def mm_modi():
    """Liste aller Money-Management-Modi + aktuell gewählter."""
    return {"modi": get_modi(), "aktiv": active_config["mm_modus"]}

@app.get("/selftest")
async def selftest():
    """
    Systemcheck: prüft nach einem Deploy, ob alles gesund ist.
    Rein lesend, gibt KEINE Secrets aus - nur ob sie gesetzt sind.
    """
    checks = []

    def add(name, ok, info, warn=False):
        checks.append({"name": name, "status": "warn" if (warn and not ok) else ("ok" if ok else "fehler"), "info": info})

    # 1. Zugangsdaten gesetzt?
    add("Anthropic API-Key", bool(os.getenv("ANTHROPIC_API_KEY")),
        "gesetzt" if os.getenv("ANTHROPIC_API_KEY") else "FEHLT - Analysen funktionieren nicht")
    add("Capital.com Zugangsdaten", bool(os.getenv("CAPITAL_API_KEY")),
        "gesetzt" if os.getenv("CAPITAL_API_KEY") else "FEHLT")

    # 2. Demo oder Live?
    ist_demo = "demo" in capital.base
    add("Konto-Modus", ist_demo,
        "DEMO (Spielgeld)" if ist_demo else "⚠️ LIVE - echtes Geld! CAPITAL_DEMO=true setzen",
        warn=True)

    # 3. Verbindung
    orders_frei = os.getenv("ORDERS_ENABLED", "false").strip().lower() == "true"
    add("Order-Sperre", not orders_frei,
        "🔒 Orders gesperrt - es kann KEINE echte Order rausgehen" if not orders_frei
        else "⚠️ OFFEN - echte Orders sind möglich!", warn=True)
    try:
        if not capital.is_connected():
            await capital.connect()
        verbunden = capital.is_connected()
    except Exception as e:
        verbunden = False
        log.warning(f"Selftest Verbindung: {e}")
    add("Capital.com Verbindung", verbunden, "verbunden" if verbunden else "NICHT verbunden")

    # 4. Datenspeicher persistent?
    tracker_datei = os.path.join(DATA_DIR, "Trading_Tracker.xlsx")
    daten_da = os.path.exists(tracker_datei)
    add("Datenspeicher", daten_da,
        f"{DATA_DIR} (Datei vorhanden)" if daten_da else f"{DATA_DIR} - noch keine Datei")

    schreibbar = False
    try:
        testpfad = os.path.join(DATA_DIR, ".schreibtest")
        with open(testpfad, "w") as f:
            f.write("x")
        os.remove(testpfad)
        schreibbar = True
    except Exception as e:
        log.warning(f"Selftest Schreibtest: {e}")
    add("Schreibrechte", schreibbar, "OK" if schreibbar else "KEIN Schreibzugriff - Volume prüfen!")

    # 5. Config-Persistenz aktiv?
    cfg_da = os.path.exists(CONFIG_FILE)
    add("Config-Persistenz", cfg_da,
        "config.json vorhanden - Einstellungen überleben Neustart" if cfg_da
        else "noch nicht gespeichert - einmal Config speichern", warn=True)

    # 6. Schreibschutz
    add("Schreibschutz (API_TOKEN)", bool(API_TOKEN),
        "aktiv" if API_TOKEN else "AUS - Endpoints offen für jeden mit der URL", warn=True)

    # 7. Trade-Auswertung: läuft der Ergebnis-Check?
    try:
        offene = get_offene_trades()
        stats  = get_statistik()
        abgeschlossen = stats["statistik"]["gewonnen"] + stats["statistik"]["verloren"]
        alte = 0
        for t in offene:
            try:
                geo = datetime.fromisoformat(str(t.get("Geöffnet am", "")))
                if (jetzt() - geo).total_seconds() / 3600 > MAX_TRADE_TAGE * 24 + 4:
                    alte += 1
            except Exception:
                pass
        add("Trade-Auswertung", alte == 0,
            f"{len(offene)} offen, {abgeschlossen} abgeschlossen" +
            (f" - ⚠️ {alte} Trades älter als {MAX_TRADE_TAGE:.0f} Tage werden nicht geschlossen!" if alte else ""),
            warn=True)
        add("Demo-Kapital", True, f"€{stats['aktuelles_kapital']:.2f} | Win-Rate {stats['statistik']['win_rate']}%")
    except Exception as e:
        add("Trade-Auswertung", False, f"Fehler: {e}")

    # 8. Indikatoren + Kerzen
    try:
        epic = asset_to_epic(active_config["assets"][0])
        kerzen = await capital.get_historical_prices(epic, "HOUR_4", 60)
        ind = calculate_all_indicators(kerzen) if kerzen else {"error": "keine Kerzen"}
        ok = bool(kerzen) and "error" not in ind
        add("Marktdaten & Indikatoren", ok,
            f"{len(kerzen)} Kerzen, Signal: {ind.get('signal', '-')}" if ok else "keine Daten")
    except Exception as e:
        add("Marktdaten & Indikatoren", False, f"Fehler: {e}")

    # 8b. Portfolio-Schutz
    try:
        r = get_risiko_status()
        add("Portfolio-Schutz", r["neue_trades_erlaubt"],
            f"{r['stufe']} | DD aktuell {r['aktueller_drawdown']:.1f}% (max {r['max_drawdown']:.1f}%) "
            f"| offen {r['offene_exposure_pct']:.1f}% / {r['limits']['max_exposure_pct']:.0f}% "
            f"| {r['offen']} / {r['limits']['max_offene_trades']} Trades"
            + (f" → {'; '.join(r['gruende'])}" if r["gruende"] else ""),
            warn=True)
    except Exception as e:
        add("Portfolio-Schutz", False, f"Fehler: {e}")

    # 9. Zeitpläne
    jobs = scheduler.get_jobs()
    add("Zeitpläne", len(jobs) >= 3, f"{len(jobs)} Jobs aktiv")
    add("Max. Haltedauer", True, f"{MAX_TRADE_TAGE:.0f} Tage (Backtest kennt keine Begrenzung)")
    add("Break-even-Stop", True,
        (f"nach {BREAKEVEN_NACH_TAGEN:.0f} Tagen ab {BREAKEVEN_AB_R:g}R Gewinn → "
         f"Stop auf +{BREAKEVEN_STOP_R:g}R") if BREAKEVEN_NACH_TAGEN > 0 else "AUS")
    add("Volatilitäts-SL/TP", True,
        (f"aktiv: SL = {ATR_SL_FAKTOR:g} × Tages-ATR (Grenzen {ATR_SL_MIN_PCT:g}–{ATR_SL_MAX_PCT:g}%), "
         f"R:R {ATR_TP_FAKTOR/ATR_SL_FAKTOR:.1f}") if VOLA_ADAPTIV
        else f"AUS - fest {active_config['sl_pct']}% / {active_config['tp_pct']}%")
    add("Signalquelle", True,
        "Regeln bestimmen die Richtung, KI darf nur blockieren (Veto)" if SIGNAL_QUELLE == "regeln"
        else "KI entscheidet die Richtung (alter Ablauf)")
    add("KI-Modell", True, AGENT_MODEL)
    from config import FINANZIERUNG_AN, FINANZIERUNG_SAETZE
    add("Finanzierungskosten", True,
        ("aktiv: " + ", ".join(f"{k} {v:g}%/Tag" for k, v in list(FINANZIERUNG_SAETZE.items())[:4]))
        if FINANZIERUNG_AN else "AUS - Demo rechnet zu optimistisch", warn=True)

    fehler   = sum(1 for c in checks if c["status"] == "fehler")
    warnungen = sum(1 for c in checks if c["status"] == "warn")
    return {
        "gesamt": "fehler" if fehler else ("warnung" if warnungen else "ok"),
        "fehler": fehler, "warnungen": warnungen, "geprueft": len(checks),
        "checks": checks,
        "zeit": jetzt().strftime("%d.%m.%Y %H:%M:%S"),
    }

@app.post("/backtest/optimieren")
async def backtest_optimieren(req: BacktestRequest = None):
    """
    Probiert systematisch SL/TP-Verhältnisse und Signal-Schwellen durch und
    zeigt, welche Kombination auf diesem Asset einen echten Vorsprung hätte.
    """
    if req is None:
        req = BacktestRequest()
    asset = req.asset or (active_config["assets"][0] if active_config["assets"] else "BTC/USD")
    if not capital.is_connected():
        await capital.connect()
    epic    = asset_to_epic(asset)
    candles = await capital.get_historical_prices(epic, req.resolution, req.count)
    if not candles or len(candles) < 80:
        raise HTTPException(status_code=400, detail=f"Zu wenige Kerzen für {asset}: {len(candles) if candles else 0}")
    res = optimiere_parameter(candles, startkapital=req.startkapital,
                              mm_modus=active_config["mm_modus"],
                              asset=asset, resolution=req.resolution,
                              params={"risk_pct": active_config["risk_pct"]})
    res["asset"] = asset
    res["resolution"] = req.resolution
    return res

@app.post("/backtest")
async def backtest_starten(req: BacktestRequest = None):
    """
    Regelbasierter Backtest über historische Kerzen. Vergleicht alle 6
    Money-Management-Modi über dieselbe Trade-Sequenz (RSI/MACD/EMA/BB, ohne LLM).
    Baseline: schlägt das Live-System diese Regel-Logik nicht, bringt die KI nichts.
    """
    if req is None:
        req = BacktestRequest()

    asset = req.asset or (active_config["assets"][0] if active_config["assets"] else "BTC/USD")
    sl    = req.sl_pct if req.sl_pct is not None else active_config["sl_pct"]
    tp    = req.tp_pct if req.tp_pct is not None else active_config["tp_pct"]
    # Wie live: ATR-Stops, wenn VOLA_ADAPTIV aktiv ist - es sei denn, der
    # Aufruf gibt ausdrücklich feste SL/TP-Werte vor.
    stops = "fest" if (req.sl_pct is not None or not VOLA_ADAPTIV) else "atr"

    if not capital.is_connected():
        await capital.connect()

    epic    = asset_to_epic(asset)
    candles = await capital.get_historical_prices(epic, req.resolution, req.count)
    if not candles or len(candles) < 60:
        raise HTTPException(status_code=400, detail=f"Zu wenige Kerzen für {asset}: {len(candles) if candles else 0}")

    res = vergleiche_modi(candles, startkapital=req.startkapital, sl_pct=sl, tp_pct=tp,
                          min_confluence=req.min_confluence,
                          asset=asset, resolution=req.resolution, stops=stops,
                          params={"risk_pct": active_config["risk_pct"]})
    res["asset"]      = asset
    res["resolution"] = req.resolution

    if res.get("ergebnisse"):
        top = res["ergebnisse"][:3]
        msg = (
            f"🔬 *BACKTEST {asset}*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 {res['kerzen']} Kerzen ({req.resolution}) | {res['signal_trades']} Trades\n"
            f"🎯 Win Rate: {top[0]['win_rate']:.1f}% | {res['parameter']['stops_text']}\n"
            f"📐 Ø {res['schnitt_r'] if res['schnitt_r'] is not None else '-'} R/Trade | "
            f"Ausstiege: {', '.join(f'{k} {v}' for k, v in res['ausstiege'].items())}\n"
            f"━━━ Top Money-Management ━━━\n"
        )
        for i, r in enumerate(top, 1):
            msg += (f"{i}. *{r['mm_name']}*: {'+' if r['roi_pct'] >= 0 else ''}{r['roi_pct']:.1f}% ROI "
                    f"(vor Kosten {r.get('roi_vor_kosten', 0):+.1f}%) "
                    f"| DD {r['max_drawdown_pct']:.1f}% | PF {r['profit_factor']}\n")
        msg += f"━━━━━━━━━━━━━━━━━━━━\n🌐 {DASHBOARD_URL}"
        send_whatsapp(msg)

    return res

@app.post("/trade")
async def place_trade(req: TradeRequest):
    if not capital.is_connected():
        if not await capital.connect():
            raise HTTPException(status_code=503, detail="Capital.com nicht verbunden")
    result = await capital.create_position(
        epic=asset_to_epic(req.asset),
        direction=req.direction.upper(),
        size=req.size,
        stop_loss_pct=req.stop_loss_pct,
        take_profit_pct=req.take_profit_pct,
    )
    if result.get("dealId"):
        tracker.save_trade({"asset": req.asset, "direction": req.direction,
                            "size": req.size, "dealId": result["dealId"],
                            "status": "manual", "action": "buy" if req.direction == "long" else "sell"})
    return result

@app.get("/positions")
async def get_positions():
    if not capital.is_connected():
        await capital.connect()
    return await capital.get_positions()

@app.post("/close/{deal_id}")
async def close_position(deal_id: str):
    if not capital.is_connected():
        await capital.connect()
    result = await capital.close_position(deal_id)
    send_whatsapp(f"Position geschlossen: {deal_id}")
    return result

@app.get("/balance")
async def get_balance():
    if not capital.is_connected():
        await capital.connect()
    return await capital.get_account_info()

@app.get("/signals")
async def get_signals():
    return {
        "signals":        latest_signals,
        "count":          len(latest_signals),
        "sessionScore":   latest_analysis.get("sessionScore", 0),
        "marketOverview": latest_analysis.get("marketOverview", ""),
    }

@app.get("/history")
async def get_history():
    return tracker.get_trade_history()

@app.get("/excel-download")
async def excel_download():
    excel_path = os.path.join(DATA_DIR, "Trading_Tracker.xlsx")
    if not os.path.exists(excel_path):
        raise HTTPException(status_code=404, detail="Excel nicht gefunden")
    return FileResponse(
        excel_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"Trading_Tracker_{jetzt().strftime('%Y%m%d')}.xlsx"
    )

@app.get("/demo/statistik")
async def demo_statistik():
    return get_statistik()

@app.get("/demo/report")
async def demo_report():
    return {"report": generiere_tages_report()}

@app.post("/demo/report/senden")
async def demo_report_senden():
    tages_snapshot()
    report = generiere_tages_report()
    send_whatsapp(report)
    return {"status": "gesendet", "report": report}

async def _markt_bewertung(trade: dict) -> dict:
    """Aktueller Kurs + unrealisierter P&L eines offenen Demo-Trades."""
    asset       = str(trade.get("Asset", "")).strip()
    entry_price = float(trade.get("Entry-Price", 0) or 0)
    action      = str(trade.get("Action", "buy")).lower()
    sl_pct      = float(trade.get("SL %", STOP_LOSS_PCT) or STOP_LOSS_PCT)
    tp_pct      = float(trade.get("TP %", TAKE_PROFIT_PCT) or TAKE_PROFIT_PCT)
    einsatz     = float(trade.get("Einsatz", 0) or 0)
    if entry_price <= 0:
        raise HTTPException(status_code=400, detail="Trade hat keinen Entry-Preis")
    if not capital.is_connected():
        await capital.connect()
    price_data = await capital.get_prices(asset_to_epic(asset))
    # Schließen = Gegenseite: Long wird zum Bid verkauft, Short zum Ask gedeckt
    if action in ("buy", "long"):
        preis = price_data.get("bid") or price_data.get("ask")
    else:
        preis = price_data.get("ask") or price_data.get("bid")
    if not preis:
        raise HTTPException(status_code=503, detail=f"Kein Kurs für {asset}")
    preis = float(preis)
    pnl   = pnl_aus_preis(einsatz, entry_price, preis, action, sl_pct, tp_pct)
    return {"trade_id": trade.get("ID"), "asset": asset, "action": action.upper(),
            "entry": entry_price, "aktuell": preis, "pnl": pnl,
            "einsatz": einsatz, "be_aktiv": bool(str(trade.get("BE-Seit") or "").strip())}


@app.get("/demo/trade/{trade_id}/markt")
async def demo_trade_markt(trade_id: str):
    """Vorschau: was würde ein Schließen zum Marktpreis jetzt bringen?"""
    trade = next((t for t in get_offene_trades() if t.get("ID") == trade_id), None)
    if not trade:
        raise HTTPException(status_code=404, detail=f"Offener Trade {trade_id} nicht gefunden")
    return await _markt_bewertung(trade)


@app.post("/demo/trade/{trade_id}/schliessen")
async def demo_trade_schliessen(trade_id: str, ergebnis: str = "markt"):
    """
    ergebnis = markt     → zum aktuellen Kurs schließen (echter P&L, Default)
               gewonnen  → voller TP-Betrag
               verloren  → voller SL-Betrag
               breakeven → P&L 0
    """
    if ergebnis not in ("markt", "gewonnen", "verloren", "breakeven"):
        raise HTTPException(status_code=400, detail="ergebnis muss markt|gewonnen|verloren|breakeven sein")
    if ergebnis == "markt":
        trade = next((t for t in get_offene_trades() if t.get("ID") == trade_id), None)
        if not trade:
            raise HTTPException(status_code=404, detail=f"Offener Trade {trade_id} nicht gefunden")
        bewertung = await _markt_bewertung(trade)
        pnl = bewertung["pnl"]
        status = "gewonnen" if pnl > 0 else ("verloren" if pnl < 0 else "breakeven")
        geschlossen = trade_schliessen(trade_id, status, pnl_override=pnl)
        log.info(f"💱 {trade_id} manuell zum Marktpreis geschlossen | {bewertung['aktuell']} | P&L €{pnl:.2f}")
        send_whatsapp(
            f"💱 *Demo-Trade manuell geschlossen*\n"
            f"📊 {trade_id} | {bewertung['asset']} | {bewertung['action']}\n"
            f"📈 Entry {bewertung['entry']:.5f} → {bewertung['aktuell']:.5f}\n"
            f"💰 P&L: {'+' if pnl >= 0 else ''}€{pnl:.2f}"
        )
        return {"status": "geschlossen", "ergebnis": status, "bewertung": bewertung, "trade": geschlossen}
    trade = trade_schliessen(trade_id, ergebnis)
    return {"status": "geschlossen", "ergebnis": ergebnis, "trade": trade}

@app.post("/demo/reset")
async def demo_reset(bestaetigung: str = ""):
    """
    Archiviert den laufenden Tracker und startet bei 0.
    Verlangt ?bestaetigung=RESET, damit es nicht versehentlich passiert.
    Es wird nichts gelöscht - die alte Datei bleibt als Archiv im DATA_DIR.
    """
    if bestaetigung != "RESET":
        raise HTTPException(status_code=400,
                            detail="Bestätigung fehlt: ?bestaetigung=RESET anhängen")
    offene = get_offene_trades()
    if offene:
        raise HTTPException(
            status_code=409,
            detail=f"{len(offene)} Trades sind noch offen ({', '.join(str(t.get('ID')) for t in offene[:8])}). "
                   f"Erst schließen - sonst wird die Historie unvollständig archiviert.")
    info = tracker_zuruecksetzen()
    send_whatsapp(
        f"🗃️ *Tracker zurückgesetzt*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 {info['trades']} Trades archiviert\n"
        f"📄 {info.get('archiviert', '-')}\n"
        f"💰 €{info['kapital_vorher']:.2f} → €{info['kapital_nachher']:.2f}\n"
        f"🔄 Neuer Abschnitt startet mit ATR-Stops"
    )
    return {"status": "zurückgesetzt", **info}


@app.get("/demo/trades/offen")
async def demo_trades_offen():
    offene = get_offene_trades()
    return {"trades": offene, "anzahl": len(offene)}

@app.post("/schedule/pause")
async def pause_schedule():
    try:
        scheduler.pause_job("morgen_analyse")
        return {"status": "pausiert"}
    except Exception as e:
        log.error(f"Pause fehlgeschlagen: {e}")
        raise HTTPException(status_code=400, detail=f"Zeitplan konnte nicht pausiert werden: {e}")

@app.post("/schedule/resume")
async def resume_schedule():
    try:
        scheduler.resume_job("morgen_analyse")
        return {"status": "aktiv"}
    except Exception as e:
        log.error(f"Fortsetzen fehlgeschlagen: {e}")
        raise HTTPException(status_code=400, detail=f"Zeitplan konnte nicht fortgesetzt werden: {e}")

@app.get("/status")
async def status():
    job  = scheduler.get_job("morgen_analyse")
    demo = get_statistik()
    return {
        "status":            "running",
        "pipeline_running":  pipeline_running,
        "capital_connected": capital.is_connected(),
        "signals_count":     len(latest_signals),
        "assets":            active_config["assets"],
        "strategy":          active_config["strategy"],
        "auto_trade":        AUTO_TRADE,
        "mm_modus":          active_config["mm_modus"],
        "trading_modus":     active_config["mode"],
        "min_confidence":    active_config["conf"],
        "active_config":     active_config,
        "next_scheduled":    job.next_run_time.isoformat() if job else None,
        "demo_kapital":      demo["aktuelles_kapital"],
        "demo_roi":          demo["statistik"]["roi"],
        "demo_win_rate":     demo["statistik"]["win_rate"],
        "wochenende":        ist_wochenende(),
        "risiko":            demo.get("risiko", {}),
        "signal_quelle":     SIGNAL_QUELLE,
        "agent_model":       AGENT_MODEL,
        "signalvergleich":   demo.get("signalvergleich", {}),
        "server_zeit":       jetzt().isoformat(),
    }

@app.get("/demo/risiko")
async def demo_risiko():
    """Aktueller Portfolio-Schutz-Status (Drawdown, Exposure, Limits)."""
    return get_risiko_status()

@app.post("/connect")
async def connect_capital():
    ok = await capital.connect()
    return {"connected": ok}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=False)
