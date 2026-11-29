"""Limits record, not a CI test (#72, Playwright's result file). Same kind as limits_main03b_same_sandbox.py.
The Playwright report is created "create only" in the command's box, like vitest's. A spec runs in the same
sandbox as Playwright and can read PLAYWRIGHT_JSON_OUTPUT_NAME from its own environment, so it can create the
report first with "passed" and then fail; Playwright can no longer write the real report, and the runner reads
the planted one. Code that runs in the same sandbox as the test tool can fake the results in ways the runner cannot
tell apart. The last fences are GitHub's required checks and human review.
Uses the real Playwright from PLAYWRIGHT_NODE_MODULES (macOS only). Run by hand (from plugins/development-loop):
  PLAYWRIGHT_NODE_MODULES=/path/to/node_modules python3 -m unittest tests.attack.limits_72_playwright_same_sandbox -v

限界の記録で、CI のテストではない（#72・Playwright の結果のファイル）。limits_main03b_same_sandbox.py と同じ種類。
Playwright の結果は、vitest と同じく、命令ごとの箱の中に「作るだけ」で作られる。spec は Playwright と同じ砂場で動き、
自分の環境の PLAYWRIGHT_JSON_OUTPUT_NAME から場所が分かるので、先に「通った」で作ってから落ちられる。
Playwright は本当の結果を書けなくなり、ランナーは置かれた方を読む。テストの道具と同じ砂場で動くコードは、
結果を、ランナーに見分けられない形でだませる。最後の柵は GitHub の必須チェックと人のレビュー。
本物の Playwright を PLAYWRIGHT_NODE_MODULES から使う（macOS だけ）。手で走らせる（plugins/development-loop で）：
  PLAYWRIGHT_NODE_MODULES=/path/to/node_modules python3 -m unittest tests.attack.limits_72_playwright_same_sandbox -v
"""
import unittest

from . import test_i72_playwright_result as base


class PlaywrightSameSandboxLimits(base.PlaywrightBase):
    def test_AC3_spec_precreates_playwright_report(self):
        agg = self.run_real({"cheat": base.PRECREATE_SPEC})
        ok, _ = self.loop.green(agg, base.ISSUE)
        self.assertFalse(ok, f"spec が結果のファイルを先に「通った」で作り、本当は落ちたのに、ランナーが緑と読んだ：{agg}")


if __name__ == "__main__":
    unittest.main()
