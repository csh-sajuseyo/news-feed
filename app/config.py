"""한숨에(가칭) 설정 — 이름·포트·판 번호·출처·브리핑 시각은 여기 한 곳에서만 바꾼다."""
from __future__ import annotations

from pathlib import Path
import re

from news_feed.sources import Feed

APP_NAME = "한숨에"            # 가칭 — 성현님이 바꾸면 이 줄만 고친다(화면 제목·홈 화면 이름·알림 모두 여기서 읽음)
APP_SHORT = "한숨에"
VER = "v25"                     # app/web/app.js 의 VER 와 같이 올린다(다르면 폰에 「새 판」 띠)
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

# 앱이 따로 모으는 출처. group 칸에 탭 키를 쓴다. 넣는 기준(12-12·12-13 점검, docs/SOURCES.md):
# 공식 RSS/Atom이고 robots.txt가 우리 수집 주체(Claude·일반 수집기)를 막지 않을 것(12-13 바꿈: GPTBot만 막는 곳은 씀. 11-29 「AI 봇을 막으면 안 씀」을 대신함). 제목·링크·설명만 남김.
APP_FEEDS: tuple[Feed, ...] = (
    Feed("Simon Willison", "https://simonwillison.net/atom/everything/", "ai", 0.9, country="us"),
    Feed("Hacker News", "https://hnrss.org/frontpage?points=200", "ai", 0.8, country="us"),
    Feed("OpenAI", "https://openai.com/news/rss.xml", "ai", 1.0, country="us"),
    Feed("Google DeepMind", "https://deepmind.google/blog/rss.xml", "ai", 1.0, country="us"),
    Feed("Google AI", "https://blog.google/technology/ai/rss/", "ai", 1.0, country="us"),
    Feed("Hugging Face", "https://huggingface.co/blog/feed.xml", "ai", 0.9, country="us"),
    Feed("Claude Code", "https://github.com/anthropics/claude-code/releases.atom", "ai", 1.0, country="us"),
    Feed("과기정통부", "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=94", "ai", 1.0, "ko", "kr", "정부 보도자료"),
    Feed("AI타임스", "https://www.aitimes.com/rss/allArticle.xml", "ai", 0.8, "ko", "kr", "AI 전문지"),
    Feed("ZDNet Korea", "https://feeds.feedburner.com/zdkorea", "ai", 0.8, "ko", "kr", "IT 전문지"),
    Feed("전자신문", "https://rss.etnews.com/Section902.xml", "ai", 0.8, "ko", "kr", "IT 전문지"),
    Feed("한국경제 IT", "https://www.hankyung.com/feed/it", "ai", 0.8, "ko", "kr", "경제지"),
    Feed("동아일보 IT", "https://rss.donga.com/science.xml", "ai", 0.85, "ko", "kr", "종합지·보수"),
    Feed("테크M", "https://www.techm.kr/rss/allArticle.xml", "ai", 0.75, "ko", "kr", "IT 전문지"),
    Feed("바이라인네트워크", "https://byline.network/feed/", "ai", 0.75, "ko", "kr", "IT 전문지"),
    Feed("블로터", "https://www.bloter.net/rss/allArticle.xml", "ai", 0.75, "ko", "kr", "IT 전문지"),
    Feed("아주경제 AI", "https://www.ajunews.com/rss/ai.xml", "ai", 0.7, "ko", "kr", "경제지"),
    Feed("한국경제 부동산", "https://www.hankyung.com/feed/realestate", "estate", 0.85, "ko", "kr", "경제지"),
    Feed("이데일리 부동산", "http://rss.edaily.co.kr/realestate_news.xml", "estate", 0.8, "ko", "kr", "경제지"),
    Feed("파이낸셜뉴스 부동산", "https://www.fnnews.com/rss/r20/fn_realnews_realestate.xml", "estate", 0.8, "ko", "kr", "경제지"),
    Feed("이투데이 부동산", "https://rss.etoday.co.kr/eto/land_news.xml", "estate", 0.75, "ko", "kr", "경제지"),
    Feed("헤럴드경제 부동산", "https://biz.heraldcorp.com/rss/google/realestate", "estate", 0.8, "ko", "kr", "경제지"),
    Feed("하우징헤럴드", "https://www.housingherald.co.kr/rss/allArticle.xml", "estate", 0.7, "ko", "kr", "주택·정비사업 전문지"),
    Feed("한국주택경제", "https://www.arunews.com/rss/allArticle.xml", "estate", 0.7, "ko", "kr", "주택·정비사업 전문지"),
    Feed("동아일보 경제", "https://rss.donga.com/economy.xml", "econ", 0.85, "ko", "kr", "종합지·보수"),
    Feed("SBS 경제", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=02", "econ", 0.85, "ko", "kr", "지상파 방송"),
    Feed("파이낸셜뉴스", "https://www.fnnews.com/rss/r20/fn_realnews_economy.xml", "econ", 0.8, "ko", "kr", "경제지"),
    Feed("머니투데이 증권", "https://rss.mt.co.kr/mt_news_stock.xml", "econ", 0.8, "ko", "kr", "경제지"),
    Feed("조선일보 경제", "https://www.chosun.com/arc/outboundfeeds/rss/category/economy/?outputType=xml", "econ", 0.85, "ko", "kr", "종합지·보수"),
    Feed("오마이뉴스 경제", "https://rss.ohmynews.com/rss/economy.xml", "econ", 0.8, "ko", "kr", "인터넷 매체·진보"),
    Feed("헤럴드경제", "https://biz.heraldcorp.com/rss/google/economy", "econ", 0.8, "ko", "kr", "경제지"),
    Feed("아주경제", "https://www.ajunews.com/rss/economy.xml", "econ", 0.75, "ko", "kr", "경제지"),
    Feed("토큰포스트", "https://www.tokenpost.kr/rss", "econ", 0.7, "ko", "kr", "코인 전문지"),
    Feed("디지털애셋", "https://www.digitalasset.works/rss/allArticle.xml", "econ", 0.7, "ko", "kr", "코인 전문지"),
    Feed("교육플러스", "https://www.edpl.co.kr/rss/allArticle.xml", "edu", 0.8, "ko", "kr", "교육 전문지"),
    Feed("베리타스알파", "https://www.veritas-a.com/rss/allArticle.xml", "edu", 0.8, "ko", "kr", "입시 전문지"),
    Feed("한국교육신문", "https://www.hangyo.com/data/rss/news.xml", "edu", 0.8, "ko", "kr", "교총 발행"),
    Feed("에듀프레스", "https://www.edupress.kr/rss/allArticle.xml", "edu", 0.75, "ko", "kr", "교육 전문지"),
    Feed("동아일보 국제", "https://rss.donga.com/international.xml", "world", 0.85, "ko", "kr", "종합지·보수"),
    Feed("SBS 국제", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=07", "world", 0.85, "ko", "kr", "지상파 방송"),
    Feed("조선일보 국제", "https://www.chosun.com/arc/outboundfeeds/rss/category/international/?outputType=xml", "world", 0.85, "ko", "kr", "종합지·보수"),
    Feed("파이낸셜뉴스 국제", "https://www.fnnews.com/rss/r20/fn_realnews_international.xml", "world", 0.8, "ko", "kr", "경제지"),
    # 12-21 레이더로 넓힘(성현님 「다 빨아들이고」). 아래 새 분야(science·policy·society·design·opinion)는 한톨에 뉴스 탭이 쓴다.
    # 넣기 전 robots.txt 확인: Claude 수집기를 막는 곳(Nature·MIT Tech Review·The Verge·TechCrunch·Guardian·Al Jazeera·France24·The Conversation·VoxEU·UN)은 뺌.
    Feed("Phys.org", "https://phys.org/rss-feed/", "science", 0.85, country="us", lean="과학 전문지"),
    Feed("ScienceDaily", "https://www.sciencedaily.com/rss/top/science.xml", "science", 0.8, country="us", lean="과학 전문지"),
    Feed("Quanta", "https://www.quantamagazine.org/feed/", "science", 0.9, country="us", lean="과학 전문지"),
    Feed("MIT News", "https://news.mit.edu/rss/feed", "science", 0.9, country="us", lean="연구기관"),
    Feed("NASA", "https://www.nasa.gov/news-release/feed/", "science", 1.0, country="us", lean="정부기관"),
    Feed("Our World in Data", "https://ourworldindata.org/atom.xml", "science", 0.95, country="uk", lean="연구기관"),
    Feed("arXiv cs.AI", "https://rss.arxiv.org/rss/cs.AI", "ai", 0.7, country="us", lean="논문(심사 전)"),
    Feed("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "ai", 0.85, country="us", lean="기술 매체"),
    Feed("NVIDIA", "https://blogs.nvidia.com/feed/", "ai", 0.9, country="us", lean="기업 발표"),
    Feed("Microsoft Research", "https://www.microsoft.com/en-us/research/feed/", "ai", 0.9, country="us", lean="기업 발표"),
    Feed("Latent Space", "https://www.latent.space/feed", "ai", 0.8, country="us", lean="전문가 분석"),
    Feed("Import AI", "https://importai.substack.com/feed", "ai", 0.8, country="us", lean="전문가 분석"),
    Feed("BIS 연설", "https://www.bis.org/doclist/cbspeeches.rss", "econ", 0.95, country="int", lean="국제기구"),
    Feed("한국경제 금융", "https://www.hankyung.com/feed/finance", "econ", 0.8, "ko", "kr", "경제지"),
    Feed("DW", "https://rss.dw.com/rdf/rss-en-all", "world", 0.9, country="de", lean="공영방송"),
    Feed("NPR", "https://feeds.npr.org/1001/rss.xml", "world", 0.9, country="us", lean="공영방송"),
    Feed("EU 집행위", "https://ec.europa.eu/commission/presscorner/api/rss?language=en", "policy", 1.0, country="eu", lean="정부기관"),
    Feed("WHO", "https://www.who.int/rss-feeds/news-english.xml", "policy", 1.0, country="int", lean="국제기구"),
    Feed("미국 관보 AI", "https://www.federalregister.gov/api/v1/documents.rss?conditions%5Bterm%5D=artificial+intelligence", "policy", 1.0, country="us", lean="정부기관"),
    Feed("뉴시스 정치", "https://newsis.com/RSS/politics.xml", "policy", 0.8, "ko", "kr", "통신사"),
    Feed("SBS 정치", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=01", "policy", 0.85, "ko", "kr", "지상파 방송"),
    Feed("뉴시스 사회", "https://newsis.com/RSS/society.xml", "society", 0.8, "ko", "kr", "통신사"),
    Feed("SBS 사회", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=03", "society", 0.85, "ko", "kr", "지상파 방송"),
    Feed("한국경제 사회", "https://www.hankyung.com/feed/society", "society", 0.8, "ko", "kr", "경제지"),
    Feed("오마이뉴스 사회", "https://rss.ohmynews.com/rss/society.xml", "society", 0.8, "ko", "kr", "인터넷 매체·진보"),
    Feed("동아일보 사회", "https://rss.donga.com/national.xml", "society", 0.85, "ko", "kr", "종합지·보수"),
    Feed("뉴시스 문화", "https://newsis.com/RSS/culture.xml", "design", 0.8, "ko", "kr", "통신사"),
    Feed("Dezeen", "https://www.dezeen.com/feed/", "design", 0.85, country="uk", lean="디자인 전문지"),
    Feed("Smashing Magazine", "https://www.smashingmagazine.com/feed/", "design", 0.85, country="de", lean="디자인 전문지"),
    Feed("동아일보 사설", "https://rss.donga.com/editorials.xml", "opinion", 0.7, "ko", "kr", "의견·보수"),
    Feed("한국경제 오피니언", "https://www.hankyung.com/feed/opinion", "opinion", 0.7, "ko", "kr", "의견·경제지"),
)
DAILY_MAX = 80                 # 한 출처가 하루에 쌓을 수 있는 줄(한 곳이 덮지 않게)
WORLD_EVENT_SOURCES = ("Hankyung World", "Newsis World")   # 기존 수집기에서 🌏 로 보내는 출처
# AI 칸: 이 출처는 AI 글만 올리니 그대로, 나머지(IT 종합지)는 제목·설명에 아래 낱말이 있을 때만 보임(12-15 「AI」 칸에 사조그룹·이스타항공 기사)
AI_NATIVE = ("Simon Willison", "Hacker News", "OpenAI", "Google DeepMind", "Google AI", "Hugging Face", "Claude Code",
             "과기정통부", "AI타임스", "아주경제 AI")
AI_WORDS = re.compile(r"(?<![A-Za-z])(AI|GPU|HBM|LLM|SW)(?![A-Za-z])|인공지능|에이전트|GPT|생성형|오픈AI|앤트로픽|엔비디아|제미나이|클로드|딥시크|반도체|데이터센터|로봇|자율주행|해킹|개인정보|보안|클라우드|양자|소프트웨어|알고리즘|빅테크")
ESTATE_WORDS = ("부동산", "아파트", "집값", "전세", "월세", "청약", "분양", "주택", "재건축", "재개발", "공시가")

GATHER_EVERY_MIN = 15
# 브리핑: (종류, 요일(None=매일, 0=월), 시, 분). 60분 전에 만들기 시작하고(아침 판이 06:30 전에 보이게 — 12-22 임무 1112) 그 시각 전에는 알리지 않는다.
SLOTS = (("morning", None, 7, 0), ("evening", None, 18, 30), ("weekly", 0, 7, 10))
LEAD_MIN = 60
LATE_OK_H = 3                  # 서버가 꺼져 있다 켜지면 3시간 안 놓친 판은 늦게라도 만든다
PUSH_HOURS = (7, 21)
MOVED = True                   # 12-21 한톨에 앱 「뉴스」 탭으로 옮김: 화면은 안내만, 알림 안 보냄. 모으기·브리핑은 부품으로 계속 돎
LOCAL_MODEL = "qwen3.6:35b-a3b"   # 수집기·한톨에와 같은 모델(mesa에 늘 떠 있는 것 — 다른 모델을 부르면 다시 올림)
ASK = Path(r"C:\CodexProjects\_shared\ai\ask.py")
