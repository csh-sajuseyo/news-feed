import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from news_feed.brief import Briefer, build_inputs, slot_due, unverified_numbers
from news_feed.budget import DailyBudget
from news_feed.collector import Collector
from news_feed.feed import build_feed, topic_of
from news_feed.macro import (calendar_from_ics, fetch_markets, fomc_events, market_line, parse_fomc_page,
                             upcoming)
from news_feed.sources import RawItem, parse_feed

RDF = b"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
 xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel rdf:about="x"><title>BOJ</title></channel>
<item rdf:about="https://www.boj.or.jp/a"><title>Statement on Monetary Policy</title>
<link>https://www.boj.or.jp/a</link><dc:date>2026-10-30T12:00:00+09:00</dc:date></item>
</rdf:RDF>"""

RSS_DESC = """<?xml version="1.0"?><rss><channel><item><title>Fed holds rates</title>
<link>https://fed/1</link><pubDate>Wed, 28 Oct 2026 18:00:00 GMT</pubDate>
<description>&lt;p&gt;The Committee decided to maintain the target range at 3-1/2 to 3-3/4 percent.&lt;/p&gt;</description>
</item></channel></rss>"""

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T</title>
<link rel="alternate" href="https://x/1"/><updated>2026-11-15T00:00:00Z</updated></entry></feed>"""

ICS = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r
DTSTART;TZID=US-Eastern:20261210T083000\r
SUMMARY:Consumer Price Index for November\r
 2026\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20261204\r
SUMMARY:The Employment Situation for November 2026\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261205T133000Z\r
SUMMARY:County Employment and Wages\r
END:VEVENT\r
END:VCALENDAR\r
"""

FOMC_HTML = """<h4><a>2026 FOMC Meetings</a></h4>
<div class="fomc-meeting__month col-xs-5"><strong>October</strong></div>
<div class="fomc-meeting__date col-xs-4">27-28</div>
<div class="fomc-meeting__month col-xs-5"><strong>December</strong></div>
<div class="fomc-meeting__date col-xs-4">8-9*</div>
<h4>2027 FOMC Meetings</h4>
<div class="fomc-meeting__month"><strong>Jan/Feb</strong></div><div class="fomc-meeting__date">31-1</div>"""


def test_parse_rdf_rss_desc_atom():
    r = parse_feed(RDF, "BOJ", 1.0, "macro")
    assert r[0].title == "Statement on Monetary Policy" and r[0].published_at == "2026-10-30T03:00:00+00:00"
    assert r[0].group == "macro"
    d = parse_feed(RSS_DESC, "Fed", 1.0, "macro")[0]
    assert d.summary.startswith("The Committee decided") and "<p>" not in d.summary
    a = parse_feed(ATOM, "A", 1.0)[0]
    assert a.url == "https://x/1"


def test_ics_calendar_filters_and_converts_to_kst():
    rows = calendar_from_ics(ICS, "BLS", "u")
    names = [r["name_ko"] for r in rows]
    assert names == ["미국 소비자물가(CPI)", "미국 고용보고서(비농업 고용)"]
    cpi = rows[0]
    assert cpi["date_kst"] == "2026-12-10" and cpi["time_kst"] == "22:30"  # 08:30 EST = 22:30 KST


def test_fomc_page_parse():
    m = parse_fomc_page(FOMC_HTML)
    assert ("2026-10-27", "2026-10-28") in m and ("2026-12-08", "2026-12-09") in m
    assert ("2027-01-31", "2027-02-01") in m
    ev = fomc_events([("2026-12-08", "2026-12-09")], "Fed")[0]
    assert ev["date_kst"] == "2026-12-10" and ev["time_kst"] == "04:00"


class FakeResp:
    def __init__(self, text="", data=None):
        self.text = text
        self.content = text.encode("utf-8")
        self._data = data

    def json(self):
        return self._data


ECB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<Cube><Cube time="2026-11-13"><Cube currency="USD" rate="1.1000"/><Cube currency="KRW" rate="1540.00"/></Cube>
<Cube time="2026-11-12"><Cube currency="USD" rate="1.1000"/><Cube currency="KRW" rate="1529.00"/></Cube></Cube>
</gesmes:Envelope>"""

BINANCE_24H = [
    {"symbol": "BTCUSDT", "lastPrice": "95120.50", "priceChangePercent": "-1.234", "closeTime": 1763251200000},
    {"symbol": "XLMUSDT", "lastPrice": "0.2841", "priceChangePercent": "2.10", "closeTime": 1763251200000},
]


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch, tmp_path):
    monkeypatch.setattr("news_feed.macro.FRED_GAP", 0)
    monkeypatch.setattr("news_feed.macro.FRED_KEY_FILE", tmp_path / "fred_api_key.key")  # never the real key


class FakeHttp:
    """Binance main host fails (mirror answers), FRED serves daily series, ECB serves FX."""
    def __init__(self, ecb_ok=True):
        self.ecb_ok = ecb_ok
        self.urls = []

    def get(self, url, accept=None, params=None, **kw):
        self.urls.append(url)
        if "api.binance.com" in url:
            raise IOError("blocked")
        if "binance.vision" in url:
            return FakeResp(data=BINANCE_24H)
        if "ecb.europa.eu" in url:
            if not self.ecb_ok:
                raise IOError("down")
            return FakeResp(ECB_XML)
        if "treasury.gov" in url:
            return FakeResp('Date,"1 Mo","10 Yr"\n11/14/2026,4.3,5.02\n11/13/2026,4.3,4.98\n')
        return FakeResp("observation_date,X\n2026-11-12,120.0\n2026-11-13,.\n2026-11-14,121.2\n")

    def text(self, url, accept=None, **kw):
        return self.get(url, accept, **kw).text


def test_markets_real_names_dates_and_crypto():
    f = FakeHttp()
    m, st = fetch_markets(f)
    assert "gold" not in m and st["gold"].startswith("error")  # 가짜 통신에는 야후가 없다 -> 실패로만 기록
    assert st["btc"] == "ok:Binance" and m["btc"]["value"] == 95120.5 and m["btc"]["change_pct"] == -1.23
    assert m["xlm"]["change_basis"] == "24시간 변화"
    assert st["nasdaq"] == "ok:FRED" and m["nasdaq"]["label"] == "나스닥 종합지수(11/14 종가)"
    assert m["usd_broad"]["label"] == "달러(무역가중 광의지수)(11/14 기준)"
    assert m["us10y"]["value"] == 5.02 and m["us10y"]["change_pp"] == 0.04 and m["us10y"]["as_of"] == "2026-11-14"
    assert st["us10y"] == "ok:Treasury"
    assert m["usdkrw"]["source"] == "ECB" and m["usdkrw"]["value"] == 1400.0 and m["usdkrw"]["prev"] == 1390.0
    for v in m.values():  # never call these futures / DXY
        assert "선물" not in v["label"] and "DXY" not in v["label"]
    assert list(m)[:2] == ["btc", "xlm"]
    line = market_line(m)
    assert line.startswith("BTC 95,120(-1.2%) · XLM 0.2841(+2.1%)")
    assert "나스닥 121.2(+1.0%, 11/14)" in line and "원/달러 1,400.0(+0.7%, 11/13)" in line


def test_markets_usdkrw_falls_back_to_fred():
    m, st = fetch_markets(FakeHttp(ecb_ok=False))
    assert st["usdkrw"] == "ok:FRED" and m["usdkrw"]["label"].startswith("원/달러 환율(연준 H.10)")


def test_fred_failure_is_asked_once_and_skippable():
    class Down(FakeHttp):
        def get(self, url, *a, **kw):
            r = super().get(url, *a, **kw)
            if "stlouisfed" in url:
                raise TimeoutError
            return r
    f = Down()
    m, st = fetch_markets(f)
    assert sum("stlouisfed" in u for u in f.urls) == 1
    assert st["wti"] == st["sp500"] == "error:fred TimeoutError" and st["us10y"] == "ok:Treasury"
    f = FakeHttp()
    m, st = fetch_markets(f, fred=False)
    assert not any("stlouisfed" in u for u in f.urls)
    assert st["sp500"] == "wait:FRED"  # still in status, so the collector keeps the last value


def test_collector_keeps_last_fred_value_between_asks(tmp_path, monkeypatch):
    from news_feed import collector as c
    asked = []

    def fake(f, fred=True):
        asked.append(fred)
        return ({"btc": {"value": 1.0}, **({"sp500": {"value": 7.0}} if fred else {})},
                {"btc": "ok:Binance", "sp500": "ok:FRED" if fred else "wait:FRED"})
    monkeypatch.setattr(c, "fetch_markets", fake)
    col = c.Collector.__new__(c.Collector)
    col.data_dir, col.fetcher, col.markets, col._next_markets, col._next_fred = tmp_path, None, {}, 0.0, 0.0
    col._fred_key = ""
    col.refresh_markets()
    col._next_markets = 0.0
    col.refresh_markets()
    assert asked == [True, False] and col.markets["sp500"]["value"] == 7.0
    # the key file appears while running: asked at the next round, then every 6 hours again
    (tmp_path / "fred_api_key.key").write_text(FAKE_KEY, encoding="utf-8")
    for _ in range(2):
        col._next_markets = 0.0
        col.refresh_markets()
    assert asked == [True, False, True, False]


FAKE_KEY = "fake0key1" * 3 + "abcde"


def _http(status, body):
    """A real requests session with a fake wire, so errors carry the address exactly as in real life."""
    import requests
    from news_feed.sources import Fetcher
    sent = []

    class Wire(requests.adapters.BaseAdapter):
        def send(self, request, **kw):
            sent.append(request.url)
            if status is None:
                raise requests.ConnectionError(f"Max retries exceeded with url: {request.url}")
            r = requests.Response()
            r.status_code, r._content, r.url, r.request = status, body.encode(), request.url, request
            return r

        def close(self):
            pass
    s = requests.Session()
    s.mount("https://", Wire())
    return Fetcher(session=s), sent


def test_fred_api_is_used_when_the_key_file_exists(tmp_path):
    (tmp_path / "fred_api_key.key").write_bytes(b"\xef\xbb\xbf" + FAKE_KEY.encode() + b"\r\n")
    f, sent = _http(200, json.dumps({"observations": [
        {"date": "2026-11-12", "value": "120.0"}, {"date": "2026-11-13", "value": "."},
        {"date": "2026-11-14", "value": "121.2"}]}))
    m, st = fetch_markets(f)
    assert st["sp500"] == st["wti"] == "ok:FRED"
    assert m["sp500"]["value"] == 121.2 and m["sp500"]["prev"] == 120.0 and m["sp500"]["as_of"] == "2026-11-14"
    fred = [u for u in sent if "stlouisfed" in u]
    assert fred and all(u.startswith("https://api.stlouisfed.org/") and f"api_key={FAKE_KEY}" in u for u in fred)
    assert FAKE_KEY not in json.dumps([m, st])


@pytest.mark.parametrize("status,why", [(400, "HTTP 400"), (302, "JSONDecodeError"), (None, "ConnectionError")])
def test_fred_key_never_shows_in_errors(tmp_path, caplog, status, why):
    import traceback
    from news_feed.macro import FRED_SERIES, fred_latest
    caplog.set_level("DEBUG")
    (tmp_path / "fred_api_key.key").write_text(FAKE_KEY, encoding="utf-8")
    f, sent = _http(status, "no")
    with pytest.raises(RuntimeError) as e:
        fred_latest(f, *FRED_SERIES[1])
    assert FAKE_KEY in sent[0]  # it really was in the address
    assert FAKE_KEY not in "".join(traceback.format_exception(e.value)) and e.value.__context__ is None
    m, st = fetch_markets(f)
    assert st["sp500"] == f"error:fred {why}" and FAKE_KEY not in json.dumps([m, st]) + caplog.text


def test_fred_wrong_file_is_not_sent(tmp_path):
    (tmp_path / "fred_api_key.key").write_text("sk-some-other-secret", encoding="utf-8")
    f, sent = _http(200, "{}")
    _, st = fetch_markets(f)
    assert not any("stlouisfed" in u for u in sent)
    assert "not a 32-character" in st["sp500"] and "some-other" not in json.dumps(st)


def test_slot_due():
    kst = lambda h, mi: datetime(2026, 11, 16, h - 9 if h >= 9 else h + 15, mi, tzinfo=timezone.utc)
    now = datetime(2026, 11, 15, 23, 25, tzinfo=timezone.utc)  # 11-16 08:25 KST
    assert slot_due(now, ["08:20", "21:50"], set()) == "2026-11-16 08:20"
    assert slot_due(now, ["08:20", "21:50"], {"2026-11-16 08:20"}) is None
    late = datetime(2026, 11, 16, 3, 0, tzinfo=timezone.utc)  # 12:00 KST, > 3h grace
    assert slot_due(late, ["08:20", "21:50"], set()) is None


def test_unverified_numbers():
    brief = {"situation": [{"text": "미 10년물 4.41%, 달러지수 104.2", "refs": []}], "risks": [],
             "next_7d": [{"date_kst": "2026-11-18", "time_kst": "22:30", "text": "CPI", "refs": []}],
             "coin_impact": [{"text": "BTC 95,000달러", "refs": []}], "confidence": {"reason": "", "level": "low"}}
    inp = '{"name": "미 국채 10년", "value": 4.41, "x": "2026-11-18", "t": "22:30", "btc": "95000"}'
    assert unverified_numbers(brief, inp) == ["104.2"]


def ev(i, imp, group="macro", hours_ago=1):
    t = datetime(2026, 11, 16, 0, tzinfo=timezone.utc).timestamp() - hours_ago * 3600
    iso = datetime.fromtimestamp(t, timezone.utc).isoformat()
    return {"id": f"e{i}", "published_at": iso, "collected_at": iso, "source": "Fed", "group": group,
            "title": f"title {i}", "url": f"https://u/{i}", "classified": True, "importance": imp,
            "summary_ko": "요약", "event_type": "rates", "coins": []}


class FakeSonnet:
    def __init__(self):
        self.kw = None

    def create(self, **kw):
        self.kw = kw
        out = {"situation": [{"text": "연준 금리 동결", "refs": ["N1"]}] * 4,
               "risks": [{"text": "물가", "refs": ["N1", "C1"]}],
               "next_7d": [{"date_kst": "2026-11-18", "time_kst": "22:30", "text": "CPI", "refs": ["C1"]}],
               "later": [],
               "coin_impact": [{"coin": "BTC", "direction": "neutral", "text": "중립", "refs": ["M:dxy"]},
                               {"coin": "XLM", "direction": "neutral", "text": "BTC 따라감", "refs": ["N9"]}],
               "confidence": {"level": "medium", "reason": "근거 보통"}}
        return SimpleNamespace(model="claude-sonnet-5-5", stop_reason="end_turn",
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=json.dumps(out, ensure_ascii=False))],
                               usage=SimpleNamespace(input_tokens=6000, output_tokens=1500))


def test_briefer_make_records_cost_refs_and_fallback(tmp_path):
    budget = DailyBudget(tmp_path / "l.json", 2.0, "claude-haiku-5-5")
    b = Briefer("sk-test", budget, tmp_path)
    fake = FakeSonnet()
    b.client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    now = datetime(2026, 11, 16, 0, tzinfo=timezone.utc)
    events = [ev(1, 5), ev(2, 1), ev(3, 4, hours_ago=20)]
    markets = {"dxy": {"label": "달러지수", "value": 104.2, "unit": "", "source": "Stooq", "url": "s"}}
    cal = [{"at_utc": "2026-11-18T13:30+00:00", "date_kst": "2026-11-18", "time_kst": "22:30",
            "name_ko": "미국 소비자물가(CPI)", "importance": 5, "source": "BLS", "url": "b"}]
    rec = b.make(events, markets, cal, "2026-11-16 08:20", now)
    assert len(rec["situation"]) == 3
    assert [s["ref"] for s in rec["sources"]] == ["C1", "M:dxy", "N1"]  # N9 does not exist -> dropped
    assert abs(rec["cost_usd"] - (6000 * 2 + 1500 * 10) / 1e6) < 1e-9
    assert budget.day()["by_model"]["claude-sonnet-5-5:brief"]["calls"] == 1
    assert fake.kw["extra_body"] == {"fallbacks": "default"} and fake.kw["model"] == "claude-sonnet-5-5"
    sent = json.loads(fake.kw["messages"][0]["content"].split("\n", 1)[1])
    assert [n["ref"] for n in sent["news"]][:1] == ["N1"] and len(sent["calendar"]) == 1
    assert "2026-11-16 08:20" in b.done_slots()


def test_briefer_respects_cap(tmp_path):
    budget = DailyBudget(tmp_path / "l.json", 0.01, "claude-haiku-5-5")
    b = Briefer("sk-test", budget, tmp_path)
    fake = FakeSonnet()
    b.client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    try:
        b.make([ev(1, 5)], {}, [], "s", datetime(2026, 11, 16, tzinfo=timezone.utc))
        assert False, "should refuse"
    except RuntimeError as exc:
        assert "cap" in str(exc)
    assert fake.kw is None


def test_feed_topics_and_atomic_write(tmp_path):
    rows = [ev(1, 5), {**ev(2, 3, "crypto"), "coins": ["XLM"], "event_type": "listing"},
            {**ev(3, 4, "exchange"), "source_kind": "upbit_notice"},
            {"id": "old", "collected_at": "2026-11-10T00:00:00+00:00", "source": "CoinDesk", "source_kind": "rss",
             "title": "t", "url": "u", "classified": True, "event_type": "inflation", "importance": 2}]
    (tmp_path / "news_events.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    assert topic_of(rows[3]) == "macro"  # old rows without 'group' still map by event_type
    f = build_feed(tmp_path, {}, [], {"Fed": "ok:1"}, datetime(2026, 11, 16, tzinfo=timezone.utc))
    assert [i["topic"] for i in f["items"]] == ["macro", "crypto", "exchange", "macro"]
    assert f["items"][1]["my_coins"] == ["XLM"] and f["brief"] is None and f["version"] == 2


def test_classifier_reserve_keeps_room_for_briefs(tmp_path):
    from tests.test_news_feed import FakeFetcher, FakeMessages, items, make_classifier
    cfg = {"api_key": "", "base_url": None, "model": "claude-haiku-5-5", "cap": 0.242, "interval": 300,
           "brief_times": ["08:20", "21:50"]}
    budget = DailyBudget(tmp_path / "l.json", 0.242, "claude-haiku-5-5")
    fake = FakeMessages()
    col = Collector(cfg, data_dir=tmp_path, fetcher=FakeFetcher(items(3)),
                    classifier=make_classifier(budget, fake), briefer=SimpleNamespace(done_slots=lambda: set()),
                    macro=False)
    col.maybe_brief = lambda now: None
    morning = datetime(2026, 11, 15, 20, 0, tzinfo=timezone.utc)  # 05:00 KST: two briefs left -> $0.24 reserved
    assert col._reserve(morning) == 0.24
    col.classifier.reserve = 0.24
    _, _, stop = col.classifier.classify(items(3))
    assert stop and "reserve" in stop and fake.calls == 0


def test_six_hourly_window_marks_news_after_the_previous_brief():
    """2026-11-20: briefs every 6 hours over an 8-hour window; what came after the previous brief is marked new."""
    from news_feed.brief import WINDOW_HOURS
    from news_feed.collector import Collector
    now = datetime(2026, 11, 20, 5, 20, tzinfo=timezone.utc)                  # 14:20 KST
    ev = lambda h, t: {"title": t, "published_at": (now - timedelta(hours=h)).isoformat(), "classified": True, "importance": 3}
    payload, _ = build_inputs([ev(1, "after"), ev(7, "before"), ev(9, "too old")], {}, [], now, now - timedelta(hours=6))
    assert WINDOW_HOURS == 8 and [n["title"] for n in payload["news"]] == ["after", "before"]
    assert [n.get("new") for n in payload["news"]] == [True, None] and payload["previous_brief_kst"] == "2026-11-20 08:20"
    assert build_inputs([ev(1, "after")], {}, [], now)[0]["news"][0].get("new") is None   # no previous brief: nothing marked
