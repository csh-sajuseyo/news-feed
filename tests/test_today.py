"""「오늘 숫자와 일정」: 지난 일정·8일 뒤는 빼고, 파일이 없으면 빈 칸."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from app.server import today_view


class Today(unittest.TestCase):
    def test_window_and_missing_files(self):
        now = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)   # KST 12/15 01:00
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertEqual(today_view(d, now), {"nums": [], "events": []})
            ev = lambda day: {"date_kst": day, "at_utc": day, "name_ko": day}
            (d / "calendar.json").write_text(json.dumps({"events": [ev(x) for x in ("2026-12-23", "2026-12-22", "2026-12-14", "2026-12-15")]}), encoding="utf-8")
            (d / "markets.json").write_text(json.dumps({"items": {"btc": {"value": 1, "short_ko": "BTC"}, "wti": {"value": None}}}), encoding="utf-8")
            v = today_view(d, now)
            self.assertEqual([e["date_kst"] for e in v["events"]], ["2026-12-15", "2026-12-22"])
            self.assertEqual([n["short_ko"] for n in v["nums"] if n["value"] is not None], ["BTC"])   # 못 받은 값은 「-」 자리로 남음
            self.assertTrue(all(n["value"] is None for n in v["nums"] if n["short_ko"] != "BTC"))

    def test_week_change(self):
        now = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            mk = {"items": {"btc": {"value": 110, "unit": "$", "short_ko": "BTC"},
                            "us10y": {"value": 4.5, "unit": "%", "short_ko": "미국채"}}}
            (d / "markets.json").write_text(json.dumps(mk), encoding="utf-8")
            h = lambda at, v: json.dumps({"at": at, "values": v})
            (d / "markets_history.jsonl").write_text("\n".join([h("2026-12-01T00:00:00+00:00", {"btc": 1}), h("2026-12-08T05:00:00+00:00", {"btc": 90, "us10y": 4.4}), h("2026-12-08T03:00:00+00:00", {"btc": 100}), "깨진 줄"]), encoding="utf-8")
            n = {x["short_ko"]: x for x in today_view(d, now)["nums"]}
            self.assertEqual((n["BTC"]["week_chg"], n["미국채"]["week_chg"]), (10.0, 0.1))
            (d / "markets_history.jsonl").unlink()
            self.assertNotIn("week_chg", today_view(d, now)["nums"][0])


if __name__ == "__main__":
    unittest.main()
