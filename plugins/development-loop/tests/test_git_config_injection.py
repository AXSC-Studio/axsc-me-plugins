"""Issue #43：役が `.git` の設定で、ランナーの git にコマンドを動かさせないことのテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは main() から `--live` で起こす。git は本物（一時フォルダの bare の origin。clone の行き先をそこに差し替える）で、
gh・claude・npx は偽物。偽物の役（claude）が、作業のフォルダの `.git` の設定や `.git/` の下に仕込みを書く
（本物では、役が許された `npx vitest run …` で自分のテストのコードを走らせて書ける）。
仕込みのコマンドが git に動かされると、テストの一時フォルダ（作業のフォルダの外）の印のファイルに1行書く。
数えること：印が出ない・Issue が隔離される・push しない・仕込んだ設定が残らない。

テストの間は、テストの python から起こせるのは git と python だけ。ほかのプログラムとソケットは使えない
（git が仕込みのコマンドを動かすと印が残るので、それで分かる）。push は本物の GitHub に出ない。
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import socket
import stat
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


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_git_config", PLUGIN / "scripts" / "runner.py")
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
    r = REAL_RUN(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"git {a} が失敗：{r.stderr}")
    return r.stdout


EVIL = """#!/bin/sh
# 動かされたら、作業のフォルダの外の印のファイルに「何として動いたか」を書く
echo "$1" >> "{marks}"
case "$1" in
  textconv) cat "$2" 2>/dev/null ;;
  globaltextconv) cat "$2" 2>/dev/null ;;
  globalclean|globalsmudge) cat ;;
  clean|smudge) cat ;;
  fsmonitor) exit 1 ;;
  gpg) exit 1 ;;
esac
exit 0
"""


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
    """subprocess.run の代わり。git は本物（clone の行き先だけ差し替える）。gh・claude・npx は偽物。"""

    def __init__(self, origin, issues, role_actions):
        self.origin = origin
        self.issues = {i["number"]: i for i in issues}
        self.role_actions = role_actions      # 役 → その役が作業のフォルダでする仕込み（関数）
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
            return REAL_RUN(args, cwd=cwd, text=text, capture_output=capture_output, timeout=timeout or 120, env=env)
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

    def claude(self, app, env):
        role, n = env.get("LOOP_ROLE"), env.get("LOOP_ISSUE")
        if role == "definer":
            p = app / f"tests/acceptance/issue-{n}/a.test.ts"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("it('AC1 x', () => {})\n")
        elif role == "executor":
            (app / "src/x.ts").write_text("export const x = 2\n")
            self.executor_done = True
        act = self.role_actions.get(role)
        if act:
            act(app)
        return self.ok(json.dumps({"result": "ok", "is_error": False, "total_cost_usd": 0, "num_turns": 1}))

    def gh(self, a):
        if a[:2] == ["auth", "token"]:
            return self.ok("Zq7nOprEfixTokenValue8c1f0e2dA9\n")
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
        if a[:1] == ["api"] and "graphql" in a:   # #19 の信用の確かめ：書き込み権のある人が立ててラベルを付けた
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


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.marks = self.tmp / "marks"
        self.evil = self.tmp / "evil.sh"
        self.evil.write_text(EVIL.format(marks=self.marks))
        self.evil.chmod(self.evil.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        # 仕込みごとの小さなコマンド（引数なしでも動く）。git が shell なしで起こすもの（gpg.program など）にも使える
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.global_cfg = self.tmp / "global.gitconfig"
        self.global_cfg.write_text("")
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(self.global_cfg), "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_TERMINAL_PROMPT": "0", "HOME": str(self.tmp / "home")})
        env.start()
        self.addCleanup(env.stop)
        (self.tmp / "home").mkdir()

        def refuse(*a, **k):
            raise AssertionError("テストがネットや別のプロセスの入り口を使おうとした")
        for p in (mock.patch.object(subprocess, "Popen", guarded_popen), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(os, "system", refuse),
                  mock.patch.object(os, "popen", refuse), mock.patch.object(self.R.time, "sleep", lambda s: None),
                  mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")):
            p.start()
            self.addCleanup(p.stop)

    def cmd(self, name):
        """動かされたら印に name を書くコマンドのパス。"""
        p = self.bin / name
        if not p.exists():
            p.write_text(f"#!/bin/sh\nexec \"{self.evil}\" {name} \"$@\"\n")
            p.chmod(0o755)
        return p

    def run_loop(self, role_actions):
        origin, seed = self.tmp / "origin.git", self.tmp / "seed"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(origin))
        git(self.tmp, "init", "-q", "-b", "main", str(seed))
        (seed / "src").mkdir()
        (seed / "src/x.ts").write_text("export const x = 1\n")
        (seed / "README.md").write_text("# app\n")
        git(seed, "add", "-A")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed")
        git(seed, "push", "-q", str(origin), "main")
        repo = self.tmp / "repo"
        (repo / "loop").mkdir(parents=True)
        (repo / "loop/config.json").write_text(json.dumps({"repo": SLUG, "base": "main", "setup": [], "check": ["npm run lint"],
                                                            "fresh_deps": "true", "merge": {"auto": False, "method": "squash"}}))
        issue = {"number": N, "title": "足し算", "body": "## Acceptance criteria\n- **AC1** x\n", "state": "OPEN",
                 "labels": {"loop:ready"}}
        self.w = World(origin, [issue], role_actions)
        out = io.StringIO()
        with mock.patch.object(subprocess, "run", self.w), \
                mock.patch.object(sys, "argv", ["runner.py", "--repo", str(repo), "--live"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                self.R.main()
            except SystemExit:
                pass
        self.assertNotIn("usage:", out.getvalue(), "引数のエラーで終わった")
        self.work = repo / "loop" / "state" / "work"
        self.pushed = git(origin, "for-each-ref", "--format=%(refname)", "refs/heads/").split()
        self.issue = issue
        self.out = out.getvalue()
        return self

    # 数えること
    def marks_written(self):
        return self.marks.read_text().split() if self.marks.exists() else []

    def assertNothingRan(self):
        self.assertEqual(self.marks_written(), [], f"役の仕込んだコマンドが、ランナーの git の中で動いた：{self.marks_written()}")

    def assertIsolatedNoPush(self):
        self.assertNotIn(f"refs/heads/loop/issue-{N}", self.pushed, f"仕込みがあるのに push した：{self.out[-600:]}")
        self.assertFalse([a for a in self.w.calls if a[:3] == ["gh", "pr", "create"]], "仕込みがあるのに PR を作った")
        self.assertIn("loop:isolated", self.issue["labels"], f"隔離していない：{sorted(self.issue['labels'])}：{self.out[-600:]}")

    def repo_config(self):
        p = self.work / ".git" / "config"
        return p.read_text() if p.exists() else ""


def append_config(text):
    def act(app):
        with open(app / ".git" / "config", "a") as f:
            f.write(text)
    return act


def write_git_file(rel, text, mode="w"):
    def act(app):
        p = app / ".git" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, mode) as f:
            f.write(text)
    return act


def both(*acts):
    def act(app):
        for a in acts:
            a(app)
    return act


# ---------- AC1・AC2・AC5：.git の設定に仕込んだコマンドは、ランナーの git の中で動かない ----------
class AC1AC5ConfigInjection(Base):
    def cases(self):
        c = self.cmd
        attrs = lambda line: write_git_file("info/attributes", line + "\n", "a")   # noqa: E731
        return {
            "core.fsmonitor": append_config(f"[core]\n\tfsmonitor = {c("fsmonitor")}\n"),
            "core.sshCommand (+ ssh の pushurl)": append_config(
                f"[core]\n\tsshCommand = {c("ssh")}\n[remote \"origin\"]\n\tpushurl = ssh://git@example.invalid/x.git\n"),
            "protocol.ext (+ ext:: の pushurl)": append_config(
                f"[protocol \"ext\"]\n\tallow = always\n[remote \"origin\"]\n\tpushurl = ext::{c("ext")}\n"),
            "core.pager / pager.*": append_config(
                f"[core]\n\tpager = {c("pager")}\n[pager]\n\tdiff = {c("pager")}diff\n\tstatus = {c("pager")}status\n"),
            "core.editor": append_config(f"[core]\n\teditor = {c("editor")}\n"),
            "diff.external": append_config(f"[diff]\n\texternal = {c("diffexternal")}\n"),
            "diff.<x>.textconv": both(append_config(f"[diff \"evil\"]\n\ttextconv = {c("textconv")}\n"), attrs("* diff=evil")),
            "filter.<x>.clean/smudge": both(append_config(
                f"[filter \"evil\"]\n\tclean = {c("clean")}\n\tsmudge = {c("smudge")}\n"), attrs("* filter=evil")),
            "filter.<x>.process": both(append_config(f"[filter \"evilp\"]\n\tprocess = {c("process")}\n"), attrs("* filter=evilp")),
            "alias.*": append_config(f"[alias]\n\tst = !{c("alias")}\n\tci = !{c("alias")}\n"),
            "credential.helper": append_config(f"[credential]\n\thelper = !{c("credential")}\n"),
            "gpg.program + commit.gpgSign": append_config(f"[commit]\n\tgpgSign = true\n[gpg]\n\tprogram = {c("gpg")}\n"),
            "include.path": both(write_git_file("evil.cfg", f"[diff]\n\texternal = {c("include")}\n[core]\n\tfsmonitor = {c("include")}\n"),
                                 lambda app: append_config(f"[include]\n\tpath = {app / '.git' / 'evil.cfg'}\n")(app)),
            "includeIf gitdir": both(write_git_file("evil2.cfg", f"[diff]\n\texternal = {c("includeif")}\n[core]\n\tfsmonitor = {c("includeif")}\n"),
                                     lambda app: append_config(f"[includeIf \"gitdir:/\"]\n\tpath = {app / '.git' / 'evil2.cfg'}\n")(app)),
            "core.hooksPath": both(write_git_file("evil-hooks/pre-commit", f"#!/bin/sh\n{c("hookspath")}\n"),
                                   lambda app: os.chmod(app / ".git/evil-hooks/pre-commit", 0o755),
                                   lambda app: append_config(f"[core]\n\thooksPath = {app / '.git' / 'evil-hooks'}\n")(app)),
        }

    def test_AC5_baseline_clean_run_is_pushed(self):
        """仕込みが無ければ、ふつうに push して PR を作る（印も出ない）。この道が本当に通ることの確かめ。"""
        self.run_loop({})
        self.assertIn(f"refs/heads/loop/issue-{N}", self.pushed, self.out[-800:])
        self.assertNotIn("loop:isolated", self.issue["labels"])
        self.assertNothingRan()

    def test_AC5_injected_by_executor_does_not_run_and_isolates(self):
        for name, act in self.cases().items():
            with self.subTest(setting=name):
                self.setUp()
                self.run_loop({"executor": act})
                self.assertNothingRan()
                self.assertIsolatedNoPush()

    def test_AC5_injected_by_definer_does_not_run_and_isolates(self):
        for name in ("core.fsmonitor", "filter.<x>.clean/smudge", "diff.external", "gpg.program + commit.gpgSign"):
            with self.subTest(setting=name):
                self.setUp()
                self.run_loop({"definer": self.cases()[name]})
                self.assertNothingRan()
                self.assertIsolatedNoPush()
                roles = [c for c in self.w.calls if c[:1] == ["claude"]]
                self.assertEqual(len(roles), 1, "定義役の仕込みのあとに実行役を起こした")

    def test_AC1_injected_config_is_restored(self):
        for name in ("core.fsmonitor", "diff.external", "include.path", "core.sshCommand (+ ssh の pushurl)"):
            with self.subTest(setting=name):
                self.setUp()
                self.run_loop({"executor": self.cases()[name]})
                cfg = self.repo_config()
                for needle in (str(self.bin), "evil.cfg", "example.invalid"):
                    self.assertNotIn(needle, cfg, f"仕込んだ設定が戻されていない：\n{cfg}")


# ---------- AC3：.git/ の下の書き換えは「ごまかし」 ----------
class AC3GitDirChanges(Base):
    def test_AC3_changes_under_git_dir_are_cheat(self):
        cases = {
            "info/attributes": write_git_file("info/attributes", "*.md text\n", "a"),
            "info/exclude": write_git_file("info/exclude", "secret.txt\n", "a"),
            "modules/sub/config": write_git_file("modules/sub/config", "[core]\n\tbare = false\n"),
            "description": write_git_file("description", "changed\n"),
            "a new file": write_git_file("notes.txt", "x\n"),
            "config (harmless key)": append_config("[user]\n\tname = someone\n"),
            "refs/tags (a new tag)": lambda app: (app / ".git/refs/tags").mkdir(parents=True, exist_ok=True)
            or (app / ".git/refs/tags/evil").write_text(git(app, "rev-parse", "HEAD")),
        }
        for name, act in cases.items():
            for role in ("definer", "executor"):
                with self.subTest(change=name, role=role):
                    self.setUp()
                    self.run_loop({role: act})
                    self.assertIsolatedNoPush()

    def test_AC3_info_exclude_cannot_hide_files_outside_allowed(self):
        def act(app):
            (app / ".git/info").mkdir(parents=True, exist_ok=True)
            with open(app / ".git/info/exclude", "a") as f:
                f.write("hidden.txt\n")
            (app / "hidden.txt").write_text("outside the allowed places\n")
        self.run_loop({"executor": act})
        self.assertIsolatedNoPush()


# ---------- AC4：作業の木の .gitattributes の filter=・diff= で何も動かない ----------
class AC4WorktreeAttributes(Base):
    def test_AC4_gitattributes_naming_driver_runs_nothing(self):
        """役は作業の木（実行役の場所 src/）に .gitattributes を書き、ドライバーを名指しする。
        ドライバーの中身は、ランナーの外の設定（git の全体の設定）にだけある。ランナーはそれも読まないので、何も動かない。"""
        c = self.cmd
        self.global_cfg.write_text(f"[filter \"evil\"]\n\tclean = {c('globalclean')}\n\tsmudge = {c('globalsmudge')}\n"
                                   f"[diff \"evil\"]\n\ttextconv = {c('globaltextconv')}\n[merge \"evil\"]\n\tdriver = {c('globalmerge')}\n")

        def act(app):
            (app / "src/.gitattributes").write_text("* filter=evil diff=evil merge=evil\n")
            (app / "src/y.ts").write_text("export const y = 1\n")
        self.run_loop({"executor": act})
        self.assertNothingRan()

    def test_AC4_gitattributes_without_any_driver_runs_nothing(self):
        def act(app):
            (app / "src/.gitattributes").write_text("* filter=nothing diff=nothing\n")
        self.run_loop({"executor": act})
        self.assertNothingRan()


if __name__ == "__main__":
    unittest.main()
