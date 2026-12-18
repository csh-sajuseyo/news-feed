"""NEWS_FEED_AI off (default): no Claude client at all, Upbit notice rows keep source/id/title/coins/published_at."""
import json
from datetime import datetime, timedelta, timezone

from news_feed.collector import Collector, load_config, rule_coins
from news_feed.sources import Fetcher, RawItem


class FakeFetcher:
    def __init__(self, items):
        self.items, self.asked = items, []

    def collect(self, only=None):
        self.asked.append(only)
        return list(self.items), {"Upbit": f"ok:{len(self.items)}"}


def test_ai_default_off(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=fake\n", encoding="utf-8")
    assert load_config(env)["ai"] is False
    env.write_text("ANTHROPIC_API_KEY=fake\nNEWS_FEED_AI=on\n", encoding="utf-8")
    assert load_config(env)["ai"] is True


def test_rule_coins():
    assert rule_coins("리추얼(RITUAL) 입출금 일시 중단 안내") == ["RITUAL"]
    assert rule_coins("SOON/KRW 거래 수수료 무료 이벤트") == ["SOON"]
    assert rule_coins("에이(AAA), 비(BBB) KRW 마켓 디지털 자산 추가") == ["AAA", "BBB"]
    assert rule_coins("12월 1주차 GAS 지급 안내") == []


def test_ai_off_collects_notice_rows_without_claude(tmp_path):
    (tmp_path / "briefs.jsonl").write_text(json.dumps({"id": "old", "slot": "x"}) + "\n", encoding="utf-8")
    cfg = {"api_key": "fake-key", "base_url": None, "model": "claude-haiku-5-5", "cap": 1.0, "interval": 300,
           "ai": False, "brief_times": ["08:20"], "shared_dir": ""}
    pub = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")  # 고정 날짜는 시간이 지나면 낡은 글로 걸러진다
    it = RawItem("Upbit", "upbit_notice", "리추얼(RITUAL) KRW 마켓 디지털 자산 추가",
                 "https://upbit.com/service_center/notice?id=1", pub, group="exchange")
    col = Collector(cfg, data_dir=tmp_path, fetcher=FakeFetcher([it]), macro=False)
    assert col.classifier is col.briefer is col.summarizer is col.weekly is None
    s = col.run_once({"Upbit"})
    assert s["classified"] == 0 and s["cost_usd"] == 0 and s["classify_stopped"] == "ai off"
    assert col.fetcher.asked == [{"Upbit"}]
    row = json.loads((tmp_path / "news_events.jsonl").read_text(encoding="utf-8"))
    assert row["source_kind"] == "upbit_notice" and row["coins"] == ["RITUAL"]
    feed = json.loads((tmp_path / "feed.json").read_text(encoding="utf-8"))
    assert feed["brief"] is None  # the old brief is not shown as if it were current
    item = feed["items"][0]
    assert {k: item[k] for k in ("source", "id", "title", "coins", "published_at")} == {
        "source": "Upbit", "id": it.id, "title": it.title, "coins": ["RITUAL"],
        "published_at": pub}


def test_collect_only_named_sources():
    f = Fetcher()
    called = []
    f.jobs = lambda: [("A", lambda: called.append("A") or []), ("Upbit", lambda: called.append("U") or [])]
    _, status = f.collect({"Upbit"})
    assert called == ["U"] and list(status) == ["Upbit"]


def test_ai_status_stalled():
    from datetime import datetime, timezone
    from news_feed.feed import ai_status
    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    old = {"classified": True, "collected_at": "2026-12-13T03:00:00+00:00"}
    new = {"classified": False, "source": "CoinDesk", "collected_at": "2026-12-13T11:00:00+00:00"}
    assert ai_status([old, new], now, True)["stalled"] is True       # 6시간 넘게 판단 없음 + 대기 소식
    assert ai_status([old], now, True)["stalled"] is False            # 대기 소식 없으면 정상
    assert ai_status([new, {**old, "collected_at": "2026-12-13T10:00:00+00:00"}], now, True)["stalled"] is False
    assert ai_status([], now, False)["message"] == "판단 멈춤"        # 꺼져 있으면 항상 멈춤 표시


def test_ai_status_brief_stalled():
    from datetime import datetime, timezone
    from news_feed.feed import ai_status
    now = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
    assert ai_status([], now, True, "2026-12-12T05:21:46+00:00")["message"] == "브리핑 멈춤"
    assert ai_status([], now, True, "2026-12-13T20:00:00+00:00")["stalled"] is False


def test_meta_passes_stall_message(tmp_path, monkeypatch):
    from app import server, config
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "feed.json").write_text(json.dumps({"ai_status": {"stalled": True, "message": "브리핑 멈춤"}}), encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    m = server.meta()
    assert m["ai_stalled"] is True and m["ai_message"] == "브리핑 멈춤"
