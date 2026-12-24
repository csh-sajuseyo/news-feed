"""정밀진단(12-22 jindan2) NE 표의 회귀 시험: 기사 한 건·파일 한 번의 잘못이 다른 기사·하루 판·돈 상한까지 망가뜨리지 않는다."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import pytest
import requests

from app import brief, config, gather, server
from news_feed import sources
from news_feed.budget import DailyBudget
from news_feed.collector import Collector
from news_feed.sources import RawItem
from news_feed.weekly import Weekly

PAID = "claude-haiku-5-5"
LOCAL = "qwen3.6:35b-a3b"
CFG = {"api_key": "", "base_url": None, "model": PAID, "cap": 1.0, "interval": 300}
PAYWALLED = ('<script type="application/ld+json">{"@type":"NewsArticle","isAccessibleForFree":false}</script>'
             "<p>" + "긴 글입니다. " * 100 + "</p>")


def item(i, published=None, **extra):
    return RawItem("S", "rss", f"기사 {i}", f"https://s/{i}", published, extra=extra)


def collector(tmp_path, its, classifier=None):
    fetcher = SimpleNamespace(items=its)
    fetcher.collect = lambda only=None: (list(fetcher.items), {"S": "ok"})
    return Collector(CFG, data_dir=tmp_path, fetcher=fetcher, classifier=classifier, macro=False)


def saved(tmp_path):
    f = tmp_path / "news_events.jsonl"
    return [json.loads(x)["title"] for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []


# ── NE-1·2: 모으기 ────────────────────────────────────────────────────────
def test_one_paywalled_item_does_not_lose_the_others(tmp_path):
    collector(tmp_path, [item(1), item(2, rss_html=PAYWALLED), item(3)]).run_once()
    assert saved(tmp_path) == ["기사 1", "기사 2", "기사 3"]      # 유료 기사도 제목·링크는 남는다


def test_one_broken_item_is_skipped_alone(tmp_path):
    c = collector(tmp_path, [item(1), item(2, published="날짜 아님"), item(3)])
    assert c.run_once()["item_errors"] == 1
    assert saved(tmp_path) == ["기사 1", "기사 3"]
    c.fetcher.items = [item(2)]                                  # 고쳐져서 다시 오면 들어온다
    c.run_once()
    assert saved(tmp_path)[-1] == "기사 2"


def test_unwritable_letters_do_not_block_the_poll(tmp_path):
    bad = item(2)
    bad.title = "기사 2 \ud83d"                                   # 반쪽 난 그림글자: UTF-8 로 못 쓴다
    c = collector(tmp_path, [item(1), bad, item(3), RawItem("S", "rss", "주소 깨짐", "https://s/\ud83d", None)])
    assert c.run_once()["item_errors"] == 1
    assert saved(tmp_path) == ["기사 1", "기사 2 ?", "기사 3"] and c.run_once()["new"] == 0


def test_failed_write_is_retried_next_poll(tmp_path):
    c = collector(tmp_path, [item(1), item(2)])
    real = c.events_path
    c.events_path = tmp_path                                     # 폴더라 열 수 없다(잠긴 파일과 같은 OSError)
    with pytest.raises(OSError):
        c.run_once()
    c.events_path = real
    c.fetcher.items.append(item(3))
    c.run_once()
    assert saved(tmp_path) == ["기사 1", "기사 2", "기사 3"]
    assert c.run_once()["new"] == 0                              # 저장된 뒤에는 「봤음」


def test_article_after_a_cut_line_is_still_readable(tmp_path):
    (tmp_path / "news_events.jsonl").write_text('{"id": "a", "title": "앞"}\n{"id": "b", "ti', encoding="utf-8")
    collector(tmp_path, [item(1)]).run_once()
    last = (tmp_path / "news_events.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    assert json.loads(last)["title"] == "기사 1"


def test_classifier_crash_still_saves_articles(tmp_path):
    def boom(items):
        raise TypeError("모델 답 꼴이 틀림")
    s = collector(tmp_path, [item(1)], SimpleNamespace(classify=boom)).run_once()
    assert saved(tmp_path) == ["기사 1"] and "TypeError" in s["classify_stopped"]


# ── NE-3: 비용 장부 ───────────────────────────────────────────────────────
@pytest.mark.parametrize("cut", [lambda s: s[:-8], lambda s: "", lambda s: "[]", lambda s: s.replace('"usd": 1.99', '"usd": null')])
def test_broken_cost_ledger_stops_paid_calls_and_is_kept(tmp_path, cut):
    f = tmp_path / "cost.json"
    b = DailyBudget(f, 2.0, PAID)
    broken = cut(json.dumps({"2026-12-01": {"usd": 1.0}, b.today(): {"usd": 1.99, "calls": 9}}))
    f.write_text(broken, encoding="utf-8")
    assert not b.allows(1000, 10)                                # 모르면 0 이 아니라 멈춤
    b.record({"input_tokens": 1000, "output_tokens": 10}, LOCAL)  # 공짜 로컬 기록이 와도
    assert not DailyBudget(f, 2.0, PAID).allows(1000, 10)        # 다시 켜져도 오늘은 멈춘 채
    assert b.allows(1000, 10, LOCAL)                             # 돈 안 드는 로컬 모델은 계속
    kept = [p for p in tmp_path.iterdir() if p.name.startswith("cost.json.broken")]
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == broken


def test_paid_calls_resume_the_next_day(tmp_path, monkeypatch):
    f = tmp_path / "cost.json"
    b = DailyBudget(f, 2.0, PAID)
    f.write_text("{", encoding="utf-8")
    assert not b.allows(1000, 10)
    monkeypatch.setattr(DailyBudget, "today", staticmethod(lambda: "2099-01-01"))
    assert b.allows(1000, 10)


def test_broken_ledger_stops_the_weekly_batch_too(tmp_path):
    (tmp_path / "cost.json").write_text("{", encoding="utf-8")
    w = Weekly("k", DailyBudget(tmp_path / "cost.json", 100.0, PAID), tmp_path)
    w.client = None                                              # 부르면 AttributeError
    now = datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert w._submit(now.date(), "2026-12-20", [], [], now, {}) == "skipped: daily cap"


# ── NE-4·5: 서버 시계 ─────────────────────────────────────────────────────
class Stop(BaseException):
    pass


def run_loop(monkeypatch, kinds, make, minutes):
    """server.loop 를 가짜 시계로 minutes 분 돌린다. 만들어진 판 목록."""
    clock, made, logs = [datetime(2026, 12, 27, 21, 10, tzinfo=timezone.utc)], [], []      # 12-28(월) 06:10 KST

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz) if tz else clock[0].replace(tzinfo=None)

    start = clock[0]

    def sleep(s):
        time.sleep(0.02)
        clock[0] += timedelta(seconds=s)
        if clock[0] - start > timedelta(minutes=minutes):
            raise Stop

    def fake_make(kind, sub="briefs", **k):
        make(kind)
        if sub == "briefs":
            made.append(kind)
        return {"made_by": "x", "items_in": 0, "sections": [], "dropped": 0, "notes": [], "awkward": 0}

    monkeypatch.setattr(server, "datetime", Clock)
    monkeypatch.setattr(server, "time", SimpleNamespace(time=lambda: clock[0].timestamp(), sleep=sleep))
    monkeypatch.setattr(server, "log", logs.append)
    monkeypatch.setattr(server, "run_translate", lambda: None)
    monkeypatch.setattr(server.gather, "gather", lambda: {})
    monkeypatch.setattr(brief, "due", lambda now, data=None: [k for k in kinds if k not in made])
    monkeypatch.setattr(brief, "redo_due", lambda now, data=None: [])
    monkeypatch.setattr(brief, "make", fake_make)
    with pytest.raises(Stop):
        server.loop()
    time.sleep(0.1)
    return made


def test_monday_weekly_waits_for_the_morning_edition(monkeypatch):
    made = run_loop(monkeypatch, ["morning", "weekly"], lambda k: time.sleep(0.2) if k == "morning" else None, 60)
    assert sorted(made) == ["morning", "weekly"]


def test_failed_edition_is_retried_after_a_pause_but_not_forever(monkeypatch):
    calls = []

    def flaky(kind):
        calls.append(kind)
        if len(calls) == 1:
            raise RuntimeError("한 번 실패")
    assert run_loop(monkeypatch, ["evening"], flaky, 10) == [] and len(calls) == 1      # 바로 되풀이하지 않는다
    calls.clear()
    assert run_loop(monkeypatch, ["evening"], flaky, 60) == ["evening"] and len(calls) == 2

    calls.clear()

    def always(kind):
        calls.append(kind)
        raise RuntimeError("늘 실패")
    assert run_loop(monkeypatch, ["evening"], always, 170) == [] and len(calls) == 3    # 돈이 드니 세 번까지


# ── NE-7: 다듬기 숫자 ─────────────────────────────────────────────────────
def polish_one(before, after):
    out = {"one_line": before, "top3": [], "sections": [], "signals": []}
    why = brief.apply_polish(out, lambda t: (json.dumps({"one_line": after}, ensure_ascii=False), {}, ""), [])[2]
    return out["one_line"], why


@pytest.mark.parametrize("before,after", [
    ("새 사업에 10억 원을 쓰기로 했다", "새 사업에 20억 원을 쓰기로 했다"),
    ("새 사업에 10억 원을 쓰기로 했다", "새 사업에 10조 원을 쓰기로 했다"),
    ("새 사업에 10억 원을 쓰기로 했다", "새 사업에 10억 달러를 쓰기로 했다"),
    ("금리를 0.25%포인트 내렸다", "금리를 0.25% 내렸다"),
    ("지수가 -0.3% 움직였다", "지수가 0.3% 움직였다"),
    ("3개월 동안 지원한다", "3개 동안 지원한다"),
    ("배 10척을 샀다", "배 10대를 샀다"),
    ("직원 30명을 뽑는다", "직원을 뽑기로 했다"),
    ("직원을 뽑는다", "직원 30명을 뽑는다"),
])
def test_polish_that_changes_a_number_is_refused(monkeypatch, before, after):
    monkeypatch.setattr(brief, "_flagged", lambda t: {})
    got, why = polish_one(before, after)
    assert got == before and "숫자" in why


@pytest.mark.parametrize("before,after", [
    ("새 사업에 1,000억 원을 쓰기로 했다", "새 사업에 1000억원을 쓴다"),
    ("물가가 3.50 퍼센트 올랐다", "물가가 3.5% 올랐다"),
    ("12월 5일에 2,600명을 뽑는다", "2600명을 12월 05일 뽑는다"),
    ("코스피가 3000을 넘었다", "코스피는 3000에 올라섰다"),
])
def test_polish_that_keeps_numbers_is_accepted(monkeypatch, before, after):
    monkeypatch.setattr(brief, "_flagged", lambda t: {})
    assert polish_one(before, after) == (after, "")


# ── NE-9: 모델 답 꼴 ──────────────────────────────────────────────────────
REFS = {1: {"tab": "econ", "source": "S", "url": "https://s/1", "title": "기준금리 동결", "summary": ""}}


@pytest.mark.parametrize("answer", ['{"sections": 1}', '{"sections": [{"tab": "econ", "lines": 3}]}', '{"sections": [], "top3": 5}'])
def test_wrong_shaped_answer_falls_back_to_titles(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(brief, "collect_input", lambda *a: (REFS, ["[1] (econ) 기준금리 동결"]))
    b = brief.make("evening", data=tmp_path, ask=lambda t: (answer, {}, ""))
    assert b["made_by"] == "제목만" and b["sections"][0]["lines"][0]["t"] == "기준금리 동결"
    assert (tmp_path / "briefs" / f"{b['day']}-evening.json").exists()


def test_wrong_shaped_local_tab_does_not_lose_other_tabs(monkeypatch):
    good = json.dumps({"sections": [{"tab": "world", "lines": [{"t": "가", "r": [2]}]}]}, ensure_ascii=False)
    monkeypatch.setattr(brief, "prompt", lambda kind, part, now, prev: part[0])
    v, why = brief.local_by_tab("evening", ["[1] (econ) 가", "[2] (world) 나"], datetime.now(timezone.utc), [],
                                lambda q: ('{"sections": 1}' if "(econ)" in q else good, ""))
    assert [s["tab"] for s in v["sections"]] == ["world"] and why


# ── NE-8: 쉽게 풀기 상한 ──────────────────────────────────────────────────
def test_explain_cap_holds_when_pressed_at_the_same_time(tmp_path):
    f = tmp_path / "explain.json"
    f.write_text(json.dumps({"day": "D", "n": brief.EXPLAIN_DAILY_CAP - 2, "done": {}}), encoding="utf-8")
    asked = []

    def ask(q, **k):
        asked.append(1)
        time.sleep(0.2)
        return "가나다\n라마바\n사아자", {}, ""
    ts = [threading.Thread(target=brief.explain, args=(f"글{i}", tmp_path, ask, "D")) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    st = json.loads(f.read_text(encoding="utf-8"))
    assert len(asked) == 2 and st["n"] == brief.EXPLAIN_DAILY_CAP and len(st["done"]) == 2     # 서로 덮지 않음


def test_explain_failure_gives_the_turn_back(tmp_path):
    def boom(q, **k):
        raise RuntimeError
    for _ in range(brief.EXPLAIN_DAILY_CAP + 1):
        with pytest.raises(RuntimeError):
            brief.explain("글", tmp_path, boom, "D")
    assert brief.explain("글", tmp_path, lambda q, **k: ("한 줄", {}, ""), "D")[0] == "한 줄"


# ── NE-6: 출처별 하루 상한 ────────────────────────────────────────────────
def test_daily_source_cap_follows_the_korean_day(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DAILY_MAX", 1)
    monkeypatch.setattr(config, "APP_FEEDS", [SimpleNamespace(name="S", url="https://s/rss", group="econ")])

    def got(i, *utc):
        now = datetime(2026, 12, *utc, tzinfo=timezone.utc)
        f = SimpleNamespace(rss=lambda feed: [item(i, now.isoformat(timespec="seconds"))])
        return gather.gather(f, tmp_path, now)["S"]
    assert got(1, 22, 23, 50) == "ok:1"                          # 12-23 08:50 KST
    assert got(2, 23, 0, 10) == "ok:0"                           # 09:10 — 아직 같은 날
    assert got(3, 23, 14, 50) == "ok:0"                          # 23:50
    assert got(4, 23, 15, 10) == "ok:1"                          # 다음 날 00:10


# ── NR-9: 앱 기사 지우기는 줄 수가 아니라 날짜로 ──────────────────────────
def test_busy_week_keeps_every_recent_article(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "APP_FEEDS", ())
    now = datetime.now(timezone.utc)
    f = gather.items_file(tmp_path)

    def put(rows):
        text = "".join(json.dumps({"id": i, "tab": "world", "source": f"s{i}", "title": f"t{i}", "url": "https://s/1",
                                   "published_at": gather.iso(at), "collected_at": gather.iso(at)}) + "\n" for i, at in rows)
        f.write_text(text, encoding="utf-8")
        return f.read_text(encoding="utf-8").splitlines()

    put([(i, now - timedelta(hours=1)) for i in range(20001)])
    gather.gather(SimpleNamespace(), data=tmp_path, now=now)
    assert len(f.read_text(encoding="utf-8").splitlines()) == 20001       # 2만 줄을 넘어도 8일 안이면 그대로

    lines = put([(1, now - timedelta(days=10)), (2, now - timedelta(days=7)), (3, now)])
    gather.gather(SimpleNamespace(), data=tmp_path, now=now)
    assert f.read_text(encoding="utf-8").splitlines() == lines[1:]        # 8일 지난 것만 지움


def test_trim_blocked_by_a_reader_is_left_for_next_time(tmp_path, monkeypatch):
    f = tmp_path / "items.jsonl"
    now = datetime.now(timezone.utc)
    f.write_text(json.dumps({"id": 1, "collected_at": gather.iso(now - timedelta(days=10))}) + "\n", encoding="utf-8")

    def busy(*a):
        raise PermissionError
    monkeypatch.setattr(gather.os, "replace", busy)
    gather._trim(f, now)
    assert f.read_text(encoding="utf-8").strip()


# ── NR-21: 「너무 자주 묻는다」(429)를 받으면 간격을 늘림 ──────────────────
class Site:
    """requests.Session 대신: 부른 횟수를 세고 정한 답을 준다."""

    def __init__(self):
        self.headers, self.calls, self.code, self.reply = {}, 0, 429, {}

    def get(self, url, **kw):
        self.calls += 1
        r = requests.Response()
        r.status_code, r.url, r._content = self.code, url, b"<rss><channel></channel></rss>"
        r.headers.update(self.reply)
        return r


@pytest.fixture
def site(monkeypatch):
    s, clock = Site(), [1000.0]
    monkeypatch.setattr(sources.time, "monotonic", lambda: clock[0])
    f = sources.Fetcher(session=s)

    def poll(after=0):
        clock[0] += after
        before = s.calls
        status = f.collect({"CoinDesk"})[1]
        return s.calls - before, status
    s.poll = poll
    return s


def test_429_waits_longer_each_time_and_resets_after_success(site):
    asked = [site.poll(300)[0] for _ in range(288)]                       # 하루, 5분마다
    assert asked[:7] == [1, 0, 1, 0, 0, 0, 1]                             # 10분, 20분, 그 뒤 30분
    assert 45 <= sum(asked) <= 50                                         # 전에는 288번
    site.code = 200
    assert site.poll(1800)[1] == {"CoinDesk": "ok:0"}
    assert site.poll(300)[0] == 1                                         # 풀리면 다시 5분마다
    site.code = 429
    site.poll(300)
    assert (site.poll(300)[0], site.poll(300)[0]) == (0, 1)               # 다시 10분부터


def test_skipped_poll_writes_no_status(site):
    assert "429" in site.poll()[1]["CoinDesk"]
    assert site.poll(300) == (0, {})                                      # 안 물은 바퀴는 적지 않음 → 429 수가 물은 수 그대로


def test_retry_after_is_followed(site):
    site.reply = {"Retry-After": "7200"}
    site.poll()
    assert site.poll(7100)[0] == 0 and site.poll(200)[0] == 1
    site.reply = {"Retry-After": format_datetime(datetime.now(timezone.utc) + timedelta(hours=3), usegmt=True)}
    site.poll(7300)
    assert site.poll(10000)[0] == 0 and site.poll(1000)[0] == 1
    for odd in ("곧", "nan", "-5", "Wed, 99 Foo"):                         # 읽을 수 없는 값 → 우리 간격
        site.reply = {"Retry-After": odd}
        assert site.poll(90000)[0] == 1
        assert site.poll(1900)[0] == 1


def test_other_errors_keep_the_usual_pace(site):
    site.code = 503
    assert [site.poll(300)[0] for _ in range(3)] == [1, 1, 1]


@pytest.mark.parametrize("hour,batched", [(5, True), (6, False), (7, False), (9, False), (10, True), (17, True)])
def test_morning_hours_never_wait_for_batch(monkeypatch, hour, batched):
    """12-24: 07:00 뒤에 다시 만들거나 늦게 켜진 아침 판이 일괄 처리(최대 2시간)를 기다리지 않는다."""
    class At(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, hour, 30, tzinfo=tz)
    seen = []
    monkeypatch.setattr(brief, "datetime", At)
    monkeypatch.setattr(brief.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or SimpleNamespace(returncode=1, stderr="", stdout=""))
    brief.call_ask("x")
    assert ("--batch" in seen[0]) is batched
