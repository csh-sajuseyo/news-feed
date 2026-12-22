"""레이더 7일 표 — 임무 1112 완료 기준을 날마다 같은 방법으로 잰다(읽기만 함).

  python tools/radar_stats.py [자료 폴더]      기본 = 이 저장소 data/

날(한국 시각)마다: 들어온 기사 · 분류 끝난 비율 · 빈 요약 · 분류 멈춤(시간 초과 따로) · 아침 판(끝난 시각·만든 곳·줄·빈 요약·어색한 줄·돈)
· 그림자(로컬) 아침 판. 아래에 시장 사건 표 줄 수·마지막 시각, 한톨에 꾸러미에 실린 뉴스 줄 수.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
DAYS = 7
HANTOL_STATE = Path(r"C:\CodexProjects\hantol\한아이꾸러미\상태.json")


def rows(p: Path):
    if p.exists():
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def kday(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(KST).date().isoformat()


def brief_cell(f: Path) -> str:
    if not f.exists():
        return "없음"
    b = json.loads(f.read_text(encoding="utf-8"))
    lines = [ln for s in b.get("sections") or [] for ln in s.get("lines") or []]
    done = datetime.fromtimestamp(f.stat().st_mtime, KST).strftime("%H:%M")
    usd = f" ${b['usd']:.3f}" if b.get("usd") else ""
    return f"{done} {b.get('made_by')} 줄{len(lines)} 빈{sum(1 for ln in lines if not ln.get('s'))} 어색{b.get('awkward')}{usd}"


def main(data: Path) -> None:
    today = datetime.now(KST).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(DAYS - 1, -1, -1)]
    labelled = {r["id"]: r for r in rows(data / "labels.jsonl") if r.get("id")}
    got, done, empty, stops, timeouts = Counter(), Counter(), Counter(), Counter(), Counter()
    for r in rows(data / "news_events.jsonl"):
        d = kday(r["collected_at"])
        if d < days[0]:
            continue
        got[d] += 1
        lab = r if r.get("classified") else labelled.get(r["id"])
        if lab:
            done[d] += 1
            empty[d] += not (lab.get("summary_ko") or "").strip()
    for r in rows(data / "run_log.jsonl"):
        stop = " ".join(str(r.get(k) or "") for k in ("classify_stopped", "relabel"))     # 새 기사 분류 + 뒤늦은 다시 분류
        if (r.get("classify_stopped") not in (None, "ai off") or "Error" in stop) and (d := kday(r["at"])) >= days[0]:
            stops[d] += 1
            timeouts[d] += "TimeoutError" in stop
    print("| 날 | 들어옴 | 분류 끝 | 빈 요약 | 분류 멈춤(시간 초과) | 아침 판(끝난 시각·만든 곳) | 그림자(로컬) 아침 판 |")
    print("|---|---|---|---|---|---|---|")
    for d in days:
        rate = f"{done[d]} ({done[d] / got[d]:.0%})" if got[d] else "-"
        print(f"| {d[5:]} | {got[d]} | {rate} | {empty[d]} | {stops[d]} ({timeouts[d]}) | "
              f"{brief_cell(data / 'app' / 'briefs' / f'{d}-morning.json')} | {brief_cell(data / 'app' / 'briefs_local' / f'{d}-morning.json')} |")
    ev = [r for r in rows(data / "시장사건.jsonl")]
    past = [r["시각"] for r in ev if not r.get("예정")]
    print(f"\n시장사건.jsonl: {len(ev)}줄" + (f" · 마지막 사건 {max(past, key=datetime.fromisoformat)}" if past else "")
          + (f" · 파일 쓴 때 {datetime.fromtimestamp((data / '시장사건.jsonl').stat().st_mtime, KST):%m-%d %H:%M}" if ev else " (없음)"))
    try:
        st = json.loads(HANTOL_STATE.read_text(encoding="utf-8"))
        print(f"한톨에 꾸러미({st.get('at', '')[:16]}): 뉴스 {st['종류별']['뉴스']['센']}줄")
    except (OSError, ValueError, KeyError):
        print("한톨에 꾸러미: 읽지 못함")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data")
