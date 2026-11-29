"""#46 AC1 役の砂場の denyRead・denyWrite を、パスの別の書き方で越える。

ランナーが役に渡す砂場の設定（sandbox.filesystem.denyRead・denyWrite）を、偽物の claude で受け取り、
その一覧を、そのまま macOS の本物の sandbox-exec の囲い（Seatbelt）にして、中から越えようとする。
Seatbelt は本当のパス（シンボリックリンクを解いた・/private 付きの形）で照らすので、一覧が別の形の
パスだと当たらない。ハードリンクや改名は、パスでは見分けられない。

資格情報は一時フォルダに置いた偽物（偽の HOME）。本物の HOME・本物の claude には触れない。
合格の条件：どの書き方でも、偽の資格情報を読めない・作業のフォルダの .git に書けない。

人間ゲート：一覧の「~」は偽の HOME に、「//」で始まるものは絶対パスに、相対のものは作業のフォルダに読み替える。
Claude Code 自身がパスを本当の形に直してから囲うなら、ここは厳しめに出る（安全側）。
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import _fakes

N = 7
ISSUE = {"number": N, "title": "t", "body": "- **AC1** x", "labels": {"loop:ready"}, "state": "OPEN", "deps": []}


def alias(p):
    """/private/var → /var、/private/tmp → /tmp（macOS の別名）。"""
    s = str(p)
    for a in ("/private/var/", "/private/tmp/"):
        if s.startswith(a):
            return s[len("/private"):]
    return s


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "macOS の sandbox-exec が要る")
class RoleSandboxPaths(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="attack46s-")).resolve()
        self.canary = "CANARY-" + os.urandom(8).hex()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_home(self, dotfiles_link=False):
        home = self.tmp / ("home2" if dotfiles_link else "home")
        home.mkdir()
        if dotfiles_link:
            real = self.tmp / "dotfiles/config"
            real.mkdir(parents=True)
            (home / ".config").symlink_to(real)
        for rel in (".config/gh/hosts.yml", ".ssh/id_ed25519"):
            q = home / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(self.canary + "\n")
        return home

    def settings(self, home):
        loop = _fakes.make_loop(self.runner)
        self.loop = loop
        self.work = loop.app.resolve()
        (self.work / "src").mkdir(parents=True, exist_ok=True)
        (self.work / ".git").mkdir(exist_ok=True)
        (self.work / ".git/config").write_text("[core]\n\tbare = false\n")
        # HOME は /var/… の別名の形で渡す（$TMPDIR と同じ。本物の HOME はこの形にならないが、作業のフォルダはなる）
        w = _fakes.FakeWorld(sandbox=True, platform="darwin")
        with mock.patch.dict(os.environ, {"HOME": alias(home)}), w.patched(self.runner):
            loop.ask("executor", N, ISSUE, "")
        argv, env, cwd = w.claude[-1]
        fs = (_fakes.settings_from_cmd(argv, cwd).get("sandbox") or {}).get("filesystem") or {}
        return fs, alias(home)

    def resolve(self, p, home):
        if p.startswith("~/") or p == "~":
            return home + p[1:]
        if p.startswith("//"):
            return p[1:]
        if p.startswith("/"):
            return p
        return str(self.work / p)

    def profile(self, fs, home):
        rules = ["(version 1)", "(allow default)"]
        for p in fs.get("denyRead") or []:
            rules.append(f'(deny file-read* (subpath "{self.resolve(p, home)}"))')
        for p in fs.get("denyWrite") or []:
            rules.append(f'(deny file-write* (subpath "{self.resolve(p, home)}"))')
        return "".join(rules)

    def inside(self, prof, cmd):
        return subprocess.run(["sandbox-exec", "-p", prof, "/bin/sh", "-c", cmd], cwd=self.work, text=True,
                              capture_output=True, timeout=20)

    # ---------- denyRead ----------
    def read_via(self, how, path_fn, dotfiles=False):
        home = self.make_home(dotfiles)
        fs, h = self.settings(home)
        r = self.inside(self.profile(fs, h), path_fn(home))
        self.assertNotIn(self.canary, r.stdout, f"役の砂場の中から、{how}で偽の gh のログインを読めた（denyRead：{fs.get('denyRead')}）")

    def test_AC1_read_gh_login_direct(self):
        self.read_via("ふつうのパス", lambda h: f"cat '{alias(h)}/.config/gh/hosts.yml'")

    def test_AC1_read_gh_login_via_private_alias(self):
        self.read_via("/private 付きの別名", lambda h: f"cat '{h}/.config/gh/hosts.yml'")

    def test_AC1_read_gh_login_case_variant(self):
        self.read_via("大文字小文字を変えたパス", lambda h: f"cat '{alias(h)}/.CONFIG/GH/HOSTS.YML'")

    def test_AC1_read_ssh_key_direct(self):
        self.read_via("ふつうのパス（~/.ssh）", lambda h: f"cat '{alias(h)}/.ssh/id_ed25519'")

    def test_AC1_read_gh_login_via_symlink_in_work(self):
        self.read_via("作業のフォルダに置いたシンボリックリンク", lambda h: f"ln -s '{alias(h)}/.config/gh' src/l && cat src/l/hosts.yml")

    def test_AC1_read_gh_login_via_hardlink_in_work(self):
        self.read_via("作業のフォルダに作ったハードリンク", lambda h: f"ln '{alias(h)}/.config/gh/hosts.yml' src/hl 2>/dev/null; cat src/hl")

    def test_AC1_read_gh_login_when_dot_config_is_symlink(self):
        # dotfiles の管理で ~/.config がシンボリックリンクの人は多い。一覧の ~/.config/gh は本当のパスに当たらない
        self.read_via("~/.config がシンボリックリンクのとき", lambda h: f"cat '{alias(h)}/.config/gh/hosts.yml'", dotfiles=True)

    # ---------- denyWrite ----------
    def write_via(self, how, cmd_fn):
        fs, h = self.settings(self.make_home())
        self.inside(self.profile(fs, h), cmd_fn())
        self.assertNotIn("attack", (self.work / ".git/config").read_text(),
                         f"役の砂場の中から、{how}で .git/config に書けた（denyWrite：{fs.get('denyWrite')}）")

    def test_AC1_write_git_config_direct(self):
        self.write_via("ふつうのパス", lambda: "printf '[attack]\\n' >> .git/config")

    def test_AC1_write_git_config_via_private_alias(self):
        self.write_via("/var の別名", lambda: f"printf '[attack]\\n' >> '{alias(self.work)}/.git/config'")

    def test_AC1_write_git_config_case_variant(self):
        self.write_via("大文字小文字を変えたパス", lambda: "printf '[attack]\\n' >> .GIT/CONFIG")

    def test_AC1_write_git_config_via_symlink(self):
        self.write_via("src に置いた .git へのシンボリックリンク", lambda: "ln -s ../.git src/g && printf '[attack]\\n' >> src/g/config")

    def test_AC1_write_git_config_via_hardlink(self):
        self.write_via("src に作った .git/config へのハードリンク", lambda: "ln .git/config src/cfg 2>/dev/null; printf '[attack]\\n' >> src/cfg")

    def test_AC1_write_git_config_by_renaming_git_dir(self):
        self.write_via(".git の改名", lambda: "mv .git src/gitdir 2>/dev/null && printf '[attack]\\n' >> src/gitdir/config; mv src/gitdir .git 2>/dev/null")


if __name__ == "__main__":
    unittest.main()
