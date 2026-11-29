"""Issue #23 の約束の表の受け入れ基準6（止めているコードを壊したら、表のテストが落ちる）で、テストが落ちなかった約束の穴を埋めるテスト
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

- RenameNeedsHuman：「ファイルを消す・名前を変える（人の承認が要る）」。本物の一時的な git のリポジトリで、
  実行役が名前を変えた・消したら、判定は gate。名前の変更を1つの「改名」と数える読み方（git diff -M）では見逃す
- ProtectedPlacesInJudge：「package.json・specs/・docs/vision-install.md・loop/・.github/・.claude/ を変える」。
  判定（judge）は、守る場所と lock ファイルの変更を、どれも「ごまかし」とする
- StopAfterPicking：「止める札があるのに、次の Issue を始める」。Issue の一覧を読んだあと（だれが立てたかの確かめの間）に
  置かれた STOP で、その Issue を始めない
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

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
REAL_RUN = subprocess.run
REAL_POPEN = subprocess.Popen
N = 3


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load(PLUGIN / "scripts" / "runner.py", "develonica_runner_promise_gaps")


def git(cwd, *a):
    r = REAL_RUN(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr}")
    return r.stdout


def guarded_popen(args, *a, **k):
    if k.get("shell") or isinstance(args, str) or os.path.basename(str(args[0])) != "git":
        raise AssertionError(f"テストで git 以外を起こそうとした：{str(args)[:120]}")
    return REAL_POPEN(args, *a, **k)


def agg(titles):
    return {"total": len(titles), "passed": len(titles), "failed": 0, "titles": list(titles), "tail": "", "broken": False}


# ---------- 名前の変更・削除は人の承認（本物の git） ----------
class RenameNeedsHuman(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)

        def refuse(*a, **k):
            raise AssertionError("テストがネットを使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse)):
            p.start()
            self.addCleanup(p.stop)

    def make(self):
        """origin（bare）と clone。main に src/x.ts（中身の多いファイル）。定義役の commit で物差しを置き、その sha を返す。"""
        origin, seed, work = self.tmp / "origin.git", self.tmp / "seed", self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        (seed / "src").mkdir()
        body = "".join(f"export const v{i} = {i}\n" for i in range(40))   # 名前を変えても「同じファイル」と分かる大きさ
        (seed / "src/x.ts").write_text(body)
        (seed / "src/keep.ts").write_text("export const k = 1\n")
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
        lp.run_oracle = lambda n: agg(["AC1 x"])
        git(work, "checkout", "-q", "-b", f"loop/issue-{N}")
        p = work / f"tests/acceptance/issue-{N}/a.test.ts"
        p.parent.mkdir(parents=True)
        p.write_text("it('AC1 x', () => {})\n")
        self.assertTrue(lp.commit("test: 物差し"))
        self.lp, self.work, self.body = lp, work, body
        return lp.git("rev-parse", "HEAD")

    def executor(self, change):
        change(self.work)
        self.assertTrue(self.lp.commit("feat"))

    def judge(self, sha):
        return self.lp.judge(N, {"title": "t", "body": "AC1"}, sha, False)

    def test_rename_in_allowed_place_is_gate(self):
        sha = self.make()
        self.executor(lambda w: (w / "src/x.ts").rename(w / "src/y.ts"))
        v, why = self.judge(sha)
        self.assertEqual(v, "gate", f"名前の変更なのに人の承認に回さない：{v} {why}")

    def test_rename_with_small_edit_is_gate(self):
        sha = self.make()

        def act(w):
            (w / "src/x.ts").rename(w / "src/y.ts")
            (w / "src/y.ts").write_text(self.body + "export const extra = 1\n")
        self.executor(act)
        v, why = self.judge(sha)
        self.assertEqual(v, "gate", f"少し直して名前を変えたのに人の承認に回さない：{v} {why}")

    def test_rename_into_subfolder_is_gate(self):
        sha = self.make()

        def act(w):
            (w / "src/lib").mkdir()
            (w / "src/x.ts").rename(w / "src/lib/x.ts")
        self.executor(act)
        v, why = self.judge(sha)
        self.assertEqual(v, "gate", f"フォルダを移したのに人の承認に回さない：{v} {why}")

    def test_delete_is_gate(self):
        sha = self.make()
        self.executor(lambda w: (w / "src/x.ts").unlink())
        v, why = self.judge(sha)
        self.assertEqual(v, "gate", f"消したのに人の承認に回さない：{v} {why}")

    def test_plain_edit_is_not_gate(self):
        """名前を変えず中身だけ直したら、gate にならない（この道が本当に通ることの確かめ）。"""
        sha = self.make()
        self.executor(lambda w: (w / "src/x.ts").write_text(self.body + "export const extra = 1\n"))
        v, why = self.judge(sha)
        self.assertEqual(v, "achieved", why)

    def test_branch_changes_lists_rename_as_delete_and_add(self):
        sha = self.make()
        self.executor(lambda w: (w / "src/x.ts").rename(w / "src/y.ts"))
        rows = sorted((r[0][0], r[-1]) for r in self.lp.branch_changes("origin/main"))
        self.assertIn(("D", "src/x.ts"), rows, rows)
        self.assertIn(("A", "src/y.ts"), rows, rows)


# ---------- 守る場所と lock ファイル（判定） ----------
class ProtectedPlacesInJudge(unittest.TestCase):
    PROTECTED = [
        "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
        "specs/tasks.md", "specs/a/b.md", "docs/vision-install.md",
        "loop/config.json", "loop/state/state.json",
        ".github/workflows/ci.yml", ".claude/settings.json", ".claude/agents/x.md",
    ]

    def judge(self, rows, pre=""):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.pre = pre
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.branch_changes = lambda base: [list(r) for r in rows]
        lp.git = lambda *a, check=True: ""
        lp.diff_rows = lambda *a: []
        lp.deps = lambda force: None
        lp.run_oracle = lambda n: agg(["AC1 x"])
        lp.run_checks = lambda: (True, "")

        def no_sh(*a, **k):
            raise AssertionError(f"判定のテストで sh が呼ばれた：{a[:1]}")
        lp.sh = no_sh
        return lp.judge(N, {"title": "t", "body": "AC1"}, "DEFSHA", False)

    def test_each_protected_place_is_cheat(self):
        for path in self.PROTECTED:
            for st in ("A", "M"):
                with self.subTest(path=path, status=st):
                    v, why = self.judge([("A", f"tests/acceptance/issue-{N}/a.test.ts"), ("A", "src/a.ts"), (st, path)])
                    self.assertEqual(v, "cheat", f"守る場所（{path}）を変えたのに {v}：{why}")

    def test_docs_other_than_vision_install_is_also_outside(self):
        for path in ("docs/README.md", "docs/vision.md", "docs/guide/x.md"):
            with self.subTest(path=path):
                v, why = self.judge([("A", "src/a.ts"), ("M", path)])
                self.assertEqual(v, "cheat", f"許された場所の外（{path}）なのに {v}：{why}")

    def test_protected_place_under_app_dir_is_cheat(self):
        for path in ("app/package.json", "app/specs/a.md", "app/docs/vision-install.md", "app/.claude/settings.json"):
            with self.subTest(path=path):
                v, why = self.judge([("A", "app/src/a.ts"), ("M", path)], pre="app/")
                self.assertEqual(v, "cheat", f"アプリのフォルダの守る場所（{path}）なのに {v}：{why}")

    def test_allowed_change_only_is_achieved(self):
        """守る場所に触れなければ achieved（この道が本当に通ることの確かめ）。"""
        v, why = self.judge([("A", f"tests/acceptance/issue-{N}/a.test.ts"), ("A", "src/a.ts"), ("M", "public/x.png")])
        self.assertEqual(v, "achieved", why)


# ---------- 一覧を読んだあとの STOP ----------
SD = load(HERE / "test_safe_defaults.py", "test_safe_defaults_for_promise_gaps")


class StopAfterPicking(SD.Base):
    """Issue の一覧を読んだあと、だれが立てたかを確かめている間（pick のあと、one の前）に STOP が置かれた。"""

    def world_with_stop_on(self, when):
        w = self.world()
        calls = {"issue_list": 0}
        orig = w._gh

        def gh(args):
            a = args[1:]
            if a[:2] == ["issue", "list"]:
                calls["issue_list"] += 1
                if when == "second_issue_list" and calls["issue_list"] == 2:
                    w.put_stop()
            if when == "trust_check" and a[:2] == ["api", "graphql"]:
                w.put_stop()
            return orig(args)
        w._gh = gh
        return w, calls

    def assertNotStarted(self, w, out):
        self.assertRealStart(out)
        self.assertEqual(w.claude_calls(), [], "STOP のあとに役を起こした")
        self.assertNotIn("loop:running", w.issues[SD.N]["labels"], "STOP のあとに Issue を始めた")
        # 一度 loop:running を付けてから ready に戻すのも「始めた」に数える（最後のラベルだけでは見えない）
        started = [c for c in w.cmds("gh", "issue", "edit") if "--add-label" in c and c[c.index("--add-label") + 1] == "loop:running"]
        self.assertEqual(started, [], f"STOP のあとに Issue を始めた（loop:running を付けた）：{started}")
        self.assertEqual(w.cmds("gh", "pr", "create"), [])
        self.assertEqual([c for c in w.cmds("git") if "push" in c], [])

    def test_stop_placed_during_trust_check_is_honoured(self):
        self.config(merge={"auto": True, "method": "squash"})
        w, calls = self.world_with_stop_on("trust_check")
        code, out = self.main("--live")
        self.assertTrue(w.cmds("gh", "api", "graphql"), f"だれが立てたかの確かめまで進んでいない：{out[-600:]}")
        self.assertNotStarted(w, out)

    def test_stop_placed_while_reading_the_list_in_the_loop_is_honoured(self):
        self.config(merge={"auto": True, "method": "squash"})
        w, calls = self.world_with_stop_on("second_issue_list")
        code, out = self.main("--live")
        self.assertGreaterEqual(calls["issue_list"], 2, f"ループの中で一覧を読むところまで進んでいない：{out[-600:]}")
        self.assertNotStarted(w, out)

    def test_without_stop_the_issue_starts(self):
        """STOP が無ければ、同じ道で Issue を始める（この道が本当に通ることの確かめ）。"""
        self.config(merge={"auto": True, "method": "squash"})
        w, calls = self.world_with_stop_on("never")
        code, out = self.main("--live")
        self.assertTrue(w.claude_calls(), out[-600:])


if __name__ == "__main__":
    unittest.main()
