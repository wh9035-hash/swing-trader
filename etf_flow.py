"""
ETF 자금 흐름 추적 모듈 (etf_flow.py)
========================================
ETF의 AUM(운용자산 총액)을 매일 저장해서
실제 자금이 얼마나 들어오고 나갔는지 추적한다.

[핵심 아이디어]
  가격만 보는 건 후행 지표.
  AUM 변화 = 실제로 기관이 ETF에 돈을 넣었는지/뺐는지를 보여준다.

[계산 방법]
  순유입 = 오늘 AUM - (지난주 AUM × (1 + 가격변화율))
  → 가격 상승 효과를 제거하면 순수하게 돈이 들어왔는지 알 수 있음

[흐름도]
  yfinance → ETF AUM 수집
      ↓
  etf_aum_history.json에 날짜별 저장 (누적)
      ↓
  과거 데이터와 비교 → 순유입/유출 계산
      ↓
  테마별 집계 → 분석에 통합
"""
import json
import sys
import os
import yfinance as yf
from datetime import date, datetime, timedelta
from pathlib import Path

# Windows 콘솔 UTF-8 강제 설정
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from config import DATA_DIR

AUM_HISTORY_FILE = DATA_DIR / "etf_aum_history.json"

# ─── 테마별 대표 ETF (AUM이 크고 신뢰도 높은 것만) ───
THEME_ETFS = {
    "AI/반도체":      ["SMH", "SOXX"],
    "양자컴퓨터":     ["QTUM"],          # 양자컴퓨팅 ETF (소규모지만 유일)
    "비트코인/크립토": ["IBIT", "BITO"],
    "금/은":          ["GLD", "SLV", "GDX"],
    "에너지/석유":    ["XLE", "USO"],
    "방산/군수":      ["ITA"],
    "바이오/헬스케어": ["XBI", "IBB"],
    "클린에너지":     ["ICLN", "TAN"],
    "중국":           ["KWEB", "FXI"],
    "우주/항공":      ["UFO"],
    "사이버보안":     ["HACK", "CIBR"],
    "소비재/리테일":  ["XLY", "XRT"],
    "부동산/리츠":    ["VNQ", "XLRE"],
    "금리/국채":      ["TLT", "SHY"],
}


def _load_history() -> dict:
    """저장된 AUM 히스토리를 불러온다."""
    if AUM_HISTORY_FILE.exists():
        with open(AUM_HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_history(history: dict):
    """AUM 히스토리를 파일에 저장한다."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(AUM_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def _get_etf_info(ticker: str) -> dict:
    """
    yfinance에서 ETF의 현재 AUM과 가격을 가져온다.

    반환: {"aum": float, "price": float} 또는 {}
    """
    try:
        t = yf.Ticker(ticker)
        info = t.info
        aum = info.get("totalAssets")
        price = info.get("regularMarketPrice") or info.get("previousClose")
        if aum and price:
            return {"aum": float(aum), "price": float(price)}
    except Exception:
        pass
    return {}


def collect_etf_flows() -> dict:
    """
    모든 ETF의 AUM을 수집하고 히스토리에 저장한다.
    이전 데이터가 있으면 자금 흐름(순유입/유출)을 계산한다.

    반환:
    {
      "SMH": {
        "aum_b": 20.5,          # 현재 AUM (십억달러)
        "flow_7d_b": +0.8,      # 7일간 순유입 (십억달러, 없으면 None)
        "flow_pct": +4.0,       # 7일간 순유입률 (%)
        "status": "🟢 유입",
      },
      ...
    }
    """
    today_str = date.today().isoformat()
    history = _load_history()

    # 모든 ETF 티커 수집 (중복 제거)
    all_tickers = sorted(set(
        ticker
        for tickers in THEME_ETFS.values()
        for ticker in tickers
    ))

    print(f"  ETF AUM 수집 중 ({len(all_tickers)}개)...")
    result = {}

    for ticker in all_tickers:
        info = _get_etf_info(ticker)
        if not info:
            print(f"    ⚠ {ticker}: 데이터 없음")
            continue

        aum = info["aum"]
        price = info["price"]

        # 히스토리에 오늘 데이터 저장
        if ticker not in history:
            history[ticker] = {}
        history[ticker][today_str] = {"aum": aum, "price": price}

        # 과거 데이터 찾기 (7일 이내 가장 오래된 것)
        past_dates = sorted(history[ticker].keys())
        flow_7d = None
        flow_pct = None

        if len(past_dates) >= 2:
            # 오늘 제외한 가장 오래된 데이터
            old_date_str = past_dates[0]
            old_data = history[ticker][old_date_str]
            old_aum = old_data.get("aum") if isinstance(old_data, dict) else old_data
            old_price = old_data.get("price") if isinstance(old_data, dict) else price

            if old_aum and old_aum > 0 and old_price and old_price > 0:
                # 가격 변화 효과 제거 → 순수 자금 흐름만 계산
                # 순유입 = 오늘 AUM - 지난 AUM × (오늘 가격 / 지난 가격)
                price_adjusted_old_aum = old_aum * (price / old_price)
                flow_7d = aum - price_adjusted_old_aum
                flow_pct = (flow_7d / price_adjusted_old_aum) * 100

        # 상태 판정
        if flow_pct is None:
            status = "⚪ 집계 중"   # 첫 실행이라 비교 데이터 없음
        elif flow_pct > 5:
            status = "🟢 강한 유입"
        elif flow_pct > 1:
            status = "🟢 유입"
        elif flow_pct < -5:
            status = "🔴 강한 유출"
        elif flow_pct < -1:
            status = "🔴 유출"
        else:
            status = "⚪ 중립"

        result[ticker] = {
            "aum_b": round(aum / 1e9, 2),
            "flow_7d_b": round(flow_7d / 1e9, 2) if flow_7d is not None else None,
            "flow_pct": round(flow_pct, 2) if flow_pct is not None else None,
            "status": status,
        }
        print(f"    ✓ {ticker}: ${result[ticker]['aum_b']}B  흐름: {status}")

    _save_history(history)
    return result


def get_theme_flows(etf_data: dict) -> dict:
    """
    ETF별 데이터를 테마별로 집계한다.

    매개변수:
      etf_data: collect_etf_flows()의 반환값

    반환:
    {
      "AI/반도체": {
        "total_aum_b": 35.0,      # 테마 전체 AUM
        "flow_7d_b": +1.2,        # 테마 전체 순유입
        "flow_pct": +3.5,         # 테마 순유입률
        "status": "🟢 유입",
        "etfs": ["SMH", "SOXX"],
      },
      ...
    }
    """
    theme_flows = {}

    for theme_name, tickers in THEME_ETFS.items():
        total_aum = 0.0
        total_flow = 0.0
        flow_count = 0
        valid_aum_count = 0

        for ticker in tickers:
            if ticker not in etf_data:
                continue
            d = etf_data[ticker]

            if d["aum_b"]:
                total_aum += d["aum_b"]
                valid_aum_count += 1

            if d["flow_7d_b"] is not None:
                total_flow += d["flow_7d_b"]
                flow_count += 1

        # 테마 순유입률 계산
        flow_pct = (total_flow / total_aum * 100) if (total_aum > 0 and flow_count > 0) else None

        # 상태 판정
        if flow_pct is None:
            status = "⚪ 집계 중"
        elif flow_pct > 5:
            status = "🟢 강한 유입"
        elif flow_pct > 1:
            status = "🟢 유입"
        elif flow_pct < -5:
            status = "🔴 강한 유출"
        elif flow_pct < -1:
            status = "🔴 유출"
        else:
            status = "⚪ 중립"

        theme_flows[theme_name] = {
            "total_aum_b": round(total_aum, 1),
            "flow_7d_b": round(total_flow, 2) if flow_count > 0 else None,
            "flow_pct": round(flow_pct, 2) if flow_pct is not None else None,
            "status": status,
            "etfs": [t for t in tickers if t in etf_data],
        }

    return theme_flows


# ─── 직접 실행하면 테스트 ───
if __name__ == "__main__":
    print("=" * 50)
    print("  ETF 자금 흐름 테스트")
    print("=" * 50)

    etf_data = collect_etf_flows()
    theme_flows = get_theme_flows(etf_data)

    print("\n" + "=" * 50)
    print("  테마별 실제 자금 흐름")
    print("=" * 50)
    for theme, data in theme_flows.items():
        flow_str = f"{data['flow_7d_b']:+.2f}B ({data['flow_pct']:+.1f}%)" if data["flow_7d_b"] is not None else "집계 중"
        print(f"  {theme:14s} AUM: ${data['total_aum_b']:6.1f}B  흐름: {flow_str}  {data['status']}")
