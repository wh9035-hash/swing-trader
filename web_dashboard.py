"""
웹 대시보드 (web_dashboard.py)
================================
분석 결과를 HTML 파일로 렌더링해서 브라우저로 연다.

[흐름도]
  collector.collect_all()  →  데이터 수집
      ↓
  analyzer.analyze_all()   →  기술적 분석
      ↓
  JSON 직렬화             →  분석 결과 + 가격 히스토리를 JSON으로
      ↓
  HTML 템플릿에 삽입       →  TailwindCSS + Chart.js로 렌더링
      ↓
  data/dashboard.html 저장 →  webbrowser.open()으로 자동 오픈

[사용법]
  python web_dashboard.py           # 전체 실행 (수집→분석→AI→HTML)
  python web_dashboard.py --no-ai   # AI 분석 없이 (API 비용 절약)
"""
import argparse
import json
import sys
import os
import webbrowser
from datetime import datetime
from pathlib import Path

# Windows 콘솔 UTF-8 강제 설정
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from config import DATA_DIR

import numpy as np
import pandas as pd


class _NumpyEncoder(json.JSONEncoder):
    """numpy/pandas 타입을 JSON으로 변환하는 인코더."""
    def default(self, obj):
        if isinstance(obj, (np.bool_,)):
            return bool(obj)
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        return super().default(obj)


def _extract_price_history(all_data: dict) -> dict:
    """
    수집된 DataFrame에서 종목별 가격 히스토리를 추출한다.
    차트용으로 날짜 + 종가 + 거래량만 뽑는다.

    반환:
      {"NVDA": {"dates": [...], "closes": [...], "volumes": [...]}, ...}
    """
    history = {}
    for theme_name, ticker_data in all_data.items():
        if theme_name == "_benchmark":
            # 벤치마크도 포함
            for ticker, df in ticker_data.items():
                if df.empty:
                    continue
                history[ticker] = _df_to_history(df)
            continue
        for ticker, df in ticker_data.items():
            if df.empty or ticker in history:
                continue
            history[ticker] = _df_to_history(df)
    return history


def _df_to_history(df: pd.DataFrame) -> dict:
    """DataFrame → {"dates": [...], "closes": [...], "volumes": [...]}"""
    dates = [str(d.date()) if hasattr(d, 'date') else str(d) for d in df.index]
    closes = [round(float(c), 2) for c in df["Close"]]
    volumes = [int(v) for v in df["Volume"]]
    # 20일, 50일 이동평균도 미리 계산
    close_series = df["Close"].astype(float)
    ma20 = close_series.rolling(20).mean()
    ma50 = close_series.rolling(50).mean()
    ma20_list = [round(float(v), 2) if not pd.isna(v) else None for v in ma20]
    ma50_list = [round(float(v), 2) if not pd.isna(v) else None for v in ma50]
    return {
        "dates": dates,
        "closes": closes,
        "volumes": volumes,
        "ma20": ma20_list,
        "ma50": ma50_list,
    }


def _compute_theme_rotation(all_data: dict) -> dict:
    """
    테마별 날짜별 누적 수익률을 계산한다. (순환 차트용)

    [방법]
      각 테마의 종목들 → 날짜별 평균 종가 계산
      → 첫날 = 100으로 인덱싱
      → 시간이 지남에 따라 각 테마가 얼마나 올랐는지/떨어졌는지 한눈에 비교

    반환:
      {
        "dates": ["2024-11-01", "2024-11-04", ...],
        "themes": {
          "AI/반도체":  [100.0, 101.2, 99.8, ...],
          "금/은":      [100.0, 100.5, 102.1, ...],
          "SPY(S&P500)": [100.0, 100.3, 99.5, ...],  ← 벤치마크 비교용
          ...
        }
      }
    """
    # 1. 모든 날짜 수집
    all_dates = set()
    theme_closes = {}  # theme_name → {date_str → [close1, close2, ...]}

    for theme_name, ticker_data in all_data.items():
        if theme_name == "_benchmark":
            continue
        closes_by_date = {}
        for ticker, df in ticker_data.items():
            if df.empty:
                continue
            for date_idx, row in df.iterrows():
                date_str = str(date_idx.date()) if hasattr(date_idx, 'date') else str(date_idx)
                all_dates.add(date_str)
                if date_str not in closes_by_date:
                    closes_by_date[date_str] = []
                closes_by_date[date_str].append(float(row["Close"]))
        theme_closes[theme_name] = closes_by_date

    sorted_dates = sorted(all_dates)

    # 2. 테마별 날짜별 평균가 → 누적 수익률 계산
    result_themes = {}
    for theme_name, closes_by_date in theme_closes.items():
        # 날짜별 평균가 리스트 (없는 날은 None)
        daily_avgs = [
            sum(closes_by_date[d]) / len(closes_by_date[d]) if d in closes_by_date else None
            for d in sorted_dates
        ]

        # None 구간을 이전 값으로 채우기 (forward fill)
        filled = []
        last = None
        for v in daily_avgs:
            if v is not None:
                last = v
            filled.append(last)

        # 첫 유효값 = 100으로 인덱싱
        base = next((v for v in filled if v is not None), None)
        if base and base > 0:
            result_themes[theme_name] = [
                round((v / base) * 100, 2) if v is not None else None
                for v in filled
            ]

    # 3. SPY 벤치마크 추가
    if "_benchmark" in all_data:
        for ticker, df in all_data["_benchmark"].items():
            if df.empty:
                continue
            spy_by_date = {}
            for date_idx, row in df.iterrows():
                date_str = str(date_idx.date()) if hasattr(date_idx, 'date') else str(date_idx)
                spy_by_date[date_str] = float(row["Close"])

            spy_vals = [spy_by_date.get(d) for d in sorted_dates]
            base = next((v for v in spy_vals if v is not None), None)
            if base and base > 0:
                result_themes["SPY(S&P500)"] = [
                    round((v / base) * 100, 2) if v is not None else None
                    for v in spy_vals
                ]

    return {"dates": sorted_dates, "themes": result_themes}


def _compute_theme_verdict(theme: dict) -> dict:
    """
    테마의 종목 지표들을 종합해서 롱/숏 통계 분석을 한다.

    [분석 항목] (각 항목 -2 ~ +2 점)
      1. RSI 평균 위치: <30 강한롱(+2), 30~45 롱(+1), 55~70 숏(-1), >70 강한숏(-2)
      2. MA20 위 종목 비율: >70% 롱(+1), <30% 숏(-1)
      3. MA50 위 종목 비율: >70% 롱(+1), <30% 숏(-1)
      4. 자금흐름 점수: >0.5 강한유입(+2), >0 유입(+1), <0 유출(-1), <-0.5 강한유출(-2)
      5. 1주 수익률 추세: >3% 강한롱(+2), >0 롱(+1), <0 숏(-1), <-3% 강한숏(-2)
      6. 거래량 트렌드: 가격↑+거래량↑ = 강한롱(+1), 가격↓+거래량↑ = 강한숏(-1)

    총점: -12 ~ +12
      +6 이상: 강한 롱
      +3 ~ +5: 롱
      -2 ~ +2: 중립
      -5 ~ -3: 숏
      -6 이하: 강한 숏
    """
    stocks = theme.get("stocks", {})
    if not stocks:
        return {"verdict": "데이터 없음", "score": 0, "details": [], "color": "slate"}

    details = []
    total_score = 0

    # 종목별 데이터 수집
    rsis = [s["rsi"] for s in stocks.values() if s.get("rsi") is not None]
    above_ma20 = [s["above_ma20"] for s in stocks.values() if s.get("above_ma20") is not None]
    above_ma50 = [s["above_ma50"] for s in stocks.values() if s.get("above_ma50") is not None]
    returns_1w = [s["return_1w"] for s in stocks.values() if s.get("return_1w") is not None]
    money_flows = [s["money_flow_score"] for s in stocks.values()]
    vol_ratios = [s["volume_ratio"] for s in stocks.values()]
    returns_1d = [s["return_1d"] for s in stocks.values() if s.get("return_1d") is not None]

    # 1. RSI 평균
    if rsis:
        avg_rsi = sum(rsis) / len(rsis)
        if avg_rsi < 30:
            score = 2
            text = f"RSI 평균 {avg_rsi:.0f} → 과매도 (강한 반등 가능)"
        elif avg_rsi < 45:
            score = 1
            text = f"RSI 평균 {avg_rsi:.0f} → 약세 구간 (반등 가능)"
        elif avg_rsi > 70:
            score = -2
            text = f"RSI 평균 {avg_rsi:.0f} → 과매수 (하락 가능)"
        elif avg_rsi > 55:
            score = -1
            text = f"RSI 평균 {avg_rsi:.0f} → 강세 구간 (과열 주의)"
        else:
            score = 0
            text = f"RSI 평균 {avg_rsi:.0f} → 중립"
        total_score += score
        details.append({"text": text, "score": score})

    # 2. MA20 위 종목 비율
    if above_ma20:
        ratio = sum(1 for x in above_ma20 if x) / len(above_ma20)
        if ratio >= 0.7:
            score = 1
            text = f"MA20 위 {ratio*100:.0f}% → 단기 상승 추세"
        elif ratio <= 0.3:
            score = -1
            text = f"MA20 위 {ratio*100:.0f}% → 단기 하락 추세"
        else:
            score = 0
            text = f"MA20 위 {ratio*100:.0f}% → 혼조"
        total_score += score
        details.append({"text": text, "score": score})

    # 3. MA50 위 종목 비율
    if above_ma50:
        ratio = sum(1 for x in above_ma50 if x) / len(above_ma50)
        if ratio >= 0.7:
            score = 1
            text = f"MA50 위 {ratio*100:.0f}% → 중기 상승 추세"
        elif ratio <= 0.3:
            score = -1
            text = f"MA50 위 {ratio*100:.0f}% → 중기 하락 추세"
        else:
            score = 0
            text = f"MA50 위 {ratio*100:.0f}% → 혼조"
        total_score += score
        details.append({"text": text, "score": score})

    # 4. 자금흐름
    avg_flow = theme.get("money_flow_score", 0)
    if avg_flow > 0.5:
        score = 2
        text = f"자금흐름 {avg_flow:+.2f} → 강한 유입"
    elif avg_flow > 0:
        score = 1
        text = f"자금흐름 {avg_flow:+.2f} → 유입"
    elif avg_flow < -0.5:
        score = -2
        text = f"자금흐름 {avg_flow:+.2f} → 강한 유출"
    elif avg_flow < 0:
        score = -1
        text = f"자금흐름 {avg_flow:+.2f} → 유출"
    else:
        score = 0
        text = f"자금흐름 {avg_flow:+.2f} → 중립"
    total_score += score
    details.append({"text": text, "score": score})

    # 5. 1주 수익률 추세
    avg_ret = theme.get("avg_return_1w", 0)
    if avg_ret > 3:
        score = 2
        text = f"1주 수익률 {avg_ret:+.2f}% → 강한 상승"
    elif avg_ret > 0:
        score = 1
        text = f"1주 수익률 {avg_ret:+.2f}% → 상승"
    elif avg_ret < -3:
        score = -2
        text = f"1주 수익률 {avg_ret:+.2f}% → 강한 하락"
    elif avg_ret < 0:
        score = -1
        text = f"1주 수익률 {avg_ret:+.2f}% → 하락"
    else:
        score = 0
        text = f"1주 수익률 {avg_ret:+.2f}% → 보합"
    total_score += score
    details.append({"text": text, "score": score})

    # 6. 거래량 + 가격 방향 일치성
    if returns_1d and vol_ratios:
        avg_vol = sum(vol_ratios) / len(vol_ratios)
        avg_ret_1d = sum(returns_1d) / len(returns_1d)
        if avg_vol > 1.5 and avg_ret_1d > 0:
            score = 1
            text = f"거래량 {avg_vol:.1f}x + 양봉 → 매수세 강함"
        elif avg_vol > 1.5 and avg_ret_1d < 0:
            score = -1
            text = f"거래량 {avg_vol:.1f}x + 음봉 → 매도세 강함"
        else:
            score = 0
            text = f"거래량 {avg_vol:.1f}x → 특이사항 없음"
        total_score += score
        details.append({"text": text, "score": score})

    # 최종 판정
    if total_score >= 6:
        verdict = "강한 롱"
        color = "green"
    elif total_score >= 3:
        verdict = "롱"
        color = "green"
    elif total_score <= -6:
        verdict = "강한 숏"
        color = "red"
    elif total_score <= -3:
        verdict = "숏"
        color = "red"
    else:
        verdict = "중립 (관망)"
        color = "yellow"

    return {
        "verdict": verdict,
        "score": total_score,
        "max_score": 12,
        "details": details,
        "color": color,
    }


def _load_trade_etfs() -> dict:
    """themes.json에서 테마별 트레이딩 ETF 목록을 읽어온다."""
    from config import THEMES_FILE
    with open(THEMES_FILE, "r", encoding="utf-8") as f:
        themes = json.load(f)["themes"]
    result = {}
    for name, data in themes.items():
        if data.get("trade_etf"):
            result[name] = data["trade_etf"]
    return result


def _build_html(analysis: dict, price_history: dict,
                ai_text: str | None = None, theme_flows: dict | None = None,
                macro_data: dict | None = None, macro_impact: dict | None = None,
                theme_rotation: dict | None = None) -> str:
    """
    분석 결과를 HTML 문자열로 변환한다.

    매개변수:
      analysis: analyzer.analyze_all()의 반환값
      price_history: 종목별 가격 히스토리 {"NVDA": {"dates":[...], "closes":[...]}, ...}
      ai_text: AI 분석 텍스트 (없으면 생략)
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # 테마별 통계 분석 (롱/숏 판정)
    verdicts = {}
    for theme in analysis["ranking"]:
        verdicts[theme["theme_name"]] = _compute_theme_verdict(theme)

    # JSON 직렬화
    data_json = json.dumps(analysis, ensure_ascii=False, cls=_NumpyEncoder)
    history_json = json.dumps(price_history, ensure_ascii=False, cls=_NumpyEncoder)
    ai_json = json.dumps(ai_text, ensure_ascii=False) if ai_text else "null"
    trade_etfs = _load_trade_etfs()
    trade_etf_json = json.dumps(trade_etfs, ensure_ascii=False)
    verdicts_json = json.dumps(verdicts, ensure_ascii=False, cls=_NumpyEncoder)
    flows_json = json.dumps(theme_flows or {}, ensure_ascii=False, cls=_NumpyEncoder)
    macro_json = json.dumps(macro_data or {}, ensure_ascii=False, cls=_NumpyEncoder)
    macro_impact_json = json.dumps(macro_impact or {}, ensure_ascii=False, cls=_NumpyEncoder)
    rotation_json = json.dumps(theme_rotation or {}, ensure_ascii=False, cls=_NumpyEncoder)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Swing Trader Dashboard</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        body {{ background: #0f172a; color: #e2e8f0; }}
        .card {{ background: #1e293b; border-radius: 12px; padding: 16px; }}
        .green {{ color: #22c55e; }}
        .red {{ color: #ef4444; }}
        .yellow {{ color: #eab308; }}
        .dim {{ color: #64748b; }}
        details summary {{ cursor: pointer; list-style: none; }}
        details summary::-webkit-details-marker {{ display: none; }}
        .stock-row {{ cursor: pointer; transition: background 0.15s; }}
        .stock-row:hover {{ background: rgba(51, 65, 85, 0.5); }}
        .stock-row.active {{ background: rgba(6, 182, 212, 0.15); border-left: 3px solid #06b6d4; }}
        .score-bar {{ height: 8px; border-radius: 4px; background: #334155; overflow: hidden; }}
        .score-fill {{ height: 100%; border-radius: 4px; transition: width 0.3s; }}
        /* 오른쪽 패널 sticky */
        @media (min-width: 1024px) {{
            .right-panel {{ position: sticky; top: 16px; max-height: calc(100vh - 32px); overflow-y: auto; }}
            .right-panel::-webkit-scrollbar {{ width: 4px; }}
            .right-panel::-webkit-scrollbar-thumb {{ background: #334155; border-radius: 4px; }}
        }}
    </style>
</head>
<body class="min-h-screen p-3 lg:p-6">

<!-- 헤더 (전체 폭) -->
<div class="max-w-[1920px] mx-auto mb-4">
    <div class="card text-center py-3">
        <h1 class="text-2xl font-bold text-cyan-400">Swing Trader</h1>
        <p class="text-slate-400 text-sm">테마별 자금 흐름 추적 &mdash; "지금 돈이 어디로 몰리고 있는가?"</p>
        <p class="text-slate-500 text-xs mt-1">업데이트: {now}</p>
    </div>
</div>

<!-- 테마 순환 차트 (전체 폭) -->
<div class="max-w-[1920px] mx-auto mb-4">
    <div class="card">
        <div class="flex flex-wrap justify-between items-center mb-3 gap-2">
            <div>
                <h2 class="text-lg font-bold text-cyan-400">📈 테마 순환 차트</h2>
                <p class="text-slate-400 text-xs mt-0.5">시작일=100 기준 누적 수익률 — 어떤 테마가 뜨고 지는지 한눈에</p>
            </div>
            <div class="flex gap-2 flex-wrap">
                <button onclick="rotationSelectAll()" class="text-xs px-3 py-1 bg-slate-700 hover:bg-slate-600 rounded">전체 선택</button>
                <button onclick="rotationSelectNone()" class="text-xs px-3 py-1 bg-slate-700 hover:bg-slate-600 rounded">전체 해제</button>
                <button onclick="rotationSelectTop5()" class="text-xs px-3 py-1 bg-cyan-800 hover:bg-cyan-700 rounded text-cyan-200">상위 5개만</button>
                <button onclick="rotationSelectBottom5()" class="text-xs px-3 py-1 bg-red-900 hover:bg-red-800 rounded text-red-200">하위 5개만</button>
            </div>
        </div>
        <div style="position:relative; height:340px;"><canvas id="rotation-chart"></canvas></div>
    </div>
</div>

<!-- 2단 레이아웃 -->
<div class="max-w-[1920px] mx-auto grid grid-cols-1 lg:grid-cols-12 gap-4">

    <!-- ========== 왼쪽 패널 (7칸): 데이터 테이블 ========== -->
    <div class="lg:col-span-7 space-y-4">

        <!-- 벤치마크 -->
        <div id="benchmark-card" class="card"></div>

        <!-- 매크로 지표 -->
        <div class="card">
            <h2 class="text-lg font-bold text-amber-400 mb-1">🌐 매크로 지표</h2>
            <p class="text-slate-400 text-xs mb-3">시장 전체에 영향을 주는 거시경제 지표 — 롱/숏 판단 전 반드시 확인</p>
            <div id="macro-cards" class="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-2 mb-3"></div>
            <div id="macro-impact-table" class="overflow-x-auto">
                <p class="text-slate-500 text-xs font-bold mb-1">📊 매크로 영향도 (테마별)</p>
                <table class="w-full text-xs">
                    <thead>
                        <tr class="border-b border-slate-700 text-slate-400">
                            <th class="py-1 px-2 text-left">테마</th>
                            <th class="py-1 px-2 text-center">매크로 점수</th>
                            <th class="py-1 px-2 text-left">경고</th>
                            <th class="py-1 px-2 text-left">수혜</th>
                        </tr>
                    </thead>
                    <tbody id="macro-impact-body"></tbody>
                </table>
            </div>
        </div>

        <!-- 모멘텀 랭킹 -->
        <div class="card">
            <h2 class="text-lg font-bold text-cyan-400 mb-3">📊 테마 모멘텀 랭킹</h2>
            <div class="overflow-x-auto">
                <table class="w-full text-xs">
                    <thead>
                        <tr class="border-b border-slate-600 text-slate-400">
                            <th class="py-1.5 px-2 text-left">#</th>
                            <th class="py-1.5 px-2 text-left">테마</th>
                            <th class="py-1.5 px-2 text-right">1일</th>
                            <th class="py-1.5 px-2 text-right">1주</th>
                            <th class="py-1.5 px-2 text-right">1달</th>
                            <th class="py-1.5 px-2 text-center">자금흐름</th>
                            <th class="py-1.5 px-2 text-right">점수</th>
                            <th class="py-1.5 px-2 text-center">판정</th>
                        </tr>
                    </thead>
                    <tbody id="ranking-body"></tbody>
                </table>
            </div>
        </div>

        <!-- 유입/유출 Top 3 -->
        <div class="grid grid-cols-2 gap-3">
            <div class="card">
                <h2 class="text-sm font-bold text-green-400 mb-2">🟢 유입 Top 3</h2>
                <div id="inflow-list"></div>
            </div>
            <div class="card">
                <h2 class="text-sm font-bold text-red-400 mb-2">🔴 유출 Top 3</h2>
                <div id="outflow-list"></div>
            </div>
        </div>

        <!-- 주요 시그널 -->
        <div class="card">
            <h2 class="text-lg font-bold text-yellow-400 mb-3">🎯 주요 시그널</h2>
            <div class="overflow-x-auto">
                <table class="w-full text-xs">
                    <thead>
                        <tr class="border-b border-slate-600 text-slate-400">
                            <th class="py-1.5 px-2 text-left">테마</th>
                            <th class="py-1.5 px-2 text-left">종목</th>
                            <th class="py-1.5 px-2 text-right">가격</th>
                            <th class="py-1.5 px-2 text-right">RSI</th>
                            <th class="py-1.5 px-2 text-right">1일</th>
                            <th class="py-1.5 px-2 text-right">1주</th>
                            <th class="py-1.5 px-2 text-right">거래량</th>
                            <th class="py-1.5 px-2 text-center">시그널</th>
                        </tr>
                    </thead>
                    <tbody id="signals-body"></tbody>
                </table>
                <p id="no-signals" class="text-slate-500 text-center py-3 hidden text-sm">시그널 없음 — 모든 종목이 관망 상태</p>
            </div>
        </div>

        <!-- 롱/숏 분석 + ETF -->
        <div class="card">
            <h2 class="text-lg font-bold text-orange-400 mb-2">⚡ 롱/숏 분석 &amp; 트레이딩 ETF</h2>
            <p class="text-slate-400 text-xs mb-3">통계 기반 판정 + 매매 가능 ETF</p>
            <div id="trade-analysis" class="space-y-3"></div>
        </div>

        <!-- ETF 실제 자금 흐름 -->
        <div class="card">
            <h2 class="text-lg font-bold text-teal-400 mb-1">💵 ETF 실제 자금 흐름</h2>
            <p class="text-slate-400 text-xs mb-3">기관이 ETF에 실제로 넣은/뺀 돈 (AUM 변화 기반) — 매일 실행할수록 정확해짐</p>
            <div class="overflow-x-auto">
                <table class="w-full text-xs">
                    <thead>
                        <tr class="border-b border-slate-600 text-slate-400">
                            <th class="py-1.5 px-2 text-left">테마</th>
                            <th class="py-1.5 px-2 text-right">AUM 규모</th>
                            <th class="py-1.5 px-2 text-right">순유입 ($B)</th>
                            <th class="py-1.5 px-2 text-right">유입률 (%)</th>
                            <th class="py-1.5 px-2 text-center">상태</th>
                        </tr>
                    </thead>
                    <tbody id="etf-flow-body"></tbody>
                </table>
            </div>
            <p id="etf-flow-note" class="text-slate-500 text-xs mt-2">* 첫 실행 시 기준값 저장. 다음 실행부터 흐름 표시.</p>
        </div>

        <!-- AI 분석 -->
        <div id="ai-section" class="card hidden">
            <h2 class="text-lg font-bold text-purple-400 mb-3">🤖 Claude AI 분석</h2>
            <div id="ai-content" class="prose prose-invert max-w-none text-slate-300 leading-relaxed text-sm"></div>
        </div>

    </div>

    <!-- ========== 오른쪽 패널 (5칸): 차트 + 종목 상세 ========== -->
    <div class="lg:col-span-5 right-panel space-y-4">

        <!-- 차트 영역 (기본: 안내 메시지 / 종목 선택 시: 차트) -->
        <div id="chart-section" class="card">
            <div id="chart-placeholder" class="text-center py-12">
                <p class="text-slate-500 text-lg">📈</p>
                <p class="text-slate-500 text-sm mt-2">왼쪽에서 종목을 클릭하면<br>여기에 차트가 표시됩니다</p>
            </div>
            <div id="chart-content" class="hidden">
                <div class="flex justify-between items-center mb-3">
                    <h2 id="chart-title" class="text-lg font-bold text-cyan-400"></h2>
                    <button onclick="closeChart()" class="text-slate-400 hover:text-white text-lg px-2">&times;</button>
                </div>
                <div id="chart-info" class="flex flex-wrap gap-2 text-xs mb-3"></div>
                <div style="position:relative; height:280px;"><canvas id="price-chart"></canvas></div>
                <div style="position:relative; height:50px;" class="mt-1"><canvas id="volume-chart"></canvas></div>
            </div>
        </div>

        <!-- 종목 AI 분석 + 뉴스 (종목 클릭 시 표시) -->
        <div id="stock-ai-section" class="card hidden">
            <h2 class="text-lg font-bold text-purple-400 mb-3">🤖 <span id="stock-ai-title">AI 분석</span></h2>
            <div id="stock-ai-loading" class="text-center py-8 text-slate-400">
                <div class="text-2xl mb-2">⏳</div>
                <p class="text-sm">뉴스 + 지표 분석 중...</p>
            </div>
            <div id="stock-ai-content" class="hidden">
                <div id="stock-news-list" class="mb-4"></div>
                <div id="stock-ai-text" class="text-slate-300 text-sm leading-relaxed"></div>
            </div>
        </div>

        <!-- 테마별 종목 -->
        <div class="card">
            <h2 class="text-lg font-bold text-slate-300 mb-2">📋 테마별 종목</h2>
            <p class="text-slate-500 text-xs mb-3">테마를 펼치고 종목을 클릭하세요</p>
            <div id="all-stocks"></div>
        </div>

    </div>

</div>

<!-- 푸터 -->
<div class="max-w-[1920px] mx-auto text-center text-slate-600 text-xs py-4 mt-4">
    * 투자는 본인 책임입니다. 이 데이터는 참고용입니다.
</div>

<script>
// ─── 데이터 ───
const DATA = {data_json};
const HISTORY = {history_json};
const AI_TEXT = {ai_json};
const TRADE_ETFS = {trade_etf_json};
const VERDICTS = {verdicts_json};
const THEME_FLOWS = {flows_json};
const MACRO = {macro_json};
const MACRO_IMPACT = {macro_impact_json};
const ROTATION = {rotation_json};

let priceChartInstance = null;
let volumeChartInstance = null;

// ─── 유틸리티 ───
function colorValue(val, suffix = '%') {{
    if (val === null || val === undefined) return '<span class="dim">N/A</span>';
    if (val > 0) return `<span class="green">+${{val.toFixed(2)}}${{suffix}}</span>`;
    if (val < 0) return `<span class="red">${{val.toFixed(2)}}${{suffix}}</span>`;
    return `<span class="dim">${{val.toFixed(2)}}${{suffix}}</span>`;
}}
function rsiColor(rsi) {{
    if (rsi === null || rsi === undefined) return '<span class="dim">N/A</span>';
    if (rsi > 70) return `<span class="red">${{rsi.toFixed(1)}}</span>`;
    if (rsi < 30) return `<span class="green">${{rsi.toFixed(1)}}</span>`;
    return `<span class="yellow">${{rsi.toFixed(1)}}</span>`;
}}
function maIcon(above) {{
    return above ? '<span class="green">✓</span>' : '<span class="red">✗</span>';
}}
function verdictBadge(v) {{
    const colors = {{
        green: 'bg-green-900/80 text-green-300 border-green-700',
        red: 'bg-red-900/80 text-red-300 border-red-700',
        yellow: 'bg-yellow-900/80 text-yellow-300 border-yellow-700',
        slate: 'bg-slate-700 text-slate-300 border-slate-600',
    }};
    const c = colors[v.color] || colors.slate;
    return `<span class="px-2 py-0.5 rounded border text-xs font-bold ${{c}}">${{v.verdict}}</span>`;
}}

// ─── 벤치마크 ───
function renderBenchmark() {{
    const b = DATA.benchmark;
    if (!b || !b.price) return;
    document.getElementById('benchmark-card').innerHTML = `
        <h2 class="text-lg font-bold text-blue-400 mb-2">📌 벤치마크 (S&P 500)</h2>
        <div class="flex flex-wrap gap-6 text-sm">
            <div><span class="text-slate-400">SPY</span> <span class="font-bold text-lg cursor-pointer hover:text-cyan-400" onclick="showChart('SPY',null)">$${{b.price.toFixed(2)}}</span></div>
            <div><span class="text-slate-400">RSI</span> ${{rsiColor(b.rsi)}}</div>
            <div><span class="text-slate-400">1일</span> ${{colorValue(b.return_1d)}}</div>
            <div><span class="text-slate-400">1주</span> ${{colorValue(b.return_1w)}}</div>
            <div><span class="text-slate-400">1달</span> ${{colorValue(b.return_1m)}}</div>
            <div><span class="text-slate-400">시그널</span> ${{b.signal}}</div>
        </div>
    `;
}}

// ─── 랭킹 테이블 ───
function renderRanking() {{
    const tbody = document.getElementById('ranking-body');
    let html = '';
    DATA.ranking.forEach((theme, i) => {{
        const v = VERDICTS[theme.theme_name];
        const bgClass = i % 2 === 0 ? 'bg-slate-800/30' : '';
        html += `<tr class="${{bgClass}} hover:bg-slate-700/50 transition">
            <td class="py-2 px-3 font-bold">${{theme.rank}}</td>
            <td class="py-2 px-3 font-bold">${{theme.theme_name}}</td>
            <td class="py-2 px-3 text-right">${{colorValue(theme.avg_return_1d)}}</td>
            <td class="py-2 px-3 text-right">${{colorValue(theme.avg_return_1w)}}</td>
            <td class="py-2 px-3 text-right">${{colorValue(theme.avg_return_1m)}}</td>
            <td class="py-2 px-3 text-center">${{theme.flow_status}}</td>
            <td class="py-2 px-3 text-right">${{theme.money_flow_score}}</td>
            <td class="py-2 px-3 text-center">${{v ? verdictBadge(v) : ''}}</td>
        </tr>`;
    }});
    tbody.innerHTML = html;
}}

// ─── 자금 유입/유출 Top 3 ───
function renderTopMovers() {{
    const ranking = DATA.ranking;
    let inflowHtml = '';
    ranking.slice(0, 3).forEach((t, i) => {{
        inflowHtml += `<div class="flex justify-between items-center py-2 ${{i < 2 ? 'border-b border-slate-700' : ''}}">
            <span class="font-bold">${{t.theme_name}}</span>
            <div class="flex gap-4">
                <span>${{colorValue(t.avg_return_1w)}}</span>
                <span class="text-xs">${{t.flow_status}}</span>
            </div>
        </div>`;
    }});
    document.getElementById('inflow-list').innerHTML = inflowHtml;

    let outflowHtml = '';
    ranking.slice(-3).reverse().forEach((t, i) => {{
        outflowHtml += `<div class="flex justify-between items-center py-2 ${{i < 2 ? 'border-b border-slate-700' : ''}}">
            <span class="font-bold">${{t.theme_name}}</span>
            <div class="flex gap-4">
                <span>${{colorValue(t.avg_return_1w)}}</span>
                <span class="text-xs">${{t.flow_status}}</span>
            </div>
        </div>`;
    }});
    document.getElementById('outflow-list').innerHTML = outflowHtml;
}}

// ─── 주요 시그널 ───
function renderSignals() {{
    const tbody = document.getElementById('signals-body');
    let html = '';
    let count = 0;
    DATA.ranking.forEach(theme => {{
        Object.entries(theme.stocks).forEach(([ticker, stock]) => {{
            if (stock.signal.includes('관망')) return;
            count++;
            html += `<tr class="stock-row border-b border-slate-800" onclick="showChart('${{ticker}}','${{theme.theme_name}}')">
                <td class="py-2 px-3">${{theme.theme_name}}</td>
                <td class="py-2 px-3 font-bold text-cyan-400">${{ticker}}</td>
                <td class="py-2 px-3 text-right">$${{stock.price.toFixed(2)}}</td>
                <td class="py-2 px-3 text-right">${{rsiColor(stock.rsi)}}</td>
                <td class="py-2 px-3 text-right">${{colorValue(stock.return_1d)}}</td>
                <td class="py-2 px-3 text-right">${{colorValue(stock.return_1w)}}</td>
                <td class="py-2 px-3 text-right">${{stock.volume_ratio.toFixed(1)}}x</td>
                <td class="py-2 px-3 text-center">${{stock.signal}}</td>
            </tr>`;
        }});
    }});
    if (count === 0) {{
        document.getElementById('no-signals').classList.remove('hidden');
    }} else {{
        tbody.innerHTML = html;
    }}
}}

// ─── 종목 차트 (핵심!) ───
function showChart(ticker, themeName) {{
    const h = HISTORY[ticker];
    if (!h) return;

    // 차트 보이기 (placeholder 숨기고 content 표시)
    document.getElementById('chart-placeholder').classList.add('hidden');
    document.getElementById('chart-content').classList.remove('hidden');
    // 모바일에서만 스크롤 (데스크톱은 sticky라 필요없음)
    if (window.innerWidth < 1024) {{
        document.getElementById('chart-section').scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }}

    // 종목 정보 찾기
    let stockData = null;
    if (ticker === 'SPY') {{
        stockData = DATA.benchmark;
    }} else {{
        DATA.ranking.forEach(theme => {{
            if (theme.stocks[ticker]) stockData = theme.stocks[ticker];
        }});
    }}

    // 타이틀
    document.getElementById('chart-title').textContent =
        `${{ticker}}${{themeName ? ' (' + themeName + ')' : ''}}`;

    // 종목 정보 카드
    if (stockData) {{
        document.getElementById('chart-info').innerHTML = `
            <div class="bg-slate-800 rounded px-3 py-1">가격 <span class="font-bold">$${{stockData.price.toFixed(2)}}</span></div>
            <div class="bg-slate-800 rounded px-3 py-1">RSI ${{rsiColor(stockData.rsi)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">MA20 ${{maIcon(stockData.above_ma20)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">MA50 ${{maIcon(stockData.above_ma50)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">1일 ${{colorValue(stockData.return_1d)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">1주 ${{colorValue(stockData.return_1w)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">1달 ${{colorValue(stockData.return_1m)}}</div>
            <div class="bg-slate-800 rounded px-3 py-1">거래량 ${{stockData.volume_ratio.toFixed(1)}}x</div>
            <div class="bg-slate-800 rounded px-3 py-1">${{stockData.signal}}</div>
        `;
    }}

    // 이전 차트 파괴
    if (priceChartInstance) priceChartInstance.destroy();
    if (volumeChartInstance) volumeChartInstance.destroy();

    // 날짜 라벨 (MM/DD 형식)
    const labels = h.dates.map(d => {{
        const parts = d.split('-');
        return parts[1] + '/' + parts[2];
    }});

    // ─── 가격 차트 (종가 + MA20 + MA50) ───
    const priceCtx = document.getElementById('price-chart').getContext('2d');
    const datasets = [
        {{
            label: ticker + ' 종가',
            data: h.closes,
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.1)',
            borderWidth: 2,
            fill: true,
            pointRadius: 0,
            tension: 0.1,
        }}
    ];
    // MA20
    if (h.ma20) {{
        datasets.push({{
            label: 'MA20',
            data: h.ma20,
            borderColor: '#f59e0b',
            borderWidth: 1.5,
            borderDash: [4, 4],
            pointRadius: 0,
            fill: false,
        }});
    }}
    // MA50
    if (h.ma50) {{
        datasets.push({{
            label: 'MA50',
            data: h.ma50,
            borderColor: '#ef4444',
            borderWidth: 1.5,
            borderDash: [8, 4],
            pointRadius: 0,
            fill: false,
        }});
    }}

    priceChartInstance = new Chart(priceCtx, {{
        type: 'line',
        data: {{ labels, datasets }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            interaction: {{ mode: 'index', intersect: false }},
            plugins: {{
                legend: {{ labels: {{ color: '#94a3b8', font: {{ size: 11 }} }} }},
                tooltip: {{
                    callbacks: {{
                        label: ctx => `${{ctx.dataset.label}}: $${{ctx.parsed.y.toFixed(2)}}`
                    }}
                }}
            }},
            scales: {{
                x: {{ grid: {{ color: 'rgba(100,116,139,0.15)' }}, ticks: {{ color: '#64748b', maxTicksLimit: 12 }} }},
                y: {{ grid: {{ color: 'rgba(100,116,139,0.15)' }}, ticks: {{ color: '#94a3b8', callback: v => '$' + v }} }}
            }}
        }}
    }});

    // ─── 거래량 차트 ───
    const volCtx = document.getElementById('volume-chart').getContext('2d');
    const volColors = h.closes.map((c, i) => {{
        if (i === 0) return 'rgba(100,116,139,0.5)';
        return c >= h.closes[i-1] ? 'rgba(34,197,94,0.5)' : 'rgba(239,68,68,0.5)';
    }});

    volumeChartInstance = new Chart(volCtx, {{
        type: 'bar',
        data: {{
            labels,
            datasets: [{{
                label: '거래량',
                data: h.volumes,
                backgroundColor: volColors,
                borderWidth: 0,
            }}]
        }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            plugins: {{ legend: {{ display: false }} }},
            scales: {{
                x: {{ display: false }},
                y: {{ display: false }}
            }}
        }}
    }});

    // active 표시
    document.querySelectorAll('.stock-row').forEach(r => r.classList.remove('active'));
    document.querySelectorAll(`.stock-row[onclick*="'${{ticker}}'"]`).forEach(r => r.classList.add('active'));

    // AI 분석 + 뉴스 호출
    fetchStockAnalysis(ticker, stockData);
}}

function closeChart() {{
    document.getElementById('chart-content').classList.add('hidden');
    document.getElementById('chart-placeholder').classList.remove('hidden');
    document.getElementById('stock-ai-section').classList.add('hidden');
    if (priceChartInstance) priceChartInstance.destroy();
    if (volumeChartInstance) volumeChartInstance.destroy();
    priceChartInstance = null;
    volumeChartInstance = null;
    document.querySelectorAll('.stock-row').forEach(r => r.classList.remove('active'));
}}

async function fetchStockAnalysis(ticker, stockData) {{
    const section = document.getElementById('stock-ai-section');
    const loading = document.getElementById('stock-ai-loading');
    const content = document.getElementById('stock-ai-content');

    // 패널 열고 로딩 상태
    document.getElementById('stock-ai-title').textContent = ticker + ' AI 분석';
    section.classList.remove('hidden');
    loading.classList.remove('hidden');
    content.classList.add('hidden');

    try {{
        const res = await fetch(`/api/analyze/${{ticker}}`, {{
            method: 'POST',
            headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{stock_data: stockData || {{}}}})
        }});
        const data = await res.json();

        // 뉴스 목록 렌더링
        let newsHtml = '';
        if (data.news && data.news.length > 0) {{
            newsHtml = '<div class="mb-4"><h3 class="text-xs font-bold text-cyan-400 mb-2">📰 최근 뉴스</h3><ul class="space-y-1.5">';
            data.news.forEach(n => {{
                newsHtml += `<li class="text-xs leading-snug">
                    <a href="${{n.link}}" target="_blank" class="text-slate-300 hover:text-cyan-400 underline-offset-2 hover:underline">${{n.title}}</a>
                    <span class="text-slate-500 ml-1">(${{n.publisher}})</span>
                </li>`;
            }});
            newsHtml += '</ul></div><hr class="border-slate-700 mb-3">';
        }}
        document.getElementById('stock-news-list').innerHTML = newsHtml;

        // AI 분석 텍스트 렌더링
        let aiHtml = (data.analysis || '')
            .replace(/^## (.+)$/gm, '<h3 class="text-sm font-bold text-purple-300 mt-4 mb-1.5">$1</h3>')
            .replace(/^- (.+)$/gm, '<li class="ml-3 mb-1">• $1</li>')
            .replace(/\\*\\*(.+?)\\*\\*/g, '<strong class="text-white">$1</strong>')
            .replace(/\\n/g, '<br>');
        document.getElementById('stock-ai-text').innerHTML = aiHtml;

        loading.classList.add('hidden');
        content.classList.remove('hidden');
    }} catch(e) {{
        loading.innerHTML = '<p class="text-red-400 text-sm">⚠ 분석 실패: 서버 오류</p>';
    }}
}}

// ─── 테마별 종목 (접기/펼치기 + 클릭으로 차트) ───
function renderAllStocks() {{
    const container = document.getElementById('all-stocks');
    let html = '';

    DATA.ranking.forEach(theme => {{
        const stocks = Object.entries(theme.stocks);
        if (stocks.length === 0) return;
        const v = VERDICTS[theme.theme_name];

        html += `<details class="mb-3">
            <summary class="flex justify-between items-center p-3 bg-slate-800/50 rounded-lg hover:bg-slate-700/50 transition">
                <div class="flex items-center gap-3">
                    <span class="font-bold">${{theme.theme_name}}</span>
                    ${{v ? verdictBadge(v) : ''}}
                </div>
                <span class="text-sm text-slate-400">${{stocks.length}}개 종목 ▾</span>
            </summary>
            <div class="mt-2 overflow-x-auto">
                <table class="w-full text-sm">
                    <thead>
                        <tr class="text-slate-500 text-xs">
                            <th class="py-1 px-2 text-left">종목</th>
                            <th class="py-1 px-2 text-right">가격</th>
                            <th class="py-1 px-2 text-right">RSI</th>
                            <th class="py-1 px-2 text-center">MA20</th>
                            <th class="py-1 px-2 text-center">MA50</th>
                            <th class="py-1 px-2 text-right">1일</th>
                            <th class="py-1 px-2 text-right">1주</th>
                            <th class="py-1 px-2 text-right">1달</th>
                            <th class="py-1 px-2 text-right">거래량</th>
                            <th class="py-1 px-2 text-center">시그널</th>
                        </tr>
                    </thead>
                    <tbody>`;

        stocks.forEach(([ticker, s]) => {{
            html += `<tr class="stock-row border-b border-slate-800/50"
                        onclick="showChart('${{ticker}}','${{theme.theme_name}}')">
                <td class="py-1.5 px-2 font-bold text-cyan-400">${{ticker}}</td>
                <td class="py-1.5 px-2 text-right">$${{s.price.toFixed(2)}}</td>
                <td class="py-1.5 px-2 text-right">${{rsiColor(s.rsi)}}</td>
                <td class="py-1.5 px-2 text-center">${{maIcon(s.above_ma20)}}</td>
                <td class="py-1.5 px-2 text-center">${{maIcon(s.above_ma50)}}</td>
                <td class="py-1.5 px-2 text-right">${{colorValue(s.return_1d)}}</td>
                <td class="py-1.5 px-2 text-right">${{colorValue(s.return_1w)}}</td>
                <td class="py-1.5 px-2 text-right">${{colorValue(s.return_1m)}}</td>
                <td class="py-1.5 px-2 text-right">${{s.volume_ratio.toFixed(1)}}x</td>
                <td class="py-1.5 px-2 text-center text-xs">${{s.signal}}</td>
            </tr>`;
        }});

        html += `</tbody></table></div></details>`;
    }});

    container.innerHTML = html;
}}

// ─── 트레이딩 분석 + ETF ───
function renderTradeAnalysis() {{
    const container = document.getElementById('trade-analysis');
    const labelMap = {{
        'long_3x': '롱 3x', 'short_3x': '숏 3x',
        'long_2x': '롱 2x', 'short_2x': '숏 2x',
        'long_1.5x': '롱 1.5x', 'short_1x': '숏 1x',
        'gold_long_2x': '금 롱 2x', 'gold_short_2x': '금 숏 2x',
        'gold_miner_long_2x': '금광주 롱 2x', 'gold_miner_short_2x': '금광주 숏 2x',
        'silver_long_2x': '은 롱 2x', 'silver_short_2x': '은 숏 2x',
        'oil_long_2x': '유가 롱 2x', 'oil_short_2x': '유가 숏 2x',
        'bond_long_3x': '국채 롱 3x', 'bond_short_3x': '국채 숏 3x',
        'bond_long_2x': '국채 롱 2x', 'bond_short_2x': '국채 숏 2x',
    }};

    let html = '';
    DATA.ranking.forEach(theme => {{
        const v = VERDICTS[theme.theme_name];
        const etfs = TRADE_ETFS[theme.theme_name];
        if (!v) return;

        // 스코어 바 계산 (−12 ~ +12 → 0% ~ 100%)
        const pct = ((v.score + v.max_score) / (v.max_score * 2)) * 100;
        const barColor = v.color === 'green' ? '#22c55e' : v.color === 'red' ? '#ef4444' : '#eab308';
        const borderColor = v.color === 'green' ? 'border-green-800' : v.color === 'red' ? 'border-red-800' : 'border-yellow-800';

        // ETF 목록
        let etfHtml = '';
        if (etfs) {{
            // 판정에 따라 추천 ETF 하이라이트
            const isLongVerdict = v.verdict.includes('롱');
            const isShortVerdict = v.verdict.includes('숏');

            Object.entries(etfs).forEach(([key, ticker]) => {{
                if (!ticker) return;
                const label = labelMap[key] || key;
                const isLong = key.includes('long');
                const isRecommended = (isLong && isLongVerdict) || (!isLong && isShortVerdict);
                const badgeColor = isLong ? 'bg-green-900 text-green-300' : 'bg-red-900 text-red-300';
                const highlight = isRecommended ? 'ring-2 ring-cyan-400 bg-slate-700' : '';
                etfHtml += `<div class="flex items-center gap-2 px-2 py-1 rounded ${{highlight}}">
                    <span class="px-2 py-0.5 rounded text-xs ${{badgeColor}}">${{label}}</span>
                    <span class="font-mono font-bold text-cyan-300">${{ticker}}</span>
                    ${{isRecommended ? '<span class="text-cyan-400 text-xs">← 추천</span>' : ''}}
                </div>`;
            }});
        }} else {{
            etfHtml = '<span class="text-slate-500 text-sm">레버리지 ETF 없음</span>';
        }}

        // 분석 상세
        let detailsHtml = '';
        v.details.forEach(d => {{
            const icon = d.score > 0 ? '🟢' : d.score < 0 ? '🔴' : '⚪';
            const scoreText = d.score > 0 ? `+${{d.score}}` : `${{d.score}}`;
            detailsHtml += `<div class="flex justify-between items-center text-xs py-0.5">
                <span>${{icon}} ${{d.text}}</span>
                <span class="font-mono ${{d.score > 0 ? 'green' : d.score < 0 ? 'red' : 'dim'}}">${{scoreText}}</span>
            </div>`;
        }});

        html += `<details class="bg-slate-800/30 rounded-lg border-l-4 ${{borderColor}}">
            <summary class="flex justify-between items-center p-4 hover:bg-slate-700/30 transition">
                <div class="flex items-center gap-3">
                    <span class="font-bold text-lg">${{theme.theme_name}}</span>
                    ${{verdictBadge(v)}}
                </div>
                <div class="flex items-center gap-4">
                    <span class="text-sm font-mono">${{v.score >= 0 ? '+' : ''}}${{v.score}} / ${{v.max_score}}</span>
                    <div class="w-24">
                        <div class="score-bar">
                            <div class="score-fill" style="width:${{pct}}%; background:${{barColor}}"></div>
                        </div>
                    </div>
                    <span class="text-slate-400">▾</span>
                </div>
            </summary>
            <div class="px-4 pb-4 space-y-3">
                <div class="bg-slate-900/50 rounded p-3">
                    <p class="text-xs text-slate-400 mb-2 font-bold">분석 근거</p>
                    ${{detailsHtml}}
                </div>
                <div>
                    <p class="text-xs text-slate-400 mb-2 font-bold">매매 가능 ETF</p>
                    <div class="grid grid-cols-2 md:grid-cols-3 gap-2">${{etfHtml}}</div>
                </div>
            </div>
        </details>`;
    }});

    container.innerHTML = html;
}}

// ─── 테마 순환 라인차트 ───
const THEME_COLORS = {{
    "AI/반도체":      "#3b82f6",
    "양자컴퓨터":     "#a855f7",
    "비트코인/크립토": "#f97316",
    "금/은":          "#eab308",
    "에너지/석유":    "#92400e",
    "방산/군수":      "#65a30d",
    "바이오/헬스케어": "#ec4899",
    "클린에너지":     "#22c55e",
    "중국":           "#ef4444",
    "우주/항공":      "#06b6d4",
    "사이버보안":     "#14b8a6",
    "소비재/리테일":  "#60a5fa",
    "부동산/리츠":    "#c084fc",
    "금리/국채":      "#94a3b8",
    "SPY(S&P500)":    "#ffffff",
}};

let rotationChart = null;

function initRotationChart() {{
    if (!ROTATION || !ROTATION.dates || !ROTATION.themes) return;

    const labels = ROTATION.dates.map(d => {{
        const parts = d.split('-');
        return parts[1] + '/' + parts[2];
    }});

    // 마지막 값 기준으로 정렬 (높은 테마가 위로)
    const themesWithLast = Object.entries(ROTATION.themes).map(([name, vals]) => {{
        const last = [...vals].reverse().find(v => v !== null) ?? 100;
        return [name, vals, last];
    }}).sort((a, b) => b[2] - a[2]);

    const datasets = themesWithLast.map(([name, vals, last]) => {{
        const color = THEME_COLORS[name] || '#94a3b8';
        const isSPY = name === 'SPY(S&P500)';
        return {{
            label: name,
            data: vals,
            borderColor: color,
            backgroundColor: 'transparent',
            borderWidth: isSPY ? 2 : 1.5,
            borderDash: isSPY ? [6, 3] : [],
            pointRadius: 0,
            tension: 0.2,
            hidden: false,
        }};
    }});

    const ctx = document.getElementById('rotation-chart').getContext('2d');
    rotationChart = new Chart(ctx, {{
        type: 'line',
        data: {{ labels, datasets }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            interaction: {{ mode: 'index', intersect: false }},
            plugins: {{
                legend: {{
                    position: 'bottom',
                    labels: {{
                        color: '#94a3b8',
                        font: {{ size: 10 }},
                        padding: 12,
                        usePointStyle: true,
                        pointStyleWidth: 12,
                        generateLabels: (chart) => {{
                            return chart.data.datasets.map((ds, i) => {{
                                const last = [...ds.data].reverse().find(v => v !== null) ?? 100;
                                const diff = last - 100;
                                const diffStr = diff >= 0 ? `+${{diff.toFixed(1)}}%` : `${{diff.toFixed(1)}}%`;
                                return {{
                                    text: `${{ds.label}} (${{diffStr}})`,
                                    fillStyle: ds.borderColor,
                                    strokeStyle: ds.borderColor,
                                    lineWidth: 2,
                                    hidden: ds.hidden,
                                    index: i,
                                    pointStyle: 'line',
                                }};
                            }});
                        }},
                    }},
                    onClick: (e, legendItem, legend) => {{
                        const idx = legendItem.index;
                        const ds = legend.chart.data.datasets[idx];
                        ds.hidden = !ds.hidden;
                        legend.chart.update();
                    }},
                }},
                tooltip: {{
                    callbacks: {{
                        label: ctx => {{
                            const val = ctx.parsed.y;
                            if (val === null) return null;
                            const diff = val - 100;
                            const sign = diff >= 0 ? '+' : '';
                            return ` ${{ctx.dataset.label}}: ${{val.toFixed(1)}} (${{sign}}${{diff.toFixed(1)}}%)`;
                        }}
                    }}
                }},
            }},
            scales: {{
                x: {{
                    grid: {{ color: 'rgba(100,116,139,0.1)' }},
                    ticks: {{ color: '#64748b', maxTicksLimit: 15, font: {{ size: 10 }} }}
                }},
                y: {{
                    grid: {{ color: 'rgba(100,116,139,0.1)' }},
                    ticks: {{
                        color: '#94a3b8',
                        font: {{ size: 10 }},
                        callback: v => v + '%'
                    }},
                    // 기준선 100 강조
                    afterDataLimits: scale => {{
                        scale.min = Math.min(scale.min, 85);
                    }}
                }}
            }}
        }}
    }});

    // 기준선(100) 플러그인
    Chart.register({{
        id: 'baseline',
        afterDraw: (chart) => {{
            const yScale = chart.scales.y;
            if (!yScale) return;
            const y = yScale.getPixelForValue(100);
            const ctx2 = chart.ctx;
            ctx2.save();
            ctx2.beginPath();
            ctx2.moveTo(chart.chartArea.left, y);
            ctx2.lineTo(chart.chartArea.right, y);
            ctx2.strokeStyle = 'rgba(148,163,184,0.4)';
            ctx2.lineWidth = 1;
            ctx2.setLineDash([4, 4]);
            ctx2.stroke();
            ctx2.restore();
        }}
    }});
}}

function rotationSelectAll() {{
    if (!rotationChart) return;
    rotationChart.data.datasets.forEach(ds => ds.hidden = false);
    rotationChart.update();
}}
function rotationSelectNone() {{
    if (!rotationChart) return;
    rotationChart.data.datasets.forEach(ds => ds.hidden = true);
    rotationChart.update();
}}
function rotationSelectTop5() {{
    if (!rotationChart) return;
    // 수익률 높은 상위 5개 + SPY만 표시
    const withLast = rotationChart.data.datasets.map((ds, i) => {{
        const last = [...ds.data].reverse().find(v => v !== null) ?? 100;
        return {{ i, last, label: ds.label }};
    }}).sort((a, b) => b.last - a.last);

    const top5idx = new Set(withLast.slice(0, 5).map(x => x.i));
    const spyIdx = rotationChart.data.datasets.findIndex(ds => ds.label === 'SPY(S&P500)');
    if (spyIdx >= 0) top5idx.add(spyIdx);

    rotationChart.data.datasets.forEach((ds, i) => ds.hidden = !top5idx.has(i));
    rotationChart.update();
}}
function rotationSelectBottom5() {{
    if (!rotationChart) return;
    const withLast = rotationChart.data.datasets.map((ds, i) => {{
        const last = [...ds.data].reverse().find(v => v !== null) ?? 100;
        return {{ i, last, label: ds.label }};
    }}).filter(x => x.label !== 'SPY(S&P500)').sort((a, b) => a.last - b.last);

    const bot5idx = new Set(withLast.slice(0, 5).map(x => x.i));
    const spyIdx = rotationChart.data.datasets.findIndex(ds => ds.label === 'SPY(S&P500)');
    if (spyIdx >= 0) bot5idx.add(spyIdx);

    rotationChart.data.datasets.forEach((ds, i) => ds.hidden = !bot5idx.has(i));
    rotationChart.update();
}}

// ─── 매크로 지표 ───
function renderMacro() {{
    if (!MACRO || Object.keys(MACRO).length === 0) return;

    // 지표 카드 렌더링
    const cardsEl = document.getElementById('macro-cards');
    const levelColors = {{
        low:     'border-yellow-600 bg-yellow-900/20',
        normal:  'border-slate-600 bg-slate-800/50',
        high:    'border-orange-600 bg-orange-900/20',
        fear:    'border-red-600 bg-red-900/20',
        extreme: 'border-red-500 bg-red-900/40',
    }};

    let cardsHtml = '';
    Object.entries(MACRO).forEach(([key, d]) => {{
        const borderColor = levelColors[d.level] || levelColors.normal;
        const change1d = d.change_1d !== null
            ? `<span class="${{d.change_1d >= 0 ? 'green' : 'red'}} text-xs">${{d.change_1d >= 0 ? '+' : ''}}${{d.change_1d.toFixed(2)}}</span>`
            : '';
        const pct1w = d.pct_1w !== null
            ? `<span class="${{d.pct_1w >= 0 ? 'green' : 'red'}} text-xs">1주 ${{d.pct_1w >= 0 ? '+' : ''}}${{d.pct_1w.toFixed(1)}}%</span>`
            : '';
        cardsHtml += `
            <div class="rounded-lg border p-2 ${{borderColor}}">
                <div class="text-xs text-slate-400 mb-1">${{d.signal}} ${{d.name}}</div>
                <div class="text-lg font-bold">${{d.value.toLocaleString()}}<span class="text-xs text-slate-400 ml-0.5">${{d.unit}}</span></div>
                <div class="flex gap-2 mt-1">${{change1d}} ${{pct1w}}</div>
                <div class="text-xs text-slate-400 mt-1 leading-tight">${{d.status}}</div>
            </div>`;
    }});
    cardsEl.innerHTML = cardsHtml;

    // 테마별 매크로 영향 테이블
    const tbody = document.getElementById('macro-impact-body');
    if (!MACRO_IMPACT || Object.keys(MACRO_IMPACT).length === 0) return;

    // 점수 순서로 정렬 (낮은 순 = 위험한 순)
    const sorted = Object.entries(MACRO_IMPACT).sort((a, b) => a[1].score - b[1].score);

    let tableHtml = '';
    sorted.forEach(([theme, d], i) => {{
        const bgClass = i % 2 === 0 ? 'bg-slate-800/30' : '';
        const scoreColor = d.score > 0 ? 'green' : d.score < 0 ? 'red' : 'dim';
        const scoreStr = d.score > 0 ? `+${{d.score}}` : `${{d.score}}`;
        const warnStr = d.warnings.slice(0, 2).join(' / ') || '-';
        const tailStr = d.tailwinds.slice(0, 1).join(' / ') || '-';
        tableHtml += `<tr class="${{bgClass}}">
            <td class="py-1.5 px-2 font-bold">${{theme}}</td>
            <td class="py-1.5 px-2 text-center font-mono font-bold ${{scoreColor}}">${{scoreStr}}</td>
            <td class="py-1.5 px-2 text-red-400">${{warnStr !== '-' ? '⚠ ' + warnStr : '-'}}</td>
            <td class="py-1.5 px-2 text-green-400">${{tailStr !== '-' ? '✦ ' + tailStr : '-'}}</td>
        </tr>`;
    }});
    tbody.innerHTML = tableHtml;
}}

// ─── ETF 실제 자금 흐름 ───
function renderEtfFlows() {{
    const tbody = document.getElementById('etf-flow-body');
    if (!THEME_FLOWS || Object.keys(THEME_FLOWS).length === 0) return;

    // AUM 규모 기준으로 정렬
    const sorted = Object.entries(THEME_FLOWS).sort((a, b) => b[1].total_aum_b - a[1].total_aum_b);

    let hasFlowData = false;
    let html = '';
    sorted.forEach(([theme, d], i) => {{
        const bgClass = i % 2 === 0 ? 'bg-slate-800/30' : '';
        const flowStr = d.flow_7d_b !== null
            ? `<span class="${{d.flow_7d_b >= 0 ? 'green' : 'red'}}">${{d.flow_7d_b >= 0 ? '+' : ''}}${{d.flow_7d_b.toFixed(2)}}B</span>`
            : '<span class="dim">집계 중</span>';
        const pctStr = d.flow_pct !== null
            ? `<span class="${{d.flow_pct >= 0 ? 'green' : 'red'}}">${{d.flow_pct >= 0 ? '+' : ''}}${{d.flow_pct.toFixed(1)}}%</span>`
            : '<span class="dim">-</span>';

        if (d.flow_7d_b !== null) hasFlowData = true;

        html += `<tr class="${{bgClass}} hover:bg-slate-700/50 transition">
            <td class="py-2 px-2 font-bold">${{theme}}</td>
            <td class="py-2 px-2 text-right text-slate-300">$${{d.total_aum_b.toFixed(1)}}B</td>
            <td class="py-2 px-2 text-right">${{flowStr}}</td>
            <td class="py-2 px-2 text-right">${{pctStr}}</td>
            <td class="py-2 px-2 text-center text-xs">${{d.status}}</td>
        </tr>`;
    }});
    tbody.innerHTML = html;

    // 흐름 데이터 있으면 안내문구 숨기기
    if (hasFlowData) {{
        document.getElementById('etf-flow-note').classList.add('hidden');
    }}
}}

// ─── AI 분석 ───
function renderAI() {{
    if (!AI_TEXT) return;
    const section = document.getElementById('ai-section');
    section.classList.remove('hidden');
    let html = AI_TEXT
        .replace(/^## (.+)$/gm, '<h3 class="text-lg font-bold text-purple-300 mt-4 mb-2">$1</h3>')
        .replace(/^### (.+)$/gm, '<h4 class="font-bold text-purple-200 mt-3 mb-1">$1</h4>')
        .replace(/^- (.+)$/gm, '<li class="ml-4 mb-1">• $1</li>')
        .replace(/\\*\\*(.+?)\\*\\*/g, '<strong>$1</strong>')
        .replace(/\\n/g, '<br>');
    document.getElementById('ai-content').innerHTML = html;
}}

// ─── 전체 렌더링 ───
initRotationChart();
renderBenchmark();
renderMacro();
renderRanking();
renderTopMovers();
renderSignals();
renderAllStocks();
renderTradeAnalysis();
renderEtfFlows();
renderAI();
</script>

</body>
</html>"""
    return html


def main():
    parser = argparse.ArgumentParser(description="Swing Trader - 웹 대시보드")
    parser.add_argument("--no-ai", action="store_true", help="AI 분석 생략 (API 비용 절약)")
    args = parser.parse_args()

    print("=" * 50)
    print("  Swing Trader - 웹 대시보드 생성")
    print("=" * 50)

    # ─── Step 1: 데이터 수집 ───
    print("\n[ Step 1/4 ] 데이터 수집 중...")
    from collector import collect_all
    all_data = collect_all()

    # ─── Step 2: 기술적 분석 ───
    print("\n[ Step 2/4 ] 기술적 분석 중...")
    from analyzer import analyze_all
    analysis = analyze_all(all_data)
    print(f"  ✓ {len(analysis['ranking'])}개 테마 분석 완료")

    # ─── 가격 히스토리 추출 (차트용) ───
    print("  → 가격 히스토리 추출 중...")
    price_history = _extract_price_history(all_data)
    print(f"  ✓ {len(price_history)}개 종목 히스토리 준비")

    # ─── 테마 순환 히스토리 (순환 라인차트용) ───
    print("  → 테마 순환 차트 계산 중...")
    theme_rotation = _compute_theme_rotation(all_data)
    print(f"  ✓ {len(theme_rotation['themes'])}개 테마 순환 데이터 준비")

    # ─── Step 3: 매크로 지표 수집 ───
    print("\n[ Step 3/6 ] 매크로 지표 수집 중...")
    macro_data = {}
    macro_impact = {}
    try:
        from macro import collect_macro, get_macro_impact
        macro_data = collect_macro()
        macro_impact = get_macro_impact(macro_data)
        print(f"  ✓ {len(macro_data)}개 매크로 지표 수집 완료")
    except Exception as e:
        print(f"  ⚠ 매크로 지표 수집 실패: {e}")

    # ─── Step 4: ETF 실제 자금 흐름 수집 ───
    print("\n[ Step 4/6 ] ETF 실제 자금 흐름 수집 중...")
    theme_flows = {}
    try:
        from etf_flow import collect_etf_flows, get_theme_flows
        etf_data = collect_etf_flows()
        theme_flows = get_theme_flows(etf_data)
        print(f"  ✓ {len(etf_data)}개 ETF AUM 수집 완료")
    except Exception as e:
        print(f"  ⚠ ETF 자금흐름 수집 실패 (대시보드는 계속 생성): {e}")

    # ─── Step 5: AI 분석 (선택) ───
    ai_text = None
    if not args.no_ai:
        print("\n[ Step 5/6 ] Claude AI 분석 중...")
        try:
            from ai_analyst import analyze_trends
            ai_text = analyze_trends(analysis, theme_flows, macro_data)
            print("  ✓ AI 분석 완료")
        except Exception as e:
            print(f"  ⚠ AI 분석 실패 (대시보드는 계속 생성): {e}")
    else:
        print("\n[ Step 5/6 ] AI 분석 생략 (--no-ai)")

    # ─── Step 6: HTML 생성 + 브라우저 오픈 ───
    print("\n[ Step 6/6 ] HTML 대시보드 생성 중...")
    html = _build_html(analysis, price_history, ai_text, theme_flows, macro_data, macro_impact, theme_rotation)

    output_path = DATA_DIR / "dashboard.html"
    output_path.write_text(html, encoding="utf-8")
    print(f"  ✓ 저장 완료: {output_path}")

    file_url = output_path.resolve().as_uri()
    webbrowser.open(file_url)
    print(f"  ✓ 브라우저에서 열렸습니다!")
    print(f"\n  파일 위치: {output_path.resolve()}")


if __name__ == "__main__":
    main()
