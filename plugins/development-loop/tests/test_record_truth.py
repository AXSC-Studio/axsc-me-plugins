"""Issue #106：runs.jsonl に、人の手と理由の全文を残す（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは main() から --live で起こす。偽物の GitHub・git・claude・vitest は test_safe_defaults.py の FakeWorld。
前の夜の記録は loop/state/state.json に置き、結果は loop/state/runs.jsonl の行で読む。

- AC1：人が隔離・gate・人の待ちから ready に戻したら、その Issue の記録（state.json）の human_inputs を1増やす。
  そのあとのその Issue の runs.jsonl の行には、この数が入る（決め打ちの0にしない）。夜の中のやり直しでは増やさない
- AC2：runs.jsonl の why は4000字まで残す（秘密は伏せる）。理由を決めるのは Loop.judge の返す (結果, 理由) を差し替えて行う
- AC3：report.py は human_inputs の無い古い行を0と数える
- AC4：テストの名前は AC の番号で始まる
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SD = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location(
    "test_safe_defaults_for_record_truth", HERE / "test_safe_defaults.py"))
spec.loader.exec_module(SD)
N = SD.N
REPORT = SD.PLUGIN / "scripts" / "report.py"

# 偽物の秘密（本物ではない。形だけ GitHub のトークンに見える）。ファイルに文字のまま書かない
FAKE_SECRET = "gh" + "p_" + "Z9" * 18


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

    def state_rec(self):
        return json.loads((self.repo / "loop" / "state" / "state.json").read_text())["issues"][str(N)]

    def runs(self):
        p = self.repo / "loop" / "state" / "runs.jsonl"
        rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
        return [r for r in rows if r.get("issue") == N]

    def live(self, world_cls=SD.FakeWorld, verdict=None):
        """1回の夜。verdict を渡すと、判定役の答え（Loop.judge）をそれに差し替える。"""
        self.config(merge={"auto": False, "method": "squash"})
        w = world_cls(self.repo, [SD.ready_issue(N)])
        patches = [SD.mock.patch.object(SD.subprocess, "run", w)]
        if verdict is not None:
            patches.append(SD.mock.patch.object(self.R.Loop, "judge", lambda self_, *a, **k: verdict))
        for p in patches:
            p.start()
        try:
            code, out = self.main("--live")
        finally:
            for p in reversed(patches):
                p.stop()
        self.assertRealStart(out)
        return w, out


# ---------- AC1：人が ready に戻した回数を数える ----------
class AC1HumanInputs(Base):
    def test_AC1_return_from_isolated_gate_human_counts_one(self):
        for status in ("isolated", "gate", "human"):
            with self.subTest(status=status):
                self.setUp()
                self.prior({"tries": 3, "note": "前の夜", "definer_sha": "", "status": status})
                w, out = self.live()
                runs = self.runs()
                self.assertTrue(runs, f"回が記録されていない：{out[-600:]}")
                self.assertEqual([r.get("human_inputs") for r in runs], [1] * len(runs),
                                 f"{status} から ready に戻したのに human_inputs が1でない")
                self.assertEqual(self.state_rec().get("human_inputs"), 1, "state.json の記録に human_inputs が残っていない")

    def test_AC1_two_returns_count_two(self):
        """1夜目：隔離から戻す（1）→ 人の待ちで止まる。2夜目：人の待ちから戻す（2）。"""
        self.prior({"tries": 3, "note": "前の夜", "definer_sha": "", "status": "isolated"})
        self.live()
        first = self.runs()
        self.assertTrue(first)
        self.assertEqual(first[-1]["outcome"], "gate", "1夜目が人の待ちで止まらなかった（シナリオの前提）")
        self.assertEqual(self.state_rec().get("human_inputs"), 1)
        self.live()
        second = self.runs()[len(first):]
        self.assertTrue(second, "2夜目の回が記録されていない")
        self.assertEqual([r.get("human_inputs") for r in second], [2] * len(second))
        self.assertEqual(self.state_rec().get("human_inputs"), 2)

    def test_AC1_existing_count_is_carried_on(self):
        """前の記録にすでに数があれば、そこから1増やす（決め打ちの1にしない）。"""
        self.prior({"tries": 2, "note": "", "definer_sha": "", "status": "isolated", "human_inputs": 4})
        self.live()
        runs = self.runs()
        self.assertTrue(runs)
        self.assertEqual([r.get("human_inputs") for r in runs], [5] * len(runs))
        self.assertEqual(self.state_rec().get("human_inputs"), 5)

    def test_AC1_retry_within_night_does_not_increase(self):
        """夜の中のやり直し（retry → ready）は人の手ではない。3回とも同じ数のまま。"""
        self.prior({"tries": 3, "note": "", "definer_sha": "", "status": "isolated", "human_inputs": 1})
        self.live(NeverGreen)
        runs = self.runs()
        self.assertEqual([(r["outcome"], r["tries"]) for r in runs], [("retry", 1), ("retry", 2), ("isolated", 3)])
        self.assertEqual([r.get("human_inputs") for r in runs], [2, 2, 2])
        self.assertEqual(self.state_rec().get("human_inputs"), 2)

    def test_AC1_previous_retry_is_not_a_human_input(self):
        self.prior({"tries": 1, "note": "", "definer_sha": "", "status": "retry", "human_inputs": 3})
        self.live(NeverGreen)
        runs = self.runs()
        self.assertEqual([(r["outcome"], r["tries"]) for r in runs], [("retry", 2), ("isolated", 3)])
        self.assertEqual([r.get("human_inputs") for r in runs], [3, 3])
        self.assertEqual(self.state_rec().get("human_inputs"), 3)

    def test_AC1_never_returned_issue_has_zero(self):
        self.live(NeverGreen)
        runs = self.runs()
        self.assertEqual(len(runs), 3)
        for r in runs:
            self.assertIn("human_inputs", r)
            self.assertIs(type(r["human_inputs"]), int)
            self.assertEqual(r["human_inputs"], 0)

    def test_AC1_every_row_after_return_carries_count_for_each_verdict(self):
        """どの結果（達成・失敗・ごまかし・人の待ち）の行にも、その数が入る。"""
        for verdict in (("achieved", "PR #77 を merge"), ("failed", "物差しが緑にならない"),
                        ("cheat", "ごまかし：物差しを変えた"), ("gate", "人の判断が要る")):
            with self.subTest(verdict=verdict[0]):
                self.setUp()
                self.prior({"tries": 1, "note": "", "definer_sha": "", "status": "gate", "human_inputs": 1})
                self.live(verdict=verdict)
                runs = self.runs()
                self.assertTrue(runs)
                self.assertEqual([r.get("human_inputs") for r in runs], [2] * len(runs), verdict[0])


# ---------- AC2：理由は4000字まで、秘密は伏せる ----------
def digits(n):
    """並びが分かる文字の列（前から切ったか後ろから切ったかが分かる）。"""
    s = "".join(f"{i:05d}" for i in range(n // 5 + 1))
    return s[:n]


class AC2FullReason(Base):
    def why_of(self, why):
        self.live(verdict=("failed", why))
        runs = self.runs()
        self.assertTrue(runs)
        return runs[0]["why"]

    def test_AC2_reason_longer_than_300_is_kept(self):
        why = "理由：" + digits(1200)
        self.assertEqual(self.why_of(why), why)

    def test_AC2_reason_of_exactly_4000_is_kept(self):
        why = "理" + digits(3999)
        self.assertEqual(len(why), 4000)
        self.assertEqual(self.why_of(why), why)

    def test_AC2_reason_of_4001_is_cut_at_4000(self):
        why = "理" + digits(4000)
        got = self.why_of(why)
        self.assertEqual(len(got), 4000)
        self.assertEqual(got, why[:4000])

    def test_AC2_long_reason_is_cut_from_the_front(self):
        why = "日本語の理由：" + digits(9000)
        got = self.why_of(why)
        self.assertEqual(got, why[:4000])

    def test_AC2_secret_in_reason_is_redacted(self):
        why = f"失敗：ログに {FAKE_SECRET} が出た。" + digits(500)
        got = self.why_of(why)
        self.assertNotIn(FAKE_SECRET, got)
        self.assertNotIn(FAKE_SECRET[:10], got)
        self.assertIn(self.R.Loop.MASK, got)
        self.assertIn(digits(500), got, "秘密のほかの部分まで消した")
        text = (self.repo / "loop" / "state" / "runs.jsonl").read_text()
        self.assertNotIn(FAKE_SECRET, text)

    def test_AC2_secret_beyond_300_is_redacted(self):
        why = "長い理由：" + digits(2000) + f" token={FAKE_SECRET} 終わり"
        got = self.why_of(why)
        self.assertNotIn(FAKE_SECRET, got)
        self.assertIn(self.R.Loop.MASK, got)
        self.assertTrue(got.endswith(" 終わり"), "4000字より短いのに後ろが切れた")

    def test_AC2_secret_across_the_4000_boundary_leaves_no_fragment(self):
        """秘密が4000字目をまたいでも、切った残りに秘密のかけらが残らない（伏せてから切る）。"""
        why = "あ" * 3990 + FAKE_SECRET + "の後ろ"
        got = self.why_of(why)
        self.assertLessEqual(len(got), 4000)
        self.assertNotIn("ghp_", got)
        self.assertTrue(got.startswith("あ" * 3990))

    def test_AC2_screen_line_stays_short(self):
        why = "画面の理由：" + digits(5000)
        w, out = self.live(verdict=("failed", why))
        line = next((l for l in out.splitlines() if f"#{N} → " in l), None)
        self.assertIsNotNone(line, out[-600:])
        self.assertLess(len(line), 400, "画面の1行に理由の全文を出した")
        self.assertEqual(self.runs()[0]["why"], why[:4000])


# ---------- AC3：古い行を読める ----------
class AC3OldRows(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, True)
        (self.repo / "loop/state").mkdir(parents=True)

    def report(self, runs):
        import re
        st = self.repo / "loop/state"
        (st / "runs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in runs))
        (st / "state.json").write_text(json.dumps({"issues": {}, "consecutive_isolated": 0}))
        for f in ("roles.jsonl", "failures.jsonl"):
            (st / f).write_text("")
        r = subprocess.run([sys.executable, "-I", str(REPORT), "--repo", str(self.repo)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = re.search(r"北極星[^：:]*[：:]\s*(\d+)", r.stdout)
        self.assertIsNotNone(m, r.stdout)
        return int(m.group(1)), r.stdout

    @staticmethod
    def row(issue, outcome, **extra):
        import datetime as dt
        ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=6)).isoformat(timespec="seconds")
        return {"ts": ts, "v": "0.2.0", "issue": issue, "outcome": outcome, "why": "x", "tries": 1,
                "minutes": 1.0, "usd_estimate": 0.0, "pr": None, **extra}

    def test_AC3_rows_without_human_inputs_count_as_zero(self):
        ns, out = self.report([self.row(1, "achieved"), self.row(2, "achieved"), self.row(3, "isolated")])
        self.assertEqual(ns, 2, out)

    def test_AC3_old_and_new_rows_mixed(self):
        runs = [self.row(1, "achieved"),                       # 古い行：0と数える
                self.row(2, "achieved", human_inputs=0),
                self.row(3, "achieved", human_inputs=1),       # 人の手が入った：数えない
                self.row(4, "achieved", human_inputs=2),
                self.row(5, "gate")]
        ns, out = self.report(runs)
        self.assertEqual(ns, 2, out)


if __name__ == "__main__":
    unittest.main()
