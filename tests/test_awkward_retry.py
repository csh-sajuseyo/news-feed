"""「문장이 어색해요」 전송이 실패하면 같은 단추로 다시 보낼 수 있어야 한다(app.js flagAwkward)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

JS = (Path(__file__).parents[1] / "app" / "web" / "app.js").read_text(encoding="utf-8")


@unittest.skipUnless(shutil.which("node"), "node 없음")
class AwkwardRetry(unittest.TestCase):
    def test_button_stays_usable_only_after_failure(self):
        i = JS.index("async function flagAwkward")
        code = JS[i:JS.index("\n}\n", i) + 3] + """
(async () => {
  const out = [];
  for (const f of [async () => { throw new Error('끊김'); }, async () => ({ ok: false }), async () => ({ ok: true })]) {
    globalThis.fetch = f;
    const b = {};
    await flagAwkward(b, 'x');
    out.push(b.disabled);
  }
  console.log(JSON.stringify(out));
})();"""
        out = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        self.assertEqual(json.loads(out), [False, False, True])


if __name__ == "__main__":
    unittest.main()
