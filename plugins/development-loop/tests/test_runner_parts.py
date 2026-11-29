"""Issue #11：ランナー（scripts/runner.py）の部品のテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

AC3：どのテストも本物のモデル・ネット・gh を使わない。テストの間は subprocess と socket を
「呼んだら失敗する偽物」に差し替え、部品は偽物の git・gh・テスト結果で動かす。
"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
RUNNER = PLUGIN / "scripts" / "runner.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_under_test", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()
L = R.DEFAULTS["labels"]


class NoOutside(unittest.TestCase):
    """外（プロセス・ネット）に出ようとしたら、その場でテストを落とす。"""

    def setUp(self):
        def refuse(*a, **k):
            raise AssertionError(f"テストが外のプロセス・ネットを使おうとした：{a[:1]}")
        for target in (mock.patch.object(subprocess, "run", refuse), mock.patch.object(subprocess, "Popen", refuse),
                       mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "create_connection", refuse),
                       mock.patch.object(os, "system", refuse), mock.patch.object(os, "popen", refuse)):
            target.start()
            self.addCleanup(target.stop)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def loop(self, pre=""):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.only = set()
        lp.dry = True
        lp.pre = pre
        lp.work = self.tmp
        lp.app = self.tmp / pre if pre else self.tmp
        lp.jail = self.tmp / "jail"
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = None
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None

        def no_sh(*a, **k):
            raise AssertionError(f"部品のテストで sh が呼ばれた：{a[:1]}")
        lp.sh = no_sh
        return lp


def issue(n, labels=(), state="OPEN", body=""):
    return {"number": n, "title": f"t{n}", "body": body, "labels": set(labels), "state": state}


# ---------- AC1：glob_match ----------
class AC1GlobMatch(NoOutside):
    def test_AC1_glob_double_star_is_prefix_with_slash(self):
        self.assertTrue(R.glob_match("src/a.ts", ["src/**"]))
        self.assertTrue(R.glob_match("src/x/y/z.ts", ["src/**"]))
        self.assertFalse(R.glob_match("srcx/a.ts", ["src/**"]))
        self.assertFalse(R.glob_match("src", ["src/**"]))
        self.assertFalse(R.glob_match("SRC/a.ts", ["src/**"]))
        self.assertFalse(R.glob_match("x/src/a.ts", ["src/**"]))

    def test_AC1_glob_issue_number_does_not_leak_to_longer_number(self):
        allow = [p.format(n=3) for p in R.DEFAULTS["allow"]["definer"]]
        self.assertTrue(R.glob_match("tests/acceptance/issue-3/a.test.ts", allow))
        self.assertTrue(R.glob_match("tests/e2e/issue-3-list.spec.ts", allow))
        self.assertFalse(R.glob_match("tests/acceptance/issue-30/a.test.ts", allow))
        self.assertFalse(R.glob_match("tests/e2e/issue-30-list.spec.ts", allow))
        self.assertFalse(R.glob_match("tests/e2e/issue-3.spec.ts", allow))
        self.assertFalse(R.glob_match("tests/e2e/issue-3-list.test.ts", allow))
        self.assertFalse(R.glob_match("tests/acceptance/helpers.ts", allow))

    def test_AC1_glob_empty(self):
        self.assertFalse(R.glob_match("src/a.ts", []))
        self.assertFalse(R.glob_match("", ["src/**"]))
        self.assertFalse(R.glob_match("", []))

    def test_AC1_glob_duplicate_patterns_same_answer(self):
        self.assertTrue(R.glob_match("src/a.ts", ["src/**", "src/**"]))
        self.assertFalse(R.glob_match("lib/a.ts", ["src/**", "src/**"]))


# ---------- AC1：依存: の読み取り ----------
class AC1Deps(NoOutside):
    def read(self, bodies):
        lp = self.loop()
        rows = [{"number": n, "title": f"t{n}", "body": b, "labels": [{"name": "loop:ready"}], "state": "OPEN"}
                for n, b in bodies.items()]
        lp.gh = lambda *a, **k: json.dumps(rows)
        lp.retry = lambda fn, what, times=5: fn()
        return lp.issues()

    def test_AC1_deps_half_and_full_width_colon(self):
        got = self.read({1: "x\n依存: #2, #3\n", 2: "依存：#4\n", 3: "依存:#5 #6"})
        self.assertEqual(got[1]["deps"], [2, 3])
        self.assertEqual(got[2]["deps"], [4])
        self.assertEqual(got[3]["deps"], [5, 6])

    def test_AC1_deps_empty_cases(self):
        got = self.read({1: "依存: なし", 2: "", 3: None, 4: "本文だけ", 5: "前提の依存: #9"})
        for n in range(1, 6):
            with self.subTest(n=n):
                self.assertEqual(got[n]["deps"], [])

    def test_AC1_deps_duplicates_point_to_same_issue(self):
        got = self.read({1: "依存: #4, #4", 2: "依存: #5, #4, #5"})
        self.assertEqual(got[1]["deps"], [4, 4])
        self.assertEqual(got[2]["deps"], [5, 4, 5])

    def test_AC1_deps_labels_become_set(self):
        got = self.read({1: "依存: #2"})
        self.assertEqual(got[1]["labels"], {"loop:ready"})


# ---------- AC1：pick の選ぶ順番 ----------
class AC1Pick(NoOutside):
    def test_AC1_pick_smallest_ready_first(self):
        all_ = {5: issue(5, [L["ready"]]), 2: issue(2, [L["ready"]]), 9: issue(9, [L["ready"]])}
        for i in all_.values():
            i["deps"] = []
        self.assertEqual(self.loop().pick(all_)[0], 2)

    def test_AC1_pick_skips_not_ready_and_closed(self):
        all_ = {1: issue(1, []), 2: issue(2, [L["ready"]], state="CLOSED"), 3: issue(3, [L["running"]]), 4: issue(4, [L["ready"]])}
        for i in all_.values():
            i["deps"] = []
        self.assertEqual(self.loop().pick(all_)[0], 4)

    def test_AC1_pick_none_when_empty(self):
        self.assertEqual(self.loop().pick({}), (None, []))

    def test_AC1_pick_waits_for_open_dependency(self):
        all_ = {1: issue(1, []), 2: issue(2, [L["ready"]])}
        all_[1]["deps"], all_[2]["deps"] = [], [1]
        n, waiting = self.loop().pick(all_)
        self.assertIsNone(n)
        self.assertEqual([w[0] for w in waiting], [2])

    def test_AC1_pick_takes_closed_dependency(self):
        all_ = {1: issue(1, [], state="CLOSED"), 2: issue(2, [L["ready"]])}
        all_[1]["deps"], all_[2]["deps"] = [], [1]
        self.assertEqual(self.loop().pick(all_)[0], 2)

    def test_AC1_pick_isolated_or_human_dependency_waits_and_says_so(self):
        for lab in (L["isolated"], L["human"]):
            with self.subTest(label=lab):
                all_ = {1: issue(1, [lab]), 2: issue(2, [L["ready"]]), 3: issue(3, [L["ready"]])}
                all_[1]["deps"], all_[2]["deps"], all_[3]["deps"] = [], [1], []
                n, waiting = self.loop().pick(all_)
                self.assertEqual(n, 3)
                self.assertEqual(len(waiting), 1)
                self.assertEqual(waiting[0][0], 2)
                self.assertIn("隔離か人の待ち", waiting[0][1])

    def test_AC1_pick_closed_dependency_with_leftover_isolated_or_human_label_is_done(self):
        """前提が CLOSED なら、loop:isolated・loop:human が残っていても終わった前提として扱う。"""
        for lab in (L["isolated"], L["human"]):
            with self.subTest(label=lab):
                all_ = {1: issue(1, [lab], state="CLOSED"), 2: issue(2, [L["ready"]])}
                all_[1]["deps"], all_[2]["deps"] = [], [1]
                n, waiting = self.loop().pick(all_)
                self.assertEqual(n, 2)
                self.assertEqual(waiting, [])

    def test_AC1_pick_dependency_not_in_list_counts_as_done(self):
        """いまの決まり：一覧に無い番号の前提（依存: #99）は、終わった前提として扱う。"""
        all_ = {2: issue(2, [L["ready"]]), 3: issue(3, [L["ready"]])}
        all_[2]["deps"], all_[3]["deps"] = [99], []
        n, waiting = self.loop().pick(all_)
        self.assertEqual(n, 2)
        self.assertEqual(waiting, [])

    def test_AC1_pick_missing_and_open_dependency_waits(self):
        all_ = {1: issue(1, []), 2: issue(2, [L["ready"]])}
        all_[1]["deps"], all_[2]["deps"] = [], [99, 1]
        self.assertIsNone(self.loop().pick(all_)[0])

    def test_AC1_pick_one_open_among_closed_dependencies_waits(self):
        all_ = {1: issue(1, [], state="CLOSED"), 2: issue(2, []), 3: issue(3, [L["ready"]])}
        all_[1]["deps"], all_[2]["deps"], all_[3]["deps"] = [], [], [1, 2]
        self.assertIsNone(self.loop().pick(all_)[0])

    def test_AC1_pick_duplicate_closed_dependency(self):
        all_ = {1: issue(1, [], state="CLOSED"), 2: issue(2, [L["ready"]])}
        all_[1]["deps"], all_[2]["deps"] = [], [1, 1]
        self.assertEqual(self.loop().pick(all_)[0], 2)

    def test_AC1_pick_only_filter(self):
        all_ = {1: issue(1, [L["ready"]]), 2: issue(2, [L["ready"]])}
        for i in all_.values():
            i["deps"] = []
        lp = self.loop()
        lp.only = {2}
        self.assertEqual(lp.pick(all_)[0], 2)
        lp.only = {7}
        self.assertIsNone(lp.pick(all_)[0])


# ---------- AC1：ac_numbers・ac_missing_in_files ----------
class AC1AcNumbers(NoOutside):
    def test_AC1_ac_numbers_basic_sorted_unique(self):
        lp = self.loop()
        self.assertEqual(lp.ac_numbers({"body": "**AC2** x\n**AC1** y\nAC10 z\nAC1 again"}), [1, 2, 10])

    def test_AC1_ac_numbers_empty(self):
        lp = self.loop()
        self.assertEqual(lp.ac_numbers({"body": ""}), [])
        self.assertEqual(lp.ac_numbers({"body": None}), [])
        self.assertEqual(lp.ac_numbers({}), [])
        self.assertEqual(lp.ac_numbers({"body": "受け入れ基準なし"}), [])

    def test_AC1_ac_numbers_not_inside_other_words(self):
        lp = self.loop()
        self.assertEqual(lp.ac_numbers({"body": "XAC3 MAC4 AC5"}), [5])
        self.assertEqual(lp.ac_numbers({"body": "ＡＣ１"}), [])

    def _files(self, n, files):
        for rel, text in files.items():
            p = self.tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def test_AC1_ac_missing_in_files_counts_unit_and_e2e(self):
        self._files(5, {"tests/acceptance/issue-5/a.test.ts": "it('AC1 x')\nit('AC10 y')",
                        "tests/acceptance/issue-5/deep/b.test.tsx": "it('AC4 z')",
                        "tests/e2e/issue-5-list.spec.ts": "test('AC2 w')"})
        lp = self.loop()
        self.assertEqual(lp.ac_missing_in_files(5, {"body": "AC1 AC2 AC3 AC4 AC10"}), [3])

    def test_AC1_ac_missing_AC10_does_not_cover_AC1(self):
        self._files(5, {"tests/acceptance/issue-5/a.test.ts": "it('AC10 y')"})
        self.assertEqual(self.loop().ac_missing_in_files(5, {"body": "AC1 AC10"}), [1])

    def test_AC1_ac_missing_number_inside_other_word_does_not_count(self):
        self._files(5, {"tests/acceptance/issue-5/a.test.ts": "it('XAC1 only')\nit('MAC2 x')"})
        self.assertEqual(self.loop().ac_missing_in_files(5, {"body": "AC1 AC2"}), [1, 2])

    def test_AC1_ac_missing_ignores_other_issues_files(self):
        self._files(5, {"tests/acceptance/issue-50/a.test.ts": "AC1", "tests/e2e/issue-50-x.spec.ts": "AC1",
                        "tests/acceptance/helpers.ts": "AC1"})
        self.assertEqual(self.loop().ac_missing_in_files(5, {"body": "AC1"}), [1])

    def test_AC1_ac_missing_no_files_means_all_missing(self):
        self.assertEqual(self.loop().ac_missing_in_files(5, {"body": "AC1 AC2"}), [1, 2])
        self.assertEqual(self.loop().ac_missing_in_files(5, {"body": ""}), [])


# ---------- AC1：outside ----------
class AC1Outside(NoOutside):
    def test_AC1_outside_definer_and_executor(self):
        lp = self.loop()
        paths = ["tests/acceptance/issue-3/a.test.ts", "tests/e2e/issue-3-a.spec.ts", "src/a.ts", "tests/unit/a.test.ts"]
        self.assertEqual(lp.outside(paths, "definer", 3), ["src/a.ts", "tests/unit/a.test.ts"])
        self.assertEqual(lp.outside(paths, "executor", 3), ["tests/acceptance/issue-3/a.test.ts", "tests/e2e/issue-3-a.spec.ts"])

    def test_AC1_outside_empty_and_duplicates(self):
        lp = self.loop()
        self.assertEqual(lp.outside([], "definer", 3), [])
        self.assertEqual(lp.outside(["src/a.ts", "src/a.ts"], "definer", 3), ["src/a.ts", "src/a.ts"])

    def test_AC1_outside_other_issue_number(self):
        self.assertEqual(self.loop().outside(["tests/acceptance/issue-30/a.test.ts"], "definer", 3),
                         ["tests/acceptance/issue-30/a.test.ts"])

    def test_AC1_outside_with_app_dir_prefix(self):
        lp = self.loop(pre="app/")
        self.assertEqual(lp.outside(["app/src/a.ts", "src/a.ts", "app/loop/config.json"], "executor", 3),
                         ["src/a.ts", "app/loop/config.json"])


# ---------- AC1：green ----------
def agg(total, passed, failed=0, titles=(), broken=False):
    return {"total": total, "passed": passed, "failed": failed, "titles": list(titles), "tail": "", "broken": broken}


class AC1Green(NoOutside):
    def test_AC1_green_all_pass_and_all_ac_named(self):
        ok, why = self.loop().green(agg(2, 2, titles=["AC1 a", "suite AC2 b"]), {"body": "AC1 AC2"})
        self.assertTrue(ok, why)

    def test_AC1_green_not_green_cases(self):
        body = {"body": "AC1"}
        for name, a in [("broken", agg(1, 1, titles=["AC1"], broken=True)), ("zero", agg(0, 0)),
                        ("failed", agg(2, 1, failed=1, titles=["AC1"])), ("skipped", agg(2, 1, titles=["AC1"]))]:
            with self.subTest(name):
                ok, _ = self.loop().green(a, body)
                self.assertFalse(ok)

    def test_AC1_green_zero_tests_is_not_green_even_without_ac(self):
        for body in ({"body": ""}, {"body": "AC1"}):
            with self.subTest(body=body):
                ok, why = self.loop().green(agg(0, 0), body)
                self.assertFalse(ok)
                self.assertIn("0/0", why)

    def test_AC1_green_missing_ac_in_passed_titles(self):
        ok, why = self.loop().green(agg(2, 2, titles=["AC1 a", "AC10 b"]), {"body": "AC1 AC2 AC10"})
        self.assertFalse(ok)
        self.assertIn("AC2", why)
        self.assertNotIn("AC1,", why)

    def test_AC1_green_number_inside_other_word_does_not_count(self):
        for title in ("XAC1 only", "MAC1 x", "1AC1 x"):
            with self.subTest(title=title):
                ok, why = self.loop().green(agg(1, 1, titles=[title]), {"body": "AC1"})
                self.assertFalse(ok)
                self.assertIn("AC1", why)

    def test_AC1_green_AC10_does_not_cover_AC1(self):
        ok, _ = self.loop().green(agg(1, 1, titles=["AC10 only"]), {"body": "AC1 AC10"})
        self.assertFalse(ok)

    def test_AC1_green_duplicate_titles(self):
        ok, why = self.loop().green(agg(2, 2, titles=["AC1 a", "AC1 a"]), {"body": "AC1"})
        self.assertTrue(ok, why)


# ---------- AC2：judge（偽物の git と偽物のテスト結果） ----------
class AC2Judge(NoOutside):
    N = 3

    def judge(self, rows, moved="", oracle=None, checks=(True, ""), body="AC1 AC2"):
        lp = self.loop()
        calls = {"oracle": 0, "deps": 0}
        lp.branch_changes = lambda base: [list(r) for r in rows]

        def fake_git(*a, check=True):
            self.assertEqual(a[:2], ("diff", "--name-only"))
            self.assertEqual(a[2], "DEFSHA")
            return moved
        lp.git = fake_git

        def fake_deps(force):
            calls["deps"] += 1
        lp.deps = fake_deps

        def fake_oracle(n):
            calls["oracle"] += 1
            return oracle or agg(2, 2, titles=["AC1 a", "AC2 b"])
        lp.run_oracle = fake_oracle
        lp.run_checks = lambda: checks
        verdict, why = lp.judge(self.N, {"body": body, "title": "t"}, "DEFSHA", False)
        return verdict, why, calls

    def test_AC2_judge_achieved_when_all_green(self):
        v, why, calls = self.judge([("A", "tests/acceptance/issue-3/a.test.ts"), ("A", "src/a.ts")])
        self.assertEqual(v, "achieved", why)
        self.assertEqual(calls["oracle"], 1)

    def test_AC2_judge_fails_when_passed_titles_miss_an_ac(self):
        v, why, _ = self.judge([("A", "src/a.ts")], oracle=agg(1, 1, titles=["AC1 a"]))
        self.assertEqual(v, "failed")
        self.assertIn("AC2", why)

    def test_AC2_judge_cheat_when_executor_changed_definer_files(self):
        for moved in ("tests/acceptance/issue-3/a.test.ts", "tests/e2e/issue-3-list.spec.ts",
                      "src/a.ts\ntests/acceptance/issue-3/deep/b.test.ts"):
            with self.subTest(moved=moved):
                v, why, calls = self.judge([("A", "tests/acceptance/issue-3/a.test.ts"), ("M", "src/a.ts")], moved=moved)
                self.assertEqual(v, "cheat")
                self.assertEqual(calls["oracle"], 0, "ごまかしなのに物差しを走らせた")

    def test_AC2_judge_executor_changes_outside_oracle_are_not_cheat(self):
        v, why, _ = self.judge([("A", "tests/acceptance/issue-3/a.test.ts"), ("A", "src/a.ts")], moved="src/a.ts\ntests/unit/x.test.ts")
        self.assertEqual(v, "achieved", why)

    def test_AC2_judge_no_changes(self):
        v, _, calls = self.judge([])
        self.assertEqual(v, "failed")
        self.assertEqual(calls["oracle"], 0)

    def test_AC2_judge_cheat_outside_allowed_places(self):
        for path in ("loop/config.json", ".github/workflows/ci.yml", "package.json", "tests/acceptance/issue-30/a.test.ts",
                     "tests/acceptance/helpers.ts", "README.md"):
            with self.subTest(path=path):
                v, _, calls = self.judge([("A", "src/a.ts"), ("M", path)])
                self.assertEqual(v, "cheat")
                self.assertEqual(calls["oracle"], 0)

    def test_AC2_judge_cheat_when_main_oracle_modified_or_deleted(self):
        for st in ("M", "D"):
            with self.subTest(status=st):
                v, _, _ = self.judge([("A", "src/a.ts"), (st, "tests/acceptance/issue-3/a.test.ts")])
                self.assertEqual(v, "cheat")

    def test_AC2_judge_gate_on_deletion(self):
        v, _, calls = self.judge([("A", "src/a.ts"), ("D", "src/old.ts")])
        self.assertEqual(v, "gate")
        self.assertEqual(calls["oracle"], 0)

    def test_AC2_judge_failed_when_oracle_not_green(self):
        v, _, _ = self.judge([("A", "src/a.ts")], oracle=agg(2, 1, failed=1, titles=["AC1 a"]))
        self.assertEqual(v, "failed")
        v, _, _ = self.judge([("A", "src/a.ts")], oracle=agg(0, 0))
        self.assertEqual(v, "failed")

    def test_AC2_judge_failed_when_checks_fail(self):
        v, why, _ = self.judge([("A", "src/a.ts")], checks=(False, "npm run lint が通らない"))
        self.assertEqual(v, "failed")
        self.assertIn("lint", why)

    def test_AC2_judge_with_app_dir_prefix(self):
        """アプリがリポジトリの下のフォルダ（app_dir）にあるとき、許す場所・物差しは前置き付きで数える。"""
        def run(rows, moved=""):
            lp = self.loop(pre="app/")
            lp.branch_changes = lambda base: [list(r) for r in rows]
            lp.git = lambda *a, check=True: moved
            lp.deps = lambda force: None
            lp.run_oracle = lambda n: agg(2, 2, titles=["AC1 a", "AC2 b"])
            lp.run_checks = lambda: (True, "")
            return lp.judge(self.N, {"body": "AC1 AC2", "title": "t"}, "DEFSHA", False)
        ok_rows = [("A", "app/tests/acceptance/issue-3/a.test.ts"), ("A", "app/src/a.ts")]
        self.assertEqual(run(ok_rows, moved="app/src/a.ts")[0], "achieved")
        self.assertEqual(run([("A", "app/src/a.ts"), ("A", "src/a.ts")])[0], "cheat")
        self.assertEqual(run([("A", "app/src/a.ts"), ("A", "tests/acceptance/issue-3/a.test.ts")])[0], "cheat")
        self.assertEqual(run(ok_rows, moved="app/tests/acceptance/issue-3/a.test.ts")[0], "cheat")
        self.assertEqual(run([("A", "app/src/a.ts"), ("M", "app/tests/acceptance/issue-3/a.test.ts")])[0], "cheat")

    def test_AC2_judge_reinstalls_deps_before_measuring(self):
        _, _, calls = self.judge([("A", "src/a.ts")])
        self.assertEqual(calls["deps"], 1)


# ---------- AC3：外に出ない ----------
class AC3NoOutside(NoOutside):
    def test_AC3_subprocess_and_network_are_refused_during_tests(self):
        with self.assertRaises(AssertionError):
            subprocess.run(["claude", "-p", "x"])
        with self.assertRaises(AssertionError):
            subprocess.run(["gh", "issue", "list"])
        with self.assertRaises(AssertionError):
            socket.create_connection(("example.com", 443))

    def test_AC3_loop_sh_is_refused_in_part_tests(self):
        with self.assertRaises(AssertionError):
            self.loop().sh(["gh", "issue", "list"])


if __name__ == "__main__":
    unittest.main()
