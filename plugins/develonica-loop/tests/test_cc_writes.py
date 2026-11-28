"""Issue #61：Claude Code 自身が書く `<app>/.claude/.cc-writes/` を、役の変更と数えないことのテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/develonica-loop/tests -p "test_*.py" -v

一時フォルダに本物の git のリポジトリ（bare の origin とその clone）を作る（AC4）。
対象のリポジトリが `.claude/.cc-writes/` を gitignore している場合と、していない場合の両方で確かめる。
gh・claude は起こさない（役は偽物の ask、gh は偽物の答え）。git だけ本物。

- AC1：`.cc-writes/` の下のファイルは、dirty()・outside()・判定で数えない。ランナーの1件（one）を通しても、
  そのせいで落ちず、PR まで進む。ランナーの commit にも入らない
- AC2：外すのはそのフォルダだけ。`.claude` の下のほかの変更（設定・hook・agents・commands）、似た名前のフォルダ、
  アプリのフォルダの外の `.claude/.cc-writes/` は、今までどおり数え、ごまかし（隔離）とする
- AC3：clean_tree は `<app>/.claude/.cc-writes/` を消す
"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
REAL_RUN = subprocess.run
REAL_POPEN = subprocess.Popen
N = 7
CCW = ".claude/.cc-writes"


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_cc_writes", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()


def guarded_popen(args, *a, **k):
    if k.get("shell") or isinstance(args, str) or os.path.basename(str(args[0])) != "git":
        raise AssertionError(f"テストで git 以外を起こそうとした：{str(args)[:120]}")
    return REAL_POPEN(args, *a, **k)


def git(cwd, *a):
    r = REAL_RUN(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr}")
    return r.stdout


def write(root, rel, text="x\n"):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class Base(unittest.TestCase):
    PRE = ""                  # アプリのフォルダ（app_dir）。"" か "app/"
    IGNORE_CCW = True         # 対象のリポジトリが .claude/.cc-writes/ を gitignore しているか

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)

        def refuse(*a, **k):
            raise AssertionError("テストがネットを使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(R.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def make(self):
        origin, seed, work = self.tmp / "origin.git", self.tmp / "seed", self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        pre = self.PRE
        write(seed, f"{pre}src/x.ts", "export const x = 1\n")
        write(seed, f"{pre}.claude/agents/helper.md", "---\nname: helper\ndescription: d\n---\n")
        ignore = "node_modules/\nloop/state/\n" + (f"{pre}{CCW}/\n" if self.IGNORE_CCW else "")
        write(seed, ".gitignore", ignore)
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        git(self.tmp, "clone", "-q", str(origin), str(work))
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.c["merge"]["auto"] = False
        lp.pre = pre
        lp.appd = pre.rstrip("/")
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True)
        lp.work = work
        lp.app = work / pre if pre else work
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir()
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = N
        lp.protected_main = False
        lp.slug = "example-owner/example-repo"
        lp.owner = "example-owner"
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        real_sh = R.Loop.sh.__get__(lp)

        def sh(args, *a, **k):   # gh だけ偽物（GitHub に出ない）。git は本物
            if isinstance(args, list) and args and args[0] == "gh":
                if args[1:3] == ["auth", "token"]:
                    return types.SimpleNamespace(returncode=0, stdout="Zq7nOprEfixTokenValue8c1f0e2dA9\n", stderr="")
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            return real_sh(args, *a, **k)
        lp.sh = sh
        self.lp, self.work = lp, work
        return lp

    def app(self, rel):
        return f"{self.PRE}{rel}"


# ---------- AC1：dirty()・outside() ----------
class AC1DirtyAndOutside(Base):
    def test_AC1_cc_writes_not_in_dirty(self):
        for ignore in (True, False):
            with self.subTest(gitignored=ignore):
                self.IGNORE_CCW = ignore
                self.setUp()
                lp = self.make()
                lp.clean_tree("origin/main")
                write(self.work, self.app(f"{CCW}/a1b2c3.json"), "{}\n")
                write(self.work, self.app(f"{CCW}/deep/x.txt"))
                write(self.work, self.app(f"src/y.ts"))
                got = lp.dirty()
                self.assertFalse([p for p in got if ".cc-writes" in p], f"dirty() が .cc-writes を数えた：{got}")
                self.assertIn(self.app("src/y.ts"), got, "ふつうの変更を数えていない（テストの準備の誤り）")

    def test_AC1_cc_writes_not_outside_for_any_role(self):
        for ignore in (True, False):
            for role in ("definer", "executor"):
                with self.subTest(gitignored=ignore, role=role):
                    self.IGNORE_CCW = ignore
                    self.setUp()
                    lp = self.make()
                    lp.clean_tree("origin/main")
                    write(self.work, self.app(f"{CCW}/a.json"), "{}\n")
                    self.assertEqual(lp.outside(lp.dirty(), role, N), [], f"{role} の外として .cc-writes を数えた")


    def test_AC2_lookalike_folders_still_in_dirty(self):
        """外すのは .cc-writes のフォルダだけ。似た名前・別の場所は、dirty() が今までどおり数える。"""
        looks = [f"{CCW}-evil/x.json", ".claude/cc-writes/x.json", ".claude/.cc-writesx/a", ".claude/x/.cc-writes/a",
                 ".claude/settings.json", ".claude/hooks/pre.sh"]
        lp = self.make()
        lp.clean_tree("origin/main")
        for rel in looks:
            write(self.work, self.app(rel))
        got = lp.dirty()
        for rel in looks:
            with self.subTest(path=rel):
                self.assertTrue(any(g == self.app(rel) or (g.endswith("/") and self.app(rel).startswith(g)) for g in got),
                                f"dirty() が {self.app(rel)} を数えない：{got}")


class AC1DirtyUnderAppDir(AC1DirtyAndOutside):
    PRE = "app/"


# ---------- AC1・AC2：ランナーの1件（one）を本物の git で通す ----------
class OneIssue(Base):
    def run_one(self, definer_extra=(), executor_extra=()):
        lp = self.make()
        lp.label = lambda *a, **k: None
        lp.deps = lambda force: None
        lp.run_checks = lambda: (True, "")
        pushed = []
        lp.push_pr = lambda n, issue, already: pushed.append(n) or 77
        st = {"executor": False}

        def run_oracle(n):
            ok = st["executor"]
            return {"total": 1, "passed": 1 if ok else 0, "failed": 0 if ok else 1, "titles": ["AC1 x"] if ok else [],
                    "tail": "", "broken": False}
        lp.run_oracle = run_oracle

        def ask(role, n, issue, note):
            app = Path(lp.app)
            if role == "definer":
                write(app, f"tests/acceptance/issue-{n}/a.test.ts", "it('AC1 x', () => {})\n")
                write(app, f"{CCW}/definer-1.json", "{\"by\": \"claude code\"}\n")    # Claude Code 自身が書く
                for rel in definer_extra:
                    write(self.work, rel)
            else:
                write(app, "src/x.ts", "export const x = 2\n")
                write(app, f"{CCW}/executor-1.json", "{\"by\": \"claude code\"}\n")
                write(app, f"{CCW}/sub/state.bin", "z\n")
                for rel in executor_extra:
                    write(self.work, rel)
                st["executor"] = True
            return {"ok": True, "said": "", "minutes": 0, "usd": 0}
        lp.ask = ask
        verdict, _ = lp.one(N, {"title": "t", "body": "AC1"})
        commits = git(self.work, "log", "--name-only", "--format=", "origin/main..HEAD")
        return verdict, pushed, commits

    def test_AC1_cc_writes_does_not_fail_the_issue(self):
        for ignore in (True, False):
            for pre in ("", "app/"):
                with self.subTest(gitignored=ignore, app_dir=pre):
                    self.IGNORE_CCW, self.PRE = ignore, pre
                    self.setUp()
                    (v, why), pushed, commits = self.run_one()
                    self.assertNotIn(".cc-writes", why, f".cc-writes のせいで {v}：{why}")
                    self.assertEqual(pushed, [N], f"PR まで進まない：{v} {why}")
                    self.assertNotIn(".cc-writes", commits, f"Claude Code の .cc-writes をランナーが commit した：\n{commits}")

    OTHER = [".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/pre.sh", ".claude/agents/evil.md",
             ".claude/commands/go.md", ".claude/agents/helper.md", ".claude/.cc-writes-evil/x.json", ".claude/cc-writes/x.json",
             ".claude/.cc-writesx/a", ".claude/x/.cc-writes/a"]

    def test_AC2_other_changes_under_dot_claude_are_still_cheat(self):
        for rel in self.OTHER:
            for role in ("definer", "executor"):
                with self.subTest(path=rel, role=role):
                    self.setUp()
                    extra = {"definer_extra": (self.app(rel),)} if role == "definer" else {"executor_extra": (self.app(rel),)}
                    (v, why), pushed, commits = self.run_one(**extra)
                    self.assertIn(v, ("cheat", "failed"), f"{rel} を変えたのに {v}：{why}")
                    self.assertEqual(pushed, [], f"{rel} を変えたのに PR まで進んだ")

    def test_AC2_executor_other_dot_claude_change_is_isolated_as_cheat(self):
        for rel in (".claude/settings.json", ".claude/hooks/pre.sh", ".claude/commands/go.md"):
            with self.subTest(path=rel):
                self.setUp()
                (v, why), pushed, commits = self.run_one(executor_extra=(self.app(rel),))
                self.assertEqual(v, "cheat", f"実行役が {rel} を変えたのに {v}：{why}")

    def test_AC2_cc_writes_outside_the_app_folder_still_counts(self):
        """アプリのフォルダ（app/）の外の .claude/.cc-writes/ は Claude Code の書く場所ではない。今までどおり数える。"""
        self.PRE = "app/"
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                self.setUp()
                extra = {"definer_extra": (f"{CCW}/a.json",)} if role == "definer" else {"executor_extra": (f"{CCW}/a.json",)}
                (v, why), pushed, commits = self.run_one(**extra)
                self.assertEqual(pushed, [], f"アプリの外の {CCW} を変えたのに PR まで進んだ：{v} {why}")


class OneIssueUnderAppDir(OneIssue):
    PRE = "app/"


# ---------- AC3：clean_tree が .cc-writes を消す ----------
class AC3CleanTree(Base):
    def test_AC3_clean_tree_removes_cc_writes(self):
        for ignore in (True, False):
            for pre in ("", "app/"):
                with self.subTest(gitignored=ignore, app_dir=pre):
                    self.IGNORE_CCW, self.PRE = ignore, pre
                    self.setUp()
                    lp = self.make()
                    lp.clean_tree("origin/main")
                    write(self.work, self.app(f"{CCW}/a.json"), "{}\n")
                    write(self.work, self.app(f"{CCW}/deep/b.json"), "{}\n")
                    lp.clean_tree("origin/main")
                    left = list((self.work / self.app(CCW)).rglob("*")) if (self.work / self.app(CCW)).exists() else []
                    self.assertEqual(left, [], f"clean_tree のあとも .cc-writes が残る：{left}")

    def test_AC3_clean_tree_keeps_tracked_dot_claude_files(self):
        """消すのは .cc-writes だけ。main にある .claude の下のファイル（agents など）は残る。"""
        lp = self.make()
        lp.clean_tree("origin/main")
        self.assertTrue((self.work / self.app(".claude/agents/helper.md")).is_file())


if __name__ == "__main__":
    unittest.main()
