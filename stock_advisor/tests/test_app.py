import json
import sys
import threading
import time
import urllib.error
import urllib.request
from email.utils import formatdate
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import ai
import indicators
import server
import sources


def bars(closes, volume=100):
    return [{"date": f"d{i}", "high": c + 1, "low": c - 1, "close": c, "volume": volume}
            for i, c in enumerate(closes)]


def yahoo(symbol="005930.KS", closes=None, age=0):
    closes = closes or [100 + i for i in range(100)]
    now = int(time.time()) - age
    return json.dumps({"chart": {"result": [{
        "meta": {"symbol": symbol, "currency": "KRW", "longName": "Test Co",
                 "gmtoffset": 32400, "regularMarketTime": now},
        "timestamp": [now - 86400 * (len(closes) - i) for i in range(len(closes))],
        "indicators": {"quote": [{k: closes for k in ("high", "low", "close", "volume")}]},
    }]}}).encode()


def rss(*titles, link="https://e.com/a"):
    items = "".join(f"<item><title>{t} - 신문</title><link>{link}</link><source>신문</source>"
                    f"<pubDate>{formatdate()}</pubDate></item>" for t in titles)
    return f"<rss><channel>{items}</channel></rss>".encode()


@pytest.fixture(autouse=True)
def clear():
    sources._cache.clear()


def test_indicator_values():
    assert indicators.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    assert indicators.rsi(list(range(1, 30))) == 100
    assert indicators.rsi([5] * 30) == 50
    # Wilder 원본 예제 (StockCharts RSI 표)의 첫 값
    prices = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08,
              45.89, 46.03, 45.61, 46.28, 46.28]
    assert indicators.rsi(prices) == pytest.approx(70.5, abs=0.1)
    assert indicators.atr(bars([10] * 30)) == 2


def test_trends_and_short_history():
    up = [100 + i + (3 if i % 3 else -3) for i in range(100)]
    assert indicators.technical(bars(up))["score"] > 0
    assert indicators.technical(bars([300 - x for x in up]))["score"] < 0
    assert indicators.technical(bars([1] * 30)) is None


def test_open_market_ignores_partial_volume():
    data = bars([100 + i for i in range(80)])
    data[-1]["volume"] = 1
    text = indicators.technical(data, last_bar_open=True)["signals"][-1]["text"]
    assert text.startswith("d78") and "1.0배" in text


def test_verdict():
    assert indicators.verdict(60)["label"] == "매수 고려"
    assert indicators.verdict(60, -80, "high") == {"label": "관망", "score": -10, "news_weight": 50}
    assert indicators.verdict(-30)["label"] == "매도 고려"


def test_symbol_lookup(monkeypatch):
    asked = []

    def fake(url):
        asked.append(url)
        if "247540.KS" in url:
            raise sources.NotFound("x")
        if "196170.KS" in url:
            return yahoo("196170.KS", age=86400 * 90)
        return yahoo(url.split("/chart/")[1].split("?")[0])
    monkeypatch.setattr(sources, "fetch", fake)
    assert sources.load_stock("삼성전자")["symbol"] == "005930.KS"
    assert sources.load_stock("sk하이닉스")["symbol"] == "000660.KS"
    assert sources.load_stock("에코프로비엠")["symbol"] == "247540.KQ"
    assert sources.load_stock("알테오젠")["symbol"] == "196170.KQ"  # 옛 시장 데이터는 무시
    assert sources.load_stock("엔비디아")["symbol"] == "NVDA"
    with pytest.raises(sources.NotFound):
        sources.load_stock("없는회사")
    with pytest.raises(sources.NotFound):
        sources.load_stock("")


def test_rss_drops_unsafe_links():
    assert sources.parse_rss(rss("제목"))[0]["title"] == "제목"
    assert sources.parse_rss(rss("제목", link="javascript:alert(1)")) == []


def test_partial_news_failure():
    def broken():
        raise sources.SourceError("막힘")
    good = lambda: sources.parse_rss(rss("a", "b"))
    result = sources.merge([broken, good], 10, 7)
    assert len(result["items"]) == 2 and result["warnings"] == ["막힘"]
    with pytest.raises(sources.SourceError):
        sources.merge([broken], 10, 7)


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(sources, "fetch",
                        lambda url: yahoo() if "yahoo" in url else rss("호실적 발표"))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(url, method="GET", **headers):
    request = urllib.request.Request(url, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_analyze_combines_and_reuses(site, monkeypatch):
    calls = []

    def fake_ask(prompt, schema):
        calls.append(prompt)
        return ai.StockView(summary="s", news_score=500, confidence="high", risks=[], points=[
            {"news_id": 0, "sentiment": "호재", "reason": "r"},
            {"news_id": 99, "sentiment": "호재", "reason": "없는 뉴스"}])
    monkeypatch.setattr(ai, "ask", fake_ask)
    status, stock = call(site + "/api/stock?q=005930")
    assert status == 200 and stock["news"]["items"][0]["title"] == "호실적 발표"
    for _ in range(2):
        status, result = call(site + "/api/analyze?q=005930", "POST")
    assert status == 200 and len(calls) == 1 and "호실적 발표" in calls[0]
    assert result["ai"]["news_score"] == 100 and len(result["ai"]["points"]) == 1
    assert result["verdict"]["score"] == round((stock["technical"]["score"] + 100) / 2)


def test_missing_credentials_message(site, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    status, result = call(site + "/api/analyze?q=005930", "POST")
    assert status == 502 and "인증 정보가 없습니다" in result["error"]


def test_other_sites_are_blocked(site):
    assert call(site + "/api/briefing", "POST", Origin="https://evil.example")[0] == 403
    assert call(site + "/api/market", Host="evil.example")[0] == 403
