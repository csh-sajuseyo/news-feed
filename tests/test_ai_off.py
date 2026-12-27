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


def test_env_overrides_and_local_only(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=real-key\n", encoding="utf-8")
    monkeypatch.setenv("NEWS_FEED_AI", "on")
    monkeypatch.setenv("NEWS_FEED_MODEL", "m1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "shell-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://evil.example")
    monkeypatch.setenv("NEWS_FEED_LOCAL_URL", "http://evil.example:11434")
    c = load_config(env)
    assert c["ai"] is True and c["model"] == "m1"
    assert c["api_key"] == "real-key" and c["base_url"] is None and c["local"] is False
    monkeypatch.setenv("NEWS_FEED_LOCAL_URL", "http://127.0.0.1:11434/")
    c = load_config(env)
    assert c["local"] is True and c["api_key"] == "local" and c["base_url"] == "http://127.0.0.1:11434"


def test_local_classifier_one_batch_and_id_check(tmp_path, monkeypatch):
    import json as _j
    from types import SimpleNamespace
    from news_feed import classifier as C
    from news_feed.budget import DailyBudget
    from tests.test_news_feed import items
    its = items(10)
    ev = lambda i: {"id": i, "coins": [], "event_type": "other", "direction": "neutral", "importance": 2,
                    "summary_ko": "a", "why": "", "crypto_impact": ""}
    calls = []

    def fake_post(url, payload):
        calls.append(url)
        ids = [_j.loads(l)["id"] for l in payload["messages"][1]["content"].splitlines()[1:] if l.startswith("{\"id")]
        good = len(calls) == 1
        out = [ev(i) for i in ids] if good else [ev("wrong")]
        return {"message": {"content": _j.dumps({"events": out})}, "done_reason": "stop",
                "prompt_eval_count": 10, "eval_count": 5}
    monkeypatch.setattr(C, "_post_json", fake_post)
    monkeypatch.setattr(C, "_loaded_ctx", lambda u: 32768)
    clf = C.Classifier("local", "qwen3.6:35b-a3b", DailyBudget(tmp_path / "l.json", 2.0, "qwen3.6:35b-a3b"),
                       "http://127.0.0.1:11434", local=True)
    got, _, stop = clf.classify(its)
    assert len(calls) == 1 and calls[0].endswith("/api/chat") and len(got) == 4 and stop is None
    got, _, stop = clf.classify(its)  # wrong ids -> nothing accepted
    assert got == {} and "ids do not match" in stop


def test_local_loaded_ctx_and_per_call(monkeypatch):
    import io
    import json as _j
    from news_feed import classifier as C
    mk = lambda body: (lambda u, timeout=0: io.BytesIO(_j.dumps(body).encode()))
    monkeypatch.setattr(C.urllib.request, "urlopen", mk({"models": [{"context_length": 32768}]}))
    assert C._loaded_ctx("http://x") == 32768
    monkeypatch.setattr(C.urllib.request, "urlopen", mk({"models": []}))
    assert C._loaded_ctx("http://x") == C.LOCAL_NUM_CTX == 49152
    assert C.LOCAL_TIMEOUT == 90.0


def test_local_relabel_picks_only_what_it_sends(tmp_path):
    from datetime import datetime, timezone
    from news_feed import collector as K
    from news_feed.budget import DailyBudget
    from news_feed import classifier as C
    now = datetime.now(timezone.utc)
    rows = [{"id": f"r{i}", "title": f"t{i}", "source": "s", "published_at": now.isoformat(), "classified": False}
            for i in range(20)]
    (tmp_path / "news_events.jsonl").write_text("\n".join(__import__("json").dumps(r) for r in rows), encoding="utf-8")
    seen = []

    class Fake:
        reserve = 0.0
        per_call = C.LOCAL_BATCH
        def classify(self, items):
            seen.append(len(items))
            return {}, 0.0, "boom"
    c = K.Collector.__new__(K.Collector)
    c.classifier, c.data_dir, c._relabel_tried, c._relabel_fails = Fake(), tmp_path, set(), {}
    c._reserve = lambda n: 0.0
    c.cfg = {"model": "m"}
    c.relabel(now)
    assert seen == [4] and len(c._relabel_fails) == 4  # only the 4 really sent are counted as failed
    Fake.classify = lambda self, items: ({}, 0.0, "TimeoutError: timed out")
    c._relabel_fails = {}
    c.relabel(now); c.relabel(now); c.relabel(now)
    assert c._relabel_fails == {}  # 모델이 바빠 시간 초과면 실패로 세지 않는다(두 번 세면 그 기사는 영영 다시 안 보냄)
    Fake.classify = lambda self, items: ({}, 0.0, "HTTPError: HTTP Error 503: Service Unavailable")
    c.relabel(now); c.relabel(now)
    assert c._relabel_fails == {}  # 두뇌 문이 바쁨·공부 중이라 거절한 것도 같다


def test_local_never_builds_a_briefer(tmp_path):
    cfg = {"local": True, "api_key": "local", "base_url": "http://127.0.0.1:9", "model": "qwen3.6:35b-a3b", "cap": 1.0,
           "ai": True, "ai_plus": False, "brief_times": ["08:20"], "shared_dir": ""}  # same switches as START_HIDDEN.ps1
    col = Collector(cfg, data_dir=tmp_path, fetcher=FakeFetcher([]), macro=False)
    assert col.classifier is not None and col.briefer is None
    assert Collector({**cfg, "ai_plus": True}, data_dir=tmp_path, fetcher=FakeFetcher([]), macro=False).briefer is None
