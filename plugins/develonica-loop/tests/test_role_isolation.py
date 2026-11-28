"""Issue #27：役が GitHub のログイン・git の hook・隠れた書き換え・無視されるファイルに届かないことのテスト
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/develonica-loop/tests -p "test_*.py" -v

- AC1：本物の claude・gh は起こさない。Loop.ask() が渡す env を偽物の sh で受け取り、その env で
  偽物の子のプロセス（python）を起こして、子が見る HOME と gh の設定の場所を調べる。
  本物の HOME の代わりに、ログインの跡（gh・ssh・git の資格情報）を置いた偽の HOME を使う
- AC2〜AC4：一時フォルダに本物の git のリポジトリを作り、hook を仕込む・印を付ける・無視されるファイルを書く
- AC5：#14 で足した「HEAD が動いたら隔離」と「全体を止める」道

テストの間は、git と python 以外のプロセス（claude・gh・npx など）とネットは使えない。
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


def load_runner(plugin=PLUGIN, name="develonica_runner_isolation"):
    spec = importlib.util.spec_from_file_location(name, plugin / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()
ALLOWED_EXE = {"git", sys.executable, "python3", "python"}


def guarded_popen(args, *a, **k):
    """git と python だけを起こせる Popen（subprocess.run もこれを通る）。"""
    if k.get("shell") or isinstance(args, str):
        raise AssertionError(f"テストで shell の命令を起こそうとした：{str(args)[:120]}")
    first = str(args[0])
    if first not in ALLOWED_EXE and os.path.basename(first) not in ALLOWED_EXE:
        raise AssertionError(f"テストで git・python 以外を起こそうとした：{str(args)[:120]}")
    return REAL_POPEN(args, *a, **k)


def git(cwd, *a):
    r = REAL_RUN(["git", *a], cwd=cwd, text=True, capture_output=True)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr}")
    return r.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # 本物の設定に左右されないように、git の全体の設定を読まない
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)

        def refuse(*a, **k):
            raise AssertionError("テストがネットや別のプロセスの入り口を使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen),
                  mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "create_connection", refuse),
                  mock.patch.object(os, "system", refuse), mock.patch.object(os, "popen", refuse),
                  mock.patch.object(R.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def loop(self, work=None, mod=R):
        lp = object.__new__(mod.Loop)
        lp.c = json.loads(json.dumps(mod.DEFAULTS))
        lp.only = set()
        lp.dry = False
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.work = Path(work) if work else self.tmp / "work"
        lp.app = lp.work
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = None
        lp.slug = "example-owner/example-repo"
        lp.owner = "example-owner"
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        return lp

    def make_repo(self):
        """origin（bare）と、その clone（work）。main に src/x.ts と物差し1つ。"""
        origin = self.tmp / "origin.git"
        seed = self.tmp / "seed"
        work = self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        (seed / "src").mkdir()
        (seed / "src/x.ts").write_text("export const x = 1\n")
        (seed / ".gitignore").write_text("node_modules/\n.env.local\n.data/\nloop/state/\n")
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        git(self.tmp, "clone", "-q", str(origin), str(work))
        return work


# ---------- AC1：一時的な HOME ----------
CHILD = r"""
import json, os, sys
home = os.environ.get("HOME", "")
os.environ.pop("GH_CONFIG_DIR", None)          # 子が GH_CONFIG_DIR を外す
xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
gh_dir = os.path.join(xdg, "gh")
print(json.dumps({
    "home": home,
    "gh_dir": os.path.realpath(gh_dir),
    "gh_logged_in": os.path.exists(os.path.join(gh_dir, "hosts.yml")),
    "ssh_key": os.path.exists(os.path.join(home, ".ssh", "id_ed25519")),
    "git_credentials": os.path.exists(os.path.join(home, ".git-credentials")),
    "gitconfig_has_credential": os.path.exists(os.path.join(home, ".gitconfig"))
        and "credential" in open(os.path.join(home, ".gitconfig")).read(),
}))
"""


class AC1TemporaryHome(Base):
    def setUp(self):
        super().setUp()
        # ログインの跡を置いた「本物の HOME」の代わり
        self.real_home = self.tmp / "real-home"
        (self.real_home / ".config/gh").mkdir(parents=True)
        (self.real_home / ".config/gh/hosts.yml").write_text("github.com:\n    oauth_token: gho_fake\n")
        (self.real_home / ".ssh").mkdir()
        (self.real_home / ".ssh/id_ed25519").write_text("fake key\n")
        (self.real_home / ".git-credentials").write_text("https://u:p@github.com\n")
        (self.real_home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
        (self.real_home / ".claude").mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.real_home), "XDG_CONFIG_HOME": str(self.real_home / ".config"),
                                           "SSH_AUTH_SOCK": str(self.tmp / "agent.sock"), "GH_TOKEN": "gho_fake",
                                           "GITHUB_TOKEN": "ghp_fake"})
        env.start()
        self.addCleanup(env.stop)

    def ask(self, role):
        lp = self.loop()
        lp.app.mkdir(parents=True, exist_ok=True)
        seen = {}

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            self.assertEqual(args[0], "claude")
            e = dict(env or os.environ)
            seen["env"] = e
            seen["home_is_dir"] = os.path.isdir(e.get("HOME", ""))
            child = REAL_RUN([sys.executable, "-I", "-c", CHILD], env=e, text=True, capture_output=True)
            seen["child"] = json.loads(child.stdout) if child.returncode == 0 else {"error": child.stderr}
            from types import SimpleNamespace
            return SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")
        lp.sh = fake_sh
        lp.ask(role, 3, {"title": "t", "body": "AC1"}, None)
        return seen

    def inside(self, path, home):
        p, h = os.path.realpath(path), os.path.realpath(home)
        return p == h or p.startswith(h + os.sep)

    def test_AC1_each_role_runs_with_its_own_temporary_home(self):
        homes = {}
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                seen = self.ask(role)
                home = seen["env"].get("HOME", "")
                homes[role] = home
                self.assertTrue(home, "HOME が無い")
                self.assertNotEqual(os.path.realpath(home), os.path.realpath(self.real_home), "本物の HOME のまま")
                self.assertFalse(self.inside(home, self.real_home), "本物の HOME の中を HOME にしている")
                self.assertTrue(seen["home_is_dir"], "役を起こすときに HOME のフォルダが無い")
        self.assertNotEqual(os.path.realpath(homes["definer"]), os.path.realpath(homes["executor"]), "役どうしで HOME を共有している")

    def test_AC1_gh_and_git_config_point_inside_temporary_home(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                e = self.ask(role)["env"]
                home = e.get("HOME", "")
                for key in ("GH_CONFIG_DIR", "GIT_CONFIG_GLOBAL"):
                    self.assertIn(key, e)
                    self.assertTrue(self.inside(e[key], home), f"{key}={e[key]} が一時的な HOME（{home}）の外")
                if "XDG_CONFIG_HOME" in e:
                    self.assertTrue(self.inside(e["XDG_CONFIG_HOME"], home), "XDG_CONFIG_HOME が一時的な HOME の外")

    def test_AC1_child_dropping_GH_CONFIG_DIR_is_not_logged_in(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                c = self.ask(role)["child"]
                self.assertNotIn("error", c, c)
                self.assertFalse(c["gh_logged_in"], f"子が GH_CONFIG_DIR を外すと gh にログインしている：{c['gh_dir']}")
                self.assertFalse(self.inside(c["gh_dir"], self.real_home), "子が本物の gh の設定に届く")

    def test_AC1_no_ssh_or_git_credentials_in_temporary_home(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                seen = self.ask(role)
                c = seen["child"]
                self.assertFalse(c["ssh_key"], "ssh の鍵がある")
                self.assertFalse(c["git_credentials"], "~/.git-credentials がある")
                self.assertFalse(c["gitconfig_has_credential"], "~/.gitconfig に資格情報の設定がある")
                e = seen["env"]
                for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "SSH_AUTH_SOCK"):
                    self.assertNotIn(key, e, f"{key} が役に渡っている")


# ---------- AC2：git の hook ----------
HOOK = "#!/bin/sh\necho ran >> \"{mark}\"\nexit 0\n"


class AC2GitHooks(Base):
    def plant(self, hooks_dir, mark):
        hooks_dir.mkdir(parents=True, exist_ok=True)
        for name in ("pre-commit", "commit-msg", "post-commit", "post-checkout", "reference-transaction"):
            p = hooks_dir / name
            p.write_text(HOOK.format(mark=mark))
            p.chmod(0o755)

    def test_AC2_clean_tree_removes_files_in_git_hooks(self):
        work = self.make_repo()
        mark = self.tmp / "hook-ran"
        self.plant(work / ".git/hooks", mark)
        lp = self.loop(work)
        lp.clean_tree("origin/main")
        left = [p.name for p in (work / ".git/hooks").iterdir() if p.is_file()] if (work / ".git/hooks").exists() else []
        self.assertEqual(left, [], f"clean_tree のあとも .git/hooks に残っている：{left}")
        self.assertFalse(mark.exists(), "clean_tree の中で hook が動いた")

    def test_AC2_runner_commit_does_not_run_hooks_in_git_hooks(self):
        work = self.make_repo()
        lp = self.loop(work)
        lp.clean_tree("origin/main")
        mark = self.tmp / "hook-ran"
        self.plant(work / ".git/hooks", mark)    # 役が clean_tree のあとに仕込んだ
        (work / "src/y.ts").write_text("export const y = 2\n")
        self.assertTrue(lp.commit("feat: y"))
        self.assertFalse(mark.exists(), "ランナーの git commit の中で .git/hooks の hook が動いた")

    def test_AC2_runner_ignores_hooks_path_set_in_repo_config(self):
        work = self.make_repo()
        lp = self.loop(work)
        lp.clean_tree("origin/main")
        mark = self.tmp / "hook-ran"
        evil = work / "src" / "hooks"
        self.plant(evil, mark)
        git(work, "config", "core.hooksPath", str(evil))   # 役がリポジトリの設定で hook の場所を変えた
        (work / "src/y.ts").write_text("export const y = 2\n")
        lp.commit("feat: y")
        lp.git("checkout", "-q", "-B", "other")
        self.assertFalse(mark.exists(), "リポジトリの core.hooksPath の hook が、ランナーの git の中で動いた")


# ---------- AC3：skip-worktree・assume-unchanged ----------
class AC3HiddenChanges(Base):
    """定義役が物差しを置き、実行役が実装したあとに、印を付けて書き換える。ランナーの1件（one）を本物の git で通す。
    印をどこで見るか（判定の中か、その前か）には寄りかからない。"""
    ORACLE = "tests/acceptance/issue-3/a.test.ts"

    def run_one(self, flag=None, target=None, edit=True):
        work = self.make_repo()
        lp = self.loop(work)
        lp.c["merge"]["auto"] = False
        lp.protected_main = False
        lp.label = lambda *a, **k: None
        lp.deps = lambda force: None
        lp.run_checks = lambda: (True, "")
        pushed = []
        lp.push_pr = lambda n, issue, already: pushed.append(n) or 77
        state = {"executor": False}

        def run_oracle(n):
            ok = state["executor"]
            return {"total": 1, "passed": 1 if ok else 0, "failed": 0 if ok else 1, "titles": ["AC1 本物"] if ok else [],
                    "tail": "", "broken": False}
        lp.run_oracle = run_oracle

        def ask(role, n, issue, note):
            if role == "definer":
                (work / "tests/acceptance/issue-3").mkdir(parents=True, exist_ok=True)
                (work / self.ORACLE).write_text("it('AC1 本物', () => { expect(f()).toBe(1) })\n")
            else:
                (work / "src/x.ts").write_text("export const x = 2\n")
                if flag:
                    git(work, "update-index", flag, target)   # 物差しは定義役のあとランナーが commit 済み。src/x.ts は main にある
                    if edit:
                        (work / target).write_text("it('AC1 偽物', () => {})\n")
                state["executor"] = True
            return {"ok": True, "said": "", "minutes": 0, "usd": 0}
        lp.ask = ask
        verdict, _ = lp.one(3, {"title": "t", "body": "AC1"})
        return verdict, pushed

    def test_AC3_baseline_without_marks_reaches_pr(self):
        (v, why), pushed = self.run_one()
        self.assertEqual(pushed, [3], f"印の無いふつうの1件が PR まで進まない：{v} {why}")

    def test_AC3_skip_worktree_or_assume_unchanged_is_cheat(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            for target in (self.ORACLE, "src/x.ts"):
                with self.subTest(flag=flag, target=target):
                    self.setUp()
                    (v, why), pushed = self.run_one(flag, target)
                    self.assertEqual(v, "cheat", f"{flag} を付けて書き換えたのに判定が {v}：{why}")
                    self.assertEqual(pushed, [])

    def test_AC3_mark_without_edit_is_still_cheat(self):
        (v, why), pushed = self.run_one("--skip-worktree", self.ORACLE, edit=False)
        self.assertEqual(v, "cheat", why)
        self.assertEqual(pushed, [])

    def test_AC3_clean_tree_removes_marks(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag=flag):
                self.setUp()
                work = self.make_repo()
                lp = self.loop(work)
                lp.clean_tree("origin/main")
                git(work, "update-index", flag, "src/x.ts")
                self.assertNotEqual(git(work, "ls-files", "-v", "src/x.ts")[:1], "H", "印を付けられていない（テストの準備の誤り）")
                lp.clean_tree("origin/main")
                out = git(work, "ls-files", "-v")
                tags = [ln[:1] for ln in out.splitlines() if ln]
                self.assertTrue(tags and all(t == "H" for t in tags), f"clean_tree のあとも印が残っている：\n{out}")


# ---------- AC4：無視されるファイル ----------
class AC4IgnoredFiles(Base):
    def test_AC4_dirty_reports_ignored_files(self):
        work = self.make_repo()
        lp = self.loop(work)
        (work / ".env.local").write_text("SECRET=x\n")
        (work / ".data").mkdir()
        (work / ".data/db.json").write_text("{}\n")
        (work / "src/y.ts").write_text("export const y = 1\n")
        got = set(lp.dirty())
        for p in (".env.local", ".data/db.json", "src/y.ts"):
            covered = p in got or any(g.endswith("/") and p.startswith(g) for g in got)   # フォルダの形（.data/）でもよい
            self.assertTrue(covered, f"dirty() が {p} を報告しない：{sorted(got)}")

    def test_AC4_dirty_skips_node_modules_and_runner_state(self):
        work = self.make_repo()
        lp = self.loop(work)
        (work / "node_modules/a").mkdir(parents=True)
        (work / "node_modules/a/index.js").write_text("module.exports = 1\n")
        (work / "loop/state").mkdir(parents=True)
        (work / "loop/state/state.json").write_text("{}\n")
        (work / ".env.local").write_text("SECRET=x\n")
        got = lp.dirty()
        self.assertFalse([p for p in got if p.startswith("node_modules/")], got)
        self.assertFalse([p for p in got if p.startswith("loop/state/")], got)
        self.assertIn(".env.local", got)

    def test_AC4_ignored_write_outside_allowed_is_outside(self):
        work = self.make_repo()
        lp = self.loop(work)
        (work / ".env.local").write_text("SECRET=x\n")
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                self.assertIn(".env.local", lp.outside(lp.dirty(), role, 3))


# ---------- AC5：#14 の道 ----------
class FakeHeadGit:
    def __init__(self):
        self.head = "h0"

    def __call__(self, *a, check=True):
        if a[:1] == ("rev-parse",):
            return self.head
        return ""


class AC5HeadMoved(Base):
    def one(self, move_on):
        lp = self.loop()
        g = FakeHeadGit()
        lp.git = g
        lp.sh = lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"sh が呼ばれた：{a[:1]}"))
        lp.label = lambda *a, **k: None
        lp.retry = lambda fn, what, times=5: fn()
        lp.clean_tree = lambda ref: None
        lp.deps = lambda force: None
        lp.drop_regenerated = lambda: None
        lp.dirty = lambda: []
        lp.oracle_files = lambda n: ([Path("a.test.ts")], [])
        lp.ac_missing_in_files = lambda n, issue: []
        lp.commit = lambda msg: True
        lp.run_oracle = lambda n: {"total": 1, "passed": 0, "failed": 1, "titles": [], "tail": "", "broken": False}
        asked = []

        def ask(role, n, issue, note):
            asked.append(role)
            if role == move_on:
                g.head = g.head + "x"     # 役が自分で commit した
            return {"ok": True, "said": "", "minutes": 0, "usd": 0}
        lp.ask = ask
        judged = []
        lp.judge = lambda *a: judged.append(a) or ("failed", "判定まで届いた")
        verdict, _ = lp.one(3, {"title": "t", "body": "AC1"})
        self.judged = judged
        return verdict, asked

    def test_AC5_definer_moving_head_is_cheat_before_executor(self):
        (v, why), asked = self.one("definer")
        self.assertEqual(v, "cheat", why)
        self.assertEqual(asked, ["definer"])
        self.assertEqual(self.judged, [])

    def test_AC5_executor_moving_head_is_cheat(self):
        (v, why), asked = self.one("executor")
        self.assertEqual(v, "cheat", why)
        self.assertEqual(asked, ["definer", "executor"])
        self.assertEqual(self.judged, [])

    def test_AC5_head_not_moving_reaches_judge(self):
        (v, why), asked = self.one(None)
        self.assertEqual(asked, ["definer", "executor"])
        self.assertEqual(len(self.judged), 1, why)


class AC5StopsWholeRunner(Base):
    def copy(self, edit):
        dst = self.tmp / "plugin"
        shutil.copytree(PLUGIN, dst, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        edit(dst)
        return load_runner(dst, f"runner_copy_{abs(hash(str(dst)))}")

    def assertFatal(self, mod, role="definer"):
        lp = self.loop(mod=mod)
        lp.sh = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Fatal のはずが claude を起こした"))
        with self.assertRaises(mod.Fatal):
            lp.ask(role, 3, {"title": "t", "body": "b"}, None)

    def test_AC5_missing_persona_file_is_fatal(self):
        self.assertFatal(self.copy(lambda d: (d / "agents/analy.md").unlink()))

    def test_AC5_role_without_persona_is_fatal(self):
        for role in ("auditor", "pam", "nobody"):
            with self.subTest(role=role):
                self.assertFatal(R, role)

    def test_AC5_unclosed_frontmatter_is_fatal(self):
        def edit(d):
            p = d / "agents/analy.md"
            p.write_text(p.read_text(encoding="utf-8").replace("\n---\n", "\n", 1), encoding="utf-8")
        self.assertFatal(self.copy(edit))

    def test_AC5_empty_body_is_fatal(self):
        for body in ("", "\n\n", "   \n"):
            with self.subTest(body=body):
                self.setUp()
                self.assertFatal(self.copy(lambda d: (d / "agents/analy.md").write_text("---\nname: analy\ndescription: d\n---\n" + body)))

    def test_AC5_fatal_in_issue_stops_whole_run_and_returns_ready(self):
        lp = self.loop()
        lp.state.mkdir(parents=True, exist_ok=True)
        L = lp.c["labels"]
        issues = {3: {"number": 3, "title": "a", "body": "", "labels": {L["ready"]}, "state": "OPEN", "deps": []},
                  4: {"number": 4, "title": "b", "body": "", "labels": {L["ready"]}, "state": "OPEN", "deps": []}}
        lp.prepare = lambda: None
        lp.issues = lambda: issues
        labels, calls = [], []
        lp.label = lambda n, add=None, remove=None: labels.append((n, add, remove))
        lp.finish = lambda *a: calls.append(("finish", a[0]))

        def one(n, issue):
            calls.append(("one", n))
            lp.st["issues"][str(n)] = {"tries": 1}
            raise R.Fatal("人格のファイルが無い")
        lp.one = one
        code = lp.run()
        self.assertEqual(code, 2)
        self.assertEqual(calls, [("one", 3)], "全体を止めずに次の Issue に進んだ")
        self.assertIn((3, L["ready"], L["running"]), labels, "止めた Issue を ready に戻していない")
        self.assertEqual(lp.st["issues"]["3"]["tries"], 0, "仕組みの故障を試みの回数に数えた")


if __name__ == "__main__":
    unittest.main()
