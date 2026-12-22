"""NR-15 (2026-12-20): bls.gov answered 403 and the refresh wrote the calendar without any BLS date."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from news_feed import macro
from news_feed.collector import Collector
from tests.test_macro_brief import FOMC_HTML

NOW = datetime.now(timezone.utc)
CPI, JOBS = "미국 소비자물가(CPI)", "미국 고용보고서(비농업 고용)"


def day(n):
    return (NOW + timedelta(days=n)).strftime("%Y%m%dT133000Z")


def ics(*evs):
    return "BEGIN:VCALENDAR\n" + "".join(f"BEGIN:VEVENT\nDTSTART:{d}\nSUMMARY:{s}\nEND:VEVENT\n" for d, s in evs) + "END:VCALENDAR\n"


class Web:
    """down: addresses that fail; empty: addresses that answer 200 with a page that holds no events."""
    def __init__(self):
        self.down, self.empty = set(), set()
        self.pages = {macro.BLS_ICS: ics((day(20), "Consumer Price Index"), (day(15), "Employment Situation"), (day(18), "Producer Price Index")),
                      macro.BEA_ICS: ics((day(30), "Gross Domestic Product")), macro.FOMC_URL: FOMC_HTML}

    def text(self, url, **kw):
        if url in self.down:
            raise RuntimeError("403 Forbidden")
        return "<html></html>" if url in self.empty else self.pages[url]


def table(path, rows):
    body = "".join(f"{k},2026-12,,{(NOW + timedelta(days=n)).strftime('%Y-%m-%dT13:30:00Z')},{b},,{fl},x\n" for k, n, b, fl in rows)
    path.write_text("kind,ref_month,date_us,at_utc,basis,known_since,flags,source\n" + body, encoding="utf-8")
    return path


def key(rows):
    return {(r["at_utc"], r["name_ko"]) for r in rows}


@pytest.mark.parametrize("how", ["down", "empty"])
@pytest.mark.parametrize("url,label", [(macro.BLS_ICS, "BLS-schedule"), (macro.BEA_ICS, "BEA-schedule"), (macro.FOMC_URL, "FOMC-calendar")])
def test_one_failed_source_keeps_every_event(tmp_path, url, label, how):
    web, got, none = Web(), {}, tmp_path / "none.csv"
    first, _ = macro.fetch_calendar(web, [], got, none)
    source = {"BLS-schedule": "BLS", "BEA-schedule": "BEA", "FOMC-calendar": "Fed"}[label]
    got[source] = "2026-01-01T00:00:00+00:00"
    getattr(web, how).add(url)
    again, status = macro.fetch_calendar(web, first, got, none)
    assert key(again) == key(first) and status[label].startswith("error") and "2026-01-01" in status[label]
    assert got[source] == "2026-01-01T00:00:00+00:00" and all(v > "2026-01-02" for k, v in got.items() if k != source)


def test_table_fills_only_what_bls_does_not_cover(tmp_path):
    web = Web()
    t = table(tmp_path / "t.csv", [("고용", 15, "scheduled", ""), ("물가", 20, "scheduled", ""), ("물가", 80, "scheduled", ""),
                                   ("물가", -30, "actual", "새_달_값_없음"), ("고용", -900, "actual", "")])
    rows, _ = macro.fetch_calendar(web, [], {}, t)
    mine = [r for r in rows if r["source"] == macro.TABLE_SOURCE]
    assert [r["name_ko"] for r in mine] == [CPI]                      # BLS has the near ones; day 80 is beyond its list
    web.down.add(macro.BLS_ICS)
    rows, status = macro.fetch_calendar(web, [], {}, t)               # nothing of BLS left, as on 12-22
    mine = [r for r in rows if r["source"] == macro.TABLE_SOURCE]
    assert [r["name_ko"] for r in mine] == [JOBS, CPI, CPI] and mine[0]["importance"] == 5 and status["BLS-table"] == "ok:3"
    t.unlink()
    assert key(macro.fetch_calendar(web, rows, {}, t)[0]) == key(rows)  # the table gone too: its rows stay


def test_date_moved_by_bls_is_not_listed_twice():
    row = lambda at: {"name_ko": CPI, "at_utc": at}
    bls = [row("2027-01-20T13:30+00:00"), row("2027-02-11T13:30+00:00")]
    left = macro._fill(bls, [row("2027-01-13T13:30+00:00"), row("2027-02-10T13:30+00:00"), row("2027-03-10T12:30+00:00")])
    assert [r["at_utc"][:10] for r in left] == ["2027-03-10"]


def test_first_run_without_fed_page_uses_bundled_dates(tmp_path):
    web = Web()
    web.down.add(macro.FOMC_URL)
    rows, status = macro.fetch_calendar(web, [], {}, tmp_path / "none.csv")
    assert any("bundled" in r["source"] for r in rows) and status["FOMC-calendar"].startswith("fallback")


def test_collector_keeps_rows_and_times_across_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(macro.fetch_calendar, "__defaults__", (None, None, tmp_path / "none.csv"))
    cfg = {"api_key": "", "base_url": None, "model": "claude-haiku-5-5", "cap": 0.1, "interval": 300, "brief_times": []}
    web = Web()
    new = lambda: Collector(cfg, data_dir=tmp_path, fetcher=web, classifier=None, briefer=SimpleNamespace(done_slots=lambda: set()))
    new().refresh_calendar(force=True)
    before = json.loads((tmp_path / "calendar.json").read_text(encoding="utf-8"))
    web.down.add(macro.BLS_ICS)
    new().refresh_calendar(force=True)
    after = json.loads((tmp_path / "calendar.json").read_text(encoding="utf-8"))
    assert key(after["events"]) == key(before["events"]) and after["got"]["BLS"] == before["got"]["BLS"]
