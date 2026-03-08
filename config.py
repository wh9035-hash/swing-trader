"""
Swing Trader 설정 파일
- API 키, 경로, 상수 등 한곳에서 관리
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# .env 파일 로드
load_dotenv(Path(__file__).parent / ".env")

# ─── 프로젝트 경로 ───
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "cache"
THEMES_FILE = DATA_DIR / "themes.json"
DB_PATH = CACHE_DIR / "market_data.db"

# 폴더가 없으면 자동 생성
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# ─── API 키 ───
# 환경변수에서 읽어옴 (.env 파일 또는 시스템 환경변수)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

# ─── 데이터 수집 설정 ───
COLLECT_PERIOD = "3mo"       # yfinance 수집 기간 (3개월)
COLLECT_INTERVAL = "1d"      # 일봉 데이터
CACHE_HOURS = 6              # 캐시 유효 시간 (6시간 이내면 API 안 때림)

# ─── 기술적 분석 설정 ───
RSI_PERIOD = 14              # RSI 계산 기간
MA_SHORT = 20                # 단기 이동평균 (20일)
MA_LONG = 50                 # 장기 이동평균 (50일)
VOLUME_SPIKE_THRESHOLD = 2.0 # 거래량 스파이크 기준 (평소의 2배)

# ─── AI 분석 설정 ───
AI_MODEL = "claude-sonnet-4-6"  # 최신 Sonnet
AI_MAX_TOKENS = 2000

# ─── 벤치마크 ───
BENCHMARK_TICKER = "SPY"     # S&P 500 ETF (상대강도 비교용)

# ─── 텔레그램 봇 ───
TELEGRAM_TOKEN = "8350940255:AAHfGAo-YdcEw0lybuDIp9ouvMhUJQLXVR8"
TELEGRAM_CHAT_ID = "6178064381"
TELEGRAM_SEND_HOUR = 8      # 매일 오전 8시에 보내기 (한국시간)
