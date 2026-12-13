"""2026-11-29: Korean economy sources in, AI-crawler-blocking outlets out; briefs give an age instead of 「새 소식 없음」."""
from datetime import datetime, timedelta, timezone

from news_feed import brief
from news_feed.sources import RSS_FEEDS


def test_blocking_outlets_out_korean_economy_in():
    names = {f.name for f in RSS_FEEDS}
    assert not names & {"Yonhap", "CNBC", "BBC"}
    assert {"MOEF", "Hankyung", "Hankyung World", "Newsis", "Newsis World", "Edaily", "BOK", "Fed", "BLS"} <= names


def test_brief_input_carries_each_items_age_and_never_asks_for_no_news_line():
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    row = {"id": "a", "source": "Hankyung", "group": "macro", "title": "t", "classified": True, "importance": 3,
           "published_at": (now - timedelta(hours=3, minutes=10)).isoformat()}
    inp, _ = brief.build_inputs([row], {}, [], now)
    assert inp["news"][0]["age_h"] == 3
    assert '"새 소식 없음 —"' not in brief.SYSTEM and "Never write" in brief.SYSTEM


def test_korean_feed_zoneless_date_is_kst_and_euc_kr_parses():
    from news_feed.sources import KST, parse_feed
    xml = '<?xml version="1.0" encoding="euc-kr"?><rss><channel><item><title>코스피 상승</title><link>https://m.example/1</link>' \
          '<pubDate>2026-12-13 18:20:22</pubDate></item></channel></rss>'
    it = parse_feed(xml.encode("cp949"), "머니투데이", 0.8, "econ", KST)[0]
    assert it.title == "코스피 상승" and it.published_at == "2026-12-13T09:20:22+00:00"


def test_app_feeds_skip_ai_blocking_outlets_and_carry_country():
    from app.config import APP_FEEDS
    hosts = " ".join(f.url for f in APP_FEEDS)
    for blocked in ("yna.co.kr", "hani.co.kr", "khan.co.kr", "mk.co.kr", "sedaily.com", "blockmedia", "kmib"):
        assert blocked not in hosts                                     # robots.txt가 Claude·일반 수집기를 막는 곳(12-13 점검; GPTBot만 막는 곳은 12-13부터 씀)
    assert all(f.country for f in APP_FEEDS) and all(f.lean for f in APP_FEEDS if f.country == "kr")
