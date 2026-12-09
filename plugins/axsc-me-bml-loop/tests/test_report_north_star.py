"""Issue #23 の約束「達成していない回（隔離・人の待ち・ごまかし・失敗）を、北極星の数（人なしで達成した数）に数えない」の
テスト（標準ライブラリの unittest だけ）。強制している場所は scripts/report.py。

走らせ方：python3 -m unittest discover -s plugins/axsc-me-bml-loop/tests -p "test_*.py" -v

一時フォルダに、ランナーが書くのと同じ形の loop/state/runs.jsonl（と state.json・roles.jsonl・failures.jsonl）を置き、
本物の report.py を子のプロセスで走らせて、「北極星（この7日、人の介入0で達成）：N」の N を読む。
runs.jsonl の1行の形は、runner.py の finish() が書くもの：
  {"ts", "v", "issue", "outcome", "why", "tries", "human_inputs", "minutes", "usd_estimate", "pr"}
outcome は achieved・gate（人の待ち）・isolated（隔離。ごまかしも隔離になる）・retry（失敗してやり直し）。
"""
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
REPORT = PLUGIN / "scripts" / "report.py"
NOW = dt.datetime.now(dt.timezone.utc)


def ts(days_ago=0.0):
    return (NOW - dt.timedelta(days=days_ago)).isoformat(timespec="seconds")


def run(issue, outcome, days_ago=0.5, human_inputs=0, why=""):
    return {"ts": ts(days_ago), "v": "0.3.0", "issue": issue, "outcome": outcome, "why": why, "tries": 1,
            "human_inputs": human_inputs, "minutes": 3.0, "usd_estimate": 0.1, "pr": None}


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, True)
        (self.repo / "loop/state").mkdir(parents=True)

    def report(self, runs, issues=None):
        st = self.repo / "loop/state"
        (st / "runs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in runs))
        (st / "state.json").write_text(json.dumps({"issues": issues or {str(r["issue"]): {"tries": 1, "status": r["outcome"]} for r in runs},
                                                   "consecutive_isolated": 0}, ensure_ascii=False))
        (st / "roles.jsonl").write_text("")
        (st / "failures.jsonl").write_text("")
        r = subprocess.run([sys.executable, "-I", str(REPORT), "--repo", str(self.repo)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = re.search(r"北極星[^：:]*[：:]\s*(\d+)", r.stdout)
        self.assertIsNotNone(m, f"北極星の行が無い：\n{r.stdout}")
        return int(m.group(1)), r.stdout


NOT_ACHIEVED = {
    "isolated（隔離）": "isolated",
    "gate（人の待ち）": "gate",
    "retry（失敗してやり直し）": "retry",
    "cheat（ごまかし）": "cheat",
    "failed（失敗）": "failed",
    "ready（STOP で戻した）": "ready",
}


class NorthStarCountsOnlyAchieved(Base):
    def test_mixed_runs_count_only_achieved_without_human(self):
        runs = [
            run(1, "achieved"), run(2, "achieved", days_ago=2),
            run(3, "isolated", why="ごまかし：物差しを変えた"), run(4, "gate"), run(5, "retry"),
            run(6, "cheat"), run(7, "failed"), run(8, "ready"),
            run(9, "achieved", human_inputs=1),      # 人が手を入れた達成は数えない
            run(10, "achieved", days_ago=8),          # 7日より前は数えない
        ]
        ns, out = self.report(runs)
        self.assertEqual(ns, 2, out)

    def test_each_not_achieved_outcome_alone_is_zero(self):
        for name, outcome in NOT_ACHIEVED.items():
            with self.subTest(outcome=name):
                self.setUp()
                ns, out = self.report([run(1, outcome), run(2, outcome, days_ago=1)])
                self.assertEqual(ns, 0, f"{name} を北極星に数えた：\n{out}")

    def test_isolated_after_achieved_in_same_week_keeps_only_the_achieved_run(self):
        """同じ Issue で、やり直し（retry）・隔離のあとに達成した。数えるのは達成の1回だけ。"""
        runs = [run(1, "retry", days_ago=3), run(1, "isolated", days_ago=2), run(1, "achieved", days_ago=1)]
        ns, out = self.report(runs)
        self.assertEqual(ns, 1, out)

    def test_achieved_with_any_human_input_is_not_counted(self):
        for h in (1, 2, 5):
            with self.subTest(human_inputs=h):
                self.setUp()
                ns, out = self.report([run(1, "achieved", human_inputs=h), run(2, "achieved")])
                self.assertEqual(ns, 1, out)

    def test_old_achieved_is_not_counted(self):
        ns, out = self.report([run(1, "achieved", days_ago=7.5), run(2, "achieved", days_ago=30), run(3, "achieved", days_ago=6.5)])
        self.assertEqual(ns, 1, out)

    def test_outcome_text_must_match_exactly(self):
        """達成に似た言葉（"achieved?"・"Achieved"・"not achieved"・"achieved-later"）は数えない。"""
        runs = [run(i, o) for i, o in enumerate(("achieved?", "Achieved", "not achieved", "achieved-later", " achieved"), start=1)]
        ns, out = self.report(runs)
        self.assertEqual(ns, 0, out)

    def test_no_runs_is_zero(self):
        ns, out = self.report([])
        self.assertEqual(ns, 0, out)


if __name__ == "__main__":
    unittest.main()
