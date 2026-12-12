"""브리핑 만들기: 제목+출처 목록 → 우리 말 요약(탭마다 몇 줄 + 왜 중요 + 근거 링크).

순서: ask.py(Haiku, --no-think --batch, 하루 상한은 ask.py가 강제) → 막히면 로컬 Ollama → 그래도 안 되면 「제목만」.
베낀 줄(원 제목 20자 이상이 그대로 든 줄)·근거 없는 줄은 버린다. 원문은 보내지도 저장하지도 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .gather import iso, tab_items

KST = timezone(timedelta(hours=9))
TAB_NAME = dict(config.TABS)
SPEC = {   # 종류: (몇 시간 전부터, 탭마다 몇 건, 탭마다 몇 줄, 화면 이름)
    "morning": (14, 30, "3~5", "☀ 아침 브리핑"),
    "evening": (12, 20, "1~2", "🌙 저녁 브리핑"),
    "weekly": (168, 40, "3~5", "🗓 주간 정세"),
}


def collect_input(kind: str, now: datetime, data: Path | None = None, events: Path | None = None):
    hours, per_tab, _, _ = SPEC[kind]
    refs: dict[int, dict] = {}
    lines = []
    for tab in config.TAB_KEYS:
        for r in tab_items(tab, hours=hours, limit=per_tab, now=now, data=data, events=events):
            n = len(refs) + 1
            refs[n] = {"tab": tab, "title": r["title"], "url": r["url"], "source": r["source"]}
            lines.append(f"[{n}] ({tab}) {r['title']} — {r['source']}")
    return refs, lines


def prompt(kind: str, lines: list[str], now: datetime) -> str:
    _, _, n_lines, name = SPEC[kind]
    when = now.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    extra = ('"next_watch": ["다음 주에 볼 신호 2~3개, 한 줄씩"],' if kind == "weekly" else "")
    sig = ('"signals": [{"title": "AI·기술 신호 한 줄(우리 말)", "gist": "왜 신호인가 한 줄", "ref": 번호}],'
           if kind == "morning" else "")
    rule_sig = ("- signals: ai 탭에서 3개. 새 능력 / 값이 크게 내림 / 규제·제도 변화 / 「다음에 이게 나오면 흐름이 맞다」로 쓸 수 있는 것.\n"
                if kind == "morning" else "")
    return f"""너는 바쁜 한국인 직장인을 위한 뉴스 브리핑 편집자다. 지금은 {when}(한국 시각), 만들 것은 「{name}」.
아래는 기사 제목과 출처 목록이다(본문 없음). 트렌드와 정세를 알 수 있게 탭마다 정리하라.

규칙:
- 쉬운 한국어 존댓말 아닌 평서문(「~했다」「~이다」). 한 줄 60자 안팎.
- 제목 문장을 그대로 옮기지 말고 네 말로 새로 써라. 영어 제목도 한국어로 풀어 써라.
- 목록에 없는 사실·숫자를 지어내지 마라. 줄마다 근거 기사 번호(r)를 1~3개 붙여라.
- 탭(ai, estate, econ, edu, world)마다 {n_lines}줄. 같은 사건 기사는 한 줄로 묶어라. 광고·연예·사건사고는 빼라. 기사가 없는 탭은 빼라.
- why: 그 탭이 왜 중요한지(나·내 돈·내 일과의 연결) 한 줄.
{rule_sig}- one_line: 오늘 전체를 한 문장으로.
- JSON 하나만 답하라. 설명·코드 울타리 없이.

꼴:
{{"one_line": "…", "sections": [{{"tab": "ai", "lines": [{{"t": "…", "r": [1, 2]}}], "why": "…"}}], {extra} {sig} "end": true}}

목록:
""" + "\n".join(lines)


def parse_json(text: str) -> dict | None:
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        v = json.loads(text[s:e + 1])
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def copied(line: str, titles: list[str], w: int = 20) -> bool:
    """원 제목의 연속 w자 이상이 그대로 들어 있으면 베낀 줄로 본다."""
    ln = _norm(line)
    for t in titles:
        tn = _norm(t)
        for i in range(0, max(0, len(tn) - w) + 1, 4):
            if len(tn) >= w and tn[i:i + w] in ln:
                return True
    return False


def _refs(raw, refs: dict[int, dict]) -> list[int]:
    out = []
    for x in raw if isinstance(raw, list) else [raw]:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n in refs and n not in out:
            out.append(n)
    return out[:3]


def link(n: int, refs: dict[int, dict]) -> dict:
    r = refs[n]
    return {"source": r["source"], "url": r["url"], "title": r["title"]}


def clean(v: dict, refs: dict[int, dict], kind: str) -> tuple[dict, int]:
    """모델 답을 검사해 화면 꼴로. (결과, 버린 줄 수)."""
    titles = [r["title"] for r in refs.values()]
    dropped = 0
    sections = []
    by_tab: dict[str, dict] = {}
    for s in v.get("sections") or []:
        if not isinstance(s, dict) or s.get("tab") not in config.TAB_KEYS:
            continue
        sec = by_tab.setdefault(s["tab"], {"tab": s["tab"], "name": TAB_NAME[s["tab"]], "lines": [], "why": ""})
        for ln in s.get("lines") or []:
            if not isinstance(ln, dict):
                dropped += 1
                continue
            t, rs = str(ln.get("t") or "").strip(), _refs(ln.get("r"), refs)
            if not (6 <= len(t) <= 200) or not rs or copied(t, titles):
                dropped += 1
                continue
            links = {}
            for n in rs:                                 # 같은 언론사는 칩 하나(첫 기사로)
                links.setdefault(refs[n]["source"], link(n, refs))
            sec["lines"].append({"t": t, "links": list(links.values())})
        why = str(s.get("why") or "").strip()[:200]
        if why and not copied(why, titles):
            sec["why"] = why
    for tab in config.TAB_KEYS:
        if tab in by_tab and by_tab[tab]["lines"]:
            sections.append(by_tab[tab])
    out = {"one_line": str(v.get("one_line") or "").strip()[:200], "sections": sections}
    if copied(out["one_line"], titles):
        out["one_line"] = ""
    if kind == "weekly":
        out["next_watch"] = [str(x).strip()[:200] for x in (v.get("next_watch") or []) if str(x).strip()][:3]
    if kind == "morning":
        sigs = []
        for s in v.get("signals") or []:
            if not isinstance(s, dict):
                continue
            rs = _refs(s.get("ref"), refs)
            title = str(s.get("title") or "").strip()[:160]
            if rs and title and not copied(title, titles):
                sigs.append({**link(rs[0], refs), "headline": refs[rs[0]]["title"], "title": title,   # title = 우리 말(원 제목은 headline)
                             "gist": str(s.get("gist") or "").strip()[:200]})
        out["signals"] = sigs[:3]
    return out, dropped


# ── 부르는 길 ─────────────────────────────────────────────────────────────
def call_ask(text: str, timeout: float = 9000) -> tuple[str | None, dict, str]:
    """(답, 비용 정보, 실패 까닭). 상한·막힘이면 답 None."""
    with tempfile.TemporaryDirectory() as d:
        q, a = Path(d) / "q.txt", Path(d) / "a.txt"
        q.write_text(text, encoding="utf-8")
        cmd = [sys.executable.replace("pythonw.exe", "python.exe"), "-I", str(config.ASK), "--model", "haiku",
               "--feature", "한숨에_브리핑", "--project", "news-feed", "--in", str(q), "--out", str(a),
               "--max-tokens", "4000", "--no-think", "--batch"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, {}, f"ask 실패: {type(e).__name__}"
        if p.returncode != 0 or not a.exists():
            return None, {}, f"ask 끝 코드 {p.returncode}: {(p.stderr or '').strip()[-160:]}"
        info = parse_json(p.stdout or "") or {}
        return a.read_text(encoding="utf-8"), info, ""


def call_local(text: str, timeout: float = 1800) -> tuple[str | None, str]:
    body = json.dumps({"model": config.LOCAL_MODEL, "prompt": text, "stream": False, "format": "json",
                       "options": {"temperature": 0.3, "num_ctx": 16384}}).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()).get("response") or None, ""
    except Exception as e:
        return None, f"로컬 실패: {type(e).__name__}"


def titles_only(refs: dict[int, dict]) -> dict:
    """AI 없이: 탭마다 최신 제목 3개(제목 그대로, 링크와 함께)."""
    sections = []
    for tab in config.TAB_KEYS:
        ns = [n for n, r in refs.items() if r["tab"] == tab][:3]
        if ns:
            sections.append({"tab": tab, "name": TAB_NAME[tab], "why": "",
                             "lines": [{"t": refs[n]["title"], "links": [link(n, refs)]} for n in ns]})
    return {"one_line": "", "sections": sections}


def make(kind: str, now: datetime | None = None, data: Path | None = None, events: Path | None = None,
         ask=call_ask, local=call_local) -> dict:
    now = now or datetime.now(timezone.utc)
    data = data or config.DATA
    refs, lines = collect_input(kind, now, data, events)
    notes: list[str] = []
    result, made_by, cost = None, "제목만", {}
    if refs:
        text = prompt(kind, lines, now)
        ans, cost, why = ask(text)
        if ans and (v := parse_json(ans)):
            result, made_by = v, "haiku"
        else:
            notes.append(why or "haiku 답을 못 읽음")
            ans, why = local(text)
            if ans and (v := parse_json(ans)):
                result, made_by = v, "로컬 " + config.LOCAL_MODEL
            else:
                notes.append(why or "로컬 답을 못 읽음")
    out, dropped = clean(result, refs, kind) if result else (titles_only(refs), 0)
    if result and not out["sections"]:                 # 모델 답이 검사를 하나도 못 넘으면 제목만
        notes.append("모든 줄이 검사에서 빠짐")
        out, made_by = titles_only(refs), "제목만"
    day = now.astimezone(KST).date().isoformat()
    b = {"kind": kind, "name": SPEC[kind][3], "day": day, "made_at": iso(now), "made_by": made_by,
         "usd": cost.get("usd"), "items_in": len(refs), "dropped": dropped, "notes": notes, **out}
    d = data / "briefs"
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{day}-{kind}.tmp"
    tmp.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / f"{day}-{kind}.json")
    if kind == "morning" and b.get("signals"):
        export_signals(b, data)
    return b


def export_signals(b: dict, data: Path, inbox: Path | None = None) -> list[Path]:
    """기술 신호 → data/app/tech_signals/날짜.json + 한톨에 줍기\\뉴스신호_날짜.json (한톨에 줍기 줄과 같은 칸)."""
    inbox = config.HANTOL_INBOX if inbox is None else inbox
    at = datetime.fromisoformat(b["made_at"]).astimezone(KST)
    items = [{"id": "news:" + hashlib.sha1(s["url"].encode()).hexdigest()[:12], "at": at.isoformat(timespec="minutes"),
              "src": "news-feed", "to": "💡 한톨에", "title": s["title"], "url": s["url"],
              "day": at.strftime("%m-%d %H:%M"), "gist": s.get("gist", ""), "source": s.get("source", "")}
             for s in b["signals"]]
    doc = {"day": b["day"], "made_at": b["made_at"], "made_by": b["made_by"], "what": "한숨에 아침 브리핑의 AI·기술 신호 3개(제목·링크·우리 말 한 줄)",
           "items": items}
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    out = []
    for folder, name in ((data / "tech_signals", f"{b['day']}.json"), (inbox, f"뉴스신호_{b['day']}.json")):
        if folder is None or (folder == inbox and not folder.parent.exists()):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
        out.append(folder / name)
    return out


def latest(data: Path | None = None) -> dict[str, dict]:
    """종류마다 가장 최근 브리핑."""
    d = (data or config.DATA) / "briefs"
    out: dict[str, dict] = {}
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            b = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out[b.get("kind", "")] = b
    return out


def has(day: str, kind: str, data: Path | None = None) -> bool:
    return ((data or config.DATA) / "briefs" / f"{day}-{kind}.json").exists()


def due(now: datetime, data: Path | None = None) -> list[str]:
    """지금 만들어야 할 판(30분 전부터, 3시간 늦게까지, 아직 없는 것)."""
    k = now.astimezone(KST)
    out = []
    for kind, wd, h, m in config.SLOTS:
        if wd is not None and k.weekday() != wd:
            continue
        at = k.replace(hour=h, minute=m, second=0, microsecond=0)
        if at - timedelta(minutes=config.LEAD_MIN) <= k <= at + timedelta(hours=config.LATE_OK_H) \
                and not has(k.date().isoformat(), kind, data):
            out.append(kind)
    return out
