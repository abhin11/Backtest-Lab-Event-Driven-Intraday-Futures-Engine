"""Market Intel layer: cross-asset pulse, curated headlines + sentiment, Polymarket macro odds, and local snapshot cache."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import yfinance as yf


ET_TZ = ZoneInfo("America/New_York")
DEFAULT_TIMEOUT_SECONDS = 8.0
DEFAULT_CACHE_TTL_SECONDS = 900  # 15 minutes

GAMMA_EVENTS_URL = "https://gamma-api.polymarket.com/events"
STOCKTWITS_URL = "https://api.stocktwits.com/api/2/streams/symbol/{symbol}.json"

RSS_FEEDS: list[tuple[str, str, str]] = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "Fed & Rates"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "Macro & Economy"),
    ("CNBC Markets", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839069", "Macro & Economy"),
]

PULSE_SYMBOLS: list[tuple[str, str, str]] = [
    ("ES=F", "S&P 500 Fut", "futures"),
    ("NQ=F", "Nasdaq Fut", "futures"),
    ("^VIX", "CBOE VIX", "volatility"),
    ("^TNX", "US 10Y Yield", "rates"),
    ("DX-Y.NYB", "US Dollar", "fx"),
    ("SPY", "S&P 500 ETF", "etf"),
    ("QQQ", "Nasdaq ETF", "etf"),
    ("GC=F", "Gold Fut", "commodity"),
    ("CL=F", "WTI Crude", "commodity"),
]

MACRO_SEARCH_QUERIES = [
    "Federal Reserve interest rates inflation",
    "S&P 500 Nasdaq economic outlook",
]

POSITIVE_TERMS: dict[str, float] = {
    "surge": 0.9,
    "surges": 0.9,
    "soar": 0.9,
    "soars": 0.9,
    "rally": 0.85,
    "rallies": 0.85,
    "jump": 0.7,
    "jumps": 0.7,
    "gain": 0.55,
    "gains": 0.55,
    "beat": 0.75,
    "beats": 0.75,
    "bullish": 0.9,
    "breakout": 0.75,
    "upgrade": 0.65,
    "upgraded": 0.65,
    "optimism": 0.7,
    "optimistic": 0.7,
    "rebound": 0.65,
    "rebounds": 0.65,
    "dovish": 0.8,
    "disinflation": 0.85,
    "cooling": 0.5,
    "ease": 0.55,
    "easing": 0.65,
    "boom": 0.75,
    "strong": 0.45,
    "growth": 0.45,
    "record": 0.5,
    "resilient": 0.55,
    "recovery": 0.6,
    "cut": 0.35,
    "stabilize": 0.45,
    "stabilizes": 0.45,
}

NEGATIVE_TERMS: dict[str, float] = {
    "plunge": -0.95,
    "plunges": -0.95,
    "crash": -1.0,
    "crashes": -1.0,
    "selloff": -0.9,
    "sell-off": -0.9,
    "tumble": -0.85,
    "tumbles": -0.85,
    "drop": -0.65,
    "drops": -0.65,
    "slide": -0.65,
    "slides": -0.65,
    "slump": -0.8,
    "slumps": -0.8,
    "miss": -0.7,
    "misses": -0.7,
    "bearish": -0.9,
    "downgrade": -0.7,
    "downgraded": -0.7,
    "recession": -0.95,
    "stagflation": -0.95,
    "hawkish": -0.75,
    "hike": -0.6,
    "hikes": -0.6,
    "tariff": -0.6,
    "tariffs": -0.6,
    "sanctions": -0.6,
    "war": -0.8,
    "conflict": -0.6,
    "crisis": -0.9,
    "default": -0.9,
    "fear": -0.7,
    "fears": -0.7,
    "risk": -0.35,
    "warning": -0.65,
    "warns": -0.65,
    "layoffs": -0.7,
    "contraction": -0.8,
    "weak": -0.55,
    "weaker": -0.6,
    "volatile": -0.45,
    "volatility": -0.35,
    "inflation": -0.3,
    "loss": -0.6,
    "losses": -0.6,
    "decline": -0.6,
    "declines": -0.6,
}

POSITIVE_PHRASES: dict[str, float] = {
    "rate cut": 0.85,
    "rate cuts": 0.85,
    "soft landing": 0.85,
    "cooling inflation": 0.9,
    "inflation cools": 0.9,
    "record high": 0.8,
    "all-time high": 0.85,
    "beats expectations": 0.85,
    "better than expected": 0.8,
}

NEGATIVE_PHRASES: dict[str, float] = {
    "rate hike": -0.85,
    "rate hikes": -0.85,
    "hot inflation": -0.9,
    "sticky inflation": -0.85,
    "inflation rises": -0.8,
    "trade war": -0.85,
    "misses expectations": -0.85,
    "worse than expected": -0.85,
    "yields spike": -0.75,
    "government shutdown": -0.75,
}

NEGATIONS = {"not", "no", "never", "avoids", "avoid", "without", "less", "unlikely"}

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Fed & Rates", ("fed", "fomc", "powell", "federal reserve", "rate cut", "rate hike", "treasury", "yield", "bond", "cpi", "pce", "inflation")),
    ("Macro & Economy", ("gdp", "jobs", "payroll", "nfp", "unemployment", "jobless", "retail sales", "ism", "pmi", "economy", "recession")),
    ("Geopolitics & Energy", ("tariff", "sanction", "oil", "crude", "opec", "gold", "china", "europe", "war", "middle east", "trade")),
    ("Indices & Tech", ("s&p", "nasdaq", "dow", "spy", "qqq", "futures", "nvda", "apple", "microsoft", "tech", "earnings", "ai")),
]

MACRO_POLYMARKET_KEYWORDS = (
    "fed", "fomc", "rate", "interest", "cpi", "inflation", "recession", "gdp",
    "tariff", "s&p", "nasdaq", "treasury", "jobs", "unemployment", "economy", "shutdown",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    stripped = re.sub(r"<[^>]+>", " ", html.unescape(value))
    return re.sub(r"\s+", " ", stripped).strip()


def classify_sentiment_label(score: float) -> str:
    if score >= 0.15:
        return "Bullish"
    if score <= -0.15:
        return "Bearish"
    return "Neutral"


def score_headline(title: str, summary: str = "") -> tuple[float, str]:
    """Score headline sentiment deterministically in [-1.0, 1.0]."""
    text = f"{title} {summary}".lower()
    total = 0.0
    hits = 0

    for phrase, weight in POSITIVE_PHRASES.items():
        if phrase in text:
            total += weight
            hits += 1
    for phrase, weight in NEGATIVE_PHRASES.items():
        if phrase in text:
            total += weight
            hits += 1

    tokens = re.findall(r"[a-z]+(?:-[a-z]+)?", text)
    for idx, token in enumerate(tokens):
        weight = POSITIVE_TERMS.get(token)
        if weight is None:
            weight = NEGATIVE_TERMS.get(token)
        if weight is None:
            continue
        if idx > 0 and tokens[idx - 1] in NEGATIONS:
            weight = -weight * 0.7
        # Weight headline words slightly more than summary occurrences.
        total += weight
        hits += 1

    if hits == 0:
        return 0.0, "Neutral"
    score = max(-1.0, min(1.0, total / max(1.5, hits ** 0.65)))
    score = round(score, 3)
    return score, classify_sentiment_label(score)


def classify_category(title: str, summary: str = "", fallback: str = "Market") -> str:
    text = f"{title} {summary}".lower()
    for category, keywords in CATEGORY_RULES:
        if any(kw in text for kw in keywords):
            return category
    return fallback


def _vix_regime(vix: float | None) -> str:
    if vix is None:
        return "Unknown"
    if vix < 15:
        return "Low Vol (<15)"
    if vix < 22:
        return "Normal Vol (15-22)"
    if vix < 30:
        return "Elevated (22-30)"
    return "High Stress (>=30)"


def _parse_timestamp(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except (ValueError, OSError):
            return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _extract_yahoo_article(article: dict[str, Any], tag: str) -> dict[str, Any] | None:
    content = article.get("content")
    if isinstance(content, dict):
        title = _clean_text(content.get("title"))
        if not title:
            return None
        url_obj = content.get("canonicalUrl") or content.get("clickThroughUrl") or {}
        pub = _parse_timestamp(content.get("pubDate"))
        publisher = ((content.get("provider") or {}).get("displayName")) or "Yahoo Finance"
        summary = _clean_text(content.get("summary"))
        link = url_obj.get("url") or ""
    else:
        title = _clean_text(article.get("title"))
        if not title:
            return None
        pub = _parse_timestamp(article.get("providerPublishTime"))
        publisher = article.get("publisher") or "Yahoo Finance"
        summary = _clean_text(article.get("summary"))
        link = article.get("link") or ""

    score, label = score_headline(title, summary)
    category = classify_category(title, summary, fallback="Indices & Tech")
    return {
        "title": title,
        "summary": summary[:260],
        "source": str(publisher),
        "link": str(link),
        "published_utc": pub.isoformat() if pub else None,
        "published_et": pub.astimezone(ET_TZ).strftime("%b %d, %H:%M ET") if pub else "Recent",
        "category": category,
        "tag": tag,
        "sentiment": score,
        "sentiment_label": label,
    }


def fetch_cross_asset_pulse() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch cross-asset futures, VIX, yields, dollar, and benchmark ETFs via yfinance."""
    symbols = [sym for sym, _, _ in PULSE_SYMBOLS]
    try:
        frame = yf.download(
            tickers=symbols,
            period="5d",
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=False,
        )
    except Exception as exc:
        return [], {"name": "Cross-Asset Pulse", "status": "unavailable", "count": 0, "detail": str(exc)}

    if frame is None or frame.empty:
        return [], {"name": "Cross-Asset Pulse", "status": "unavailable", "count": 0, "detail": "No quote data returned"}

    items: list[dict[str, Any]] = []
    is_multi = isinstance(frame.columns, pd.MultiIndex)
    for symbol, label, group in PULSE_SYMBOLS:
        try:
            sub = frame[symbol] if is_multi else frame
            closes = pd.to_numeric(sub["Close"], errors="coerce").dropna()
            if closes.empty:
                continue
            last = float(closes.iloc[-1])
            prev = float(closes.iloc[-2]) if len(closes) >= 2 else last
            change = last - prev
            change_pct = (change / prev * 100.0) if prev else 0.0
            items.append({
                "symbol": symbol,
                "label": label,
                "group": group,
                "price": round(last, 2),
                "prev_close": round(prev, 2),
                "change": round(change, 2),
                "change_pct": round(change_pct, 2),
            })
        except Exception:
            continue

    status = "ok" if len(items) >= 4 else ("partial" if items else "unavailable")
    return items, {
        "name": "Cross-Asset Pulse",
        "status": status,
        "count": len(items),
        "detail": f"{len(items)}/{len(PULSE_SYMBOLS)} symbols",
    }


def _parse_rss_xml(xml_text: str, source_name: str, default_category: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    entries = root.findall(".//item")
    is_atom = False
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        is_atom = True

    parsed: list[dict[str, Any]] = []
    for entry in entries[:20]:
        if is_atom:
            title_el = entry.find("{http://www.w3.org/2005/Atom}title")
            link_el = entry.find("{http://www.w3.org/2005/Atom}link")
            sum_el = entry.find("{http://www.w3.org/2005/Atom}summary")
            date_el = entry.find("{http://www.w3.org/2005/Atom}updated") or entry.find("{http://www.w3.org/2005/Atom}published")
            link = link_el.attrib.get("href", "") if link_el is not None else ""
        else:
            title_el = entry.find("title")
            link_el = entry.find("link")
            sum_el = entry.find("description")
            date_el = entry.find("pubDate")
            link = (link_el.text or "").strip() if link_el is not None else ""

        title = _clean_text(title_el.text if title_el is not None else "")
        if not title:
            continue
        summary = _clean_text(sum_el.text if sum_el is not None else "")
        pub = _parse_timestamp(date_el.text if date_el is not None else None)
        score, label = score_headline(title, summary)
        category = classify_category(title, summary, fallback=default_category)
        parsed.append({
            "title": title,
            "summary": summary[:260],
            "source": source_name,
            "link": link,
            "published_utc": pub.isoformat() if pub else None,
            "published_et": pub.astimezone(ET_TZ).strftime("%b %d, %H:%M ET") if pub else "Recent",
            "category": category,
            "tag": source_name,
            "sentiment": score,
            "sentiment_label": label,
        })
    return parsed


def fetch_news_headlines(client: httpx.Client | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect deduplicated market headlines from yfinance symbols, macro search, and RSS feeds."""
    collected: list[dict[str, Any]] = []
    source_statuses: list[dict[str, Any]] = []

    # 1. Yahoo Finance ticker + macro topic search
    yf_count = 0
    yf_errors: list[str] = []
    for sym in ("SPY", "QQQ", "ES=F", "NQ=F"):
        try:
            raw_news = yf.Ticker(sym).news or []
            for art in raw_news[:12]:
                item = _extract_yahoo_article(art, sym)
                if item:
                    collected.append(item)
                    yf_count += 1
        except Exception as exc:
            yf_errors.append(f"{sym}: {exc}")

    for query in MACRO_SEARCH_QUERIES:
        try:
            search = yf.Search(query, news_count=10)
            for art in (getattr(search, "news", None) or []):
                item = _extract_yahoo_article(art, "Macro Search")
                if item:
                    collected.append(item)
                    yf_count += 1
        except Exception as exc:
            yf_errors.append(f"search: {exc}")

    source_statuses.append({
        "name": "Yahoo News & Search",
        "status": "ok" if yf_count > 0 else "unavailable",
        "count": yf_count,
        "detail": "; ".join(yf_errors[:2]) if yf_count == 0 and yf_errors else f"{yf_count} raw items",
    })

    # 2. Public RSS feeds
    own_client = client is None
    http = client or httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, follow_redirects=True, headers={"User-Agent": "BacktestLab/1.0"})
    rss_total = 0
    rss_failures = 0
    try:
        for name, url, default_cat in RSS_FEEDS:
            try:
                resp = http.get(url)
                resp.raise_for_status()
                items = _parse_rss_xml(resp.text, name, default_cat)
                collected.extend(items)
                rss_total += len(items)
            except Exception:
                rss_failures += 1
    finally:
        if own_client:
            http.close()

    rss_status = "ok" if rss_total > 0 and rss_failures == 0 else ("partial" if rss_total > 0 else "unavailable")
    source_statuses.append({
        "name": "Macro RSS Feeds",
        "status": rss_status,
        "count": rss_total,
        "detail": f"{len(RSS_FEEDS) - rss_failures}/{len(RSS_FEEDS)} feeds active",
    })

    # Deduplicate by normalized title or link
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in collected:
        norm_title = re.sub(r"[^a-z0-9]+", " ", item["title"].lower()).strip()
        link = (item.get("link") or "").split("?")[0].strip().lower()
        if not norm_title or norm_title in seen_titles:
            continue
        if link and link in seen_links:
            continue
        seen_titles.add(norm_title)
        if link:
            seen_links.add(link)
        unique.append(item)

    unique.sort(key=lambda row: row.get("published_utc") or "", reverse=True)
    return unique[:60], source_statuses


def _parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except ValueError:
            return []
    return []


def fetch_polymarket_odds(client: httpx.Client | None = None, limit: int = 8) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch forward-looking macro event odds from Polymarket's keyless Gamma API."""
    own_client = client is None
    http = client or httpx.Client(timeout=DEFAULT_TIMEOUT_SECONDS, headers={"User-Agent": "BacktestLab/1.0"})
    try:
        resp = http.get(
            GAMMA_EVENTS_URL,
            params={"active": "true", "closed": "false", "order": "volume24hr", "ascending": "false", "limit": 80},
        )
        resp.raise_for_status()
        events = resp.json()
    except Exception as exc:
        return [], {"name": "Polymarket Odds", "status": "unavailable", "count": 0, "detail": str(exc)}
    finally:
        if own_client:
            http.close()

    if not isinstance(events, list):
        return [], {"name": "Polymarket Odds", "status": "unavailable", "count": 0, "detail": "Unexpected response"}

    results: list[dict[str, Any]] = []
    for ev in events:
        title = str(ev.get("title") or "").strip()
        desc = str(ev.get("description") or "").strip()
        haystack = f"{title} {desc}".lower()
        if not title or not any(kw in haystack for kw in MACRO_POLYMARKET_KEYWORDS):
            continue
        markets = [m for m in (ev.get("markets") or []) if not m.get("closed")]
        if not markets:
            continue
        # Pick highest-volume active submarket inside the event
        best_market = max(markets, key=lambda m: float(m.get("volumeNum") or m.get("volume") or 0))
        outcomes = _parse_json_list(best_market.get("outcomes"))
        prices = _parse_json_list(best_market.get("outcomePrices"))
        if not outcomes or not prices or len(outcomes) != len(prices):
            continue
        pairs: list[tuple[str, float]] = []
        for out_name, raw_price in zip(outcomes, prices):
            try:
                pairs.append((str(out_name), float(raw_price)))
            except (TypeError, ValueError):
                continue
        if not pairs:
            continue

        # Show "Yes" probability when binary Yes/No, else top outcome
        yes_pair = next((p for p in pairs if p[0].strip().lower() == "yes"), None)
        lead_outcome, lead_prob = yes_pair if yes_pair else max(pairs, key=lambda p: p[1])
        vol = float(ev.get("volume") or best_market.get("volumeNum") or 0)
        one_week_chg = best_market.get("oneWeekPriceChange")
        slug = ev.get("slug") or ""

        results.append({
            "title": best_market.get("question") or title,
            "event_title": title,
            "outcome": lead_outcome,
            "probability": round(lead_prob * 100.0, 1),
            "volume_usd": round(vol, 0),
            "one_week_change_pct": round(float(one_week_chg) * 100.0, 1) if one_week_chg is not None else None,
            "end_date": str(ev.get("endDate") or best_market.get("endDate") or "")[:10],
            "url": f"https://polymarket.com/event/{slug}" if slug else f"https://polymarket.com/markets?_q={quote_plus(title)}",
        })

    results.sort(key=lambda row: row["volume_usd"], reverse=True)
    trimmed = results[:limit]
    return trimmed, {
        "name": "Polymarket Odds",
        "status": "ok" if trimmed else "partial",
        "count": len(trimmed),
        "detail": f"{len(trimmed)} macro contracts",
    }


def fetch_stocktwits_sentiment(
    client: httpx.Client | None = None,
    symbols: tuple[str, ...] = ("SPY", "QQQ"),
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch user-tagged Bullish/Bearish social crowd sentiment from StockTwits (optional enrichment)."""
    own_client = client is None
    http = client or httpx.Client(
        timeout=6.0,
        headers={"User-Agent": "Mozilla/5.0 (compatible; BacktestLab/1.0)"},
    )
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        for sym in symbols:
            try:
                resp = http.get(STOCKTWITS_URL.format(symbol=sym))
                resp.raise_for_status()
                payload = resp.json()
                messages = payload.get("messages") or []
                bullish = 0
                bearish = 0
                samples: list[dict[str, str]] = []
                for msg in messages:
                    sentiment_obj = (msg.get("entities") or {}).get("sentiment") or {}
                    basic = sentiment_obj.get("basic")
                    if basic == "Bullish":
                        bullish += 1
                    elif basic == "Bearish":
                        bearish += 1
                    if len(samples) < 3 and msg.get("body"):
                        samples.append({
                            "sentiment": basic or "Neutral",
                            "body": _clean_text(msg.get("body"))[:160],
                            "created_at": str(msg.get("created_at") or ""),
                        })
                tagged = bullish + bearish
                rows.append({
                    "symbol": sym,
                    "messages": len(messages),
                    "bullish": bullish,
                    "bearish": bearish,
                    "bullish_pct": round((bullish / tagged) * 100.0, 1) if tagged else None,
                    "samples": samples,
                })
            except Exception as exc:
                errors.append(f"{sym}: {exc}")
    finally:
        if own_client:
            http.close()

    status = "ok" if len(rows) == len(symbols) else ("partial" if rows else "unavailable")
    return rows, {
        "name": "StockTwits Crowd",
        "status": status,
        "count": len(rows),
        "detail": errors[0] if not rows and errors else f"{len(rows)}/{len(symbols)} streams",
    }


def _compute_summary(
    pulse: list[dict[str, Any]],
    headlines: list[dict[str, Any]],
    social: list[dict[str, Any]],
) -> dict[str, Any]:
    if headlines:
        scores = [float(h["sentiment"]) for h in headlines]
        headline_score = sum(scores) / len(scores)
        bullish_count = sum(1 for h in headlines if h["sentiment_label"] == "Bullish")
        bearish_count = sum(1 for h in headlines if h["sentiment_label"] == "Bearish")
        neutral_count = len(headlines) - bullish_count - bearish_count
    else:
        headline_score = 0.0
        bullish_count = bearish_count = neutral_count = 0

    by_sym = {item["symbol"]: item for item in pulse}
    vix_item = by_sym.get("^VIX")
    vix_level = float(vix_item["price"]) if vix_item else None

    tape_changes = [float(by_sym[s]["change_pct"]) for s in ("ES=F", "NQ=F") if s in by_sym]
    tape_avg_pct = sum(tape_changes) / len(tape_changes) if tape_changes else 0.0
    tape_component = max(-1.0, min(1.0, tape_avg_pct / 1.5))

    social_bull_pcts = [float(s["bullish_pct"]) for s in social if s.get("bullish_pct") is not None]
    social_avg_bull = sum(social_bull_pcts) / len(social_bull_pcts) if social_bull_pcts else None
    social_component = ((social_avg_bull - 50.0) / 50.0) if social_avg_bull is not None else None

    # Weighted blend favoring headlines + index futures tape, optionally tilted by retail crowd
    if social_component is not None:
        composite = 0.55 * headline_score + 0.30 * tape_component + 0.15 * social_component
    elif headlines and tape_changes:
        composite = 0.65 * headline_score + 0.35 * tape_component
    elif headlines:
        composite = headline_score
    else:
        composite = tape_component

    composite = round(max(-1.0, min(1.0, composite)), 3)
    return {
        "overall_sentiment": composite,
        "sentiment_label": classify_sentiment_label(composite),
        "headline_sentiment": round(headline_score, 3),
        "headline_count": len(headlines),
        "bullish_headlines": bullish_count,
        "neutral_headlines": neutral_count,
        "bearish_headlines": bearish_count,
        "vix_level": vix_level,
        "vix_regime": _vix_regime(vix_level),
        "futures_avg_change_pct": round(tape_avg_pct, 2) if tape_changes else None,
        "social_bullish_pct": round(social_avg_bull, 1) if social_avg_bull is not None else None,
    }


def _db_path(root: Path) -> Path:
    path = root / "output" / "intel" / "intel.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect(root: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(root))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS intel_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_utc TEXT NOT NULL,
            session_date_et TEXT NOT NULL,
            overall_sentiment REAL,
            sentiment_label TEXT,
            vix_level REAL,
            payload_json TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def get_intel(
    root: Path,
    *,
    force_refresh: bool = False,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    pulse_fetcher=fetch_cross_asset_pulse,
    news_fetcher=fetch_news_headlines,
    polymarket_fetcher=fetch_polymarket_odds,
    stocktwits_fetcher=fetch_stocktwits_sentiment,
) -> dict[str, Any]:
    """Return latest Market Intel snapshot, refreshing when requested or cache TTL expires."""
    now = _utc_now()
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT created_utc, payload_json FROM intel_snapshots ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is not None and not force_refresh:
            cached_at = _parse_timestamp(row["created_utc"])
            if cached_at is not None and (now - cached_at).total_seconds() <= ttl_seconds:
                payload = json.loads(row["payload_json"])
                payload["cached"] = True
                return payload

        pulse, pulse_src = pulse_fetcher()
        headlines, news_sources = news_fetcher()
        polymarket, poly_src = polymarket_fetcher()
        social, social_src = stocktwits_fetcher()

        sources = [pulse_src, *news_sources, poly_src, social_src]
        summary = _compute_summary(pulse, headlines, social)
        session_et = now.astimezone(ET_TZ).strftime("%Y-%m-%d")
        payload = {
            "schema_version": 1,
            "generated_utc": now.isoformat(),
            "generated_et": now.astimezone(ET_TZ).strftime("%b %d, %Y %H:%M ET"),
            "session_date_et": session_et,
            "cached": False,
            "summary": summary,
            "pulse": pulse,
            "headlines": headlines,
            "polymarket": polymarket,
            "social": social,
            "sources": sources,
        }

        # Persist snapshot whenever we got any useful data; fall back to stale cache if completely offline
        has_any_data = bool(pulse or headlines or polymarket or social)
        if not has_any_data and row is not None:
            stale = json.loads(row["payload_json"])
            stale["cached"] = True
            stale["stale"] = True
            stale["sources"] = sources
            return stale

        if has_any_data:
            conn.execute(
                """
                INSERT INTO intel_snapshots (created_utc, session_date_et, overall_sentiment, sentiment_label, vix_level, payload_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    now.isoformat(),
                    session_et,
                    summary["overall_sentiment"],
                    summary["sentiment_label"],
                    summary["vix_level"],
                    json.dumps(payload),
                ),
            )
            conn.commit()
        return payload


def list_intel_history(root: Path, limit: int = 30) -> list[dict[str, Any]]:
    """Return recent saved Market Intel snapshots for historical tracking."""
    with _connect(root) as conn:
        rows = conn.execute(
            """
            SELECT id, created_utc, session_date_et, overall_sentiment, sentiment_label, vix_level
            FROM intel_snapshots
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
