"""시세(Yahoo Finance)와 뉴스(Google 뉴스, 연합뉴스 RSS)를 가져온다."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

KR = {
    "삼성전자": "005930", "SK하이닉스": "000660", "LG에너지솔루션": "373220",
    "삼성바이오로직스": "207940", "현대차": "005380", "기아": "000270", "셀트리온": "068270",
    "KB금융": "105560", "신한지주": "055550", "하나금융지주": "086790", "우리금융지주": "316140",
    "NAVER": "035420", "네이버": "035420", "카카오": "035720", "카카오뱅크": "323410",
    "POSCO홀딩스": "005490", "포스코퓨처엠": "003670", "삼성SDI": "006400", "LG화학": "051910",
    "현대모비스": "012330", "삼성물산": "028260", "한화에어로스페이스": "012450",
    "두산에너빌리티": "034020", "HD현대중공업": "329180", "한화오션": "042660",
    "한국전력": "015760", "SK텔레콤": "017670", "KT": "030200", "LG전자": "066570",
    "삼성전기": "009150", "크래프톤": "259960", "하이브": "352820", "HMM": "011200",
    "대한항공": "003490", "한미반도체": "042700", "삼성생명": "032830", "삼성화재": "000810",
    "SK이노베이션": "096770", "SK스퀘어": "402340", "아모레퍼시픽": "090430",
    "엔씨소프트": "036570", "KT&G": "033780", "현대로템": "064350", "LIG넥스원": "079550",
    "에코프로": "086520", "에코프로비엠": "247540", "알테오젠": "196170", "HLB": "028300",
    "JYP": "035900", "레인보우로보틱스": "277810",
}
US = {
    "애플": "AAPL", "엔비디아": "NVDA", "테슬라": "TSLA", "마이크로소프트": "MSFT",
    "구글": "GOOGL", "알파벳": "GOOGL", "아마존": "AMZN", "메타": "META", "넷플릭스": "NFLX",
    "브로드컴": "AVGO", "팔란티어": "PLTR", "인텔": "INTC", "마이크론": "MU",
    "코인베이스": "COIN", "버크셔해서웨이": "BRK-B", "일라이릴리": "LLY", "코카콜라": "KO",
}
KR_NAME = {code: name for name, code in reversed(list(KR.items()))}
US_NAME = {code: name for name, code in reversed(list(US.items()))}
SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,11}")
YAHOO = "https://query1.finance.yahoo.com"


class SourceError(Exception):
    """사용자에게 그대로 보여줄 수 있는 오류."""


class NotFound(SourceError):
    pass


_cache, _lock = {}, threading.Lock()


def cached(key, ttl, make):
    with _lock:
        hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = make()
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def fetch(url):
    host = urllib.parse.urlsplit(url).hostname
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return response.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotFound("종목을 찾지 못했습니다.") from e
        if e.code == 429:
            raise SourceError(f"{host} 요청이 너무 많습니다. 몇 분 뒤 다시 시도하세요.") from e
        raise SourceError(f"{host} 응답 오류 ({e.code})") from e
    except OSError as e:
        raise SourceError(f"{host}에 연결하지 못했습니다. 인터넷 연결을 확인하세요.") from e


# ---------- 시세 ----------

def parse_chart(raw):
    try:
        result = json.loads(raw)["chart"]["result"][0]
        meta, quote = result["meta"], result["indicators"]["quote"][0]
        times = result["timestamp"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise SourceError("시세 데이터 형식을 읽지 못했습니다.") from e
    offset = timedelta(seconds=meta.get("gmtoffset", 0))
    bars = []
    columns = zip(times, quote["high"], quote["low"], quote["close"], quote["volume"])
    for t, high, low, close, volume in columns:
        if None in (high, low, close):
            continue  # 휴장일 등 빈 값
        day = (datetime.fromtimestamp(t, timezone.utc) + offset).date().isoformat()
        bar = {"date": day, "high": high, "low": low, "close": close, "volume": volume or 0}
        if bars and bars[-1]["date"] == day:
            bars[-1] = bar
        else:
            bars.append(bar)
    if len(bars) < 2:
        raise SourceError("이 종목은 시세 데이터가 부족합니다.")
    session = meta.get("currentTradingPeriod", {}).get("regular", {})
    symbol = meta["symbol"]
    code = symbol.split(".")[0]
    korean = symbol.endswith((".KS", ".KQ"))
    name = KR_NAME.get(code) if korean else US_NAME.get(symbol)
    return {
        "symbol": symbol,
        "name": name or meta.get("longName") or meta.get("shortName") or symbol,
        "english_name": meta.get("longName") or meta.get("shortName") or symbol,
        "market": "KR" if korean else "US",
        "currency": meta.get("currency", ""),
        "price": bars[-1]["close"],
        "change_pct": (bars[-1]["close"] / bars[-2]["close"] - 1) * 100,
        "as_of": meta.get("regularMarketTime") or times[-1],
        "market_open": session.get("start", 0) <= time.time() < session.get("end", 0),
        "bars": bars,
    }


def chart(symbol):
    url = f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(symbol)}?range=1y&interval=1d"
    return cached(("chart", symbol), 300, lambda: parse_chart(fetch(url)))


def load_stock(query):
    """종목명, 6자리 코드, 미국 티커를 모두 받는다."""
    q = query.strip()
    if not q or len(q) > 40:
        raise NotFound("종목명이나 코드를 입력하세요.")
    key = q.upper().replace(" ", "")
    code = {k.upper(): v for k, v in KR.items()}.get(key, key)
    if re.fullmatch(r"\d{6}", code):
        try:
            stock = chart(code + ".KS")
            if time.time() - stock["as_of"] < 14 * 86400:
                return stock
        except NotFound:
            pass
        return chart(code + ".KQ")
    symbol = US.get(q.replace(" ", ""), key)
    if SYMBOL.fullmatch(symbol):
        try:
            return chart(symbol)
        except NotFound:
            pass
    if q.isascii():  # 영어 회사명
        url = f"{YAHOO}/v1/finance/search?" + urllib.parse.urlencode({"q": q, "newsCount": 0})
        quotes = json.loads(fetch(url)).get("quotes", [])
        for item in quotes:
            if item.get("quoteType") in ("EQUITY", "ETF"):
                return chart(item["symbol"])
    raise NotFound(f"'{q}' 종목을 찾지 못했습니다. 국내는 6자리 코드, 미국은 티커로 입력해 보세요.")


# ---------- 뉴스 ----------

def strip_tags(text):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def parse_rss(raw, default_source="", with_summary=False):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise SourceError("뉴스 형식을 읽지 못했습니다.") from e
    items = []
    for node in root.iter("item"):
        link = (node.findtext("link") or "").strip()
        title = strip_tags(node.findtext("title"))
        if not title or not link.startswith(("https://", "http://")):
            continue
        try:
            when = parsedate_to_datetime(node.findtext("pubDate"))
            when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        source = strip_tags(node.findtext("source")) or default_source
        items.append({
            "title": title.removesuffix(f" - {source}"),
            "link": link,
            "source": source,
            "time": int(when.timestamp()),
            "summary": strip_tags(node.findtext("description"))[:300] if with_summary else "",
        })
    return items


def google_news(query, korean):
    locale = {"hl": "ko", "gl": "KR", "ceid": "KR:ko"} if korean else \
             {"hl": "en-US", "gl": "US", "ceid": "US:en"}
    params = urllib.parse.urlencode({"q": query + " when:7d", **locale})
    return parse_rss(fetch("https://news.google.com/rss/search?" + params))


def yonhap_economy():
    return parse_rss(fetch("https://www.yna.co.kr/rss/economy.xml"), "연합뉴스", True)


def merge(jobs, per_feed, days):
    """여러 출처를 합친다. 일부 실패는 warnings로 알리고, 모두 실패하면 오류."""
    items, warnings, seen = [], [], set()
    oldest = time.time() - days * 86400
    for job in jobs:
        try:
            recent = [i for i in job() if i["time"] >= oldest]
        except SourceError as e:
            warnings.append(str(e))
            continue
        recent.sort(key=lambda i: -i["time"])
        for item in recent[:per_feed]:
            if item["title"] not in seen:
                seen.add(item["title"])
                items.append(item)
    if len(warnings) == len(jobs):
        raise SourceError(warnings[0])
    items.sort(key=lambda i: -i["time"])
    return {"items": items, "warnings": warnings}


def stock_news(stock):
    if stock["market"] == "KR":
        jobs = [lambda: google_news(f'"{stock["name"]}" 주가 OR 실적 OR 증권', True)]
        per_feed = 20
    else:
        jobs = [lambda: google_news(f'"{stock["english_name"]}" stock', False),
                lambda: google_news(f'"{stock["name"]}" 주가', True)]
        per_feed = 12
    return cached(("news", stock["symbol"]), 600, lambda: merge(jobs, per_feed, 7))


def market_news():
    jobs = [yonhap_economy,
            lambda: google_news("코스피 OR 코스닥 OR 환율 OR 금리 증시", True),
            lambda: google_news("stock market OR Federal Reserve OR inflation OR earnings", False)]
    return cached(("market",), 600, lambda: merge(jobs, 12, 2))
