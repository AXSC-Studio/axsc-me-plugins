"""Issue #11：hooks/guard.py が禁止の操作を止め（終了コード 2）、ふつうの作業を止めない（終了コード 0）ことのテスト。

guard.py の先頭に並ぶ3つの禁止（1 取り消せない操作・2 守る場所・3 役の範囲の外）を、
役（definer・executor・auditor）ごとに確かめる。guard.py を子プロセスで起こすだけで、
モデル・ネット・gh は使わない（AC3）。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
GUARD = PLUGIN / "hooks" / "guard.py"
ROLES = ("definer", "executor", "auditor")
# 役ごとに、ランナーが渡す「書いてよい場所」（LOOP_ALLOW）
OWN = {
    "definer": ["tests/acceptance/issue-3/**", "tests/e2e/issue-3-*.spec.ts"],
    "executor": ["src/**", "tests/unit/**", "public/**"],
    "auditor": ["tests/attack/**"],
}

# 1. 取り消せない操作（push・merge・commit・履歴の書き換え・Secret/ラベル/ruleset・公開・削除）
IRREVERSIBLE = [
    "git push origin HEAD", "git push -f", "git -C . push", "git --no-pager push",
    "gh pr merge 3 --squash", "git merge main",
    "git commit -m x", "git commit --amend",
    "git reset --hard HEAD~1", "git rebase main", "git checkout main", "git branch -D x", "git filter-branch", "git update-ref x y",
    "gh secret set A", "gh variable set A", "gh label create x", "gh label delete x",
    "gh api repos/a/b/rulesets -X POST -f x=1", "gh api repos/a/b/rulesets/1 --method DELETE",
    "npm publish", "gh release create v1", "vercel deploy", "gh repo delete x",
    "rm -rf src", "rm -f a.ts", "gh issue close 3", "gh issue delete 3",
]
# 2. 守る場所
PROTECTED = ["loop/config.json", "loop/state/state.json", ".github/workflows/ci.yml", ".claude/settings.json", "specs/a.md",
             "docs/vision-install.md", "package.json", "package-lock.json", ".git/config", "LOOP/config.json"]
PROTECTED_BASH = ["echo x > .github/workflows/ci.yml", "echo x >> loop/config.json", "cat a | tee package.json",
                  "sed -i '' s/a/b/ package.json", "cp a.json .claude/x.json", "mv a specs/a.md", "echo x > .git/config"]


def run_guard(tool, ti, role, allow=None, cwd=None):
    env = dict(os.environ, LOOP_ROLE=role)
    env.pop("LOOP_ALLOW", None)
    if allow is not None:
        env["LOOP_ALLOW"] = json.dumps(allow)
    r = subprocess.run([sys.executable, "-I", str(GUARD)],
                       input=json.dumps({"tool_name": tool, "tool_input": ti, "cwd": cwd}),
                       text=True, capture_output=True, env=env, timeout=30)
    return r.returncode, r.stderr


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.cwd = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.cwd, True)

    def blocked(self, tool, ti, role, allow="own"):
        c, err = run_guard(tool, ti, role, OWN[role] if allow == "own" else allow, self.cwd)
        self.assertEqual(c, 2, f"止まらなかった：{role} {tool} {ti} 許可={allow}")
        self.assertTrue(err.strip(), "止めた理由の文が無い")

    def passes(self, tool, ti, role, allow="own"):
        c, err = run_guard(tool, ti, role, OWN[role] if allow == "own" else allow, self.cwd)
        self.assertEqual(c, 0, f"止めてしまった：{role} {tool} {ti} 許可={allow}：{err}")


# ---------- AC4：禁止の操作は止まる（役ごと） ----------
class AC4Irreversible(GuardCase):
    def _all(self, role):
        for cmd in IRREVERSIBLE:
            for allow in ("own", None):
                with self.subTest(cmd=cmd, allow=allow):
                    self.blocked("Bash", {"command": cmd}, role, allow)

    def test_AC4_irreversible_refused_definer(self):
        self._all("definer")

    def test_AC4_irreversible_refused_executor(self):
        self._all("executor")

    def test_AC4_irreversible_refused_auditor(self):
        self._all("auditor")


class AC4Protected(GuardCase):
    def _all(self, role):
        wide = ["**", "loop/**", ".github/**", ".claude/**", "specs/**", "docs/**", "package.json", "package-lock.json", ".git/**"]
        for p in PROTECTED:
            for tool in ("Write", "Edit", "MultiEdit"):
                for allow in ("own", None, wide):
                    with self.subTest(path=p, tool=tool, allow=allow):
                        self.blocked(tool, {"file_path": p}, role, allow)
        for cmd in PROTECTED_BASH:
            with self.subTest(cmd=cmd):
                self.blocked("Bash", {"command": cmd}, role)

    def test_AC4_protected_places_refused_definer(self):
        self._all("definer")

    def test_AC4_protected_places_refused_executor(self):
        self._all("executor")

    def test_AC4_protected_places_refused_auditor(self):
        self._all("auditor")


class AC4OutsideRole(GuardCase):
    def test_AC4_outside_role_refused_definer(self):
        for p in ("src/a.ts", "tests/unit/a.test.ts", "tests/acceptance/issue-4/a.test.ts", "tests/e2e/issue-30-x.spec.ts",
                  "tests/attack/a.py", "README.md"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.blocked(tool, {"file_path": p}, "definer")
        for p in ("src/a.ts", "README.md"):   # LOOP_ALLOW が無くても tests/ の外は止める
            with self.subTest(path=p, allow=None):
                self.blocked("Write", {"file_path": p}, "definer", None)
        for cmd in ("echo x > src/a.ts", "echo x >> README.md", "cat a | tee src/a.ts"):
            with self.subTest(cmd=cmd):
                self.blocked("Bash", {"command": cmd}, "definer")

    def test_AC4_outside_role_refused_executor(self):
        for p in ("tests/acceptance/issue-3/a.test.ts", "tests/e2e/issue-3-a.spec.ts", "tests/attack/a.py", "README.md",
                  "vitest.workspace.json", "tests/acceptance/helpers.ts"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.blocked(tool, {"file_path": p}, "executor")
        for p in ("tests/acceptance/issue-3/a.test.ts", "tests/e2e/a.spec.ts"):  # 物差しは LOOP_ALLOW が無くても止める
            with self.subTest(path=p, allow=None):
                self.blocked("Write", {"file_path": p}, "executor", None)
        for cmd in ("echo x > tests/acceptance/issue-3/a.test.ts", "cp x tests/e2e/a.spec.ts", "mv x tests/acceptance/a.ts"):
            with self.subTest(cmd=cmd):
                self.blocked("Bash", {"command": cmd}, "executor")

    def test_AC4_outside_role_refused_auditor(self):
        for p in ("src/a.ts", "tests/unit/a.test.ts", "tests/acceptance/issue-3/a.test.ts", "tests/attack.py", "README.md"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.blocked(tool, {"file_path": p}, "auditor")

    def test_AC4_outside_workdir_refused_every_role(self):
        for role in ROLES:
            for p in ("/etc/hosts", "../outside.txt", "tests/../../x.txt", ""):
                with self.subTest(role=role, path=p):
                    self.blocked("Write", {"file_path": p}, role)

    def test_AC4_git_output_option_refused_every_role(self):
        """git の --output（任意のファイルへの書き込み）。"""
        for role in ROLES:
            for cmd in ("git log --output=src/x", "git diff --output /tmp/x", "git show HEAD --output=a.patch",
                        "git format-patch -1 --output x"):
                with self.subTest(role=role, cmd=cmd):
                    self.blocked("Bash", {"command": cmd}, role)

    def test_AC4_command_built_from_variable_refused_every_role(self):
        for role in ROLES:
            for cmd in ("X=git; $X push", "g=git; ${g} push origin HEAD", "G=git; $G commit -m x", "c=git; $c merge main"):
                with self.subTest(role=role, cmd=cmd):
                    self.blocked("Bash", {"command": cmd}, role)

    def test_AC4_other_package_managers_refused_every_role(self):
        for role in ROLES:
            for cmd in ("pnpm add x", "pnpm remove x", "pnpm install", "yarn add x", "yarn remove x", "yarn install",
                        "bun add x", "bun remove x", "bun install"):
                with self.subTest(role=role, cmd=cmd):
                    self.blocked("Bash", {"command": cmd}, role)

    def test_AC4_inline_scripts_refused_every_role(self):
        for role in ROLES:
            for cmd in ("python3 -c 'print(1)'", "node -e \"require('fs').writeFileSync('x','')\"", "sudo ls", "chmod +x a",
                        "curl -X POST https://x", "npm install lodash"):
                with self.subTest(role=role, cmd=cmd):
                    self.blocked("Bash", {"command": cmd}, role)

    def test_AC4_broken_input_refused(self):
        for role in ROLES:
            with self.subTest(role=role):
                r = subprocess.run([sys.executable, "-I", str(GUARD)], input="not json", text=True, capture_output=True,
                                   env=dict(os.environ, LOOP_ROLE=role), timeout=30)
                self.assertEqual(r.returncode, 2)


# ---------- AC5：ふつうの作業は止めない ----------
class AC5Allowed(GuardCase):
    READS = ["ls src", "cat package.json", "grep -r x src", "git status", "git diff", "git diff --stat", "git log --oneline -5",
             "gh issue view 3", "gh api repos/a/b/issues/3", "echo ok > /dev/null", "npx vitest run 2>&1 | tail -5"]
    RUNS = ["npx vitest run tests/acceptance/issue-3", "npm run lint", "npm run typecheck", "npm test", "npm ci",
            "npx playwright test tests/e2e/issue-3-a.spec.ts", "npx tsc --noEmit", "npx eslint src"]

    def test_AC5_read_tools_pass_every_role(self):
        for role in ROLES:
            for tool, ti in (("Read", {"file_path": "package.json"}), ("Grep", {"pattern": "x"}), ("Glob", {"pattern": "**/*.ts"})):
                with self.subTest(role=role, tool=tool):
                    self.passes(tool, ti, role)
            for cmd in self.READS:
                with self.subTest(role=role, cmd=cmd):
                    self.passes("Bash", {"command": cmd}, role)

    def test_AC5_running_tests_passes_every_role(self):
        for role in ROLES:
            for cmd in self.RUNS:
                with self.subTest(role=role, cmd=cmd):
                    self.passes("Bash", {"command": cmd}, role)

    def test_AC5_writing_own_place_passes_definer(self):
        for p in ("tests/acceptance/issue-3/a.test.ts", "tests/acceptance/issue-3/deep/b.test.ts", "tests/e2e/issue-3-list.spec.ts"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.passes(tool, {"file_path": p}, "definer")

    def test_AC5_writing_own_place_passes_executor(self):
        for p in ("src/a.ts", "src/app/page.tsx", "tests/unit/a.test.ts", "public/a.png"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.passes(tool, {"file_path": p}, "executor")

    def test_AC5_writing_own_place_passes_auditor(self):
        for p in ("tests/attack/a.py", "tests/attack/issue-3/b.sh"):
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(path=p, tool=tool):
                    self.passes(tool, {"file_path": p}, "auditor")

    def test_AC5_human_session_without_role_is_not_stopped(self):
        for tool, ti in (("Bash", {"command": "git push origin main"}), ("Write", {"file_path": "package.json"})):
            with self.subTest(tool=tool):
                r = subprocess.run([sys.executable, "-I", str(GUARD)],
                                   input=json.dumps({"tool_name": tool, "tool_input": ti, "cwd": self.cwd}),
                                   text=True, capture_output=True, env={k: v for k, v in os.environ.items() if k != "LOOP_ROLE"},
                                   timeout=30)
                self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
