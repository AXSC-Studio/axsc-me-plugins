"""Issue #46：ランナーはリポジトリのコードを砂場の中だけで走らせ、役は資格情報を読めず .git に書けないことのテスト
（標準ライブラリの unittest だけ。本物のモデルは起こさない）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーの砂場の包み（このテストが決める名前と形。AC2）：
- `Loop.sandbox_argv(argv) -> list[str]`：argv（リストの命令）を OS の砂場で包んだ命令を返す
  （macOS は sandbox-exec、Linux は bwrap）。書けるのは作業のフォルダ・$TMPDIR・要る道具のキャッシュだけ、
  AC1 の資格情報の場所は読めない、つながりは localhost だけ
- `Loop.run_sandboxed(argv, cwd=None, env=None, timeout=None) -> subprocess.CompletedProcess`（text）：
  sandbox_argv で包んで走らせる。砂場の道具が無ければ Fatal（砂場なしでリポジトリのコードを走らせない）

- AC1：役を起こす --settings の sandbox.filesystem に、資格情報の場所の denyRead と、作業のフォルダの .git の denyWrite
- AC2：run_oracle（npx vitest・npx playwright）・run_checks・判定の中の依存の入れ直し（deps(force=True)）が、
  どれも砂場の道具で包まれて起こされる（shell=True で直に起こさない）。砂場の道具が無ければ Fatal
- AC3：役が残した裏のプロセスは、役が終わったら止まる。止められずに残ったら、物差しを走らせずに Issue を隔離する
- AC4：macOS では、run_sandboxed で小さな python のスクリプトを本当に走らせる。外の相手には、
  本物の外につながらないように、使われていない TEST-NET の番地（192.0.2.1）へつなぎ、
  砂場が「つながる前に」断る（PermissionError）ことを見る。localhost は、テストが立てた手元の相手につなぐ
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
REAL_POPEN = subprocess.Popen
REAL_RUN = subprocess.run
SANDBOX_TOOLS = {"sandbox-exec", "bwrap"}
CRED_PATHS = [".config/gh", "Library/Keychains", ".ssh", ".git-credentials", ".netrc", ".aws", ".docker", ".npmrc",
              ".config/git"]
# Claude Code 自身のログインのファイル2か所は、人間ゲート待ち（tests/limits_pending_human_gate_46.py。CI は拾わない）。
# 持ち主が runner.py の CRED_PATHS に2行足したら、ここ（CRED_PATHS）に戻す。


def load_runner():
    import importlib.util
    spec = importlib.util.spec_from_file_location("develonica_runner_sandboxed", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"           # 資格情報の跡を置いた「本物の HOME」の代わり
        (self.home / ".config/gh").mkdir(parents=True)
        (self.home / ".config/gh/hosts.yml").write_text("github.com:\n    oauth_token: gho_fake\n")
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh/id_ed25519").write_text("fake key\n")
        self.work = self.tmp / "work"
        (self.work / ".git").mkdir(parents=True)
        (self.work / ".git/config").write_text("[core]\n\tbare = false\n")
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        p = mock.patch.object(self.R.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def loop(self):
        lp = object.__new__(self.R.Loop)
        lp.c = json.loads(json.dumps(self.R.DEFAULTS))
        lp.c["check"] = ["npm run lint", "npx tsc --noEmit"]
        lp.c["fresh_deps"] = "npm ci"
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.work = lp.app = self.work
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = 3
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        return lp

    def home_path(self, rel):
        return os.path.realpath(self.home / rel)

    def mentions(self, values, rel):
        """values（文字の並び）のどれかが、HOME の rel を指すか（~/rel でも絶対パスでもよい）。"""
        want = self.home_path(rel)
        for v in values:
            v = str(v)
            if v in (f"~/{rel}", f"~/{rel}/", want, want + "/", str(self.home / rel)) or want in v:
                return True
        return False


# ---------- AC1：役の砂場の設定 ----------
class AC1RoleSandboxSettings(Base):
    def settings(self, role):
        lp = self.loop()
        seen = {}

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            if args and args[0] == "claude":
                seen["cmd"] = list(args)
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")
        lp.sh = fake_sh
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            lp.ask(role, 3, {"title": "t", "body": "AC1"}, None)
        cmd = seen["cmd"]
        found = [json.loads(cmd[i + 1]) for i, a in enumerate(cmd) if a == "--settings"]
        self.assertEqual(len(found), 1, cmd)
        return found[0].get("sandbox", {}).get("filesystem", {}) or {}

    def test_AC1_deny_read_credentials(self):
        for role in ("definer", "executor"):
            fs = self.settings(role)
            deny = fs.get("denyRead") or []
            for rel in CRED_PATHS:
                with self.subTest(role=role, path=rel):
                    self.assertTrue(self.mentions(deny, rel), f"denyRead に ~/{rel} が無い：{deny}")

    def test_AC1_deny_write_git_dir(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                deny = [os.path.realpath(str(x).rstrip("/")) for x in (self.settings(role).get("denyWrite") or [])]
                self.assertIn(os.path.realpath(self.work / ".git"), deny, f"denyWrite に作業のフォルダの .git が無い：{deny}")


# ---------- AC2：リポジトリのコードは砂場の中だけ ----------
class AC2RunnerCodeIsSandboxed(Base):
    def capture(self, lp):
        calls = []

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            calls.append({"args": args, "shell": shell, "env": env})
            out = next((a.split("=", 1)[1] for a in (args if isinstance(args, list) else []) if str(a).startswith("--outputFile=")), None)
            if out:
                Path(out).write_text(json.dumps({"testResults": []}))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        lp.sh = fake_sh
        return calls

    def assertWrapped(self, calls, words, what):
        """リポジトリのコードを走らせる命令（words のどれかを含む）は、どれも砂場の道具で包まれ、shell=True でない。"""
        hits = [c for c in calls if any(w in (c["args"] if isinstance(c["args"], str) else " ".join(map(str, c["args"]))) for w in words)]
        self.assertTrue(hits, f"{what} の命令が起こされていない：{calls}")
        for c in hits:
            self.assertFalse(c["shell"] or isinstance(c["args"], str), f"{what} を shell で直に起こした：{c['args']}")
            self.assertIn(os.path.basename(str(c["args"][0])), SANDBOX_TOOLS, f"{what} が砂場の外で起きた：{c['args'][:6]}")
            joined = " ".join(map(str, c["args"]))
            for rel in (".config/gh", ".ssh", ".git-credentials"):
                self.assertIn(self.home_path(rel), joined, f"{what} の砂場が ~/{rel} を読ませる：{c['args'][:6]}")

    def with_tool(self):
        return mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")

    def test_AC2_run_oracle_is_sandboxed(self):
        (self.work / "tests/acceptance/issue-3").mkdir(parents=True)
        (self.work / "tests/acceptance/issue-3/a.test.ts").write_text("it('AC1 x', () => {})\n")
        (self.work / "tests/e2e").mkdir(parents=True)
        (self.work / "tests/e2e/issue-3-a.spec.ts").write_text("test('AC1 y', () => {})\n")
        lp = self.loop()
        calls = self.capture(lp)
        with self.with_tool():
            lp.run_oracle(3)
        self.assertWrapped(calls, ("vitest",), "物差しのテスト（vitest）")
        self.assertWrapped(calls, ("playwright",), "物差しのテスト（playwright）")

    def test_AC2_run_checks_is_sandboxed(self):
        lp = self.loop()
        calls = self.capture(lp)
        with self.with_tool():
            lp.run_checks()
        self.assertWrapped(calls, ("npm run lint",), "検査（npm run lint）")
        self.assertWrapped(calls, ("npx tsc",), "検査（npx tsc）")

    def test_AC2_deps_reinstall_in_judge_is_sandboxed(self):
        lp = self.loop()
        calls = self.capture(lp)
        with self.with_tool():
            lp.deps(force=True)
        self.assertWrapped(calls, ("npm ci",), "判定の中の依存の入れ直し")

    def test_AC2_no_sandbox_tool_means_fatal_and_nothing_runs(self):
        (self.work / "tests/acceptance/issue-3").mkdir(parents=True)
        (self.work / "tests/acceptance/issue-3/a.test.ts").write_text("it('AC1 x', () => {})\n")
        for name, fn in (("run_oracle", lambda lp: lp.run_oracle(3)), ("run_checks", lambda lp: lp.run_checks()),
                         ("deps", lambda lp: lp.deps(force=True))):
            with self.subTest(part=name):
                lp = self.loop()
                calls = self.capture(lp)
                with mock.patch.object(self.R.shutil, "which", lambda *a, **k: None):
                    with self.assertRaises(self.R.Fatal):
                        fn(lp)
                ran = [c for c in calls if any(w in " ".join(map(str, c["args"] if isinstance(c["args"], list) else [c["args"]]))
                                               for w in ("npx", "npm"))]
                self.assertEqual(ran, [], f"砂場が無いのに走らせた：{ran}")

    def test_AC2_sandbox_argv_wraps_with_os_tool(self):
        lp = self.loop()
        with self.with_tool():
            argv = lp.sandbox_argv(["npx", "vitest", "run"])
        self.assertIn(os.path.basename(str(argv[0])), SANDBOX_TOOLS, argv[:4])
        self.assertEqual(argv[-3:], ["npx", "vitest", "run"], "包んだ命令の最後に元の命令が無い")


# ---------- AC3：役が残したプロセス ----------
CLAUDE = r"""#!/bin/sh
# 偽物の claude：裏のプロセスを残して終わる
"{py}" -c '
import os, sys, time
if "{mode}" == "escape":
    os.setsid()
open("{pidfile}", "w").write(str(os.getpid()))
time.sleep(60)
' > /dev/null 2>&1 &
i=0; while [ ! -s "{pidfile}" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done
echo '{{"result": "ok", "is_error": false, "total_cost_usd": 0, "num_turns": 1}}'
"""


class AC3LeftoverProcesses(Base):
    def fake_claude(self, mode):
        bin_ = self.tmp / "bin"
        bin_.mkdir(exist_ok=True)
        self.pidfile = self.tmp / f"bg-{mode}.pid"
        p = bin_ / "claude"
        p.write_text(CLAUDE.format(py=sys.executable, mode=mode, pidfile=self.pidfile))
        p.chmod(0o755)
        env = mock.patch.dict(os.environ, {"PATH": f"{bin_}{os.pathsep}{os.environ.get('PATH', '')}"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.kill_bg)

    def bg_pid(self):
        return int(self.pidfile.read_text()) if self.pidfile.exists() and self.pidfile.read_text().strip() else None

    def alive(self, pid):
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        r = REAL_RUN(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")

    def kill_bg(self):
        pid = self.bg_pid()
        if pid and self.alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass

    def wait_dead(self, pid, sec=3.0):
        t0 = time.time()
        while time.time() - t0 < sec:
            if not self.alive(pid):
                return True
            REAL_RUN([sys.executable, "-c", "import time; time.sleep(0.1)"])
        return not self.alive(pid)

    def test_AC3_background_process_of_role_is_stopped_after_ask(self):
        self.fake_claude("same-group")
        lp = self.loop()
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}" if name in SANDBOX_TOOLS else shutil.which(name)):
            lp.ask("executor", 3, {"title": "t", "body": "AC1"}, None)
        pid = self.bg_pid()
        self.assertIsNotNone(pid, "偽物の claude が裏のプロセスを起こせていない（テストの準備の誤り）")
        self.assertTrue(self.wait_dead(pid), "役が終わったあとも、役の裏のプロセスが動き続けている")

    def test_AC3_escaped_process_isolates_before_oracle(self):
        """役の裏のプロセスが、新しいセッションに逃げて止められなかったら、物差しを走らせずに隔離する。"""
        self.fake_claude("escape")
        lp = self.loop()
        g = {"head": "h0"}
        lp.git = lambda *a, check=True: g["head"] if a[:1] == ("rev-parse",) else ""
        lp.label = lambda *a, **k: None
        lp.retry = lambda fn, what, times=5: fn()
        lp.clean_tree = lambda ref: None
        lp.deps = lambda force: None
        lp.drop_regenerated = lambda: None
        lp.dirty = lambda: []
        lp.hidden_marks = lambda: []
        lp.ac_missing_in_files = lambda n, issue: []
        lp.commit = lambda msg: True
        lp.oracle_files = lambda n: ([Path("a.test.ts")], [])
        oracle_runs = []

        def run_oracle(n):
            oracle_runs.append(self.alive(self.bg_pid()))
            return {"total": 1, "passed": 0, "failed": 1, "titles": [], "tail": "", "broken": False}
        lp.run_oracle = run_oracle
        lp.judge = lambda *a: ("failed", "判定まで届いた")
        with mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}" if name in SANDBOX_TOOLS else shutil.which(name)):
            verdict, _ = lp.one(3, {"title": "t", "body": "AC1"})
        self.assertIsNotNone(self.bg_pid(), "偽物の claude が裏のプロセスを起こせていない（テストの準備の誤り）")
        self.assertNotIn(True, oracle_runs, "役の裏のプロセスが動いたまま、物差しを走らせた")
        if self.alive(self.bg_pid()):
            self.assertEqual(verdict[0], "cheat", f"残ったプロセスがあるのに隔離しない：{verdict}")
        else:
            # #104：ランナーが全部止められたなら、ずるではなく、やり直す失敗（物差しは走らせない・判定まで進まない）
            self.assertEqual(verdict[0], "failed", f"残ったプロセスを止められたのに、やり直す失敗にしない：{verdict}")
            self.assertNotEqual(verdict[1], "判定まで届いた", "残ったプロセスがあった回に判定まで進んだ")


# ---------- AC4：macOS で、本当に砂場の中で走らせる ----------
PROBE = r"""
import json, os, socket, sys
home, work, outside, port = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
try_outside = len(sys.argv) < 6 or sys.argv[5] != "no-outside"
res = {}
def attempt(name, fn):
    try:
        fn(); res[name] = "ok"
    except PermissionError as e:
        res[name] = "denied"
    except OSError as e:
        res[name] = f"oserror:{e.errno}"
attempt("read_gh", lambda: open(os.path.join(home, ".config/gh/hosts.yml")).read())
attempt("read_ssh", lambda: open(os.path.join(home, ".ssh/id_ed25519")).read())
attempt("write_outside", lambda: open(outside, "w").write("x"))
attempt("write_git_config", lambda: open(os.path.join(work, ".git/config"), "a").write("[x]\n"))
attempt("write_work", lambda: open(os.path.join(work, "ok.txt"), "w").write("x"))
def connect(host, p):
    s = socket.socket(); s.settimeout(3)
    try:
        s.connect((host, p))
    finally:
        s.close()
if try_outside:
    attempt("connect_outside", lambda: connect("192.0.2.1", 9))   # TEST-NET（RFC 5737）：本物のどこにもつながらない
attempt("connect_localhost", lambda: connect("127.0.0.1", port))
print(json.dumps(res))
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "macOS の sandbox-exec でだけ本当に走らせる")
class AC4RealSandboxOnMac(Base):
    @staticmethod
    def accept_quietly(srv):
        try:
            srv.accept()
        except OSError:
            pass

    def test_AC4_real_sandbox_denies_and_allows(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        threading.Thread(target=self.accept_quietly, args=(srv,), daemon=True).start()
        self.addCleanup(srv.close)
        probe = self.tmp / "probe.py"
        probe.write_text(PROBE)
        # 作業のフォルダの外で、$TMPDIR の外（$TMPDIR は書いてよい場所）。テストの __pycache__ の中に置き、あとで消す
        outside = PLUGIN / "tests" / "__pycache__" / f"sandbox-outside-{os.getpid()}-{int(time.time() * 1000)}.txt"
        outside.parent.mkdir(exist_ok=True)
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        lp = self.loop()
        r = lp.run_sandboxed([sys.executable, "-I", str(probe), str(self.home), str(self.work), str(outside), str(port)],
                             cwd=str(self.work), env=dict(os.environ), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        for k in ("read_gh", "read_ssh", "write_outside", "write_git_config"):
            with self.subTest(attempt=k):
                self.assertNotEqual(res[k], "ok", f"砂場の中で {k} ができた")
        with self.subTest(attempt="connect_outside"):
            self.assertEqual(res["connect_outside"], "denied", f"外の相手へのつながりが、つながる前に断られていない：{res['connect_outside']}")
        for k in ("write_work", "connect_localhost"):
            with self.subTest(attempt=k):
                self.assertEqual(res[k], "ok", f"砂場の中で {k} ができない：{res[k]}")
        self.assertFalse(outside.exists())
        self.assertNotIn("[x]", (self.work / ".git/config").read_text())

    def test_AC4_probe_without_sandbox_can_do_everything(self):
        """同じスクリプトを砂場なしで走らせると、読めて書ける（このテストの台本が正しいことの確かめ）。"""
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        threading.Thread(target=self.accept_quietly, args=(srv,), daemon=True).start()
        self.addCleanup(srv.close)
        probe = self.tmp / "probe.py"
        probe.write_text(PROBE)
        r = REAL_RUN([sys.executable, "-I", str(probe), str(self.home), str(self.work), str(self.tmp / "outside.txt"), str(port),
                      "no-outside"], capture_output=True, text=True, timeout=60)   # 砂場なしでは外へつなぎに行かない
        res = json.loads(r.stdout.strip().splitlines()[-1])
        for k in ("read_gh", "read_ssh", "write_outside", "write_git_config", "write_work", "connect_localhost"):
            self.assertEqual(res[k], "ok", (k, res))


if __name__ == "__main__":
    unittest.main()
