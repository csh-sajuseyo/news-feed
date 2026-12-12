"""Upbit notices of the last 48 h stay in feed.json items even when other sources fill the newest 200."""
import json
from datetime import datetime, timedelta, timezone

from news_feed.feed import MAX_ITEMS, build_feed

NOW = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)


def row(i, source, hours_ago, title, coins=()):
    t = (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    return {"id": f"{source}{i:04d}", "source": source, "title": title, "url": "https://x/", "published_at": t,
            "collected_at": t, "coins": list(coins), "source_kind": "upbit_notice" if source == "Upbit" else "rss"}


def test_notices_survive_300_other_items(tmp_path):
    rows = [row(i, "Newsis", i * 0.01, f"뉴스 {i}") for i in range(300)]  # all newer than the notices
    rows += [row(i, "Upbit", 5 + i, f"코인{i}(C{i:02d}) KRW 마켓 디지털 자산 추가", [f"C{i:02d}"]) for i in range(20)]
    rows.append(row(0, "Upbit", 5, "코인0(C00) KRW 마켓 디지털 자산 추가", ["C00"]))  # same id twice
    rows.append(row(99, "Upbit", 49, "오래된(OLD) 거래 지원 안내", ["OLD"]))  # older than 48 h
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    (tmp_path / "news_events.jsonl").write_text(text, encoding="utf-8")
    items = build_feed(tmp_path, {}, [], {}, NOW)["items"]
    ups = [i for i in items if i["source"] == "Upbit"]
    assert len(ups) == 20 and len({i["id"] for i in items}) == len(items) == MAX_ITEMS + 20
    assert "Upbit0099" not in {i["id"] for i in ups}
    assert [i["published_at"] for i in items] == sorted((i["published_at"] for i in items), reverse=True)
