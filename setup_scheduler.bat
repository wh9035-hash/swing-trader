@echo off
chcp 65001 >nul 2>&1
echo ============================================
echo   Swing Trader - 매일 자동 텔레그램 알림 등록
echo ============================================
echo.

:: 작업 스케줄러에 등록 (매일 오전 8시)
schtasks /create /tn "SwingTrader_Telegram" /tr "C:\Python314\python.exe \"D:\claude code\swing-trader\telegram_bot.py\"" /sc daily /st 08:00 /f

if %errorlevel%==0 (
    echo.
    echo   ✓ 등록 완료! 매일 오전 8시에 텔레그램으로 리포트가 전송됩니다.
    echo.
    echo   확인: 작업 스케줄러 열기 → SwingTrader_Telegram 검색
    echo   삭제: schtasks /delete /tn "SwingTrader_Telegram" /f
) else (
    echo.
    echo   ✗ 등록 실패! 관리자 권한으로 다시 실행해주세요.
    echo   이 파일을 우클릭 → "관리자 권한으로 실행"
)

echo.
pause
