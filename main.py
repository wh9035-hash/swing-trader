"""
Swing Trader 메인 실행 스크립트 (main.py)
==========================================
전체 파이프라인을 순서대로 실행한다.

[파이프라인 흐름]
  1. 데이터 수집 (collector) — yfinance에서 가격/거래량 다운로드
  2. 기술적 분석 (analyzer) — RSI, 이평선, 자금흐름 계산
  3. AI 분석 (ai_analyst) — Claude에게 트렌드 요약 요청 (선택)
  4. 대시보드 (dashboard) — 터미널에 보기 좋게 표시

[사용법]
  python main.py           # 전체 실행 (수집→분석→AI→대시보드)
  python main.py --no-ai   # AI 분석 없이 (API 비용 절약)
  python main.py --detail  # 전체 종목 상세 테이블도 표시
"""
import argparse
import sys
import os

# Windows 콘솔 UTF-8 강제 설정 (한글+이모지 출력용)
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from rich.console import Console

console = Console()


def main():
    # ─── 인자 파싱 ───
    parser = argparse.ArgumentParser(description="Swing Trader - 테마별 자금 흐름 추적")
    parser.add_argument("--no-ai", action="store_true", help="AI 분석 생략 (API 비용 절약)")
    parser.add_argument("--detail", action="store_true", help="전체 종목 상세 테이블 표시")
    args = parser.parse_args()

    # ─── Step 1: 데이터 수집 ───
    console.print("\n[bold cyan][ Step 1/4 ] 데이터 수집 중...[/bold cyan]")
    try:
        from collector import collect_all
        all_data = collect_all()
    except Exception as e:
        console.print(f"[bold red]데이터 수집 실패: {e}[/bold red]")
        sys.exit(1)

    # ─── Step 2: 기술적 분석 ───
    console.print("\n[bold cyan][ Step 2/4 ] 기술적 분석 중...[/bold cyan]")
    try:
        from analyzer import analyze_all
        analysis = analyze_all(all_data)
        console.print(f"  ✓ {len(analysis['ranking'])}개 테마 분석 완료")
    except Exception as e:
        console.print(f"[bold red]분석 실패: {e}[/bold red]")
        sys.exit(1)

    # ─── Step 3: AI 분석 (선택) ───
    ai_text = None
    if not args.no_ai:
        console.print("\n[bold cyan][ Step 3/4 ] Claude AI 분석 중...[/bold cyan]")
        try:
            from ai_analyst import analyze_trends
            ai_text = analyze_trends(analysis)
            console.print("  ✓ AI 분석 완료")
        except Exception as e:
            console.print(f"  [yellow]⚠ AI 분석 실패 (대시보드는 계속 표시): {e}[/yellow]")
    else:
        console.print("\n[bold cyan][ Step 3/4 ] AI 분석 생략 (--no-ai)[/bold cyan]")

    # ─── Step 4: 대시보드 표시 ───
    console.print("\n[bold cyan][ Step 4/4 ] 대시보드 렌더링...[/bold cyan]")
    from dashboard import show_dashboard, show_all_stocks

    show_dashboard(analysis, ai_text)

    if args.detail:
        show_all_stocks(analysis)


if __name__ == "__main__":
    main()
