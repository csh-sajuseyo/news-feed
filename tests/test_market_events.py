"""시장 사건 표: 종류 가르기·사실/의견·일정·같은 입력이면 같은 파일."""
import json
from datetime import datetime, timezone

from news_feed import market_events as me

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=timezone.utc)


def ev(i, source, title, **kw):
    return {"id": f"e{i}", "collected_at": "2026-12-21T01:00:00+00:00", "published_at": f"2026-12-21T0{i}:00:00+00:00",
            "source": source, "title": title, "url": f"https://example.com/{i}", **kw}


EVENTS = [
    ev(1, "Upbit", "에이비씨(ABC) 신규 거래지원 안내", coins=["ABC"]),                          # 이름표 없음 → 제목 규칙
    ev(2, "Upbit", "디이에프(DEF) 거래지원 종료 안내", classified=True, event_type="delisting", importance=4, coins=["DEF"],
       summary_ko="업비트, DEF 거래지원 종료"),
    ev(3, "Upbit", "지에이치(GHI) 입출금 일시 중단 안내"),                                      # 그 밖의 거래소 공지
    ev(4, "Newsis", "금융위, 가상자산 2단계법 입법예고", classified=True, event_type="regulation", importance=4),
    ev(5, "Newsis", "어느 회사 실적 발표", classified=True, event_type="regulation", importance=2),   # 덜 중요 → 안 실음
    ev(6, "CoinDesk", "Analyst: Bitcoin ETF inflows could hit record", classified=True, event_type="other", importance=3),
    ev(7, "Fed", "FOMC statement", classified=True, event_type="rates", importance=5),
    ev(8, "Hankyung", "거래소 해킹으로 500억 탈취", classified=True, event_type="hack", importance=4),
    ev(9, "Hankyung", "오늘의 날씨", classified=True, event_type="other", importance=1),
]
CAL = [{"at_utc": "2026-12-23T13:30+00:00", "name_ko": "미국 PCE 물가", "kind": "inflation", "importance": 4, "source": "BEA", "url": "https://bea.gov"},
       {"at_utc": "2027-06-01T13:30+00:00", "name_ko": "먼 일정", "kind": "jobs", "importance": 4, "source": "BLS", "url": "https://bls.gov"}]


def test_kinds_fact_opinion_and_schedule():
    rows = {r["id"]: r for r in me.build(EVENTS, CAL, NOW)}
    assert {k: rows[k]["종류"] for k in ("e1", "e2", "e3", "e4", "e6", "e7", "e8")} == {
        "e1": "상장", "e2": "상폐", "e3": "공지", "e4": "규제", "e6": "큰 자금", "e7": "거시 일정", "e8": "해킹"}
    assert "e5" not in rows and "e9" not in rows
    assert rows["e1"]["근거"] == "제목 규칙" and rows["e2"]["근거"] == "모델 이름표" and rows["e2"]["요지"] == "업비트, DEF 거래지원 종료"
    assert rows["e6"]["사실의견"] == "의견" and rows["e4"]["사실의견"] == "사실" and rows["e1"]["대상"] == ["ABC"]
    cal = [r for r in rows.values() if r["근거"] == "일정표"]
    assert len(cal) == 1 and cal[0]["예정"] is True and cal[0]["종류"] == "거시 일정"      # 60일 넘게 먼 일정은 뺌
    assert all(set(r) >= {"id", "시각", "종류", "대상", "요지", "출처", "주소", "사실의견"} and r["종류"] in me.KINDS for r in rows.values())
    assert [r["시각"] for r in me.build(EVENTS, CAL, NOW)] == sorted(r["시각"] for r in rows.values())


def test_write_is_whole_and_repeatable(tmp_path):
    (tmp_path / "news_events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in EVENTS), encoding="utf-8")
    (tmp_path / "calendar.json").write_text(json.dumps({"events": CAL}), encoding="utf-8")
    n = me.write(tmp_path, now=NOW)
    first = (tmp_path / me.NAME).read_text(encoding="utf-8")
    assert n["줄"] == 8 == len(first.splitlines()) and n["상장"] == 1
    me.write(tmp_path, now=NOW)
    assert (tmp_path / me.NAME).read_text(encoding="utf-8") == first and not (tmp_path / (me.NAME + ".tmp")).exists()
