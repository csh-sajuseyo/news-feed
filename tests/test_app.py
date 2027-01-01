"""한숨에 앱 시험 — 네트워크·API 없음(가짜 피드·가짜 답). 시스템 파이썬(cryptography 있음)으로 돈다."""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import brief, config, gather, push
from news_feed.sources import RawItem

NOW = datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc)   # 12-15(화) 07:00 KST


class FakeFetcher:
    def __init__(self, bad=()):
        self.bad = set(bad)

    def rss(self, feed):
        if feed.name in self.bad:
            raise OSError("down")
        if feed.name == "과기정통부":            # 날짜 없는 피드
            return [RawItem(feed.name, "rss", f"보도 {i}", f"https://msit.example/{i}", None) for i in range(20)]
        return [RawItem(feed.name, "rss", f"{feed.name} 소식 {i} 새 모델 공개와 가격 인하 이야기", f"https://x.example/{feed.name}/{i}",
                        (NOW - timedelta(hours=i)).isoformat(timespec="seconds")) for i in range(3)] + [
                RawItem(feed.name, "rss", "아주 옛 글", "https://x.example/old", (NOW - timedelta(days=30)).isoformat())]


def write_events(p: Path):
    rows = [{"id": "e1", "source": "Hankyung", "group": "macro", "title": "서울 아파트 전세값 또 올라", "url": "https://h.example/1",
             "published_at": (NOW - timedelta(hours=1)).isoformat()},
            {"id": "e2", "source": "Upbit", "group": "exchange", "title": "리추얼(RITUAL) 입출금 일시 중단 안내", "url": "https://u.example/2",
             "published_at": (NOW - timedelta(hours=2)).isoformat()},
            {"id": "e3", "source": "Newsis World", "group": "macro", "title": "유럽 정상들 회의", "url": "https://n.example/3",
             "published_at": (NOW - timedelta(hours=3)).isoformat()}]
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    ev = tmp_path / "news_events.jsonl"
    write_events(ev)
    gather._events_cache["path"] = None
    st = gather.gather(FakeFetcher(bad={"OpenAI"}), data=tmp_path, now=NOW, sleep=lambda s: None)
    return tmp_path, ev, st


def test_gather_and_tabs(env):
    data, ev, st = env
    assert st["OpenAI"].startswith("error") and st["AI타임스"] == "ok:3"     # 한 곳 실패해도 나머지 계속
    assert st["과기정통부"] == f"ok:{gather.UNDATED_MAX}"                     # 날짜 없는 피드는 5건만
    rows = [json.loads(x) for x in (data / "items.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all("아주 옛 글" != r["title"] for r in rows)                      # 8일 넘은 것 버림
    assert all(set(r) == {"id", "tab", "source", "title", "url", "summary", "published_at", "collected_at"} for r in rows)
    again = gather.gather(FakeFetcher(), data=data, now=NOW, sleep=lambda s: None)
    assert again["AI타임스"] == "ok:0"                                       # 같은 것 두 번 안 넣음
    estate = gather.tab_items("estate", now=NOW, data=data, events=ev)
    assert any(r["id"] == "e1" for r in estate)                               # 경제 뉴스 중 부동산 낱말 → 🏠
    econ = gather.tab_items("econ", now=NOW, data=data, events=ev)
    assert {"e1", "e2"} <= {r["id"] for r in econ}                            # 경제·코인은 기존 수집기 기록(중복 괜찮음)
    world = gather.tab_items("world", now=NOW, data=data, events=ev)
    assert "e3" in {r["id"] for r in world} and any(r["source"] == "동아일보 국제" for r in world)


def good_answer(refs):
    ai = [n for n, r in refs.items() if r["tab"] == "ai"]
    es = [n for n, r in refs.items() if r["tab"] == "estate"]
    return json.dumps({
        "one_line": "AI 값 경쟁과 전셋값 오름이 겹친 하루다.",
        "sections": [
            {"tab": "ai", "lines": [{"t": "여러 회사가 새 모델을 내고 값을 내렸다.", "r": ai[:2]},
                                    {"t": refs[ai[0]]["title"], "r": [ai[0]]},             # 제목 베낌 → 버림
                                    {"t": "근거 없는 줄이다", "r": [9999]}],                # 근거 없음 → 버림
             "why": "우리가 쓰는 AI 도구 값이 내려갈 수 있다."},
            {"tab": "estate", "lines": [{"t": "서울 전셋값이 또 올랐다는 보도가 이어졌다.", "r": es[:1]}], "why": "이사 계획에 영향."},
            {"tab": "bogus", "lines": [{"t": "없는 탭", "r": [1]}]}],
        "signals": [{"title": "모델 값 인하가 이어진다", "gist": "값이 크게 내림", "ref": ai[0]},
                    {"title": "근거 없는 신호", "gist": "", "ref": 0}],
        "end": True}, ensure_ascii=False)


def test_brief_haiku_checks_and_signals(env, tmp_path):
    data, ev, _ = env
    seen = {}

    def ask(text):
        seen["prompt"] = text
        refs, _ = brief.collect_input("morning", NOW, data, ev)
        return "```json\n" + good_answer(refs) + "\n```", {"usd": 0.001}, ""

    inbox = tmp_path / "hantol" / "줍기"
    inbox.parent.mkdir()
    config_inbox, config.HANTOL_INBOX = config.HANTOL_INBOX, inbox
    try:
        b = brief.make("morning", now=NOW, data=data, events=ev, ask=ask, local=lambda t: pytest.fail("로컬로 가면 안 됨"))
    finally:
        config.HANTOL_INBOX = config_inbox
    assert "본문 없음" in seen["prompt"] and "아주 옛 글" not in seen["prompt"]
    assert b["made_by"] == "구독" and b["usd"] == 0.001 and b["dropped"] == 2
    assert [s["tab"] for s in b["sections"]] == ["ai", "estate"]
    assert all(link["url"].startswith("https://") for s in b["sections"] for ln in s["lines"] for link in ln["links"])
    assert all(len({k["source"] for k in ln["links"]}) == len(ln["links"]) for s in b["sections"] for ln in s["lines"])
    assert len(b["signals"]) == 1 and b["signals"][0]["title"] == "모델 값 인하가 이어진다"
    assert b["signals"][0]["headline"] != b["signals"][0]["title"]
    saved = json.loads((data / "briefs" / "2026-12-15-morning.json").read_text(encoding="utf-8"))
    assert saved["one_line"] == b["one_line"]
    sig = json.loads((inbox / "뉴스신호_2026-12-15.json").read_text(encoding="utf-8"))
    assert sig == json.loads((data / "tech_signals" / "2026-12-15.json").read_text(encoding="utf-8"))
    it = sig["items"][0]
    assert {"id", "at", "src", "to", "title", "url", "day", "gist"} <= set(it) and it["to"] == "💡 한톨에"


def test_brief_falls_back_local_then_titles(env):
    data, ev, _ = env
    b = brief.make("evening", now=NOW, data=data, events=ev, ask=lambda t: (None, {}, "ask 끝 코드 9: 상한 도달"),
                   local=lambda t: (None, "로컬 실패: URLError"))
    assert b["made_by"] == "제목만" and b["notes"] == ["ask 끝 코드 9: 상한 도달", "로컬 실패: URLError"]
    assert b["sections"] and all(len(s["lines"]) <= 3 for s in b["sections"])

    def local(text):
        refs, _ = brief.collect_input("evening", NOW, data, ev)
        return good_answer(refs), ""
    b = brief.make("evening", now=NOW, data=data, events=ev, ask=lambda t: (None, {}, "막힘"), local=local)
    assert b["made_by"].startswith("로컬") and "signals" not in b
    b = brief.make("evening", now=NOW, data=data, events=ev, ask=lambda t: ('{"sections": []}', {}, ""), local=local)
    assert b["made_by"] == "제목만" and "모든 줄이 검사에서 빠짐" in b["notes"]


def test_local_brief_goes_tab_by_tab_and_shadow_stays_hidden(env):
    """로컬 모델은 탭 하나씩 부르고 그 탭 칸만 받는다. 그림자 판(sub)은 진짜 판 폴더·한톨에 줍기를 건드리지 않는다."""
    data, ev, _ = env
    asked = []

    def local(text):
        asked.append(text.rsplit("이번에는 ", 1)[1].split(" ")[0])
        refs, _ = brief.collect_input("morning", NOW, data, ev)
        return good_answer(refs), ""            # 답은 늘 ai·estate 두 칸을 다 담는다
    b = brief.make("morning", now=NOW, data=data, events=ev, ask=brief.no_api, local=local, sub="briefs_local")
    assert len(asked) >= 2 and set(asked) <= set(config.TAB_KEYS)          # 탭마다 한 번
    assert [s["tab"] for s in b["sections"]] == ["ai", "estate"]            # 딴 탭 부름에서 온 같은 줄은 겹치지 않음
    assert [len(s["lines"]) for s in b["sections"]] == [1, 1]
    assert (data / "briefs_local" / "2026-12-15-morning.json").exists()
    assert not (data / "briefs" / "2026-12-15-morning.json").exists() and not (data / "tech_signals").exists()


def test_due_slots(tmp_path):
    kst = brief.KST
    at = lambda *a: datetime(*a, tzinfo=kst)
    assert brief.due(at(2026, 12, 15, 5, 59), tmp_path) == []
    assert brief.due(at(2026, 12, 15, 6, 0), tmp_path) == ["morning"]           # 60분 전부터(06:30 전에 보이게)
    assert brief.due(at(2026, 12, 15, 10, 1), tmp_path) == []                   # 3시간 넘게 늦으면 건너뜀
    assert brief.due(at(2026, 12, 14, 7, 0), tmp_path) == ["morning", "weekly"]  # 월요일
    assert brief.due(at(2026, 12, 15, 18, 40), tmp_path) == ["evening"]
    (tmp_path / "briefs").mkdir()
    (tmp_path / "briefs" / "2026-12-15-evening.json").write_text("{}", encoding="utf-8")
    assert brief.due(at(2026, 12, 15, 18, 40), tmp_path) == []                  # 이미 있으면 안 만듦


def test_early_made_brief_is_remade(tmp_path, monkeypatch):
    now = datetime(2026, 12, 30, 6, 0, tzinfo=brief.KST)
    (tmp_path / "briefs").mkdir()
    f = tmp_path / "briefs" / "2026-12-30-morning.json"
    f.write_text(json.dumps({"made_by": "GPT", "made_at": "2026-12-29T18:13:13+00:00"}), encoding="utf-8")   # 03:13 에 손으로 만든 판
    assert brief.due(now, tmp_path) == ["morning"]
    monkeypatch.setattr(brief, "collect_input", lambda *a, **k: ({}, []))
    old = f.read_text(encoding="utf-8")
    assert brief.make("morning", now, data=tmp_path)["made_by"] == "제목만" and f.read_text(encoding="utf-8") == old   # 실패해도 요약 판은 남음
    f.write_text(json.dumps({"made_by": "GPT", "made_at": "2026-12-29T21:00:02+00:00"}), encoding="utf-8")
    assert brief.due(now + timedelta(minutes=1), tmp_path) == []
    f.write_text(json.dumps({"made_by": "GPT", "made_at": "2026-12-30T00:00:00+00:00"}), encoding="utf-8")   # 새벽에 09:00 시각을 지어내 만든 판
    assert brief.due(now, tmp_path) == ["morning"]


def test_redo_due_title_only(tmp_path):
    kst = brief.KST
    now = datetime(2026, 12, 15, 8, 0, tzinfo=kst)
    (tmp_path / "briefs").mkdir()
    f = tmp_path / "briefs" / "2026-12-15-morning.json"
    mk = lambda by, mins: f.write_text(json.dumps({"made_by": by, "made_at": (now - timedelta(minutes=mins)).isoformat()}), encoding="utf-8")
    mk("제목만", 40); assert brief.redo_due(now, tmp_path) == ["morning"]
    mk("제목만", 9); assert brief.redo_due(now, tmp_path) == []         # 10분 안이면 기다림
    mk("haiku", 40); assert brief.redo_due(now, tmp_path) == []         # 요약이 있으면 건드리지 않음
    mk("제목만", 40); assert brief.redo_due(now.replace(hour=11), tmp_path) == []   # 창이 지나면 안 함


BORING = [   # 12-12 실제로 나온 뻔한 말·번역투 — 이런 줄은 화면에 나오면 안 된다
    "AI 기술의 급격한 발전과 글로벌 경제·정치적 긴장 속에서 자산과 보안의 중요성이 커지는 시점이다.",
    "가상화폐는 AI의 선호 통화가 될 전망이며 디지털 유로의 암호화폐 유연성도 논의된다.",
    "트럼프와 젠슨 황의 친분으로 엔비디아 칩의 중국 밀수 조사 지연 가능성이 제기된다.",
    "AI 기술이 산업 전반과 국가 보안 정책의 핵심 변수로 자리 잡고 있다.",
    "글로벌 무역 정책과 금리 변동은 개인의 가처분 소득과 투자 수익에 직결된다.",
    "교육청에서 교원 업무 경감 방안이 강조된다.",
]


def test_vague_lines_dropped(env):
    data, ev, _ = env
    refs, _ = brief.collect_input("morning", NOW, data, ev)
    ai = [n for n, r in refs.items() if r["tab"] == "ai"]
    assert all(brief.vague(t) for t in BORING)
    assert not brief.vague("오픈AI가 11일 GPT-6.3을 냈고 값은 절반이다.")
    v = {"one_line": BORING[0], "sections": [{"tab": "ai", "why": BORING[4], "lines":
         [{"t": t, "r": ai[:1]} for t in BORING] + [{"t": "오픈AI가 11일 새 모델을 냈고 값은 절반이다.", "s": BORING[3], "r": ai[:1]},
                                                    {"t": "구글이 12일 무료 요금제를 늘렸다.", "s": "구글이 무료 사용량을 두 배로 늘렸다. 학생 요금제도 냈다.", "r": ai[:1]}]}]}
    out, dropped = brief.clean(v, refs, "evening")
    ls = out["sections"][0]["lines"]
    assert dropped == len(BORING) and out["one_line"] == "" and out["sections"][0]["why"] == ""
    assert [ln["s"] for ln in ls] == ["", "구글이 무료 사용량을 두 배로 늘렸다. 학생 요금제도 냈다."]   # 뻔한 요약은 비움
    assert all(w in brief.prompt("morning", ["[1] (ai) x — y"], NOW) for w in brief.VAGUE)    # 지시문에도 금지 목록
    # 12-13 아침 Haiku 판에서 실제로 나온 흐린 「왜 중요」·신호 설명(Opus 검토)
    assert brief.vague("코인 가격 반등과 플랫폼 리스크가 동시에 보이니 투자 금액과 보관 방식을 점검할 만하다.")
    assert brief.vague("AI 모델 공개와 접근을 국가 단위로 통제하려는 움직임이 제도화되는 첫 신호다.")
    assert not brief.vague("비트코인이 4만8000달러 부근까지 반등해 아홉 주 하락세를 끊을 기세다")   # 숫자 든 좋은 줄은 남긴다
    sig = brief.clean({"sections": [], "signals": [{"title": "미국 AI 다운로드 실명제 법안 발의", "ref": ai[0],
                                                    "gist": "능력이 예상을 넘으면 흐름이 번질 때 맞는 방향이다."}]}, refs, "morning")[0]["signals"]
    assert sig[0]["gist"] == ""
    # 12-16 성현님 「흐름이 맞다 어색한 번역」: 실제 12-16 아침 판 신호 설명. 공용 금지 목록(번역투)으로 비우고, 지시문도 틀말을 주지 않는다
    sig = brief.clean({"sections": [], "signals": [{"title": "미국 AI 다운로드 실명제 법안 발의", "ref": ai[0],
                                                    "gist": "G20 도럴 선언처럼 국가 간 AI 규제 공조 문구가 늘면 흐름이 맞다."}]}, refs, "morning")[0]["signals"]
    assert sig[0]["gist"] == ""
    assert "흐름이 맞다」로" not in brief.prompt("morning", ["[1] (ai) x — y"], NOW)


def test_summary_copy_dropped(env):
    data, ev, _ = env
    refs, _ = brief.collect_input("evening", NOW, data, ev)
    n = next(iter(refs))
    refs[n]["summary"] = "정부는 내년부터 공무원 수당을 월 5만 원씩 올리기로 했다고 밝혔다"
    v = {"sections": [{"tab": refs[n]["tab"], "lines": [{"t": "정부가 공무원 수당을 올린다.", "s": "정부는 내년부터 공무원 수당을 월 5만 원씩 올리기로 했다.", "r": [n]}]}]}
    out, _ = brief.clean(v, refs, "evening")
    assert out["sections"][0]["lines"][0]["s"] == ""                       # 설명 문장 베낀 요약은 버림


def test_translate_english_titles(tmp_path):
    ev = tmp_path / "news_events.jsonl"
    rows = [{"id": "c1", "source": "CoinDesk", "title": "Bitcoin rebounds toward $48,000", "url": "https://c.example/1",
             "published_at": (NOW - timedelta(hours=1)).isoformat()},
            {"id": "c2", "source": "Cointelegraph", "title": "Coinbase chief says crypto will win", "url": "https://c.example/2",
             "published_at": (NOW - timedelta(hours=2)).isoformat()},
            {"id": "k1", "source": "Hankyung", "title": "비트코인 반등", "url": "https://h.example/1",
             "published_at": (NOW - timedelta(hours=1)).isoformat()}]
    ev.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    gather._events_cache["path"] = None
    sent = []

    def ask(text):
        sent.append(text)
        return '{"1": "비트코인 4만 8천 달러 향해 반등", "2": "Coinbase CEO says"}', {}, ""   # 2번은 영어로 옴 → 안 받음
    n, why = brief.translate(tmp_path, ev, NOW, ask=ask, local=lambda t: pytest.fail("로컬 안 감"))
    assert (n, why) == (1, "") and "비트코인 반등" not in sent[0]
    assert brief.ko_titles(tmp_path) == {"c1": "비트코인 4만 8천 달러 향해 반등"}
    again = []
    n, why = brief.translate(tmp_path, ev, NOW, ask=lambda t: (again.append(t), (None, {}, "상한"))[1], local=lambda t: (None, "로컬 실패"))
    assert n == 0 and "상한" in why and "로컬 실패" in why
    assert "Coinbase" in again[0] and "Bitcoin" not in again[0]            # 이미 옮긴 c1은 다시 안 보냄
    assert brief.ko_titles(tmp_path) == {"c1": "비트코인 4만 8천 달러 향해 반등"}
    (tmp_path / "titles_local_only").write_text("", encoding="utf-8")
    n, why = brief.translate(tmp_path, ev, NOW, ask=lambda t: pytest.fail("바깥 AI 안 감"), local=lambda t: ('{"1": "코인베이스 대표, 크립토가 이긴다"}', ""))
    assert (n, why) == (1, "") and len(brief.ko_titles(tmp_path)) == 2


def test_copy_check():
    assert brief.copied("오늘 OpenAI가 Introducing GPT-6.3 Astra model 를 냈다", ["Introducing GPT-6.3 Astra model to everyone"])
    assert not brief.copied("오픈AI가 새 모델을 냈다", ["Introducing GPT-6.3 Astra model to everyone"])


def test_push_encrypt_roundtrip_and_once_a_day(tmp_path):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ua = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": push.b64u(ua_pub), "auth": push.b64u(auth)}}
    assert push.push_ok(sub) and not push.push_ok({**sub, "endpoint": "https://evil.example/x"})
    sent = []

    class R:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(req, timeout):
        sent.append(req)
        return R()

    b = {"day": "2026-12-15", "one_line": "오늘 한 줄", "sections": [{"name": "🤖 AI·기술"}]}
    now = datetime(2026, 12, 15, 7, 1)
    assert push.morning_push(b, now, data=tmp_path, keydir=tmp_path / "k", opener=opener) == "구독 없음"
    assert push.subscribe(sub, True, data=tmp_path) == (True, "켬")
    assert push.morning_push(b, datetime(2026, 12, 15, 6, 59), data=tmp_path, opener=opener) == "시간 밖"
    assert push.morning_push({**b, "day": "2026-12-14"}, now, data=tmp_path, opener=opener) == "브리핑 없음"
    assert push.morning_push(b, now, data=tmp_path, keydir=tmp_path / "k", opener=opener) == "보냄 1"
    assert push.morning_push(b, now, data=tmp_path, keydir=tmp_path / "k", opener=opener) == "이미 보냄"
    body = sent[0].data                                   # 받는 쪽 열쇠로 풀어 본다
    salt, idlen = body[:16], body[20]
    asp, ct = body[21:21 + idlen], body[21 + idlen:]
    shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), asp))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua_pub + asp).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    msg = json.loads(AESGCM(cek).decrypt(nonce, ct, None)[:-1])
    assert config.APP_NAME in msg["title"] and msg["body"].startswith("오늘 한 줄")
    assert sent[0].headers["Authorization"].startswith("vapid t=")
    assert push.subscribe(sub, False, data=tmp_path) == (True, "끔")


def test_server_routes(tmp_path, monkeypatch):
    from app import server
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "KEYS", tmp_path / "keys")
    srv = server.Server(("127.0.0.1", 0), server.H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        get = lambda p: urllib.request.urlopen(base + p, timeout=5)
        with get("/health") as r:
            assert json.loads(r.read())["app"] == server.APP
        with get("/manifest.webmanifest") as r:
            assert json.loads(r.read())["name"] == config.APP_NAME
        with get("/") as r:
            page = r.read().decode()                                       # 12-21 한톨에 앱으로 옮김: 안내만
            assert "Content-Security-Policy" in r.headers and "한톨에 앱으로 옮겼어요" in page and "?tab=news" in page
        with get("/sw.js") as r:
            assert b"unregister" in r.read()                               # 폰에 담아 둔 옛 화면을 걷음
        with get("/api/meta") as r:
            assert json.loads(r.read())["ver"] == config.VER
        with get("/api/tab?t=ai") as r:
            d = json.loads(r.read())
            assert "items" in d and all("ko" in x for x in d["items"])
        with pytest.raises(urllib.error.HTTPError):
            get("/api/tab?t=../x")
        with pytest.raises(urllib.error.HTTPError):
            get("/../app/keys/vapid.pem")
        bad = urllib.request.Request(base + "/api/awkward", b'{"text": " "}', {"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:   # 빈 글은 공용 모음에 적지 않는다
            urllib.request.urlopen(bad, timeout=5)
        assert e.value.code == 400
        req = urllib.request.Request(base + "/api/subscribe", b'{"subscription": {}}', {"Content-Type": "application/json",
                                     "Origin": "https://evil.example"})
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(req, timeout=5)
    finally:
        srv.shutdown()
        srv.server_close()


def test_rejected_post_is_read_before_answer():
    """거절하는 요청도 본문을 읽고 답한다: 안 읽고 닫으면 윈도우에서 가끔 연결이 끊겨 400 이 안 닿았다(12-23, 53번에 2번)."""
    import io
    from app import server
    for head in ({"Content-Type": "application/json", "Origin": "https://evil.example"}, {"Content-Type": "text/plain"}):
        h = server.H.__new__(server.H)
        h.headers, h.rfile = {"Host": "127.0.0.1", "Content-Length": "2", **head}, io.BytesIO(b"{}")
        assert h.body() is None and h.rfile.read() == b""


def test_unfinished_post_lets_go(tmp_path, monkeypatch):
    """본문을 보내다 만 연결이 서버 실을 붙잡지 않는다."""
    import socket
    from app import server
    assert server.H.timeout
    monkeypatch.setattr(server.H, "timeout", 0.3)
    srv = server.Server(("127.0.0.1", 0), server.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with socket.create_connection(srv.server_address, timeout=5) as c:
            c.sendall(b"POST /api/subscribe HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: 50\r\n\r\n{")
            assert c.recv(100) == b""
    finally:
        srv.shutdown()
        srv.server_close()


def test_versions_match():
    web = config.WEB
    assert f"const VER = '{config.VER}'" in (web / "app.js").read_text(encoding="utf-8")
    assert f"hansume-{config.VER}'" in (web / "sw.js").read_text(encoding="utf-8")


def test_top3_checked(env):
    """세 가지 핵심 소식(v3): 근거 없는 항목·뻔한 본문은 버리고 버린 수에 더한다. 지시문에 top3 꼴이 있다."""
    data, ev, _ = env
    refs, _ = brief.collect_input("morning", NOW, data, ev)
    n = next(iter(refs))
    v = {"sections": [], "top3": [
        {"title": "오픈AI 새 모델 출시", "body": "값이 절반이라 업무용 AI 도구 비용이 준다.", "r": [n]},
        {"title": "근거 없는 항목", "body": "번호가 없다.", "r": []},
        {"title": "흐린 항목", "body": BORING[0], "r": [n]}, "꼴이 틀림"]}
    out, dropped = brief.clean(v, refs, "evening")
    assert [t["title"] for t in out["top3"]] == ["오픈AI 새 모델 출시"] and out["top3"][0]["links"][0]["url"]
    assert dropped == 3
    assert '"top3"' in brief.prompt("evening", ["[1] (ai) x — y"], NOW)


def test_style_from_shared_json(env, tmp_path, monkeypatch):
    data, ev, _ = env
    refs, _ = brief.collect_input("evening", NOW, data, ev)
    n = next(iter(refs))
    shared = tmp_path / "ban.json"
    ban = {"뻔한말": ["행보가 주목"], "금지": [{"말": "~할 필요가 있다", "정규식": r"필요가\s*있"}]}
    shared.write_text(json.dumps(ban, ensure_ascii=False), encoding="utf-8")
    words, bans = brief.load_style(shared)
    assert "행보가 주목" in words and "첫 신호다" in words                    # 공용 + 공용에 아직 없는 우리 말
    assert brief.load_style(tmp_path / "없음.json") == (brief.VAGUE, [])          # 파일 없으면 지금 목록
    assert "첫 신호다" in brief.VAGUE and all(w in brief.VAGUE for w in brief.load_style()[0])   # 실제 공용 파일도 읽힘
    monkeypatch.setattr(brief, "VAGUE", words)
    monkeypatch.setattr(brief, "BANNED", bans)
    assert "~할 필요가 있다" in brief.prompt("evening", ["[1] (ai) x — y"], NOW)   # 지시문 top3 줄에 직역 투 목록
    top = [{"title": "한은 기준금리 동결", "body": "한국은행이 13일 금리를 연 2.5%로 묶었다. 대출자는 이자 부담이 그대로다.", "r": [n]},
           {"title": "정부 행보가 주목", "body": "정부가 13일 대책을 냈다.", "r": [n]},
           {"title": "가계부채 점검", "body": "금융위가 13일 대출 규제를 손볼 필요가 있다고 했다.", "r": [n]}]
    out, dropped = brief.clean({"sections": [], "top3": top}, refs, "evening")
    assert [t["title"] for t in out["top3"]] == ["한은 기준금리 동결"] and dropped == 2


def test_same_event_grouped_and_one_source_capped(tmp_path):
    def put(rows):
        (tmp_path / "items.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    t = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="seconds")
    ev = tmp_path / "none.jsonl"
    gather._events_cache["path"] = None
    put([{"id": "a", "tab": "world", "source": "SBS 국제", "title": "[속보] 트럼프, G20서 시진핑과 15일 만찬…별도 발표 없을 듯", "url": "https://a", "published_at": t(1)},
         {"id": "b", "tab": "world", "source": "동아일보 국제", "title": "트럼프, G20서 시진핑과 '또' 회담…별도 발표 없을 듯", "url": "https://b", "published_at": t(2)},
         {"id": "c", "tab": "world", "source": "SBS 국제", "title": "트럼프 G20서 시진핑과 만찬, 발표는 없을 듯", "url": "https://c", "published_at": t(3)},
         {"id": "d", "tab": "world", "source": "동아일보 국제", "title": "세르비아 폭약 공장 폭발 1300여명 부상", "url": "https://d", "published_at": t(4)},
         {"id": "e", "tab": "world", "source": "Bitcoin", "title": "Bitcoin rebounds toward $48,000 as it closes", "url": "https://e", "published_at": t(5)},
         {"id": "f", "tab": "world", "source": "Bitcoin2", "title": "Bitcoin eyes $45K as oil tumbles, tech stocks", "url": "https://f", "published_at": t(6)}])
    rows = gather.tab_items("world", now=NOW, data=tmp_path, events=ev)
    assert [r["id"] for r in rows] == ["a", "d", "e", "f"]                 # 같은 사건 하나로, 영어 낱말 하나 겹침은 안 묶음
    assert rows[0]["others"] == [{"source": "동아일보 국제", "title": "트럼프, G20서 시진핑과 '또' 회담…별도 발표 없을 듯", "url": "https://b"}]
    put([{"id": f"n{i}", "tab": "econ", "source": "Newsis", "title": "".join(chr(0xAC00 + i * 50 + k) for k in range(6)), "url": f"https://n/{i}", "published_at": t(i * 0.1)} for i in range(20)]
        + [{"id": f"m{i}", "tab": "econ", "source": f"M{i % 3}", "title": "".join(chr(0xB000 + i * 50 + k) for k in range(6)), "url": f"https://m/{i}", "published_at": t(3 + i)} for i in range(6)])
    rows = gather.tab_items("econ", now=NOW, data=tmp_path, events=ev, limit=10)
    assert sum(r["source"] == "Newsis" for r in rows) == 4 and len(rows) == 10    # 한 출처는 30%까지, 빈자리는 넘친 줄로 채움
    assert [r["published_at"] for r in rows] == sorted((r["published_at"] for r in rows), reverse=True)


def test_signals_are_polished_and_flagged_extras_blanked(monkeypatch):
    out = {"one_line": "", "top3": [], "sections": [{"lines": [{"t": "제목 줄이다", "s": "걸리는 요약"}]}],
           "signals": [{"title": "신호 제목", "gist": "원래 풀이"}]}
    monkeypatch.setattr(brief, "_flagged", lambda t: {k: "억지 연결" for k, v in t.items() if v == "걸리는 요약"})
    brief.apply_polish(out, lambda text: (json.dumps({"sig0.gist": "고친 풀이"}, ensure_ascii=False), {}, ""), [])
    assert out["signals"][0]["gist"] == "고친 풀이"
    assert out["sections"][0]["lines"][0] == {"t": "제목 줄이다", "s": ""}


def test_polish_replaces_only_safe_lines(env):
    data, ev, _ = env
    refs, _ = brief.collect_input("evening", NOW, data, ev)
    out = {"one_line": "공무원 독자에게 참고할 만한 1,028억 원 사업 소식이다", "sections": [], "top3": [{"title": "가나다라 사업", "body": "원래 글이다", "links": []}]}
    seen = []
    ans = json.dumps({"one_line": "A사가 1,028억 원어치 사업을 따냈다.", "top0.title": "A사 수주", "top0.body": "시사한다"}, ensure_ascii=False)
    n, _, why = brief.apply_polish(out, lambda t: (seen.append(t), (ans, {"usd": 0.01}, ""))[1], [])
    assert n == 2 and out["one_line"].startswith("A사가") and out["top3"][0]["title"] == "A사 수주"
    assert out["top3"][0]["body"] == "원래 글이다"          # 뻔한 말이 든 값은 안 받는다
    assert "독자" in seen[0] and brief.apply_polish(out, lambda t: (None, {}, "막힘"), [])[2] == "막힘"


def test_brief_records_awkward_count():
    from app import brief
    bad = {"one_line": "이는 시사하는 바가 크다.", "top3": [], "sections": []}
    assert brief.awkward_count(bad) >= 1
    assert brief.awkward_count({"top3": [], "sections": []}) == 0


def test_polish_retries_only_flagged_lines():
    out = {"one_line": "", "sections": [], "top3": [{"title": "가나다라 사업", "body": "이 정책은 시장에 달려 있다", "links": []}]}
    seen = []
    def polish(t):
        seen.append(t)
        return json.dumps({"top0.body": "시장이 좌우한다" if len(seen) > 1 else "이 정책은 시장 여건에 달려 있다고 볼 수 있다"}, ensure_ascii=False), {"usd": 0.01}, ""
    n, c, _ = brief.apply_polish(out, polish, [])
    if brief._flagged({"x": "이 정책은 시장에 달려 있다"}):    # 공용 검사가 있는 PC에서만 두 번째 판을 확인
        assert len(seen) == 2 and "top0.body=" in seen[1] and out["top3"][0]["body"] == "시장이 좌우한다" and c["usd"] == 0.02


def test_follow_only_valid_and_checked(env):
    data, ev, st = env
    refs, _ = brief.collect_input("evening", NOW, data, ev)
    n = next(iter(refs))
    def one(f):
        top = [{"title": "서울 전셋값 3주째 상승", "body": "구청이 집계한 전셋값이 올랐다.", "r": [n], "follow": f}]
        return brief.clean({"sections": [], "top3": top}, refs, "evening", ("12-14 저녁", ["서울 전셋값 오름"]))[0]["top3"][0]
    ok = one({"p": 1, "now": "이틀째 오르며 상승 폭이 0.1%p 커졌다"})
    assert ok["follow"] == {"when": "12-14 저녁", "was": "서울 전셋값 오름", "now": "이틀째 오르며 상승 폭이 0.1%p 커졌다"}
    for bad in ({"p": 2, "now": "이틀째 오르며 상승 폭이 커졌다"}, {"p": 1, "now": "짧음"}, {"p": "1", "now": "이틀째 오르며 상승 폭이 커졌다"}, "x"):
        assert "follow" not in one(bad)
    other = brief.clean({"sections": [], "top3": [{"title": "한은 금리 인상에 집값 하락 전망", "body": "한은이 분석했다.", "r": [n],
                                                 "follow": {"p": 1, "now": "정부 이전 계획이 확정돼 지방으로 옮긴다"}}]},
                        refs, "evening", ("12-23 저녁", ["정부, 2차 공공기관 지방이전 계획 발표"]))[0]["top3"][0]
    assert "follow" not in other          # 딴 사건에 붙인 뒷소식은 버린다(12-24 아침 판)
    assert "P1. 서울 전셋값 오름" in brief.prompt("evening", [], NOW, ["서울 전셋값 오름"])
    assert "지난 판 핵심" not in brief.prompt("evening", [], NOW)


def test_copied_sentence_only_dropped_and_repeat_follow(env):
    data, ev, _ = env
    refs, _ = brief.collect_input("evening", NOW, data, ev)
    n = next(iter(refs))
    refs[n]["summary"] = "국토교통부는 수도권 주택 공급을 늘리기 위한 후속 조치를 내놓았다."
    line = {"t": "수도권 주택 공급 대책이 나왔다", "s": "올해 안에 3만 가구를 더 짓는다. " + refs[n]["summary"], "r": [n]}
    top = [{"title": "서울 전셋값 3주째 상승", "body": "구청이 집계한 전셋값이 올랐다.", "r": [n], "follow": {"p": 1, "now": "이틀째 오르며 상승 폭이 0.1%p 커졌다"}}]
    v = {"sections": [{"tab": "ai", "lines": [line]}], "top3": top}
    prev = ("12-14 저녁", ["서울 전셋값 오름"])
    out = brief.clean(v, refs, "evening", prev, "코스피가 내렸다")[0]
    assert out["sections"][0]["lines"][0]["s"] == "올해 안에 3만 가구를 더 짓는다." and "follow" in out["top3"][0]
    assert "follow" not in brief.clean(v, refs, "evening", prev, "서울 전셋값이 이틀째 오르며 상승 폭이 0.1%p 커졌다")[0]["top3"][0]
    (data / "briefs").mkdir(parents=True, exist_ok=True)
    (data / "briefs" / "a.json").write_text(json.dumps({"kind": "morning", "day": "2026-01-01", "made_at": "2026-01-01T00:00:00", "sections": [{"lines": [{"t": "지난 줄"}]}], "top3": [{"body": "지난 본문"}]}), encoding="utf-8")
    assert brief.said_before("evening", NOW, data) == "지난 줄 지난 본문"


def test_find_in_recent_briefs(tmp_path):
    d = tmp_path / "briefs"
    d.mkdir()
    for day, t in (("2026-12-14", "환율 급등"), ("2026-12-15", "마포 집값")):
        (d / f"{day}-morning.json").write_text(json.dumps({"day": day, "kind": "morning", "sections": [{"lines": [{"t": t, "s": "", "links": []}]}]}), encoding="utf-8")
    assert [x["t"] for x in brief.find("환율", data=tmp_path)] == ["환율 급등"]
    assert brief.find(" ", data=tmp_path) == [] and brief.find("없는말", data=tmp_path) == []


def test_word_push_follow_mute_and_daily_cap(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    ua = ec.generate_private_key(ec.SECP256R1())
    pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": push.b64u(pub), "auth": push.b64u(b"0123456789abcdef")}}
    kst = timezone(timedelta(hours=9))
    now = datetime(2026, 12, 15, 9, 0, tzinfo=kst)
    tab = next(t for t in config.TAB_KEYS if t != "ai")   # AI 칸은 AI 무관 기사를 뺌
    rows = [{"id": f"i{i}", "tab": tab, "title": t, "url": f"https://x.example/{i}", "source": f"s{i}",
             "published_at": (now - timedelta(minutes=10 * (i + 1))).astimezone(timezone.utc).isoformat(timespec="seconds")}
            for i, t in enumerate(["마포구 재개발 승인", "연예 소식 마포 나들이", "서울 날씨 맑음"])]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    sent = []

    class R:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(req, timeout):
        sent.append(req)
        return R()

    kw = dict(data=tmp_path, keydir=tmp_path / "k", opener=opener)
    assert push.word_push(now, **kw) == "낱말 없음"
    assert push.set_words(sub, ["마포"], [], data=tmp_path)[0] is False        # 알림이 꺼진 폰은 안 받는다
    assert push.subscribe(sub, True, data=tmp_path) == (True, "켬")
    assert push.set_words(sub, ["마포"], ["연예"], data=tmp_path) == (True, "저장")
    assert push.subscribe(sub, True, data=tmp_path)[0] and push.jread(tmp_path / "subs.json", {})[push.sub_id(sub)]["words"] == ["마포"]
    assert push.word_push(now.replace(hour=22), **kw) == "시간 밖"
    assert push.word_push(now, **kw) == "보냄 1" and len(sent) == 1            # 「연예」 든 줄은 빼고 한 건
    assert push.word_push(now, **kw) == "보냄 0"                               # 같은 줄은 다시 안 보냄
    assert push.word_push(now, **kw) == "보냄 0"


def test_word_push_stops_at_daily_max_and_drops_only_gone_phones(tmp_path, monkeypatch):
    now = datetime(2026, 12, 15, 9, 0, tzinfo=timezone(timedelta(hours=9)))
    status = {"멀쩡": 201, "없어짐": 410, "잠깐고장": 500}
    sent = []
    monkeypatch.setattr(push, "keys", lambda keydir: (None, None))
    monkeypatch.setattr(push, "send", lambda sub, *a: sent.append(sub["name"]) or status[sub["name"]])
    push.jwrite(tmp_path / "subs.json", {n: {"name": n, "words": ["마포"]} for n in status})
    for i in range(push.WORD_DAILY_MAX + 1):          # 부를 때마다 새 소식이 한 건씩 있다
        row = {"id": f"w{i}", "tab": "econ", "title": f"마포 소식 {i}", "url": f"https://x.example/{i}", "source": "s",
               "published_at": now.astimezone(timezone.utc).isoformat(timespec="seconds")}
        (tmp_path / "items.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        push.word_push(now, data=tmp_path)
        assert set(push.jread(tmp_path / "subs.json", {})) == {"멀쩡", "잠깐고장"}     # 410 만 지운다
    assert sent.count("멀쩡") == push.WORD_DAILY_MAX and sent.count("없어짐") == 1


def test_translate_runs_one_at_a_time_and_frees_lock(monkeypatch):
    from app import server
    calls = []

    def translate():
        calls.append(1)
        if len(calls) == 1:                            # 도는 중에 또 부르면 기다리지 않고 바로 돌아온다
            t = threading.Thread(target=server.run_translate, daemon=True)
            t.start()
            t.join(5)
            assert not t.is_alive() and len(calls) == 1
            raise OSError("끊김")                      # 실패해도 자물쇠는 풀린다
        return 0, ""

    logs = []
    monkeypatch.setattr(server, "_tr_busy", threading.Lock())
    monkeypatch.setattr(server, "log", logs.append)
    monkeypatch.setattr(server.brief, "translate", translate)
    server.run_translate()
    server.run_translate()
    assert len(calls) == 2 and len(logs) == 1 and "OSError" in logs[0]


def test_same_short_title_shown_once(tmp_path):
    """제목이 짧아 「같은 사건」 묶기에 안 걸리는 똑같은 제목도 한 번만."""
    t = (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
    rows = [{"id": i, "tab": "econ", "source": s, "title": "금리 동결", "url": f"https://{i}", "published_at": t} for i, s in (("a", "가"), ("b", "나"))]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    assert len(gather.tab_items("econ", now=NOW, data=tmp_path, events=tmp_path / "none.jsonl")) == 1


def test_explain_caps_and_caches(tmp_path):
    from app import brief
    n = []
    def ask(q, **k):
        n.append(1)
        return "- 첫째 줄\n**둘째 줄**\n셋째 줄\n넷째 줄", {}, ""
    out, _ = brief.explain("금리 인상", tmp_path, ask, "2026-12-16")
    assert out == "첫째 줄\n둘째 줄\n셋째 줄"
    assert brief.explain("금리 인상", tmp_path, ask, "2026-12-16")[0] == out and len(n) == 1   # 같은 글은 다시 묻지 않음
    for i in range(brief.EXPLAIN_DAILY_CAP):
        brief.explain(f"글{i}", tmp_path, ask, "2026-12-16")
    out, why = brief.explain("새 글", tmp_path, ask, "2026-12-16")
    assert out is None and "내일" in why
    assert brief.explain("새 글", tmp_path, ask, "2026-12-17")[0]   # 날이 바뀌면 다시
    assert brief.explain("빈 답", tmp_path, lambda q, **k: ("", {}, "x"), "2026-12-18")[0] is None

def test_relative_time_is_vague():
    from app import brief
    assert brief.vague("방금 전(0시간 전) 달러가 올랐다") and brief.vague("3시간 전 밀렸다") and not brief.vague("15일 밤 달러가 올랐다")

def test_other_zone_not_merged(tmp_path):
    """12-28 실제 기록: 같은 언론의 다른 구역 기사가 하나로 합쳐져 사라졌다."""
    t = (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
    titles = ["신길음1구역, 추정비례율 99.88%로 추산", "미아4-1구역, 재건축 추정비례율 103.8%로 추산",
              "불광5구역, 재개발 사업시행변경인가 받았다", "성수4지구, 재개발 사업시행인가 임박",
              "신림7구역 재개발조합 소방설계 업체 선정 입찰공고", "덕소3구역 재개발조합 소방설계 업체 선정 입찰공고",
              "한남2구역 재개발 관리처분인가 받았다", "한남2구역, 재개발 관리처분인가 받아"]
    rows = [{"id": str(i), "tab": "estate", "source": "한국주택경제", "title": x, "url": f"https://{i}", "published_at": t} for i, x in enumerate(titles)]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    shown = {r["id"] for r in gather.tab_items("estate", now=NOW, data=tmp_path, events=tmp_path / "none.jsonl")}
    assert shown == {"0", "1", "2", "3", "4", "6"}                            # 입찰공고끼리·같은 구역은 그대로 묶음


def test_screen_text_clean(tmp_path):
    """12-15 사용자 눈 점검에서 본 나쁜 예: 제목의 &quot; 날것, AI 칸에 AI와 무관한 IT지 기사, 「3가지」 고정 글."""
    t = (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
    gather._events_cache["path"] = None
    rows = [{"id": "a", "tab": "ai", "source": "블로터", "title": "사조그룹, 계열사 지분 재편 속도…사조대림 역할 확대", "url": "https://a", "published_at": t},
            {"id": "b", "tab": "ai", "source": "전자신문", "title": "곤룡포 시계부터 판옥선 블록까지…와디즈 'K헤리티지' 펀딩액 2배", "url": "https://b", "published_at": t},
            {"id": "c", "tab": "ai", "source": "블로터", "title": "HD현대일렉트릭, AI 전력망 정조준", "url": "https://c", "published_at": t},
            {"id": "d", "tab": "ai", "source": "AI타임스", "title": "메리엄-웹스터, 올해의 단어는 '에이전시'", "url": "https://d", "published_at": t},
            {"id": "e", "tab": "econ", "source": "아주경제", "title": "&quot;엔비디아, 빅테크에 결제 유예&quot;", "url": "https://e", "published_at": t}]
    (tmp_path / "items.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    ev = tmp_path / "none.jsonl"
    assert sorted(r["id"] for r in gather.tab_items("ai", now=NOW, data=tmp_path, events=ev)) == ["c", "d"]
    assert gather.tab_items("econ", now=NOW, data=tmp_path, events=ev)[0]["title"] == '"엔비디아, 빅테크에 결제 유예"'
    assert "핵심 소식 3가지" not in (Path(config.__file__).parent / "web" / "app.js").read_text(encoding="utf-8")


def test_trim_repeat_drops_only_sentence_that_restates_title():
    t = "구글 딥마인드, 음악 생성 모델 Lyria 4 공개"
    out = {"sections": [{"lines": [
        {"t": t, "s": "구글 딥마인드가 음악 생성 모델 Lyria 4를 발표했다. 사람과 함께 곡을 만든다."},
        {"t": t, "s": "구글 딥마인드가 음악 생성 모델 Lyria 4를 16일 발표했다."},
        {"t": t, "s": ""},
        {"t": t, "s": "구글 딥마인드가 음악 생성 모델 Lyria 4를 무료로 공개했다."}]}]}
    assert brief.trim_repeat(out) == 1
    assert [l["s"] for l in out["sections"][0]["lines"]] == ["사람과 함께 곡을 만든다.", "구글 딥마인드가 음악 생성 모델 Lyria 4를 16일 발표했다.", "", "구글 딥마인드가 음악 생성 모델 Lyria 4를 무료로 공개했다."]


def test_title_change_and_daily_cap(tmp_path, monkeypatch):
    """언론이 제목을 고치면 앞 제목을 남긴 새 줄, 화면은 고친 제목 하나. 한 출처는 하루 상한까지만."""
    feed = config.APP_FEEDS[0]
    monkeypatch.setattr(config, "APP_FEEDS", (feed,))
    monkeypatch.setattr(config, "DAILY_MAX", 3)

    class F:
        title = "새 모델 공개"

        def rss(self, f):
            return [RawItem(f.name, "rss", self.title, "https://x.example/1", NOW.isoformat())] + [
                RawItem(f.name, "rss", f"딴 소식 {i}", f"https://x.example/n{i}", NOW.isoformat()) for i in range(9)]
    f = F()
    assert gather.gather(f, data=tmp_path, now=NOW)[feed.name] == "ok:3"
    monkeypatch.setattr(config, "DAILY_MAX", 80)
    f.title = "새 모델 공개 미룸"
    gather.gather(f, data=tmp_path, now=NOW)
    rows = [json.loads(x) for x in (tmp_path / "items.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["was"] for r in rows if "was" in r] == ["새 모델 공개"]
    shown = [r["title"] for r in gather.tab_items(feed.group, now=NOW, data=tmp_path, events=tmp_path / "없음") if r["title"].startswith("새 모델")]
    assert shown == ["새 모델 공개 미룸"]


def test_title_only_morning_is_remade_again_before_seven(tmp_path, monkeypatch):
    """06:30 판이 「제목만」이면 07:00 전에 두 번 더 만든다(가짜 시계)."""
    from app import server
    clock = [datetime(2026, 12, 23, 21, 30, tzinfo=timezone.utc)]      # 12-24 06:30 KST
    made: list = []                                                    # 만든 시각

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz) if tz else clock[0].replace(tzinfo=None)

    class Stop(BaseException):
        pass

    def sleep(s):
        time.sleep(0.02)
        clock[0] += timedelta(seconds=s)
        if clock[0] >= datetime(2026, 12, 23, 22, 0, tzinfo=timezone.utc):
            raise Stop

    def fake_make(kind, sub="briefs", **k):
        if sub == "briefs":
            made.append(clock[0])
        return {"made_by": "제목만", "items_in": 0, "sections": [], "dropped": 0, "notes": [], "awkward": 0}

    monkeypatch.setattr(server, "datetime", Clock)
    monkeypatch.setattr(server, "time", SimpleNamespace(time=lambda: clock[0].timestamp(), sleep=sleep))
    monkeypatch.setattr(server, "log", lambda m: None)
    monkeypatch.setattr(server, "run_translate", lambda: None)
    monkeypatch.setattr(server.gather, "gather", lambda: {})
    monkeypatch.setattr(server.brief, "due", lambda now, data=None: [] if made else ["morning"])
    monkeypatch.setattr(server.brief, "redo_due", lambda now, data=None:
                        ["morning"] if made and now - made[-1] >= timedelta(minutes=10) else [])
    monkeypatch.setattr(server.brief, "make", fake_make)
    with pytest.raises(Stop):
        server.loop()
    assert len(made) == 3


def test_call_ask_goes_to_subscription(monkeypatch, tmp_path):
    f = tmp_path / "api.py"
    src = ('WAIT = 480\nLEDGER = LAST_WRITER = ""\ndef subscribe(what, system, user, searches, effort, model, ledger):\n'
           '    global LAST_WRITER\n    LAST_WRITER = "Claude 구독(GPT: 쉼)"\n'
           '    if user == "막힘": raise RuntimeError("다 실패")\n    return f"{what}|{model}|{user}|{WAIT}"\n')
    f.write_text(src, encoding="utf-8")
    monkeypatch.setattr(brief.config, "SUBSCRIBE", f)
    assert brief.call_ask("q", feature="제목", model="light", wait=60) == ("제목|light|q|60", {"writer": "Claude 구독"}, "")
    ans, info, why = brief.call_ask("막힘")
    assert ans is None and info == {} and "다 실패" in why
    monkeypatch.setattr(brief.config, "SUBSCRIBE", tmp_path / "없음.py")
    assert brief.call_ask("q")[0] is None


def test_signals_skip_topics_of_last_14_days(tmp_path):
    now = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    d = tmp_path / "tech_signals"
    d.mkdir()
    for day in ("2026-12-12", "2026-12-13", "2026-12-20", "2026-12-27"):
        (d / f"{day}.json").write_text(json.dumps({"items": [{"title": day}]}), encoding="utf-8")
    past = brief.past_signals(now, tmp_path)
    assert past == ["2026-12-13", "2026-12-20"]
    assert "2. 2026-12-20" in brief.prompt("morning", [], now, past=past)
    assert "2026-12-20." not in brief.prompt("evening", [], now, past=past)
    refs = {n: {"tab": "ai", "title": f"t{n}", "url": f"https://x/{n}", "source": "s", "summary": ""} for n in (1, 2, 3, 4, 5)}
    sigs = [{"title": f"new signal number {n}", "gist": "", "ref": n, "same": 2 if n == 1 else 0} for n in refs]
    out, _ = brief.clean({"signals": sigs}, refs, "morning")
    assert [s["url"] for s in out["signals"]] == ["https://x/2", "https://x/3", "https://x/4"]


def test_beoli_fixed_only_for_events():
    from app.brief import parse_json
    got = parse_json('{"a": "군사작전을 벌리면 시위를 벌렸다", "b": "격차를 벌렸다"}')
    assert got == {"a": "군사작전을 벌이면 시위를 벌였다", "b": "격차를 벌렸다"}


def test_gareuri_typo_fixed():
    from app.brief import parse_json
    got = parse_json('{"a": "사용법을 가르리는 구상", "b": "승부를 가르리라"}')
    assert got == {"a": "사용법을 가르치는 구상", "b": "승부를 가르리라"}


def test_one_line_goes_with_dropped_lead(env):
    data, ev, _ = env
    refs, _ = brief.collect_input("morning", NOW, data, ev)
    n = next(iter(refs))
    good = {"title": "구글 요금제 확대", "body": "구글이 12일 무료 요금제를 늘렸다.", "r": [n]}
    bad = {"title": "근거 없는 소식", "body": "근거 번호가 없다.", "r": []}
    line = "오픈AI가 11일 새 모델을 냈다."
    out, _ = brief.clean({"one_line": line, "top3": [bad, good]}, refs, "evening")
    assert out["one_line"] == "" and out["lead_dropped"]
    out, _ = brief.clean({"one_line": line, "top3": [good, bad]}, refs, "evening")
    assert out["one_line"] == line and "lead_dropped" not in out


def test_local_one_line_follows_first_top(env):
    lines = ["[1] (ai) 가 — 나", "[2] (econ) 다 — 라"]
    ans = {tab: json.dumps({"one_line": f"{tab} 한 줄", "sections": [{"tab": tab, "lines": [{"t": "줄", "r": [n]}]}], "top3": [{"title": tab, "r": [n]}]}, ensure_ascii=False)
           for n, tab in ((1, "ai"), (2, "econ"))}
    out, _ = brief.local_by_tab("evening", lines, NOW, [], lambda text: (ans["ai" if "이번에는 ai 탭" in text else "econ"], ""))
    assert out["top3"][0]["title"] == "ai" and out["one_line"] == "ai 한 줄"
