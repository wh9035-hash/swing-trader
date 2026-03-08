"""
터미널 대시보드 (dashboard.py)
================================
rich 라이브러리로 분석 결과를 보기 좋게 표시한다.

[화면 구성]
  1. 모멘텀 랭킹 테이블 (테마별 순위 + 히트맵 색상)
  2. 자금 유입/유출 Top 테마
  3. 종목별 시그널 테이블
  4. Claude AI 분석 요약 (있을 경우)
"""
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.text import Text
from rich.markdown import Markdown

console = Console()


def _color_value(value: float, suffix: str = "%") -> str:
    """숫자에 색상을 입힌다. 양수=초록, 음수=빨강."""
    if value is None:
        return "[dim]N/A[/dim]"
    if value > 0:
        return f"[green]+{value:.2f}{suffix}[/green]"
    elif value < 0:
        return f"[red]{value:.2f}{suffix}[/red]"
    else:
        return f"[dim]{value:.2f}{suffix}[/dim]"


def _rsi_color(rsi: float) -> str:
    """RSI에 색상을 입힌다. >70 빨강, <30 초록, 중간=노랑."""
    if rsi is None:
        return "[dim]N/A[/dim]"
    if rsi > 70:
        return f"[red]{rsi:.1f}[/red]"
    elif rsi < 30:
        return f"[green]{rsi:.1f}[/green]"
    else:
        return f"[yellow]{rsi:.1f}[/yellow]"


def show_ranking(analysis: dict):
    """모멘텀 랭킹 테이블을 표시한다."""
    table = Table(title="📊 테마 모멘텀 랭킹", title_style="bold cyan")

    table.add_column("#", style="bold", width=3, justify="right")
    table.add_column("테마", style="bold", width=14)
    table.add_column("1일", justify="right", width=8)
    table.add_column("1주", justify="right", width=8)
    table.add_column("1달", justify="right", width=8)
    table.add_column("자금흐름", justify="center", width=12)
    table.add_column("점수", justify="right", width=6)
    table.add_column("종목수", justify="right", width=5)

    for theme in analysis["ranking"]:
        table.add_row(
            str(theme["rank"]),
            theme["theme_name"],
            _color_value(theme["avg_return_1d"]),
            _color_value(theme["avg_return_1w"]),
            _color_value(theme["avg_return_1m"]),
            theme["flow_status"],
            str(theme["money_flow_score"]),
            str(theme["stock_count"]),
        )

    console.print()
    console.print(table)


def show_benchmark(analysis: dict):
    """벤치마크(SPY) 정보를 표시한다."""
    bench = analysis.get("benchmark", {})
    if not bench:
        return

    text = (
        f"[bold]SPY[/bold] ${bench.get('price', 'N/A')}  |  "
        f"RSI {_rsi_color(bench.get('rsi'))}  |  "
        f"1일 {_color_value(bench.get('return_1d'))}  |  "
        f"1주 {_color_value(bench.get('return_1w'))}  |  "
        f"시그널: {bench.get('signal', 'N/A')}"
    )
    console.print()
    console.print(Panel(text, title="📌 벤치마크 (S&P 500)", border_style="blue"))


def show_top_movers(analysis: dict):
    """자금 유입 Top 3 / 유출 Top 3을 나란히 표시한다."""
    ranking = analysis["ranking"]

    # 유입 Top 3 (1주 수익률 상위)
    inflow_table = Table(title="🟢 자금 유입 Top 3", title_style="bold green")
    inflow_table.add_column("테마", style="bold")
    inflow_table.add_column("1주", justify="right")
    inflow_table.add_column("자금흐름", justify="center")

    for theme in ranking[:3]:
        inflow_table.add_row(
            theme["theme_name"],
            _color_value(theme["avg_return_1w"]),
            theme["flow_status"],
        )

    # 유출 Top 3 (1주 수익률 하위)
    outflow_table = Table(title="🔴 자금 유출 Top 3", title_style="bold red")
    outflow_table.add_column("테마", style="bold")
    outflow_table.add_column("1주", justify="right")
    outflow_table.add_column("자금흐름", justify="center")

    for theme in ranking[-3:]:
        outflow_table.add_row(
            theme["theme_name"],
            _color_value(theme["avg_return_1w"]),
            theme["flow_status"],
        )

    console.print()
    console.print(Columns([inflow_table, outflow_table], padding=(0, 4)))


def show_signals(analysis: dict):
    """종목별 시그널 테이블을 표시한다 (롱/숏 시그널이 있는 종목만)."""
    table = Table(title="🎯 주요 시그널", title_style="bold yellow")

    table.add_column("테마", style="bold", width=12)
    table.add_column("종목", style="bold cyan", width=6)
    table.add_column("가격", justify="right", width=10)
    table.add_column("RSI", justify="right", width=6)
    table.add_column("1일", justify="right", width=8)
    table.add_column("1주", justify="right", width=8)
    table.add_column("거래량", justify="right", width=6)
    table.add_column("시그널", justify="center", width=10)

    for theme in analysis["ranking"]:
        for ticker, stock in theme["stocks"].items():
            signal = stock.get("signal", "")
            # 관망이 아닌 시그널만 표시
            if "관망" in signal:
                continue

            table.add_row(
                theme["theme_name"],
                ticker,
                f"${stock['price']:,.2f}",
                _rsi_color(stock.get("rsi")),
                _color_value(stock.get("return_1d")),
                _color_value(stock.get("return_1w")),
                f"{stock.get('volume_ratio', 0):.1f}x",
                signal,
            )

    if table.row_count > 0:
        console.print()
        console.print(table)
    else:
        console.print("\n[dim]  시그널 없음 — 모든 종목이 관망 상태[/dim]")


def show_all_stocks(analysis: dict):
    """모든 종목의 상세 지표 테이블을 표시한다."""
    table = Table(title="📋 전체 종목 상세", title_style="bold")

    table.add_column("테마", style="bold", width=12)
    table.add_column("종목", style="cyan", width=6)
    table.add_column("가격", justify="right", width=10)
    table.add_column("RSI", justify="right", width=6)
    table.add_column("MA20↑", justify="center", width=5)
    table.add_column("MA50↑", justify="center", width=5)
    table.add_column("1일", justify="right", width=8)
    table.add_column("1주", justify="right", width=8)
    table.add_column("1달", justify="right", width=8)
    table.add_column("거래량", justify="right", width=6)
    table.add_column("시그널", justify="center", width=10)

    for theme in analysis["ranking"]:
        for ticker, stock in theme["stocks"].items():
            ma20 = "[green]✓[/green]" if stock.get("above_ma20") else "[red]✗[/red]"
            ma50 = "[green]✓[/green]" if stock.get("above_ma50") else "[red]✗[/red]"

            table.add_row(
                theme["theme_name"],
                ticker,
                f"${stock['price']:,.2f}",
                _rsi_color(stock.get("rsi")),
                ma20,
                ma50,
                _color_value(stock.get("return_1d")),
                _color_value(stock.get("return_1w")),
                _color_value(stock.get("return_1m")),
                f"{stock.get('volume_ratio', 0):.1f}x",
                stock.get("signal", ""),
            )

    console.print()
    console.print(table)


def show_ai_analysis(ai_text: str):
    """Claude AI 분석 결과를 패널로 표시한다."""
    console.print()
    console.print(Panel(
        Markdown(ai_text),
        title="🤖 Claude AI 분석",
        border_style="magenta",
        padding=(1, 2),
    ))


def show_header():
    """대시보드 헤더를 표시한다."""
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    console.print()
    console.print(Panel(
        f"[bold cyan]Swing Trader[/bold cyan] — 테마별 자금 흐름 추적\n"
        f"[dim]\"지금 돈이 어디로 몰리고 있는가?\"[/dim]\n"
        f"[dim]업데이트: {now}[/dim]",
        border_style="cyan",
    ))


def show_dashboard(analysis: dict, ai_text: str | None = None):
    """
    전체 대시보드를 한번에 표시한다.

    매개변수:
      analysis: analyzer.analyze_all()의 반환값
      ai_text: Claude AI 분석 결과 (없으면 생략)
    """
    show_header()
    show_benchmark(analysis)
    show_ranking(analysis)
    show_top_movers(analysis)
    show_signals(analysis)

    if ai_text:
        show_ai_analysis(ai_text)

    console.print()
    console.print("[dim]─" * 60 + "[/dim]")
    console.print("[dim]  * 투자는 본인 책임입니다. 이 데이터는 참고용입니다.[/dim]")
    console.print()
