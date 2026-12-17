#!/usr/bin/env python3
"""News room data: a merged market wire feed and a clean article extractor.

Feed: Yahoo Finance RSS (no key) for a handful of bellwether symbols; each feed
tags its items with an asset class so the reader can be filtered.
Article: fetch a finance.yahoo.com story and pull the headline, summary and
paragraphs out of the page for the in-app reader. Only Yahoo Finance hosts are
fetched (no open proxy).
"""
import html
import re
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=US&lang=en-US"

# symbol, asset class, short label
FEEDS = [
    ("^GSPC", "stock", "S&P 500"),
    ("^IXIC", "stock", "Nasdaq"),
    ("SPY", "fund", "ETF flows"),
    ("GC=F", "commodity", "Gold"),
    ("CL=F", "commodity", "Crude oil"),
    ("BTC-USD", "crypto", "Bitcoin"),
]

_cache = {"ts": 0.0, "items": [], "lock": threading.Lock()}
FEED_TTL = 150

_article_cache = {}
_article_lock = threading.Lock()
ARTICLE_TTL = 900
ALLOWED_HOSTS = ("finance.yahoo.com",)


def _fetch(url, timeout=15, limit=3_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def _clean(s):
    s = re.sub(r"<!--.*?-->", "", s or "", flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def _dedupe_lead(t):
    """Some AP pages repeat the dateline: 'ST PETERSBURG (AP) - ST PETERSBURG (AP) - ...'."""
    for _ in range(3):
        m = re.match(r"^(.{8,80}?)\s*\1\s*(.+)$", t, re.S)
        if not m:
            break
        t = m.group(1).rstrip() + " " + m.group(2).lstrip()
    return t


def _epoch(pub):
    try:
        return int(parsedate_to_datetime(pub).timestamp())
    except Exception:
        return 0


def parse_rss(xml, cls, label):
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        def grab(tag):
            m = re.search(r"<%s[^>]*>(.*?)</%s>" % (tag, tag), item, re.S)
            return _clean(m.group(1)) if m else ""
        title = grab("title")
        link = grab("link")
        desc = grab("description")
        pub = grab("pubDate")
        if not title or not link:
            continue
        out.append({
            "title": title, "link": link, "summary": desc,
            "ts": _epoch(pub), "classes": [cls], "feeds": [label],
        })
    return out


def _score_title(t):
    try:
        import collector
        return round(collector.score_text(t), 2)
    except Exception:
        return 0.0


def feed():
    """Merged, de-duplicated market wire, newest first. Cached."""
    now = time.time()
    with _cache["lock"]:
        if _cache["items"] and now - _cache["ts"] < FEED_TTL:
            return {"built": int(_cache["ts"]), "items": _cache["items"]}

    def one(cfg):
        sym, cls, label = cfg
        try:
            xml = _fetch(RSS % urllib.parse.quote(sym)).decode("utf-8", "ignore")
            return parse_rss(xml, cls, label)
        except Exception:
            return []

    rows = []
    with ThreadPoolExecutor(6) as ex:
        for part in ex.map(one, FEEDS):
            rows.extend(part)

    seen, merged = {}, []
    for r in sorted(rows, key=lambda x: -x["ts"]):
        key = re.sub(r"[^a-z0-9]+", " ", r["title"].lower()).strip()[:80]
        # near-duplicate wires: one title is a prefix of another within the same feed
        twin = None
        for k in seen:
            if len(k) >= 14 and (key.startswith(k) or k.startswith(key)):
                if (seen[k]["ts"] or 0) and abs((seen[k]["ts"] or 0) - (r["ts"] or 0)) < 6 * 3600:
                    twin = seen[k]
                    break
        if twin is not None and len(key) > len(re.sub(r"[^a-z0-9]+", " ", twin["title"].lower()).strip()[:80]):
            # keep the longer, more descriptive headline but the newer timestamp
            twin["title"] = r["title"]
            twin["summary"] = r["summary"] or twin["summary"]
            twin["ts"] = max(twin["ts"], r["ts"])
            continue
        if key in seen:
            m = seen[key]
            for c in r["classes"]:
                if c not in m["classes"]:
                    m["classes"].append(c)
            for f in r["feeds"]:
                if f not in m["feeds"]:
                    m["feeds"].append(f)
        else:
            r["id"] = str(abs(hash(key)) % (10 ** 10))
            r["tone"] = _score_title(r["title"] + " " + r.get("summary", ""))
            seen[key] = r
            merged.append(r)

    merged.sort(key=lambda x: -(x["ts"] or 0))
    with _cache["lock"]:
        _cache["items"] = merged
        _cache["ts"] = now
    return {"built": int(now), "items": merged}


# ---- article extraction ---------------------------------------------------

def _allowed(url):
    try:
        p = urllib.parse.urlparse(url)
        host = (p.hostname or "").lower()
        return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)
    except Exception:
        return False


def article(url):
    host = ""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        pass
    if not _allowed(url):
        return {"url": url, "unavailable": True, "reason": "external", "host": host}
    now = time.time()
    with _article_lock:
        hit = _article_cache.get(url)
        if hit and now - hit[0] < ARTICLE_TTL:
            return hit[1]
    try:
        page = _fetch(url, timeout=20).decode("utf-8", "ignore")
    except Exception:
        return {"url": url, "unavailable": True, "reason": "fetch failed", "host": host}

    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.S)
    if m:
        title = _clean(m.group(1))
        title = re.sub(r"\s*[-|]\s*Yahoo Finance.*$", "", title)
    m = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', page, re.S) or \
        re.search(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', page, re.S)
    summary = html.unescape(m.group(1)) if m else ""
    m = re.search(r'<meta[^>]+property="article:published_time"[^>]+content="([^"]*)"', page)
    published = 0
    if m:
        try:
            published = int(datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp())
        except Exception:
            published = 0

    # prefer the article body block; fall back to every paragraph on the page
    body = page
    marker = page.find('data-testid="article-body"')
    if marker > 0:
        body = page[marker:marker + 400_000]
        cut = body.find("related-content")
        if cut > 200:
            body = body[:cut]
    paras = re.findall(r"<p[^>]*>(.*?)</p>", body, re.S)
    clean_paras = []
    for p in paras:
        t = _dedupe_lead(_clean(p))
        if len(t) > 40 and t not in clean_paras:
            clean_paras.append(t)
        if len(clean_paras) >= 16:
            break
    if not clean_paras:
        return {"url": url, "unavailable": True, "reason": "no body", "host": host}

    if len(clean_paras) < 2 and summary and summary not in clean_paras[0]:
        clean_paras.insert(0, summary)

    out = {
        "url": url, "title": title, "summary": summary[:400],
        "published": published, "paragraphs": clean_paras,
        "source": "Yahoo Finance", "read_min": max(1, round(sum(len(p) for p in clean_paras) / 950)),
        "tone": round(_score_title(title + " " + summary), 2),
    }
    with _article_lock:
        _article_cache[url] = (now, out)
    return out
