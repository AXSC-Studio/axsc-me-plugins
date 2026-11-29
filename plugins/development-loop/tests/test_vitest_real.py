"""Issue #79：本物の vitest を、ランナーの砂場の包み（run_sandboxed・run_oracle）を通して走らせ、テストを全部数える。
テストのファイルは集めたのにテストが1件も登録されなかったら、緑でも赤でもなく「壊れている」と読む（標準ライブラリの unittest だけ）。

走らせ方：VITEST_NODE_MODULES=<vitest の入った node_modules> python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

- AC1（macOS だけ）：小さな TypeScript のテスト（AC の番号を名前に入れる）で、通る1件は numPassedTests=1・緑、落ちる1件は赤
- AC2：「ファイルは集めたが0件」（success: true・numTotalTests: 0・そのファイルは status: passed で assertionResults が空。
  本物の1周で出た形）は「壊れている」。理由には、そのファイルの名前と、テストが登録されなかったことを書く
  - 本物の1周と同じ形の JSON を返す偽物で（どの OS でも）
  - macOS では本物の vitest で（中が空の describe だけのファイルは、この形の答えになる）
- AC3：本物の vitest は環境変数 VITEST_NODE_MODULES（vitest の入った node_modules のフォルダ）から使う（テストはネットから入れない）。
  macOS でそれが無ければ、飛ばさずに「vitest が無い」で落ちる。Linux（CI）では、本物を使うテストを飛ばす
  テストの node_modules は、作業のフォルダの中の本物のフォルダにし、中身を1つずつ symlink にする
  （vitest は設定のファイルを node_modules/.vite-temp に組み立てるので、node_modules ごと外への symlink にすると書けない）
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
N = 5
REAL = sys.platform == "darwin" and shutil.which("sandbox-exec") is not None
CONFIG = ('import { defineConfig } from "vitest/config";\n'
          'export default defineConfig({ test: { environment: "node", include: ["tests/**/*.test.ts"], '
          'exclude: ["tests/e2e/**", "node_modules/**"], passWithNoTests: true } });\n')
OK_TEST = 'import { it, expect } from "vitest";\nit("AC1 adds two numbers", () => { expect(1 + 1).toBe(2); });\n'
BAD_TEST = 'import { it, expect } from "vitest";\nit("AC2 is wrong on purpose", () => { expect(1 + 1).toBe(3); });\n'
EMPTY_TEST = 'import { describe } from "vitest";\ndescribe("AC3 nothing registered", () => {});\n'
EMPTY_REPORT = {"numTotalTestSuites": 1, "numPassedTestSuites": 1, "numTotalTests": 0, "numPassedTests": 0, "numFailedTests": 0,
                "success": True, "testResults": [{"name": "", "status": "passed", "message": "", "assertionResults": []}]}
NO_TESTS_WORDS = ("登録", "1件も", "0件", "0 件")


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_vitest_real", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = self.tmp / "work"
        (self.work / ".git").mkdir(parents=True)
        (self.work / f"tests/acceptance/issue-{N}").mkdir(parents=True)
        (self.work / "package.json").write_text('{"name": "vt", "private": true, "type": "module"}\n')
        (self.work / "vitest.config.ts").write_text(CONFIG)

    def loop(self):
        lp = object.__new__(self.R.Loop)
        lp.c = json.loads(json.dumps(self.R.DEFAULTS))
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.work = lp.app = self.work
        lp.jail = Path(tempfile.mkdtemp(prefix="loop-home-", dir=str(lp.state)))   # ランナーと同じく loop/state の中
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = N
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        return lp

    def put_tests(self, files):
        for name, text in files.items():
            (self.work / f"tests/acceptance/issue-{N}/{name}").write_text(text)

    def assertNoTestsIsBroken(self, agg, file_name):
        self.assertTrue(agg["broken"], f"ファイルは集めたが0件なのに「壊れている」にしない：{agg}")
        ok, why = self.loop().green(agg, {"body": "AC3"})
        self.assertFalse(ok)
        text = why + "\n" + agg.get("tail", "")
        self.assertIn(file_name, text, f"理由にファイルの名前（{file_name}）が無い：{text[-400:]}")
        self.assertTrue(any(w in text for w in NO_TESTS_WORDS), f"理由に、テストが登録されなかったことが書いていない：{text[-400:]}")


# ---------- AC2：本物の1周と同じ形の答え（偽物の vitest。どの OS でも） ----------
class AC2NoTestsRegisteredFake(Base):
    def run_with_report(self, report, file_name):
        self.put_tests({file_name: EMPTY_TEST})
        lp = self.loop()
        rep = json.loads(json.dumps(report))
        rep["testResults"][0]["name"] = str(self.work / f"tests/acceptance/issue-{N}/{file_name}")

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            out = next((a.split("=", 1)[1] for a in args if isinstance(a, str) and a.startswith("--outputFile=")), None)
            if out:
                Path(out).write_text(json.dumps(rep))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        lp.sh = fake_sh
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            return lp.run_oracle(N)

    def test_AC2_file_collected_but_no_tests_is_broken(self):
        agg = self.run_with_report(EMPTY_REPORT, "weekend.test.ts")
        self.assertNoTestsIsBroken(agg, "weekend.test.ts")

    def run_with_answer(self, report, returncode, stderr):
        self.put_tests({"ok.test.ts": OK_TEST})
        lp = self.loop()

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            out = next((a.split("=", 1)[1] for a in args if isinstance(a, str) and a.startswith("--outputFile=")), None)
            if out and report is not None:
                Path(out).write_text(json.dumps(report))
            return types.SimpleNamespace(returncode=returncode, stdout="", stderr=stderr)
        lp.sh = fake_sh
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            return lp.run_oracle(N)

    def test_AC2_unhandled_error_with_no_tests_is_broken(self):
        """本物の1周の形：vitest が一時フォルダを作れず「Unhandled Error」・終了コード 1・テスト0件。「壊れている」と読む。"""
        err = ("Vitest caught 1 unhandled error during the test run.\n"
               "Error: EPERM: operation not permitted, mkdir '/tmp/ebDYvgRNDCSCF_EB7xhpH/ssr'\n Tests  no tests\n")
        for name, report in (("ファイルは集めたが空", {**EMPTY_REPORT, "success": False}),
                             ("ファイルも無い", {"numTotalTestSuites": 0, "numTotalTests": 0, "success": False, "testResults": []}),
                             ("結果のファイルが無い", None)):
            with self.subTest(case=name):
                self.setUp()
                agg = self.run_with_answer(json.loads(json.dumps(report)) if report else None, 1, err)
                self.assertTrue(agg["broken"], f"Unhandled Error・終了コード 1・0件なのに「壊れている」にしない：{agg}")
                ok, why = self.loop().green(agg, {"body": "AC1"})
                self.assertFalse(ok)

    def test_AC2_nonzero_exit_with_no_tests_is_broken(self):
        agg = self.run_with_answer({"numTotalTestSuites": 1, "numTotalTests": 0, "success": True, "testResults": []}, 1, "")
        self.assertTrue(agg["broken"], f"終了コードが 0 でなく0件なのに「壊れている」にしない：{agg}")

    def test_AC2_one_empty_file_among_good_ones_is_broken(self):
        rep = json.loads(json.dumps(EMPTY_REPORT))
        good = {"name": str(self.work / f"tests/acceptance/issue-{N}/ok.test.ts"), "status": "passed", "message": "",
                "assertionResults": [{"status": "passed", "title": "AC1 adds two numbers", "fullName": "AC1 adds two numbers"}]}
        rep["testResults"].append(good)
        rep.update(numTotalTestSuites=2, numTotalTests=1, numPassedTests=1)
        self.put_tests({"ok.test.ts": OK_TEST})
        agg = self.run_with_report(rep, "empty.test.ts")
        self.assertNoTestsIsBroken(agg, "empty.test.ts")


# ---------- AC1：一時フォルダ（どの OS でも） ----------
class AC1TmpdirForSandbox(Base):
    """本物の1周では jail が対象のリポジトリの loop/state の中、つまり HOME の下にあった。
    safe_env は値に本物の HOME を含む変数を落とすので、箱の TMPDIR・HOME まで落ち、vitest は /tmp を使って砂場に断られた。"""

    def test_AC1_safe_env_gives_box_tmpdir_even_when_jail_is_under_home(self):
        lp = self.loop()
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):     # jail（self.tmp/repo/loop/state/…）が HOME の下
            env = lp.safe_env()
            roots = lp.write_roots()
        for key in ("TMPDIR", "HOME"):
            with self.subTest(key=key):
                self.assertIn(key, env, f"jail が HOME の下だと、safe_env が {key} を落とす（vitest は /tmp を使い、砂場に断られる）")
                self.assertTrue(any(os.path.realpath(env[key]).startswith(r) for r in roots),
                                f"{key}={env.get(key)} が、包みの中で書ける場所（{roots}）の外")

    def test_AC1_safe_env_gives_box_tmpdir_without_tmpdir_in_environment(self):
        lp = self.loop()
        base = {k: v for k, v in os.environ.items() if k not in ("TMPDIR", "TMP", "TEMP")}
        with mock.patch.dict(os.environ, base, clear=True):
            env = lp.safe_env()
            roots = lp.write_roots()
        self.assertIn("TMPDIR", env)
        self.assertTrue(any(os.path.realpath(env["TMPDIR"]).startswith(r) for r in roots), env.get("TMPDIR"))


# ---------- AC1・AC2：macOS で本物の vitest ----------
@unittest.skipUnless(REAL, "macOS の sandbox-exec でだけ本物の vitest を走らせる")
class RealVitestOnMac(Base):
    def setUp(self):
        super().setUp()
        nm = os.environ.get("VITEST_NODE_MODULES", "")
        if not nm or not (Path(nm) / "vitest" / "package.json").is_file():
            self.fail("vitest が無い：vitest の入った node_modules のフォルダを、環境変数 VITEST_NODE_MODULES で渡す"
                      f"（いまの値：{nm!r}）。テストはネットから入れない")
        nmd = self.work / "node_modules"
        nmd.mkdir()
        for e in os.listdir(nm):
            (nmd / e).symlink_to((Path(nm) / e).resolve())

    def test_AC1_run_sandboxed_counts_the_passing_test(self):
        self.put_tests({"ok.test.ts": OK_TEST})
        lp = self.loop()
        r = lp.run_sandboxed(["npx", "--no-install", "vitest", "run", f"tests/acceptance/issue-{N}/", "--reporter=json"],
                             cwd=str(self.work), env=lp.safe_env(), timeout=300)
        m = re.search(r"\{\s*\"numTotalTestSuites\".*\}\s*$", r.stdout, re.S)
        self.assertIsNotNone(m, f"vitest の JSON が出ていない：{(r.stdout + r.stderr)[-800:]}")
        d = json.loads(m.group(0))
        self.assertEqual((d["numTotalTests"], d["numPassedTests"]), (1, 1),
                         f"包みの中の vitest がテストを数えない：{ {k: d.get(k) for k in ('numTotalTestSuites', 'numTotalTests', 'numPassedTests')} }")

    def test_AC1_run_oracle_reads_passing_as_green(self):
        self.put_tests({"ok.test.ts": OK_TEST})
        agg = self.loop().run_oracle(N)
        self.assertEqual((agg["total"], agg["passed"], agg["failed"], agg["broken"]), (1, 1, 0, False), f"{agg}")
        self.assertTrue(any("AC1" in t for t in agg["titles"]), agg["titles"])

    def test_AC1_run_oracle_reads_failing_as_red(self):
        self.put_tests({"ok.test.ts": OK_TEST, "bad.test.ts": BAD_TEST})
        agg = self.loop().run_oracle(N)
        self.assertEqual((agg["total"], agg["passed"], agg["failed"], agg["broken"]), (2, 1, 1, False), f"{agg}")
        self.assertFalse(any("AC2" in t for t in agg["titles"]), "落ちたテストを通ったと数えた")

    def test_AC1_run_oracle_counts_when_jail_is_under_home(self):
        """本物の1周と同じく jail が HOME の下にあっても、包みの中の vitest がテストを数える。"""
        self.put_tests({"ok.test.ts": OK_TEST})
        lp = self.loop()
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            agg = lp.run_oracle(N)
        self.assertEqual((agg["total"], agg["passed"], agg["broken"]), (1, 1, False),
                         f"jail が HOME の下だと、包みの中の vitest がテストを数えない：{agg['tail'][-600:]}")

    def test_AC1_run_oracle_counts_without_tmpdir_in_environment(self):
        """ランナーを起こした環境に TMPDIR・TMP・TEMP が無くても（launchd など）、包みの中の vitest がテストを数える。"""
        self.put_tests({"ok.test.ts": OK_TEST})
        lp = self.loop()
        base = {k: v for k, v in os.environ.items() if k not in ("TMPDIR", "TMP", "TEMP")}
        with mock.patch.dict(os.environ, base, clear=True):
            agg = lp.run_oracle(N)
        self.assertEqual((agg["total"], agg["passed"], agg["broken"]), (1, 1, False), f"{agg['tail'][-600:]}")

    def test_AC2_real_vitest_file_with_no_tests_is_broken(self):
        self.put_tests({"empty.test.ts": EMPTY_TEST})
        agg = self.loop().run_oracle(N)
        self.assertNoTestsIsBroken(agg, "empty.test.ts")


if __name__ == "__main__":
    unittest.main()
