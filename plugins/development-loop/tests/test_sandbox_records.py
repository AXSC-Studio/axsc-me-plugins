"""Issue #84：ランナーの記録に、どの役と包んだ命令も砂場の中で動いたことが残る（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナー自身に、役の呼び出し（ask）と包んだ命令（物差しの vitest・Playwright、検査、依存の入れ直し）を走らせ、
本物の log() で loop/state/roles.jsonl・trace.jsonl を書かせる。命令は偽物の sh が受け取る（claude も npx も起こさない）。
記録の形はテストで決めつけず、中身（砂場の名前・設定・道具・箱・命令）が入っているかを数える。
AC3 は、その同じ記録に本物の scripts/report.py を走らせる。

- AC1：roles.jsonl の役の行に sandbox: "claude-code"・failIfUnavailable: true と、--settings で渡した denyRead・denyWrite の一覧
- AC2：包んで走らせた命令の1つずつに、trace.jsonl の行があり、砂場の道具（sandbox-exec か bwrap）・使った箱・命令が入る
- AC3：report.py が1行出す：砂場の中で動いた役の呼び出しと包んだ命令の数、動かなかった数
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
REPORT = PLUGIN / "scripts" / "report.py"
N = 5
TOOLS = ("sandbox-exec", "bwrap")


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_sandbox_records", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rows(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()] if Path(p).exists() else []


def values(obj):
    """記録の1行の中の、すべての値（入れ子も）を文字で返す。"""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from values(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from values(v)
    else:
        yield str(obj)


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.state = self.repo / "loop" / "state"
        self.state.mkdir(parents=True)
        self.work = self.state / "work"
        (self.work / ".git").mkdir(parents=True)
        (self.work / f"tests/acceptance/issue-{N}").mkdir(parents=True)
        (self.work / f"tests/acceptance/issue-{N}/a.test.ts").write_text("it('AC1 x', () => {})\n")
        (self.work / "tests/e2e").mkdir(parents=True)
        (self.work / f"tests/e2e/issue-{N}-a.spec.ts").write_text("test('AC1 y', async () => {})\n")
        p = mock.patch.object(self.R.shutil, "which", lambda name, *a, **k: f"/usr/bin/{name}")
        p.start()
        self.addCleanup(p.stop)

    def loop(self):
        lp = object.__new__(self.R.Loop)
        lp.c = json.loads(json.dumps(self.R.DEFAULTS))
        lp.c["check"] = ["npm run lint", "npx tsc --noEmit"]
        lp.c["fresh_deps"] = "npm ci"
        lp.pre = ""
        lp.repo = self.repo
        lp.state = self.state
        lp.work = lp.app = self.work
        lp.jail = Path(tempfile.mkdtemp(prefix="loop-home-", dir=str(self.state)))
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = N
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        self.calls = []

        def fake_sh(args, cwd=None, check=True, timeout=None, env=None, shell=False):
            self.calls.append({"args": list(args) if isinstance(args, list) else args, "box": lp.__dict__.get("_box")})
            a = args if isinstance(args, list) else []
            out = next((x.split("=", 1)[1] for x in a if isinstance(x, str) and x.startswith("--outputFile=")), None)
            if out:
                Path(out).write_text(json.dumps({"testResults": [{"name": "a.test.ts", "status": "passed",
                                                                  "assertionResults": [{"status": "passed", "title": "AC1 x"}]}]}))
            pw = (env or {}).get("PLAYWRIGHT_JSON_OUTPUT_NAME")
            if pw:
                Path(pw).write_text(json.dumps({"suites": [], "errors": []}))
            if a and a[0] == "claude":
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        lp.sh = fake_sh
        return lp

    def ask(self, lp, role):
        lp.ask(role, N, {"title": "t", "body": "AC1"}, None)
        cmd = [c for c in self.calls if isinstance(c["args"], list) and c["args"][:1] == ["claude"]][-1]["args"]
        return json.loads(cmd[cmd.index("--settings") + 1])

    def wrapped_calls(self):
        return [c for c in self.calls if isinstance(c["args"], list) and c["args"] and os.path.basename(str(c["args"][0])) in TOOLS]

    def run_wrapped(self, lp):
        lp.run_oracle(N)
        lp.run_checks()
        lp.deps(force=True)
        return self.wrapped_calls()


# ---------- AC1：役の行 ----------
class AC1RoleRecords(Base):
    def test_AC1_role_line_records_the_sandbox_and_its_settings(self):
        lp = self.loop()
        for role in ("definer", "executor"):
            with self.subTest(role=role):
                settings = self.ask(lp, role)
                line = [r for r in rows(self.state / "roles.jsonl") if r.get("role") == role][-1]
                fs = settings["sandbox"]["filesystem"]
                self.assertEqual(line.get("sandbox"), "claude-code", f"役の行に、使った砂場が無い：{sorted(line)}")
                self.assertIs(line.get("failIfUnavailable"), True, f"役の行に failIfUnavailable: true が無い：{sorted(line)}")
                self.assertEqual(line.get("denyRead"), fs["denyRead"], "役の行の denyRead が、渡した設定と違う")
                self.assertEqual(line.get("denyWrite"), fs["denyWrite"], "役の行の denyWrite が、渡した設定と違う")

    def test_AC1_every_role_call_has_its_own_line(self):
        lp = self.loop()
        for role in ("definer", "executor", "definer"):
            self.ask(lp, role)
        lines = rows(self.state / "roles.jsonl")
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(l.get("sandbox") == "claude-code" for l in lines), lines)


# ---------- AC2：包んだ命令の行 ----------
class AC2WrappedCommandRecords(Base):
    def test_AC2_each_wrapped_command_has_a_trace_line_with_tool_box_and_command(self):
        lp = self.loop()
        calls = self.run_wrapped(lp)
        self.assertGreaterEqual(len(calls), 5, f"物差し2つ・検査2つ・入れ直し1つを包んで起こしていない：{[c['args'][:1] for c in self.calls]}")
        trace = rows(self.state / "trace.jsonl")
        for c in calls:
            tool = os.path.basename(str(c["args"][0]))
            box = os.path.realpath(str(c["box"])) if c["box"] else None
            head = next((w for w in ("vitest", "playwright", "npm run lint", "npx tsc", "npm ci") if w in " ".join(map(str, c["args"]))), "?")
            with self.subTest(command=head):
                hits = []
                for line in trace:
                    vals = list(values(line))
                    if any(v == tool or v.endswith("/" + tool) for v in vals) and any(head in v for v in vals) \
                            and box and any(box in os.path.realpath(v) or box in v for v in vals if "/" in v):
                        hits.append(line)
                self.assertEqual(len(hits), 1, f"包んだ命令（{head}）の trace の行が1つでない（道具 {tool}・箱 {box}）：{len(hits)} 行")

    def test_AC2_no_trace_line_claims_a_sandbox_for_a_command_that_was_not_wrapped(self):
        lp = self.loop()
        self.run_wrapped(lp)
        trace = rows(self.state / "trace.jsonl")
        claimed = [l for l in trace if any(v in TOOLS for v in values(l))]
        self.assertEqual(len(claimed), len(self.wrapped_calls()), f"包んだ命令の数と、砂場の道具を書いた行の数が違う：{claimed}")


# ---------- AC3：report.py の1行 ----------
class AC3ReportLine(Base):
    def report(self):
        r = subprocess.run([sys.executable, "-I", str(REPORT), "--repo", str(self.repo)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [l for l in r.stdout.splitlines() if "砂場" in l]

    def test_AC3_report_counts_sandboxed_role_calls_and_wrapped_commands(self):
        lp = self.loop()
        self.ask(lp, "definer")
        self.ask(lp, "executor")
        wrapped = len(self.run_wrapped(lp))
        lines = self.report()
        self.assertEqual(len(lines), 1, f"砂場の行が1つでない：{lines}")
        nums = [int(x) for x in __import__("re").findall(r"\d+", lines[0])]
        self.assertIn(2, nums, f"砂場の中で動いた役の呼び出し（2）が無い：{lines[0]}")
        self.assertIn(wrapped, nums, f"砂場の中で動いた包んだ命令（{wrapped}）が無い：{lines[0]}")
        self.assertIn(0, nums, f"砂場の中で動かなかった数（0）が無い：{lines[0]}")

    def test_AC3_report_counts_a_role_call_without_sandbox(self):
        """砂場の記録の無い役の行（前の版の記録など）は「動かなかった」に数える。"""
        lp = self.loop()
        self.ask(lp, "definer")
        with open(self.state / "roles.jsonl", "a") as f:
            f.write(json.dumps({"ts": "2026-11-28T00:00:00+00:00", "issue": N, "role": "executor", "ok": True, "minutes": 1}) + "\n")
        lines = self.report()
        self.assertEqual(len(lines), 1, lines)
        nums = [int(x) for x in __import__("re").findall(r"\d+", lines[0])]
        self.assertIn(1, nums, f"砂場の中で動かなかった役の呼び出し（1）を数えていない：{lines[0]}")


if __name__ == "__main__":
    unittest.main()
