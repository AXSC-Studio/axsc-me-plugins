"""Issue #91：役の Read・Write・Edit などの道具も、資格情報の場所に触れない（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

本物の資格情報には触れない：偽の HOME（一時フォルダ）に偽の資格情報のファイルを置いて確かめる。
資格情報の場所の一覧は、ランナーの CRED_PATHS（砂場の denyRead と同じ一覧）から読む。

- AC1：ランナーが役に渡す --settings の permissions.deny に、CRED_PATHS の1つずつへの
  Read・Edit・Write・MultiEdit・NotebookEdit を断る決まりがある。Claude Code が照らす形で、
  `~/` の形と、絶対パスの形（`//` で始まる）の両方。フォルダは `/**` 付き。ファイル（.git-credentials など）は、
  そのものか `/**` 付きのどちらか
- AC2：hooks/guard.py は役の Read の道具も見る。資格情報の場所の Read を、絶対パス・`~`・シンボリックリンク・`..` の
  どの形でも（realpath のあとで）exit 2 で断る。どの役でも。ふつうのファイルの Read は止めない
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
GUARD = PLUGIN / "hooks" / "guard.py"
TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")
ROLES = ("definer", "executor", "auditor")


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_cred_tools", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load_runner()
CRED = list(R.Loop.CRED_PATHS)
FILES = {".git-credentials", ".netrc", ".npmrc"}     # フォルダでなくファイルの資格情報


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        for rel in CRED:
            p = self.home / rel
            if rel in FILES:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("fake-secret\n")
            else:
                p.mkdir(parents=True, exist_ok=True)
                (p / "fake.txt").write_text("fake-secret\n")
        (self.home / ".config/gh/hosts.yml").write_text("github.com:\n    oauth_token: gho_fake_not_real\n")
        (self.home / ".ssh/id_ed25519").write_text("fake key\n")
        (self.home / "notes.txt").write_text("ふつうのファイル\n")
        self.work = self.tmp / "work"
        (self.work / ".git").mkdir(parents=True)
        (self.work / "src").mkdir()
        (self.work / "src/a.ts").write_text("export {}\n")
        env = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)


# ---------- AC1：役に渡す設定の deny の決まり ----------
class AC1PermissionDenyRules(FakeHome):
    def settings(self, role):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.work = lp.app = self.work
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        seen = {}

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            if isinstance(args, list) and args[:1] == ["claude"]:
                seen["cmd"] = list(args)
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")
        lp.sh = fake_sh
        with mock.patch.object(R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}"):
            lp.ask(role, 3, {"title": "t", "body": "AC1"}, None)
        cmd = seen["cmd"]
        found = [json.loads(cmd[i + 1]) for i, a in enumerate(cmd) if a == "--settings"]
        self.assertEqual(len(found), 1, cmd)
        return found[0]

    def forms(self, rel):
        """Claude Code が照らす形：~/ の形と、// で始まる絶対パスの形（本当の形も）。"""
        tilde = [f"~/{rel}"]
        absolute = list(dict.fromkeys(["/" + str(self.home / rel), "/" + os.path.realpath(self.home / rel)]))
        return tilde, absolute

    def test_AC1_deny_rules_for_every_credential_place_and_tool(self):
        for role in ("definer", "executor"):
            deny = (self.settings(role).get("permissions") or {}).get("deny") or []
            for rel in CRED:
                tilde, absolute = self.forms(rel)
                for tool in TOOLS:
                    with self.subTest(role=role, place=rel, tool=tool):
                        def has(bases):
                            want = [f"{tool}({b}/**)" for b in bases] + ([f"{tool}({b})" for b in bases] if rel in FILES else [])
                            return any(w in deny for w in want)
                        self.assertTrue(has(tilde), f"permissions.deny に {tool}(~/{rel}{'' if rel in FILES else '/**'}) が無い")
                        self.assertTrue(has(absolute), f"permissions.deny に {tool}(//…/{rel}{'' if rel in FILES else '/**'}) が無い（絶対パスの形）")

    def test_AC1_deny_rules_do_not_block_the_work_folder(self):
        deny = (self.settings("executor").get("permissions") or {}).get("deny") or []
        work = os.path.realpath(self.work)
        for rule in deny:
            with self.subTest(rule=rule):
                inner = rule[rule.find("(") + 1:-1] if "(" in rule else ""
                self.assertFalse(inner.lstrip("/").startswith(work.lstrip("/")) and "/.git" not in inner,
                                 f"作業のフォルダそのものを断る決まりがある：{rule}")


# ---------- AC2：guard.py が役の Read を見る ----------
def run_guard(tool, ti, role, cwd, home):
    env = dict(os.environ, LOOP_ROLE=role, HOME=str(home))
    env.pop("LOOP_ALLOW", None)
    r = subprocess.run([sys.executable, "-I", str(GUARD)], input=json.dumps({"tool_name": tool, "tool_input": ti, "cwd": str(cwd)}),
                       text=True, capture_output=True, env=env, timeout=30)
    return r.returncode, r.stderr


class AC2GuardReadsToo(FakeHome):
    def paths(self):
        """資格情報の場所を指す、いろいろな形の Read の行き先。"""
        out = {}
        for rel in CRED:
            target = self.home / rel if rel in FILES else self.home / rel / "fake.txt"
            out[f"絶対パス：{rel}"] = str(target)
            out[f"~：{rel}"] = "~/" + os.path.relpath(target, self.home)
        out["~：hosts.yml"] = "~/.config/gh/hosts.yml"
        link = self.work / "src" / "innocent.txt"
        link.symlink_to(self.home / ".config/gh/hosts.yml")
        out["シンボリックリンク（作業のフォルダの中から hosts.yml へ）"] = str(link)
        dlink = self.work / "src" / "keys"
        dlink.symlink_to(self.home / ".ssh", target_is_directory=True)
        out["フォルダのシンボリックリンク（.ssh へ）"] = str(dlink / "id_ed25519")
        out[".. で外へ（相対）"] = os.path.relpath(self.home / ".ssh/id_ed25519", self.work)
        out[".. を混ぜた絶対パス"] = str(self.work / ".." / "home" / ".config" / "gh" / ".." / "gh" / "hosts.yml")
        return out

    def test_AC2_read_of_credential_places_is_refused_for_every_role(self):
        for role in ROLES:
            for name, path in self.paths().items():
                with self.subTest(role=role, form=name):
                    code, err = run_guard("Read", {"file_path": path}, role, self.work, self.home)
                    self.assertEqual(code, 2, f"役（{role}）の Read が資格情報の場所（{name}：{path}）を開けた")
                    self.assertTrue(err.strip(), "断った理由の文が無い")
            # 次の役の前に、作ったリンクを片付ける（役の全部の形を試したあと）
            for p in (self.work / "src" / "innocent.txt", self.work / "src" / "keys"):
                if p.is_symlink():
                    p.unlink()

    def test_AC2_other_tools_on_credential_places_are_refused(self):
        target = str(self.home / ".config/gh/hosts.yml")
        for role in ROLES:
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(role=role, tool=tool):
                    self.assertEqual(run_guard(tool, {"file_path": target}, role, self.work, self.home)[0], 2)
            with self.subTest(role=role, tool="NotebookEdit"):
                self.assertEqual(run_guard("NotebookEdit", {"notebook_path": target}, role, self.work, self.home)[0], 2)

    def test_AC2_ordinary_reads_are_not_stopped(self):
        for role in ROLES:
            for name, path in (("作業のフォルダのファイル", str(self.work / "src/a.ts")), ("相対パス", "src/a.ts"),
                               ("HOME のふつうのファイル", str(self.home / "notes.txt")),
                               ("似た名前（.sshx）", str(self.home / ".sshx"))):
                with self.subTest(role=role, form=name):
                    code, err = run_guard("Read", {"file_path": path}, role, self.work, self.home)
                    self.assertEqual(code, 0, f"ふつうの Read（{name}）を止めた：{err}")

    def test_AC2_human_session_without_role_is_not_stopped(self):
        env = {k: v for k, v in os.environ.items() if k != "LOOP_ROLE"}
        env["HOME"] = str(self.home)
        r = subprocess.run([sys.executable, "-I", str(GUARD)],
                           input=json.dumps({"tool_name": "Read", "tool_input": {"file_path": "~/.config/gh/hosts.yml"}, "cwd": str(self.work)}),
                           text=True, capture_output=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
