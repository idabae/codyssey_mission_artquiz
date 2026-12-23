# 주식 뉴스 도우미

국내외 경제·종목 뉴스와 일봉 차트를 읽고 **매수 고려 / 관망 / 매도 고려** 의견을 보여주는 개인용 웹사이트입니다. 한국·미국 주식을 며칠~몇 주 투자 기준으로 봅니다. 실제 주문은 하지 않습니다.

## 실행

Python 3.10 이상이 필요합니다.

```bash
cd stock_advisor
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python server.py
```

브라우저에서 http://localhost:8000 이 열립니다. 다른 포트는 `PORT` 환경변수로 바꿉니다.

## AI 분석 켜기

시세, 차트 점수, 뉴스 목록은 바로 쓸 수 있습니다. AI 분석에는 Claude Console 계정과 결제 설정이 필요하며, 서버를 켜기 전에 인증합니다.

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

API 키를 쓴다면 `export ANTHROPIC_API_KEY=...` (Windows PowerShell: `$env:ANTHROPIC_API_KEY="..."`)로 넣으세요. 키를 코드나 Git에 저장하지 마세요.

- AI는 버튼을 누를 때만 호출하고, 같은 분석은 30분 동안 재사용합니다.
- 모델은 `ai.py`의 `MODEL`에서 바꿉니다. 기본 모델(Claude Opus 5.6)은 요청 데이터를 30일간 보관해야 쓸 수 있습니다.
- 안전 필터가 요청을 거절하면 다른 Claude 모델이 이어서 답하도록 설정되어 있습니다(`fallbacks`).

## 의견 계산 방법

1. **차트 점수(-100~100):** 20일선, 20/60일선 배열, MACD, RSI, 20일 수익률, 거래량 점수의 합
2. **뉴스 점수(-100~100):** Claude가 최근 7일 뉴스를 보고 평가
3. **종합:** AI 신뢰도에 따라 뉴스를 25%·40%·50% 반영. +30 이상 매수 고려, -30 이하 매도 고려, 그 사이는 관망

## 한계

- 점수 기준은 일반적인 지표 해석으로 정한 것이며, **수익이 나는지 과거 데이터로 검증하지 않았습니다.**
- 종목 뉴스는 기사 본문이 아니라 **제목**만 읽습니다. 연합뉴스 경제 기사는 요약문도 읽습니다.
- Yahoo Finance 시세는 지연될 수 있고 공식 지원 API가 아니어서 예고 없이 막힐 수 있습니다.
- 다른 사람에게 의견을 제공하면 유사투자자문업 신고 등 법적 검토가 필요할 수 있습니다.

## 테스트

```bash
pip install pytest
python -m pytest tests
```
