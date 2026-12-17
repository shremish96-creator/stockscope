#!/usr/bin/env python3
"""Investment trends by StockScope - the daily podcast.

Reads the live snapshot and the wire, writes a two-analyst dialogue with the
writer model, voices it with two neural anchors, and leaves one MP3 per day in
data/podcast/ next to a JSON transcript.

    /root/studio/.venv/bin/python /root/stockscope/podcast.py
    ... --date 2026-12-16 --force   rebuild a day
    ... --dry                      print the facts and the script, no audio
"""

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
PDIR = os.path.join(DATA, "podcast")
SNAP = os.path.join(DATA, "snapshot.json")
ENV_FILE = os.environ.get("STOCKSCOPE_ENV", os.path.expanduser("~/.hermes/.env"))

SHOW = "Investment trends by StockScope"
TZ = "Europe/Dublin"

VOICES = {
    "A": {"name": "Maya", "voice": "en-US-AvaMultilingualNeural", "rate": "+4%", "pitch": "+0Hz"},
    "B": {"name": "Daniel", "voice": "en-US-AndrewMultilingualNeural", "rate": "+3%", "pitch": "+0Hz"},
}
PUBLISHERS = {
    "finance.yahoo.com": "Yahoo Finance", "reuters.com": "Reuters", "cnbc.com": "CNBC",
    "fool.com": "Motley Fool", "247wallst.com": "24/7 Wall St", "marketwatch.com": "MarketWatch",
    "bloomberg.com": "Bloomberg", "barron's.com": "Barron's", "investors.com": "Investor's Business Daily",
    "seekingalpha.com": "Seeking Alpha", "benzinga.com": "Benzinga", "ft.com": "Financial Times",
}

FALLBACK_VOICE = {"A": "en-US-AvaNeural", "B": "en-US-AndrewNeural"}

GAP_TURN = 0.34
GAP_SAME = 0.16

LLM_URL = "https://api.deepseek.com/v1/chat/completions"
LLM_MODEL = "deepseek-flash"

WEEKEND_NOTE = ("NOTE: markets are closed today, so these figures are the last session's close. "
                "Say 'at the last close' or 'on Friday', never 'today'.\n\n")

PREMARKET_NOTE = ("NOTE: it is pre-market in New York, before the US open. The index and stock figures "
                  "in FACTS are the previous session's close, with pre-market quotes on top. Frame this as "
                  "a pre-market briefing: say 'at the last close' or 'on Wednesday', talk about what to "
                  "watch at the open, and never say the market closed today.\n\n")

SYSTEM = """You write the daily script for "Investment trends by StockScope", a four-minute markets podcast on a stock-news site. Two people on the same desk talk like professionals: Maya (speaker A) runs the markets desk, Daniel (speaker B) covers sectors.

Return JSON only, exactly this shape:
{"title": str, "summary": [3 short bullets as strings], "lines": [{"s": "A" or "B", "t": str}, ...]}

Rules:
- A is Maya, B is Daniel. Open with Maya. They talk to each other: Daniel adds the sector detail and the counterpoint, Maya keeps the thread and lands the close. Never more than two consecutive lines from the same speaker.
- 520 to 600 words in total. Every line is one spoken sentence under 40 words.
- Write for the ear and spell out numbers the way a presenter says them: "up one point two percent", "sixty percent of the market". Never use %, $, EUR, or shorthand like Q4, Y/Y, EPS, P/E, FY; say "fourth quarter", "year over year", "earnings per share", "price to earnings".
- Round in speech: one decimal is plenty ("about four point nine percent", not "four point eight nine five"). Index levels are points, not dollars ("the S&P 500 at six thousand nine hundred and seventy four points"). Share prices, commodities and crypto are dollars. Never read out a number longer than the one you would say on air.
- Say each figure once and use each wire headline once. Do not repeat a number or a story in the recap if it was already used earlier in the episode.
- Never name a company, ticker or asset that is not in FACTS. Never state a cause, a streak, a record, a forecast, an analyst view or a company comment that is not in FACTS or in a wire headline. Explain moves only with the figures and headlines you were given.
- No stage directions, no markdown, no emoji, no "let's dive in", no "as always", no "rollercoaster".
- Never give investment advice and never say buy, sell or should. Describe what happened, why it moved, and what to watch next.
- Name a source once at most, and only a source that appears in FACTS.
- "title" is a short episode headline in sentence case, at most nine words, naming today's main thread.
- "summary" is three short on-screen bullets (what led, what lagged, one thread to watch). These are read, not spoken, so write them the way a site prints them: digits and the percent sign ("4.1%", "down 0.5%"), sentence case, under 18 words each."""


# ---------------------------------------------------------------- utils

def load_env(path=ENV_FILE):
    try:
        for line in open(path):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        raise RuntimeError("cmd failed: %s\n%s" % (" ".join(cmd[:4]), p.stderr[-800:]))
    return p.stdout


def probe_duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path])
    try:
        return float(out.strip())
    except ValueError:
        return 0.0


def pct_word(v):
    return ("up %.1f percent" % v) if v >= 0 else ("down %.1f percent" % abs(v))


# ---------------------------------------------------------------- facts

def collect_facts():
    snap = json.load(open(SNAP))
    assets = snap["assets"]
    stocks = [a for a in assets.values() if a.get("cls") == "stock"]

    def avg(rows, key="r1d"):
        v = [r.get(key) for r in rows if isinstance(r.get(key), (int, float))]
        return (sum(v) / len(v)) if v else None

    sectors = defaultdict(list)
    subs = defaultdict(list)
    for a in stocks:
        if a.get("sector"):
            sectors[a["sector"]].append(a)
        if a.get("sub") and a.get("sector"):
            subs[(a["sector"], a["sub"])].append(a)

    sec_rows = []
    for name, rows in sectors.items():
        m = avg(rows)
        if m is None or len(rows) < 5:
            continue
        sec_rows.append({"sector": name, "avg_1d": round(m, 2), "stocks": len(rows),
                         "advancing_pct": round(100 * sum(1 for r in rows if (r.get("r1d") or 0) > 0) / len(rows)),
                         "best": max(rows, key=lambda r: r.get("r1d") or -99)["symbol"],
                         "worst": min(rows, key=lambda r: r.get("r1d") or 99)["symbol"]})
    sec_rows.sort(key=lambda r: -r["avg_1d"])

    sub_rows = []
    for (sec, sub), rows in subs.items():
        m = avg(rows)
        if m is None or len(rows) < 4:
            continue
        sub_rows.append({"sector": sec, "sub": sub, "avg_1d": round(m, 2), "stocks": len(rows)})
    sub_rows.sort(key=lambda r: -r["avg_1d"])

    def pack(a, keys=("symbol", "name", "cls", "sector", "sub", "price", "r1d", "r1w", "r1m", "r1y",
                      "mcap", "pe", "sent_label", "news_n")):
        d = {k: a.get(k) for k in keys if a.get(k) is not None}
        if a.get("sector") == "Information Technology" and a.get("sub"):
            d["industry"] = a["sub"]
        if a.get("score"):
            d["score_day"] = a["score"].get("day")
        return d

    liquid = [a for a in stocks if (a.get("mcap") or 0) >= 8e9 and a.get("r1d") is not None]
    movers_up = sorted(liquid, key=lambda a: -(a["r1d"] or 0))[:6]
    movers_dn = sorted(liquid, key=lambda a: (a["r1d"] or 0))[:4]

    ranked = sorted(stocks, key=lambda a: -(a["score"]["day"] if a.get("score") else 0))[:8]
    ranked_wk = sorted(stocks, key=lambda a: -(a["score"]["week"] if a.get("score") else 0))[:5]

    # week in one line: best and worst stock by 5 day return, liquid only
    wk = sorted(liquid, key=lambda a: -(a["r1w"] or 0))[:3]

    def top_class(cls, n=3):
        rows = [a for a in assets.values() if a.get("cls") == cls and a.get("r1d") is not None]
        rows.sort(key=lambda a: -(a["r1d"] or 0))
        head = [pack(a, ("symbol", "name", "cls", "price", "r1d", "r1w", "r1m")) for a in rows[:n]]
        tail = [pack(a, ("symbol", "name", "cls", "price", "r1d", "r1w", "r1m")) for a in rows[-2:]]
        return {"leaders": head, "laggards": tail}

    # wire headlines: latest, with the symbols they name where we can tell
    try:
        import newsroom
        feed = newsroom.feed().get("items", [])
    except Exception as e:
        log("newsroom feed failed:", e)
        feed = []
    names = {a["symbol"]: (a.get("name") or "").lower() for a in stocks}
    wire = []
    seen = set()
    for it in feed[:160]:
        title = it.get("title") or ""
        key = title.lower()[:60]
        if not title or key in seen:
            continue
        seen.add(key)
        low = title.lower()
        hit = None
        for sym in (m for s in [a["symbol"] for a in movers_up] for m in [s]):
            nm = names.get(sym, "")
            root = nm.split()[0].lower() if nm else ""
            if sym.lower() in low or (len(root) > 3 and root in low):
                hit = sym
                break
        if hit is None:
            for a in stocks:
                nm = (a.get("name") or "")
                root = nm.split()[0] if nm else ""
                if root and len(root) > 3 and root.lower() in low:
                    hit = a["symbol"]
                    break
        host = urllib.parse.urlparse(it.get("link") or "").netloc.lower().replace("www.", "")
        pub = PUBLISHERS.get(host, host.split(".")[0].title() if host else "")
        wire.append({"title": title, "summary": (it.get("summary") or "")[:200],
                     "source": pub, "symbol": hit})
        if len(wire) >= 14:
            break

    facts = {
        "date": time.strftime("%A, %d %B %Y", time.localtime()),
        "day_type": time.strftime("%A", time.localtime()),
        "market_state": snap.get("market_state"),
        "indexes": snap.get("overview"),
        "breadth": snap.get("breadth"),
        "sectors": sec_rows,
        "sub_industries": {"leaders": sub_rows[:6], "laggards": sub_rows[-3:]},
        "top_movers_1d": [pack(a) for a in movers_up],
        "worst_movers_1d": [pack(a) for a in movers_dn],
        "top_by_score_day": [pack(a) for a in ranked],
        "top_by_score_week": [pack(a) for a in ranked_wk],
        "biggest_weekly_gainers": [pack(a) for a in wk],
        "funds": top_class("fund"),
        "commodities": top_class("commodity"),
        "crypto": top_class("crypto"),
        "wire": wire,
        "rules": "All returns are one-day percent unless named. No investment advice.",
    }
    return facts


# ---------------------------------------------------------------- writer

def session_note(facts):
    st = str(facts.get("market_state") or "").upper()
    if facts.get("day_type") in ("Saturday", "Sunday"):
        return WEEKEND_NOTE
    if st.startswith("PRE"):
        return PREMARKET_NOTE
    return ""


def llm_script(facts):
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY missing")
    body = {
        "model": LLM_MODEL,
        "temperature": 0.55,
        "max_tokens": 3000,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "%sTODAY: %s\n\nFACTS:\n%s\n\nWrite the episode." % (
                session_note(facts), facts["date"], json.dumps(facts, separators=(",", ":")))},
        ],
    }
    req = urllib.request.Request(
        LLM_URL, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        # some models reject response_format; retry plain
        if e.code != 400:
            raise
        body.pop("response_format", None)
        req = urllib.request.Request(
            LLM_URL, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=120) as r:
            d = json.load(r)
    txt = d["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        raise RuntimeError("writer returned no json: " + txt[:300])
    return json.loads(m.group(0))


def clean_script(raw, facts):
    lines = []
    for it in raw.get("lines") or []:
        s = str(it.get("s", "A")).upper()[:1]
        if s not in VOICES:
            s = "A"
        t = re.sub(r"\s+", " ", str(it.get("t", ""))).strip().strip('"')
        t = re.sub(r"^(MAYA|DANIEL|A|B)\s*:\s*", "", t)
        if not t:
            continue
        lines.append({"s": s, "t": t})
    if len(lines) < 6:
        raise RuntimeError("script too short (%d lines)" % len(lines))
    title = re.sub(r"\s+", " ", str(raw.get("title") or "Today's market")).strip()[:90]
    title = sentence_case(title, facts)
    summary = [re.sub(r"\s+", " ", str(x)).strip() for x in (raw.get("summary") or []) if str(x).strip()][:3]
    return title, summary, lines


def sentence_case(title, facts):
    """Models drift into Title Case; bring a headline back to sentence case."""
    words = title.split()
    if len(words) < 3:
        return title
    capped = sum(1 for w in words[1:] if w[:1].isupper())
    if capped < max(2, int(0.45 * (len(words) - 1))):
        return title
    canon = {}
    for r in facts.get("sectors") or []:
        for w in r["sector"].split():
            canon[w.lower()] = w
    for a in (facts.get("top_movers_1d") or []) + (facts.get("worst_movers_1d") or []):
        for w in (a.get("name") or "").split()[:3]:
            c = re.sub(r"[^A-Za-z0-9&.'-]", "", w)
            if c and (c[:1].isupper() or c.isupper()):
                canon.setdefault(c.lower().strip(".,"), c.strip(".,"))
    for w in ("Fed", "S&P", "Nasdaq", "Dow", "US", "AI", "VIX", "Treasury", "Bitcoin",
              "Ethereum", "Gold", "Oil", "Wall Street", "Christmas", "Thanksgiving",
              "Street", "Chipotle", "Coinbase", "Pfizer", "Nvidia", "Apple", "Microsoft",
              "Amazon", "Tesla", "Meta", "Google", "Europe", "China", "Japan"):
        canon.setdefault(w.lower(), w)
    out = [words[0]]
    for w in words[1:]:
        core = re.sub(r"[^A-Za-z0-9&]", "", w).lower()
        if core in canon:
            out.append(canon[core] + w[len(re.sub(r"[^A-Za-z0-9&]", "", w)):])
        elif w.isupper() and len(w) <= 5:
            out.append(w)
        else:
            out.append(w[:1].lower() + w[1:])
    return " ".join(out)


def fallback_script(facts):
    """Plain, factual read used only if the writer model is unreachable."""
    ov = {o["label"]: o for o in facts["indexes"]}
    sp = ov.get("S&P 500", {})
    nd = ov.get("Nasdaq", {})
    br = facts.get("breadth") or {}
    secs = facts["sectors"]
    lead, lag = (secs[0], secs[-1]) if secs else (None, None)
    top = facts["top_by_score_day"][:3]
    lines = []

    def add(s, t):
        lines.append({"s": s, "t": t})

    add("A", "This is Investment trends by StockScope for %s. I'm Maya on the markets desk, with Daniel on sectors." % facts["date"])
    add("B", "Maya, the tape had a clear direction today. The S&P 500 finished %s and the Nasdaq %s." % (
        pct_word(sp.get("chg", 0)), pct_word(nd.get("chg", 0))))
    add("A", "Breadth agreed with the headline: %d percent of the market was higher, with %d advancers against %d decliners." % (
        br.get("advancing_pct", 0), br.get("advancers", 0), br.get("decliners", 0)))
    if lead and lag:
        add("B", "At sector level it was %s leading at %s, while %s lagged at %s." % (
            lead["sector"], pct_word(lead["avg_1d"]), lag["sector"], pct_word(lag["avg_1d"])))
    for t in top:
        nm = t.get("name") or t["symbol"]
        sv = ("%s percent" % abs(t["r1d"])) if t.get("r1d") is not None else "sharply"
        add("A", "%s stood out, %s on the day, and the scorecard ranks it among the strongest moves in the market." % (nm, pct_word(t.get("r1d", 0))))
        add("B", "It sits in %s, and the wire has been busy with it, so keep it on the list." % (t.get("sub") or t.get("sector") or "the market"))
    add("A", "In the other asset classes, gold was %s, oil %s, and bitcoin %s." % (
        pct_word(ov.get("Gold", {}).get("chg", 0)), pct_word(ov.get("WTI", {}).get("chg", 0)),
        pct_word(ov.get("Bitcoin", {}).get("chg", 0))))
    add("B", "Tomorrow the thread is whether the leaders in %s keep their bid." % (lead["sector"] if lead else "the market"))
    add("A", "That's today's episode. We're back tomorrow with the close. This is Investment trends by StockScope.")
    return "Where the market moved today", ["Today's close and breadth", "Sector leaders and laggards", "What to watch next"], lines


def get_script(facts, dry=False):
    try:
        raw = llm_script(facts)
        title, summary, lines = clean_script(raw, facts)
        log("writer: locked script, %d lines, %d words" % (len(lines), sum(len(l["t"].split()) for l in lines)))
        return title, summary, lines
    except Exception as e:
        log("writer failed (%s); using the template read" % e)
        return fallback_script(facts)


# ---------------------------------------------------------------- audio

async def synth_all(lines, tmp):
    import edge_tts

    sem = asyncio.Semaphore(2)

    async def one(i, ln):
        v = VOICES[ln["s"]]
        path = os.path.join(tmp, "seg_%03d.mp3" % i)
        voices = [v["voice"], FALLBACK_VOICE[ln["s"]]]
        async with sem:
            for attempt in range(8):
                voice = voices[0] if attempt < 6 else voices[1]
                try:
                    c = edge_tts.Communicate(ln["t"], voice, rate=v["rate"], pitch=v["pitch"])
                    await c.save(path)
                    if os.path.getsize(path) > 500:
                        return path
                except Exception as e:
                    log("tts retry %d line %d: %s" % (attempt + 1, i, e))
                await asyncio.sleep(1.5 + 1.4 * attempt)
            raise RuntimeError("tts failed on line %d" % i)

    out = []
    for i, ln in enumerate(lines):
        out.append(await one(i, ln))
        await asyncio.sleep(0.12)
    return out


def silence(path, secs):
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         "anullsrc=r=24000:cl=mono", "-t", str(secs), "-c:a", "libmp3lame", "-b:a", "48k", path])
    return path


def build_audio(lines, tmp, out_path):
    segs = asyncio.run(synth_all(lines, tmp))
    durs = [probe_duration(p) for p in segs]
    sil_turn = silence(os.path.join(tmp, "sil_turn.mp3"), GAP_TURN)
    sil_same = silence(os.path.join(tmp, "sil_same.mp3"), GAP_SAME)

    # timeline: start of each line, in the final cut
    t = 0.0
    starts = []
    parts = []
    for i, (ln, seg) in enumerate(zip(lines, segs)):
        starts.append(round(t, 2))
        parts.append(seg)
        t += durs[i]
        if i + 1 < len(lines):
            nxt = lines[i + 1]["s"]
            gap = GAP_TURN if nxt != ln["s"] else GAP_SAME
            parts.append(sil_turn if nxt != ln["s"] else sil_same)
            t += gap

    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        for p in parts:
            f.write("file '%s'\n" % p.replace("'", "'\\''"))

    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "libmp3lame", "-b:a", "64k",
         "-ac", "1", "-ar", "24000", "-metadata", "title=%s" % SHOW,
         "-metadata", "artist=StockScope", out_path])
    return starts, round(t, 1)


# ---------------------------------------------------------------- episodes

def episode_dir():
    os.makedirs(PDIR, exist_ok=True)
    return PDIR


def load_index():
    p = os.path.join(PDIR, "index.json")
    try:
        return json.load(open(p))
    except Exception:
        return {"episodes": []}


def save_index(idx):
    idx["episodes"] = idx["episodes"][:30]
    tmp = os.path.join(PDIR, "index.json.tmp")
    json.dump(idx, open(tmp, "w"), separators=(",", ":"))
    os.replace(tmp, os.path.join(PDIR, "index.json"))


def make_episode(date_str, force=False, dry=False):
    ep_json = os.path.join(PDIR, date_str + ".json")
    ep_mp3 = os.path.join(PDIR, date_str + ".mp3")
    if os.path.exists(ep_json) and os.path.exists(ep_mp3) and not force:
        log("episode %s already built" % date_str)
        return json.load(open(ep_json))

    facts = collect_facts()
    title, summary, lines = get_script(facts, dry=dry)
    if dry:
        print(json.dumps({"title": title, "summary": summary, "lines": lines}, indent=1))
        return None

    tmp = tempfile.mkdtemp(prefix="sspod-")
    try:
        log("voicing %d lines with %s and %s" % (
            len(lines), VOICES["A"]["voice"], VOICES["B"]["voice"]))
        starts, dur = build_audio(lines, tmp, ep_mp3)
        dur = round(probe_duration(ep_mp3), 1)
    finally:
        subprocess.run(["rm", "-rf", tmp])

    for ln, st in zip(lines, starts):
        ln["name"] = VOICES[ln["s"]]["name"]
        ln["t0"] = st

    meta = {
        "date": date_str,
        "show": SHOW,
        "title": title,
        "summary": summary,
        "duration": dur,
        "audio": "/podcast/%s.mp3" % date_str,
        "bytes": os.path.getsize(ep_mp3),
        "voices": [VOICES["A"], VOICES["B"]],
        "hosts": [VOICES["A"]["name"], VOICES["B"]["name"]],
        "built": int(time.time()),
        "lines": lines,
        "market_state": facts.get("market_state"),
    }
    json.dump(meta, open(ep_json, "w"), separators=(",", ":"))

    idx = load_index()
    brief = {k: meta[k] for k in ("date", "show", "title", "summary", "duration", "audio", "bytes", "built", "hosts")}
    idx["episodes"] = [e for e in idx["episodes"] if e.get("date") != date_str]
    idx["episodes"].insert(0, brief)
    idx["episodes"].sort(key=lambda e: e.get("date", ""), reverse=True)
    save_index(idx)
    log("episode %s done: %s, %.1f min, %.1f MB" % (
        date_str, title, dur / 60.0, os.path.getsize(ep_mp3) / 1e6))
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    load_env()
    episode_dir()
    make_episode(a.date, force=a.force, dry=a.dry)


if __name__ == "__main__":
    main()
