"""주식 뉴스 도우미 서버. 실행: python server.py"""
import json
import os
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import ai
import indicators
import sources

PORT = int(os.environ.get("PORT", "8000"))
PAGE = Path(__file__).parent / "static" / "index.html"
AI_TTL = 1800  # 같은 분석을 30분 안에 다시 요청하면 비용 없이 재사용
_ai_lock = threading.Lock()


def with_technical(stock):
    tech = indicators.technical(stock["bars"], stock["market_open"])
    return {**stock, "technical": tech,
            "verdict": indicators.verdict(tech["score"]) if tech else None}


def get_quote(query):
    data = with_technical(sources.load_stock(query))
    keys = ("symbol", "name", "currency", "price", "change_pct", "verdict")
    return {k: data[k] for k in keys}


def get_stock(query):
    data = with_technical(sources.load_stock(query))
    closes = [b["close"] for b in data["bars"]]
    data["sma20"], data["sma60"] = indicators.sma(closes, 20), indicators.sma(closes, 60)
    try:
        data["news"] = sources.stock_news(data)
    except sources.SourceError as e:  # 뉴스가 막혀도 차트는 보여준다
        data["news"] = {"items": [], "warnings": [str(e)]}
    return data


def analyze(query):
    stock = with_technical(sources.load_stock(query))
    if not stock["technical"]:
        raise sources.SourceError("상장 기간이 짧아 의견을 낼 만큼 시세가 쌓이지 않았습니다.")
    news = sources.stock_news(stock)
    if not news["items"]:
        raise sources.SourceError("최근 7일 뉴스가 없어 AI 분석을 하지 않았습니다.")
    with _ai_lock:  # 중복 클릭으로 두 번 과금되지 않게
        view = sources.cached(("ai", stock["symbol"]), AI_TTL,
                              lambda: {**ai.analyze_stock(stock, news["items"]),
                                       "news": news["items"]})
    return {"ai": view, "verdict": indicators.verdict(
        stock["technical"]["score"], view["news_score"], view["confidence"])}


def briefing():
    news = sources.market_news()
    if not news["items"]:
        raise sources.SourceError("최근 경제 뉴스를 찾지 못했습니다.")
    with _ai_lock:
        return sources.cached(("ai-market",), AI_TTL, lambda: {
            **ai.brief_market(news["items"]), "news": news["items"]})


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self, routes):
        # 다른 웹사이트가 이 서버를 몰래 호출해 API 비용을 쓰지 못하게 막는다.
        port = self.server.server_address[1]
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (
                origin and urlsplit(origin).netloc not in hosts):
            return self.send(403, {"error": "허용되지 않은 접근입니다."})
        url = urlsplit(self.path)
        if url.path not in routes:
            return self.send(404, {"error": "없는 주소입니다."})
        query = parse_qs(url.query).get("q", [""])[0]
        try:
            self.send(200, routes[url.path](query))
        except sources.NotFound as e:
            self.send(404, {"error": str(e)})
        except (sources.SourceError, ai.AIError) as e:
            self.send(502, {"error": str(e)})
        except Exception:
            traceback.print_exc()
            self.send(500, {"error": "예상하지 못한 오류입니다. 터미널 기록을 확인하세요."})

    def do_GET(self):
        if self.path == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        self.handle_api({"/api/quote": get_quote, "/api/stock": get_stock,
                         "/api/market": lambda _: sources.market_news()})

    def do_POST(self):
        self.handle_api({"/api/analyze": analyze, "/api/briefing": lambda _: briefing()})

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"실행 중: {url}  (종료: Ctrl+C)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")


if __name__ == "__main__":
    main()
