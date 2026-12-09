"""Issue #98：plugin の名前を axsc-me-bml-loop に、4人の人格を「人格の名前が先」の名前にする
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/axsc-me-bml-loop/tests -p "test_*.py" -v

このファイルは、名前を変えたあとの plugins/axsc-me-bml-loop/tests/ に（git mv で）移る前提で書いてある。
場所はこのファイルから数える（tests → plugin → plugins → リポジトリ）。

古い名前の文字は、このファイル自身に書かない（受け入れ基準5で数える側に入るため）。OLD で組み立てる。
"""
import ast
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
REPO = PLUGIN.parent.parent

OLD = "develonica" + "-loop"
NEW = "axsc-me-bml-loop"
NEW_PLUGIN = REPO / "plugins" / NEW
OLD_PLUGIN = REPO / "plugins" / OLD
MARKET = REPO / ".claude-plugin" / "marketplace.json"
READMES = [REPO / "README.md", NEW_PLUGIN / "README.md"]
CI = REPO / ".github" / "workflows" / "plugin-ci.yml"
NIGHTLY = NEW_PLUGIN / "templates" / "nightly.sh"
PERSONAS = ["analy-define", "akito-build", "audin-audit", "pam-order"]
OLD_PERSONAS = ["analy", "akito", "audin", "pam"]
TESTS_BEFORE = 646


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


def tracked():
    r = git("ls-files", "-z")
    if r.returncode != 0:
        raise unittest.SkipTest(f"git ls-files が使えない：{r.stderr.strip()}")
    return [p for p in r.stdout.split("\0") if p]


def frontmatter_name(path):
    lines = path.read_text(encoding="utf-8-sig").split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None
    for ln in lines[1:]:
        if ln.rstrip("\r") == "---":
            return None
        m = re.match(r"name:\s*(.+?)\s*$", ln)
        if m:
            return m.group(1).strip("\"'")
    return None


def load_runner():
    path = NEW_PLUGIN / "scripts" / "runner.py"
    if not path.is_file():
        raise AssertionError(f"ランナーが新しい場所に無い：{path.relative_to(REPO)}")
    spec = importlib.util.spec_from_file_location("runner_for_rename_98", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AC1Marketplace(unittest.TestCase):
    def market(self):
        return json.loads(MARKET.read_text(encoding="utf-8"))

    def test_AC1_marketplace_lists_axsc_me_bml_loop_from_its_new_folder(self):
        m = self.market()
        hits = [p for p in m.get("plugins", []) if p.get("name") == NEW]
        self.assertEqual(len(hits), 1, f"marketplace.json に {NEW} の plugin が1つでない：{[p.get('name') for p in m.get('plugins', [])]}")
        self.assertEqual(hits[0].get("source"), f"./plugins/{NEW}")

    def test_AC1_marketplace_has_top_level_renames_map(self):
        self.assertEqual(self.market().get("renames"), {OLD: "development-loop", "development-loop": NEW})

    def test_AC1_no_plugin_entry_has_the_old_name(self):
        names = [p.get("name") for p in self.market().get("plugins", [])]
        self.assertNotIn(OLD, names)
        sources = [p.get("source") for p in self.market().get("plugins", [])]
        self.assertNotIn(f"./plugins/{OLD}", sources)


class AC2PluginFolder(unittest.TestCase):
    def test_AC2_plugin_json_has_new_name_and_version(self):
        path = NEW_PLUGIN / ".claude-plugin" / "plugin.json"
        self.assertTrue(path.is_file(), f"{path.relative_to(REPO)} が無い")
        pj = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(pj.get("name"), NEW)
        # 名前を変えたときに版を上げる（0.2.7）。そのあとの公開（0.3.0 など）でも落ちないよう、数として比べる
        v = pj.get("version")
        self.assertRegex(str(v), r"^\d+\.\d+\.\d+$", f"版が 数.数.数 の形でない：{v!r}")
        self.assertGreaterEqual(tuple(int(x) for x in v.split(".")), (0, 2, 7), f"版が 0.2.7 より小さい：{v}")

    def test_AC2_old_folder_does_not_exist(self):
        self.assertFalse(OLD_PLUGIN.exists(), f"古いフォルダ plugins/{OLD}/ が残っている")
        self.assertEqual([p for p in tracked() if p.startswith(f"plugins/{OLD}/")], [],
                         f"plugins/{OLD}/ の下のファイルが git に残っている")

    def test_AC2_this_test_lives_in_the_new_folder(self):
        self.assertEqual(PLUGIN, NEW_PLUGIN.resolve(), f"このテストが plugins/{NEW}/tests の下に無い：{HERE}")

    def test_AC2_files_are_moved_with_history(self):
        shallow = git("rev-parse", "--is-shallow-repository").stdout.strip()
        if shallow != "false":
            self.skipTest("履歴の浅い checkout（CI）では、移したときの履歴を確かめられない")
        for rel in ("scripts/runner.py", "hooks/guard.py", "tests/guard_selftest.py"):
            with self.subTest(file=rel):
                path = f"plugins/{NEW}/{rel}"
                log = git("log", "--follow", "--format=%H", "--", path).stdout.split()
                self.assertGreater(len(log), 1, f"{path} の履歴が名前を変える前までたどれない（git mv で移していない）")


class AC3Agents(unittest.TestCase):
    AGENTS = NEW_PLUGIN / "agents"

    def test_AC3_agents_holds_exactly_the_four_new_files(self):
        self.assertTrue(self.AGENTS.is_dir(), f"{self.AGENTS.relative_to(REPO)} が無い")
        self.assertEqual(sorted(p.name for p in self.AGENTS.iterdir()), sorted(f"{n}.md" for n in PERSONAS))

    def test_AC3_frontmatter_name_equals_file_name(self):
        for n in PERSONAS:
            with self.subTest(persona=n):
                path = self.AGENTS / f"{n}.md"
                self.assertTrue(path.is_file(), f"agents/{n}.md が無い")
                self.assertEqual(frontmatter_name(path), n)

    def test_AC3_old_persona_files_do_not_exist(self):
        for n in OLD_PERSONAS:
            with self.subTest(persona=n):
                self.assertFalse((self.AGENTS / f"{n}.md").exists(), f"古い agents/{n}.md が残っている")
                self.assertEqual([p for p in tracked() if p.endswith(f"/agents/{n}.md")], [])


class AC4RunnerReadsNewPersonas(unittest.TestCase):
    def test_AC4_agent_for_role_points_to_the_new_files(self):
        R = load_runner()
        self.assertEqual(R.AGENT_FOR_ROLE, {"definer": "analy-define.md", "executor": "akito-build.md"})

    def test_AC4_runner_reads_the_prompt_bodies_from_the_new_files(self):
        R = load_runner()
        for role, n in (("definer", "analy-define"), ("executor", "akito-build")):
            with self.subTest(role=role):
                text = (NEW_PLUGIN / "agents" / f"{n}.md").read_text(encoding="utf-8-sig")
                body = text.split("\n---\n", 1)[1].strip("\n") if text.startswith("---\n") else text.strip("\n")
                self.assertEqual(R.agent_body(role), body)

    def test_AC4_code_role_names_stay(self):
        R = load_runner()
        self.assertEqual(set(R.AGENT_FOR_ROLE), {"definer", "executor"})
        src = (NEW_PLUGIN / "scripts" / "runner.py").read_text(encoding="utf-8")
        for role in ("definer", "executor", "auditor"):
            with self.subTest(role=role):
                self.assertIn(f'"{role}"', src, f"コードの役の名前 {role} がランナーから消えた")


class AC5NoOldName(unittest.TestCase):
    ALLOWED_ONCE = {".claude-plugin/marketplace.json", "README.md", f"plugins/{NEW}/README.md"}

    def counts(self):
        out = {}
        for rel in tracked():
            p = REPO / rel
            if not p.is_file() or p.is_symlink():
                continue
            n = p.read_bytes().count(OLD.encode())
            if n:
                out[rel] = n
        return out

    def test_AC5_no_file_contains_the_old_name_except_the_allowed_places(self):
        c = self.counts()
        extra = {k: v for k, v in c.items() if k not in self.ALLOWED_ONCE}
        self.assertEqual(extra, {}, f"古い名前の文字が残っている（ファイル：回数）：{extra}")

    def test_AC5_allowed_places_hold_the_old_name_exactly_once(self):
        c = self.counts()
        for rel in sorted(self.ALLOWED_ONCE):
            with self.subTest(file=rel):
                self.assertEqual(c.get(rel, 0), 1, f"{rel} の古い名前は1つ（renames の鍵、または名前を変えた注記）だけ")

    def test_AC5_the_marketplace_occurrence_is_the_renames_key(self):
        m = json.loads(MARKET.read_text(encoding="utf-8"))
        self.assertIn(OLD, m.get("renames", {}))
        without = dict(m)
        without.pop("renames", None)
        self.assertNotIn(OLD, json.dumps(without, ensure_ascii=False))

    def test_AC5_each_readme_note_says_it_was_renamed(self):
        for p in READMES:
            with self.subTest(readme=str(p.relative_to(REPO))):
                lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if OLD in ln]
                self.assertEqual(len(lines), 1, f"{p.relative_to(REPO)} に注記の行が1つでない：{lines}")
                self.assertRegex(lines[0], r"(?i)renam|名前を変え|改名|旧名", f"注記が名前を変えたことを言っていない：{lines[0]}")

    def test_AC5_no_tracked_path_contains_the_old_name(self):
        self.assertEqual([p for p in tracked() if OLD in p], [])

    def test_AC5_commit_author_name_is_axsc_me_bml_loop(self):
        src = (NEW_PLUGIN / "scripts" / "runner.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"user\.name\W{0,4}" + re.escape(NEW), "commit の作者の名前が axsc-me-bml-loop でない")

    def test_AC5_hook_and_runner_messages_use_the_new_name(self):
        for rel in ("hooks/guard.py", "hooks/hooks.json", "scripts/runner.py", "PROMISES.md"):
            with self.subTest(file=rel):
                text = (NEW_PLUGIN / rel).read_text(encoding="utf-8")
                self.assertNotIn(OLD, text)
        self.assertIn(NEW, (NEW_PLUGIN / "hooks" / "guard.py").read_text(encoding="utf-8"))


class AC6Nightly(unittest.TestCase):
    OLD_VAR = "DEVELONICA" + "_LOOP_ROOT"
    NEW_VAR = "AXSC_ME_BML_LOOP_ROOT"

    def text(self):
        self.assertTrue(NIGHTLY.is_file(), f"{NIGHTLY.relative_to(REPO)} が無い")
        return NIGHTLY.read_text(encoding="utf-8")

    def test_AC6_nightly_looks_under_the_new_cache_folder(self):
        self.assertIn(f".claude/plugins/cache/axsc-me-plugins/{NEW}/", self.text())

    def test_AC6_install_hint_names_the_new_plugin(self):
        self.assertIn(f"claude plugin install {NEW}@axsc-me-plugins", self.text())

    def test_AC6_override_variable_is_new_and_old_one_still_named(self):
        t = self.text()
        self.assertIn(self.NEW_VAR, t)
        self.assertIn(self.OLD_VAR, t)

    # 本物の zsh で nightly.sh を走らせる（偽物の HOME・偽物の caffeinate。ランナーは起こさない）
    def run_nightly(self, env_extra, install=True):
        zsh = shutil.which("zsh")
        if not zsh:
            self.skipTest("zsh が無い")
        tmp = Path(tempfile.mkdtemp(prefix="nightly98-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        home, repo = tmp / "home", tmp / "repo"
        (home / ".local" / "bin").mkdir(parents=True)
        repo.mkdir()
        rec = tmp / "argv.txt"
        cafe = home / ".local" / "bin" / "caffeinate"
        cafe.write_text(f'#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done > "{rec}"\n')
        cafe.chmod(cafe.stat().st_mode | stat.S_IXUSR)
        if install:
            for v in ("0.2.6", "0.2.7"):
                d = home / ".claude" / "plugins" / "cache" / "axsc-me-plugins" / NEW / v / "scripts"
                d.mkdir(parents=True)
                (d / "runner.py").write_text("")
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
        env.update(env_extra)
        r = subprocess.run([zsh, "-f", str(NIGHTLY), str(repo)], env=env, capture_output=True, text=True, timeout=60)
        argv = rec.read_text().splitlines() if rec.exists() else None
        return r, argv, home, tmp

    def runner_arg(self, argv):
        self.assertIsNotNone(argv, "nightly.sh がランナーを起こさなかった")
        return next((a for a in argv if a.endswith("/scripts/runner.py")), None)

    def test_AC6_nightly_runs_the_newest_installed_axsc_me_bml_loop(self):
        r, argv, home, _ = self.run_nightly({})
        self.assertEqual(self.runner_arg(argv),
                         str(home / ".claude/plugins/cache/axsc-me-plugins" / NEW / "0.2.7/scripts/runner.py"),
                         r.stdout + r.stderr)

    def test_AC6_new_override_variable_is_used(self):
        other = Path(tempfile.mkdtemp(prefix="root98-"))
        self.addCleanup(shutil.rmtree, other, True)
        (other / "scripts").mkdir()
        (other / "scripts" / "runner.py").write_text("")
        r, argv, _, _ = self.run_nightly({self.NEW_VAR: str(other)})
        self.assertEqual(self.runner_arg(argv), str(other / "scripts/runner.py"), r.stdout + r.stderr)

    def test_AC6_old_override_variable_is_still_honored(self):
        other = Path(tempfile.mkdtemp(prefix="root98-"))
        self.addCleanup(shutil.rmtree, other, True)
        (other / "scripts").mkdir()
        (other / "scripts" / "runner.py").write_text("")
        r, argv, _, _ = self.run_nightly({self.OLD_VAR: str(other)})
        self.assertEqual(self.runner_arg(argv), str(other / "scripts/runner.py"), r.stdout + r.stderr)

    def test_AC6_missing_plugin_shows_the_new_install_hint(self):
        r, argv, _, _ = self.run_nightly({}, install=False)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIsNone(argv)
        self.assertIn(f"claude plugin install {NEW}@axsc-me-plugins", r.stdout + r.stderr)


class AC7Ci(unittest.TestCase):
    def text(self):
        return CI.read_text(encoding="utf-8")

    def run_lines(self):
        return [ln.strip() for ln in self.text().splitlines() if "python3" in ln and not ln.strip().startswith("#")]

    def test_AC7_job_is_still_named_plugin_ci(self):
        t = self.text()
        self.assertRegex(t, r"(?m)^name:\s*plugin-ci\s*$")
        self.assertRegex(t, r"(?m)^jobs:\s*\n\s+plugin-ci:\s*$")

    def test_AC7_ci_runs_the_guard_self_test_from_the_new_folder(self):
        self.assertTrue(any(f"plugins/{NEW}/tests/guard_selftest.py" in ln for ln in self.run_lines()), self.run_lines())

    def test_AC7_ci_runs_every_test_file_from_the_new_folder(self):
        lines = self.run_lines()
        self.assertTrue(any(re.search(r"unittest discover -s plugins/" + re.escape(NEW) + r"/tests -p \"?test_\*\.py\"?", ln)
                            for ln in lines), lines)
        self.assertNotIn(OLD, self.text())

    def test_AC7_number_of_tests_is_not_lower_than_before(self):
        code = ("import sys, unittest\n"
                "print(unittest.TestLoader().discover(sys.argv[1], pattern='test_*.py').countTestCases())\n")
        r = subprocess.run([sys.executable, "-c", code, str(NEW_PLUGIN / "tests")],
                           capture_output=True, text=True, timeout=300, cwd=str(REPO))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertGreaterEqual(int(r.stdout.strip().splitlines()[-1]), TESTS_BEFORE)


class AC8TestNames(unittest.TestCase):
    def test_AC8_every_test_in_this_file_starts_with_its_ac_number(self):
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        names = [f.name for c in ast.walk(tree) if isinstance(c, ast.ClassDef)
                 for f in c.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test")]
        self.assertTrue(names)
        self.assertEqual([n for n in names if not re.match(r"test_AC[1-8]_", n)], [])

    def test_AC8_this_file_does_not_hold_the_old_name(self):
        self.assertNotIn(OLD.encode(), Path(__file__).read_bytes())


if __name__ == "__main__":
    unittest.main()
