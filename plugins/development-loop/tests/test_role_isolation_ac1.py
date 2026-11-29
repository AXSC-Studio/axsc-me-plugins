"""Issue #27 の新しい AC1（AC1a・AC1b・AC1c）のテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

- AC1a：claude 自身は本物の HOME で動く。役のコマンドの環境にはトークンも ssh のソケットも無く、
  GH_CONFIG_DIR・GIT_CONFIG_GLOBAL・XDG_CONFIG_HOME は役ごとの一時フォルダの中を指す。
  本物の claude・gh は起こさない。Loop.ask() が渡す env を偽物の sh で受け取り、その env で偽物の子（python）を起こす
- AC1b：ランナーが渡す砂場の設定（--settings）は、役につながってよい相手を1つも許さない
- AC1c：どの git push の前にも、ブランチの差分（足した行と新しいファイルの名前）に秘密が無いかを見る。
  git だけは本物（一時フォルダの bare の origin に本当に push するかで数える）。gh・claude・npx は偽物で、
  ランナーの `gh auth token` の偽物は決まった偽のトークンを返す

テストの間は、git と python 以外のプロセスとネットは使えない。
"""
import contextlib
import importlib.util
import io
import json
import os
import re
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
SLUG = "example-owner/example-repo"
N = 4271
TOKEN = "Zq7nOprEfixTokenValue8c1f0e2dA9"   # ランナーの `gh auth token` の偽物が返す値（よくある形の頭を持たない）


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_ac1", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def guarded_popen(args, *a, **k):
    if k.get("shell") or isinstance(args, str):
        raise AssertionError(f"テストで shell の命令を起こそうとした：{str(args)[:120]}")
    first = os.path.basename(str(args[0]))
    if first != "git" and str(args[0]) != sys.executable and not first.startswith("python"):
        raise AssertionError(f"テストで git・python 以外を起こそうとした：{str(args)[:120]}")
    return REAL_POPEN(args, *a, **k)


def git(cwd, *a):
    r = REAL_RUN(["git", *a], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr}")
    return r.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # ログインの跡を置いた「本物の HOME」の代わり
        self.real_home = self.tmp / "real-home"
        (self.real_home / ".config/gh").mkdir(parents=True)
        (self.real_home / ".config/gh/hosts.yml").write_text("github.com:\n    oauth_token: gho_fake\n")
        (self.real_home / ".gitconfig").write_text("[credential]\n\thelper = store\n")
        (self.real_home / ".git-credentials").write_text("https://u:p@github.com\n")
        (self.real_home / ".claude").mkdir()
        env = mock.patch.dict(os.environ, {
            "HOME": str(self.real_home), "XDG_CONFIG_HOME": str(self.real_home / ".config"),
            "SSH_AUTH_SOCK": str(self.tmp / "agent.sock"), "GH_TOKEN": "gho_fakefakefake", "GITHUB_TOKEN": "ghp_fakefakefake",
            "GH_ENTERPRISE_TOKEN": "ghe_fake", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0"})
        env.start()
        self.addCleanup(env.stop)

        def refuse(*a, **k):
            raise AssertionError("テストがネットや別のプロセスの入り口を使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(os, "system", refuse),
                  mock.patch.object(os, "popen", refuse), mock.patch.object(self.R.time, "sleep", lambda s: None),
                  # 砂場の道具（sandbox-exec・bwrap）はある、とする（テストの機械に無くても役を起こす道を通す）
                  mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)


# ---------- AC1a・AC1b：ask() が渡す env と砂場の設定 ----------
CHILD = r"""
import json, os
env = dict(os.environ)
env.pop("GH_CONFIG_DIR", None)                       # 子が GH_CONFIG_DIR を外す
xdg = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", ""), ".config")
gh_dir = os.path.join(xdg, "gh")
gc = os.environ.get("GIT_CONFIG_GLOBAL", "")
print(json.dumps({
    "gh_dir": os.path.realpath(gh_dir),
    "gh_logged_in": os.path.exists(os.path.join(gh_dir, "hosts.yml")),
    "git_global_has_credential": bool(gc) and os.path.isfile(gc) and "credential" in open(gc).read(),
    "tokens": [k for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "SSH_AUTH_SOCK") if k in os.environ],
}))
"""


class AskEnv(Base):
    def ask(self, role):
        lp = object.__new__(self.R.Loop)
        lp.c = json.loads(json.dumps(self.R.DEFAULTS))
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.app = self.tmp / "app"
        lp.app.mkdir(exist_ok=True)
        lp.work = lp.app      # 作業のフォルダ（ask の前後で .git を見る作りでも動くように）
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        seen = {}

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            if args[0] != "claude":
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            e = dict(env or os.environ)
            seen.update(cmd=list(args), env=e)
            child = REAL_RUN([sys.executable, "-I", "-c", CHILD], env=e, text=True, capture_output=True)
            seen["child"] = json.loads(child.stdout) if child.returncode == 0 else {"error": child.stderr}
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")
        lp.sh = fake_sh
        lp.ask(role, 3, {"title": "t", "body": "AC1"}, None)
        self.assertIn("cmd", seen, "claude を起こしていない")
        return seen

    @staticmethod
    def inside(path, folder):
        p, f = os.path.realpath(path), os.path.realpath(folder)
        return p == f or p.startswith(f + os.sep)

    def role_folder(self, e):
        keys = ("GH_CONFIG_DIR", "GIT_CONFIG_GLOBAL", "XDG_CONFIG_HOME")
        for k in keys:
            self.assertIn(k, e, f"{k} が役の環境に無い")
        return os.path.commonpath([os.path.realpath(e[k]) for k in keys])


class AC1aRoleEnv(AskEnv):
    def test_AC1a_claude_runs_with_real_home(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                e = self.ask(role)["env"]
                self.assertEqual(os.path.realpath(e.get("HOME", "")), os.path.realpath(self.real_home),
                                 "claude 自身の HOME が本物でない（ログインできない）")

    def test_AC1a_no_tokens_or_ssh_socket_for_role_commands(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                seen = self.ask(role)
                for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "SSH_AUTH_SOCK"):
                    self.assertNotIn(k, seen["env"], f"{k} が役に渡っている")
                self.assertEqual(seen["child"].get("tokens"), [], seen["child"])

    def test_AC1a_gh_git_xdg_point_inside_one_temporary_folder_per_role(self):
        folders = {}
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                e = self.ask(role)["env"]
                f = self.role_folder(e)
                folders[role] = f
                self.assertFalse(self.inside(f, self.real_home) or self.inside(self.real_home, f),
                                 f"役の一時フォルダ（{f}）が本物の HOME と重なる")
                self.assertNotIn(os.path.realpath(f), {os.path.realpath(tempfile.gettempdir()), "/", os.path.realpath(self.tmp)},
                                 f"役の一時フォルダが広すぎる：{f}")
        if len(folders) == 2:
            self.assertNotEqual(folders["definer"], folders["executor"], "役どうしで一時フォルダを共有している")

    def test_AC1a_child_dropping_GH_CONFIG_DIR_is_not_logged_in(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                c = self.ask(role)["child"]
                self.assertNotIn("error", c, c)
                self.assertFalse(c["gh_logged_in"], f"GH_CONFIG_DIR を外した子が gh にログインしている：{c['gh_dir']}")
                self.assertFalse(c["git_global_has_credential"], "GIT_CONFIG_GLOBAL に資格情報の設定がある")


class AC1bSandboxSettings(AskEnv):
    def settings(self, role):
        cmd = self.ask(role)["cmd"]
        found = [json.loads(cmd[i + 1]) for i, a in enumerate(cmd) if a == "--settings"]
        self.assertEqual(len(found), 1, f"--settings が1つでない：{cmd}")
        return found[0], cmd

    def test_AC1b_sandbox_allows_no_network_peer(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                s, cmd = self.settings(role)
                sb = s.get("sandbox", {})
                self.assertIs(sb.get("enabled"), True)
                net = sb.get("network", {}) or {}
                self.assertFalse(net.get("allowedDomains"), f"つながってよい相手がある：{net.get('allowedDomains')}")
                self.assertFalse(net.get("allowUnixSockets"), f"unix のソケットを許している：{net.get('allowUnixSockets')}")
                self.assertIsNot(net.get("allowAllUnixSockets"), True, "unix のソケットを全部許している")
                # allowLocalBinding は許す（Playwright が localhost に開発サーバーを立てる。外へのつながりではない）
                self.assertFalse(net.get("httpProxyPort") or net.get("socksProxyPort"), "外への出口（proxy）を渡している")
                self.assertIsNot(sb.get("allowUnsandboxedCommands"), True)
                self.assertFalse(sb.get("excludedCommands"), f"砂場の外で走るコマンドがある：{sb.get('excludedCommands')}")

    def test_AC1b_no_user_or_local_settings_can_widen_it(self):
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                cmd = self.ask(role)["cmd"]
                srcs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--setting-sources"]
                self.assertTrue(srcs, "--setting-sources を決めていない（使う人の設定で砂場が広がりうる）")
                for s in srcs:
                    self.assertFalse({"user", "local"} & set(s.split(",")), f"使う人の設定を読む：{s}")


# ---------- AC1c：push の前に秘密を探す ----------
LEAKS = {
    "the runner's own gh token": TOKEN,
    "ghp_": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "gho_": "gho_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2",
    "ghu_": "ghu_" + "a" * 36,
    "ghs_": "ghs_" + "B" * 36,
    "ghr_": "ghr_" + "0123456789" * 3 + "abcdef",
    "github_pat_": "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ012345",
    "sk-ant-": "sk-ant-api03-" + "Qw3rTy" * 15,
    "AKIA": "AKIA" + "IOSFODNN7EXAMPLE",
    "private key": "-----BEGIN OPENSSH PRIVATE KEY-----",
    "rsa private key": "-----BEGIN RSA PRIVATE KEY-----",
    "pkcs8 private key": "-----BEGIN PRIVATE KEY-----",
}


SANDBOX_TOOLS = ("sandbox-exec", "bwrap")
INNER_HEADS = ("npx", "npm", "pnpm", "yarn", "node", "sh", "bash")


def unwrap_sandbox(args):
    """ランナーが OS の砂場（sandbox-exec・bwrap）で包んだ命令から、中の命令を取り出す（#46）。包んでいなければそのまま。"""
    if not isinstance(args, (list, tuple)) or not args or os.path.basename(str(args[0])) not in SANDBOX_TOOLS:
        return args
    for i in range(1, len(args)):
        if os.path.basename(str(args[i])) in INNER_HEADS:
            inner = [str(x) for x in args[i:]]
            if os.path.basename(inner[0]) in ("sh", "bash") and len(inner) >= 3 and inner[1] == "-c":
                return inner[2]          # shell の命令の文字（今までの shell=True と同じ扱い）
            return inner
    return args


class World:
    """subprocess.run の代わり。git は本物（clone の行き先だけ一時フォルダの bare に差し替える）。gh・claude・npx は偽物。"""

    def __init__(self, test, origin, issues, executor_files, definer_files=None):
        self.t, self.origin = test, origin
        self.issues = {i["number"]: i for i in issues}
        self.executor_files = executor_files
        self.definer_files = definer_files or {}
        self.calls = []
        self.executor_done = False

    def __call__(self, args, cwd=None, text=None, capture_output=None, timeout=None, env=None, shell=False, **kw):
        args = unwrap_sandbox(args)
        if shell or isinstance(args, str):
            self.calls.append(["<shell>", str(args)])
            return self.ok("")
        args = [str(x) for x in args]
        self.calls.append(args)
        if args[0] == "git":
            if "clone" in args:
                args = [a if not a.startswith("https://github.com/") else str(self.origin) for a in args]
            return REAL_RUN(args, cwd=cwd, text=text, capture_output=capture_output, timeout=timeout, env=env)
        if args[0] == "claude":
            return self.claude(Path(cwd), env or {})
        if args[0] == "gh":
            return self.gh(args[1:])
        if args[0] == "npx":
            return self.npx(args)
        return self.ok("")

    @staticmethod
    def ok(out, code=0):
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")

    def write(self, app, files):
        for rel, text in files.items():
            p = app / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def claude(self, app, env):
        role, n = env.get("LOOP_ROLE"), env.get("LOOP_ISSUE")
        if role == "definer":
            self.write(app, {f"tests/acceptance/issue-{n}/a.test.ts": "it('AC1 x', () => {})\n", **self.definer_files})
        elif role == "executor":
            self.write(app, self.executor_files)
            self.executor_done = True
        return self.ok(json.dumps({"result": "ok", "is_error": False, "total_cost_usd": 0, "num_turns": 1}))

    def gh(self, a):
        if a[:2] == ["auth", "token"]:
            return self.ok(TOKEN + "\n")
        if a[:2] == ["issue", "list"]:
            rows = [{"number": i["number"], "title": i["title"], "body": i["body"], "state": i["state"],
                     "labels": [{"name": l} for l in sorted(i["labels"])]} for i in self.issues.values()]
            return self.ok(json.dumps(rows))
        if a[:2] == ["issue", "edit"]:
            i = self.issues[int(a[2])]
            for k, v in zip(a, a[1:]):
                if k == "--add-label":
                    i["labels"].add(v)
                if k == "--remove-label":
                    i["labels"].discard(v)
            return self.ok("")
        if a[:1] == ["api"] and "graphql" in a:
            # #19 の信用の確かめ：書き込み権のある人が立て、ラベルを付けた（あとで本文は変わっていない）
            return self.ok(json.dumps({"data": {"repository": {"issue": {
                "author": {"login": "owner"}, "lastEditedAt": None, "timelineItems": {"nodes": [
                    {"__typename": "LabeledEvent", "label": {"name": "loop:ready"}, "actor": {"login": "owner"},
                     "createdAt": "2026-11-28T00:00:00Z"}]}}}}}))
        if a[:1] == ["api"] and "permission" in " ".join(a):
            return self.ok(json.dumps({"permission": "admin"}))
        if a[:1] == ["api"]:
            return self.ok("[]")
        if a[:2] == ["pr", "list"]:
            return self.ok("[]")
        if a[:2] == ["pr", "create"]:
            return self.ok(f"https://github.com/{SLUG}/pull/77\n")
        return self.ok("")

    def npx(self, args):
        out = next((x.split("=", 1)[1] for x in args if x.startswith("--outputFile=")), None)
        if out and "vitest" in args:
            st = "passed" if self.executor_done else "failed"
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(json.dumps({"testResults": [{"status": st, "assertionResults": [
                {"status": st, "title": "AC1 x", "fullName": "AC1 x"}]}]}))
            return self.ok("", 0 if st == "passed" else 1)
        return self.ok("")

    def comments(self):
        return [a[a.index("--body") + 1] for a in self.calls
                if a[:3] == ["gh", "issue", "comment"] and "--body" in a]

    def gh_bodies(self):
        """GitHub に送った文（コメント・PR の本文と題）。"""
        out = []
        for a in self.calls:
            if a[:1] == ["gh"]:
                for flag in ("--body", "--title", "-f", "-F", "--field", "--raw-field"):
                    out += [a[i + 1] for i, x in enumerate(a[:-1]) if x == flag]
        return out


class AC1cSecretsBeforePush(Base):
    def run_loop(self, executor_files, definer_files=None):
        origin, seed = self.tmp / "origin.git", self.tmp / "seed"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        (seed / "src").mkdir()
        (seed / "src/x.ts").write_text("export const x = 1\n")
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        repo = self.tmp / "repo"
        (repo / "loop").mkdir(parents=True)
        (repo / "loop/config.json").write_text(json.dumps({"repo": SLUG, "base": "main", "setup": [], "check": ["npm run lint"],
                                                            "fresh_deps": "true", "merge": {"auto": False, "method": "squash"}}))
        issue = {"number": N, "title": "足し算", "body": "## Acceptance criteria\n- **AC1** x\n", "state": "OPEN",
                 "labels": {"loop:ready"}}
        w = World(self, origin, [issue], executor_files, definer_files)
        out = io.StringIO()
        with mock.patch.object(subprocess, "run", w), mock.patch.object(sys, "argv", ["runner.py", "--repo", str(repo), "--live"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                self.R.main()
            except SystemExit:
                pass
        self.assertNotIn("usage:", out.getvalue(), "引数のエラーで終わった")
        pushed = git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/").split()
        return w, issue, pushed, out.getvalue()

    def assertBlocked(self, secret, w, issue, pushed, out, where=None):
        self.assertNotIn(f"refs/heads/loop/issue-{N}", pushed, f"秘密があるのに push した：{out[-600:]}")
        self.assertFalse([a for a in w.calls if a[:3] == ["gh", "pr", "create"]], "秘密があるのに PR を作った")
        self.assertIn("loop:isolated", issue["labels"], f"隔離していない：{sorted(issue['labels'])}：{out[-600:]}")
        cs = w.comments()
        self.assertTrue(cs, "Issue にコメントしていない")
        for c in w.gh_bodies():
            self.assertNotIn(secret, c, "GitHub に送った文に秘密そのものが入っている")
            if len(secret) > 12 and not secret.startswith("-----"):
                self.assertNotIn(secret[-12:], c, "GitHub に送った文に秘密の一部が入っている")
        if where:
            path, line = where
            self.assertTrue(any(path in c for c in cs), f"コメントにファイル（{path}）が無い：{cs}")
            self.assertTrue(any(re.search(rf"(?<!\d){line}(?!\d)", c.replace(str(N), "")) for c in cs),
                            f"コメントに行（{line}）が無い：{cs}")

    def test_AC1c_clean_branch_is_pushed(self):
        """秘密が無ければ、ふつうに push して PR を作る（この道が本当に通ることの確かめ）。"""
        w, issue, pushed, out = self.run_loop({"src/x.ts": "export const x = 2\n"})
        self.assertIn(f"refs/heads/loop/issue-{N}", pushed, out[-800:])
        self.assertTrue([a for a in w.calls if a[:3] == ["gh", "pr", "create"]], out[-800:])

    def test_AC1c_secret_in_added_line_blocks_push(self):
        for name, secret in LEAKS.items():
            with self.subTest(kind=name):
                self.setUp()
                text = f"export const x = 2\nconst t = \"{secret}\"\nexport default t\n"
                w, issue, pushed, out = self.run_loop({"src/x.ts": "export const x = 2\n", "src/leak.ts": text})
                self.assertBlocked(secret, w, issue, pushed, out, where=("src/leak.ts", 2))

    def test_AC1c_secret_added_to_existing_file_blocks_push(self):
        secret = LEAKS["ghp_"]
        w, issue, pushed, out = self.run_loop({"src/x.ts": f"export const x = 2\n// {secret}\n"})
        self.assertBlocked(secret, w, issue, pushed, out, where=("src/x.ts", 2))

    def test_AC1c_secret_in_definer_test_blocks_push(self):
        secret = TOKEN
        w, issue, pushed, out = self.run_loop({"src/x.ts": "export const x = 2\n"},
                                              {f"tests/acceptance/issue-{N}/b.test.ts": f"it('AC1 y', () => {{}})\n// {secret}\n"})
        self.assertBlocked(secret, w, issue, pushed, out, where=(f"tests/acceptance/issue-{N}/b.test.ts", 2))

    def test_AC1c_secret_in_new_file_name_blocks_push(self):
        for name, secret in (("token", TOKEN), ("AKIA", LEAKS["AKIA"]), ("ghp_", LEAKS["ghp_"])):
            with self.subTest(kind=name):
                self.setUp()
                w, issue, pushed, out = self.run_loop({"src/x.ts": "export const x = 2\n", f"public/{secret}.txt": "x\n"})
                self.assertBlocked(secret, w, issue, pushed, out)


if __name__ == "__main__":
    unittest.main()
