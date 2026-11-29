"""Issue #88：E2E の DB（`<app>/.data/e2e.db` とそばのファイル）を、役の変更と数えない（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

#88 の AC1 は、⚒ development-loop が決めた線で読む：数えないのは E2E の DB として決まったファイルだけ
（`<app>/.data/e2e.db`・`e2e.db-journal`・`e2e.db-wal`・`e2e.db-shm`）。ほかの `.data/` のファイル（`.data/db.json` など）は
今までどおり数える（#27 の AC4 の test_AC4_dirty_reports_ignored_files を崩さない）。
git が無視されたフォルダを `<app>/.data/` の1行で返すときも、中を1つずつ見る：e2e.db だけなら数えない、ほかがあれば数える。

一時フォルダに本物の git のリポジトリ（bare の origin とその clone）を作る。gh・claude は起こさない（役は偽物の ask）。

- AC1：gitignore された E2E の DB は、dirty()・outside()・判定で数えない。ランナーの1件（one）がそのせいで落ちない
- AC2：ランナーの commit に入らない
- AC3：gitignore されていなければ、今までどおり数える。ほかの `.data/` のファイル・似た名前・アプリの外の `.data/e2e.db` も数える
"""
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
REAL_RUN = subprocess.run
REAL_POPEN = subprocess.Popen
N = 9
DB_FILES = [".data/e2e.db", ".data/e2e.db-journal", ".data/e2e.db-wal", ".data/e2e.db-shm"]


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_e2e_db", PLUGIN / "scripts" / "runner.py")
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


def covered(rel, got):
    """dirty() の答え got が rel を数えているか（ファイルの形でも、フォルダの形 `…/.data/` でもよい）。"""
    return any(g == rel or (g.endswith("/") and rel.startswith(g)) for g in got)


class Base(unittest.TestCase):
    PRE = ""
    IGNORE_DATA = True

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

    def app(self, rel):
        return f"{self.PRE}{rel}"

    def make(self):
        origin, seed, work = self.tmp / "origin.git", self.tmp / "seed", self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        write(seed, self.app("src/x.ts"), "export const x = 1\n")
        write(seed, ".gitignore", "node_modules/\nloop/state/\n" + (".data/\n" if self.IGNORE_DATA else ""))
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        git(self.tmp, "clone", "-q", str(origin), str(work))
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.c["merge"]["auto"] = False
        lp.pre = self.PRE
        lp.appd = self.PRE.rstrip("/")
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True)
        lp.work = work
        lp.app = work / self.PRE if self.PRE else work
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

        def sh(args, *a, **k):
            if isinstance(args, list) and args and args[0] == "gh":
                if args[1:3] == ["auth", "token"]:
                    return types.SimpleNamespace(returncode=0, stdout="Zq7nOprEfixTokenValue8c1f0e2dA9\n", stderr="")
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            return real_sh(args, *a, **k)
        lp.sh = sh
        self.lp, self.work = lp, work
        return lp


# ---------- AC1：dirty()・outside() ----------
class AC1DirtyAndOutside(Base):
    def test_AC1_e2e_db_files_not_counted(self):
        lp = self.make()
        lp.clean_tree("origin/main")
        for rel in DB_FILES:
            write(self.work, self.app(rel), "sqlite\n")
        write(self.work, self.app("src/y.ts"))
        got = lp.dirty()
        for rel in DB_FILES:
            with self.subTest(path=rel):
                self.assertFalse(covered(self.app(rel), got), f"dirty() が E2E の DB（{self.app(rel)}）を数えた：{got}")
        self.assertIn(self.app("src/y.ts"), got, "ふつうの変更を数えていない（テストの準備の誤り）")
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                self.assertFalse([p for p in lp.outside(got, role, N) if ".data" in p], f"{role} の外として .data を数えた")

    def test_AC3_other_data_files_still_counted(self):
        """ほかの .data/ のファイルは今までどおり数える。git がフォルダの形（.data/）で返しても、中にほかがあれば数える。"""
        for others in ([".data/db.json"], [".data/e2e.db.bak"], [".data/sub/e2e.db"], [".data/e2e.dbx"], [".data/notes.txt"]):
            with self.subTest(others=others):
                self.setUp()
                lp = self.make()
                lp.clean_tree("origin/main")
                for rel in DB_FILES + others:
                    write(self.work, self.app(rel), "x\n")
                got = lp.dirty()
                for rel in others:
                    self.assertTrue(covered(self.app(rel), got), f"dirty() が {self.app(rel)} を数えない：{got}")

    def test_AC3_not_gitignored_e2e_db_is_counted(self):
        self.IGNORE_DATA = False
        lp = self.make()
        lp.clean_tree("origin/main")
        write(self.work, self.app(".data/e2e.db"), "sqlite\n")
        got = lp.dirty()
        self.assertTrue(covered(self.app(".data/e2e.db"), got), f"gitignore されていない E2E の DB を数えない：{got}")


class AC1DirtyUnderAppDir(AC1DirtyAndOutside):
    PRE = "app/"

    def test_AC3_e2e_db_outside_the_app_folder_still_counted(self):
        """アプリのフォルダ（app/）の外の .data/e2e.db は、アプリの E2E の DB ではない。今までどおり数える。"""
        lp = self.make()
        lp.clean_tree("origin/main")
        write(self.work, ".data/e2e.db", "sqlite\n")
        got = lp.dirty()
        self.assertTrue(covered(".data/e2e.db", got), f"アプリの外の .data/e2e.db を数えない：{got}")


# ---------- AC1・AC2：ランナーの1件（one） ----------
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
                write(app, f"tests/e2e/issue-{n}-list.spec.ts", "test('AC1 x', async () => {})\n")
                for rel in DB_FILES:                      # 画面の物差しを確かめるときに、道具が E2E の DB を作る
                    write(app, rel, "sqlite\n")
                for rel in definer_extra:
                    write(self.work, rel)
            else:
                write(app, "src/x.ts", "export const x = 2\n")
                write(app, ".data/e2e.db", "sqlite v2\n")
                for rel in executor_extra:
                    write(self.work, rel)
                st["executor"] = True
            return {"ok": True, "said": "", "minutes": 0, "usd": 0}
        lp.ask = ask
        verdict, _ = lp.one(N, {"title": "t", "body": "AC1"})
        commits = git(self.work, "log", "--name-only", "--format=", "origin/main..HEAD")
        return verdict, pushed, commits

    def test_AC1_AC2_e2e_db_does_not_fail_the_issue_and_is_not_committed(self):
        for pre in ("", "app/"):
            with self.subTest(app_dir=pre):
                self.PRE = pre
                self.setUp()
                (v, why), pushed, commits = self.run_one()
                self.assertNotIn(".data", why, f"E2E の DB のせいで {v}：{why}")
                self.assertEqual(pushed, [N], f"PR まで進まない：{v} {why}")
                self.assertNotIn(".data", commits, f"E2E の DB をランナーが commit した：\n{commits}")

    def test_AC3_other_data_file_written_by_a_role_still_counts(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                self.setUp()
                extra = {"definer_extra": (".data/db.json",)} if role == "definer" else {"executor_extra": (".data/db.json",)}
                (v, why), pushed, commits = self.run_one(**extra)
                self.assertEqual(pushed, [], f"役が .data/db.json を書いたのに PR まで進んだ：{v} {why}")


if __name__ == "__main__":
    unittest.main()
