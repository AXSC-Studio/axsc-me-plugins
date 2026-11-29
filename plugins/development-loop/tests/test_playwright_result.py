"""Issue #72：Playwright の結果を、砂場が書かせる場所（vitest と同じ、命令ごとの箱）に書く（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

- AC1：run_oracle() は Playwright を、vitest と同じく、命令ごとの箱の中の結果のファイルに書かせる
  （sandbox_argv に result= と box= を渡し、PLAYWRIGHT_JSON_OUTPUT_NAME がその result を指す）。ランナーはそれを読む
- AC2（macOS だけ）：ランナーの包みを通して本物の Playwright を走らせる。ローカルのページ（page.setContent。ネットに出ない）を
  開く小さな spec で、通る spec は緑、落ちる spec は赤と読む。
  Playwright は、環境変数 PLAYWRIGHT_NODE_MODULES（@playwright/test の入った node_modules のフォルダ）から使う
  （テストはネットから入れない）。macOS でそれが無ければ、飛ばさずに「Playwright が無い」と分かる形で落とす。
  ブラウザは ~/Library/Caches/ms-playwright（か PLAYWRIGHT_BROWSERS_PATH）のものを使う
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
N = 5


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_playwright_result", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


OK_SPEC = """import { test, expect } from '@playwright/test';
test('AC1 local page shows hello', async ({ page }) => {
  await page.setContent('<h1>hello</h1>');
  await expect(page.locator('h1')).toHaveText('hello');
});
"""
BAD_SPEC = """import { test, expect } from '@playwright/test';
test('AC2 local page shows bye', async ({ page }) => {
  await page.setContent('<h1>hello</h1>');
  await expect(page.locator('h1')).toHaveText('bye', { timeout: 1000 });
});
"""
PW_REPORT = {"suites": [{"title": f"issue-{N}-ok.spec.ts", "specs": [{"title": "AC1 local page shows hello",
                                                                       "tests": [{"status": "expected"}]}], "suites": []}],
             "errors": []}


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "work"
        (self.work / ".git").mkdir(parents=True)
        (self.work / "tests/e2e").mkdir(parents=True)
        (self.work / "package.json").write_text('{"name": "pwapp", "private": true}\n')

    def loop(self):
        lp = object.__new__(self.R.Loop)
        lp.c = json.loads(json.dumps(self.R.DEFAULTS))
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.work = lp.app = self.work
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = N
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        return lp


# ---------- AC1：結果のファイルの場所 ----------
class AC1ResultInBox(Base):
    def test_AC1_playwright_result_is_created_in_the_command_box_like_vitest(self):
        (self.work / f"tests/e2e/issue-{N}-ok.spec.ts").write_text(OK_SPEC)
        lp = self.loop()
        seen = []
        real_argv = lp.sandbox_argv

        def spy_argv(argv, *a, **k):
            seen.append({"argv": list(argv), "kw": dict(k)})
            return real_argv(argv, *a, **k)
        lp.sandbox_argv = spy_argv
        calls = []

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            calls.append({"args": args, "env": env or {}})
            out = (env or {}).get("PLAYWRIGHT_JSON_OUTPUT_NAME")
            if out:
                Path(out).parent.mkdir(parents=True, exist_ok=True)
                Path(out).write_text(json.dumps(PW_REPORT))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        lp.sh = fake_sh
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            agg = lp.run_oracle(N)
        pw = [s for s in seen if "playwright" in s["argv"]]
        self.assertEqual(len(pw), 1, f"Playwright を包んで起こしていない：{seen}")
        kw = pw[0]["kw"]
        self.assertIn("result", kw, "Playwright の結果のファイルを、包みに result= で渡していない（砂場の中で書けない）")
        self.assertIn("box", kw, "Playwright の結果を、命令ごとの箱に置いていない")
        result, box = Path(str(kw["result"])), Path(str(kw["box"]))
        self.assertEqual(os.path.realpath(result.parent), os.path.realpath(box), "結果のファイルが箱の直下にない")
        call = [c for c in calls if isinstance(c["args"], list) and "playwright" in c["args"]][0]
        self.assertEqual(os.path.realpath(call["env"].get("PLAYWRIGHT_JSON_OUTPUT_NAME", "")), os.path.realpath(result),
                         "PLAYWRIGHT_JSON_OUTPUT_NAME が、包みに渡した結果のファイルを指していない")
        self.assertNotEqual(os.path.realpath(result.parent), os.path.realpath(lp.jail), "結果を jail の直下に書かせている")
        self.assertEqual((agg["total"], agg["passed"], agg["broken"]), (1, 1, False), f"ランナーが結果を読めていない：{agg}")

    def test_AC1_vitest_and_playwright_use_separate_boxes(self):
        (self.work / f"tests/acceptance/issue-{N}").mkdir(parents=True)
        (self.work / f"tests/acceptance/issue-{N}/a.test.ts").write_text("it('AC3 x', () => {})\n")
        (self.work / f"tests/e2e/issue-{N}-ok.spec.ts").write_text(OK_SPEC)
        lp = self.loop()
        seen = []
        real_argv = lp.sandbox_argv

        def spy_argv(argv, *a, **k):
            seen.append({"argv": list(argv), "kw": dict(k)})
            return real_argv(argv, *a, **k)
        lp.sandbox_argv = spy_argv
        lp.sh = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            lp.run_oracle(N)
        boxes = [os.path.realpath(str(s["kw"].get("box"))) for s in seen if "vitest" in s["argv"] or "playwright" in s["argv"]]
        self.assertEqual(len(boxes), 2, seen)
        self.assertNotEqual(boxes[0], boxes[1], "vitest と Playwright が同じ箱を使っている（命令ごとの箱でない）")


# ---------- AC2：macOS で本物の Playwright ----------
@unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "macOS の sandbox-exec でだけ本当に走らせる")
class AC2RealPlaywrightOnMac(Base):
    def setUp(self):
        super().setUp()
        nm = os.environ.get("PLAYWRIGHT_NODE_MODULES", "")
        if not nm or not (Path(nm) / "@playwright" / "test").is_dir():
            self.fail("Playwright が無い：@playwright/test の入った node_modules のフォルダを、環境変数 PLAYWRIGHT_NODE_MODULES で渡す"
                      f"（いまの値：{nm!r}）。テストはネットから入れない")
        browsers = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / "Library/Caches/ms-playwright")
        if not any(browsers.glob("chromium*")):
            self.fail(f"Playwright のブラウザ（chromium）が無い：{browsers}")
        (self.work / "node_modules").symlink_to(Path(nm).resolve(), target_is_directory=True)

    def run_real(self, specs):
        for name, text in specs.items():
            (self.work / f"tests/e2e/issue-{N}-{name}.spec.ts").write_text(text)
        lp = self.loop()
        return lp.run_oracle(N)

    def test_AC2_passing_spec_reads_green(self):
        agg = self.run_real({"ok": OK_SPEC})
        self.assertFalse(agg["broken"], f"Playwright の結果を読めない（壊れている）：{agg['tail'][-800:]}")
        self.assertEqual((agg["total"], agg["passed"], agg["failed"]), (1, 1, 0), f"{agg}")
        self.assertTrue(any("AC1" in t for t in agg["titles"]), agg["titles"])

    def test_AC2_failing_spec_reads_red(self):
        agg = self.run_real({"ok": OK_SPEC, "bad": BAD_SPEC})
        self.assertFalse(agg["broken"], f"Playwright の結果を読めない（壊れている）：{agg['tail'][-800:]}")
        self.assertEqual((agg["total"], agg["passed"], agg["failed"]), (2, 1, 1), f"{agg}")
        self.assertFalse(any("AC2" in t for t in agg["titles"]), "落ちた spec を通ったと数えた")


if __name__ == "__main__":
    unittest.main()
