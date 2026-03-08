"""
매크로 지표 수집 모듈 (macro.py)
================================
환율, 금리, 변동성 등 시장 전체에 영향을 미치는
거시경제 지표를 수집하고 해석한다.

[수집 지표]
  - VIX  : 공포지수 (변동성). 높을수록 시장 불안
  - TNX  : 미국 10년물 국채금리. 성장주/부동산에 직접 영향
  - IRX  : 미국 2년물 국채금리. 단기 금리 방향
  - DXY  : 달러 인덱스 (UUP ETF로 대체). 달러 강도
  - USDKRW: 원달러 환율 (한국 투자자 기준)

[테마별 영향 로직]
  달러 강세 → 금/은, 원자재, 중국, 신흥국 약세 압력
  금리 상승 → 부동산/리츠, 클린에너지, 성장주(AI) 약세 압력
  VIX 상승  → 전 테마 롱 신뢰도 하락 (리스크 오프)
"""
import sys
import os
import yfinance as yf
import pandas as pd

# Windows 콘솔 UTF-8 강제 설정
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ─── 수집할 매크로 티커 ───
MACRO_TICKERS = {
    "VIX":     {"ticker": "^VIX",     "name": "공포지수 (VIX)",        "unit": "",    "invert": True},
    "TNX":     {"ticker": "^TNX",     "name": "미국 10년 국채금리",     "unit": "%",   "invert": True},
    "IRX":     {"ticker": "^IRX",     "name": "미국 2년 국채금리",      "unit": "%",   "invert": True},
    "DXY":     {"ticker": "UUP",      "name": "달러 인덱스 (UUP ETF)", "unit": "$",   "invert": True},
    "USDKRW":  {"ticker": "KRW=X",    "name": "원달러 환율",            "unit": "원",  "invert": True},
}

# ─── 테마별 매크로 민감도 ───
# +는 해당 지표 상승 시 수혜, -는 피해
# 숫자 크기 = 영향 강도 (1=약, 2=중, 3=강)
THEME_SENSITIVITY = {
    "AI/반도체": {
        "VIX": -2, "TNX": -2, "DXY": -1,
        "comment": "금리 상승·달러 강세에 취약한 성장주 섹터"
    },
    "양자컴퓨터": {
        "VIX": -3, "TNX": -2, "DXY": -1,
        "comment": "고위험 성장주, VIX 상승 시 가장 먼저 타격"
    },
    "비트코인/크립토": {
        "VIX": -2, "TNX": -1, "DXY": -2,
        "comment": "달러 약세 시 수혜, 리스크오프 시 매도 압력"
    },
    "금/은": {
        "VIX": +1, "TNX": -2, "DXY": -3,
        "comment": "달러 약세·금리 하락 시 가장 강한 수혜"
    },
    "에너지/석유": {
        "VIX": -1, "TNX": 0, "DXY": -2,
        "comment": "달러 강세 시 유가 압박, 경기 영향 큼"
    },
    "방산/군수": {
        "VIX": +1, "TNX": 0, "DXY": +1,
        "comment": "지정학 리스크 시 수혜, 달러 강세 수혜"
    },
    "바이오/헬스케어": {
        "VIX": -1, "TNX": -1, "DXY": 0,
        "comment": "금리 민감도 중간, 방어주 성격"
    },
    "클린에너지": {
        "VIX": -2, "TNX": -3, "DXY": -1,
        "comment": "금리 상승에 가장 취약 (부채 의존 사업구조)"
    },
    "중국": {
        "VIX": -2, "TNX": 0, "DXY": -3,
        "comment": "달러 강세 시 신흥국 자금 이탈 압력"
    },
    "우주/항공": {
        "VIX": -2, "TNX": -1, "DXY": -1,
        "comment": "고위험 성장주, 변동성 확대 시 타격"
    },
    "사이버보안": {
        "VIX": -1, "TNX": -1, "DXY": 0,
        "comment": "비교적 방어적, 필수 지출 성격"
    },
    "소비재/리테일": {
        "VIX": -1, "TNX": -1, "DXY": +1,
        "comment": "달러 강세 시 수입 원가 절감 수혜"
    },
    "부동산/리츠": {
        "VIX": -1, "TNX": -3, "DXY": 0,
        "comment": "금리 상승에 가장 취약한 섹터"
    },
    "금리/국채": {
        "VIX": +2, "TNX": -3, "DXY": +1,
        "comment": "금리 하락 시 채권 가격 상승"
    },
}


def collect_macro() -> dict:
    """
    매크로 지표를 수집한다.

    반환:
    {
      "VIX": {
        "value": 18.5,
        "change_1d": -0.8,
        "change_1w": +2.1,
        "status": "안정",
        "level": "low",      # low / mid / high / extreme
        "signal": "🟢",
      },
      ...
    }
    """
    result = {}

    for key, meta in MACRO_TICKERS.items():
        ticker_sym = meta["ticker"]
        try:
            t = yf.Ticker(ticker_sym)
            hist = t.history(period="1mo", interval="1d")

            if hist.empty or len(hist) < 2:
                print(f"  ⚠ {key}({ticker_sym}): 데이터 없음")
                continue

            close = hist["Close"]
            current = round(float(close.iloc[-1]), 2)
            prev_1d = float(close.iloc[-2]) if len(close) >= 2 else None
            prev_1w = float(close.iloc[-6]) if len(close) >= 6 else None

            change_1d = round(current - prev_1d, 2) if prev_1d else None
            change_1w = round(current - prev_1w, 2) if prev_1w else None
            pct_1d = round((change_1d / prev_1d) * 100, 2) if (prev_1d and change_1d is not None) else None
            pct_1w = round((change_1w / prev_1w) * 100, 2) if (prev_1w and change_1w is not None) else None

            # 지표별 상태 판정
            status, level, signal = _interpret(key, current, pct_1w)

            result[key] = {
                "name": meta["name"],
                "unit": meta["unit"],
                "value": current,
                "change_1d": change_1d,
                "change_1w": change_1w,
                "pct_1d": pct_1d,
                "pct_1w": pct_1w,
                "status": status,
                "level": level,
                "signal": signal,
            }
            print(f"  ✓ {key}: {current}{meta['unit']}  {signal} {status}")

        except Exception as e:
            print(f"  ⚠ {key}({ticker_sym}) 수집 실패: {e}")

    return result


def _interpret(key: str, value: float, pct_1w: float | None) -> tuple[str, str, str]:
    """
    지표별 현재 상태를 해석한다.
    반환: (상태 텍스트, 레벨, 이모지 신호)
    """
    if key == "VIX":
        if value < 15:
            return "극도의 탐욕 (과열 주의)", "low", "🟡"
        elif value < 20:
            return "안정 (정상)", "normal", "🟢"
        elif value < 30:
            return "불안 (주의)", "high", "🟡"
        elif value < 40:
            return "공포 (리스크 오프)", "fear", "🔴"
        else:
            return "극도의 공포 (패닉)", "extreme", "🔴"

    elif key == "TNX":
        if value < 3.5:
            return "저금리 (성장주 우호)", "low", "🟢"
        elif value < 4.5:
            return "중립 금리", "normal", "🟡"
        elif value < 5.0:
            return "고금리 (성장주 부담)", "high", "🔴"
        else:
            return "매우 높은 금리 (주식 전반 부담)", "extreme", "🔴"

    elif key == "IRX":
        if value < 3.5:
            return "저금리", "low", "🟢"
        elif value < 4.5:
            return "중립", "normal", "🟡"
        else:
            return "고금리", "high", "🔴"

    elif key == "DXY":
        # UUP 기준 (ETF가격, 약 $28~$32 범위)
        if pct_1w is None:
            return "데이터 부족", "normal", "⚪"
        if pct_1w > 1.0:
            return "달러 강세 (신흥국/금/원자재 압박)", "high", "🔴"
        elif pct_1w > 0.3:
            return "달러 약세 완화 중", "normal", "🟡"
        elif pct_1w < -1.0:
            return "달러 약세 (금/원자재/신흥국 수혜)", "low", "🟢"
        elif pct_1w < -0.3:
            return "달러 약간 약세", "normal", "🟡"
        else:
            return "달러 보합", "normal", "⚪"

    elif key == "USDKRW":
        if value > 1450:
            return "원화 약세 (한국인 해외투자 손실)", "high", "🔴"
        elif value > 1350:
            return "원화 보통", "normal", "🟡"
        else:
            return "원화 강세 (해외투자 유리)", "low", "🟢"

    return "데이터", "normal", "⚪"


def get_macro_impact(macro_data: dict) -> dict:
    """
    매크로 지표가 각 테마에 미치는 영향을 계산한다.

    반환:
    {
      "AI/반도체": {
        "score": -2,         # 음수 = 불리, 양수 = 유리
        "warnings": ["금리 상승 중 → 성장주 부담", ...],
        "tailwinds": ["..."],
      },
      ...
    }
    """
    theme_impact = {}

    for theme, sensitivity in THEME_SENSITIVITY.items():
        score = 0
        warnings = []
        tailwinds = []

        # ─── 로직 설명 ───
        # sensitivity 값의 의미:
        #   -2 = 해당 지표가 오르면 이 테마는 크게 하락
        #   +1 = 해당 지표가 오르면 이 테마는 약간 상승
        # 따라서 지표가 "나쁜 방향"이면 그냥 sensitivity를 그대로 score에 더함

        # VIX 영향 (VIX 높으면 나쁜 시장)
        if "VIX" in macro_data:
            vix = macro_data["VIX"]
            vix_sens = sensitivity.get("VIX", 0)
            if vix["level"] == "extreme":
                impact = vix_sens * 2   # 극도의 공포: 2배 영향
                score += impact
                if vix_sens < 0:
                    warnings.append(f"VIX {vix['value']} 극도의 공포 → 포지션 위험")
                else:
                    tailwinds.append(f"VIX {vix['value']} 공포장 → 이 테마 수혜")
            elif vix["level"] == "fear":
                score += vix_sens
                if vix_sens < 0:
                    warnings.append(f"VIX {vix['value']} 공포 구간 → 리스크 오프")
                elif vix_sens > 0:
                    tailwinds.append(f"VIX {vix['value']} 공포장 → 이 테마 수혜")
            elif vix["level"] == "high":
                impact = vix_sens // 2  # 불안 구간: 절반 영향
                score += impact
                if impact < 0:
                    warnings.append(f"VIX {vix['value']} 불안 구간 → 주의")
                elif impact > 0:
                    tailwinds.append(f"VIX {vix['value']} 불안장 → 소폭 수혜")
            elif vix["level"] == "low":
                warnings.append(f"VIX {vix['value']} → 시장 과열 주의")

        # 금리(TNX) 영향 (금리 높으면 나쁜 방향)
        if "TNX" in macro_data:
            tnx = macro_data["TNX"]
            tnx_sens = sensitivity.get("TNX", 0)
            pct_1w = tnx.get("pct_1w") or 0
            if tnx["level"] in ("high", "extreme"):
                score += tnx_sens
                if tnx_sens < 0:
                    warnings.append(f"10년 금리 {tnx['value']}% ({tnx['status']}) → 부담")
                elif tnx_sens > 0:
                    tailwinds.append(f"10년 금리 {tnx['value']}% → 이 테마 유리")
            elif tnx["level"] == "low":
                score += abs(tnx_sens)  # 금리 낮으면 금리민감 테마 수혜
                if tnx_sens < 0:
                    tailwinds.append(f"10년 금리 {tnx['value']}% 저금리 → 수혜")
            # 금리 급등 추가 페널티
            if pct_1w > 5 and tnx_sens < 0:
                score -= 1
                warnings.append(f"금리 1주 {pct_1w:+.1f}% 급등 중")

        # 달러(DXY) 영향
        if "DXY" in macro_data:
            dxy = macro_data["DXY"]
            dxy_sens = sensitivity.get("DXY", 0)
            pct_1w = dxy.get("pct_1w") or 0
            if pct_1w > 0.5:
                score += dxy_sens
                if dxy_sens < 0:
                    warnings.append(f"달러 강세 +{pct_1w:.1f}% → 압박")
                elif dxy_sens > 0:
                    tailwinds.append(f"달러 강세 +{pct_1w:.1f}% → 수혜")
            elif pct_1w < -0.5:
                score -= dxy_sens  # 달러 약세 = 반대 방향
                if dxy_sens < 0:
                    tailwinds.append(f"달러 약세 {pct_1w:.1f}% → 수혜")
                elif dxy_sens > 0:
                    warnings.append(f"달러 약세 {pct_1w:.1f}% → 압박")

        theme_impact[theme] = {
            "score": score,
            "warnings": warnings,
            "tailwinds": tailwinds,
            "comment": sensitivity.get("comment", ""),
        }

    return theme_impact


# ─── 직접 실행하면 테스트 ───
if __name__ == "__main__":
    print("=" * 50)
    print("  매크로 지표 테스트")
    print("=" * 50)

    print("\n📡 데이터 수집 중...")
    macro = collect_macro()

    print("\n" + "=" * 50)
    print("  매크로 지표 현황")
    print("=" * 50)
    for key, d in macro.items():
        print(f"  {d['name']:25s} {d['value']:8.2f}{d['unit']:4s}  "
              f"1일: {d['change_1d']:+.2f}  1주: {d['pct_1w']:+.1f}%  "
              f"{d['signal']} {d['status']}")

    print("\n" + "=" * 50)
    print("  테마별 매크로 영향")
    print("=" * 50)
    impact = get_macro_impact(macro)
    for theme, d in impact.items():
        score_str = f"{d['score']:+d}" if d['score'] != 0 else " 0"
        warn_str = " | ".join(d["warnings"][:2]) if d["warnings"] else "-"
        print(f"  {theme:14s}  점수: {score_str:3s}  경고: {warn_str}")
