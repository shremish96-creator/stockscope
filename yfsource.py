#!/usr/bin/env python3
"""Thin Yahoo Finance client (stdlib only) for StockScope.

Handles the cookie + crumb handshake that Yahoo requires for the quote and
quoteSummary endpoints, and exposes small helpers for the endpoints we use.
"""
import http.cookiejar
import json
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
BASE = "https://query1.finance.yahoo.com"


class Yahoo:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.crumb = None
        self.lock = threading.Lock()

    # -- transport ---------------------------------------------------------
    def raw(self, url, timeout=15):
        req = urllib.request.Request(
            url, headers={"User-Agent": UA, "Accept": "*/*"})
        with self.opener.open(req, timeout=timeout) as resp:
            return resp.read()

    def ensure_crumb(self, force=False):
        with self.lock:
            if self.crumb and not force:
                return self.crumb
            try:
                self.raw("https://fc.yahoo.com", timeout=8)
            except Exception:
                pass  # 404 is expected; it sets the cookie
            self.crumb = self.raw(BASE + "/v1/test/getcrumb", timeout=10).decode().strip()
            return self.crumb

    @staticmethod
    def _qs(params):
        parts = []
        for k, v in params.items():
            if v is None:
                continue
            parts.append("%s=%s" % (k, urllib.parse.quote(str(v), safe=",^=+-.%:")))
        return "&".join(parts)

    def get(self, path, params=None, auth=False, tries=3, timeout=20):
        params = dict(params or {})
        last = None
        for attempt in range(tries):
            try:
                if auth:
                    params["crumb"] = self.ensure_crumb(force=(attempt > 0))
                url = BASE + path + "?" + self._qs(params)
                return json.loads(self.raw(url, timeout=timeout))
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(0.8 * (attempt + 1))
        raise last

    def is_ok(self):
        try:
            d = self.get("/v7/finance/quote", {"symbols": "AAPL"}, auth=True, tries=1)
            return bool((d.get("quoteResponse") or {}).get("result"))
        except Exception:
            return False


# -- endpoint wrappers -----------------------------------------------------

def quotes(y, symbols, chunk=80, workers=6):
    """v7 quote for a list of symbols. Returns {symbol: quote-dict}."""
    out = {}
    chunks = [symbols[i:i + chunk] for i in range(0, len(symbols), chunk)]

    def one(c):
        return y.get("/v7/finance/quote", {"symbols": ",".join(c)}, auth=True)

    with ThreadPoolExecutor(workers) as ex:
        for res in ex.map(one, chunks):
            try:
                for q in (res.get("quoteResponse") or {}).get("result") or []:
                    out[q.get("symbol")] = q
            except Exception:
                continue
    return out


def spark(y, symbols, rng="1y", interval="1d", chunk=20, workers=8):
    """Batch spark series. Returns {symbol: {'t': [...], 'c': [...], 'meta': {...}}}."""
    out = {}
    chunks = [symbols[i:i + chunk] for i in range(0, len(symbols), chunk)]

    def one(c):
        return y.get("/v7/finance/spark",
                     {"symbols": ",".join(c), "range": rng, "interval": interval})

    with ThreadPoolExecutor(workers) as ex:
        for res in ex.map(one, chunks):
            try:
                for item in (res.get("spark") or {}).get("result") or []:
                    resp = (item.get("response") or [{}])[0]
                    ind = (resp.get("indicators") or {}).get("quote") or [{}]
                    out[item.get("symbol")] = {
                        "t": resp.get("timestamp") or [],
                        "c": (ind[0] or {}).get("close") or [],
                        "meta": resp.get("meta") or {},
                    }
            except Exception:
                continue
    return out


def search_news(y, symbol, count=10):
    """Latest headlines from the search endpoint for one ticker."""
    try:
        d = y.get("/v1/finance/search",
                  {"q": symbol, "quotesCount": 1, "newsCount": count,
                   "enableFuzzyQuery": "false"})
    except Exception:
        return []
    items = []
    for n in d.get("news") or []:
        items.append({
            "title": n.get("title") or "",
            "publisher": n.get("publisher") or "",
            "link": n.get("link") or "",
            "ts": n.get("providerPublishTime") or 0,
            "tickers": n.get("relatedTickers") or [],
        })
    return items


def quote_summary(y, symbol):
    """Rich fundamentals for the detail panel."""
    mods = ("price,summaryDetail,defaultKeyStatistics,financialData,"
            "assetProfile,recommendationTrend,calendarEvents,fundProfile")
    d = y.get("/v10/finance/quoteSummary/%s" % urllib.parse.quote(symbol),
              {"modules": mods}, auth=True, tries=2)
    res = (d.get("quoteSummary") or {}).get("result") or []
    return res[0] if res else {}


def chart(y, symbol, rng="1y", interval="1d"):
    """OHLCV series for the chart."""
    d = y.get("/v8/finance/chart/%s" % urllib.parse.quote(symbol),
              {"range": rng, "interval": interval,
               "includePrePost": "false", "events": "div,splits"})
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        return None
    r = res[0]
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    o, h, l, c, v = (q.get("open") or [], q.get("high") or [],
                     q.get("low") or [], q.get("close") or [],
                     q.get("volume") or [])
    bars = []
    for i, t in enumerate(ts):
        try:
            oo, hh, ll, cc = o[i], h[i], l[i], c[i]
            if None in (oo, hh, ll, cc):
                continue
            bars.append({"t": int(t), "o": round(oo, 4), "h": round(hh, 4),
                         "l": round(ll, 4), "c": round(cc, 4),
                         "v": int(v[i] or 0)})
        except (IndexError, TypeError):
            continue
    return {"bars": bars, "meta": r.get("meta") or {}}
