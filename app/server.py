"""한숨에(가칭) 서버 — 127.0.0.1:18774 전용. 폰은 tailscale serve 8447 로만 본다(funnel 안 씀).

  C:\\Python314\\pythonw.exe -B app\\server.py      # 예약 작업 「NewsFeed App」이 10분마다 부름. 포트가 자물쇠(이미 떠 있으면 안 켬)
  python -B app\\server.py --brief morning|evening|weekly [--local]   # 지금 한 판 만들기(시험용, --local 은 API 없이)

하는 일: 15분마다 앱 출처 모으기, 브리핑 시각(07:00·18:30·월 07:10)에 브리핑, 아침 브리핑 알림 하루 한 번.
지키는 것: 127.0.0.1 에만 묶음. 정해 둔 파일만 내줌. POST 는 JSON·4KB 이하·같은 곳(Origin)에서만. 열쇠 내용은 어디에도 쓰지 않음.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if sys.stdout is None or sys.stderr is None:          # pythonw: 표준 출력이 없다
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # 저장소 뿌리에서 news_feed·app 를 찾게

from app import brief, config, gather, push  # noqa: E402

IMMUTABLE = "public, max-age=31536000, immutable"
APP = "hansume-news"         # /health 가 돌려주는 이름 — 포트에 떠 있는 것이 진짜 이 서버인지 볼 때
STATIC = {"/": ("moved.html" if config.MOVED else "index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"), "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
          "/icon-192.png": ("icon-192.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png"),
          "/badge.png": ("badge.png", "image/png"),
          "/tokens.css": ("tokens.css", "text/css; charset=utf-8"), "/parts.css": ("parts.css", "text/css; charset=utf-8"),
          "/PretendardGOVVariable.woff2": ("PretendardGOVVariable.woff2", "font/woff2")}


def log(s: str) -> None:
    try:
        config.DATA.mkdir(parents=True, exist_ok=True)
        f = config.DATA / "server.log"
        if f.exists() and f.stat().st_size > 300_000:
            f.replace(f.with_suffix(".old.log"))
        with f.open("a", encoding="utf-8") as h:
            h.write(f"{datetime.now():%m-%d %H:%M:%S} {s}\n")
    except OSError:
        pass


def manifest() -> dict:
    return {"name": config.APP_NAME, "short_name": config.APP_SHORT, "start_url": "/", "scope": "/",
            "display": "standalone", "background_color": "#FAFAF7", "theme_color": "#FAFAF7", "lang": "ko",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}


def meta() -> dict:
    try:
        ev = datetime.fromtimestamp(config.EVENTS.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    except OSError:
        ev = None
    try:  # 뉴스 판단(분류)이 멈췄는지: 수집기가 feed.json에 적는다
        st = json.loads((config.ROOT / "data" / "feed.json").read_text(encoding="utf-8")).get("ai_status", {})
        stalled, msg = bool(st.get("stalled")), st.get("message") or ""
    except (OSError, ValueError):
        stalled, msg = False, ""
    return {"name": config.APP_NAME, "ver": config.VER, "tabs": [{"key": k, "name": n} for k, n in config.TABS],
            "gathered_at": gather.last_gather(), "events_at": ev, "ai_stalled": stalled, "ai_message": msg}


def week_ago(data: Path, now: datetime | None = None) -> dict:
    """기록(markets_history.jsonl)에서 7일 전쯤(앞뒤 1일 안, 숫자마다 가장 가까운 줄)의 값. 없으면 빈 칸."""
    now = now or datetime.now(timezone.utc)
    want, best, gap = now - timedelta(days=7), {}, {}
    try:
        for ln in (data / "markets_history.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(ln)
                d = abs(datetime.fromisoformat(r["at"]) - want)
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(r.get("values"), dict):
                for k, v in r["values"].items():  # FRED 숫자는 6시간에 한 줄에만 있다
                    if d <= gap.get(k, timedelta(days=1)):
                        best[k], gap[k] = v, d
    except OSError:
        pass
    return best


NUMS = (("usdkrw", "원/달러"), ("jpykrw", "원/100엔"), ("kospi", "코스피"), ("kosdaq", "코스닥"), ("nasdaq", "나스닥"),
        ("sp500", "S&P500"), ("us10y", "미10년"), ("wti", "WTI"), ("gold", "금"), ("btc", "BTC"), ("eth", "ETH"))


def today_view(data: Path | None = None, now: datetime | None = None) -> dict:
    """수집기가 적어 둔 시장 숫자와 7일 안 일정(KST). 파일이 없거나 깨지면 그 칸만 비운다."""
    data = data or config.ROOT / "data"
    day = (now or datetime.now(timezone.utc)).astimezone(brief.KST).date()
    first, last = day.isoformat(), (day + timedelta(days=7)).isoformat()

    def read(name: str) -> dict:
        try:
            v = json.loads((data / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return v if isinstance(v, dict) else {}

    items = read("markets.json").get("items") or {}
    old = week_ago(data, now)
    nums = []
    for key, short in NUMS:
        it = items.get(key) or {}
        if not isinstance(it.get("value"), (int, float)):   # 못 받은 값: 빈칸 대신 「-」(화면)와 마지막 갱신일
            nums.append({"short_ko": short, "value": None, "as_of": (read("markets.json").get("updated_at") or "")[:10] or None})
            continue
        n = {k: it.get(k) for k in ("short_ko", "value", "unit", "change_pct", "change_pp", "as_of", "url")}
        if isinstance(it.get("prev"), (int, float)):
            n["change_abs"] = round(it["value"] - it["prev"], 2)
        w = old.get(key)
        if isinstance(w, (int, float)) and w:
            n["week_ago"] = w
            n["week_chg"] = round(it["value"] - w, 2) if it.get("unit") == "%" else round((it["value"] / w - 1) * 100, 1)
        nums.append(n)
    if not any(isinstance(n.get("value"), (int, float)) for n in nums):   # 하나도 못 받았으면 카드 없이
        nums = []
    events = sorted((e for e in read("calendar.json").get("events") or [] if first <= str(e.get("date_kst")) <= last),
                    key=lambda e: str(e.get("at_utc")))
    return {"nums": nums, "events": [{k: e.get(k) for k in ("date_kst", "time_kst", "name_ko", "url")} for e in events[:4]]}


def tab_view(tab: str) -> dict:
    items = gather.tab_items(tab, hours=72, limit=60)
    ko = brief.ko_titles()
    lb = brief.latest()
    secs = []
    for kind in ("morning", "evening", "weekly"):
        b = lb.get(kind)
        for s in (b or {}).get("sections") or []:
            if s["tab"] == tab:
                secs.append({"kind": kind, "name": b["name"], "day": b["day"], "made_at": b["made_at"], **s})
    secs.sort(key=lambda s: s["made_at"], reverse=True)
    return {"tab": tab, "items": [{**{k: r.get(k) for k in ("title", "url", "source", "published_at", "others")}, "ko": ko.get(r["id"], "")}
                                  for r in items],
            "briefs": secs[:2]}


class H(BaseHTTPRequestHandler):
    timeout = 10   # 본문을 보내다 만 연결은 10초 뒤 놓아 준다
    server_version = "hansume"
    sys_version = ""

    def log_message(self, *a):
        pass

    def out(self, code: int, body: bytes, ctype="application/json; charset=utf-8", cache="no-store"):
        gz = len(body) > 1024 and not ctype.startswith(("image/", "font/")) and "gzip" in self.headers.get("Accept-Encoding", "")
        if gz:
            body = gzip.compress(body, 6, mtime=0)
        tag = '"%s"' % hashlib.md5(body).hexdigest()[:16] if code == 200 and "immutable" not in cache and "no-store" not in cache else None
        if tag and self.headers.get("If-None-Match") == tag:
            code, body = 304, b""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if gz:
            self.send_header("Content-Encoding", "gzip")
        if tag:
            self.send_header("ETag", tag)
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                         "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def js(self, v, code=200):
        self.out(code, json.dumps(v, ensure_ascii=False).encode())

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = "/" if u.path == "/index.html" else u.path
        if p == "/sw.js" and config.MOVED:              # 폰에 담아 둔 옛 화면을 걷는다
            return self.out(200, (config.WEB / "sw_moved.js").read_bytes(), "text/javascript; charset=utf-8", "no-cache")
        if p in (f"/a-{config.VER}.css", f"/a-{config.VER}.js"):   # 판 번호가 붙은 묶음 파일: 영원히 저장(요청 수 줄이기)
            names = ("tokens.css", "parts.css", "style.css") if p.endswith(".css") else ("app.js",)
            body = b"\n".join((config.WEB / n).read_bytes() for n in names)
            return self.out(200, body, "text/css; charset=utf-8" if p.endswith(".css") else "text/javascript; charset=utf-8", IMMUTABLE)
        if p in STATIC:
            name, ctype = STATIC[p]
            f = config.WEB / name
            if not f.exists():
                return self.js({"error": "없음"}, 404)
            body = f.read_bytes()
            if name == "index.html":
                body = body.replace(b"{VER}", config.VER.encode())
            return self.out(200, body, ctype, IMMUTABLE if name.endswith(".woff2") else "no-cache")
        if p == "/api/home":   # 첫 화면 자료 한 번에(요청 3개 → 1개)
            try:
                today = today_view()
            except Exception as e:   # 오늘 카드가 깨져도 첫 화면은 뜬다(이전엔 따로 받아 실패하면 null)
                log(f"today 실패: {type(e).__name__}: {e}")
                today = None
            return self.out(200, json.dumps({"meta": meta(), "briefs": brief.latest(), "today": today}, ensure_ascii=False).encode(),
                            cache="no-cache")
        if p == "/manifest.webmanifest":
            return self.out(200, json.dumps(manifest(), ensure_ascii=False).encode(), "application/manifest+json", "no-cache")
        if p == "/api/meta":
            return self.js(meta())
        if p == "/api/briefs":
            return self.js({"briefs": brief.latest()})
        if p == "/api/find":
            return self.js({"found": brief.find(q.get("q", ""))})
        if p == "/api/today":
            return self.js(today_view())
        if p == "/api/tab":
            t = q.get("t", "")
            return self.js(tab_view(t)) if t in config.TAB_KEYS else self.js({"error": "탭"}, 400)
        if p == "/api/vapid":
            return self.js({"key": push.keys()[1]})
        if p == "/health":
            return self.js({"ok": True, "app": APP, "pid": os.getpid(), "ver": config.VER})
        return self.js({"error": "없음"}, 404)

    def body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if not 0 < n <= 4096:
            return None
        raw = self.rfile.read(n)   # 거절할 때도 먼저 읽는다: 안 읽고 닫으면 윈도우가 연결을 끊어 400 이 안 닿는다
        if "application/json" not in self.headers.get("Content-Type", ""):
            return None
        o = self.headers.get("Origin")
        if o and urlsplit(o).netloc != self.headers.get("Host", ""):
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None

    def do_POST(self):
        u = urlsplit(self.path)
        d = self.body()
        if not isinstance(d, dict):
            return self.js({"error": "받을 수 없는 요청"}, 400)
        if u.path in ("/api/subscribe", "/api/unsubscribe"):
            ok, why = push.subscribe(d.get("subscription"), u.path == "/api/subscribe")
            return self.js({"ok": ok, "why": why}, 200 if ok else 400)
        if u.path == "/api/words":
            ok, why = push.set_words(d.get("subscription"), d.get("follow"), d.get("mute"))
            return self.js({"ok": ok, "why": why}, 200 if ok else 400)
        if u.path == "/api/awkward":   # 줄 안의 「어색해요」 단추 → 공용 모음(다음 다듬기 때 본보기로 쓰임)
            t = d.get("text")
            if not isinstance(t, str) or not t.strip():
                return self.js({"error": "글이 없어요"}, 400)
            try:
                sys.path.insert(0, r"C:\CodexProjects\_shared\글다듬기")
                import 다듬기
                다듬기.awkward(t, "한숨에")
            except Exception as e:
                log(f"어색해 기록 실패: {type(e).__name__}: {e}")
                return self.js({"ok": False}, 500)
            return self.js({"ok": True})
        if u.path == "/api/explain":   # 「쉽게 풀어 줘」: 줄 하나를 쉬운 말 3줄로(AI 소액, 하루 상한)
            t = d.get("text")
            if not isinstance(t, str) or not t.strip():
                return self.js({"error": "글이 없어요"}, 400)
            out, why = brief.explain(t.strip())
            return self.js({"text": out} if out else {"error": why}, 200 if out else 503)
        return self.js({"error": "없음"}, 404)


class Server(ThreadingHTTPServer):
    """한 포트에 하나만(윈도우: SO_REUSEADDR 끄고 독점 묶기)."""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        log(f"요청 처리 오류: {type(e).__name__}: {e}")


def is_me(port: int, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            return json.loads(r.read()).get("app") == APP
    except Exception:
        return False


def bind(port: int = config.PORT, tries: int = 10, gap: float = 2.0, sleep=time.sleep):
    last: OSError | None = None
    for i in range(tries):
        try:
            return Server(("127.0.0.1", port), H), ""
        except OSError as e:
            last = e
        if is_me(port):
            return None, "이미 떠 있음"
        if i < tries - 1:
            sleep(gap)
    return None, f"포트를 못 잡음({tries}번, {type(last).__name__})"


_busy = threading.Lock()
TRANSLATE_EVERY_S = 3600
BRIEF_TRIES, BRIEF_RETRY_MIN = 3, 15      # 예외·「제목만」 다시 만들기는 15분 간격, 하루 세 번까지(부를 때마다 돈이 든다)


def run_brief(kind: str) -> bool:
    """요약이 든 판을 만들었으면 True. 「제목만」·예외는 False(시계가 다시 시도)."""
    ok = False
    _busy.acquire()      # 줄 서서 기다린다: 건너뛰면 그날 다시 시도하지 않아 판이 빠진다(월요일 아침 판 뒤의 주간 판)
    try:
        b = brief.make(kind, polish=brief.call_polish)
        ok = b["made_by"] != "제목만"
        log(f"브리핑 {kind}: {b['made_by']} · 기사 {b['items_in']} · 탭 {len(b['sections'])} · 버림 {b['dropped']}"
            + (f" · ${b['usd']}" if b.get("usd") is not None else "") + (f" · {' / '.join(b['notes'])}" if b["notes"] else ""))
        if kind == "morning":    # 그림자: 같은 재료로 로컬 모델 판을 따로 만들어 숫자만 쌓는다(보이는 판은 그대로, 바깥 AI 0)
            t0 = time.time()
            s = brief.make(kind, ask=brief.no_api, polish=brief.call_polish_local, sub="briefs_local")
            log(f"그림자(로컬) {kind}: {s['made_by']} · 줄 {sum(len(x['lines']) for x in s['sections'])} · 어색 {s['awkward']} · {time.time() - t0:.0f}초")
    except Exception as e:
        log(f"브리핑 {kind} 실패: {type(e).__name__}: {e}")
    finally:
        _busy.release()
    return ok


_tr_busy = threading.Lock()


def run_translate() -> None:
    if not _tr_busy.acquire(blocking=False):
        return
    try:
        n, why = brief.translate()
        if n or why:
            log(f"영어 제목 옮김 {n}건" + (f" · {why}" if why else ""))
    except Exception as e:
        log(f"영어 제목 옮기기 실패: {type(e).__name__}: {e}")
    finally:
        _tr_busy.release()


def loop() -> None:
    last_gather = last_tr = 0.0
    tried: dict[tuple[str, str], tuple[int, datetime | None]] = {}      # 판: (시도 수, 다시 할 시각 — None 은 도는 중이거나 끝남)

    def work(kind: str, key: tuple[str, str], n: int) -> None:
        if not run_brief(kind):
            tried[key] = (n, datetime.now(timezone.utc) + timedelta(minutes=BRIEF_RETRY_MIN))

    while True:
        now = datetime.now(timezone.utc)
        if time.time() - last_gather >= config.GATHER_EVERY_MIN * 60:
            last_gather = time.time()
            try:
                st = gather.gather()
                bad = [k for k, v in st.items() if v.startswith("error")]
                log(f"모음: 새 {sum(int(v[3:]) for v in st.values() if v.startswith('ok:'))}건"
                    + (f" · 실패 {', '.join(bad)}" if bad else ""))
            except Exception as e:
                log(f"모음 실패: {type(e).__name__}: {e}")
        if time.time() - last_tr >= TRANSLATE_EVERY_S:      # 한 시간에 한 번, 새 영어 제목이 있을 때만 API(batch)
            last_tr = time.time()
            threading.Thread(target=run_translate, daemon=True).start()
        try:
            day = now.astimezone(brief.KST).date().isoformat()
            for kind, redo in [(k, "") for k in brief.due(now)] + [(k, "-다시") for k in brief.redo_due(now)]:
                key = (day, kind + redo)
                n, at = tried.get(key, (0, now))
                if at and now >= at and n < BRIEF_TRIES:      # 요약이 든 판은 하루 한 번, 예외·「제목만」이면 다시
                    tried[key] = (n + 1, None)
                    threading.Thread(target=work, args=(kind, key, n + 1), daemon=True).start()
        except Exception as e:
            log(f"브리핑 시계 실패: {type(e).__name__}: {e}")
        if config.MOVED:                                     # 아침 알림은 한톨에가 보낸다
            time.sleep(60)
            continue
        try:
            r = push.morning_push(brief.latest().get("morning"), datetime.now())
            if r.startswith("보냄"):
                log(f"아침 알림: {r}")
            r = push.word_push(datetime.now())
            if r.startswith("보냄") and r != "보냄 0":
                log(f"낱말 알림: {r}")
        except Exception as e:
            log(f"알림 실패: {type(e).__name__}: {e}")
        time.sleep(60)


def main() -> None:
    if "--brief" in sys.argv:
        kind = sys.argv[sys.argv.index("--brief") + 1]
        skip = brief.no_api if "--local" in sys.argv else brief.call_ask   # --local: API 없이(상한 닿은 날 시험용)
        b = brief.make(kind, ask=skip, polish=None if "--local" in sys.argv else brief.call_polish)
        print(json.dumps({k: b[k] for k in ("kind", "made_by", "items_in", "dropped", "notes", "usd")}, ensure_ascii=False))
        return
    if "--gather" in sys.argv:
        print(json.dumps(gather.gather(), ensure_ascii=False))
        return
    srv, why = bind()
    if srv is None:
        log(f"안 켬: {why} pid {os.getpid()}")
        return
    threading.excepthook = lambda a: log(f"일꾼 오류: {a.exc_type.__name__}: {a.exc_value}")
    threading.Thread(target=loop, daemon=True).start()
    log(f"켜짐 127.0.0.1:{config.PORT} pid {os.getpid()} {config.VER}")
    try:
        srv.serve_forever()
    finally:
        log(f"꺼짐 pid {os.getpid()}")
        srv.server_close()


if __name__ == "__main__":
    main()
