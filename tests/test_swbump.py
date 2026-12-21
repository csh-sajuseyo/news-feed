"""화면 파일(app/web)이 바뀌면 sw.js 의 VER 도 바뀌어야 한다(12-21 감사: 안 올려서 폰이 옛 화면을 붙잡음).
HEAD 와 비교: 작업 폴더가 web/ 글·화면 파일을 바꿨다면 sw.js 도 바뀌어 있어야 통과."""
import subprocess, unittest, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

class SwBump(unittest.TestCase):
    def test_web_change_needs_sw_bump(self):
        out = subprocess.run(["git", "-c", "core.quotepath=off", "diff", "--name-only", "HEAD", "--", "app/web"],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf8").stdout.split()
        web = [f for f in out if not f.endswith("sw.js")]
        if web:
            self.assertIn("app/web/sw.js", out, f"화면 파일 {web[:3]} 이 바뀌었는데 sw.js VER 를 안 올림")

if __name__ == "__main__":
    unittest.main()
