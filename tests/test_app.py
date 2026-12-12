"""한숨에 앱 시험 — 네트워크·API 없음(가짜 피드·가짜 답). 시스템 파이썬(cryptography 있음)으로 돈다."""
from __future__ import annotations

import json
import threading
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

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
    assert b["made_by"] == "haiku" and b["usd"] == 0.001 and b["dropped"] == 2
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


def test_due_slots(tmp_path):
    kst = brief.KST
    at = lambda *a: datetime(*a, tzinfo=kst)
    assert brief.due(at(2026, 12, 15, 6, 29), tmp_path) == []
    assert brief.due(at(2026, 12, 15, 6, 30), tmp_path) == ["morning"]          # 30분 전부터
    assert brief.due(at(2026, 12, 15, 10, 1), tmp_path) == []                   # 3시간 넘게 늦으면 건너뜀
    assert brief.due(at(2026, 12, 14, 7, 0), tmp_path) == ["morning", "weekly"]  # 월요일
    assert brief.due(at(2026, 12, 15, 18, 40), tmp_path) == ["evening"]
    (tmp_path / "briefs").mkdir()
    (tmp_path / "briefs" / "2026-12-15-evening.json").write_text("{}", encoding="utf-8")
    assert brief.due(at(2026, 12, 15, 18, 40), tmp_path) == []                  # 이미 있으면 안 만듦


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
            assert "Content-Security-Policy" in r.headers and b"app.js" in r.read()
        with get("/api/meta") as r:
            assert json.loads(r.read())["ver"] == config.VER
        with get("/api/tab?t=ai") as r:
            assert "items" in json.loads(r.read())
        with pytest.raises(urllib.error.HTTPError):
            get("/api/tab?t=../x")
        with pytest.raises(urllib.error.HTTPError):
            get("/../app/keys/vapid.pem")
        req = urllib.request.Request(base + "/api/subscribe", b'{"subscription": {}}', {"Content-Type": "application/json",
                                     "Origin": "https://evil.example"})
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(req, timeout=5)
    finally:
        srv.shutdown()
        srv.server_close()


def test_versions_match():
    web = config.WEB
    assert f"const VER = '{config.VER}'" in (web / "app.js").read_text(encoding="utf-8")
    assert f"hansume-{config.VER}'" in (web / "sw.js").read_text(encoding="utf-8")
