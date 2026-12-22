"""시장 사건 표 — data/시장사건.jsonl (🟢 코인AI·🟠 비트선물 연구가 읽는 것, 칸 설명은 docs/시장사건표.md).

모은 기록(news_events.jsonl + 뒤늦은 이름표)과 경제 일정(calendar.json)에서 시장에 닿는 사건만 골라 한 줄씩.
매번 가진 기록 전체로 다시 만든다(같은 입력이면 같은 파일 — 지난 달 치도 저절로 채워짐). 원문은 담지 않는다(요지 한 줄 + 주소).

  python -m news_feed.market_events        지금 한 번 만들고 종류별 건수를 찍는다
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .store import load_events

DATA = Path(__file__).resolve().parent.parent / "data"
NAME = "시장사건.jsonl"
KINDS = ("상장", "상폐", "공지", "규제", "거시 일정", "해킹", "큰 자금")
EXCHANGES = ("Upbit", "Binance")
OFFICIAL = EXCHANGES + ("Fed", "ECB", "BOJ", "BOK", "BLS", "BEA", "MOEF")
MIN_IMPORTANCE = 3          # 언론 기사는 모델이 「눈에 띔」 이상으로 본 것만(거래소·공식 발표는 다 싣는다)
BY_TYPE = {"listing": "상장", "delisting": "상폐", "hack": "해킹", "regulation": "규제", "withdrawal_halt": "공지"}
MACRO_TYPES = {"rates", "inflation", "jobs", "fx", "macro"}
# 이름표가 없는 거래소 공지는 제목 말로(업비트·바이낸스 공지 꼴)
NOTICE_RULES = (
    ("상폐", re.compile(r"거래지원\s*종료|상장\s*폐지|\bdelist|will remove|removal of", re.I)),
    ("상장", re.compile(r"신규\s*거래지원|마켓\s*(?:디지털\s*자산\s*)?추가|will list|will launch|new listing|adds? .*(?:perpetual|margin)", re.I)),
    ("해킹", re.compile(r"해킹|탈취|\bhack|\bexploit", re.I)),
)
BIG_MONEY = re.compile(r"ETF.{0,20}(?:유입|유출|inflow|outflow)|순유입|순유출|대규모\s*(?:청산|매수|매도|매입)|강제\s*청산|고래|\bwhale|"
                       r"liquidat\w+|(?:buys?|bought|acquires?|purchas\w+|sells?|sold).{0,40}(?:billion|million|BTC|bitcoin)|"
                       r"(?:매입|매수|매도).{0,20}(?:억|조)\s*(?:원|달러)", re.I)
OPINION = re.compile(r"\[(?:사설|칼럼|기고|시론|오피니언|기자수첩)[^\]]*\]|전망|예상|예측|관측|내다|의혹|루머|"
                     r"\b(?:opinion|editorial|forecast|outlook|predict\w*|could|may|might|reportedly|rumou?r|analyst)\b", re.I)


def _kind(r: dict) -> str | None:
    src, title, et = r.get("source") or "", r.get("title") or "", r.get("event_type")
    if src in EXCHANGES:
        for kind, pat in NOTICE_RULES:
            if pat.search(title):
                return kind
        return BY_TYPE.get(et, "공지")          # 거래소 공지는 빠짐없이
    if BIG_MONEY.search(title):
        return "큰 자금" if (r.get("importance") or MIN_IMPORTANCE) >= MIN_IMPORTANCE else None
    if src in OFFICIAL:                          # 중앙은행·통계 기관의 발표
        return "거시 일정" if et in MACRO_TYPES and (r.get("importance") or 0) >= MIN_IMPORTANCE else None
    if et in BY_TYPE and (r.get("importance") or 0) >= MIN_IMPORTANCE:
        return BY_TYPE[et]
    return None


def build(events: list[dict], calendar: list[dict], now: datetime) -> list[dict]:
    rows = []
    for r in events:
        kind = _kind(r)
        when = r.get("published_at") or r.get("collected_at")
        if not kind or not when:
            continue
        src = r.get("source") or ""
        rows.append({
            "id": r.get("id"), "시각": when, "종류": kind,
            "대상": r.get("coins") or [],
            "요지": (r.get("summary_ko") or r.get("title") or "").strip()[:160],
            "출처": src, "주소": r.get("url"),
            "사실의견": "의견" if src not in OFFICIAL and OPINION.search(r.get("title") or "") else "사실",
            "중요": r.get("importance"), "방향": r.get("direction"),
            "근거": "모델 이름표" if r.get("classified") else "제목 규칙",
        })
    until = (now + timedelta(days=60)).isoformat()
    for c in calendar or []:                     # 예정된 경제 일정(지난 것 + 앞으로 60일)
        at = c.get("at_utc")
        if not at or at > until:
            continue
        rows.append({"id": f"cal:{c.get('source')}:{at}:{c.get('kind')}", "시각": at, "종류": "거시 일정", "대상": [],
                     "요지": c.get("name_ko") or c.get("title") or "", "출처": c.get("source") or "", "주소": c.get("url"),
                     "사실의견": "사실", "중요": c.get("importance"), "방향": None, "근거": "일정표", "예정": at > now.isoformat()})
    uniq = {x["id"]: x for x in rows}            # 같은 id는 한 줄(뒤 줄 = 고친 제목)
    return sorted(uniq.values(), key=lambda x: datetime.fromisoformat(x["시각"]))


def write(data_dir: Path = DATA, calendar: list[dict] | None = None, now: datetime | None = None) -> dict:
    """표를 다시 만들어 통째로 바꿔 쓴다(읽는 쪽이 반쯤 쓴 파일을 보지 않게 임시 파일 → 바꾸기). 종류별 건수를 돌려준다."""
    now = now or datetime.now(timezone.utc)
    if calendar is None:
        try:
            calendar = json.loads((data_dir / "calendar.json").read_text(encoding="utf-8")).get("events", [])
        except (OSError, ValueError):
            calendar = []
    rows = build(load_events(data_dir, 10**6), calendar, now)
    tmp = data_dir / (NAME + ".tmp")
    tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
    tmp.replace(data_dir / NAME)
    return {"줄": len(rows), **Counter(x["종류"] for x in rows)}


if __name__ == "__main__":
    print(json.dumps(write(), ensure_ascii=False))
