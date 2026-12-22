from pathlib import Path
import json

from fastapi.testclient import TestClient
import httpx

from backtester.api import create_app
from backtester.intel import (
    _parse_rss_xml,
    fetch_polymarket_odds,
    fetch_stocktwits_sentiment,
    get_intel,
    list_intel_history,
    score_headline,
)


def test_headline_sentiment_scoring_and_negation():
    pos_score, pos_label = score_headline("S&P 500 surges to record high on cooling inflation")
    neg_score, neg_label = score_headline("Nasdaq plunges on recession fears and tariff war")
    negated_score, _ = score_headline("Economy avoids recession as rate hike fears ease")

    assert pos_score > 0.15 and pos_label == "Bullish"
    assert neg_score < -0.15 and neg_label == "Bearish"
    assert negated_score > neg_score


def test_rss_polymarket_stocktwits_parsers_offline():
    rss = """<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0"><channel>
      <item>
        <title>Fed signals steady rates as inflation cools</title>
        <link>https://example.com/fed-1</link>
        <description>Policymakers cited softer price gains.</description>
        <pubDate>Fri, 18 Dec 2026 14:30:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    parsed = _parse_rss_xml(rss, "Federal Reserve", "Fed & Rates")
    assert len(parsed) == 1
    assert parsed[0]["source"] == "Federal Reserve"
    assert parsed[0]["category"] == "Fed & Rates"
    assert parsed[0]["published_et"].endswith("ET")

    poly_body = [
        {
            "title": "Fed cuts rates at next FOMC meeting?",
            "description": "Federal Reserve policy rate decision",
            "slug": "fed-cuts-rates",
            "volume": 2500000,
            "endDate": "2027-01-31T00:00:00Z",
            "markets": [
                {
                    "closed": False,
                    "question": "Will the Fed cut rates?",
                    "outcomes": json.dumps(["Yes", "No"]),
                    "outcomePrices": json.dumps(["0.64", "0.36"]),
                    "volumeNum": 2500000,
                    "oneWeekPriceChange": 0.05,
                }
            ],
        }
    ]
    poly_client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=poly_body)))
    poly_rows, poly_status = fetch_polymarket_odds(client=poly_client)
    assert poly_status["status"] == "ok"
    assert poly_rows[0]["probability"] == 64.0
    assert poly_rows[0]["one_week_change_pct"] == 5.0

    st_body = {
        "messages": [
            {"body": "Breakout looking clean", "created_at": "2026-12-18T14:20:00Z", "entities": {"sentiment": {"basic": "Bullish"}}},
            {"body": "Fading resistance", "created_at": "2026-12-18T14:15:00Z", "entities": {"sentiment": {"basic": "Bearish"}}},
            {"body": "Long ES here", "created_at": "2026-12-18T14:10:00Z", "entities": {"sentiment": {"basic": "Bullish"}}},
        ]
    }
    st_client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=st_body)))
    st_rows, st_status = fetch_stocktwits_sentiment(client=st_client, symbols=("SPY",))
    assert st_status["status"] == "ok"
    assert st_rows[0]["bullish"] == 2 and st_rows[0]["bearish"] == 1
    assert st_rows[0]["bullish_pct"] == 66.7


def test_intel_cache_and_graceful_partial_fallback(tmp_path: Path):
    calls = {"pulse": 0}

    def fake_pulse():
        calls["pulse"] += 1
        return (
            [
                {"symbol": "ES=F", "label": "S&P 500 Fut", "group": "futures", "price": 6050.0, "prev_close": 6000.0, "change": 50.0, "change_pct": 0.83},
                {"symbol": "NQ=F", "label": "Nasdaq Fut", "group": "futures", "price": 21500.0, "prev_close": 21300.0, "change": 200.0, "change_pct": 0.94},
                {"symbol": "^VIX", "label": "CBOE VIX", "group": "volatility", "price": 14.2, "prev_close": 15.1, "change": -0.9, "change_pct": -5.96},
            ],
            {"name": "Cross-Asset Pulse", "status": "ok", "count": 3, "detail": "3/9 symbols"},
        )

    def fake_news():
        return (
            [
                {
                    "title": "Futures rally on soft landing optimism",
                    "summary": "Cooling inflation lifts index futures.",
                    "source": "MarketWatch",
                    "link": "https://example.com/1",
                    "published_utc": "2026-12-18T14:00:00+00:00",
                    "published_et": "Dec 18, 09:00 ET",
                    "category": "Macro & Economy",
                    "tag": "MarketWatch",
                    "sentiment": 0.8,
                    "sentiment_label": "Bullish",
                }
            ],
            [{"name": "Macro RSS Feeds", "status": "ok", "count": 1, "detail": "1/3 feeds active"}],
        )

    def fake_polymarket_unavailable():
        return [], {"name": "Polymarket Odds", "status": "unavailable", "count": 0, "detail": "timeout"}

    def fake_stocktwits():
        return (
            [{"symbol": "SPY", "messages": 10, "bullish": 7, "bearish": 3, "bullish_pct": 70.0, "samples": []}],
            {"name": "StockTwits Crowd", "status": "partial", "count": 1, "detail": "1/2 streams"},
        )

    first = get_intel(
        tmp_path,
        force_refresh=True,
        pulse_fetcher=fake_pulse,
        news_fetcher=fake_news,
        polymarket_fetcher=fake_polymarket_unavailable,
        stocktwits_fetcher=fake_stocktwits,
    )
    assert first["cached"] is False
    assert first["summary"]["sentiment_label"] == "Bullish"
    assert first["summary"]["vix_level"] == 14.2
    assert first["summary"]["vix_regime"] == "Low Vol (<15)"
    assert first["sources"][2]["status"] == "unavailable"
    assert calls["pulse"] == 1

    # Second read within TTL hits SQLite cache without calling fetchers again
    second = get_intel(
        tmp_path,
        force_refresh=False,
        ttl_seconds=900,
        pulse_fetcher=fake_pulse,
        news_fetcher=fake_news,
        polymarket_fetcher=fake_polymarket_unavailable,
        stocktwits_fetcher=fake_stocktwits,
    )
    assert second["cached"] is True
    assert calls["pulse"] == 1

    history = list_intel_history(tmp_path)
    assert len(history) == 1
    assert history[0]["sentiment_label"] == "Bullish"


def test_intel_api_endpoints(tmp_path: Path, monkeypatch):
    payload = {
        "schema_version": 1,
        "generated_utc": "2026-12-18T14:00:00+00:00",
        "generated_et": "Dec 18, 2026 09:00 ET",
        "session_date_et": "2026-12-18",
        "cached": False,
        "summary": {
            "overall_sentiment": 0.25,
            "sentiment_label": "Bullish",
            "headline_sentiment": 0.25,
            "headline_count": 0,
            "bullish_headlines": 0,
            "neutral_headlines": 0,
            "bearish_headlines": 0,
            "vix_level": 16.5,
            "vix_regime": "Normal Vol (15-22)",
            "futures_avg_change_pct": 0.3,
            "social_bullish_pct": None,
        },
        "pulse": [],
        "headlines": [],
        "polymarket": [],
        "social": [],
        "sources": [],
    }
    monkeypatch.setattr("backtester.api.get_intel", lambda root, force_refresh=False: {**payload, "cached": not force_refresh})
    monkeypatch.setattr("backtester.api.list_intel_history", lambda root, limit=30: [{"id": 1, "session_date_et": "2026-12-18", "overall_sentiment": 0.25, "sentiment_label": "Bullish", "vix_level": 16.5}])

    client = TestClient(create_app(tmp_path))
    get_res = client.get("/api/v1/intel")
    assert get_res.status_code == 200
    assert get_res.json()["cached"] is True

    post_res = client.post("/api/v1/intel/refresh")
    assert post_res.status_code == 200
    assert post_res.json()["cached"] is False

    hist_res = client.get("/api/v1/intel/history")
    assert hist_res.status_code == 200
    assert len(hist_res.json()["rows"]) == 1
