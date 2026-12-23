"""일봉 데이터로 기술적 지표와 점수를 계산한다 (며칠~몇 주 스윙 기준)."""

BUY_LINE = 30
SELL_LINE = -30
CONFIDENCE_WEIGHT = {"low": 0.25, "medium": 0.4, "high": 0.5}
MIN_BARS = 65


def sma(values, period):
    out, total = [], 0.0
    for i, v in enumerate(values):
        total += v
        if i >= period:
            total -= values[i - period]
        out.append(total / period if i >= period - 1 else None)
    return out


def ema(values, period):
    k, out = 2 / (period + 1), []
    for v in values:
        out.append(v if not out else v * k + out[-1] * (1 - k))
    return out


def rsi(closes, period=14):
    """Wilder 방식 RSI의 마지막 값."""
    diffs = [b - a for a, b in zip(closes, closes[1:])]
    if len(diffs) < period:
        return None
    gain = sum(max(d, 0) for d in diffs[:period]) / period
    loss = sum(max(-d, 0) for d in diffs[:period]) / period
    for d in diffs[period:]:
        gain = (gain * (period - 1) + max(d, 0)) / period
        loss = (loss * (period - 1) + max(-d, 0)) / period
    if gain == loss == 0:
        return 50.0
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


def macd_histogram(closes):
    line = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    return [a - b for a, b in zip(line, ema(line, 9))]


def atr(bars, period=14):
    """하루 평균 변동폭. 손절/목표 참고가 계산에 쓴다."""
    ranges = [
        max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"]))
        for a, b in zip(bars, bars[1:])
    ]
    if len(ranges) < period:
        return None
    value = sum(ranges[:period]) / period
    for r in ranges[period:]:
        value = (value * (period - 1) + r) / period
    return value


def technical(bars, last_bar_open=False):
    """지표별 점수와 합계(-100~100). last_bar_open이면 거래량은 직전 완료일로 본다."""
    if len(bars) < MIN_BARS:
        return None
    closes = [b["close"] for b in bars]
    price = closes[-1]
    s20, s60 = sma(closes, 20)[-1], sma(closes, 60)[-1]
    r, hist = rsi(closes), macd_histogram(closes)
    momentum = (price / closes[-21] - 1) * 100
    signals = []

    def add(name, points, text):
        signals.append({"name": name, "points": points, "text": text})

    add("20일 이동평균", 15 if price > s20 else -15,
        "주가가 20일 평균 " + ("위 (단기 상승 흐름)" if price > s20 else "아래 (단기 약세 흐름)"))
    add("20일/60일 배열", 20 if s20 > s60 else -20,
        "20일 평균이 60일 평균 " + ("위 (중기 상승 추세)" if s20 > s60 else "아래 (중기 하락 추세)"))
    up, rising = hist[-1] > 0, hist[-1] > hist[-2]
    add("MACD", (15 if up else -15) + (5 if rising else -5),
        f"상승 힘이 {'우세' if up else '열세'}하고 {'강해지는' if rising else '약해지는'} 중")
    if r > 70:
        points, text = -15, "과열 구간 (단기 조정 위험)"
    elif r < 30:
        points, text = 15, "과매도 구간 (반등 가능성)"
    elif r >= 50:
        points, text = 10, "매수세 우위"
    else:
        points, text = -10, "매도세 우위"
    add("RSI", points, f"{r:.0f}: {text}")
    points = 15 if momentum > 5 else -15 if momentum < -5 else 0
    add("20일 수익률", points, f"최근 20거래일 {momentum:+.1f}%")

    i = len(bars) - (2 if last_bar_open else 1)
    base = [b["volume"] for b in bars[i - 20:i]]
    average = sum(base) / len(base)
    ratio = bars[i]["volume"] / average if average else 1
    points = 0
    if ratio >= 1.5:
        change = closes[i] - closes[i - 1]
        points = 10 if change > 0 else -10 if change < 0 else 0
    add("거래량", points, f"{bars[i]['date']} 거래량이 20일 평균의 {ratio:.1f}배")

    a = atr(bars)
    return {
        "score": max(-100, min(100, sum(s["points"] for s in signals))),
        "signals": signals,
        "rsi": round(r, 1),
        "atr": a,
        "stop": max(0, price - 2 * a),
        "target": price + 3 * a,
    }


def verdict(tech_score, news_score=None, confidence=None):
    """차트 점수와 AI 뉴스 점수를 합쳐 최종 의견을 만든다."""
    weight = 0 if news_score is None else CONFIDENCE_WEIGHT[confidence]
    total = round(tech_score * (1 - weight) + (news_score or 0) * weight)
    label = "매수 고려" if total >= BUY_LINE else "매도 고려" if total <= SELL_LINE else "관망"
    return {"label": label, "score": total, "news_weight": round(weight * 100)}
