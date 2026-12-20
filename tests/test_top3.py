"""핵심 소식은 검사에서 하나가 빠져도 셋이 나와야 한다(app.js pickTop)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

JS = (Path(__file__).parents[1] / "app" / "web" / "app.js").read_text(encoding="utf-8")


def block(start: str, end: str) -> str:
    i = JS.index(start)
    return JS[i:JS.index(end, i) + len(end)]


@unittest.skipUnless(shutil.which("node"), "node 없음")
class TopThree(unittest.TestCase):
    def test_fills_from_sections_without_same_article(self):
        line = lambda t, u: {"t": t, "s": "", "links": [{"url": u}]}
        b = {"top3": [{"title": "가", "links": [{"url": "a"}]}, {"title": "나", "links": [{"url": "b"}]}],
             "sections": [{"lines": [line("가 다시", "a")]}, {"lines": [line("다", "c")]}]}
        self.assertEqual(self.run_pick(b), ["가", "나", "다"])
        self.assertEqual(self.run_pick(b, ["나"]), ["가", "다"])   # 빼기 낱말: 핵심 소식에서도 빠지고 다른 줄로 채움

    def run_pick(self, b, mute=()):
        code = (f"const WORDS = {{ m: {json.dumps(mute)}, f: [] }};\n" + block("const hasWord", "\n") + block("const muted", "\n")
                + block("const urlsOf", "\n") + block("const ko =", "\n") + block("function pickTop", "return items;") + "\n}\n"
                + f"console.log(JSON.stringify(pickTop({json.dumps(b)}).map((x) => x.title)))")
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        return json.loads(out)


if __name__ == "__main__":
    unittest.main()
