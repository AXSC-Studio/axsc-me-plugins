"""Issue #12：安全側の初期設定のテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは scripts/runner.py の main() から、ふつうに起こす（コマンドの引数だけを変える）。
外の世界（claude・git・gh・npx・npm）は FakeWorld が subprocess.run の代わりに答える。
本物のモデル・ネット・gh は使わない（AC6）。FakeWorld は呼ばれた命令を全部覚えていて、
「GitHub やモデルに触れる命令」が出たかを数える。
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
RUNNER = PLUGIN / "scripts" / "runner.py"
TEMPLATE = PLUGIN / "templates" / "config.json"
SLUG = "example-owner/example-repo"
N = 4271
N2 = 4272


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_safe_defaults", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Halt(BaseException):
    """FakeWorld が「ここで止める」ときに投げる（ランナーの except Exception では捕まらない）。"""


def is_graphql_read(a):
    """gh api graphql の読むだけの問い合わせ（mutation でない）。#19 の信用の確かめが使う。"""
    if len(a) < 3 or a[1] != "api" or a[2] != "graphql":
        return False
    q = " ".join(x for x in a if x.startswith("query="))
    return bool(q) and not __import__("re").search(r"\bmutation\b", q)


def is_side_effect(args):
    """GitHub・モデル・リモートを変える（または動かす）命令か。"""
    a = [str(x) for x in args]
    if not a:
        return False
    if a[0] == "claude":
        return True
    if a[0] == "git" and "push" in a:
        return True
    if a[0] == "gh":
        if len(a) > 2 and a[1] == "issue" and a[2] in ("edit", "comment", "close", "create", "delete", "reopen"):
            return True
        if len(a) > 2 and a[1] == "pr" and a[2] in ("create", "merge", "edit", "close", "comment", "review", "update-branch", "ready"):
            return True
        if len(a) > 1 and a[1] in ("label", "release", "secret", "variable", "repo", "workflow"):
            return True
        if len(a) > 1 and a[1] == "api" and not is_graphql_read(a):
            j = " ".join(a)
            if re.search(r"(-X|--method)\s*(POST|PUT|PATCH|DELETE)|\s-f\s|\s-F\s|--field|--raw-field|--input", j):
                return True
    return False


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


class FakeWorld:
    """subprocess.run の代わり。偽物の GitHub（Issue とラベル）・git・claude・vitest を演じる。"""

    def __init__(self, repo, issues, protected=True):
        self.repo = Path(repo)
        self.issues = {i["number"]: i for i in issues}
        self.calls = []
        self.protected = protected
        self.executor_done = False
        self.on = {}          # 出来事の名前 → 呼ぶ関数（STOP を置くなど）
        self.halt_on_side_effect = False
        self.halt_on_claude = False

    # 出来事
    def fire(self, name):
        fn = self.on.get(name)
        if fn:
            fn()

    def put_stop(self):
        p = self.repo / "loop" / "state" / "STOP"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("stop")

    # 記録
    def claude_calls(self):
        return [c for c in self.calls if c["args"] and c["args"][0] == "claude"]

    def side_effects(self):
        return [c["args"] for c in self.calls if is_side_effect(c["args"])]

    def cmds(self, *prefix):
        return [c["args"] for c in self.calls if c["args"][:len(prefix)] == list(prefix)]

    def __call__(self, args, cwd=None, text=None, capture_output=None, timeout=None, env=None, shell=False, **kw):
        args = unwrap_sandbox(args)
        if shell or isinstance(args, str):
            self.calls.append({"args": ["<shell>", str(args)], "env": env, "cwd": cwd})
            return self._ok("")
        args = [str(x) for x in args]
        self.calls.append({"args": args, "env": dict(env) if env else None, "cwd": cwd})
        if self.halt_on_side_effect and is_side_effect(args):
            raise Halt(f"副作用のある命令：{args[:4]}")
        if args[0] == "claude":
            if self.halt_on_claude:
                raise Halt("claude を起こした")
            return self._claude(args, cwd, env or {})
        if args[0] == "git":
            return self._git(args, cwd)
        if args[0] == "gh":
            return self._gh(args)
        if args[0] == "npx":
            return self._npx(args)
        return self._ok("")

    @staticmethod
    def _ok(out, code=0):
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")

    def _claude(self, args, cwd, env):
        role = env.get("LOOP_ROLE")
        app = Path(cwd)
        n = env.get("LOOP_ISSUE")
        if role == "definer":
            p = app / f"tests/acceptance/issue-{n}/a.test.ts"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("it('AC1 x', () => {})\n")
            self.fire("definer")
        elif role == "executor":
            (app / "src").mkdir(parents=True, exist_ok=True)
            (app / "src/a.ts").write_text("export {}\n")
            self.executor_done = True
            self.fire("executor")
        return self._ok(json.dumps({"result": "ok", "is_error": False, "total_cost_usd": 0, "num_turns": 1}))

    def _git(self, args, cwd):
        sub = [a for a in args[1:] if not a.startswith("-q")]
        if args[1:2] == ["clone"]:
            Path(args[-1]).mkdir(parents=True, exist_ok=True)
            return self._ok("")
        if "rev-parse" in args:
            return self._ok("deadbeef\n")
        if args[1:3] == ["diff", "--name-status"]:
            n = self.current
            return self._ok(f"A\ttests/acceptance/issue-{n}/a.test.ts\nA\tsrc/a.ts\n")
        if args[1:3] == ["diff", "--name-only"]:
            return self._ok("src/a.ts\n")
        if "push" in args:
            self.fire("push")
        return self._ok("")

    current = N

    def _gh(self, args):
        a = args[1:]
        if a[:2] == ["issue", "list"]:
            self.fire("issue_list")
            rows = [{"number": i["number"], "title": i["title"], "body": i["body"], "state": i["state"],
                     "labels": [{"name": l} for l in sorted(i["labels"])]} for i in self.issues.values()]
            return self._ok(json.dumps(rows))
        if a[:2] == ["issue", "edit"]:
            n = int(a[2])
            i = self.issues[n]
            for k, v in zip(a, a[1:]):
                if k == "--add-label":
                    i["labels"].add(v)
                if k == "--remove-label":
                    i["labels"].discard(v)
            if "--add-label" in a and a[a.index("--add-label") + 1] == "loop:running":
                self.current = n
                self.fire("start_issue")
            if "--add-label" in a and a[a.index("--add-label") + 1] == "loop:done":
                self.fire("done")
            return self._ok("")
        if a[:2] == ["api", "graphql"]:
            # #19 の信用の確かめ：書き込み権のある人（owner）が立て、owner が loop:ready を付けた。そのあと本文も題も変わっていない
            return self._ok(json.dumps({"data": {"repository": {"issue": {
                "author": {"login": "owner"}, "createdAt": "2026-11-01T00:00:00Z", "lastEditedAt": None,
                "timelineItems": {"nodes": [{"__typename": "LabeledEvent", "createdAt": "2026-11-02T00:00:00Z",
                                             "actor": {"login": "owner"}, "label": {"name": "loop:ready"}}]}}}}}))
        if a[:1] == ["api"] and "/collaborators/" in " ".join(a) and " ".join(a).rstrip().endswith("/permission"):
            return self._ok(json.dumps({"permission": "admin", "role_name": "admin"}))
        if a[:1] == ["api"] and "rules/branches" in " ".join(a):
            if not self.protected:
                return self._ok("[]")
            return self._ok(json.dumps([
                {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
                {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "plugin-ci"}]}}]))
        if a[:2] == ["pr", "list"]:
            return self._ok("[]")
        if a[:2] == ["pr", "create"]:
            self.fire("pr_create")
            return self._ok(f"https://github.com/{SLUG}/pull/77\n")
        if a[:2] == ["pr", "checks"]:
            return self._ok(json.dumps([{"name": "plugin-ci", "bucket": "pass", "link": ""}]))
        return self._ok("")

    def _npx(self, args):
        out = next((x.split("=", 1)[1] for x in args if x.startswith("--outputFile=")), None)
        if out and "vitest" in args:
            st = "passed" if self.executor_done else "failed"
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(json.dumps({"testResults": [{"status": st, "assertionResults": [
                {"status": st, "title": "AC1 x", "fullName": "AC1 x"}]}]}))
            return self._ok("", 0 if st == "passed" else 1)
        return self._ok("")


def ready_issue(n, labels=("loop:ready",), body="## Acceptance criteria\n- **AC1** x\n"):
    return {"number": n, "title": f"issue {n}", "body": body, "state": "OPEN", "labels": set(labels)}


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "loop").mkdir(parents=True)

        def refuse(*a, **k):
            raise AssertionError(f"テストが外に出ようとした：{a[:1]}")
        for p in (mock.patch.object(subprocess, "Popen", refuse), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(os, "system", refuse),
                  mock.patch.object(self.R.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def config(self, **over):
        cfg = {"repo": SLUG, "base": "main", "setup": [], "check": ["npm run lint"], "fresh_deps": "true"}
        cfg.update(over)
        for k in [k for k, v in cfg.items() if v is None]:
            del cfg[k]
        (self.repo / "loop" / "config.json").write_text(json.dumps(cfg))
        return cfg

    def world(self, issues=None, protected=True):
        w = FakeWorld(self.repo, issues if issues is not None else [ready_issue(N)], protected)
        p = mock.patch.object(subprocess, "run", w)
        p.start()
        self.addCleanup(p.stop)
        return w

    def main(self, *flags):
        """ランナーを引数つきで起こす。(終了コード, 画面に出た文) を返す。"""
        out = io.StringIO()
        argv = ["runner.py", "--repo", str(self.repo), *flags]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = self.R.main()
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        return (code or 0), out.getvalue()

    def assertRealStart(self, out):
        """引数のエラーで終わっていない（--live が受け付けられ、ランナーが本当に動いた）。"""
        self.assertNotIn("unrecognized arguments", out, "引数のエラーで終わった")
        self.assertNotIn("usage:", out, "引数のエラーで終わった")

    def assertNoSideEffects(self, w):
        self.assertEqual(w.side_effects(), [], "GitHub・モデル・push に触れる命令が出た")


# ---------- AC1：何も付けないとドライラン ----------
class AC1DefaultIsDryRun(Base):
    def test_AC1_no_flags_shows_next_issue_without_side_effects(self):
        self.config()
        w = self.world([ready_issue(N + 2), ready_issue(N), ready_issue(N + 1, labels=())])
        code, out = self.main()
        self.assertEqual(code, 0, out)
        self.assertNoSideEffects(w)
        self.assertEqual(w.claude_calls(), [])
        self.assertIn(f"#{N}", out, "次に取る Issue（いちばん小さい ready の番号）を見せていない")

    def test_AC1_no_flags_does_not_touch_leftover_running_label(self):
        """前回の途中の印（loop:running）が残っていても、ドライランはラベルを変えない。"""
        self.config()
        w = self.world([ready_issue(N), ready_issue(N2, labels=("loop:running",))])
        code, out = self.main()
        self.assertNoSideEffects(w)
        self.assertEqual(w.issues[N2]["labels"], {"loop:running"})

    def test_AC1_no_flags_with_auto_merge_config_still_dry(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        self.main()
        self.assertNoSideEffects(w)

    def test_AC1_live_flag_really_runs(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        code, out = self.main("--live")
        self.assertEqual(len(w.claude_calls()), 2, f"--live で定義役と実行役が起きない：{out[-800:]}")
        self.assertTrue(w.cmds("gh", "pr", "create"), out[-800:])


# ---------- AC2：--dry-run と --live ----------
class AC2Flags(Base):
    def test_AC2_dry_run_flag_same_as_default(self):
        self.config()
        w = self.world([ready_issue(N), ready_issue(N2, labels=("loop:running",))])
        code, out = self.main("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertNoSideEffects(w)
        self.assertIn(f"#{N}", out)

    def test_AC2_dry_run_and_live_together_is_error(self):
        for flags in (("--live", "--dry-run"), ("--dry-run", "--live")):
            with self.subTest(flags=flags):
                self.config()
                w = self.world()
                code, out = self.main(*flags)
                self.assertNotEqual(code, 0, "--live と --dry-run を一緒に付けてもエラーにならない")
                self.assertNotIn("unrecognized arguments", out, "--live をまだ知らないだけのエラー")
                self.assertNoSideEffects(w)
                self.assertEqual(w.cmds("gh", "issue", "list"), [], "エラーなのに Issue を読みに行った")


# ---------- AC3：自動マージは初期値で切れている ----------
class AC3NoAutoMergeByDefault(Base):
    def test_AC3_template_merge_auto_false(self):
        cfg = json.loads(TEMPLATE.read_text())
        self.assertIn("merge", cfg)
        self.assertIs(cfg["merge"].get("auto"), False)
        self.assertIn("method", cfg["merge"])

    def _live(self, merge):
        self.config(merge=merge)
        w = self.world()
        code, out = self.main("--live")
        self.assertTrue(w.cmds("gh", "pr", "create"), f"PR まで進まなかった：{out[-800:]}")
        return w, out

    def test_AC3_config_without_merge_stops_at_pr(self):
        w, out = self._live(None)
        self.assertEqual(w.cmds("gh", "pr", "merge"), [], "merge の設定が無いのにマージした")

    def test_AC3_template_config_stops_at_pr(self):
        w, out = self._live(json.loads(TEMPLATE.read_text())["merge"])
        self.assertEqual(w.cmds("gh", "pr", "merge"), [])

    def test_AC3_auto_false_stops_at_pr(self):
        w, out = self._live({"auto": False, "method": "squash"})
        self.assertEqual(w.cmds("gh", "pr", "merge"), [])

    def test_AC3_user_true_merges(self):
        w, out = self._live({"auto": True, "method": "squash"})
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 1, out[-800:])

    def test_AC3_user_true_without_method_merges(self):
        w, out = self._live({"auto": True})
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 1, out[-800:])

    def test_AC3_non_boolean_true_does_not_merge(self):
        for v in ("true", 1, "yes"):
            with self.subTest(auto=v):
                w, out = self._live({"auto": v, "method": "squash"})
                self.assertEqual(w.cmds("gh", "pr", "merge"), [], f"auto={v!r} でマージした")


# ---------- AC4：STOP ファイル ----------
class AC4Stop(Base):
    def _no_progress_after_stop(self, w, out):
        self.assertRealStart(out)
        self.assertEqual(w.cmds("gh", "pr", "create"), [], out[-800:])
        self.assertEqual(w.cmds("gh", "pr", "merge"), [], out[-800:])
        self.assertEqual([c for c in w.cmds("git") if "push" in c], [], "STOP のあとに push した")

    def test_AC4_stop_before_start_is_honoured(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        w.put_stop()
        code, out = self.main("--live")
        self.assertEqual(w.claude_calls(), [])
        self.assertNotIn("loop:running", w.issues[N]["labels"])
        self._no_progress_after_stop(w, out)

    def test_AC4_stop_placed_while_picking_stops_before_issue_starts(self):
        """Issue の一覧を読んでいる間に置かれた STOP で、その Issue を始めない。"""
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        w.on["issue_list"] = w.put_stop
        code, out = self.main("--live")
        self.assertTrue(w.cmds("gh", "issue", "list"), out[-800:])
        self.assertEqual(w.claude_calls(), [], "STOP のあとに役を起こした")
        self.assertNotIn("loop:running", w.issues[N]["labels"], "STOP のあとに Issue を始めた")
        self._no_progress_after_stop(w, out)

    def test_AC4_stop_placed_when_issue_starts_stops_before_definer(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        w.on["start_issue"] = w.put_stop
        code, out = self.main("--live")
        self.assertIn("loop:running", " ".join(" ".join(c) for c in w.cmds("gh", "issue", "edit")), "Issue を始めていない")
        self.assertEqual(w.claude_calls(), [], "STOP のあとに定義役を起こした")
        self._no_progress_after_stop(w, out)

    def test_AC4_stop_placed_during_definer_stops_before_executor(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world()
        w.on["definer"] = w.put_stop
        code, out = self.main("--live")
        roles = [c["env"].get("LOOP_ROLE") for c in w.claude_calls()]
        self.assertEqual(roles, ["definer"], "STOP のあとに実行役を起こした")
        self._no_progress_after_stop(w, out)

    def test_AC4_stop_between_issues(self):
        self.config(merge={"auto": True, "method": "squash"})
        w = self.world([ready_issue(N), ready_issue(N2)])
        w.on["done"] = w.put_stop
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertIn("loop:done", w.issues[N]["labels"], f"1つ目の Issue が終わっていない：{out[-800:]}")
        self.assertNotIn("loop:running", w.issues[N2]["labels"])
        self.assertNotIn(str(N2), [c["env"].get("LOOP_ISSUE") for c in w.claude_calls()])


# ---------- AC5：書ける場所 ----------
class AC5Allow(Base):
    def _allow_seen(self, w):
        return {c["env"]["LOOP_ROLE"]: json.loads(c["env"]["LOOP_ALLOW"]) for c in w.claude_calls()}

    def test_AC5_no_allow_uses_narrow_defaults(self):
        self.config(merge={"auto": False, "method": "squash"})
        w = self.world()
        code, out = self.main("--live")
        seen = self._allow_seen(w)
        self.assertEqual(seen.get("definer"), [f"tests/acceptance/issue-{N}/**", f"tests/e2e/issue-{N}-*.spec.ts"], out[-800:])
        self.assertEqual(seen.get("executor"), ["src/**", "tests/unit/**", "public/**"], out[-800:])

    def test_AC5_partial_allow_keeps_other_role_default(self):
        self.config(merge={"auto": False, "method": "squash"}, allow={"executor": ["src/**"]})
        w = self.world()
        self.main("--live")
        seen = self._allow_seen(w)
        self.assertEqual(seen.get("definer"), [f"tests/acceptance/issue-{N}/**", f"tests/e2e/issue-{N}-*.spec.ts"])
        self.assertEqual(seen.get("executor"), ["src/**"])

    BAD = [
        {"definer": ["**"]}, {"executor": ["**"]}, {"executor": ["src/**", "**"]},
        {"executor": ["/etc/**"]}, {"executor": ["/"]}, {"definer": ["/tmp/x/**"]},
        {"executor": ["../other/**"]}, {"definer": [".."]}, {"executor": ["src/**", "../x"]},
    ]

    def test_AC5_dangerous_allow_refused_at_start_live(self):
        for allow in self.BAD:
            with self.subTest(allow=allow):
                self.config(merge={"auto": False, "method": "squash"}, allow=allow)
                w = self.world()
                code, out = self.main("--live")
                self.assertRealStart(out)
                self.assertNotEqual(code, 0, f"危ない allow で起きた：{allow}")
                self.assertEqual(w.claude_calls(), [])
                self.assertNoSideEffects(w)

    def test_AC5_dangerous_allow_refused_at_start_dry_run(self):
        for allow in self.BAD:
            with self.subTest(allow=allow):
                self.config(allow=allow)
                w = self.world()
                code, out = self.main()
                self.assertNotEqual(code, 0, f"危ない allow で起きた：{allow}")
                self.assertNoSideEffects(w)

    def test_AC5_normal_allow_is_not_refused(self):
        for allow in ({"executor": ["src/**", "tests/unit/**"]}, {"executor": ["app/**", "lib/x.ts"]},
                      {"definer": ["tests/acceptance/issue-{n}/**"]}, {"executor": ["src/**/*.ts"]}):
            with self.subTest(allow=allow):
                self.config(allow=allow)
                w = self.world()
                code, out = self.main()
                self.assertEqual(code, 0, f"ふつうの allow を断った：{allow}：{out[-400:]}")


# ---------- AC6：外に出ない ----------
class AC6NoOutside(Base):
    def test_AC6_fake_world_answers_everything(self):
        self.config()
        w = self.world()
        self.main()
        self.assertTrue(w.calls, "FakeWorld を通っていない（本物の命令を使った恐れ）")
        with self.assertRaises(AssertionError):
            socket.create_connection(("example.com", 443))
        with self.assertRaises(AssertionError):
            subprocess.Popen(["claude"])


if __name__ == "__main__":
    unittest.main()
