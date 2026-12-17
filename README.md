# StockScope

**Live:** https://stockscope.shreyasmishra.io

A market board that ranks what is moving across stocks, funds, commodities and crypto, then shows the news and the industry benchmark behind every move. No login, no paywall, built as a side project to answer one question properly: *why is this thing up today?*

![StockScope](static/og.png)

## What it does

- **Four horizons, four asset classes.** Top of the day, week, month and year across 640 instruments: 503 S&P 500 stocks, 101 funds and ETFs, 21 commodity futures and 15 crypto pairs.
- **One signal per instrument.** Momentum, news tone and analyst support (stocks) or trend quality (everything else), percentile-scored inside its own asset class. The weights change by horizon: day 50/28/22, week 53/25/22, month 55/25/20, year 60/18/22.
- **The news behind the move.** Every row carries the headline tone and count; the dossier lists the actual stories with a reader that pulls the article body, plus a link to the publisher.
- **Industry benchmark analysis.** Each dossier is checked against its sector ETF (XLK, XLF, XLV ...) and the S&P 500: return spread, volatility, drawdown, 52-week position, and a one-year relative performance chart.
- **Browse by industry.** 11 GICS sectors and 128 sub-industries with live returns, breadth and the day's top mover; plus screens for mega caps, dividend payers, names at 52-week highs and names 30% off the high.
- **Search.** Type-ahead across every instrument and industry, keyboard driven (arrow keys, Enter, `⌘K`), matching by symbol prefix and name.
- **News room.** A slide-over wire with filters by asset class and an in-app reader.
- **Daily podcast, "Investment trends by StockScope".** One episode a day, written from that day's snapshot and wire, voiced as two analysts (Maya on the desk, Daniel on sectors), about three minutes. It plays in a docked player while you scroll, with a clickable transcript that seeks.

## Screens

![The board](docs/board.png)

![The daily podcast](docs/podcast.png)

## Architecture

```
collector.py  ──>  data/snapshot.json  ──>  server.py (stdlib HTTP)  ──>  static/ SPA
   Yahoo Finance (cookie + crumb, no key)        on-demand boards,         vanilla JS,
   Wikipedia (GICS sector / sub-industry)        30 s board cache          no framework
   RSS wire                                       /api/board /api/stock      lightweight-charts
                                                  /api/search /api/news
                                                  /api/podcast /podcast/*
podcast.py  ──>  data/podcast/<date>.mp3 + .json  (systemd timer, once a day)
   snapshot + wire  ->  LLM script (JSON dialogue)  ->  neural TTS per line  ->  ffmpeg
```

- **No database.** One flat `snapshot.json`, rebuilt every four minutes by a background thread; every board is computed on demand from it.
- **No API keys for market data.** Yahoo's public endpoints with a cookie and crumb handshake; sector taxonomy parsed from the S&P 500 constituents table.
- **No build step.** Plain JavaScript and one stylesheet, served by a single threaded `http.server` behind nginx.

## What is actually AI here

Being precise about it, because it matters:

| Part | How it works |
|---|---|
| Signal ranking, news tone | Rules. Percentile momentum, keyword-scored headline tone, analyst rating. No model call per view: deterministic, free, repeatable. |
| Podcast script | LLM (DeepSeek) writes a two-speaker dialogue from the day's facts, under hard rules: no invented figures, no advice, numbers spelled the way a presenter says them. |
| Podcast voice | Neural text to speech, two fixed voices, per-line synthesis, loudness-normalised to -16 LUFS. |
| Search | Substring scoring over the snapshot: symbol prefix, name words, market-cap tiebreak. No embeddings, on purpose. |

## Run it

```bash
# 1. snapshot (also needs network access to Yahoo and Wikipedia)
python3 collector.py

# 2. server
STOCKSCOPE_PORT=9181 python3 server.py

# 3. optional: one podcast episode (needs edge-tts, ffmpeg and DEEPSEEK_API_KEY)
#    on Debian/Ubuntu: apt install ffmpeg; pip install edge-tts
DEEPSEEK_API_KEY=... python3 podcast.py
```

Deployment files used on the live host are in `deploy/`: two systemd units, two timers and the nginx vhost.

## Data, limits and honesty

- Prices, fundamentals and headlines come from Yahoo Finance via public endpoints and are **delayed up to 15 minutes**.
- Signal ranking, **not investment advice**.
- The podcast's facts come from the same snapshot and wire; the script may not introduce numbers that are not in the data.
- This is a personal side project. If you want to build on it commercially, get a licensed data feed and read your local rules on financial promotion.

## Design

The interface went through a deliberate pass with [**unslop**](https://github.com/heydamir/unslop) by Damir Sokolovsky (CC BY 4.0): ink ramp, one accent, no gradients or glow, weights 400/500/600, sentence case, motion only where it explains something.

## License

**PolyForm Noncommercial License 1.0.0** for the source code and the site content. You can read it,
learn from it, fork it and run it for personal or non-commercial use. You may not use it commercially,
sell it, or ship it inside a product or hosted service without written permission. See `LICENSE`.

The daily podcast scripts and audio, the screenshots and the written copy are © 2026 Shreyas Mishra.
Third-party notices, including the Apache-2.0 licence for the vendored chart library and the CC BY
4.0 credit for the design pass, are in `CREDITS.md`.
