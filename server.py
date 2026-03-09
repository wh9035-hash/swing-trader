"""
Swing Trader 웹 서버 (server.py)
=================================
FastAPI 서버. Railway에 배포해서 어디서든 접속 가능하게 한다.

[로컬 실행]
  uvicorn server:app --host 0.0.0.0 --port 8000

[Railway 배포 후 접속]
  https://your-app.railway.app
"""

import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Body
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="Swing Trader")

# ── 상태 관리 ──────────────────────────────────────
_is_refreshing = False
_last_updated: str | None = None
HTML_PATH = Path("data/dashboard.html")


# ── 데이터 수집 ───────────────────────────────────
def _run_pipeline():
    """web_dashboard.py를 실행해서 dashboard.html을 생성한다."""
    global _is_refreshing, _last_updated
    _is_refreshing = True
    try:
        Path("data").mkdir(exist_ok=True)
        import subprocess
        subprocess.run(
            [sys.executable, "web_dashboard.py", "--no-ai"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        _last_updated = datetime.now().strftime("%Y-%m-%d %H:%M")
        print(f"[{_last_updated}] 데이터 수집 완료")
    except Exception as e:
        print(f"파이프라인 오류: {e}")
    finally:
        _is_refreshing = False


def _auto_refresh_worker():
    """4시간마다 자동으로 데이터를 갱신하는 백그라운드 스레드."""
    while True:
        _run_pipeline()
        time.sleep(4 * 60 * 60)  # 4시간마다


# ── 서버 시작 ─────────────────────────────────────
@app.on_event("startup")
async def startup():
    # 서버 시작 시 자동 갱신 스레드 실행
    threading.Thread(target=_auto_refresh_worker, daemon=True).start()


# ── 엔드포인트 ────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def index():
    """메인 대시보드 페이지."""
    if not HTML_PATH.exists():
        # 최초 실행 - 데이터 수집 중 로딩 화면
        return HTMLResponse(_loading_html())

    with open(HTML_PATH, encoding="utf-8") as f:
        html = f.read()

    # 새로고침 버튼 + 상태 주입
    html = html.replace("</body>", _inject_script() + "\n</body>")
    return HTMLResponse(html)


@app.post("/api/refresh")
def refresh():
    """수동 데이터 새로고침 트리거."""
    global _is_refreshing
    if _is_refreshing:
        return JSONResponse({"status": "already_refreshing"})
    threading.Thread(target=_run_pipeline, daemon=True).start()
    return JSONResponse({"status": "started"})


@app.post("/api/analyze/{ticker}")
def analyze_ticker(ticker: str, body: dict = Body(...)):
    """종목 클릭 시 뉴스 + 기술적 지표를 Claude로 분석."""
    import yfinance as yf

    # yfinance로 최근 뉴스 가져오기
    news = []
    try:
        yf_ticker = yf.Ticker(ticker.upper())
        raw_news = yf_ticker.news or []
        for item in raw_news[:5]:
            news.append({
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "publisher": item.get("publisher", ""),
            })
    except Exception as e:
        print(f"뉴스 수집 실패 ({ticker}): {e}")

    # Claude AI 분석
    try:
        from ai_analyst import analyze_signal_with_news
        stock_data = body.get("stock_data", {})
        analysis = analyze_signal_with_news(ticker.upper(), stock_data, news)
    except Exception as e:
        analysis = f"분석 중 오류 발생: {e}"

    return JSONResponse({"analysis": analysis, "news": news})


@app.get("/api/status")
def status():
    """현재 수집 상태 조회."""
    return JSONResponse({
        "refreshing": _is_refreshing,
        "last_updated": _last_updated,
        "has_data": HTML_PATH.exists(),
    })


# ── HTML 헬퍼 ─────────────────────────────────────
def _loading_html() -> str:
    return """<!DOCTYPE html>
<html><head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Swing Trader</title>
  <script>setTimeout(() => location.reload(), 5000)</script>
</head>
<body style="background:#0f172a;color:#e2e8f0;display:flex;align-items:center;justify-content:center;height:100vh;font-family:sans-serif;margin:0">
  <div style="text-align:center">
    <div style="font-size:56px;margin-bottom:16px">📊</div>
    <h1 style="color:#06b6d4;margin:0 0 8px">Swing Trader</h1>
    <p style="color:#64748b;margin:0 0 4px">데이터 수집 중입니다...</p>
    <p style="color:#475569;font-size:12px">최초 실행 시 1~2분 소요 · 5초 후 자동 새로고침</p>
  </div>
</body></html>"""


def _inject_script() -> str:
    """기존 HTML에 주입할 새로고침 버튼."""
    return """<script>
(function () {
  const btn = document.createElement('button');
  btn.innerHTML = '🔄 새로고침';
  btn.style.cssText = [
    'position:fixed', 'bottom:24px', 'right:24px', 'z-index:9999',
    'background:#06b6d4', 'color:white', 'border:none',
    'padding:10px 20px', 'border-radius:10px', 'cursor:pointer',
    'font-size:14px', 'font-weight:bold',
    'box-shadow:0 4px 12px rgba(0,0,0,0.5)'
  ].join(';');
  document.body.appendChild(btn);

  btn.onclick = async () => {
    btn.innerHTML = '⏳ 수집 중...';
    btn.style.background = '#475569';
    btn.disabled = true;

    await fetch('/api/refresh', { method: 'POST' });

    // 완료될 때까지 3초마다 확인
    const poll = setInterval(async () => {
      const res  = await fetch('/api/status');
      const data = await res.json();
      if (!data.refreshing) {
        clearInterval(poll);
        location.reload();
      }
    }, 3000);
  };
})();
</script>"""
