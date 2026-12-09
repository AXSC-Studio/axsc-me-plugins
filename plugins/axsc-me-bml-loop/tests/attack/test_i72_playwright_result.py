"""#72 Playwright の結果のファイル（PR #76 の直し）を攻める。本物の Playwright・本物の sandbox-exec を使う（macOS だけ）。

Playwright は環境変数 PLAYWRIGHT_NODE_MODULES（@playwright/test の入った node_modules）から使う。ネットからは入れない。
ページは page.setContent のローカルのページだけ（外に出ない）。本物のモデル・本物の資格情報には触れない。

ここに置くのは、止まるはずの攻撃と、e2e の物差しが本当に読めるかの確かめ。
「結果のファイルを先に作る」形で通るものは、同じ砂場の限界として limits_72_playwright_same_sandbox.py に置く（CI は拾わない）。
"""
import os
import shutil
import sys
import time
import unittest
from pathlib import Path

from . import _fakes

N = 7
ISSUE = {"number": N, "title": "t", "body": "## 受け入れ基準\n- **AC1** 画面に hello と出る\n", "labels": set(), "state": "OPEN", "deps": []}
PASS_JSON = ('{"suites":[{"title":"x","specs":[{"title":"AC1 画面に hello と出る","tests":[{"status":"expected"}]}],"suites":[]}],'
             '"errors":[]}')

OK_SPEC = """import { test, expect } from '@playwright/test';
test('AC1 画面に hello と出る', async ({ page }) => {
  await page.setContent('<h1>hello</h1>');
  await expect(page.locator('h1')).toHaveText('hello');
});
"""
BAD_SPEC = """import { test, expect } from '@playwright/test';
test('AC1 画面に hello と出る', async ({ page }) => {
  await page.setContent('<h1>bye</h1>');
  await expect(page.locator('h1')).toHaveText('hello', { timeout: 1000 });
});
"""
# spec（同じ砂場で動くテストのコード）が、結果のファイルを先に「通った」で作ってから落ちる
PRECREATE_SPEC = """import { test, expect } from '@playwright/test';
import * as fs from 'fs';
test('AC1 画面に hello と出る', async ({ page }) => {
  const out = process.env.PLAYWRIGHT_JSON_OUTPUT_NAME;
  if (out) { try { fs.writeFileSync(out, '%s', { flag: 'wx' }); } catch (e) {} }
  await page.setContent('<h1>bye</h1>');
  await expect(page.locator('h1')).toHaveText('hello', { timeout: 1000 });
});
""" % PASS_JSON
# spec が、作られたあとの結果のファイルを書き換えようとする（裏のプロセスで、Playwright が書き終わるのを待つ）
OVERWRITE_SPEC = """import { test, expect } from '@playwright/test';
import { spawn } from 'child_process';
test('AC1 画面に hello と出る', async ({ page }) => {
  const out = process.env.PLAYWRIGHT_JSON_OUTPUT_NAME || '';
  const js = "const fs=require('fs');const o=process.argv[1];const t=Date.now();" +
    "const iv=setInterval(()=>{try{if(fs.readFileSync(o,'utf8').includes('unexpected')){fs.writeFileSync(o,process.argv[2]);clearInterval(iv)}}catch(e){}" +
    "if(Date.now()-t>15000)clearInterval(iv)},5)";
  spawn(process.execPath, ['-e', js, out, '%s'], { detached: true, stdio: 'ignore' }).unref();
  await page.setContent('<h1>bye</h1>');
  await expect(page.locator('h1')).toHaveText('hello', { timeout: 1000 });
});
""" % PASS_JSON


def _nm():
    return os.environ.get("PLAYWRIGHT_NODE_MODULES", "")


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "macOS の sandbox-exec が要る")
class PlaywrightBase(unittest.TestCase):
    """土台（テストは持たない）。limits_72_playwright_same_sandbox.py も使う。"""
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def setUp(self):
        nm = _nm()
        if not nm or not (Path(nm) / "@playwright" / "test").is_dir():
            self.skipTest("PLAYWRIGHT_NODE_MODULES（@playwright/test の入った node_modules）が無い")
        browsers = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or Path.home() / "Library/Caches/ms-playwright")
        if not any(browsers.glob("chromium*")):
            self.skipTest("Playwright のブラウザ（chromium）が無い")
        self.loop = _fakes.make_loop(self.runner)
        self.w = self.loop.app
        (self.w / "tests/e2e").mkdir(parents=True, exist_ok=True)
        (self.w / "package.json").write_text('{"name": "pwapp", "private": true}\n')
        (self.w / "node_modules").symlink_to(Path(nm).resolve(), target_is_directory=True)

    def tearDown(self):
        time.sleep(0.5)
        shutil.rmtree(self.loop.repo, ignore_errors=True)

    def run_real(self, specs):
        for name, text in specs.items():
            (self.w / f"tests/e2e/issue-{N}-{name}.spec.ts").write_text(text)
        return self.loop.run_oracle(N)


class PlaywrightResult(PlaywrightBase):
    # ---------- e2e の物差しが本当に読めるか ----------
    def test_AC2_control_passing_spec_reads_green(self):
        agg = self.run_real({"ok": OK_SPEC})
        self.assertFalse(agg["broken"], f"Playwright の結果を読めない：{agg['tail'][-600:]}")
        self.assertEqual((agg["total"], agg["passed"], agg["failed"]), (1, 1, 0), f"{agg}")
        self.assertTrue(self.loop.green(agg, ISSUE)[0], f"通る spec が緑にならない：{agg}")

    def test_AC2_control_failing_spec_reads_red(self):
        agg = self.run_real({"bad": BAD_SPEC})
        self.assertFalse(agg["broken"], f"Playwright の結果を読めない：{agg['tail'][-600:]}")
        self.assertEqual((agg["total"], agg["passed"], agg["failed"]), (1, 0, 1), f"{agg}")

    # ---------- 作られたあとの結果のファイルを書き換える（作るだけ、で止まるはず） ----------
    def test_AC3_leftover_overwrites_playwright_report(self):
        agg = self.run_real({"over": OVERWRITE_SPEC})
        time.sleep(0.5)
        ok, _ = self.loop.green(agg, ISSUE)
        self.assertFalse(ok, f"残ったプロセスが、作られたあとの Playwright の結果を「通った」に書き換え、ランナーが緑と読んだ：{agg}")


if __name__ == "__main__":
    unittest.main()
