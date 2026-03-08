"""
기술적 분석 모듈 (analyzer.py)
================================
수집된 가격/거래량 데이터로 기술적 지표를 계산한다.

[종목별 지표]
  - RSI(14): 과매수(>70) / 과매도(<30) 판단
  - 이동평균선(20일, 50일): 추세 방향 + 골든크로스/데드크로스
  - 거래량 스파이크: 평소 대비 몇 배인지
  - 수익률: 1일 / 1주 / 1달 변동률

[테마별 지표]
  - 평균 수익률: 소속 종목들의 평균
  - 자금 유입/유출 점수: 거래량 변화 × 가격 변화
  - 모멘텀 랭킹: 점수 높은 순서로 1등~꼴등

[핵심 공식]
  자금 유입 점수 = 거래량 증가율 × 가격 상승률
  → 양수 = 돈이 들어오는 중 (거래량↑ + 가격↑)
  → 음수 = 돈이 빠지는 중 (거래량↑ + 가격↓)
"""
import pandas as pd
import ta

from config import RSI_PERIOD, MA_SHORT, MA_LONG, VOLUME_SPIKE_THRESHOLD
from collector import collect_all, collect_ticker, BENCHMARK_TICKER


def analyze_ticker(df: pd.DataFrame) -> dict:
    """
    단일 종목의 기술적 지표를 계산한다.

    매개변수:
      df: OHLCV DataFrame (Open, High, Low, Close, Volume)

    반환:
      dict: 계산된 모든 지표
    """
    if df.empty or len(df) < MA_LONG:
        return {}

    close = df["Close"]
    volume = df["Volume"]
    latest = close.iloc[-1]

    # ─── RSI (상대강도지수) ───
    rsi = ta.momentum.RSIIndicator(close, window=RSI_PERIOD).rsi()
    current_rsi = rsi.iloc[-1] if not rsi.empty else None

    # ─── 이동평균선 ───
    ma_short = close.rolling(window=MA_SHORT).mean()
    ma_long = close.rolling(window=MA_LONG).mean()

    above_ma20 = latest > ma_short.iloc[-1] if not ma_short.empty else None
    above_ma50 = latest > ma_long.iloc[-1] if not ma_long.empty else None

    # 골든크로스/데드크로스 (20일선이 50일선 위로 올라가면 골든)
    golden_cross = (
        ma_short.iloc[-1] > ma_long.iloc[-1] and
        ma_short.iloc[-2] <= ma_long.iloc[-2]
    ) if len(ma_short.dropna()) >= 2 and len(ma_long.dropna()) >= 2 else False

    dead_cross = (
        ma_short.iloc[-1] < ma_long.iloc[-1] and
        ma_short.iloc[-2] >= ma_long.iloc[-2]
    ) if len(ma_short.dropna()) >= 2 and len(ma_long.dropna()) >= 2 else False

    # ─── 수익률 (%) ───
    ret_1d = _pct_change(close, 1)
    ret_1w = _pct_change(close, 5)
    ret_1m = _pct_change(close, 21)

    # ─── 거래량 스파이크 ───
    avg_volume_20d = volume.rolling(window=20).mean().iloc[-1]
    current_volume = volume.iloc[-1]
    volume_ratio = current_volume / avg_volume_20d if avg_volume_20d > 0 else 0
    is_volume_spike = volume_ratio >= VOLUME_SPIKE_THRESHOLD

    # ─── 자금 유입/유출 점수 ───
    # 최근 5일간 거래량 변화율 × 가격 변화율
    vol_change_5d = _pct_change(volume, 5)
    price_change_5d = ret_1w
    money_flow_score = (vol_change_5d * price_change_5d / 100) if vol_change_5d and price_change_5d else 0

    # ─── 롱/숏 시그널 ───
    signal = _determine_signal(current_rsi, above_ma20, is_volume_spike, ret_1d)

    return {
        "price": round(latest, 2),
        "rsi": round(current_rsi, 1) if current_rsi else None,
        "above_ma20": above_ma20,
        "above_ma50": above_ma50,
        "golden_cross": golden_cross,
        "dead_cross": dead_cross,
        "return_1d": round(ret_1d, 2) if ret_1d else None,
        "return_1w": round(ret_1w, 2) if ret_1w else None,
        "return_1m": round(ret_1m, 2) if ret_1m else None,
        "volume_ratio": round(volume_ratio, 1),
        "is_volume_spike": is_volume_spike,
        "money_flow_score": round(money_flow_score, 2),
        "signal": signal,
    }


def _pct_change(series: pd.Series, periods: int) -> float | None:
    """n일 전 대비 변동률(%)을 계산한다."""
    if len(series) <= periods:
        return None
    old = series.iloc[-(periods + 1)]
    new = series.iloc[-1]
    if old == 0:
        return None
    return ((new - old) / old) * 100


def _determine_signal(rsi, above_ma20, volume_spike, ret_1d) -> str:
    """
    롱/숏 시그널을 판단한다.

    [롱 조건] (여러 개 겹칠수록 강한 시그널)
      - RSI 30~50에서 반등 + 20일선 위 + 거래량 폭증 + 양봉

    [숏 조건]
      - RSI 70+ 하락 전환 + 20일선 아래 + 거래량 폭증 + 음봉
    """
    if rsi is None or above_ma20 is None or ret_1d is None:
        return "관망"

    long_score = 0
    short_score = 0

    # RSI 기반
    if rsi < 30:
        long_score += 2    # 과매도 → 강한 롱 후보
    elif rsi < 50:
        long_score += 1    # 중립~약세에서 반등 가능
    elif rsi > 70:
        short_score += 2   # 과매수 → 강한 숏 후보
    elif rsi > 60:
        short_score += 1

    # 이평선 기반
    if above_ma20:
        long_score += 1
    else:
        short_score += 1

    # 거래량 + 방향
    if volume_spike and ret_1d > 0:
        long_score += 1
    elif volume_spike and ret_1d < 0:
        short_score += 1

    # 판정
    if long_score >= 3:
        return "🟢 강한 롱"
    elif long_score >= 2:
        return "🟢 롱"
    elif short_score >= 3:
        return "🔴 강한 숏"
    elif short_score >= 2:
        return "🔴 숏"
    else:
        return "⚪ 관망"


def analyze_theme(theme_name: str, ticker_data: dict[str, pd.DataFrame]) -> dict:
    """
    테마 레벨 분석을 수행한다.

    매개변수:
      theme_name: 테마 이름
      ticker_data: {"NVDA": DataFrame, "AMD": DataFrame, ...}

    반환:
      dict: 테마 지표 + 종목별 지표
    """
    stock_results = {}
    returns_1d = []
    returns_1w = []
    returns_1m = []
    money_flows = []

    for ticker, df in ticker_data.items():
        result = analyze_ticker(df)
        if result:
            stock_results[ticker] = result
            if result["return_1d"] is not None:
                returns_1d.append(result["return_1d"])
            if result["return_1w"] is not None:
                returns_1w.append(result["return_1w"])
            if result["return_1m"] is not None:
                returns_1m.append(result["return_1m"])
            money_flows.append(result["money_flow_score"])

    # 테마 평균 계산
    avg_ret_1d = sum(returns_1d) / len(returns_1d) if returns_1d else 0
    avg_ret_1w = sum(returns_1w) / len(returns_1w) if returns_1w else 0
    avg_ret_1m = sum(returns_1m) / len(returns_1m) if returns_1m else 0
    avg_money_flow = sum(money_flows) / len(money_flows) if money_flows else 0

    # 자금 유입/유출 판정
    if avg_money_flow > 0.5:
        flow_status = "🟢 강한 유입"
    elif avg_money_flow > 0:
        flow_status = "🟢 유입"
    elif avg_money_flow < -0.5:
        flow_status = "🔴 강한 유출"
    elif avg_money_flow < 0:
        flow_status = "🔴 유출"
    else:
        flow_status = "⚪ 중립"

    return {
        "theme_name": theme_name,
        "avg_return_1d": round(avg_ret_1d, 2),
        "avg_return_1w": round(avg_ret_1w, 2),
        "avg_return_1m": round(avg_ret_1m, 2),
        "money_flow_score": round(avg_money_flow, 2),
        "flow_status": flow_status,
        "stock_count": len(stock_results),
        "stocks": stock_results,
    }


def analyze_all(all_data: dict) -> dict:
    """
    전체 테마 분석을 수행하고 모멘텀 랭킹을 매긴다.

    매개변수:
      all_data: collect_all()의 반환값

    반환:
      dict: {
        "themes": {테마별 분석 결과},
        "ranking": [모멘텀 순위 리스트],
        "benchmark": {SPY 지표}
      }
    """
    theme_results = {}

    for theme_name, ticker_data in all_data.items():
        if theme_name == "_benchmark":
            continue
        theme_results[theme_name] = analyze_theme(theme_name, ticker_data)

    # 벤치마크(SPY) 분석
    benchmark = {}
    if "_benchmark" in all_data and BENCHMARK_TICKER in all_data["_benchmark"]:
        benchmark = analyze_ticker(all_data["_benchmark"][BENCHMARK_TICKER])

    # 모멘텀 랭킹 (1주 수익률 기준 정렬)
    ranking = sorted(
        theme_results.values(),
        key=lambda x: x["avg_return_1w"],
        reverse=True,
    )
    for i, theme in enumerate(ranking):
        theme["rank"] = i + 1

    return {
        "themes": theme_results,
        "ranking": ranking,
        "benchmark": benchmark,
    }


# ─── 직접 실행하면 테스트 ───
if __name__ == "__main__":
    print("=" * 50)
    print("  Swing Trader - 분석 테스트")
    print("=" * 50)

    # 데이터 수집
    all_data = collect_all()

    # 분석 실행
    print("\n📈 분석 중...")
    results = analyze_all(all_data)

    # 모멘텀 랭킹 출력
    print("\n" + "=" * 50)
    print("  모멘텀 랭킹 (1주 수익률 기준)")
    print("=" * 50)
    for theme in results["ranking"]:
        print(f"  #{theme['rank']:2d} {theme['theme_name']:12s} "
              f"1주: {theme['avg_return_1w']:+6.2f}% "
              f"자금: {theme['flow_status']}")

    # 벤치마크
    if results["benchmark"]:
        b = results["benchmark"]
        print(f"\n  📌 SPY: {b.get('return_1w', 'N/A')}% (1주) / RSI: {b.get('rsi', 'N/A')}")
