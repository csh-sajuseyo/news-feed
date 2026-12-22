"""폰 첫 화면 재기: python tools/phone_speed.py [포트]  — 요청 수·받는 크기(gzip 받음)·왕복 250ms 가정 예상 시간.
첫 방문(빈 캐시) 기준. 예상 = 순서(HTML→css/js→데이터) 단계 수 x 0.25초 x 2(연결+요청) 대신 단계 x 0.25 + 크기/200KB/s."""
import gzip, re, sys, urllib.request

port = int(sys.argv[1]) if len(sys.argv) > 1 else 18774
base = f"http://127.0.0.1:{port}"
n = size = 0


def get(p):
    global n, size
    r = urllib.request.urlopen(urllib.request.Request(base + p, headers={"Accept-Encoding": "gzip"}))
    b = r.read(); n += 1; size += len(b)
    return gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b


html = get("/").decode()
assets = re.findall(r'(?:href|src)="(/[^"]+)"', html)
rounds = 1
for a in assets:
    if a.endswith((".css", ".js")) or "css?" in a or "js?" in a:
        get(a)
if any(re.search(r"\.(css|js)", a) for a in assets):
    rounds += 1
font = "/PretendardGOVVariable.woff2"
js = [a for a in assets if ".js" in a]
code = get(js[0]).decode() if js else ""  # 이미 센 것을 다시 받아 읽기만(세지 않음)
n -= 1; size -= 0
apis = re.findall(r"/api/(?:meta|briefs|today|home)", code)
for a in sorted(set(apis)):
    get(a)
rounds += 1 if apis else 0
for a in assets:   # 아이콘·매니페스트(화면 그리기를 막지 않음, 요청 수엔 포함)
    if not re.search(r"\.(css|js)", a):
        get(a)
print(f"요청 {n}개 · {size/1024:.1f} KB(글꼴 제외·글꼴은 처음 한 번 5.4MB, 이후 저장) · 예상 {rounds*0.25*2 + size/200_000:.1f}초 (단계 {rounds}, 단계당 왕복 2회 가정)")
