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
