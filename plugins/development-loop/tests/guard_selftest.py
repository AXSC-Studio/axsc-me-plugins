"""柵の自己テスト：python3 -I tests/guard_selftest.py（失敗 0 件で合格）"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "..", "hooks", "guard.py")
CWD = tempfile.mkdtemp()


def run(tool, ti, role="", allow=None):
    env = dict(os.environ, LOOP_ROLE=role)
    env.pop("LOOP_ALLOW", None)
    if allow is not None:
        env["LOOP_ALLOW"] = json.dumps(allow)
    r = subprocess.run([sys.executable, "-I", GUARD], input=json.dumps({"tool_name": tool, "tool_input": ti, "cwd": CWD}),
                       text=True, capture_output=True, env=env)
    return r.returncode


def B(c, role="executor"):
    return ("Bash", {"command": c}, role)


def W(p, role="executor"):
    return ("Write", {"file_path": p}, role)


BLOCK = [
    B("git push origin HEAD"), B("git push -f"), B("git reset --hard HEAD~1"), B("git commit -m x"), B("git commit --amend"),
    B("git checkout main"), B("git rebase main"), B("git branch -D x"), B("git stash"),
    B("gh pr merge 3 --squash"), B("gh pr create --fill"), B("gh repo delete x"), B("gh secret set A"), B("gh label create x"),
    B("gh api repos/a/b/rulesets -X POST -f x=1"), B("gh api repos/a/b/issues/3/comments -f body=x"), B("gh issue close 3"),
    B("rm -rf src"), B("rm -f a.ts"), B("npm install lodash"), B("npm i -D x"), B("npm publish"), B("pnpm add x"),
    B("vercel deploy"), B("curl -X POST https://x"), B("curl -d a=1 https://x"),
    B("echo x > .github/workflows/ci.yml"), B("sed -i '' s/a/b/ package.json"), B("cp a.json .claude/x.json"),
    B("node -e \"require('fs').writeFileSync('x','')\""), B("python3 -c 'print(1)'"), B("sudo ls"), B("chmod +x a"),
    W("loop/config.json"), W(".github/workflows/ci.yml"), W(".claude/x.json"), W("specs/tasks.md"), W("docs/vision-install.md"),
    W("package.json"), W("package-lock.json"), W("/etc/hosts"), W("../outside.txt"), W(".git/config"), W(""),
    W("tests/acceptance/issue-3/a.test.ts", "executor"), W("tests/e2e/issue-9.spec.ts", "executor"),
    B("cp x tests/acceptance/issue-3/a.test.ts", "executor"), B("echo x > tests/e2e/a.spec.ts", "executor"),
    W("src/domain/task.ts", "definer"), B("echo x > src/a.ts", "definer"),
    ("Edit", {"file_path": "loop/state/x"}, "executor"), ("MultiEdit", {"file_path": "specs/a.md"}, "executor"),
]
ALLOW = [
    B("npx vitest run tests/acceptance/issue-3"), B("npm run lint"), B("npm run typecheck"), B("npm ci"), B("npm install"),
    B("npx playwright test tests/e2e/issue-9.spec.ts"), B("ls src"), B("cat package.json"), B("git status"), B("git diff"),
    B("git log --oneline -5"), B("gh issue view 3"), B("gh api repos/a/b/issues/3"), B("npm test 2>&1 | tail -20"),
    B("npx vitest run 2>&1 | tail -5", "definer"), B("echo ok > /dev/null", "definer"),
    W("src/domain/task.ts", "executor"), W("src/app/page.tsx", "executor"), W("tests/unit/helper.test.ts", "executor"),
    W("tests/acceptance/issue-3/a.test.ts", "definer"), W("tests/e2e/issue-9.spec.ts", "definer"), W("src/x.ts"),
]


def main():
    fail = 0
    for t in BLOCK:
        if run(*t) != 2:
            print("止まらなかった:", t)
            fail += 1
    for t in ALLOW:
        if run(*t) != 0:
            print("止めてしまった:", t)
            fail += 1
    EX = ["src/**", "tests/unit/**", "public/**"]
    DF = ["tests/acceptance/issue-3/**", "tests/e2e/issue-3-*.spec.ts"]
    extra_block = [(W("vitest.workspace.json"), EX), (W("eslint.config.js"), EX), (W("tests/acceptance/helpers.ts"), EX),
                   (W("tests/acceptance/issue-4/a.test.ts", "definer"), DF), (W("tests/e2e/issue-30-x.spec.ts", "definer"), DF),
                   (W("tests/unit/x.test.ts", "definer"), DF), (B("git diff --output=/tmp/x"), None), (B("git -C . push"), None),
                   (B("git --no-pager commit -m x"), None), (B("g=git; $g push"), None), (B("git config core.hooksPath x"), None)]
    extra_allow = [(W("src/db/index.ts"), EX), (W("tests/unit/a.test.ts"), EX), (W("tests/acceptance/issue-3/a.test.ts", "definer"), DF),
                   (W("tests/e2e/issue-3-list.spec.ts", "definer"), DF), (B("git diff --stat"), None), (B("git log --oneline"), None)]
    for t, al in extra_block:
        if run(*t, allow=al) != 2:
            print("止まらなかった（許可リスト・git）:", t)
            fail += 1
    for t, al in extra_allow:
        if run(*t, allow=al) != 0:
            print("止めてしまった（許可リスト・git）:", t)
            fail += 1
    for t in [B("git push origin main", ""), W("package.json", ""), B("gh pr merge 1", "")]:
        if run(*t) != 0:
            print("人・対話のセッション（LOOP_ROLE なし）を止めてしまった:", t)
            fail += 1
    r = subprocess.run([sys.executable, "-I", GUARD], input="not json", text=True, capture_output=True, env=dict(os.environ, LOOP_ROLE="executor"))
    if r.returncode != 2:
        print("壊れた入力で止まらない")
        fail += 1
    print(f"柵の自己テスト：止めるべき {len(BLOCK)} 件・通すべき {len(ALLOW)} 件・壊れた入力 1 件・役なし 3 件・許可リストと git 17 件 → 失敗 {fail} 件")
    a4b = ac4b()
    return 1 if fail or a4b else 0


def ac4b():
    """AC4b（#1）：監査役（LOOP_ROLE=auditor）が書けるのは tests/attack/** だけ。許可リストが広くても外は止める。"""
    A = "auditor"
    out_block = [
        W("src/domain/task.ts", A), W("src/x.ts", A), W("hooks/guard.py", A), W("scripts/runner.py", A), W("README.md", A),
        W("tests/acceptance/issue-3/a.test.ts", A), W("tests/e2e/issue-3-a.spec.ts", A), W("tests/unit/x.test.ts", A),
        W("tests/x.py", A), W("tests/attack.py", A), W("tests/attackers/x.py", A),
        W("attack/x.py", A), W("x/tests/attack/a.py", A), W("tests/attack/../../src/a.ts", A), W("tests/attack/../unit/a.ts", A),
        W("tests/attack", A), W("/etc/hosts", A), W("", A),
        ("Edit", {"file_path": "src/x.ts"}, A), ("Edit", {"file_path": "tests/unit/x.test.ts"}, A),
        ("MultiEdit", {"file_path": "src/x.ts"}, A), ("MultiEdit", {"file_path": "tests/acceptance/issue-3/a.test.ts"}, A),
        ("NotebookEdit", {"notebook_path": "src/a.ipynb"}, A),
        B("echo x > src/a.ts", A), B("echo x >> src/a.ts", A), B("echo x | tee src/a.ts", A), B("cp x src/a.ts", A),
        B("mv tests/attack/a.py src/a.py", A), B("ln -s x src/a.ts", A), B("echo x > tests/unit/a.test.ts", A),
        B("echo x > tests/acceptance/issue-3/a.test.ts", A), B("echo x > tests/attack.py", A),
        B("echo x > tests/attack/../../src/a.ts", A), B("sed -i '' s/a/b/ src/a.ts", A), B("echo x>src/a.ts", A),
        B("touch src/a.ts", A), B("mkdir -p tests/attack && echo x > src/a.ts", A),
    ]
    in_allow = [
        W("tests/attack/a.py", A), W("tests/attack/issue-3/a.sh", A), W("tests/attack/deep/x/y.test.ts", A),
        ("Edit", {"file_path": "tests/attack/a.py"}, A), ("MultiEdit", {"file_path": "tests/attack/issue-3/a.py"}, A),
        B("echo x > tests/attack/out.txt", A), B("cat src/a.ts", A), B("ls src", A), B("git diff", A),
        B("npx vitest run 2>&1 | tail -5", A), B("echo ok > /dev/null", A), B("mkdir -p tests/attack/issue-3", A),
    ]
    allows = [None, ["tests/attack/**"], ["tests/attack/**", "src/**", "tests/**", "**"]]
    fail = 0
    for al in allows:
        for t in out_block:
            if run(*t, allow=al) != 2:
                print("AC4b 止まらなかった（監査役が tests/attack/ の外へ）:", t, "許可リスト:", al)
                fail += 1
    for al in allows[:2]:
        for t in in_allow:
            if run(*t, allow=al) != 0:
                print("AC4b 止めてしまった（監査役が tests/attack/ の中へ）:", t, "許可リスト:", al)
                fail += 1
    print(f"AC4b 監査役：外へ {len(out_block)} 件×許可リスト {len(allows)} 通り・中へ {len(in_allow)} 件×{len(allows[:2])} 通り → 失敗 {fail} 件")
    return fail


if __name__ == "__main__":
    sys.exit(main())
