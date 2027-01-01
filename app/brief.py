"""브리핑 만들기: 제목+출처 목록 → 우리 말 요약(탭마다 몇 줄 + 왜 중요 + 근거 링크).

순서: 구독(GPT → Claude, 하루 상한은 공용 장부가 강제) → 막히면 로컬 Ollama → 그래도 안 되면 「제목만」.
베낀 줄(원 제목 20자 이상이 그대로 든 줄)·근거 없는 줄은 버린다. 원문은 보내지도 저장하지도 않는다.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import threading
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from . import config
from .gather import iso, tab_items
from news_feed.classifier import _loaded_ctx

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
            desc = re.sub(r"\s+", " ", r.get("summary") or "").strip()[:140]
            refs[n] = {"tab": tab, "title": r["title"], "url": r["url"], "source": r["source"], "summary": desc}
            more = f" 외 {len(r['others'])}곳" if r.get("others") else ""     # 여러 언론이 쓴 사건 = 더 큰 소식
            lines.append(f"[{n}] ({tab}) {r['title']} — {r['source']}{more}" + (f" | 설명: {desc}" if desc else ""))
    return refs, lines


def past_signals(now: datetime, data: Path | None = None, days: int = 14) -> list[str]:
    """지난 days일(오늘 제외)에 낸 기술 신호 제목. 같은 주제를 다시 고르지 않게 지시문에 넣는다(12-27 눈 감사)."""
    today = now.astimezone(KST).date()
    out = []
    for f in sorted(((data or config.DATA) / "tech_signals").glob("*.json")):
        if (today - timedelta(days=days)).isoformat() <= f.stem < today.isoformat():
            try:
                out += [str(x["title"]) for x in json.loads(f.read_text(encoding="utf-8"))["items"]]
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return out


def prompt(kind: str, lines: list[str], now: datetime, prev: list[str] | None = None, past: list[str] | None = None) -> str:
    _, _, n_lines, name = SPEC[kind]
    when = now.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    extra = ('"next_watch": ["다음 주에 볼 신호 2~3개, 한 줄씩"],' if kind == "weekly" else "")
    sig = ('"signals": [{"title": "AI·기술 신호 한 줄(우리 말)", "gist": "왜 신호인가 한 줄", "ref": 번호'
           + (', "same": 0' if past else "") + '}],'
           if kind == "morning" else "")
    # 12-16 성현님 「흐름이 맞다 어색한 번역」 — 예전 지시문의 틀말을 Haiku가 그대로 베꼈다. 틀말 대신 꼴 예만 준다.
    rule_sig = ("- signals: ai 탭에서 3개(새 능력 / 값이 크게 내림 / 규제·제도 변화). gist = 앞으로 무엇을 보면 되는지 한국 신문 문장 한 줄: 누가 무엇을 하면 무슨 뜻인지 쓴다. 꼴 예(내용은 쓰지 마라): 「다른 회사도 다음 달 비슷한 비서 AI를 내놓으면 경쟁이 본격화했다는 뜻이다」. 「흐름이 맞다」「~로 이어질지 주목」처럼 영어를 옮긴 틀말은 쓰지 마라.\n"
                if kind == "morning" else "")
    if past and kind == "morning":
        rule_sig += ("- signals 는 3개 대신 중요한 순서로 6개를 적어라. 각 신호의 same 에는 아래 「지난 신호」 가운데 주제가 같은 것의 번호를 적고, 없으면 0 을 적어라. 같은 회사의 같은 조치·정책·흐름은 새 사실이 더해졌거나 표현이 달라도 같은 주제다. 회사만 같고 다른 일이면 0 이다.\n"
                     "지난 신호:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(past, 1)) + "\n")
    fol = ""
    if prev and kind != "weekly":
        fol = ("- 지난 판 핵심 소식(P번호) 중 오늘 목록에 그 뒤 소식이 있는 사건이면 그 top3 항목에 \"follow\": {\"p\": P번호, \"now\": \"그 뒤 달라진 점 한 문장(목록에 있는 사실만)\"}을 붙여라. 같은 분야일 뿐 같은 사건이 아니면 붙이지 마라. 없으면 생략.\n"
               "지난 판 핵심 소식:\n" + "\n".join(f"P{i}. {t}" for i, t in enumerate(prev, 1)) + "\n")
    return f"""너는 한 사람을 위한 뉴스 브리핑 편집자다. 지금은 {when}(한국 시각), 만들 것은 「{name}」.
관심 분야: 서울 집값·전월세, 코인 투자, 교육·행정 제도, 일에 쓰는 AI 도구. (글에 「독자」「공무원 독자」 같은 호칭을 쓰지 마라.)
아래는 기사 제목·출처·짧은 설명 목록이다(본문 없음). 탭마다 정리하라.

규칙:
- t(한 줄) = 누가 + 무엇을 했나 + 숫자나 날짜(목록에 있으면 꼭 넣어라). 60자 안팎, 평서문(「~했다」「~이다」).
  꼴 예(내용은 쓰지 마라): 「A사가 11일 새 모델 B를 냈고 값은 절반이다」, 「C구 아파트 전셋값이 3주째 올랐다(D원 집계)」.
  나쁜 예: 「AI 기술의 급격한 발전으로 보안의 중요성이 커지는 시점이다」 — 누가·무엇이 없는 뻔한 말.
- 「방금 전」「N시간 전」「N분 전」 같은 상대 시간은 쓰지 마라(글은 몇 시간 뒤에 읽힌다). 「오늘 아침」「15일 밤」처럼 쓴다.
- 이런 말은 쓰지 마라: {', '.join(VAGUE)}. 번역투 「~가 제기된다/논의된다/강조된다」 대신 누가 무엇을 말했는지 그대로 써라.
- s(펼치면 보이는 요약) = 2~3문장, 합쳐 150자 안팎, 평서문(「~했다」, 「~습니다」 금지). 제목·설명에 있는 사실만 네 말로. 첫 문장부터 t에 없는 사실을 써라(t를 되풀이하지 마라). 설명 문장을 그대로 옮기지 마라.
- 제목 문장을 그대로 옮기지 마라. 영어 제목도 한국어로 풀어 써라.
- 목록에 없는 사실·숫자를 지어내지 마라. 줄마다 근거 기사 번호(r)를 1~3개 붙여라.
- 전망·의혹·발의·주장은 단계를 밝혀라(「~전망」「~의혹 보도(상대는 부인)」「법안 발의」). 「~했다」로 단정하지 말고, 제목·설명보다 센 말로 바꾸지 마라(「주춤」을 「꺾였다」로 쓰지 마라). 해설 기사의 제도를 「새로 나왔다」고 쓰지 마라.
- 탭(ai, estate, econ, edu, world)마다 {n_lines}줄. 같은 사건 기사는 한 줄로 묶어라. 광고·연예·사건사고는 빼라. 기사가 없는 탭은 빼라.
- 탭은 괄호 표시보다 내용으로 정하라: ai는 AI 모델·도구·AI 규제만, 관세·무역·금융은 econ, 외교·전쟁·정상회담은 world.
- world 기사가 있으면 world 탭을 꼭 만들어라(3줄 이상).
- 관심 분야와 닿지 않는 해외 지역 제도·여론조사·인물 순위는 빼라. s는 되도록 채우고, 외국 이름은 원문 표기대로 옮겨라(Bamboo → 밤부).
- 「외 n곳」은 다른 언론 n곳도 쓴 사건이다. 여러 언론이 쓴 사건을 먼저 보고, 한 탭이 한 출처 기사로만 채워지지 않게 여러 출처에서 골라라.
- top3: 오늘 가장 중요한 소식을 중요한 순서로 다섯 개(서로 다른 사건. 앞의 셋을 싣고 나머지는 예비다). body 는 제목·설명 문장을 그대로 옮기면 버려진다. 첫 문장부터 어순과 낱말을 바꿔 네 말로 써라. 직역 투는 쓰지 마라: {', '.join(m for m, _ in BANNED)}. title = 25자 안 짧은 제목(누가 무엇을), body = 1~2문장 평서문: 한국 신문 첫 문장처럼 누가·무엇을·얼마나를 한 문장에 한 사실로(예: 「대신정보통신이 한 달 새 1,028억 원어치 공공 IT 사업을 따냈다.」). 「누구에게 어떤 의미」는 문장마다 붙이지 마라. 꼭 필요할 때만 사실처럼 짧게 한 줄. 국내 금융·보안 사고를 먼저 본다.
{rule_sig}{fol}- one_line: top3 첫 번째 소식을 신문 첫 문장처럼 누가·무엇을·얼마나로 한 문장. 화면에서 핵심 소식 바로 위에 보이는 줄이니 다른 사건을 쓰지 마라.
- JSON 하나만 답하라. 설명·코드 울타리 없이.

꼴:
{{"one_line": "…", "sections": [{{"tab": "ai", "lines": [{{"t": "…", "s": "…", "r": [1, 2]}}]}}], "top3": [{{"title": "…", "body": "…", "r": [1]}}], {extra} {sig} "end": true}}

목록:
""" + "\n".join(lines)


# 「작전을 벌리면」처럼 벌이다를 벌리다로 쓴 것만 고친다(12-28 아침 판). 격차·입을 벌리다는 맞는 말이라 두고 본다.
_BEOLI = re.compile(r"((?:작전|전쟁|전투|공습|시위|파업|사업|수사|논쟁|공방|협상|캠페인|행사)(?:을|를)? ?)벌([리려렸린릴])")
_BEOI = dict(zip("리려렸린릴", "이여였인일"))
# 「사용법을 가르리는」은 가르치다의 오타(12-29 저녁 판). 「승부를 가르리라」는 맞는 말이라 뒤 글자를 좁힌다.
_GAREURI = re.compile(r"가르리(?=[는고며])")


def parse_json(text: str) -> dict | None:
    text = _BEOLI.sub(lambda m: m[1] + "벌" + _BEOI[m[2]], text)
    text = _GAREURI.sub("가르치", text)
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        v = json.loads(text[s:e + 1])
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


# 뻔한 말·번역투 — 이 말이 든 줄은 버리고, 「왜 중요」·요약은 비운다(12-12 성현님: 누가·무엇을·숫자가 든 문장만)
VAGUE = ("중요성이 커", "중요해지고", "중요성이 부각", "중요성이 강조", "급격한 발전", "시점이다", "제기된다", "논의된다",
         "강조된다", "주목된다", "관심이 쏠", "귀추가", "눈길을 끈다", "필요성이 커", "패러다임", "가속화되고",
         "새로운 국면", "간접 영향", "흐름이 겹", "변화가 예상", "핵심 축", "핵심으로 자리", "자리 잡고 있다", "직결된다",
         # 12-13 Opus 검토에서 더함(정상 줄을 버리지 않을 것만; 「기세다」「청신호」는 숫자 든 좋은 줄에도 나와서 뺌)
         "점검할 만하", "첫 신호다", "맞는 방향이다", "이어질 것으로 본다", "시사한다", "주목할 만하", "촉각을 곤두")
STYLE_BAN = Path(r"C:\CodexProjects\_shared\한국어문체_금지.json")   # 한장에가 키우는 공용 목록(뻔한말·금지 직역 투)


def load_style(path: Path = STYLE_BAN) -> tuple[tuple[str, ...], list[tuple[str, re.Pattern]]]:
    """공용 json의 뻔한말 + 위 목록(공용에 아직 없는 것), 금지 정규식. 파일이 없거나 깨지면 위 목록만."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        words = [str(w) for w in d.get("뻔한말") or [] if str(w).strip()]
        bans = [(str(b.get("말") or ""), re.compile(b["정규식"])) for b in d.get("금지") or [] if isinstance(b, dict) and b.get("정규식")]
    except (OSError, ValueError, KeyError, TypeError, re.error):
        return VAGUE, []
    return tuple(dict.fromkeys(words + list(VAGUE))), bans


VAGUE, BANNED = load_style()


REL_TIME = re.compile(r"방금 전|\d+\s*(?:시간|분) 전")   # 판은 몇 시간 뒤에도 읽혀서 「0시간 전」이 거짓이 된다(12-16 감사)


def vague(s: str) -> bool:
    return any(w in (s or "") for w in VAGUE) or bool(REL_TIME.search(s or ""))


def banned(s: str) -> bool:
    """직역 투(「~할 필요가 있다」「것으로 예상된다」 등) — 지시(12-13 1120)대로 top3에만 쓴다."""
    return any(p.search(s or "") for _, p in BANNED)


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


def prev_top(kind: str, now: datetime, data: Path | None = None) -> tuple[str, list[str]]:
    """바로 앞 판(주간·같은 날 같은 판 제외)의 핵심 소식 제목. (「12-14 저녁」, [제목…])."""
    day = now.astimezone(KST).date().isoformat()
    ok = [b for k, b in latest(data).items() if k != "weekly" and b.get("top3") and b.get("made_at", "") < iso(now)
          and (b.get("day"), k) != (day, kind)]
    b = max(ok, key=lambda x: x["made_at"], default=None)
    return (f"{b['day'][5:]} {'아침' if b['kind'] == 'morning' else '저녁'}", [t["title"] for t in b["top3"]]) if b else ("", [])


def _same_event(a: str, b: str) -> bool:
    """낱말(앞 두 글자)이 둘 이상 겹치면 같은 사건. 모델이 뒷소식을 딴 기사에 붙이는 일을 막는다(12-21~24 5건 중 4건)."""
    w = lambda s: {_JOSA.sub("", x)[:2] for x in re.findall(r"[가-힣A-Za-z0-9]{2,}", s)}
    return len(w(a) & w(b)) >= 2


def said_before(kind: str, now: datetime, data: Path | None = None) -> str:
    """지난 아침·저녁 판(이번 판 제외)에 이미 쓴 글."""
    day = now.astimezone(KST).date().isoformat()
    return " ".join(x for k, b in latest(data).items() if k != "weekly" and b.get("made_at", "") < iso(now) and (b.get("day"), k) != (day, kind)
                    for x in [ln["t"] + ln.get("s", "") for s in b.get("sections") or [] for ln in s["lines"]]
                    + [t.get("body", "") for t in b.get("top3") or []])


def _repeats(line: str, said: str) -> bool:
    """글자 두 개 묶음의 60% 이상이 지난 판에 있으면 되풀이(12-24~28 뒷소식 8건: 되풀이 0.60~0.79, 새 소식 0.30~0.56)."""
    g = _bigrams(line)
    return len(g & _bigrams(said)) >= 0.6 * len(g)


def clean(v: dict, refs: dict[int, dict], kind: str, prev: tuple[str, list[str]] = ("", []), said: str = "") -> tuple[dict, int]:
    """모델 답을 검사해 화면 꼴로. (결과, 버린 줄 수)."""
    titles = [r["title"] for r in refs.values()]
    descs = titles + [r.get("summary") or "" for r in refs.values()]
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
            if not (6 <= len(t) <= 200) or not rs or copied(t, titles) or vague(t):
                dropped += 1
                continue
            summ = str(ln.get("s") or "").strip()[:300]
            if copied(summ, descs):      # 베낀 문장만 뺀다(통째로 비우면 판마다 3~11줄이 설명 없이 나갔다)
                summ = " ".join(x for x in re.split(r"(?<=다\.)\s+", summ) if not copied(x, descs))
            if vague(summ) or copied(summ, descs):
                summ = ""
            links = {}
            for n in rs:                                 # 같은 언론사는 칩 하나(첫 기사로)
                links.setdefault(refs[n]["source"], link(n, refs))
            sec["lines"].append({"t": t, "s": summ, "links": list(links.values())})
        why = str(s.get("why") or "").strip()[:200]
        if why and not copied(why, titles) and not vague(why):
            sec["why"] = why
    for tab in config.TAB_KEYS:
        if tab in by_tab and by_tab[tab]["lines"]:
            sections.append(by_tab[tab])
    out = {"one_line": str(v.get("one_line") or "").strip()[:200], "sections": sections}
    if copied(out["one_line"], titles) or vague(out["one_line"]):
        out["one_line"] = ""
    top, lead, raw = [], False, v.get("top3") or []
    for it in raw:      # 세 가지 핵심 소식: 제목 + 본문(영향받는 사람까지) + 출처
        if not isinstance(it, dict):
            dropped += 1
            continue
        title, body, rs = str(it.get("title") or "").strip()[:60], str(it.get("body") or "").strip()[:240], _refs(it.get("r"), refs)
        if not (4 <= len(title)) or not rs or vague(title) or vague(body) or banned(title + " " + body) or copied(body, descs):
            dropped += 1
            continue
        links = {}
        for n in rs:
            links.setdefault(refs[n]["source"], link(n, refs))
        item = {"title": title, "body": body, "links": list(links.values())}
        f = it.get("follow")                       # 지난 판 사건의 뒷소식: 번호가 맞고 글이 검사를 넘을 때만
        if isinstance(f, dict) and isinstance(f.get("p"), int) and 1 <= f["p"] <= len(prev[1]):
            now_t = str(f.get("now") or "").strip()[:120]
            if len(now_t) >= 8 and _same_event(prev[1][f["p"] - 1], title + " " + body) and not vague(now_t) and not banned(now_t) and not copied(now_t, titles) and not (said and _repeats(now_t, said)):
                item["follow"] = {"when": prev[0], "was": prev[1][f["p"] - 1], "now": now_t}
        lead = lead or it is raw[0]
        top.append(item)
    out["top3"] = top[:3]
    if raw and not lead:      # 맨 위 한 줄은 1번 사건 이야기다. 1번이 빠지면 같이 뺀다(몇 번인지는 lead_dropped 로 센다)
        out["one_line"], out["lead_dropped"] = "", True
    if kind == "weekly":
        out["next_watch"] = [str(x).strip()[:200] for x in (v.get("next_watch") or []) if str(x).strip()][:3]
    if kind == "morning":
        sigs = []
        for s in v.get("signals") or []:
            if not isinstance(s, dict) or str(s.get("same") or 0) != "0":   # 지난 14일과 같은 주제
                continue
            rs = _refs(s.get("ref"), refs)
            title = str(s.get("title") or "").strip()[:160]
            if rs and title and not copied(title, titles) and not vague(title) and not banned(title):
                sigs.append({**link(rs[0], refs), "headline": refs[rs[0]]["title"], "title": title,   # title = 우리 말(원 제목은 headline)
                             "gist": "" if vague(gist := str(s.get("gist") or "").strip()[:200]) or banned(gist) else gist})
        out["signals"] = sigs[:3]
    return out, dropped


# ── 부르는 길 ─────────────────────────────────────────────────────────────
def call_ask(text: str, feature: str = "한숨에_브리핑", model: str = "sonnet", wait: int = 0) -> tuple[str | None, dict, str]:
    """(답, {"writer": 글쓴이}, 실패 까닭). 구독 길(GPT → Claude)만 쓴다 — 유료 한도는 0(12-26 성현님 「딱 구독 사용량만」).
    길·상한·장부는 한톨에 tools/api.py 것을 함께 쓴다. model "light" 는 가벼운 물음(하루 300번 따로 셈)."""
    try:
        spec = importlib.util.spec_from_file_location("hantol_api", config.SUBSCRIBE)
        api = importlib.util.module_from_spec(spec)      # 부를 때마다 새로 읽는다: 글쓴이 이름(전역)이 다른 물음과 안 섞인다
        spec.loader.exec_module(api)
        api.WAIT = wait or api.WAIT                      # 글쓴이 하나를 기다리는 초(GPT → Claude 이니 많아야 두 배)
        ans = api.subscribe(feature, "뉴스 정리 일이다. 받은 글에 적힌 꼴 그대로만 답한다.", text, 0, "medium", model, api.LEDGER)
        return ans, {"writer": api.LAST_WRITER.split("(")[0]}, ""
    except Exception as e:                 # 길이 없거나 다 막혀도 브리핑은 로컬 → 제목만으로 이어 간다
        return None, {}, f"구독 실패: {type(e).__name__}: {e}"[:300]


def call_local(text: str, timeout: float = 900) -> tuple[str | None, str]:
    """mesa 로컬 모델. 문맥 길이는 지금 떠 있는 값 그대로(다른 값이면 모델을 다시 올려 다른 창이 멈춘다)."""
    base = "http://127.0.0.1:11434"
    body = json.dumps({"model": config.LOCAL_MODEL, "prompt": text, "stream": False, "think": False, "format": "json",
                       "options": {"temperature": 0.3, "num_ctx": _loaded_ctx(base), "num_predict": 8000}}).encode()
    req = urllib.request.Request(base + "/api/generate", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()).get("response") or None, ""
    except Exception as e:
        return None, f"로컬 실패: {type(e).__name__}"


def local_by_tab(kind: str, lines: list[str], now: datetime, prev: list[str], local, past: list[str] | None = None) -> tuple[dict | None, str]:
    """로컬 모델은 탭 하나씩 부른다. 150줄을 한 번에 주면 칸을 빼먹고 설명을 베낀다(12-22 실측: 22줄 → 13줄, 경제 칸 없음, 빈 요약 7줄).
    그 탭 칸만 받고, 앞에서 이미 쓴 기사 번호가 든 줄·핵심 소식은 뺀다(같은 사건이 칸마다 겹침). 한 줄 요약은 경제 칸 것을 먼저.
    (합친 답 또는 None, 실패 까닭)"""
    out: dict = {"sections": [], "top3": [], "signals": [], "one_line": ""}
    why, used, top_used = "", set(), set()

    def fresh(items, key: str, seen: set) -> list[dict]:
        keep = []
        for it in items if isinstance(items, list) else []:
            rs = {str(x) for x in (it.get(key) if isinstance(it.get(key), list) else [it.get(key)])} if isinstance(it, dict) else set()
            if rs and not rs & seen:
                seen |= rs
                keep.append(it)
        return keep

    for tab in config.TAB_KEYS:
        part = [ln for ln in lines if f"] ({tab}) " in ln[:len(tab) + 12]]
        if not part:
            continue
        ans, w = local(prompt(kind, part, now, prev, past) + f"\n\n이번에는 {tab} 탭 하나만 만들어라(다른 탭 금지). 글에 기사 번호를 쓰지 마라(번호는 r 칸에만).")
        v = parse_json(ans or "")
        if not v or any(not isinstance(v.get(k) or [], list) for k in ("sections", "top3", "signals", "next_watch")):
            why = w or "로컬 답을 못 읽음"
            continue
        for s in v.get("sections") or []:
            if isinstance(s, dict) and s.get("tab") == tab and (ls := fresh(s.get("lines"), "r", used)):
                out["sections"].append({**s, "lines": ls})
        first = fresh(v.get("top3"), "r", top_used)[:1]
        if first and not out["top3"]:      # 맨 위 한 줄은 핵심 1번을 낸 탭 것
            out["one_line"] = v.get("one_line") or ""
        out["top3"] += first
        out["signals"] += (v.get("signals") or []) if tab == "ai" else []
        if kind == "weekly":
            out["next_watch"] = out.get("next_watch", []) + (v.get("next_watch") or [])[:1]
    return (out if out["sections"] else None), why


POLISH_RULES = """아래 JSON의 글을 자연스러운 한국 신문 문장으로 다듬어라. 뜻·숫자·사실은 그대로, 새 사실은 더하지 마라.
- 「~하면 ~라는 뜻이다」처럼 조건을 단 문장은 「~할 것으로 보인다」 같은 전망으로 바꾸지 마라.
- 번역투(「~에 대한」「~로 인해」「~할 필요가 있다」「~로 예상된다」)와 「독자」「공무원 독자」 같은 호칭을 없애라.
- 첫 문장은 누가·무엇을·얼마나, 한 문장에 한 사실. 「이는 ~와 맞닿아 있다」 「~는 참고할 만하다」 같은 의미 붙이기 문장은 빼라.
- 「.s」 값은 같은 줄 「.t」 제목을 되풀이하지 마라. 제목에 없는 사실부터 쓴다.
- 키와 개수는 그대로. 값만 고쳐 JSON 하나로, 설명·코드 울타리 없이 답하라.

"""


_NUMBER = re.compile(r"([-−▼▲△▽$€¥£₩]?)(\d[\d,]*(?:\.\d+)?)(?:\s*(퍼센트포인트|%\s?포인트|%p|퍼센트|%"
                     r"|[십백천만억조]+여?\s*(?:달러|원|엔|유로|위안|파운드|명|건|개|가구)?|달러|원|엔|유로|위안|파운드"
                     r"|개월|개국|개사|개|시간|시|분기|분|초|주년|주|년|월|일|달|세대|세|명|가구|건|곳|배럴|배|차례|차|회|호|층|채|대|척)"
                     r"|([A-Za-z]+|[가-힣]))?")
_AFTER = set("은는이가을를의에로와과도으까부보라였인며고")    # 숫자 바로 뒤 조사 첫 글자 — 단위가 아님


def numbers(s: str) -> Counter:
    """글 속 숫자와 단위(쉼표·띄어쓰기·「퍼센트/%」 같은 쓰는 꼴 차이는 없앰)."""
    out: Counter = Counter()
    for sign, n, unit, other in _NUMBER.findall(s):
        u = re.sub(r"\s", "", unit or ("" if other in _AFTER else other)).replace("퍼센트", "%").replace("%포인트", "%p")
        out[sign.replace("−", "-"), Decimal(n.replace(",", "")).normalize(), u] += 1
    return out


def _texts(out: dict) -> dict[str, str]:
    d = {"one_line": out.get("one_line", "")}
    for i, t in enumerate(out.get("top3") or []):
        d[f"top{i}.title"], d[f"top{i}.body"] = t["title"], t["body"]
    for i, s in enumerate(out.get("sections") or []):
        for j, ln in enumerate(s["lines"]):
            d[f"s{i}.{j}.t"], d[f"s{i}.{j}.s"] = ln["t"], ln["s"]
    for i, g in enumerate(out.get("signals") or []):     # 「기술 신호」도 화면 글 — 다듬고 센다
        d[f"sig{i}.title"], d[f"sig{i}.gist"] = g["title"], g["gist"]
    return {k: v for k, v in d.items() if v}


def call_polish(text: str) -> tuple[str | None, dict, str]:
    return call_ask(text, feature="한숨에_다듬기")


def no_api(text: str) -> tuple[None, dict, str]:
    """바깥 AI를 부르지 않는 ask 자리(로컬만으로 만들 때)."""
    return None, {}, "로컬 지정"


def call_polish_local(text: str) -> tuple[str | None, dict, str]:
    ans, why = call_local(text)
    return ans, {}, why


def _flagged(texts: dict[str, str]) -> dict[str, str]:
    """공용 문체 검사에 걸린 글만 {키: 걸린 규칙 이름들}. 공용 모듈이 없으면 빈 값."""
    try:
        sys.path.insert(0, r"C:\CodexProjects\_shared\글다듬기")
        import 다듬기
        return {k: ", ".join(r for r, _ in 다듬기.check(t)) for k, t in texts.items() if 다듬기.check(t)}
    except Exception:
        return {}


def apply_polish(out: dict, polish, titles: list[str]) -> tuple[int, dict, str]:
    """초안 글을 Sonnet으로 다듬는다. 키 모양이 같고 VAGUE·베낀 줄이 아니며 숫자·단위가 그대로인 값만 받는다. 뒤에도 문체 검사에 걸린 글만 한 번 더. (바꾼 수, 비용, 실패 까닭)"""
    src, total, usd, why, hint, moved = _texts(out), 0, None, "", "", 0
    for rnd in range(2):
        if not src:
            break
        ans, cost, why = polish(POLISH_RULES + hint + json.dumps(src, ensure_ascii=False, indent=0))
        if cost and cost.get("usd") is not None:
            usd = (usd or 0) + cost["usd"]
        v = parse_json(ans or "")
        if not v:
            why = why or "다듬기 답을 못 읽음"
            break
        new = {k: re.sub(r"\s+", " ", str(v[k])).strip() for k in src if isinstance(v.get(k), str)}
        ok = {k: x for k, x in new.items() if x and x != src[k] and len(x) <= len(src[k]) * 1.4 + 10
              and not vague(x) and not copied(x, titles) and "독자" not in x}
        same = {k: x for k, x in ok.items() if numbers(x) == numbers(src[k])}
        moved, ok = moved + len(ok) - len(same), same
        for k, x in ok.items():
            if k == "one_line":
                out["one_line"] = x
            elif k.startswith("sig"):
                i, f = k[3:].split(".")
                out["signals"][int(i)][f] = x
            elif k.startswith("top"):
                i, f = k[3:].split(".")
                out["top3"][int(i)][f] = x
            else:
                i, j, f = k[1:].split(".")
                out["sections"][int(i)]["lines"][int(j)][f] = x
        total += len(ok)
        bad = _flagged(_texts(out))
        src = {k: t for k, t in _texts(out).items() if k in bad}
        hint = "아래 글은 다듬은 뒤에도 문체 검사에 걸렸다. 걸린 규칙: " + "; ".join(f"{k}={r}" for k, r in bad.items()) + ". 그 점을 고쳐 다시 써라.\n"
        why = ""
    _blank_flagged(out)
    if moved:
        why = " / ".join(x for x in (why, f"숫자가 달라져 {moved}곳은 다듬기 전 글") if x)
    return total, ({"usd": usd} if usd is not None else {}), why


def _blank_flagged(out: dict) -> None:
    """두 번 다듬어도 문체 검사에 걸린 덧붙임 글(펼친 요약·신호 풀이)은 비운다. 긴 문장·토막 문장은 읽히므로 남긴다."""
    bad = {k for k, r in _flagged(_texts(out)).items() if set(r.split(", ")) - {"긴 문장", "토막 문장 연속"}}
    for i, s in enumerate(out.get("sections") or []):
        for j, ln in enumerate(s["lines"]):
            if f"s{i}.{j}.s" in bad:
                ln["s"] = ""
    for i, g in enumerate(out.get("signals") or []):
        if f"sig{i}.gist" in bad:
            g["gist"] = ""


def awkward_count(out: dict) -> int | None:
    """저장할 글 중 공용 문체 검사(_shared 글다듬기 check)에 걸린 글 수. 공용 모듈이 없거나 깨지면 None(잴 수 없음)."""
    try:
        sys.path.insert(0, r"C:\CodexProjects\_shared\글다듬기")
        import 다듬기
        return sum(1 for t in _texts(out).values() if 다듬기.check(t))
    except Exception:
        return None


def _bigrams(s: str) -> set[str]:
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


# shortcut: 낱말 앞 두 글자 비교라 같은 뜻 다른 말은 「새 낱말」로 보고 남긴다. 남는 되풀이가 거슬리면 형태소 분석.
_JOSA = re.compile(r"(?:(?<=..)|(?<=\d))(에서|으로|을|를|이|가|은|는|에|의|와|과|도|로)$")
_SAY = re.compile(r"(발표|공개|밝|전했|말했|시작)")   # 알림 꼴 서술어는 새 사실로 치지 않는다


def _adds_word(first: str, title: str) -> bool:
    t = re.sub(r"[^가-힣A-Za-z0-9]", "", title)
    return any(_JOSA.sub("", w)[:2] not in t and not _SAY.match(w) for w in re.findall(r"[가-힣A-Za-z0-9]+", first))


def trim_repeat(out: dict) -> int:
    """요약 첫 문장이 제목을 되풀이하기만 하면 뺀다(제목에 없는 낱말·숫자가 있으면 둔다). 뺀 줄 수."""
    n = 0
    for sec in out.get("sections") or []:
        for ln in sec["lines"]:
            first, *rest = re.split(r"(?<=다\.)\s+", ln["s"], maxsplit=1)
            t, f = _bigrams(ln["t"]), _bigrams(first)
            if (f and len(t & f) >= 0.6 * len(t) and len(t & f) >= 0.5 * len(f)
                    and set(re.findall(r"\d+", first)) <= set(re.findall(r"\d+", ln["t"]))
                    and not _adds_word(first, ln["t"])):
                ln["s"], n = "".join(rest), n + 1
    return n


def titles_only(refs: dict[int, dict]) -> dict:
    """AI 없이: 탭마다 최신 제목 3개(제목 그대로, 링크와 함께)."""
    sections = []
    for tab in config.TAB_KEYS:
        ns = [n for n, r in refs.items() if r["tab"] == tab][:3]
        if ns:
            sections.append({"tab": tab, "name": TAB_NAME[tab], "why": "",
                             "lines": [{"t": refs[n]["title"], "s": "", "links": [link(n, refs)]} for n in ns]})
    return {"one_line": "", "sections": sections}


def make(kind: str, now: datetime | None = None, data: Path | None = None, events: Path | None = None,
         ask=call_ask, local=call_local, polish=None, sub: str = "briefs") -> dict:
    """sub = 판을 둘 폴더. "briefs" 가 화면·한톨에가 읽는 진짜 판, 다른 이름은 그림자(숫자만 쌓고 어디에도 안 보임)."""
    now = now or datetime.now(timezone.utc)
    data = data or config.DATA
    refs, lines = collect_input(kind, now, data, events)
    notes: list[str] = []
    result, made_by, cost, pv = None, "제목만", {}, ("", [])
    if refs:
        pv = prev_top(kind, now, data)
        past = past_signals(now, data) if kind == "morning" else []
        text = prompt(kind, lines, now, pv[1], past)
        ans, cost, why = ask(text)
        if ans and (v := parse_json(ans)):
            result, made_by = v, cost.get("writer") or "구독"
        else:
            notes.append(why or "답을 못 읽음")
            v, why = local_by_tab(kind, lines, now, pv[1], local, past)
            if v:
                result, made_by = v, "로컬 " + config.LOCAL_MODEL
            if why:
                notes.append(why)
    try:
        out, dropped = clean(result, refs, kind, pv, said_before(kind, now, data)) if result else (titles_only(refs), 0)
    except (TypeError, AttributeError, ValueError, KeyError) as e:      # 답이 JSON 이지만 꼴이 틀림(칸이 숫자 등)
        notes.append(f"답 꼴이 틀림: {type(e).__name__}")
        result, made_by, out, dropped = None, "제목만", titles_only(refs), 0
    if result and not out["sections"]:                 # 모델 답이 검사를 하나도 못 넘으면 제목만
        notes.append("모든 줄이 검사에서 빠짐")
        out, made_by = titles_only(refs), "제목만"
    if polish and made_by != "제목만" and kind != "weekly":     # 하루 3번 판만, 초안 뒤 다듬기 한 번
        n, c2, why = apply_polish(out, polish, [r["title"] for r in refs.values()])
        if c2.get("usd") is not None:
            cost = {**cost, "usd": round((cost.get("usd") or 0) + c2["usd"], 6)}
        notes.append(f"다듬기 {n}곳" + (f" ({why})" if why else ""))
    if n := trim_repeat(out):
        notes.append(f"제목 되풀이 {n}곳 뺌")
    day = now.astimezone(KST).date().isoformat()
    b = {"kind": kind, "name": SPEC[kind][3], "day": day, "made_at": iso(now), "made_by": made_by,
         "usd": cost.get("usd"), "items_in": len(refs), "dropped": dropped, "awkward": awkward_count(out),
         "notes": notes, **out}
    d = data / sub
    if made_by == "제목만":
        try:    # 요약이 든 판(이른 손 실행분)을 다시 만들다 실패하면 그대로 둔다
            if json.loads((d / f"{day}-{kind}.json").read_text(encoding="utf-8")).get("made_by") != "제목만":
                return b
        except (OSError, ValueError):
            pass
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{day}-{kind}.tmp"
    tmp.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / f"{day}-{kind}.json")
    if kind == "morning" and b.get("signals") and sub == "briefs":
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


def find(q: str, days: int = 8, limit: int = 30, data: Path | None = None) -> list[dict]:
    """지난 days일 판의 줄(제목·요약)에서 낱말 q가 든 것. 새 판이 먼저."""
    q = q.strip().lower()[:30]
    d = (data or config.DATA) / "briefs"
    out: list[dict] = []
    if not q or not d.exists():
        return out
    for f in sorted(d.glob("*.json"), reverse=True)[:days * 3]:
        try:
            b = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sec in b.get("sections") or []:
            for l in sec.get("lines") or []:
                if q in f"{l.get('t', '')} {l.get('s', '')}".lower():
                    out.append({"day": b.get("day"), "kind": b.get("kind"), "t": l.get("t", ""), "s": l.get("s", ""), "links": l.get("links") or []})
    return out[:limit]


def has(day: str, kind: str, since: datetime, until: datetime, data: Path | None = None) -> bool:
    """since 뒤에 만든 판이 있나. 그보다 먼저 손으로 만든 판은 밤사이 소식이 빠져 있어 없는 것으로 친다. made_at 이 until(지금)보다 뒤인 판(시각을 지어내 만든 것)도 마찬가지."""
    f = (data or config.DATA) / "briefs" / f"{day}-{kind}.json"
    try:
        return since <= datetime.fromisoformat(json.loads(f.read_text(encoding="utf-8"))["made_at"]) <= until
    except (OSError, ValueError, KeyError, TypeError):
        return f.exists()


def due(now: datetime, data: Path | None = None) -> list[str]:
    """지금 만들어야 할 판(LEAD_MIN분 전부터, 3시간 늦게까지, 아직 없는 것)."""
    k = now.astimezone(KST)
    out = []
    for kind, wd, h, m in config.SLOTS:
        if wd is not None and k.weekday() != wd:
            continue
        at = k.replace(hour=h, minute=m, second=0, microsecond=0)
        if at - timedelta(minutes=config.LEAD_MIN) <= k <= at + timedelta(hours=config.LATE_OK_H) \
                and not has(k.date().isoformat(), kind, at - timedelta(minutes=config.LEAD_MIN), now, data):
            out.append(kind)
    return out


def redo_due(now: datetime, data: Path | None = None) -> list[str]:
    """오늘 판이 「제목만」으로 남았고 10분이 지났으면 다시 만들 판(늦게 켜진 날 요약 채우기). 시간 창은 due와 같다."""
    k = now.astimezone(KST)
    out = []
    for kind, wd, h, m in config.SLOTS:
        at = k.replace(hour=h, minute=m, second=0, microsecond=0)
        if (wd is not None and k.weekday() != wd) or not at - timedelta(minutes=config.LEAD_MIN) <= k <= at + timedelta(hours=config.LATE_OK_H):
            continue
        try:
            b = json.loads((( data or config.DATA) / "briefs" / f"{k.date().isoformat()}-{kind}.json").read_text(encoding="utf-8"))
            if b.get("made_by") == "제목만" and now - datetime.fromisoformat(b["made_at"]) >= timedelta(minutes=10):      # 06:30 판이 실패해도 07:00 전에 두 번 더
                out.append(kind)
        except (OSError, ValueError, KeyError):
            pass
    return out


# ── 영어 제목 → 짧은 우리말 제목(화면 목록용). 원 제목은 그대로 두고 따로 적어 둔다 ─────────
def english(t: str) -> bool:
    return not re.search("[가-힣]", t or "") and bool(re.search("[A-Za-z]{3}", t or ""))


def ko_titles(data: Path | None = None) -> dict[str, str]:
    try:
        v = json.loads(((data or config.DATA) / "ko_titles.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


TR_CHUNK = 10      # 이 PC 모델에 한 번에 보내는 제목 수


def translate(data: Path | None = None, events: Path | None = None, now: datetime | None = None,
              ask=None, local=call_local, limit: int = 40) -> tuple[int, str]:
    """최근 72시간 영어 제목 중 아직 안 옮긴 것을 한 번에 최대 limit개. (옮긴 수, 실패 까닭).
    Haiku 가 먼저, 답이 없으면 이 PC 모델이 TR_CHUNK개씩. 12-23 에 같은 제목 96개로 견줌: 뜻이 틀린 것 이 PC 19 · Haiku 8 이라 차례를 바꾸지 않았다.
    data 폴더에 titles_local_only 파일을 두면 바깥 AI 를 부르지 않는다(바깥 AI 없이 도는 시험용, 지우면 원래대로)."""
    data = data or config.DATA
    ask = ask or (lambda t: call_ask(t, feature="한숨에_제목", model="light"))
    have = ko_titles(data)
    todo: dict[str, str] = {}
    for tab in config.TAB_KEYS:
        for r in tab_items(tab, hours=72, limit=60, now=now, data=data, events=events):
            if english(r["title"]) and r["id"] not in have:
                todo.setdefault(r["id"], r["title"])
    todo = dict(list(todo.items())[:limit])
    if not todo:
        return 0, ""
    ids, done, why = list(todo), {}, ""

    def take(part: list[str], ans: str | None) -> None:
        v = parse_json(ans or "") or {}
        for i, k in enumerate(part):
            ko = re.sub(r"\s+", " ", str(v.get(str(i + 1)) or "")).strip()
            if re.search("[가-힣]", ko) and 2 <= len(ko) <= 80:
                done[k] = ko

    def order(part: list[str]) -> str:
        return ("다음 영어 기사 제목을 짧은 한국어 제목(40자 안팎)으로 옮겨라. 고유명사는 한국어 표기, 숫자·단위는 그대로. "
                "덧붙이거나 과장하지 마라. JSON 하나만 답하라: {\"1\": \"…\", \"2\": \"…\"}\n\n"
                + "\n".join(f"{i + 1}. {todo[k]}" for i, k in enumerate(part)))

    if not (data / "titles_local_only").exists():
        ans, _, why = ask(order(ids))
        take(ids, ans)
    left = [] if done else ids      # Haiku 가 몇 개만 놓쳤으면 다음 시간에 Haiku 가 다시
    by_haiku = len(done)
    for a in range(0, len(left), TR_CHUNK):
        part = left[a:a + TR_CHUNK]
        ans, why2 = local(order(part))
        take(part, ans)
        if not ans:             # 모델이 안 떠 있거나 너무 밀림 — 다음 시간에 다시
            why = " / ".join(x for x in (why, why2) if x)
            break
    by_local = len(done) - by_haiku
    if len(done) == len(ids):
        why = ""
    have.update(done)
    n = len(done)
    try:     # 못 옮긴 건수를 run_log에 남김(조용한 실패 방지)
        with (data.parent / "run_log.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": iso(now or datetime.now(timezone.utc)), "translate": {"todo": len(ids), "done": n, "local": by_local, "failed": len(ids) - n, "why": why}}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    if n:
        have = dict(list(have.items())[-3000:])
        f = data / "ko_titles.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(have, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    return n, why


# ── 「쉽게 풀어 줘」 ─────────────────────────────────────────────────────
_explain_lock = threading.Lock()
_explaining: Counter = Counter()     # 날짜마다 지금 묻는 중인 수(상한 셈에 넣는다)
EXPLAIN_DAILY_CAP = 20      # 하루에 새로 AI에 묻는 수(같은 글은 저장해 둔 풀이를 다시 보여 주니 세지 않음)


def explain(text: str, data: Path | None = None, ask=None, today: str | None = None) -> tuple[str | None, str]:
    """어려운 줄을 쉬운 말 3줄로. (풀이, 못 한 까닭). 한 번 푼 글은 저장해 두고 다시 묻지 않는다."""
    path = (data or config.DATA) / "explain.json"
    day = today or datetime.now(timezone(timedelta(hours=9))).date().isoformat()

    def load() -> dict:
        try:
            st = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = {}
        return st if st.get("day") == day else {"day": day, "n": 0, "done": {}}

    key = hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
    with _explain_lock:
        st = load()
        if key in st["done"]:
            return st["done"][key], ""
        if st["n"] + _explaining[day] >= EXPLAIN_DAILY_CAP:
            return None, "오늘 풀이는 여기까지예요. 내일 다시 눌러 주세요"
        _explaining[day] += 1
    q = ("아래 뉴스 글에서 어려운 말(경제·금융·기술 용어)을 모르는 사람도 알게 풀어 쓴다. "
         "딱 3줄, 한 줄에 한 문장, 일상에서 쓰는 쉬운 말로. 줄 앞에 기호·번호·별표를 붙이지 않는다. 글에 없는 사실은 보태지 않는다.\n\n" + text[:1200])
    out = ""
    try:
        ans, _cost, why = (ask or call_ask)(q, feature="한숨에_쉽게풀기", model="light", wait=60)
        lines = [re.sub(r"^[\s\-*•\d.)]+", "", x).replace("**", "").strip() for x in (ans or "").splitlines()]
        out = "\n".join([x for x in lines if x][:3])
    finally:
        with _explain_lock:
            _explaining[day] -= 1
            if out:
                st = load()                  # 묻는 동안 다른 풀이가 저장됐을 수 있다
                st["n"] += 1
                st["done"][key] = out
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
                    tmp.replace(path)
                except OSError:
                    pass
    return (out, "") if out else (None, "풀이를 만들지 못했어요. 잠시 뒤 다시 눌러 주세요")
