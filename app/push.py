"""웹 푸시(RFC 8291 aes128gcm + RFC 8292 VAPID) — 한톨에 card_server.py 와 같은 방법(그 파일을 고치지 않으려고 옮겨 씀).

열쇠: app/keys/vapid.pem (git 제외, 화면·기록에 내용을 쓰지 않는다). 구독: data/app/subs.json (5대까지).
알림은 아침 브리핑 하루 한 번, 07:00~21:00 사이에만.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import config

SUBJECT = "mailto:news-feed@example.invalid"
PUSH_HOSTS = re.compile(r"^(fcm\.googleapis\.com|android\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
                        r"[a-z0-9.-]+\.notify\.windows\.com|web\.push\.apple\.com)$")
LOCK = threading.Lock()
MAX_SUBS = 5


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def keys(folder: Path | None = None):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    folder = folder or config.KEYS
    f = folder / "vapid.pem"
    if f.exists():
        k = serialization.load_pem_private_key(f.read_bytes(), None)
    else:
        k = ec.generate_private_key(ec.SECP256R1())
        folder.mkdir(parents=True, exist_ok=True)
        f.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return k, b64u(pub)


def vapid_header(k, pub: str, endpoint: str, now: float | None = None) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlsplit(endpoint)
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600),
                            "sub": SUBJECT}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(k.sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{body}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={pub}"


def encrypt(sub: dict, data: bytes, salt: bytes | None = None, eph=None) -> bytes:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ua = unb64u(sub["keys"]["p256dh"])
    auth = unb64u(sub["keys"]["auth"])
    eph = eph or ec.generate_private_key(ec.SECP256R1())
    asp = eph.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = eph.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua + asp).derive(shared)
    salt = salt or os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    ct = AESGCM(cek).encrypt(nonce, data + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(asp)]) + asp + ct


def push_ok(sub) -> bool:
    try:
        u = urlsplit(sub["endpoint"])
        return (u.scheme == "https" and bool(PUSH_HOSTS.match(u.hostname or "")) and len(sub["endpoint"]) < 1000
                and len(unb64u(sub["keys"]["p256dh"])) == 65 and len(unb64u(sub["keys"]["auth"])) == 16)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def send(sub: dict, payload: dict, k, pub: str, opener=urllib.request.urlopen) -> int:
    body = encrypt(sub, json.dumps(payload, ensure_ascii=False).encode())
    req = urllib.request.Request(sub["endpoint"], body, method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "43200",
        "Urgency": "normal", "Authorization": vapid_header(k, pub, sub["endpoint"])})
    try:
        with opener(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0


def jread(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def jwrite(f: Path, v) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def sub_id(sub: dict) -> str:
    return hashlib.sha256(sub["endpoint"].encode()).hexdigest()[:24]


def subscribe(sub: dict, on: bool, data: Path | None = None) -> tuple[bool, str]:
    data = data or config.DATA
    if not push_ok(sub):
        return False, "알림 주소가 맞지 않음"
    sid = sub_id(sub)
    with LOCK:
        subs = jread(data / "subs.json", {})
        if on:
            if sid not in subs and len(subs) >= MAX_SUBS:
                return False, "휴대폰은 다섯 대까지"
            subs[sid] = {**subs.get(sid, {}), "endpoint": sub["endpoint"],
                         "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}}   # 낱말은 그대로 둔다
        else:
            subs.pop(sid, None)
        jwrite(data / "subs.json", subs)
    return True, "켬" if on else "끔"


def morning_push(b: dict | None, now: datetime, data: Path | None = None, keydir: Path | None = None,
                 opener=urllib.request.urlopen) -> str:
    """오늘 아침 브리핑이 있고 07:00~21:00 이고 아직 안 보냈으면 구독한 폰마다 한 번."""
    data = data or config.DATA
    day = now.date().isoformat()
    if not config.PUSH_HOURS[0] <= now.hour < config.PUSH_HOURS[1]:
        return "시간 밖"
    if not b or b.get("day") != day:
        return "브리핑 없음"
    with LOCK:
        done = jread(data / "push_log.json", {})
        if done.get("day") == day:
            return "이미 보냄"
        subs = jread(data / "subs.json", {})
        if not subs:                                    # 아무도 안 받으면 「보냄」으로 적지 않는다
            return "구독 없음"
        jwrite(data / "push_log.json", {"day": day, "at": now.isoformat(timespec="seconds"), "to": len(subs)})
    k, pub = keys(keydir)
    tabs = " · ".join(s["name"].split(" ", 1)[-1] for s in b.get("sections") or [])
    payload = {"title": f"☀ {config.APP_NAME} 아침 브리핑", "body": ((b.get("one_line") or "") + "\n" + tabs).strip()[:160],
               "tag": f"brief-{day}", "url": "/?b=morning"}
    gone, ok = [], 0
    for sid, sub in subs.items():
        st = send(sub, payload, k, pub, opener)
        ok += 200 <= st < 300
        if st in (404, 410):
            gone.append(sid)
    if gone:
        with LOCK:
            subs = jread(data / "subs.json", {})
            for g in gone:
                subs.pop(g, None)
            jwrite(data / "subs.json", subs)
    return f"보냄 {ok}"


WORD_DAILY_MAX = 2      # 낱말 알림은 폰마다 하루 두 번까지


def set_words(sub: dict, follow, mute, data: Path | None = None) -> tuple[bool, str]:
    """이 폰의 따라가기·빼기 낱말을 서버에 적어 둔다(알림이 켜진 폰만)."""
    data = data or config.DATA
    ok = lambda v: [w.strip().lower()[:12] for w in v if isinstance(w, str) and w.strip()][:20] if isinstance(v, list) else []
    if not push_ok(sub):
        return False, "알림 주소가 맞지 않음"
    with LOCK:
        subs = jread(data / "subs.json", {})
        sid = sub_id(sub)
        if sid not in subs:
            return False, "알림이 꺼져 있음"
        subs[sid]["words"], subs[sid]["mute"] = ok(follow), ok(mute)
        jwrite(data / "subs.json", subs)
    return True, "저장"


def word_push(now: datetime, data: Path | None = None, keydir: Path | None = None, opener=urllib.request.urlopen,
              hours: float = 3) -> str:
    """판 사이에 새로 들어온 소식(최근 hours시간)에 따라가기 낱말이 있으면 폰마다 하루 두 번까지. 같은 줄은 다시 안 보냄."""
    from .gather import tab_items
    data = data or config.DATA
    if not config.PUSH_HOURS[0] <= now.hour < config.PUSH_HOURS[1]:
        return "시간 밖"
    subs = jread(data / "subs.json", {})
    if not any(v.get("words") for v in subs.values()):
        return "낱말 없음"
    day = now.date().isoformat()
    log = jread(data / "word_log.json", {})
    if log.get("day") != day:
        log = {"day": day, "subs": {}}
    rows = [r for tab in config.TAB_KEYS for r in tab_items(tab, hours=hours, limit=30, now=now.astimezone(timezone.utc), data=data)]
    todo = []
    for sid, sub in subs.items():
        st = log["subs"].setdefault(sid, {"n": 0, "seen": []})
        if st["n"] >= WORD_DAILY_MAX or not sub.get("words"):
            continue
        hit = [r for r in rows if r["id"] not in st["seen"] and any(w in f"{r['title']} {r.get('summary') or ''}".lower() for w in sub["words"])
               and not any(w in f"{r['title']} {r.get('summary') or ''}".lower() for w in sub.get("mute") or [])]
        if hit:
            todo.append((sid, sub, hit))
    sent = 0
    if todo:
        k, pub = keys(keydir)
    gone = []
    for sid, sub, hit in todo:
        n = len(hit)
        payload = {"title": f"🔔 {config.APP_NAME} 내 낱말 소식", "body": (hit[0]["title"] + (f" 외 {n - 1}건" if n > 1 else ""))[:160],
                   "tag": f"words-{day}-{log['subs'][sid]['n']}", "url": "/"}
        st = send(sub, payload, k, pub, opener)
        if 200 <= st < 300:
            log["subs"][sid]["n"] += 1
            log["subs"][sid]["seen"] += [r["id"] for r in hit]
            sent += 1
        elif st in (404, 410):
            gone.append(sid)
    with LOCK:
        jwrite(data / "word_log.json", log)
        if gone:
            cur = jread(data / "subs.json", {})
            for g in gone:
                cur.pop(g, None)
            jwrite(data / "subs.json", cur)
    return f"보냄 {sent}"
