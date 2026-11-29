"""Issue #16：受け入れ基準の番号（AC4 と AC4b を別に数える）と、許可の場所の `*` のテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーの部品（ac_numbers・ac_missing_in_files・green・judge・glob_match・outside）を、偽物の git と
偽物のテスト結果で確かめる。テストの間は subprocess とソケットを「呼んだら落ちる偽物」に差し替える。
番号の持ち方（数・文字など）には寄りかからず、「いくつあるか」と、ランナーが出す理由の文で数える。
"""
import importlib.util
import json
import re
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
    spec = importlib.util.spec_from_file_location("develonica_runner_ac_ids", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()


def label(x):
    """ランナーが返す番号を `AC4`・`AC4b` の形にそろえる（数でも文字でもよい）。"""
    s = str(x)
    return s if s.startswith("AC") else "AC" + s


def mentions(text, ac):
    """理由の文に、その番号がちょうど出てくるか（AC4 を探して AC4b・AC40 に当たらない）。"""
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(ac)}(?![A-Za-z0-9])", text) is not None


def agg(titles, total=None, failed=0, broken=False):
    t = len(titles) if total is None else total
    return {"total": t, "passed": t - failed, "failed": failed, "titles": list(titles), "tail": "", "broken": broken}


class Base(unittest.TestCase):
    def setUp(self):
        def refuse(*a, **k):
            raise AssertionError(f"テストが外のプロセス・ネットを使おうとした：{a[:1]}")
        for p in (mock.patch.object(subprocess, "run", refuse), mock.patch.object(subprocess, "Popen", refuse),
                  mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "create_connection", refuse)):
            p.start()
            self.addCleanup(p.stop)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def loop(self, pre=""):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.only = set()
        lp.pre = pre
        lp.work = self.tmp
        lp.app = self.tmp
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

    def oracle(self, n, files):
        for rel, text in files.items():
            p = self.tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")


# ---------- AC1：AC＋数字＋小文字1つ ----------
class AC1Ids(Base):
    def count(self, body):
        return len(self.loop().ac_numbers({"body": body}))

    def test_AC1_AC4_and_AC4b_are_two_criteria(self):
        self.assertEqual(self.count("- **AC4** x\n- **AC4b** y\n"), 2)

    def test_AC1_mixed_list(self):
        self.assertEqual(self.count("AC1 AC2 AC4 AC4b AC10"), 5)
        self.assertEqual(self.count("AC4b"), 1)
        self.assertEqual(self.count("AC4a AC4b AC4"), 3)

    def test_AC1_duplicates_count_once(self):
        self.assertEqual(self.count("AC4 AC4"), 1)
        self.assertEqual(self.count("AC4b x AC4b y"), 1)
        self.assertEqual(self.count("AC4 AC4b AC4 AC4b"), 2)

    def test_AC1_labels_read_back(self):
        got = sorted(label(x) for x in self.loop().ac_numbers({"body": "**AC4b** y\n**AC4** x\n**AC1** z"}))
        self.assertEqual(sorted(got), ["AC1", "AC4", "AC4b"])

    def test_AC1_not_inside_other_words(self):
        self.assertEqual(self.count("XAC4b MAC4 AC5"), 1)
        self.assertEqual(self.count(""), 0)


# ---------- AC2：AC4b は AC4 を満たさない・その逆も ----------
class AC2Green(Base):
    def test_AC2_AC4b_test_does_not_satisfy_AC4(self):
        ok, why = self.loop().green(agg(["AC4b 監査役は外に書けない"]), {"body": "AC4 AC4b"})
        self.assertFalse(ok)
        self.assertTrue(mentions(why, "AC4"), why)
        self.assertFalse(mentions(why, "AC4b"), why)

    def test_AC2_AC4_test_does_not_satisfy_AC4b(self):
        ok, why = self.loop().green(agg(["AC4 パムは書けない"]), {"body": "AC4 AC4b"})
        self.assertFalse(ok)
        self.assertTrue(mentions(why, "AC4b"), why)
        self.assertFalse(mentions(why, "AC4"), why)

    def test_AC2_AC40_does_not_satisfy_AC4(self):
        for title in ("AC40 x", "AC41b x"):
            with self.subTest(title=title):
                ok, why = self.loop().green(agg([title]), {"body": "AC4"})
                self.assertFalse(ok)
                self.assertTrue(mentions(why, "AC4"), why)

    def test_AC2_both_named_is_green(self):
        ok, why = self.loop().green(agg(["AC4 x", "suite AC4b y"]), {"body": "AC4 AC4b"})
        self.assertTrue(ok, why)

    def test_AC2_ac_missing_in_files_separates_AC4_and_AC4b(self):
        self.oracle(7, {"tests/acceptance/issue-7/a.test.ts": "it('AC4b x')\nit('AC40 y')"})
        miss = [label(m) for m in self.loop().ac_missing_in_files(7, {"body": "AC4 AC4b"})]
        self.assertEqual(miss, ["AC4"])

    def test_AC2_ac_missing_in_files_AC4_only(self):
        self.oracle(7, {"tests/e2e/issue-7-a.spec.ts": "test('AC4 x')"})
        miss = [label(m) for m in self.loop().ac_missing_in_files(7, {"body": "AC4 AC4b"})]
        self.assertEqual(miss, ["AC4b"])

    def test_AC2_ac_missing_in_files_both_present(self):
        self.oracle(7, {"tests/acceptance/issue-7/a.test.ts": "it('AC4 x')\nit('AC4b y')"})
        self.assertEqual(self.loop().ac_missing_in_files(7, {"body": "AC4 AC4b"}), [])


# ---------- AC3：判定は不合格 ----------
class AC3Judge(Base):
    N = 3

    def judge(self, titles, body="AC1 AC4 AC4b"):
        lp = self.loop()
        lp.branch_changes = lambda base: [["A", f"tests/acceptance/issue-{self.N}/a.test.ts"], ["A", "src/a.ts"]]
        lp.git = lambda *a, check=True: "src/a.ts"
        lp.deps = lambda force: None
        lp.run_oracle = lambda n: agg(titles)
        lp.run_checks = lambda: (True, "")
        return lp.judge(self.N, {"body": body, "title": "t"}, "DEFSHA", False)

    def test_AC3_only_AC4b_passed_is_failed(self):
        v, why = self.judge(["AC1 a", "AC4b b"])
        self.assertEqual(v, "failed")
        self.assertTrue(mentions(why, "AC4"), why)

    def test_AC3_only_AC4_passed_is_failed(self):
        v, why = self.judge(["AC1 a", "AC4 b"])
        self.assertEqual(v, "failed")
        self.assertTrue(mentions(why, "AC4b"), why)

    def test_AC3_both_passed_is_achieved(self):
        v, why = self.judge(["AC1 a", "AC4 b", "AC4b c"])
        self.assertEqual(v, "achieved", why)


# ---------- AC4：`*` は `/` をまたがない ----------
class AC4Glob(Base):
    def definer_allow(self, n=3):
        return [p.format(n=n) for p in R.DEFAULTS["allow"]["definer"]]

    def test_AC4_star_matches_inside_one_folder(self):
        allow = self.definer_allow()
        self.assertTrue(R.glob_match("tests/e2e/issue-3-a.spec.ts", allow))
        self.assertTrue(R.glob_match("tests/e2e/issue-3-list-view.spec.ts", allow))

    def test_AC4_star_does_not_cross_slash(self):
        allow = self.definer_allow()
        for p in ("tests/e2e/issue-3-x/deep/a.spec.ts", "tests/e2e/issue-3-x/a.spec.ts", "tests/e2e/issue-3-/a.spec.ts"):
            with self.subTest(path=p):
                self.assertFalse(R.glob_match(p, allow))
        self.assertFalse(R.glob_match("src/a/b.ts", ["src/*.ts"]))
        self.assertTrue(R.glob_match("src/b.ts", ["src/*.ts"]))

    def test_AC4_double_star_still_crosses_slash(self):
        self.assertTrue(R.glob_match("src/a/b/c.ts", ["src/**"]))
        self.assertTrue(R.glob_match("tests/acceptance/issue-3/deep/x/a.test.ts", self.definer_allow()))
        self.assertTrue(R.glob_match("src/x/y.ts", ["src/**/*.ts"]))

    def test_AC4_outside_reports_deep_e2e_file(self):
        p = "tests/e2e/issue-3-x/deep/a.spec.ts"
        self.assertEqual(self.loop().outside([p, "tests/e2e/issue-3-a.spec.ts"], "definer", 3), [p])

    def test_AC4_judge_treats_deep_e2e_file_as_outside(self):
        lp = self.loop()
        lp.branch_changes = lambda base: [["A", "tests/e2e/issue-3-x/deep/a.spec.ts"], ["A", "src/a.ts"]]
        lp.git = lambda *a, check=True: ""
        lp.deps = lambda force: None
        lp.run_oracle = lambda n: agg(["AC1 a"])
        lp.run_checks = lambda: (True, "")
        v, why = lp.judge(3, {"body": "AC1", "title": "t"}, "DEFSHA", False)
        self.assertEqual(v, "cheat", why)


if __name__ == "__main__":
    unittest.main()
