"""
데이터 수집 모듈 (collector.py)
================================
yfinance로 테마별 종목의 가격/거래량 데이터를 수집하고 SQLite에 캐시한다.

[흐름도]
  themes.json (종목 목록)
      ↓
  yfinance API 호출 (OHLCV 데이터)
      ↓
  SQLite DB에 저장 (캐시)
      ↓
  DataFrame으로 반환

[캐시 로직]
  - DB에 해당 종목의 최신 데이터가 있으면 → API 안 때림 (CACHE_HOURS 이내)
  - 없거나 오래됐으면 → yfinance에서 새로 받아옴
"""
import json
import sqlite3
import sys
import os
from datetime import datetime, timedelta

# Windows 콘솔 UTF-8 강제 설정
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import pandas as pd
import yfinance as yf

from config import (
    THEMES_FILE, DB_PATH,
    COLLECT_PERIOD, COLLECT_INTERVAL, CACHE_HOURS,
    BENCHMARK_TICKER,
)


def _load_themes() -> dict:
    """themes.json에서 테마/종목 목록을 읽어온다."""
    with open(THEMES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)["themes"]


def _get_all_tickers(themes: dict) -> list[str]:
    """모든 테마의 ETF + 주식 티커를 중복 없이 합친다. + 벤치마크(SPY)"""
    tickers = set()
    for theme in themes.values():
        tickers.update(theme["etf"])
        tickers.update(theme["stocks"])
    tickers.add(BENCHMARK_TICKER)
    return sorted(tickers)


def _init_db():
    """SQLite 테이블이 없으면 생성한다."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ohlcv (
            ticker TEXT,
            date TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume INTEGER,
            updated_at TEXT,
            PRIMARY KEY (ticker, date)
        )
    """)
    conn.commit()
    conn.close()


def _is_cache_valid(ticker: str) -> bool:
    """해당 종목의 캐시가 아직 유효한지 확인한다."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.execute(
        "SELECT MAX(updated_at) FROM ohlcv WHERE ticker = ?",
        (ticker,)
    )
    row = cursor.fetchone()
    conn.close()

    if row[0] is None:
        return False

    last_update = datetime.fromisoformat(row[0])
    return (datetime.now() - last_update) < timedelta(hours=CACHE_HOURS)


def _save_to_db(ticker: str, df: pd.DataFrame):
    """DataFrame을 SQLite에 저장한다 (upsert)."""
    if df.empty:
        return

    conn = sqlite3.connect(DB_PATH)
    now = datetime.now().isoformat()

    for date_idx, row in df.iterrows():
        date_str = str(date_idx.date()) if hasattr(date_idx, 'date') else str(date_idx)
        conn.execute("""
            INSERT OR REPLACE INTO ohlcv (ticker, date, open, high, low, close, volume, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (ticker, date_str, row["Open"], row["High"], row["Low"], row["Close"], int(row["Volume"]), now))

    conn.commit()
    conn.close()


def _load_from_db(ticker: str) -> pd.DataFrame:
    """SQLite에서 해당 종목의 데이터를 읽어온다."""
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(
        "SELECT date, open, high, low, close, volume FROM ohlcv WHERE ticker = ? ORDER BY date",
        conn,
        params=(ticker,),
    )
    conn.close()

    if df.empty:
        return df

    df["date"] = pd.to_datetime(df["date"])
    df.set_index("date", inplace=True)
    # 컬럼명을 대문자로 통일 (yfinance와 동일하게)
    df.columns = ["Open", "High", "Low", "Close", "Volume"]
    return df


def collect_ticker(ticker: str, force: bool = False) -> pd.DataFrame:
    """
    단일 종목 데이터를 수집한다.

    1. 캐시가 유효하면 → DB에서 읽어옴 (API 절약)
    2. 캐시가 없거나 오래됐으면 → yfinance에서 다운로드 → DB에 저장
    """
    _init_db()

    if not force and _is_cache_valid(ticker):
        return _load_from_db(ticker)

    # yfinance에서 데이터 다운로드
    try:
        stock = yf.Ticker(ticker)
        df = stock.history(period=COLLECT_PERIOD, interval=COLLECT_INTERVAL)
        if df.empty:
            print(f"  ⚠ {ticker}: 데이터 없음")
            return pd.DataFrame()

        # 불필요한 컬럼 제거
        df = df[["Open", "High", "Low", "Close", "Volume"]]
        _save_to_db(ticker, df)
        return df

    except Exception as e:
        print(f"  ✗ {ticker} 수집 실패: {e}")
        # 실패하면 DB 캐시라도 반환
        return _load_from_db(ticker)


def collect_theme(theme_name: str) -> dict[str, pd.DataFrame]:
    """특정 테마의 모든 종목 데이터를 수집한다."""
    themes = _load_themes()

    if theme_name not in themes:
        print(f"테마 '{theme_name}' 을 찾을 수 없습니다.")
        return {}

    theme = themes[theme_name]
    tickers = theme["etf"] + theme["stocks"]
    result = {}

    print(f"\n📊 [{theme_name}] 데이터 수집 중...")
    for ticker in tickers:
        print(f"  → {ticker}", end=" ")
        df = collect_ticker(ticker)
        if not df.empty:
            result[ticker] = df
            print(f"✓ ({len(df)}일)")
        else:
            print("✗")

    return result


def collect_all() -> dict[str, dict[str, pd.DataFrame]]:
    """
    모든 테마의 모든 종목 데이터를 수집한다.

    반환 형태:
    {
      "AI/반도체": {"NVDA": DataFrame, "AMD": DataFrame, ...},
      "양자컴퓨터": {"IONQ": DataFrame, ...},
      ...
    }
    """
    themes = _load_themes()
    all_data = {}

    # 벤치마크(SPY) 먼저 수집
    print("📊 벤치마크(SPY) 수집 중...")
    spy_df = collect_ticker(BENCHMARK_TICKER)
    print(f"  → SPY ✓ ({len(spy_df)}일)")

    # 테마별 수집
    for theme_name in themes:
        all_data[theme_name] = collect_theme(theme_name)

    # 벤치마크도 포함
    all_data["_benchmark"] = {BENCHMARK_TICKER: spy_df}

    total_tickers = sum(len(v) for k, v in all_data.items() if k != "_benchmark")
    print(f"\n✅ 수집 완료! 총 {total_tickers}개 종목")

    return all_data


# ─── 직접 실행하면 테스트 ───
if __name__ == "__main__":
    print("=" * 50)
    print("  Swing Trader - 데이터 수집 테스트")
    print("=" * 50)

    data = collect_all()

    # 간단한 요약 출력
    print("\n" + "=" * 50)
    print("  수집 결과 요약")
    print("=" * 50)
    for theme_name, tickers in data.items():
        if theme_name == "_benchmark":
            continue
        ticker_list = ", ".join(tickers.keys())
        print(f"  {theme_name}: {len(tickers)}개 - [{ticker_list}]")
