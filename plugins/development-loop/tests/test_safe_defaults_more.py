"""Issue #12 の追いテスト：安全側の初期設定の穴（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは scripts/runner.py の main() から、ふつうに起こす（コマンドの引数だけを変える）。
外の世界（claude・git・gh・npx・npm）は、このファイルの FakeWorld が subprocess.run の代わりに答える。
本物のモデル・ネット・gh は使わない。FakeWorld は呼ばれた命令を全部覚えている。

- AC4 の続き：merge のやり直し（update-branch → CI をもう一度待つ）の道と、使用量の上限で待ったあとの道でも STOP を見る
- AC5 の続き：最初の区切りに * ? [ を含む allow・前後に空白のある allow・{n} を入れたあとの形
- AC7：merge.method は squash・merge・rebase のどれかだけ
- AC8：ドライランのとき、最初に「ドライラン」と「--live」の言葉がある1行を出す
- AC9：ruleset で守られていて merge.auto が true でないとき、Issue のコメントは「自動 merge が切ってある」と言う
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
SLUG = "example-owner/example-repo"
N = 4271
LIMIT_TEXT = "You've hit your usage limit · resets 3am"


def load_runner():
    spec = importlib.util.spec_from_file_location("develonica_runner_safe_defaults_more", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def is_graphql_read(a):
    """gh api graphql の読むだけの問い合わせ（mutation でない）。#19 の信用の確かめが使う。"""
    if len(a) < 3 or a[1] != "api" or a[2] != "graphql":
        return False
    q = " ".join(x for x in a if x.startswith("query="))
    return bool(q) and not __import__("re").search(r"\bmutation\b", q)


def is_side_effect(args):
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
        if len(a) > 1 and a[1] == "api" and not is_graphql_read(a) and re.search(r"(-X|--method)\s*(POST|PUT|PATCH|DELETE)|\s-f\s|\s-F\s|--field|--input",
                                                       " ".join(a)):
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
    """subprocess.run の代わり。偽物の GitHub（Issue・ラベル・PR・CI）・git・claude・vitest を演じる。"""

    def __init__(self, repo, issues, protected=True):
        self.repo = Path(repo)
        self.issues = {i["number"]: i for i in issues}
        self.calls = []
        self.protected = protected
        self.executor_done = False
        self.current = N
        self.on = {}                 # 出来事 → 呼ぶ関数
        self.behind_once = False     # 1回目の gh pr merge を「ブランチが遅れている」で失敗させる
        self.limit_once = None       # この役の1回目の claude を「使用量の上限」で失敗させる
        self.checks_calls = 0
        self._limited = set()

    def fire(self, name, *a):
        fn = self.on.get(name)
        if fn:
            fn(*a)

    def put_stop(self, *a):
        p = self.repo / "loop" / "state" / "STOP"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("stop")

    def claude_calls(self):
        return [c for c in self.calls if c["args"] and c["args"][0] == "claude"]

    def cmds(self, *prefix):
        return [c["args"] for c in self.calls if c["args"][:len(prefix)] == list(prefix)]

    def side_effects(self):
        return [c["args"] for c in self.calls if is_side_effect(c["args"])]

    def comments(self):
        out = []
        for a in self.cmds("gh", "issue", "comment"):
            out.append(a[a.index("--body") + 1] if "--body" in a else " ".join(a))
        return out

    def __call__(self, args, cwd=None, text=None, capture_output=None, timeout=None, env=None, shell=False, **kw):
        args = unwrap_sandbox(args)
        if shell or isinstance(args, str):
            self.calls.append({"args": ["<shell>", str(args)], "env": env, "cwd": cwd})
            return self._ok("")
        args = [str(x) for x in args]
        self.calls.append({"args": args, "env": dict(env) if env else None, "cwd": cwd})
        if args[0] == "claude":
            return self._claude(cwd, env or {})
        if args[0] == "git":
            return self._git(args)
        if args[0] == "gh":
            return self._gh(args)
        if args[0] == "npx":
            return self._npx(args)
        return self._ok("")

    @staticmethod
    def _ok(out, code=0, err=""):
        return types.SimpleNamespace(returncode=code, stdout=out, stderr=err)

    def _claude(self, cwd, env):
        role = env.get("LOOP_ROLE")
        if self.limit_once == role and role not in self._limited:
            self._limited.add(role)
            self.fire("limit", role)
            return self._ok(json.dumps({"is_error": True, "result": LIMIT_TEXT, "subtype": "error"}), 1, LIMIT_TEXT)
        app, n = Path(cwd), env.get("LOOP_ISSUE")
        if role == "definer":
            p = app / f"tests/acceptance/issue-{n}/a.test.ts"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("it('AC1 x', () => {})\n")
        elif role == "executor":
            (app / "src").mkdir(parents=True, exist_ok=True)
            (app / "src/a.ts").write_text("export {}\n")
            self.executor_done = True
        self.fire(role or "claude")
        return self._ok(json.dumps({"result": "ok", "is_error": False, "total_cost_usd": 0, "num_turns": 1}))

    def _git(self, args):
        if args[1:2] == ["clone"]:
            Path(args[-1]).mkdir(parents=True, exist_ok=True)
            return self._ok("")
        if "rev-parse" in args:
            return self._ok("deadbeef\n")
        if args[1:3] == ["diff", "--name-status"]:
            return self._ok(f"A\ttests/acceptance/issue-{self.current}/a.test.ts\nA\tsrc/a.ts\n")
        if args[1:3] == ["diff", "--name-only"]:
            return self._ok("src/a.ts\n")
        return self._ok("")

    def _gh(self, args):
        a = args[1:]
        if a[:2] == ["issue", "list"]:
            rows = [{"number": i["number"], "title": i["title"], "body": i["body"], "state": i["state"],
                     "labels": [{"name": l} for l in sorted(i["labels"])]} for i in self.issues.values()]
            return self._ok(json.dumps(rows))
        if a[:2] == ["issue", "edit"]:
            i = self.issues[int(a[2])]
            for k, v in zip(a, a[1:]):
                if k == "--add-label":
                    i["labels"].add(v)
                if k == "--remove-label":
                    i["labels"].discard(v)
            if "--add-label" in a and a[a.index("--add-label") + 1] == "loop:running":
                self.current = int(a[2])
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
            return self._ok(f"https://github.com/{SLUG}/pull/77\n")
        if a[:2] == ["pr", "checks"]:
            self.checks_calls += 1
            self.fire("checks", self.checks_calls)
            return self._ok(json.dumps([{"name": "plugin-ci", "bucket": "pass", "link": ""}]))
        if a[:2] == ["pr", "update-branch"]:
            self.fire("update_branch")
            return self._ok("")
        if a[:2] == ["pr", "merge"]:
            if self.behind_once and len(self.cmds("gh", "pr", "merge")) == 1:
                return self._ok("", 1, "Pull request is not up to date with the base branch (behind)")
            return self._ok("")
        if a[:2] == ["run", "list"]:
            return self._ok("[]")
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


def ready_issue(n, labels=("loop:ready",)):
    return {"number": n, "title": f"issue {n}", "body": "## Acceptance criteria\n- **AC1** x\n", "state": "OPEN",
            "labels": set(labels)}


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "loop").mkdir(parents=True)
        self.sleeps = []

        def refuse(*a, **k):
            raise AssertionError(f"テストが外に出ようとした：{a[:1]}")
        for p in (mock.patch.object(subprocess, "Popen", refuse), mock.patch.object(socket.socket, "connect", refuse),
                  mock.patch.object(socket, "create_connection", refuse), mock.patch.object(os, "system", refuse),
                  mock.patch.object(os, "popen", refuse), mock.patch.object(self.R.time, "sleep", self.sleep)):
            p.start()
            self.addCleanup(p.stop)

    def sleep(self, s):
        self.sleeps.append(s)
        fn = getattr(self, "on_sleep", None)
        if fn:
            fn(s)

    def config(self, **over):
        cfg = {"repo": SLUG, "base": "main", "setup": [], "check": ["npm run lint"], "fresh_deps": "true"}
        cfg.update(over)
        (self.repo / "loop" / "config.json").write_text(json.dumps(cfg))

    def world(self, issues=None, protected=True):
        w = FakeWorld(self.repo, issues if issues is not None else [ready_issue(N)], protected)
        p = mock.patch.object(subprocess, "run", w)
        p.start()
        self.addCleanup(p.stop)
        return w

    def main(self, *flags):
        out = io.StringIO()
        argv = ["runner.py", "--repo", str(self.repo), *flags]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = self.R.main()
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        return (code or 0), out.getvalue()

    def assertRealStart(self, out):
        self.assertNotIn("unrecognized arguments", out, "引数のエラーで終わった")
        self.assertNotIn("usage:", out, "引数のエラーで終わった")


AUTO = {"auto": True, "method": "squash"}


# ---------- AC4 の続き：STOP ----------
class AC4StopMore(Base):
    def test_AC4_baseline_behind_branch_is_merged_after_second_wait(self):
        """STOP が無ければ、遅れたブランチを追いつかせ、もう一度待ってから merge する（この道が本当に通ることの確かめ）。"""
        self.config(merge=AUTO)
        w = self.world()
        w.behind_once = True
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertEqual(len(w.cmds("gh", "pr", "update-branch")), 1, out[-800:])
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 2, out[-800:])

    def test_AC4_stop_during_second_ci_wait_prevents_merge(self):
        self.config(merge=AUTO)
        w = self.world()
        w.behind_once = True
        w.on["checks"] = lambda k: w.put_stop() if w.cmds("gh", "pr", "update-branch") else None
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertEqual(len(w.cmds("gh", "pr", "update-branch")), 1, f"追いつかせる道に入っていない：{out[-800:]}")
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 1, "2回目の待ちのあいだに STOP を置いたのに merge した")

    def test_AC4_stop_during_update_branch_prevents_merge(self):
        self.config(merge=AUTO)
        w = self.world()
        w.behind_once = True
        w.on["update_branch"] = w.put_stop
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 1, "追いつかせている間に STOP を置いたのに merge した")

    def test_AC4_stop_during_first_ci_wait_prevents_merge(self):
        self.config(merge=AUTO)
        w = self.world()
        w.on["checks"] = lambda k: w.put_stop()
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertTrue(w.cmds("gh", "pr", "create"), out[-800:])
        self.assertEqual(w.cmds("gh", "pr", "merge"), [], "CI を待つ間に STOP を置いたのに merge した")

    def _limit(self, role, place):
        self.config(merge=AUTO)
        w = self.world()
        w.limit_once = role
        if place == "limit":
            w.on["limit"] = lambda r: w.put_stop()
        else:
            self.on_sleep = lambda s: w.put_stop()
        code, out = self.main("--live")
        self.assertRealStart(out)
        return w, out

    def test_AC4_stop_while_waiting_for_usage_limit_prevents_reask(self):
        for role in ("definer", "executor"):
            for place in ("limit", "sleep"):
                with self.subTest(role=role, place=place):
                    self.setUp()
                    w, out = self._limit(role, place)
                    calls = [c["env"].get("LOOP_ROLE") for c in w.claude_calls()]
                    self.assertEqual(calls.count(role), 1, f"上限で待ったあと、STOP があるのに {role} を起こし直した：{calls}")
                    self.assertEqual(w.cmds("gh", "pr", "create"), [])
                    self.assertEqual([c for c in w.cmds("git") if "push" in c], [])

    def test_AC4_usage_limit_without_stop_reasks_after_wait(self):
        """STOP が無ければ、上限で待ったあと同じ役を起こし直す（この道が本当に通ることの確かめ）。"""
        self.config(merge=AUTO)
        w = self.world()
        w.limit_once = "definer"
        code, out = self.main("--live")
        calls = [c["env"].get("LOOP_ROLE") for c in w.claude_calls()]
        self.assertEqual(calls[:2], ["definer", "definer"], out[-800:])
        self.assertTrue(self.sleeps, "上限で待っていない")


# ---------- AC5 の続き：allow ----------
class AC5AllowMore(Base):
    BAD = ["?*", "*?", "*.json", ".*", "s*", "[!.]*", "?", "[a-z]*/x.ts", "*/x", "s?c/**",
           " /etc/**", "/etc/** ", "\t../x", " **", "** ", " ../x/**",
           "{n}*", "*{n}", "issue-{n}?/x"]

    def _refused(self, allow, *flags):
        self.config(allow=allow)
        w = self.world()
        code, out = self.main(*flags)
        self.assertRealStart(out)
        self.assertNotEqual(code, 0, f"危ない allow で起きた：{allow!r}：{out[-300:]}")
        self.assertEqual(w.claude_calls(), [])
        self.assertEqual(w.side_effects(), [])

    def test_AC5_wildcard_or_space_in_first_segment_refused(self):
        for p in self.BAD:
            for role in ("definer", "executor"):
                for flags in ((), ("--live",)):
                    with self.subTest(pattern=p, role=role, flags=flags):
                        self.setUp()
                        self._refused({role: [p]}, *flags)

    def test_AC5_bad_pattern_mixed_with_good_refused(self):
        for p in ("*.json", " /etc/**", "[!.]*"):
            with self.subTest(pattern=p):
                self.setUp()
                self._refused({"executor": ["src/**", p, "public/**"]}, "--live")

    def test_AC5_unknown_placeholder_refused_cleanly(self):
        for p in ("{x}/**", "tests/{name}/**", "{0}/**"):
            with self.subTest(pattern=p):
                self.setUp()
                self._refused({"definer": [p]})

    def test_AC5_normal_patterns_still_allowed(self):
        ok = [{"executor": ["src/**", "tests/unit/**", "public/**"]}, {"executor": ["app/**", "lib/x.ts"]},
              {"executor": ["src/*.ts", "src/**/*.tsx"]}, {"definer": ["tests/acceptance/issue-{n}/**", "tests/e2e/issue-{n}-*.spec.ts"]},
              {"executor": [".storybook/main.ts"]}, {"executor": ["src/[id]/page.tsx"]}]
        for allow in ok:
            with self.subTest(allow=allow):
                self.setUp()
                self.config(allow=allow)
                self.world()
                code, out = self.main()
                self.assertEqual(code, 0, f"ふつうの allow を断った：{allow}：{out[-400:]}")


# ---------- AC7：merge.method ----------
class AC7MergeMethod(Base):
    def test_AC7_known_methods_are_used(self):
        for m in ("squash", "merge", "rebase"):
            with self.subTest(method=m):
                self.setUp()
                self.config(merge={"auto": True, "method": m})
                w = self.world()
                code, out = self.main("--live")
                merges = w.cmds("gh", "pr", "merge")
                self.assertEqual(len(merges), 1, out[-600:])
                self.assertIn(f"--{m}", merges[0])
                self.assertFalse([a for a in merges[0] if a == "--admin" or a.startswith("--auto")])

    def test_AC7_unknown_method_refused_at_start(self):
        bad = ["admin", "auto", "", "Squash", "SQUASH", "squash --admin", "squash ", "--admin", "fast-forward", 1, True]
        for m in bad:
            for flags in ((), ("--live",)):
                for auto in (True, False):
                    with self.subTest(method=m, flags=flags, auto=auto):
                        self.setUp()
                        self.config(merge={"auto": auto, "method": m})
                        w = self.world()
                        code, out = self.main(*flags)
                        self.assertRealStart(out)
                        self.assertNotEqual(code, 0, f"merge.method={m!r} で起きた：{out[-300:]}")
                        self.assertEqual(w.side_effects(), [])
                        self.assertEqual(w.cmds("gh", "pr", "merge"), [])

    def test_AC7_method_missing_is_fine(self):
        self.config(merge={"auto": True})
        w = self.world()
        code, out = self.main("--live")
        self.assertEqual(len(w.cmds("gh", "pr", "merge")), 1, out[-600:])


# ---------- AC8：ドライランの最初の1行 ----------
class AC8DryRunBanner(Base):
    def test_AC8_first_line_says_dry_run_and_live(self):
        for flags in ((), ("--dry-run",)):
            with self.subTest(flags=flags):
                self.setUp()
                self.config()
                self.world()
                code, out = self.main(*flags)
                lines = [ln for ln in out.splitlines() if ln.strip()]
                self.assertTrue(lines, "何も出ていない")
                self.assertIn("ドライラン", lines[0], f"最初の行：{lines[0]}")
                self.assertIn("--live", lines[0], f"最初の行：{lines[0]}")

    def test_AC8_banner_even_when_nothing_to_do_or_stop(self):
        for case in ("no_issue", "stop"):
            with self.subTest(case=case):
                self.setUp()
                self.config()
                w = self.world([] if case == "no_issue" else None)
                if case == "stop":
                    w.put_stop()
                code, out = self.main()
                lines = [ln for ln in out.splitlines() if ln.strip()]
                self.assertTrue(lines and "ドライラン" in lines[0] and "--live" in lines[0], out[:300])

    def test_AC8_live_does_not_say_dry_run_first(self):
        self.config()
        self.world()
        code, out = self.main("--live")
        lines = [ln for ln in out.splitlines() if ln.strip()]
        self.assertTrue(lines)
        self.assertNotIn("ドライラン", lines[0])


# ---------- AC9：人の待ちに回すときのコメント ----------
class AC9GateComment(Base):
    def gate(self, protected, merge):
        self.config(merge=merge)
        w = self.world(protected=protected)
        code, out = self.main("--live")
        self.assertRealStart(out)
        self.assertTrue(w.cmds("gh", "pr", "create"), out[-600:])
        self.assertEqual(w.cmds("gh", "pr", "merge"), [])
        cs = w.comments()
        self.assertEqual(len(cs), 1, f"人の待ちのコメントが1つでない：{cs}")
        return cs[0]

    def test_AC9_protected_but_auto_off_says_auto_merge_is_off(self):
        for merge in ({"auto": False, "method": "squash"}, {"method": "squash"}, {"auto": "true", "method": "squash"}):
            with self.subTest(merge=merge):
                self.setUp()
                c = self.gate(True, merge)
                self.assertTrue("merge.auto" in c or "自動 merge" in c or "自動merge" in c, f"自動 merge が切ってあると言っていない：{c}")
                for wrong in ("守られていない", "ruleset が無い", "ruleset がない", "not protected"):
                    self.assertNotIn(wrong, c, f"ruleset で守られているのに「{wrong}」と書いた：{c}")

    def test_AC9_unprotected_says_ruleset_missing(self):
        c = self.gate(False, {"auto": True, "method": "squash"})
        self.assertIn("ruleset", c, c)
        self.assertNotIn("merge.auto", c, f"auto は true なのに切ってあると書いた：{c}")


if __name__ == "__main__":
    unittest.main()
