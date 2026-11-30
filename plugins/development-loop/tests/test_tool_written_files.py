"""Issue #103：道具が自分で書くファイルを、役の変更と数えない（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

一時フォルダに本物の git のリポジトリ（bare の origin とその clone）を作る。gh・claude は起こさない。

- AC1：既定の ignored_ok に next-env.d.ts がある。gitignore された next-env.d.ts は dirty()・outside() で数えない
       （アプリのフォルダの外・似た名前・gitignore されていないものは今までどおり数える）
- AC2：git_safe_overrides() に gc.auto=0・maintenance.auto=false がある。git_env が GIT_CONFIG_COUNT で渡し、
       リポジトリの設定（gc.auto=1 など）より強い。作業の clone の中で走らせる本物の git にも届く
- AC3：役が見張っている .git の下（objects/info/alternates・config）を変えたら、今までどおり GitTampered で止めて元に戻す
- AC4：テストの名前は AC の番号で始まる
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
N = 103


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_tool_written", PLUGIN / "scripts" / "runner.py")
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
    return any(g == rel or (g.endswith("/") and rel.startswith(g)) for g in got)


def bare_loop(pre=""):
    """設定だけを持つ Loop（git を起こさない単体のテスト用）。"""
    lp = object.__new__(R.Loop)
    lp.c = json.loads(json.dumps(R.DEFAULTS))
    lp.pre = pre
    lp.appd = pre.rstrip("/")
    lp._attr_src = ""
    lp.work = Path(tempfile.gettempdir()) / "no-such-work-103"
    return lp


class Base(unittest.TestCase):
    PRE = ""
    GITIGNORE = "node_modules/\nloop/state/\nnext-env.d.ts\n"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)
        for k in [k for k in os.environ if k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_")] + ["GIT_CONFIG_COUNT"]:
            p = mock.patch.dict(os.environ)
            p.start()
            self.addCleanup(p.stop)
            os.environ.pop(k, None)

        def refuse(*a, **k):
            raise AssertionError("テストがネットを使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(R.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def app(self, rel):
        return f"{self.PRE}{rel}"

    def make(self, gitignore=None):
        origin, seed, work = self.tmp / "origin.git", self.tmp / "seed", self.tmp / "work"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        write(seed, self.app("src/x.ts"), "export const x = 1\n")
        gi = self.GITIGNORE if gitignore is None else gitignore
        if self.PRE:
            write(seed, self.app(".gitignore"), gi)
            write(seed, ".gitignore", "node_modules/\nloop/state/\n")
        else:
            write(seed, ".gitignore", gi)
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
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            return real_sh(args, *a, **k)
        lp.sh = sh
        self.lp, self.work = lp, work
        return lp


# ---------- AC1：next-env.d.ts ----------
class AC1Defaults(unittest.TestCase):
    def test_AC1_default_ignored_ok_has_next_env_d_ts(self):
        self.assertIn("next-env.d.ts", R.DEFAULTS["ignored_ok"], f"既定の ignored_ok に next-env.d.ts が無い：{R.DEFAULTS['ignored_ok']}")

    def test_AC1_ignored_ok_matches_next_env_only_at_app_root(self):
        for pre in ("", "app/"):
            with self.subTest(app_dir=pre):
                lp = bare_loop(pre)
                self.assertTrue(lp.ignored_ok(pre + "next-env.d.ts"), f"{pre}next-env.d.ts を数えないものにしていない")
                for other in ("src/next-env.d.ts", "next-env.d.ts.bak", "next-env.d.tsx", "xnext-env.d.ts", " next-env.d.ts"):
                    self.assertFalse(lp.ignored_ok(pre + other), f"似た名前 {pre + other!r} まで数えないものにした")
        self.assertFalse(bare_loop("app/").ignored_ok("next-env.d.ts"), "アプリのフォルダの外の next-env.d.ts まで数えないものにした")

    def test_AC1_other_ignored_ok_entries_kept(self):
        """next-env.d.ts を足すときに、ほかの既定（.env* を入れない・E2E の DB）を崩さない。"""
        got = R.DEFAULTS["ignored_ok"]
        for keep in ("test-results/**", ".next/**", "*.tsbuildinfo", ".data/e2e.db"):
            self.assertIn(keep, got)
        self.assertFalse([x for x in got if x.startswith(".env") or x in (".data/**", ".data/", "**")], f"数えるべきものを既定に入れた：{got}")


class AC1Dirty(Base):
    def test_AC1_gitignored_next_env_not_counted(self):
        lp = self.make()
        lp.clean_tree("origin/main")
        write(self.work, self.app("next-env.d.ts"), '/// <reference types="next" />\n')
        write(self.work, self.app("src/y.ts"))
        got = lp.dirty()
        self.assertFalse(covered(self.app("next-env.d.ts"), got), f"dirty() が gitignore された next-env.d.ts を数えた：{got}")
        self.assertIn(self.app("src/y.ts"), got, "ふつうの変更を数えていない（テストの準備の誤り）")
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                self.assertEqual([p for p in lp.outside(got, role, N) if "next-env" in p], [], f"{role} の外として next-env.d.ts を数えた")

    def test_AC1_not_gitignored_next_env_still_counted(self):
        """gitignore されていない（追跡外の）next-env.d.ts は、今までどおり数える（ignored_ok は無視されたものだけ）。"""
        lp = self.make(gitignore="node_modules/\nloop/state/\n")
        lp.clean_tree("origin/main")
        write(self.work, self.app("next-env.d.ts"))
        got = lp.dirty()
        self.assertIn(self.app("next-env.d.ts"), got, f"gitignore されていない next-env.d.ts を数えない：{got}")

    def test_AC1_similar_ignored_names_still_counted(self):
        lp = self.make(gitignore="node_modules/\nloop/state/\nnext-env.d.ts\nnext-env.d.ts.bak\n")
        lp.clean_tree("origin/main")
        write(self.work, self.app("next-env.d.ts"))
        write(self.work, self.app("next-env.d.ts.bak"))
        write(self.work, self.app("src/next-env.d.ts"))
        got = lp.dirty()
        self.assertFalse(covered(self.app("next-env.d.ts"), got), f"next-env.d.ts を数えた：{got}")
        self.assertTrue(covered(self.app("next-env.d.ts.bak"), got), f"next-env.d.ts.bak を数えない：{got}")
        self.assertTrue(covered(self.app("src/next-env.d.ts"), got), f"src/next-env.d.ts を数えない：{got}")


class AC1DirtyUnderAppDir(AC1Dirty):
    PRE = "app/"

    def test_AC1_next_env_outside_the_app_folder_still_counted(self):
        lp = self.make()
        write(self.work, ".gitignore", "node_modules/\nloop/state/\nnext-env.d.ts\n")
        git(self.work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "ignore root next-env")
        lp.clean_tree("HEAD")
        write(self.work, "next-env.d.ts")
        got = lp.dirty()
        self.assertTrue(covered("next-env.d.ts", got), f"アプリの外の next-env.d.ts を数えない：{got}")


# ---------- AC2：gc.auto=0・maintenance.auto=false ----------
class AC2Overrides(unittest.TestCase):
    def test_AC2_safe_overrides_turn_off_auto_gc_and_maintenance(self):
        got = bare_loop().git_safe_overrides()
        self.assertIn(("gc.auto", "0"), got, f"git_safe_overrides() に gc.auto=0 が無い：{got}")
        self.assertIn(("maintenance.auto", "false"), got, f"git_safe_overrides() に maintenance.auto=false が無い：{got}")
        for key in ("gc.auto", "maintenance.auto"):
            self.assertEqual(len([v for k, v in got if k == key]), 1, f"{key} が2回以上ある：{got}")

    def test_AC2_git_env_passes_them_through_GIT_CONFIG_COUNT(self):
        lp = bare_loop()
        base = {"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "x.outside", "GIT_CONFIG_VALUE_0": "kept"}
        e = lp.git_env(base)
        count = int(e["GIT_CONFIG_COUNT"])
        pairs = [(e[f"GIT_CONFIG_KEY_{i}"], e[f"GIT_CONFIG_VALUE_{i}"]) for i in range(count)]
        self.assertEqual(pairs[0], ("x.outside", "kept"), "外から渡された設定を消した")
        self.assertEqual(count, 1 + len(lp.git_safe_overrides()), "GIT_CONFIG_COUNT が数と合わない")
        self.assertIn(("gc.auto", "0"), pairs, f"git_env に gc.auto=0 が無い：{pairs}")
        self.assertIn(("maintenance.auto", "false"), pairs, f"git_env に maintenance.auto=false が無い：{pairs}")


class AC2RealGit(Base):
    def test_AC2_runner_git_in_work_clone_sees_them_over_repo_config(self):
        lp = self.make()
        git(self.work, "config", "gc.auto", "1")              # 役がリポジトリの設定で gc を起こさせようとしても
        git(self.work, "config", "maintenance.auto", "true")
        git(self.work, "config", "gc.autoDetach", "true")
        gc = lp.sh(["git", "config", "--get", "gc.auto"], cwd=self.work).stdout.strip()
        mt = lp.sh(["git", "config", "--type=bool", "--get", "maintenance.auto"], cwd=self.work).stdout.strip()
        self.assertEqual(gc, "0", f"作業の clone の git に gc.auto=0 が届かない（{gc!r}）")
        self.assertEqual(mt, "false", f"作業の clone の git に maintenance.auto=false が届かない（{mt!r}）")

    def test_AC2_lp_git_helper_sees_them(self):
        lp = self.make()
        git(self.work, "config", "gc.auto", "6700")
        self.assertEqual(lp.git("config", "--get", "gc.auto"), "0")
        self.assertEqual(lp.git("config", "--type=bool", "--get", "maintenance.auto", check=False), "false")


# ---------- AC3：見張りは狭めない ----------
class AC3StillIsolated(Base):
    def watched(self, rel, change):
        lp = self.make()
        lp._gitprint = lp.git_snapshot()
        p = self.work / ".git" / rel
        before = p.read_bytes() if p.exists() else None
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(change(before.decode("utf-8") if before else ""), encoding="utf-8")
        with self.assertRaises(R.GitTampered, msg=f"役が .git/{rel} を変えたのに止めない"):
            lp.sh(["git", "status", "--porcelain"], cwd=self.work)
        after = p.read_bytes() if p.exists() else None
        self.assertEqual(after, before, f".git/{rel} を元に戻していない")

    def test_AC3_role_writing_alternates_is_still_isolated(self):
        self.watched("objects/info/alternates", lambda old: str(self.tmp / "elsewhere" / "objects") + "\n")

    def test_AC3_role_writing_gc_config_is_still_isolated(self):
        """gc を止める設定を足しても、役が .git/config に書いたら今までどおり止める。"""
        self.watched("config", lambda old: old + "[gc]\n\tauto = 1\n")

    def test_AC3_watched_paths_not_narrowed(self):
        lp = self.make()
        write(self.work / ".git", "objects/info/alternates", "/x\n")
        snap = lp.git_snapshot()
        for rel in ("config", "HEAD", "objects/info/alternates"):
            self.assertIn(rel, snap, f".git/{rel} を見張っていない：{sorted(snap)[:20]}")
        self.assertEqual(R.Loop.GIT_PRINT_SKIP, ("index", "index.lock", "objects/", "logs/"), "見張らない場所を広げた")
        for k in ("config", "objects/info/alternates", "info/attributes", "hooks/pre-commit"):
            self.assertNotIn(k, R.Loop.GIT_SELF_WRITES, f"{k} をランナーの git が書いてよい所にした")


if __name__ == "__main__":
    unittest.main()
