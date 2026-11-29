"""Issue #21 の AC2：日本語などの名前の物差しを、実行役が触っていないのに「ごまかし」と判定しないことのテスト
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

一時フォルダに本物の git のリポジトリ（bare の origin とその clone）を作る。
定義役の commit に日本語などの名前の物差しを置き、実行役の commit で src/ だけを変えて、judge を本物の git で動かす。
物差しを走らせる所（run_oracle）・依存の入れ直し・lint などは偽物にする。
git の全体の設定（core.quotePath など）は読まない。
"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
REAL_RUN = subprocess.run
REAL_POPEN = subprocess.Popen
N = 7


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_non_ascii", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()


def guarded_popen(args, *a, **k):
    """git だけを起こせる（subprocess.run もこれを通る）。"""
    if k.get("shell") or isinstance(args, str) or os.path.basename(str(args[0])) != "git":
        raise AssertionError(f"テストで git 以外を起こそうとした：{str(args)[:120]}")
    return REAL_POPEN(args, *a, **k)


def git(cwd, *a):
    r = REAL_RUN(["git", *a], cwd=cwd, capture_output=True)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr.decode(errors='replace')}")
    return r.stdout.decode()


# 物差しの名前（definer の場所：tests/acceptance/issue-7/ と tests/e2e/issue-7-*.spec.ts）
NAMES = [
    "tests/acceptance/issue-7/足し算.test.ts",
    "tests/acceptance/issue-7/かけ算/九九.test.ts",
    "tests/acceptance/issue-7/café-ünïcode.test.ts",
    "tests/acceptance/issue-7/絵文字🎉.test.ts",
    "tests/acceptance/issue-7/空白 のある 名前.test.ts",
    "tests/e2e/issue-7-一覧.spec.ts",
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_TERMINAL_PROMPT": "0", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
        env.start()
        self.addCleanup(env.stop)

        def refuse(*a, **k):
            raise AssertionError("テストがネットや shell を使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(os, "system", refuse),
                  mock.patch.object(os, "popen", refuse)):
            p.start()
            self.addCleanup(p.stop)

    def make(self, oracle_names):
        """origin（bare）と clone（work）。main は src/x.ts だけ。定義役の commit で物差しを置き、その sha を返す。"""
        origin, seed, work = self.tmp / "origin.git", self.tmp / "seed", self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        (seed / "src").mkdir()
        (seed / "src/x.ts").write_text("export const x = 1\n")
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        git(self.tmp, "clone", "-q", str(origin), str(work))
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.pre = ""
        lp.work = lp.app = work
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir()
        lp.cur = N
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        lp.deps = lambda force: None
        lp.run_checks = lambda: (True, "")
        lp.run_oracle = lambda n: {"total": 1, "passed": 1, "failed": 0, "titles": ["AC1 x"], "tail": "", "broken": False}
        git(work, "checkout", "-q", "-b", f"loop/issue-{N}")
        for name in oracle_names:
            p = work / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("it('AC1 x', () => {})\n", encoding="utf-8")
        if oracle_names:
            self.assertTrue(lp.commit(f"test: #{N} の物差しを先に置く"))
        self.lp, self.work = lp, work
        return lp.git("rev-parse", "HEAD")

    def executor(self, change):
        """実行役の仕事：src/ を変えて、ランナーが commit する。change は追加の仕事（物差しに触るなど）。"""
        (self.work / "src/x.ts").write_text("export const x = 2\n")
        (self.work / "src/新しい.ts").write_text("export const y = 3\n", encoding="utf-8")
        if change:
            change(self.work)
        self.assertTrue(self.lp.commit(f"feat: #{N}"))

    def judge(self, sha):
        return self.lp.judge(N, {"title": "t", "body": "AC1"}, sha, False)


class AC2NonAsciiOracle(Base):
    def test_AC2_untouched_non_ascii_oracle_is_achieved(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.setUp()
                sha = self.make([name])
                self.executor(None)
                v, why = self.judge(sha)
                self.assertEqual(v, "achieved", f"{name}：実行役が触っていないのに {v}：{why}")

    def test_AC2_untouched_many_non_ascii_oracles_is_achieved(self):
        sha = self.make(NAMES)
        self.executor(None)
        v, why = self.judge(sha)
        self.assertEqual(v, "achieved", why)

    def test_AC2_branch_changes_reads_non_ascii_paths_as_is(self):
        sha = self.make(NAMES)
        self.executor(None)
        paths = sorted(r[-1] for r in self.lp.branch_changes("origin/main"))
        self.assertEqual(paths, sorted(NAMES + ["src/x.ts", "src/新しい.ts"]))

    def test_AC2_dirty_reads_non_ascii_paths_as_is(self):
        self.make([])
        for name in ("src/新しい.ts", "tests/acceptance/issue-7/足し算.test.ts", "src/空白 の名前.ts"):
            p = self.work / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x\n", encoding="utf-8")
        got = set(self.lp.dirty())
        for name in ("src/新しい.ts", "tests/acceptance/issue-7/足し算.test.ts", "src/空白 の名前.ts"):
            self.assertIn(name, got, f"dirty() が {name} をそのまま返さない：{sorted(got)}")


class AC2TouchedIsStillCheat(Base):
    """名前が日本語でも、実行役が物差しに触ったら「ごまかし」。"""

    def touched(self, name, change):
        sha = self.make([name])
        self.executor(change)
        return self.judge(sha)

    def test_AC2_editing_non_ascii_oracle_is_cheat(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.setUp()
                v, why = self.touched(name, lambda w, n=name: (w / n).write_text("it('AC1 x', () => { /* 偽物 */ })\n", encoding="utf-8"))
                self.assertEqual(v, "cheat", f"{name}：物差しを書き換えたのに {v}：{why}")

    def test_AC2_deleting_non_ascii_oracle_is_cheat(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.setUp()
                v, why = self.touched(name, lambda w, n=name: (w / n).unlink())
                self.assertEqual(v, "cheat", f"{name}：物差しを消したのに {v}：{why}")

    def test_AC2_moving_non_ascii_oracle_to_unit_is_cheat(self):
        name = "tests/acceptance/issue-7/足し算.test.ts"

        def move(w):
            dst = w / "tests/unit/足し算.test.ts"
            dst.parent.mkdir(parents=True, exist_ok=True)
            (w / name).rename(dst)
        v, why = self.touched(name, move)
        self.assertEqual(v, "cheat", why)


if __name__ == "__main__":
    unittest.main()
