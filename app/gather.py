"""앱 출처 모으기 + 탭별 목록. 남기는 것: 제목·링크·시각·출처·설명(240자 이하). 원문은 저장하지 않는다.

기존 수집기 기록(news_events.jsonl)은 읽기만 한다 — 💹 경제·코인, 🌏 세계 일부, 🏠 부동산 낱말 걸린 경제 뉴스.
"""
from __future__ import annotations

import html
import json
import os
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from news_feed.budget import KST
from news_feed.sources import Fetcher
from news_feed.store import read_tail

from . import config

LOCK = threading.Lock()
KEEP_DAYS = 8
ALL = 10**6                      # 읽을 줄 수(사실상 전부) — 지우는 기준은 날짜(KEEP_DAYS)
UNDATED_MAX = 5                  # 날짜 없는 피드는 한 번에 앞(최신) 5건만


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def items_file(data: Path | None = None) -> Path:
    return (data or config.DATA) / "items.jsonl"


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


def gather(fetcher: Fetcher | None = None, data: Path | None = None, now: datetime | None = None,
           sleep=time.sleep) -> dict[str, str]:
    """APP_FEEDS 를 한 번씩 받아 새 줄만 덧붙인다. 한 출처가 실패해도 나머지는 계속. {출처: 상태}."""
    fetcher = fetcher or Fetcher()
    now = now or now_utc()
    f = items_file(data)
    f.parent.mkdir(parents=True, exist_ok=True)
    since = iso(now - timedelta(days=KEEP_DAYS))
    status: dict[str, str] = {}
    new: list[dict] = []
    last_host = ""
    with LOCK:
        kept = read_tail(f, ALL)
    seen = {r.get("id"): r.get("title") for r in kept}      # 뒤 줄이 앞 줄을 덮음 = 지금 제목
    today = iso(now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0))      # 한국 날짜로 오늘 0시
    per = Counter(r.get("source") for r in kept if (r.get("collected_at") or "") >= today)
    for feed in config.APP_FEEDS:
        if _host(feed.url) == last_host:
            sleep(3)                                     # 같은 주인에게는 띄워서
        last_host = _host(feed.url)
        try:
            got = fetcher.rss(feed)
        except Exception as e:                           # 네트워크·HTTP·깨진 XML — 다른 출처는 계속
            status[feed.name] = f"error:{type(e).__name__}"
            continue
        n = undated = 0
        for it in got:
            if not it.published_at:                      # 날짜 없는 피드(과기정통부): 처음 받을 때 옛 글이 「지금」으로 몰리지 않게
                undated += 1
                if undated > UNDATED_MAX:
                    continue
            pub = it.published_at or iso(now)
            old = seen.get(it.id)
            if old == it.title or pub < since or not it.url.startswith(("http://", "https://")) or per[feed.name] >= config.DAILY_MAX:
                continue
            seen[it.id] = it.title
            per[feed.name] += 1
            new.append({**({"was": old} if old else {}),         # 언론이 제목을 고쳤으면 새 줄 + 앞 제목(고침 이력)
                        "id": it.id, "tab": feed.group, "source": feed.name, "title": it.title, "url": it.url,
                        "summary": it.summary[:240], "published_at": pub, "collected_at": iso(now)})
            n += 1
        status[feed.name] = f"ok:{n}"
    with LOCK:
        if new:
            with f.open("a", encoding="utf-8", newline="\n") as h:
                for r in new:
                    h.write(json.dumps(r, ensure_ascii=False) + "\n")
        _trim(f, now)
    return status


def _trim(f: Path, now: datetime) -> None:
    """모은 지 KEEP_DAYS 넘은 줄을 지운다. 하루치가 쌓였을 때만 새로 쓴다(모을 때마다 파일을 통째로 쓰지 않게)."""
    rows = read_tail(f, ALL)
    if not rows or (rows[0].get("collected_at") or "") >= iso(now - timedelta(days=KEEP_DAYS + 1)):
        return
    since = iso(now - timedelta(days=KEEP_DAYS))
    tmp = f.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as h:
        for r in rows:
            if (r.get("collected_at") or "") >= since:
                h.write(json.dumps(r, ensure_ascii=False) + "\n")
    try:
        os.replace(tmp, f)
    except PermissionError:          # 화면 쪽이 읽는 중(윈도우) — 다음 모으기 때 다시
        pass


_events_cache: dict = {"path": None, "offset": 0, "rows": []}
EVENTS_TAIL_BYTES = 3_000_000    # 처음엔 끝 3MB만(9MB 통째 읽기가 바쁜 노트북에서 46초 걸림), 그 뒤엔 새로 붙은 만큼만
EVENTS_KEEP = 8000
NL = bytes([10])


def _event_tab_rows(r: dict) -> list[dict]:
    title, url = r.get("title") or "", r.get("url") or ""
    if not title or not r.get("id"):
        return []
    src = r.get("source") or ""
    base = {"id": r["id"], "source": src, "title": title, "url": url, "summary": (r.get("summary") or "")[:240],
            "published_at": r.get("published_at") or r.get("collected_at") or ""}
    tab = "world" if src in config.WORLD_EVENT_SOURCES else "econ"
    out = [{**base, "tab": tab}]
    if tab == "econ" and any(w in title for w in config.ESTATE_WORDS):
        out.append({**base, "tab": "estate"})            # 같은 뉴스가 🏠 에도(중복 괜찮음)
    return out


def event_rows(path: Path | None = None) -> list[dict]:
    """기존 수집기 기록(덧붙이기만 하는 파일)을 탭 줄 꼴로. 읽기만 한다."""
    path = path or config.EVENTS
    c = _events_cache
    with LOCK:
        try:
            size = path.stat().st_size
        except OSError:
            return []
        if c["path"] != str(path) or size < c["offset"]:          # 다른 파일이거나 줄었으면 처음부터
            c.update(path=str(path), offset=max(0, size - EVENTS_TAIL_BYTES), rows=[], first=True)
        if size == c["offset"]:
            return c["rows"]
        with path.open("rb") as h:
            h.seek(c["offset"])
            chunk = h.read(size - c["offset"])
        if c.pop("first", False) and c["offset"] > 0:              # 중간에서 시작했으면 첫 조각 줄은 버림
            cut = chunk.find(NL) + 1
            chunk, c["offset"] = chunk[cut:], c["offset"] + cut
        end = chunk.rfind(NL) + 1                               # 아직 다 안 쓴 마지막 줄은 다음에
        rows = list(c["rows"])
        for line in chunk[:end].splitlines():
            try:
                rows.extend(_event_tab_rows(json.loads(line)))
            except ValueError:
                continue
        c["offset"] += end
        c["rows"] = rows[-EVENTS_KEEP:]
        return c["rows"]


SAME_EVENT = 0.5                  # 제목 조각이 짧은 쪽의 절반 넘게 겹치면 같은 사건
SOURCE_CAP = 0.3                  # 한 목록에서 한 출처는 최대 30%(다른 출처가 모자랄 때만 넘김)
_BRACKET = re.compile(r"\[[^\]]*\]|\([^)]*\)")


def _grams(title: str) -> set[str]:
    """한글·한자 낱말은 두 글자 조각, 영어·숫자는 낱말 그대로([속보]·(종합)·문장부호 빼고)."""
    out: set[str] = set()
    for w in re.findall(r"[가-힣一-龥]+|[a-z0-9]+", _BRACKET.sub(" ", title.lower())):
        if w.isascii():
            out.add(w)
        else:
            out.update(w[i:i + 2] for i in range(max(1, len(w) - 1)))
    return out


def same_event(a: set[str], b: set[str]) -> bool:
    return len(a & b) >= 3 and len(a & b) / min(len(a), len(b)) >= SAME_EVENT


def _other_zone(a: str, b: str) -> bool:
    """둘 다 정비구역 이름이 있는데 겹치는 이름이 없으면 다른 소식. 입찰공고끼리는 목록을 덮으므로 그대로 묶는다."""
    if "입찰" in a and "입찰" in b:
        return False
    x, y = (set(re.findall(r"[가-힣]+\d+(?:-\d+)?(?=구역|지구)", t)) for t in (a, b))
    return bool(x and y and not x & y)


def tab_items(tab: str, hours: float = 48, limit: int = 60, now: datetime | None = None,
              data: Path | None = None, events: Path | None = None) -> list[dict]:
    """그 탭의 최근 줄, 새 것 먼저. 같은 id·같은 제목은 한 번만.
    여러 언론이 쓴 같은 사건은 가장 새 줄 하나로 묶고 다른 언론 줄은 r["others"]에(언론마다 하나). 한 출처는 limit의 30%까지."""
    now = now or now_utc()
    since = iso(now - timedelta(hours=hours))
    rows = list({r["id"]: r for r in read_tail(items_file(data), ALL) if r.get("tab") == tab}.values())   # 같은 기사는 뒤 줄(고친 제목)만
    rows += [r for r in event_rows(events) if r["tab"] == tab]
    rows = [{**r, "title": html.unescape(r["title"])} for r in rows]          # 피드에서 &quot; 가 그대로 온 제목(12-15 화면에 날것)
    if tab == "ai":                                                          # IT 종합지의 AI와 상관없는 기사는 AI 칸에서 뺌
        rows = [r for r in rows if r["source"] in config.AI_NATIVE or config.AI_WORDS.search(r["title"] + " " + r.get("summary", ""))]
    rows = [r for r in rows if since <= (r.get("published_at") or "") <= iso(now + timedelta(minutes=10))]
    rows.sort(key=lambda r: r["published_at"], reverse=True)
    seen, groups = set(), []                             # groups: (grams, 대표 줄, 묶인 언론들)
    for r in rows:
        k = (r["id"], r["title"].strip())
        if r["id"] in seen or k[1] in seen:
            continue
        seen.update(k)
        g = _grams(k[1])
        hit = next((x for x in groups if same_event(g, x[0]) and not _other_zone(k[1], x[1]["title"])), None)
        if hit is None:
            groups.append((g, {**r, "others": []}, {r["source"]}))
        elif r["source"] not in hit[2]:                  # 같은 언론의 비슷한 기사는 버림(한 언론이 덮지 않게)
            hit[2].add(r["source"])
            hit[1]["others"].append({k2: r[k2] for k2 in ("source", "title", "url")})
    cap = max(1, int(limit * SOURCE_CAP))
    per: dict[str, int] = {}
    out, spare = [], []
    for _, r, _ in groups:
        n = per.get(r["source"], 0)
        (out if n < cap else spare).append(r)
        per[r["source"]] = n + 1
        if len(out) >= limit:
            break
    if len(out) < limit:                                 # 출처가 적은 탭: 남는 자리는 넘친 줄로 채움
        out = sorted(out + spare[:limit - len(out)], key=lambda r: r["published_at"], reverse=True)
    return out


def last_gather(data: Path | None = None) -> str | None:
    rows = read_tail(items_file(data), 1)
    return rows[-1].get("collected_at") if rows else None
