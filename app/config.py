"""한숨에(가칭) 설정 — 이름·포트·판 번호·출처·브리핑 시각은 여기 한 곳에서만 바꾼다."""
from __future__ import annotations

from pathlib import Path

from news_feed.sources import Feed

APP_NAME = "한숨에"            # 가칭 — 성현님이 바꾸면 이 줄만 고친다(화면 제목·홈 화면 이름·알림 모두 여기서 읽음)
APP_SHORT = "한숨에"
VER = "v4"                     # app/web/app.js 의 VER 와 같이 올린다(다르면 폰에 「새 판」 띠)
PORT = 18774

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "app" / "web"
KEYS = ROOT / "app" / "keys"            # 웹 푸시 열쇠 — git 제외, 출력 금지
DATA = ROOT / "data" / "app"            # 앱 기록(data/ 는 git 제외)
EVENTS = ROOT / "data" / "news_events.jsonl"   # 기존 수집기 기록 — 읽기만
HANTOL_INBOX = Path(r"C:\CodexProjects\hantol\줍기")   # 한톨에 1층 줍기 자리(.gitignore 안) — 기술 신호를 여기에도 둔다

TABS = (   # (키, 화면 이름)
    ("ai", "AI"),          # 폰 탭 한 줄에 다 보이게 짧게(12-12 「경제·코」 잘림)
    ("estate", "부동산"),
    ("econ", "경제"),
    ("edu", "교육"),
    ("world", "세계"),
)
TAB_KEYS = tuple(k for k, _ in TABS)

# 앱이 따로 모으는 출처(12-12 점검: robots.txt가 AI 봇을 막지 않고, 공식 RSS/Atom). group 칸에 탭 키를 쓴다.
APP_FEEDS: tuple[Feed, ...] = (
    Feed("Simon Willison", "https://simonwillison.net/atom/everything/", "ai", 0.9),
    Feed("Hacker News", "https://hnrss.org/frontpage?points=200", "ai", 0.8),
    Feed("OpenAI", "https://openai.com/news/rss.xml", "ai", 1.0),
    Feed("Google DeepMind", "https://deepmind.google/blog/rss.xml", "ai", 1.0),
    Feed("Google AI", "https://blog.google/technology/ai/rss/", "ai", 1.0),
    Feed("Hugging Face", "https://huggingface.co/blog/feed.xml", "ai", 0.9),
    Feed("Claude Code", "https://github.com/anthropics/claude-code/releases.atom", "ai", 1.0),
    Feed("과기정통부", "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=94", "ai", 1.0, "ko"),
    Feed("AI타임스", "https://www.aitimes.com/rss/allArticle.xml", "ai", 0.8, "ko"),
    Feed("ZDNet Korea", "https://feeds.feedburner.com/zdkorea", "ai", 0.8, "ko"),
    Feed("전자신문", "https://rss.etnews.com/Section902.xml", "ai", 0.8, "ko"),
    Feed("한국경제 IT", "https://www.hankyung.com/feed/it", "ai", 0.8, "ko"),
    Feed("한국경제 부동산", "https://www.hankyung.com/feed/realestate", "estate", 0.85, "ko"),
    Feed("이데일리 부동산", "http://rss.edaily.co.kr/realestate_news.xml", "estate", 0.8, "ko"),
    Feed("교육플러스", "https://www.edpl.co.kr/rss/allArticle.xml", "edu", 0.8, "ko"),
    Feed("베리타스알파", "https://www.veritas-a.com/rss/allArticle.xml", "edu", 0.8, "ko"),
    Feed("동아일보 국제", "https://rss.donga.com/international.xml", "world", 0.85, "ko"),
)
WORLD_EVENT_SOURCES = ("Hankyung World", "Newsis World")   # 기존 수집기에서 🌏 로 보내는 출처
ESTATE_WORDS = ("부동산", "아파트", "집값", "전세", "월세", "청약", "분양", "주택", "재건축", "재개발", "공시가")

GATHER_EVERY_MIN = 15
# 브리핑: (종류, 요일(None=매일, 0=월), 시, 분). 30분 전에 만들기 시작하고(batch가 늦을 수 있음) 그 시각 전에는 알리지 않는다.
SLOTS = (("morning", None, 7, 0), ("evening", None, 18, 30), ("weekly", 0, 7, 10))
LEAD_MIN = 30
LATE_OK_H = 3                  # 서버가 꺼져 있다 켜지면 3시간 안 놓친 판은 늦게라도 만든다
PUSH_HOURS = (7, 21)
LOCAL_MODEL = "gemma4:12b"
ASK = Path(r"C:\CodexProjects\_shared\ai\ask.py")
