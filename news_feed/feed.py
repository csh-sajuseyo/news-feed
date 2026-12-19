"""Read-only summary for the chart helper's News tab: data/feed.json (written atomically).

Format: docs/FEED-FORMAT.md. Bump FEED_VERSION on breaking changes.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .store import load_events, read_tail
from .classifier import MACRO_TYPES
from .macro import atomic_write_json, later, market_line, upcoming

FEED_VERSION = 2
MAX_ITEMS = 200
NOTICE_HOURS, NOTICE_MAX = 48, 50  # Upbit notices kept in items on top of MAX_ITEMS
MY_COINS = ("BTC", "XLM")


def topic_of(row: dict) -> str:
    """'exchange' | 'macro' | 'crypto' — the News tab's main filter."""
    if row.get("group") == "exchange" or row.get("source_kind") in ("upbit_notice", "binance_notice"):
        return "exchange"
    if row.get("group") == "macro" or row.get("event_type") in MACRO_TYPES:
        return "macro"
    return "crypto"


IMPORTANCE_KO = {5: "매우 중요", 4: "중요", 3: "보통", 2: "낮음", 1: "참고"}
IMPORTANT_MIN = 4  # 「중요한 것만」 = importance >= 4 (unclassified items never count)


def feed_item(row: dict) -> dict:
    coins = row.get("coins") or []
    classified = bool(row.get("classified")) and row.get("importance") is not None
    imp = row.get("importance") if classified else None
    return {
        "id": row["id"],
        "published_at": row.get("published_at") or row.get("collected_at"),
        "source": row.get("source"),
        "topic": topic_of(row),
        "title": row.get("title"),
        "url": row.get("url"),
        "summary_ko": row.get("summary_ko"),
        "why": row.get("why"),
        "crypto_impact": row.get("crypto_impact"),
        "event_type": row.get("event_type"),
        "direction": row.get("direction"),
        "importance": imp,
        "importance_label": IMPORTANCE_KO.get(imp, "") if classified else "분류 전",
        "important": classified and imp >= IMPORTANT_MIN,
        "status": "classified" if classified else "unclassified",
        "coins": coins,
        "my_coins": [c for c in coins if c in MY_COINS],
        "classified": classified,
        "body_summary": row.get("body_summary"),
        "same_story": row.get("same_story"),  # {"count": n, "ids": [...]} on the summarised item, {"count", "of"} on others
    }


def latest_weekly(data_dir: Path) -> dict | None:
    d = data_dir / "weekly"
    files = sorted(d.glob("*-W*.json")) if d.exists() else []
    for f in reversed(files):
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
    return None


STALL_HOURS = 6  # 판단(분류)이 이만큼 멈추면 화면에 「판단 멈춤」


def ai_status(rows: list[dict], now: datetime, ai_on: bool, brief_at: str = "") -> dict:
    """판단 멈춤 표시용. 꺼져 있거나, 6시간 넘게 새 판단이 없는데 판단 못 받은 새 소식이 쌓이면 stalled."""
    cut = (now - timedelta(hours=STALL_HOURS)).isoformat(timespec="seconds")
    last = max((r.get("labelled_at") or r.get("collected_at") or "" for r in rows if r.get("classified")), default="")
    waiting = any(not r.get("classified") and r.get("source") != "Upbit" and (r.get("collected_at") or "") >= cut for r in rows)
    stalled = (not ai_on) or (last < cut and waiting)
    # 브리핑은 6시간마다: 13시간 넘게 새 것이 없으면 멈춘 것 (12-12 14:21에서 이틀 멈춘 일)
    brief_old = ai_on and bool(brief_at) and brief_at < (now - timedelta(hours=13)).isoformat(timespec="seconds")
    return {"on": ai_on, "last_label_at": last or None, "stalled": stalled or brief_old,
            "message": "판단 멈춤" if stalled else "브리핑 멈춤" if brief_old else ""}


REL_TIME = re.compile(r"방금 전|\d+\s*(?:시간|분) 전")


def drop_stale_lines(b: dict | None) -> dict | None:
    """옛 판은 몇 시간 뒤에도 읽힌다: 「0시간 전」 같은 상대 시간 줄은 화면에 내지 않는다(AI가 멈춰 새 판이 없을 때도)."""
    if not b:
        return b
    return {k: [x for x in v if not REL_TIME.search(str(x.get("text", "")))] if isinstance(v, list) and v and isinstance(v[0], dict) else v
            for k, v in b.items()}


def build_feed(data_dir: Path, markets: dict[str, Any], calendar: list[dict], sources: dict[str, str],
               now: datetime | None = None, summary_status: str = "off", ai_plus: dict | None = None,
               brief: bool = True, ai_on: bool = True) -> dict:
    now = now or datetime.now(timezone.utc)
    rows = load_events(data_dir, 3000)
    rows.sort(key=lambda r: r.get("published_at") or r.get("collected_at") or "", reverse=True)
    seen, items = set(), []
    for r in rows:
        if r.get("id") in seen:
            continue
        seen.add(r.get("id"))
        items.append(feed_item(r))
        if len(items) >= MAX_ITEMS:
            break
    # Upbit notices of the last 48 h always ride along (coinai gen2 reads them from items), so busy news
    # sources cannot push them out of the newest 200.
    since = (now - timedelta(hours=NOTICE_HOURS)).isoformat(timespec="seconds")
    notices: set = set()
    for r in rows:
        if len(notices) >= NOTICE_MAX or (r.get("published_at") or r.get("collected_at") or "") < since:
            break
        if r.get("source") != "Upbit" or r.get("id") in notices:
            continue
        notices.add(r.get("id"))
        if r.get("id") not in seen:
            seen.add(r.get("id"))
            items.append(feed_item(r))
    items.sort(key=lambda i: i["published_at"] or "", reverse=True)
    briefs = read_tail(data_dir / "briefs.jsonl", 1) if brief else []  # AI off: no stale brief
    return {
        "version": FEED_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "brief": drop_stale_lines(briefs[-1]) if briefs else None,
        "markets": {"line_ko": market_line(markets), "items": markets},
        "calendar_7d": upcoming(calendar, now, 7),
        "calendar_later": later(calendar, now),
        "counts": {"items": len(items), "classified": sum(i["classified"] for i in items),
                   "unclassified": sum(not i["classified"] for i in items),
                   "important": sum(i["important"] for i in items),
                   "body_summaries": sum(1 for i in items if i["body_summary"])},
        "items": items,
        "sources": sources,
        "ai_status": ai_status(rows, now, ai_on, (briefs[-1] or {}).get("created_at", "") if briefs else ""),
        "summary_status": summary_status,
        "ai_plus": ai_plus or {"on": False},
        "weekly": latest_weekly(data_dir),
    }


def write_feed(data_dir: Path, *args, **kw) -> Path:
    path = data_dir / "feed.json"
    atomic_write_json(path, build_feed(data_dir, *args, **kw))
    return path
