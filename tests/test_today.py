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
            self.assertEqual([n["short_ko"] for n in v["nums"]], ["BTC"])


if __name__ == "__main__":
    unittest.main()
