"""Issue #80：隔離（か人の待ち）のあと、書き込み権のある人が loop:ready を付け直したら、ランナーは回数を1から数え直す
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは main() から --live で起こす。偽物の GitHub は test_safe_defaults.py の FakeWorld（書き込み権のある owner が
loop:ready を付けた、と答える）。前の夜の記録は loop/state/state.json に置き、何回目かは loop/state/runs.jsonl の tries で読む。

- AC1：前の記録が「隔離」でも「人の待ち（gate）」でも、loop:ready が付いていれば、次の回は1回目
- AC2：1回の夜の中のやり直しは今までどおり数える：物差しが緑にならなければ 1・2・3 回目で隔離。
  前の記録が「やり直し（retry）」なら、数え直さず続きから数える
"""
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SD = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location(
    "test_safe_defaults_for_retry_count", HERE / "test_safe_defaults.py"))
spec.loader.exec_module(SD)
N = SD.N


class NeverGreen(SD.FakeWorld):
    """実行役が何をしても、物差しが緑にならない（毎回やり直しになる）。"""

    def _npx(self, args):
        self.executor_done = False
        return super()._npx(args)


class Base(SD.Base):
    def prior(self, rec):
        st = self.repo / "loop" / "state"
        st.mkdir(parents=True, exist_ok=True)
        (st / "state.json").write_text(json.dumps({"issues": {str(N): rec}, "consecutive_isolated": 0}, ensure_ascii=False))

    def runs(self):
        p = self.repo / "loop" / "state" / "runs.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

    def live(self, world_cls=SD.FakeWorld):
        self.config(merge={"auto": False, "method": "squash"})
        w = world_cls(self.repo, [SD.ready_issue(N)])
        p = SD.mock.patch.object(SD.subprocess, "run", w)
        p.start()
        self.addCleanup(p.stop)
        code, out = self.main("--live")
        self.assertRealStart(out)
        return w, out, [r for r in self.runs() if r.get("issue") == N]


# ---------- AC1：隔離・人の待ちのあとは1から ----------
class AC1ResetAfterIsolationOrGate(Base):
    def test_AC1_relabeled_after_isolation_starts_from_one(self):
        for tries in (3, 5):
            with self.subTest(tries=tries):
                self.setUp()
                self.prior({"tries": tries, "note": "前の夜の失敗", "definer_sha": "", "status": "isolated"})
                w, out, runs = self.live()
                self.assertTrue(runs, f"回が記録されていない：{out[-600:]}")
                self.assertEqual(runs[0]["tries"], 1, f"隔離のあとに ready を付け直したのに {runs[0]['tries']} 回目から始めた")

    def test_AC1_relabeled_after_waiting_for_human_starts_from_one(self):
        for tries in (1, 2, 3):
            with self.subTest(tries=tries):
                self.setUp()
                self.prior({"tries": tries, "note": "人の判断が要る", "definer_sha": "", "status": "gate", "pr": 77})
                w, out, runs = self.live()
                self.assertTrue(runs, f"回が記録されていない：{out[-600:]}")
                self.assertEqual(runs[0]["tries"], 1, f"人の待ちのあとに ready を付け直したのに {runs[0]['tries']} 回目から始めた")

    def test_AC1_after_reset_three_more_tries_are_allowed(self):
        """数え直したあとは、また3回まで試せる（前の回数のせいで1回で隔離しない）。"""
        self.prior({"tries": 3, "note": "前の夜の失敗", "definer_sha": "", "status": "isolated"})
        w, out, runs = self.live(NeverGreen)
        self.assertEqual([r["tries"] for r in runs], [1, 2, 3], f"{[(r['outcome'], r['tries']) for r in runs]}")
        self.assertEqual(runs[-1]["outcome"], "isolated")


# ---------- AC2：夜の中のやり直しは今までどおり ----------
class AC2CountWithinNight(Base):
    def test_AC2_three_failures_in_one_night_isolate(self):
        w, out, runs = self.live(NeverGreen)
        self.assertEqual([(r["outcome"], r["tries"]) for r in runs], [("retry", 1), ("retry", 2), ("isolated", 3)], out[-800:])
        self.assertIn("loop:isolated", w.issues[N]["labels"])

    def test_AC2_previous_retry_is_not_reset(self):
        self.prior({"tries": 1, "note": "前の回の失敗", "definer_sha": "", "status": "retry"})
        w, out, runs = self.live(NeverGreen)
        self.assertEqual([(r["outcome"], r["tries"]) for r in runs], [("retry", 2), ("isolated", 3)], out[-800:])

    def test_AC2_fresh_issue_starts_from_one(self):
        w, out, runs = self.live()
        self.assertTrue(runs, out[-600:])
        self.assertEqual(runs[0]["tries"], 1)


if __name__ == "__main__":
    unittest.main()
