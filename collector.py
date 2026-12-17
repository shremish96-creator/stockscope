#!/usr/bin/env python3
"""StockScope collector: one live snapshot for stocks, funds, commodities, crypto.

For every asset it measures returns over day / week / month / year, scores
headline tone from live news, and adds a third factor: analyst support for
stocks, trend quality (position in the 52-week range + 200-day trend) for
everything else. One weighted signal per horizon, ranked per asset class.
"""
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import assets as A
import yfsource as yf

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
SNAPSHOT_FILE = DATA_DIR / "snapshot.json"
SP500_FILE = DATA_DIR / "sp500.json"

INDEXES = [
    ("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^DJI", "Dow"),
    ("^VIX", "VIX"), ("^TNX", "10Y"), ("GC=F", "Gold"),
    ("CL=F", "WTI"), ("BTC-USD", "Bitcoin"), ("EURUSD=X", "EUR/USD"),
]

TFS = ("day", "week", "month", "year")
SCOPES = ("all", "stock", "fund", "commodity", "crypto")
CLASSES = ("stock", "fund", "commodity", "crypto")
# (momentum, news tone, third factor) weights per horizon
WEIGHTS = {"day": (0.50, 0.28, 0.22), "week": (0.53, 0.25, 0.22),
           "month": (0.55, 0.25, 0.20), "year": (0.60, 0.18, 0.22)}
RET_FIELD = {"day": "r1d", "week": "r1w", "month": "r1m", "year": "r1y"}
SPARK_FIELD = {"day": "spark_1d", "week": "spark_1w", "month": "spark_1m",
               "year": "spark_1y"}
TOP_N = 15
RANK_N = 40
CANDIDATES = 18          # per class per timeframe, for news lookups
NEWS_TTL = 900           # seconds to reuse a ticker's headlines

_news_cache = {}

# ---- headline sentiment lexicon ------------------------------------------

POSITIVE = {
    "beat": 1.2, "beats": 1.2, "surge": 1.2, "surges": 1.2, "surged": 1.2,
    "soar": 1.2, "soars": 1.2, "soared": 1.2, "rally": 1.0, "rallies": 1.0,
    "jump": 1.0, "jumps": 1.0, "jumped": 1.0, "gain": 0.7, "gains": 0.7,
    "rise": 0.7, "rises": 0.7, "rose": 0.7, "upgrade": 1.2, "upgrades": 1.2,
    "upgraded": 1.2, "record": 0.9, "strong": 0.8, "strength": 0.6,
    "growth": 0.6, "profit": 0.6, "profits": 0.6, "win": 0.7, "wins": 0.7,
    "won": 0.7, "bullish": 1.2, "outperform": 1.0, "raises": 0.9,
    "raised": 0.9, "boost": 0.9, "boosts": 0.9, "upbeat": 1.0, "robust": 0.8,
    "breakthrough": 1.1, "approval": 0.7, "approved": 0.7, "top": 0.4,
    "best": 0.6, "higher": 0.6, "demand": 0.4, "momentum": 0.6,
    "optimism": 0.9, "confident": 0.7, "blowout": 1.3, "accelerate": 0.8,
    "accelerates": 0.8, "partnership": 0.5, "deal": 0.4, "expand": 0.5,
    "expands": 0.5, "expansion": 0.5, "buy": 0.5, "buying": 0.4,
    "opportunity": 0.5, "upside": 0.8, "rebound": 0.9, "rebounds": 0.9,
    "recovery": 0.8, "all-time high": 1.0, "new high": 0.9, "buyback": 0.7,
    "dividend hike": 0.9, "inflow": 0.7, "inflows": 0.7, "haven": 0.4,
    "stimulus": 0.6, "rate cut": 0.7, "lift": 0.4,
}

NEGATIVE = {
    "miss": 1.2, "misses": 1.2, "missed": 1.2, "plunge": 1.2, "plunges": 1.2,
    "plunged": 1.2, "slump": 1.0, "slumps": 1.0, "fall": 0.7, "falls": 0.7,
    "fell": 0.7, "drop": 0.8, "drops": 0.8, "dropped": 0.8, "cut": 0.9,
    "cuts": 0.9, "downgrade": 1.2, "downgrades": 1.2, "downgraded": 1.2,
    "weak": 0.9, "weakness": 0.9, "loss": 0.8, "losses": 0.8, "lawsuit": 0.9,
    "probe": 0.9, "investigation": 0.8, "investigate": 0.8, "scandal": 1.3,
    "warning": 1.0, "warns": 1.0, "halt": 1.0, "halted": 1.0, "bearish": 1.2,
    "sell-off": 1.0, "selloff": 1.0, "decline": 0.7, "declines": 0.7,
    "concern": 0.6, "concerns": 0.6, "risk": 0.3, "risks": 0.5,
    "layoff": 0.8, "layoffs": 0.8, "bankruptcy": 1.4, "fraud": 1.4,
    "recall": 0.9, "delay": 0.7, "delays": 0.7, "charged": 0.8,
    "fine": 0.6, "penalty": 0.8, "ban": 1.0, "subpoena": 0.9,
    "crash": 1.3, "tumble": 1.0, "tumbles": 1.0, "sink": 0.8, "sinks": 0.8,
    "lower": 0.6, "worst": 0.8, "fear": 0.8, "fears": 0.8,
    "uncertainty": 0.6, "sell": 0.4, "selling": 0.5, "outflow": 0.7,
    "outflows": 0.7, "hack": 1.2, "exploit": 0.9, "liquidation": 0.9,
    "class action": 0.9, "sec probe": 1.0, "restatement": 1.2,
    "recession": 1.0, "inflation": 0.4, "default": 1.0,
}

NEGATORS = {"not", "no", "never", "without", "fails", "fail"}


def score_text(text):
    """Lexicon sentiment of one headline, in roughly [-1.5, 1.5]."""
    words = re.findall(r"[a-z][a-z\-']+", (text or "").lower())
    if not words:
        return 0.0
    total = 0.0
    for i, w in enumerate(words):
        val = POSITIVE.get(w, 0.0) or -NEGATIVE.get(w, 0.0)
        if val and i and words[i - 1] in NEGATORS:
            val = -val
        total += val
    norm = total / max(1.0, math.sqrt(len(words)) / 2.2)
    return max(-1.5, min(1.5, norm))


def score_news(items, symbol, name):
    """Aggregate headline sentiment to 0-100 plus a label and count."""
    if not items:
        return {"score": 50, "label": "No coverage", "n": 0}
    name_words = [w for w in re.split(r"[^A-Za-z]+", name or "") if len(w) > 3][:2]
    picked = []
    for it in items:
        t = it.get("title") or ""
        if symbol in (it.get("tickers") or []) or symbol in t or \
                any(w.lower() in t.lower() for w in name_words):
            picked.append(it)
    pool = picked or items
    now = time.time()
    num = den = 0.0
    for it in pool:
        age_days = max(0.0, (now - (it.get("ts") or now)) / 86400.0)
        w = 0.5 ** (age_days / 3.0)
        num += score_text(it.get("title")) * w
        den += w
    raw = num / den if den else 0.0
    score = int(max(0, min(100, round(50 + 50 * math.tanh(1.15 * raw)))))
    label = "Positive" if score >= 68 else "Negative" if score <= 32 else "Neutral"
    return {"score": score, "label": label, "n": len(pool)}


# ---- universe ------------------------------------------------------------

def fetch_sp500(y):
    try:
        html = y.raw("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                     timeout=25).decode("utf-8", "ignore")
        start = html.find('id="constituents"')
        end = html.find("</table>", start)
        tbl = html[start:end]
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl, re.S)
        out = []
        for row in rows:
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
            if len(cells) < 4:
                continue
            clean = lambda s: re.sub(r"<[^>]+>", "", s).replace("&amp;", "&").replace(
                "&#39;", "'").strip()
            sym = clean(cells[0]).replace(".", "-")
            if not re.fullmatch(r"[A-Z]{1,5}(-[A-Z])?", sym):
                continue
            out.append({"symbol": sym, "name": clean(cells[1]),
                        "sector": clean(cells[2]), "sub": clean(cells[3]),
                        "cls": "stock"})
        if len(out) > 400:
            SP500_FILE.write_text(json.dumps(out))
            return out
    except Exception:
        pass
    return json.loads(SP500_FILE.read_text())


def universe(y):
    out = fetch_sp500(y)
    for s in A.FUNDS:
        out.append({"symbol": s, "name": "", "sector": "", "sub": "", "cls": "fund"})
    for s, n in A.COMMODITIES:
        out.append({"symbol": s, "name": n, "sector": "Commodities", "sub": "", "cls": "commodity"})
    for s, n in A.CRYPTO:
        out.append({"symbol": s, "name": n, "sector": "Crypto", "sub": "", "cls": "crypto"})
    seen, uniq = set(), []
    for u in out:
        if u["symbol"] not in seen:
            seen.add(u["symbol"])
            uniq.append(u)
    return uniq


# ---- math ----------------------------------------------------------------

def percentile_map(values):
    order = sorted(values.items(), key=lambda kv: kv[1])
    n = max(1, len(order))
    return {k: (i + 0.5) / n for i, (k, _) in enumerate(order)}


def _pct(a, b):
    if not a or not b:
        return None
    return (a / b - 1.0) * 100.0


def _downsample(arr, n):
    vals = [float(x) for x in arr if x is not None]
    if len(vals) <= n:
        return [round(v, 3) for v in vals]
    step = (len(vals) - 1) / (n - 1)
    return [round(vals[int(round(i * step))], 3) for i in range(n)]


def _analyst(raw):
    """'1.7 - Buy' -> (mean, 0-100 score)."""
    if not raw:
        return None, None
    m = re.match(r"\s*([0-9.]+)", str(raw))
    if not m:
        return None, None
    try:
        num = max(1.0, min(5.0, float(m.group(1))))
    except ValueError:
        return None, None
    return round(num, 2), round((5.0 - num) / 4.0 * 100.0)


def _news(y, sym):
    """Headline list for a ticker, cached for NEWS_TTL seconds."""
    now = time.time()
    hit = _news_cache.get(sym)
    if hit and now - hit[0] < NEWS_TTL:
        return hit[1]
    q = A.NEWS_QUERY.get(sym) or sym
    try:
        items = yf.search_news(y, q, 10)
    except Exception:
        items = []
    _news_cache[sym] = (now, items)
    return items


def _row(a, tf, rank, score, pmv):
    return {
        "symbol": a["symbol"], "name": a["name"], "sector": a["sector"],
        "cls": a["cls"], "price": a["price"], "chg": a[RET_FIELD[tf]],
        "r1d": a["r1d"], "r1w": a["r1w"], "r1m": a["r1m"], "r1y": a["r1y"],
        "chg_day": a["r1d"], "score": score, "rank": rank,
        "mom": round(pmv * 100), "sent": a["sent"], "sent_label": a["sent_label"],
        "news_n": a["news_n"], "analyst": a["analyst"], "third": a["third"],
        "third_kind": a["third_kind"], "mcap": a["mcap"],
        "vol_ratio": a["vol_ratio"], "spark": a[SPARK_FIELD[tf]],
        "hl": a.get("hl"), "earn": a.get("earn"),
    }


# ---- snapshot build ------------------------------------------------------

def build(progress=None):
    def note(msg):
        if progress:
            progress(msg)

    t0 = time.time()
    y = yf.Yahoo()
    note("universe")
    uni = universe(y)
    meta = {u["symbol"]: u for u in uni}
    syms = [u["symbol"] for u in uni]

    note("quotes %d" % len(syms))
    qmap = yf.quotes(y, syms)
    note("spark 1y")
    sp1y = yf.spark(y, syms, "1y", "1d")
    note("spark 1d")
    sp1d = yf.spark(y, syms, "1d", "15m")

    assets = {}
    for sym in syms:
        q = qmap.get(sym)
        if not q:
            continue
        price = q.get("regularMarketPrice")
        if not price or price <= 0:
            continue
        s1 = sp1y.get(sym) or {}
        closes = [c for c in (s1.get("c") or []) if c is not None]
        if len(closes) < 25:
            continue
        chg_day = q.get("regularMarketChangePercent")
        r1w = _pct(closes[-1], closes[-6]) if len(closes) >= 6 else None
        r1m = _pct(closes[-1], closes[-22]) if len(closes) >= 22 else None
        back = closes[-253] if len(closes) >= 253 else closes[0]
        r1y = _pct(closes[-1], back)
        if chg_day is None or r1w is None or r1m is None or r1y is None:
            continue
        cls = meta[sym]["cls"]
        hi, lo = q.get("fiftyTwoWeekHigh"), q.get("fiftyTwoWeekLow")
        ma200 = q.get("twoHundredDayAverage")
        pos = None
        if hi and lo and hi > lo:
            pos = max(0.0, min(1.0, (price - lo) / (hi - lo)))
        above = 1.0 if (ma200 and price > ma200) else 0.0
        trend = round(100 * (0.7 * (pos if pos is not None else 0.5) + 0.3 * above))
        ana_num, ana_score = _analyst(q.get("averageAnalystRating"))
        if cls == "stock" and ana_score is not None:
            third, third_kind = ana_score, "analyst"
        else:
            third, third_kind = trend, "trend"
        intraday = [c for c in ((sp1d.get(sym) or {}).get("c") or []) if c is not None]
        avg_vol = q.get("averageDailyVolume3Month") or q.get("averageDailyVolume10Day")
        assets[sym] = {
            "symbol": sym,
            "name": q.get("longName") or q.get("shortName") or meta[sym]["name"] or sym,
            "cls": cls, "sector": meta[sym].get("sector") or q.get("sector") or "",
            "sub": meta[sym].get("sub") or "",
            "price": round(float(price), 2),
            "r1d": round(float(chg_day), 2), "r1w": round(r1w, 2),
            "r1m": round(r1m, 2), "r1y": round(r1y, 2),
            "mcap": q.get("marketCap"),
            "pe": q.get("trailingPE"), "fpe": q.get("forwardPE"),
            "divy": (q.get("dividendYield") or 0) / 100.0 if q.get("dividendYield") else 0,
            "hi52": hi, "lo52": lo, "ma200": ma200,
            "vol_ratio": round(q.get("regularMarketVolume") / avg_vol, 2)
            if avg_vol and q.get("regularMarketVolume") else None,
            "analyst": ana_num, "third": third, "third_kind": third_kind,
            "earn": q.get("earningsTimestamp"),
            "spark_1d": _downsample(intraday or [q.get("regularMarketPreviousClose") or price, price], 40),
            "spark_1w": _downsample(closes[-6:], 6),
            "spark_1m": _downsample(closes[-22:], 22),
            "spark_1y": _downsample(closes, 48),
        }

    if len(assets) < 100:
        raise RuntimeError("universe too small: %d" % len(assets))

    pct = {}
    for tf in TFS:
        f = RET_FIELD[tf]
        pct[tf] = percentile_map({s: a[f] for s, a in assets.items()})

    # news candidates: strongest momentum names per class per horizon
    cand = set()
    for tf in TFS:
        f = RET_FIELD[tf]
        for cls in CLASSES:
            pool = [(s, a[f]) for s, a in assets.items() if a["cls"] == cls]
            pool.sort(key=lambda kv: kv[1], reverse=True)
            cand.update(s for s, _ in pool[:CANDIDATES])
    note("news %d" % len(cand))

    def news_one(sym):
        return sym, _news(y, sym)

    with ThreadPoolExecutor(12) as ex:
        for sym, items in ex.map(news_one, sorted(cand)):
            s = assets[sym]
            ns = score_news(items, sym, s["name"])
            s["sent"] = ns["score"]
            s["sent_label"] = ns["label"]
            s["news_n"] = ns["n"]
            top = None
            for it in items:
                t = it.get("title") or ""
                if sym in (it.get("tickers") or []) or sym in t or \
                        any(w.lower() in t.lower() for w in s["name"].split()[:1]):
                    top = it
                    break
            if not top and items:
                top = items[0]
            if top:
                s["hl"] = {"title": top["title"], "publisher": top["publisher"],
                           "ts": top["ts"], "link": top["link"]}

    for s in assets.values():
        s.setdefault("sent", 50)
        s.setdefault("sent_label", "No coverage")
        s.setdefault("news_n", 0)

    note("rank")
    for tf in TFS:
        wm, ws, wa = WEIGHTS[tf]
        f = RET_FIELD[tf]
        for cls in CLASSES:
            pool = {sym: a[f] for sym, a in assets.items() if a["cls"] == cls}
            pm = percentile_map(pool)
            scored = []
            for sym, pmv in pm.items():
                a = assets[sym]
                score = round(100.0 * (wm * pmv + ws * (a["sent"] / 100.0)
                                       + wa * (a["third"] / 100.0)))
                a.setdefault("mom", {})[tf] = round(pmv * 100)
                a.setdefault("score", {})[tf] = score
                scored.append((sym, score))
            scored.sort(key=lambda kv: (-kv[1], -assets[kv[0]][f]))
            for i, (sym, _) in enumerate(scored):
                assets[sym].setdefault("rank", {})[tf] = i + 1

    note("overview")
    iq = yf.quotes(y, [i[0] for i in INDEXES])
    overview = []
    for sym, label in INDEXES:
        q = iq.get(sym) or {}
        if not q.get("regularMarketPrice"):
            continue
        overview.append({"symbol": sym, "label": label,
                         "price": q.get("regularMarketPrice"),
                         "chg": round(q.get("regularMarketChangePercent") or 0, 2)})

    stocks = [a for a in assets.values() if a["cls"] == "stock"]
    adv = sum(1 for s in stocks if s["r1d"] > 0)
    above200 = sum(1 for s in stocks if s["ma200"] and s["price"] > s["ma200"])
    avg_chg = sum(s["r1d"] for s in stocks) / max(1, len(stocks))
    by_cls = {}
    for a in assets.values():
        by_cls[a["cls"]] = by_cls.get(a["cls"], 0) + 1
    state = (qmap.get(syms[0]) or {}).get("marketState") or "CLOSED"

    snap = {
        "built": int(time.time()),
        "build_seconds": round(time.time() - t0, 1),
        "market_state": state,
        "universe": len(assets),
        "by_class": by_cls,
        "overview": overview,
        "breadth": {
            "advancing_pct": round(100.0 * adv / max(1, len(stocks))),
            "above_200d_pct": round(100.0 * above200 / max(1, len(stocks))),
            "avg_chg": round(avg_chg, 2),
            "advancers": adv, "decliners": len(stocks) - adv,
        },
        "assets": assets,
        "weights": {tf: {"momentum": w[0], "sentiment": w[1], "third": w[2]}
                    for tf, w in WEIGHTS.items()},
    }
    SNAPSHOT_FILE.write_text(json.dumps(snap))
    return snap


if __name__ == "__main__":
    s = build(progress=lambda m: print("·", m, flush=True))
    print("built in %.1fs, %d assets %s" % (
        s["build_seconds"], s["universe"], s["by_class"]))
    assets = s["assets"]
    for tf in TFS:
        top = sorted(assets.values(), key=lambda a: -a["score"][tf])[:5]
        print("\n%s: " % tf.upper() + ", ".join(
            "%s %+.1f%% (%d)" % (a["symbol"], a[RET_FIELD[tf]], a["score"][tf]) for a in top))
    secs = {}
    for a in assets.values():
        if a["cls"] == "stock":
            secs.setdefault(a["sector"], set()).add(a["sub"])
    print("\nsectors:", len(secs), "subs:", sum(len(v) for v in secs.values()))
