#!/usr/bin/env python3
"""StockScope HTTP server: light UI + JSON API over a live snapshot.

  GET /                          the app
  GET /static/<file>             assets
  GET /api/health                liveness + snapshot age
  GET /api/board?tf=&cls=        ranked board, tf day|week|month|year,
                                 cls all|stock|fund|commodity|crypto
  GET /api/stock/<SYM>?tf=&cls=  detail dossier for one ticker
"""
import json
import math
import mimetypes
import os
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import assets as A
import collector
import newsroom
import yfsource as yf

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
SNAPSHOT_FILE = BASE_DIR / "data" / "snapshot.json"
PODCAST_DIR = BASE_DIR / "data" / "podcast"
PORT = int(os.environ.get("STOCKSCOPE_PORT", "9181"))
REFRESH_SECONDS = int(os.environ.get("STOCKSCOPE_REFRESH", "240"))

TFS = ("day", "week", "month", "year")
SCOPES = ("all", "stock", "fund", "commodity", "crypto")

_state = {"snap": None, "snap_ts": 0.0, "building": False}
_lock = threading.Lock()

RANGES = {"1d": ("1d", "5m"), "5d": ("5d", "30m"), "1m": ("1mo", "60m"),
          "6m": ("6mo", "1d"), "1y": ("1y", "1d")}

# Yahoo assetProfile.sector -> SPDR sector ETF (the industry benchmark)
YAHOO_SECTOR_ETF = {
    "Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV",
    "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Energy": "XLE",
    "Industrials": "XLI", "Basic Materials": "XLB", "Utilities": "XLU",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}
BENCH_LABEL = {
    "XLK": "Technology sector", "XLF": "Financials sector", "XLV": "Health care sector",
    "XLY": "Consumer discretionary sector", "XLP": "Consumer staples sector",
    "XLE": "Energy sector", "XLI": "Industrials sector", "XLB": "Materials sector",
    "XLU": "Utilities sector", "XLRE": "Real estate sector",
    "XLC": "Communication sector", "SPY": "S&P 500 market",
}

TF_FIELD = {"day": "r1d", "week": "r1w", "month": "r1m", "year": "r1y"}
SPARK_KEY = {"day": "spark_1d", "week": "spark_1w", "month": "spark_1m", "year": "spark_1y"}
TOP_N = 15
LOGO_URL = "https://financialmodelingprep.com/image-stock/%s.png"

SCREENS = [
    {"id": "mega", "label": "Mega caps", "hint": "market value above $200B",
     "fn": lambda a: (a.get("mcap") or 0) >= 2e11},
    {"id": "dividend", "label": "Dividend payers", "hint": "yield above 1%",
     "fn": lambda a: (a.get("divy") or 0) > 0.01},
    {"id": "nearhigh", "label": "At 52-week highs", "hint": "within 3% of the high",
     "fn": lambda a: bool(a.get("hi52")) and a["price"] >= a["hi52"] * 0.97},
    {"id": "beaten", "label": "30% off the high", "hint": "beaten down names",
     "fn": lambda a: bool(a.get("hi52")) and a["price"] <= a["hi52"] * 0.70},
]

_board_cache = {}
_board_lock = threading.Lock()

_detail_cache = {}
_detail_lock = threading.Lock()
DETAIL_TTL = 90

_bench_cache = {}
_bench_lock = threading.Lock()
BENCH_TTL = 300

_y = yf.Yahoo()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---- snapshot lifecycle ---------------------------------------------------

def load_snapshot_from_disk():
    if SNAPSHOT_FILE.exists():
        try:
            with _lock:
                _state["snap"] = json.loads(SNAPSHOT_FILE.read_text())
                _state["snap_ts"] = _state["snap"].get("built", 0)
            return True
        except Exception:
            log("snapshot read failed", traceback.format_exc(limit=2))
    return False


def refresh_loop():
    while True:
        try:
            with _lock:
                if _state["building"]:
                    time.sleep(2)
                    continue
                _state["building"] = True
            t0 = time.time()
            snap = collector.build()
            with _lock:
                _state["snap"] = snap
                _state["snap_ts"] = time.time()
                _state["building"] = False
            log("snapshot built", snap["universe"], "assets in %.1fs" % (time.time() - t0))
        except Exception:
            with _lock:
                _state["building"] = False
            log("refresh failed:", traceback.format_exc(limit=3))
        time.sleep(REFRESH_SECONDS)


def get_snap():
    with _lock:
        return _state["snap"]


# ---- helpers --------------------------------------------------------------

def _num(v):
    if isinstance(v, dict):
        return v.get("raw")
    return v


def board_ctx_for(symbol, tf, cls):
    """Rank, score and factor numbers for one asset on one horizon."""
    snap = get_snap() or {}
    a = (snap.get("assets") or {}).get(symbol)
    if not a:
        return None
    return {
        "name": a["name"], "rank": (a.get("rank") or {}).get(tf),
        "score": (a.get("score") or {}).get(tf), "mom": (a.get("mom") or {}).get(tf),
        "sent": a["sent"], "sent_label": a["sent_label"], "news_n": a["news_n"],
        "analyst": a.get("analyst") if a.get("third_kind") == "analyst" else None,
        "third": a["third"], "third_kind": a["third_kind"], "chg": a[TF_FIELD[tf]],
        "cls": a["cls"], "tf": tf,
    }


def row_of(a, tf):
    return {
        "symbol": a["symbol"], "name": a["name"], "sector": a.get("sector") or "",
        "sub": a.get("sub") or "", "cls": a["cls"], "price": a["price"],
        "chg": a[TF_FIELD[tf]], "r1d": a["r1d"], "r1w": a["r1w"],
        "r1m": a["r1m"], "r1y": a["r1y"],
        "score": (a.get("score") or {}).get(tf, 0),
        "rank": (a.get("rank") or {}).get(tf, 0),
        "mom": (a.get("mom") or {}).get(tf, 0),
        "sent": a["sent"], "sent_label": a["sent_label"], "news_n": a["news_n"],
        "analyst": a.get("analyst"), "third": a["third"], "third_kind": a["third_kind"],
        "mcap": a.get("mcap"), "vol_ratio": a.get("vol_ratio"),
        "spark": a.get(SPARK_KEY[tf], []), "hl": a.get("hl"), "earn": a.get("earn"),
    }


def build_board(tf, cls, sec, sub, screen):
    """Filter the snapshot by class, sector, sub-industry or screen, then rank."""
    snap = get_snap() or {}
    assets = snap.get("assets") or {}
    key = (tf, cls, sec, sub, screen)
    now = time.time()
    with _board_lock:
        hit = _board_cache.get(key)
        if hit and now - hit[0] < 30:
            return hit[1]
    f = TF_FIELD[tf]
    fn = next((x["fn"] for x in SCREENS if x["id"] == screen), None)
    sel = []
    for a in assets.values():
        if cls != "all" and a["cls"] != cls:
            continue
        if sec and a.get("sector") != sec:
            continue
        if sub and a.get("sub") != sub:
            continue
        if screen and (fn is None or not fn(a)):
            continue
        sel.append(a)
    sel.sort(key=lambda a: (-(a.get("score") or {}).get(tf, 0), -a[f]))
    rows = [row_of(a, tf) for a in sel[:TOP_N]]
    with _board_lock:
        _board_cache[key] = (now, rows)
    return rows


def search_assets(q, limit=8):
    """Typeahead: symbols, names and industry matches from the live snapshot."""
    snap = get_snap() or {}
    assets = snap.get("assets") or {}
    q = (q or "").strip().lower()
    if not q:
        return {"q": "", "items": [], "industries": []}
    hits = []
    for a in assets.values():
        sym = a["symbol"].lower()
        name = (a["name"] or "").lower()
        sc = 0
        if sym == q:
            sc = 100
        elif sym.startswith(q):
            sc = 70
        elif q in sym:
            sc = 40
        if name.startswith(q):
            sc += 60
        elif any(w.startswith(q) for w in name.split()):
            sc += 45
        elif q in name:
            sc += 25
        if sc:
            hits.append((sc, a))
    hits.sort(key=lambda t: (-t[0], -(t[1].get("mcap") or 0)))
    items = [{
        "symbol": a["symbol"], "name": a["name"], "cls": a["cls"],
        "sector": a.get("sector") or "", "sub": a.get("sub") or "",
        "price": a["price"], "chg": a["r1d"],
        "score": (a.get("score") or {}).get("day"),
    } for _, a in hits[:limit]]

    inds = {}
    for a in assets.values():
        if a["cls"] != "stock":
            continue
        for key in ("sector", "sub"):
            v = a.get(key) or ""
            if v and v.lower().startswith(q):
                k = (key, v)
                inds[k] = inds.get(k, 0) + 1
    industries = [{"kind": k[0], "name": k[1], "count": n}
                  for k, n in sorted(inds.items(), key=lambda kv: -kv[1])[:3]]
    return {"q": q, "items": items, "industries": industries}


def industries_summary(tf):
    """Per-sector aggregates for the cards above the board."""
    snap = get_snap() or {}
    assets = snap.get("assets") or {}
    f = TF_FIELD[tf]
    by = {}
    for a in assets.values():
        if a["cls"] != "stock":
            continue
        sec = a.get("sector") or "Other"
        d = by.setdefault(sec, {"count": 0, "sum": 0.0, "adv": 0, "subs": {}, "top": None})
        d["count"] += 1
        d["sum"] += a[f]
        d["adv"] += 1 if a[f] > 0 else 0
        sub = a.get("sub") or "Other"
        d["subs"][sub] = d["subs"].get(sub, 0) + 1
        sc = (a.get("score") or {}).get(tf, 0)
        if d["top"] is None or sc > d["top"][0]:
            d["top"] = (sc, a["symbol"], a["name"], a[f])
    out = []
    for sec, d in by.items():
        out.append({
            "sector": sec, "count": d["count"],
            "ret": round(d["sum"] / d["count"], 2),
            "adv": round(100 * d["adv"] / d["count"]),
            "subs": sorted([{"name": k, "count": v} for k, v in d["subs"].items()],
                           key=lambda x: -x["count"]),
            "top": {"symbol": d["top"][1], "name": d["top"][2],
                    "chg": round(d["top"][3], 2), "score": d["top"][0]},
            "etf": A.SECTOR_ETF.get(sec, "SPY"),
        })
    out.sort(key=lambda x: -x["ret"])
    return out


# ---- benchmark series -----------------------------------------------------

def _ret(closes, back):
    if back <= 0 or len(closes) <= back:
        return None
    a, b = closes[-1], closes[-1 - back]
    if not a or not b:
        return None
    return round((a / b - 1.0) * 100.0, 2)


def bench_data(symbol):
    """1y closes + returns for a benchmark ETF, cached."""
    now = time.time()
    with _bench_lock:
        hit = _bench_cache.get(symbol)
        if hit and now - hit[0] < BENCH_TTL:
            return hit[1]
    try:
        c = yf.chart(_y, symbol, "1y", "1d")
    except Exception:
        c = None
    out = None
    if c and c.get("bars"):
        bars = c["bars"]
        closes = [b["c"] for b in bars]
        out = {
            "symbol": symbol,
            "label": BENCH_LABEL.get(symbol, symbol),
            "r1d": _ret(closes, 1), "r1w": _ret(closes, 5),
            "r1m": _ret(closes, 21), "r1y": _ret(closes, len(closes) - 1),
            "t": [b["t"] for b in bars],
            "c": [round(b["c"], 2) for b in bars],
            "last": round(closes[-1], 2),
        }
    with _bench_lock:
        _bench_cache[symbol] = (now, out)
    return out


def _vol_and_dd(closes):
    """Annualised volatility (%) and max drawdown (%) from a daily series."""
    if len(closes) < 30:
        return None, None
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))
            if closes[i - 1]]
    if len(rets) < 20:
        return None, None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    vol = round(math.sqrt(var) * math.sqrt(252) * 100, 1)
    peak, dd = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        if peak:
            dd = min(dd, c / peak - 1)
    return vol, round(dd * 100, 1)


# ---- detail assembly ------------------------------------------------------

def build_detail(symbol, tf, cls):
    t0 = time.time()
    qs, charts, news = {}, {}, []

    def do_qs():
        return yf.quote_summary(_y, symbol)

    def do_chart(key):
        rng, iv = RANGES[key]
        return key, yf.chart(_y, symbol, rng, iv)

    def do_news():
        q = A.NEWS_QUERY.get(symbol) or symbol
        return yf.search_news(_y, q, 12)

    with ThreadPoolExecutor(8) as ex:
        f_qs = ex.submit(do_qs)
        f_charts = [ex.submit(do_chart, k) for k in RANGES]
        f_news = ex.submit(do_news)
        try:
            qs = f_qs.result()
        except Exception:
            qs = {}
        for f in f_charts:
            try:
                k, c = f.result()
                if c and c["bars"]:
                    charts[k] = c
            except Exception:
                continue
        try:
            news = f_news.result()
        except Exception:
            news = []

    price = qs.get("price") or {}
    summ = qs.get("summaryDetail") or {}
    key = qs.get("defaultKeyStatistics") or {}
    fin = qs.get("financialData") or {}
    prof = qs.get("assetProfile") or {}
    fund = qs.get("fundProfile") or {}
    cal = qs.get("calendarEvents") or {}
    trend = qs.get("recommendationTrend") or {}
    rec_trend = (trend.get("trend") or [{}])[0] if trend else {}

    quote_type = price.get("quoteType") or ""
    if not cls or cls == "all":
        cls = ("stock" if quote_type == "EQUITY" else
               "fund" if quote_type in ("ETF", "MUTUALFUND") else
               "commodity" if quote_type == "FUTURE" else
               "crypto" if quote_type == "CRYPTOCURRENCY" else "stock")

    cur = _num(price.get("regularMarketPrice")) or _num(fin.get("currentPrice"))
    prev = _num(price.get("regularMarketPreviousClose")) or _num(summ.get("previousClose"))
    tgt_mean = _num(fin.get("targetMeanPrice"))
    upside = ((tgt_mean / cur - 1) * 100) if (tgt_mean and cur) else None
    name = price.get("longName") or price.get("shortName") or symbol

    summaries = []
    name_words = [w for w in re.split(r"[^A-Za-z]+", name) if len(w) > 3][:2]
    relevant = [it for it in news
                if symbol in (it.get("tickers") or []) or symbol in (it.get("title") or "")
                or any(w.lower() in (it.get("title") or "").lower() for w in name_words)]
    if len(relevant) >= 3:
        news = relevant
    for it in news:
        t = it.get("title") or ""
        own = symbol in t or any(w.lower() in t.lower() for w in name_words)
        summaries.append({
            "title": it["title"], "publisher": it["publisher"], "link": it["link"],
            "ts": it["ts"], "s": round(collector.score_text(t), 2),
            "_own": 1 if own else 0,
        })
    summaries.sort(key=lambda x: (-x["_own"], -(x["ts"] or 0)))
    for x in summaries:
        x.pop("_own", None)
    tone = collector.score_news(news, symbol, name) if news else None

    sector = prof.get("sector") or ""
    bench_syms = []
    if cls == "stock":
        etf = YAHOO_SECTOR_ETF.get(sector)
        if etf:
            bench_syms.append(etf)
    if "SPY" not in bench_syms:
        bench_syms.append("SPY")
    with ThreadPoolExecutor(4) as ex:
        benches = [b for b in ex.map(bench_data, bench_syms) if b]

    closes_1y = [b["c"] for b in (charts.get("1y") or {}).get("bars", [])]
    vol1y, maxdd = _vol_and_dd(closes_1y)

    earn = None
    ed = (cal.get("earnings") or {}).get("earningsDate") or []
    if ed:
        earn = _num(ed[0])
    elif price.get("earningsTimestamp"):
        earn = price.get("earningsTimestamp")

    fees = (fund.get("feesExpensesInvestment") or {})
    snap = get_snap() or {}
    board_ctx = board_ctx_for(symbol, tf, cls)

    asset = ((snap.get("assets") or {}).get(symbol) or {})
    payload = {
        "symbol": symbol,
        "asof": int(time.time()),
        "fetch_ms": int((time.time() - t0) * 1000),
        "cls": cls,
        "logo": (LOGO_URL % symbol) if ("=" not in symbol and "^" not in symbol) else None,
        "profile": {
            "name": name, "sector": sector,
            "gics_sector": asset.get("sector") or "",
            "sub": asset.get("sub") or "",
            "industry": prof.get("industry") or fund.get("categoryName") or "",
            "summary": (prof.get("longBusinessSummary") or "")[:700],
            "employees": prof.get("fullTimeEmployees"),
            "website": prof.get("website") or "",
            "category": fund.get("categoryName") or "",
        },
        "price": {
            "last": cur, "prev": prev,
            "chg": _num(price.get("regularMarketChange")),
            "chg_pct": round((_num(price.get("regularMarketChangePercent")) or 0) * 100, 2),
            "state": price.get("marketState") or "",
            "currency": price.get("currency") or "USD",
            "exchange": price.get("exchangeName") or "",
            "post": _num(price.get("postMarketPrice")),
            "post_pct": round((_num(price.get("postMarketChangePercent")) or 0) * 100, 2)
            if _num(price.get("postMarketChangePercent")) is not None else None,
        },
        "stats": {
            "mcap": _num(price.get("marketCap")) or _num(summ.get("marketCap")),
            "pe": _num(summ.get("trailingPE")),
            "fpe": _num(summ.get("forwardPE")),
            "peg": _num(key.get("pegRatio")),
            "ps": _num(summ.get("priceToSalesTrailing12Months")),
            "pb": _num(key.get("priceToBook")),
            "divy": _num(summ.get("dividendYield")) or _num(summ.get("yield")),
            "beta": _num(summ.get("beta")) or _num(key.get("beta")) or _num(key.get("beta3Year")),
            "hi52": _num(summ.get("fiftyTwoWeekHigh")),
            "lo52": _num(summ.get("fiftyTwoWeekLow")),
            "ma50": _num(summ.get("fiftyDayAverage")),
            "ma200": _num(summ.get("twoHundredDayAverage")),
            "vol": _num(summ.get("volume")) or _num(price.get("regularMarketVolume")),
            "avgvol": _num(summ.get("averageVolume")),
            "roe": _num(fin.get("returnOnEquity")),
            "margin": _num(fin.get("profitMargins")),
            "rev_growth": _num(fin.get("revenueGrowth")),
            "earn_growth": _num(fin.get("earningsGrowth")),
            "de": _num(fin.get("debtToEquity")),
            "fcf": _num(fin.get("freeCashflow")),
            "expense_ratio": _num(fees.get("annualReportExpenseRatio")),
            "fund_assets": _num(key.get("totalAssets")) or _num(summ.get("totalAssets")),
            "ytd": _num(key.get("ytdReturn")) or _num(summ.get("ytdReturn")),
            "nav": _num(summ.get("navPrice")),
            "vol_1y": vol1y, "max_dd_1y": maxdd,
        },
        "analyst": {
            "key": fin.get("recommendationKey"),
            "mean": _num(fin.get("recommendationMean")),
            "n": _num(fin.get("numberOfAnalystOpinions")),
            "target_mean": tgt_mean,
            "target_high": _num(fin.get("targetHighPrice")),
            "target_low": _num(fin.get("targetLowPrice")),
            "upside": round(upside, 1) if upside is not None else None,
            "trend": {k: rec_trend.get(k) for k in
                      ("strongBuy", "buy", "hold", "sell", "strongSell")},
        },
        "charts": {k: {"bars": v["bars"], "prev": _num(v["meta"].get("chartPreviousClose")),
                       "tz": v["meta"].get("exchangeTimezoneName")}
                   for k, v in charts.items()},
        "benchmarks": benches,
        "news": summaries,
        "tone": tone,
        "earnings": earn,
        "board": board_ctx,
        "universe": snap.get("universe"),
        "weights": (snap.get("weights") or {}).get(tf),
    }
    return payload


def get_detail(symbol, tf, cls):
    symbol = symbol.upper()
    now = time.time()
    with _detail_lock:
        hit = _detail_cache.get(symbol)
        if hit and now - hit[0] < DETAIL_TTL:
            payload = dict(hit[1])
            payload["board"] = board_ctx_for(symbol, tf, cls or payload.get("cls") or "all")
            payload["weights"] = ((get_snap() or {}).get("weights") or {}).get(tf)
            return payload
    payload = build_detail(symbol, tf, cls)
    with _detail_lock:
        _detail_cache[symbol] = (now, payload)
        if len(_detail_cache) > 400:
            for k in sorted(_detail_cache, key=lambda k: _detail_cache[k][0])[:100]:
                _detail_cache.pop(k, None)
    return payload


# ---- HTTP -----------------------------------------------------------------


def podcast_payload(date=None):
    """Latest episode with its transcript, plus the short list of past episodes."""
    idx = {"episodes": []}
    try:
        idx = json.loads((PODCAST_DIR / "index.json").read_text())
    except Exception:
        pass
    eps = [e for e in idx.get("episodes", []) if (PODCAST_DIR / (e.get("date", "") + ".mp3")).exists()]
    want = date if (date and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date)) else (eps[0]["date"] if eps else None)
    latest = None
    if want and any(e.get("date") == want for e in eps):
        try:
            latest = json.loads((PODCAST_DIR / (want + ".json")).read_text())
            latest["audio"] = "/podcast/%s.mp3" % want
        except Exception:
            latest = None
    return {"latest": latest, "episodes": eps}


class Handler(BaseHTTPRequestHandler):
    server_version = "StockScope/2.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        try:
            data = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".js":
            ctype = "application/javascript"
        if path.suffix == ".svg":
            ctype = "image/svg+xml"
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or "javascript" in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        if path.suffix in (".js", ".css"):
            self.send_header("Cache-Control", "public, max-age=86400")
        elif path.suffix == ".html":
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _media(self, path):
        try:
            size = path.stat().st_size
        except OSError:
            return self.send_error(404)
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end or start >= size:
                return self.send_error(416)
            code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(length))

    def do_HEAD(self):
        path = urlparse(self.path).path
        if path.startswith("/podcast/"):
            name = path.rsplit("/", 1)[-1]
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.mp3", name):
                f = PODCAST_DIR / name
                if f.exists():
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(f.stat().st_size))
                    self.end_headers()
                    return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        tf = (qs.get("tf") or ["day"])[0]
        if tf not in TFS:
            tf = "day"
        cls = (qs.get("cls") or ["all"])[0]
        if cls not in SCOPES:
            cls = "all"

        if path == "/" or path == "/index.html":
            return self._file(STATIC_DIR / "index.html")

        if path.startswith("/static/"):
            rel = re.sub(r"^/static/", "", path)
            target = (STATIC_DIR / rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())):
                return self.send_error(403)
            return self._file(target)

        if path == "/api/health":
            snap = get_snap()
            return self._json({"ok": snap is not None,
                               "built": snap.get("built") if snap else None,
                               "age_s": round(time.time() - snap["built"]) if snap else None,
                               "universe": snap.get("universe") if snap else None,
                               "by_class": snap.get("by_class") if snap else None,
                               "market_state": snap.get("market_state") if snap else None})

        if path == "/api/board":
            snap = get_snap()
            if not snap:
                return self._json({"error": "warming up"}, 503)
            sec = (qs.get("sec") or [""])[0]
            sub = (qs.get("sub") or [""])[0]
            screen = (qs.get("screen") or [""])[0]
            return self._json({
                "built": snap["built"], "market_state": snap["market_state"],
                "universe": snap["universe"], "by_class": snap["by_class"],
                "overview": snap["overview"], "breadth": snap["breadth"],
                "tf": tf, "cls": cls, "filter": {"sec": sec, "sub": sub, "screen": screen},
                "rows": build_board(tf, cls, sec, sub, screen),
                "industries": industries_summary(tf),
                "screens": [{"id": x["id"], "label": x["label"], "hint": x["hint"]} for x in SCREENS],
                "weights": snap["weights"][tf],
            })

        if path == "/api/news":
            try:
                data = newsroom.feed()
            except Exception:
                log("news failed", traceback.format_exc(limit=3))
                return self._json({"error": "news unavailable"}, 502)
            return self._json(data)

        if path == "/api/podcast":
            try:
                return self._json(podcast_payload((qs.get("date") or [""])[0]))
            except Exception:
                log("podcast failed", traceback.format_exc(limit=3))
                return self._json({"error": "podcast unavailable"}, 502)

        if path.startswith("/podcast/"):
            name = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.mp3", name):
                return self.send_error(404)
            return self._media(PODCAST_DIR / name)

        if path == "/api/search":
            try:
                return self._json(search_assets((qs.get("q") or [""])[0]))
            except Exception:
                log("search failed", traceback.format_exc(limit=3))
                return self._json({"error": "search unavailable"}, 502)

        if path == "/api/article":
            url = (qs.get("url") or [""])[0]
            art = newsroom.article(url)
            if not art:
                return self._json({"url": url, "unavailable": True, "reason": "no article"}, 404)
            return self._json(art)

        if path.startswith("/api/stock/"):
            sym = unquote(path.split("/api/stock/")[-1].strip("/"))
            if not re.fullmatch(r"[A-Za-z0-9.\-^=]{1,12}", sym):
                return self._json({"error": "bad symbol"}, 400)
            try:
                return self._json(get_detail(sym, tf, cls))
            except Exception:
                log("detail failed", traceback.format_exc(limit=4))
                return self._json({"error": "detail unavailable"}, 502)

        self.send_error(404)


def main():
    load_snapshot_from_disk()
    with _lock:
        need_build = _state["snap"] is None or time.time() - _state["snap_ts"] > 900
    threading.Thread(target=refresh_loop, daemon=True).start()
    if need_build:
        log("no fresh snapshot on disk, waiting for first build")

    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    httpd.daemon_threads = True
    log("listening on 127.0.0.1:%d" % PORT)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
