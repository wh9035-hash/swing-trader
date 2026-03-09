"""
AI 분석 모듈 (ai_analyst.py)
================================
Claude API를 사용해서 테마별 데이터를 분석하고 트렌드를 요약한다.

[기능]
  1. analyze_trends() — 전체 테마 데이터 → "지금 돈 어디로 가는지" 요약
  2. analyze_signal() — 특정 종목 롱/숏 시그널 해석

[사용 모델]
  Claude Sonnet 4.5 — 비용 효율이 좋고 분석 퀄리티도 충분
"""
import anthropic

from config import ANTHROPIC_API_KEY, AI_MODEL, AI_MAX_TOKENS


def _get_client() -> anthropic.Anthropic:
    """Anthropic 클라이언트를 생성한다."""
    if not ANTHROPIC_API_KEY:
        raise ValueError(
            "ANTHROPIC_API_KEY가 설정되지 않았습니다.\n"
            "환경변수를 설정하거나 .env 파일에 추가해주세요."
        )
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def analyze_trends(analysis_results: dict, theme_flows: dict | None = None, macro_data: dict | None = None) -> str:
    """
    전체 테마 분석 결과를 Claude에게 보내서 트렌드를 요약받는다.

    매개변수:
      analysis_results: analyzer.analyze_all()의 반환값

    반환:
      str: Claude의 분석 요약 (한국어)
    """
    # 테마별 핵심 데이터만 추출해서 프롬프트에 넣기
    theme_summary = []
    for theme in analysis_results["ranking"]:
        # 종목별 시그널 요약
        signals = []
        for ticker, stock in theme["stocks"].items():
            signals.append(
                f"  {ticker}: ${stock['price']} | RSI {stock['rsi']} | "
                f"1일 {stock['return_1d']:+.1f}% | 1주 {stock['return_1w']:+.1f}% | "
                f"거래량 {stock['volume_ratio']}배 | {stock['signal']}"
            )

        theme_summary.append(
            f"#{theme['rank']} {theme['theme_name']}\n"
            f"  1일 {theme['avg_return_1d']:+.2f}% | 1주 {theme['avg_return_1w']:+.2f}% | "
            f"1달 {theme['avg_return_1m']:+.2f}%\n"
            f"  자금흐름: {theme['flow_status']} (점수: {theme['money_flow_score']})\n"
            + "\n".join(signals)
        )

    # 벤치마크 정보
    bench = analysis_results.get("benchmark", {})
    benchmark_info = ""
    if bench:
        benchmark_info = (
            f"\n[벤치마크 SPY]\n"
            f"  가격: ${bench.get('price', 'N/A')} | RSI: {bench.get('rsi', 'N/A')} | "
            f"1주: {bench.get('return_1w', 'N/A')}%\n"
        )

    # 매크로 지표 정보
    macro_info = ""
    if macro_data:
        macro_lines = []
        for key, d in macro_data.items():
            macro_lines.append(
                f"  {d['name']}: {d['value']}{d['unit']} | "
                f"1주 {d.get('pct_1w', 0):+.1f}% | {d['signal']} {d['status']}"
            )
        if macro_lines:
            macro_info = "\n[매크로 지표]\n" + "\n".join(macro_lines) + "\n"

    # ETF 실제 자금흐름 정보
    flow_info = ""
    if theme_flows:
        flow_lines = []
        for theme, d in theme_flows.items():
            if d.get("flow_pct") is not None:
                flow_lines.append(
                    f"  {theme}: AUM ${d['total_aum_b']}B | "
                    f"순유입 {d['flow_7d_b']:+.2f}B ({d['flow_pct']:+.1f}%) | {d['status']}"
                )
        if flow_lines:
            flow_info = "\n[ETF 실제 자금 흐름 (AUM 변화 기반)]\n" + "\n".join(flow_lines) + "\n"

    prompt = f"""당신은 미국 주식 시장의 테마/섹터 자금 흐름을 분석하는 전문가입니다.
아래 데이터를 보고 스윙 트레이더에게 유용한 분석을 해주세요.
{macro_info}

[분석 데이터 - 모멘텀 랭킹 순]
{"=" * 60}
{chr(10).join(theme_summary)}
{"=" * 60}
{benchmark_info}

{flow_info}
다음 형식으로 한국어로 답변해주세요:

## 시장 전체 흐름
- SPY 기준 시장 상태와 전반적인 분위기

## 지금 돈이 몰리는 곳 (Top 3)
- 왜 이 테마에 자금이 유입되는지 간단한 해석

## 돈이 빠지는 곳 (Bottom 3)
- 왜 이 테마에서 자금이 유출되는지 해석

## 주목할 시그널
- 특이한 움직임이나 주의해야 할 포인트

## 스윙 트레이딩 아이디어 (1~2개)
- 구체적인 롱/숏 아이디어 (종목명, 근거, 주의사항)

짧고 핵심만 말해주세요. 각 섹션 2~3문장이면 충분합니다."""

    client = _get_client()
    response = client.messages.create(
        model=AI_MODEL,
        max_tokens=AI_MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    )

    return response.content[0].text


def analyze_signal(ticker: str, stock_data: dict) -> str:
    """
    특정 종목의 롱/숏 시그널을 Claude가 해석한다.

    매개변수:
      ticker: 종목 코드 (예: "NVDA")
      stock_data: analyze_ticker()의 반환값

    반환:
      str: Claude의 시그널 해석 (한국어)
    """
    prompt = f"""당신은 스윙 트레이딩 전문가입니다.
아래 {ticker}의 기술적 지표를 보고 간단히 해석해주세요.

[{ticker} 기술적 지표]
- 현재가: ${stock_data['price']}
- RSI(14): {stock_data['rsi']}
- 20일선 위: {stock_data['above_ma20']}
- 50일선 위: {stock_data['above_ma50']}
- 골든크로스: {stock_data['golden_cross']}
- 데드크로스: {stock_data['dead_cross']}
- 1일 수익률: {stock_data['return_1d']}%
- 1주 수익률: {stock_data['return_1w']}%
- 1달 수익률: {stock_data['return_1m']}%
- 거래량 비율: {stock_data['volume_ratio']}배 (평소 대비)
- 거래량 스파이크: {stock_data['is_volume_spike']}
- 시스템 시그널: {stock_data['signal']}

3~5줄로 한국어로 해석해주세요:
1. 현재 상태 (강세/약세/중립)
2. 주의할 점
3. 액션 추천 (진입/관망/청산)"""

    client = _get_client()
    response = client.messages.create(
        model=AI_MODEL,
        max_tokens=500,
        messages=[{"role": "user", "content": prompt}],
    )

    return response.content[0].text


def analyze_signal_with_news(ticker: str, stock_data: dict, news: list) -> str:
    """
    특정 종목의 기술적 지표 + 최근 뉴스를 종합해서 Claude가 분석한다.

    매개변수:
      ticker: 종목 코드 (예: "NVDA")
      stock_data: 기술적 지표 데이터
      news: [{"title": ..., "publisher": ..., "link": ...}, ...]

    반환:
      str: Claude의 통합 분석 (한국어)
    """
    # 뉴스 포맷
    news_text = ""
    if news:
        news_lines = [f"  - {n['title']} ({n.get('publisher', '')})" for n in news]
        news_text = "\n[최근 뉴스 (최신순)]\n" + "\n".join(news_lines)

    prompt = f"""당신은 스윙 트레이딩 전문가입니다.
아래 {ticker}의 기술적 지표와 최근 뉴스를 종합해서 매매 전략을 분석해주세요.

[{ticker} 기술적 지표]
- 현재가: ${stock_data.get('price', 'N/A')}
- RSI(14): {stock_data.get('rsi', 'N/A')}
- 20일선 위: {stock_data.get('above_ma20', 'N/A')}
- 50일선 위: {stock_data.get('above_ma50', 'N/A')}
- 골든크로스: {stock_data.get('golden_cross', 'N/A')}
- 데드크로스: {stock_data.get('dead_cross', 'N/A')}
- 1일 수익률: {stock_data.get('return_1d', 'N/A')}%
- 1주 수익률: {stock_data.get('return_1w', 'N/A')}%
- 1달 수익률: {stock_data.get('return_1m', 'N/A')}%
- 거래량 비율: {stock_data.get('volume_ratio', 'N/A')}배 (평소 대비)
- 거래량 스파이크: {stock_data.get('is_volume_spike', 'N/A')}
- 시스템 시그널: {stock_data.get('signal', 'N/A')}
{news_text}

다음 형식으로 한국어로 답변해주세요:

## 현재 상태
- 기술적으로 강세/약세/중립 여부와 핵심 근거 (RSI, 이평선 등)

## 뉴스 해석
- 최근 뉴스가 주가에 미칠 영향 (호재/악재/중립)
- 뉴스가 없으면 "최근 주요 뉴스 없음"

## 매매 전략
- 진입/관망/청산 중 추천과 구체적인 근거
- 손절 기준이나 주의해야 할 리스크

각 섹션 2~3줄로 핵심만 말해주세요."""

    client = _get_client()
    response = client.messages.create(
        model=AI_MODEL,
        max_tokens=700,
        messages=[{"role": "user", "content": prompt}],
    )

    return response.content[0].text


# ─── 직접 실행하면 테스트 ───
if __name__ == "__main__":
    from collector import collect_all
    from analyzer import analyze_all

    print("=" * 50)
    print("  Swing Trader - AI 분석 테스트")
    print("=" * 50)

    # 데이터 수집 + 분석
    all_data = collect_all()
    results = analyze_all(all_data)

    # AI 트렌드 분석
    print("\n🤖 Claude AI 분석 중...")
    try:
        summary = analyze_trends(results)
        print("\n" + summary)
    except Exception as e:
        print(f"\n❌ AI 분석 실패: {e}")
