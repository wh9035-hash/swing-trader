"""
텔레그램 봇 (telegram_bot.py)
================================
분석 결과를 텔레그램으로 보내주는 스크립트.

[기능]
  1. 한번 실행: python telegram_bot.py          → 지금 바로 분석 결과 전송
  2. 매일 자동: python telegram_bot.py --daily   → 매일 정해진 시간에 자동 전송
  3. 테스트:    python telegram_bot.py --test    → "연결 성공" 메시지만 전송

[텔레그램 메시지 구성]
  📌 벤치마크 (SPY) 상태
  📊 모멘텀 랭킹 Top 5 / Bottom 5
  🟢🔴 자금 유입/유출 Top 3
  🎯 주요 시그널 (롱/숏)
  ⚡ 롱/숏 통계 판정 요약
"""
import argparse
import asyncio
import sys
import os
import time
from datetime import datetime

# Windows 콘솔 UTF-8
if sys.platform == "win32":
    os.system("chcp 65001 > nul 2>&1")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from telegram import Bot
from telegram.constants import ParseMode  # HTML 모드 사용

from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_SEND_HOUR


def _build_message(analysis: dict, verdicts: dict) -> str:
    """
    분석 결과를 텔레그램 HTML 메시지로 변환한다.
    텔레그램은 4096자 제한이 있어서 핵심만 간결하게.
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = []

    # ─── 헤더 ───
    lines.append(f"📊 <b>Swing Trader 일일 리포트</b>")
    lines.append(f"<i>{now}</i>")
    lines.append("")

    # ─── 벤치마크 ───
    b = analysis.get("benchmark", {})
    if b:
        rsi = b.get("rsi")
        rsi_emoji = "🔴" if rsi and rsi > 70 else "🟢" if rsi and rsi < 30 else "🟡"
        ret_1w = b.get("return_1w")
        ret_str = f"{ret_1w:+.2f}%" if ret_1w is not None else "N/A"
        lines.append(f"📌 <b>SPY</b> ${b.get('price', 0):.2f} | RSI {rsi_emoji}{rsi:.0f} | 1주 {ret_str} | {b.get('signal', '')}")
        lines.append("")

    # ─── 모멘텀 랭킹 ───
    lines.append("<b>모멘텀 랭킹</b>")
    ranking = analysis["ranking"]
    for t in ranking[:5]:
        v = verdicts.get(t["theme_name"], {})
        verdict_str = v.get("verdict", "")
        ret = t["avg_return_1w"]
        emoji = "🟢" if ret > 0 else "🔴" if ret < 0 else "⚪"
        lines.append(f"  {emoji} #{t['rank']} <b>{t['theme_name']}</b> {ret:+.2f}% [{verdict_str}]")
    lines.append("  ···")
    for t in ranking[-3:]:
        v = verdicts.get(t["theme_name"], {})
        verdict_str = v.get("verdict", "")
        ret = t["avg_return_1w"]
        emoji = "🟢" if ret > 0 else "🔴" if ret < 0 else "⚪"
        lines.append(f"  {emoji} #{t['rank']} <b>{t['theme_name']}</b> {ret:+.2f}% [{verdict_str}]")
    lines.append("")

    # ─── 자금 유입/유출 ───
    lines.append("<b>자금 흐름</b>")
    lines.append("  🟢 유입: " + " / ".join(
        f"<b>{t['theme_name']}</b>({t['avg_return_1w']:+.1f}%)" for t in ranking[:3]
    ))
    lines.append("  🔴 유출: " + " / ".join(
        f"<b>{t['theme_name']}</b>({t['avg_return_1w']:+.1f}%)" for t in ranking[-3:]
    ))
    lines.append("")

    # ─── 주요 시그널 ───
    signals = []
    for theme in ranking:
        for ticker, stock in theme["stocks"].items():
            sig = stock.get("signal", "")
            if "관망" in sig:
                continue
            signals.append((theme["theme_name"], ticker, stock))

    if signals:
        lines.append("🎯 <b>주요 시그널</b>")
        for theme_name, ticker, s in signals[:10]:
            lines.append(
                f"  {s['signal']} <b>{ticker}</b> ${s['price']:.0f} "
                f"RSI {s.get('rsi', 0):.0f} 거래량 {s.get('volume_ratio', 0):.1f}x"
            )
        lines.append("")

    # ─── 롱/숏 판정 요약 ───
    long_themes = [n for n, v in verdicts.items() if "롱" in v.get("verdict", "")]
    short_themes = [n for n, v in verdicts.items() if "숏" in v.get("verdict", "")]

    if long_themes or short_themes:
        lines.append("⚡ <b>통계 판정 요약</b>")
        if long_themes:
            lines.append(f"  🟢 롱: {', '.join(long_themes)}")
        if short_themes:
            lines.append(f"  🔴 숏: {', '.join(short_themes)}")
        lines.append("")

    lines.append("<i>* 투자는 본인 책임입니다</i>")

    return "\n".join(lines)


async def send_message(text: str):
    """텔레그램 메시지를 전송한다."""
    bot = Bot(token=TELEGRAM_TOKEN)
    # 4096자 제한 처리
    if len(text) > 4096:
        text = text[:4090] + "\n\\.\\.\\."

    await bot.send_message(
        chat_id=TELEGRAM_CHAT_ID,
        text=text,
        parse_mode=ParseMode.HTML,
    )


async def send_test():
    """연결 테스트 메시지를 보낸다."""
    bot = Bot(token=TELEGRAM_TOKEN)
    await bot.send_message(
        chat_id=TELEGRAM_CHAT_ID,
        text="✅ Swing Trader 봇 연결 성공!\n테스트 메시지입니다.",
    )
    print("  ✓ 테스트 메시지 전송 완료!")


def run_analysis():
    """데이터 수집 + 분석 + 판정을 실행한다."""
    from collector import collect_all
    from analyzer import analyze_all
    from web_dashboard import _compute_theme_verdict

    print("  → 데이터 수집 중...")
    all_data = collect_all()

    print("  → 분석 중...")
    analysis = analyze_all(all_data)

    print("  → 롱/숏 판정 중...")
    verdicts = {}
    for theme in analysis["ranking"]:
        verdicts[theme["theme_name"]] = _compute_theme_verdict(theme)

    return analysis, verdicts


def send_now():
    """지금 바로 분석 후 전송한다."""
    print("\n📊 분석 실행 중...")
    analysis, verdicts = run_analysis()

    print("\n📱 텔레그램 전송 중...")
    text = _build_message(analysis, verdicts)
    asyncio.run(send_message(text))
    print("  ✓ 전송 완료!")


def run_daily():
    """
    매일 정해진 시간에 자동 전송한다.
    이 함수는 무한루프로 돌면서 시간을 체크한다.
    """
    print(f"\n⏰ 매일 오전 {TELEGRAM_SEND_HOUR}시에 자동 전송 모드")
    print("  (Ctrl+C로 종료)")

    sent_today = False

    while True:
        now = datetime.now()
        current_hour = now.hour

        # 지정된 시간이 되면 전송
        if current_hour == TELEGRAM_SEND_HOUR and not sent_today:
            print(f"\n[{now.strftime('%Y-%m-%d %H:%M')}] 일일 리포트 전송 시작...")
            try:
                send_now()
                sent_today = True
            except Exception as e:
                print(f"  ✗ 전송 실패: {e}")

        # 날짜가 바뀌면 리셋
        if current_hour == 0:
            sent_today = False

        # 1분마다 체크
        time.sleep(60)


def main():
    parser = argparse.ArgumentParser(description="Swing Trader - 텔레그램 봇")
    parser.add_argument("--test", action="store_true", help="연결 테스트 메시지만 전송")
    parser.add_argument("--daily", action="store_true", help="매일 자동 전송 모드")
    args = parser.parse_args()

    print("=" * 50)
    print("  Swing Trader - 텔레그램 봇")
    print("=" * 50)

    if args.test:
        asyncio.run(send_test())
    elif args.daily:
        # 시작할 때 한 번 보내고, 이후 매일 자동
        print("\n📱 시작 시 첫 리포트 전송...")
        try:
            send_now()
        except Exception as e:
            print(f"  ⚠ 첫 전송 실패 (스케줄은 계속): {e}")
        run_daily()
    else:
        send_now()


if __name__ == "__main__":
    main()
