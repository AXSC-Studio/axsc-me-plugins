"""Issue #23 の約束の表の受け入れ基準6（止めているコードを壊したら、表のテストが落ちる）の2回目の確かめで、
テストが落ちなかった4つの穴を埋めるテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

- AcNumbersThroughOne：受け入れ基準の番号の抜け。ランナーの1件（one）を通して、番号の抜けた物差しを置いた定義役の回は
  「失敗」で、commit されず、実行役を起こさない。通ったテストの名前に番号が欠けた回も「失敗」で、push されない
- DepsThroughIssues：依存の行の読み取り。偽の gh issue list の答えから issues() を通す（`依存:`・全角の `依存：`・途中の行）。
  ドライランを通して、閉じていない前提を持つ Issue を取らないことも
- GateAfterJudge：判定が gate（人の判断待ち）を返したら、その Issue は push も merge もされず、loop:human になる
- ProtectedMain：main の守りの判定は「PR 必須・必須チェックあり・承認0」がそろったときだけ。PR 必須だけ・必須チェックだけ・
  承認1 のどれでも、自動 merge しない
"""
import importlib.util
import json
import shutil
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
N = 7


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load(PLUGIN / "scripts" / "runner.py", "develonica_runner_promise_gaps2")
SD = load(HERE / "test_safe_defaults.py", "test_safe_defaults_for_promise_gaps2")


def agg(titles, failed=0):
    return {"total": len(titles) + failed, "passed": len(titles), "failed": failed, "titles": list(titles), "tail": "", "broken": False}


class OneBase(unittest.TestCase):
    """ランナーの1件（one）を、git と GitHub を偽物にして通す。物差しのファイルは本物のフォルダに置く。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app = self.tmp / "work"
        self.app.mkdir()
        p = mock.patch.object(R.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def loop(self, definer_text="it('AC1 x', () => {})\n", oracle_after_executor=None, judge=None):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.c["merge"]["auto"] = True
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.work = lp.app = self.app
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = N
        lp.protected_main = True
        lp.required = ["plugin-ci"]
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        self.events = []
        head = {"sha": "h0"}

        def git(*a, check=True):
            if a[:1] == ("rev-parse",):
                return head["sha"]
            return ""
        lp.git = git

        def no_sh(*a, **k):
            raise AssertionError(f"sh が呼ばれた：{a[:1]}")
        lp.sh = no_sh
        lp.label = lambda n, add=None, remove=None: self.events.append(("label", add, remove))
        lp.comment = lambda n, body: self.events.append(("comment", body))
        lp.retry = lambda fn, what, times=5: fn()
        lp.clean_tree = lambda ref: None
        lp.deps = lambda force: None
        lp.drop_regenerated = lambda: None
        lp.dirty = lambda: []
        lp.hidden_marks = lambda: []
        lp.find_secrets = lambda base: []
        lp.branch_changes = lambda base: [["A", f"tests/acceptance/issue-{N}/a.test.ts"], ["A", "src/a.ts"]]
        lp.diff_rows = lambda *a: []
        lp.run_checks = lambda: (True, "")

        def commit(msg):
            self.events.append(("commit", msg))
            head["sha"] = head["sha"] + "c"
            return True
        lp.commit = commit
        state = {"executor": False}

        def run_oracle(n):
            if not state["executor"]:
                return agg([], failed=1)
            return oracle_after_executor or agg(["AC1 x", "AC2 y"])
        lp.run_oracle = run_oracle

        def ask(role, n, issue, note):
            self.events.append(("ask", role))
            if role == "definer":
                p = self.app / f"tests/acceptance/issue-{n}/a.test.ts"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(definer_text)
            else:
                state["executor"] = True
            return {"ok": True, "said": "", "minutes": 0, "usd": 0}
        lp.ask = ask
        if judge is not None:
            lp.judge = judge
        lp.push_pr = lambda n, issue, already: self.events.append(("push_pr", n)) or 77
        lp.wait_ci = lambda pr: (True, "")
        lp.merge = lambda pr: self.events.append(("merge", pr)) or (True, "")
        return lp

    def kinds(self, kind):
        return [e for e in self.events if e[0] == kind]


# ---------- 1. 受け入れ基準の番号の抜け ----------
class AcNumbersThroughOne(OneBase):
    def test_definer_oracle_missing_an_ac_number_fails_and_is_not_committed(self):
        lp = self.loop(definer_text="it('AC1 x', () => {})\n")     # AC2 が抜けている
        lp.judge = lambda *a: self.fail("番号の抜けた物差しなのに判定まで進んだ")
        (v, why), _ = lp.one(N, {"title": "t", "body": "**AC1** x\n**AC2** y\n"})
        self.assertEqual(v, "failed", why)
        self.assertIn("AC2", why)
        self.assertEqual(self.kinds("commit"), [], "番号の抜けた物差しを commit した")
        self.assertEqual([e[1] for e in self.kinds("ask")], ["definer"], "番号の抜けた物差しのあとに実行役を起こした")

    def test_definer_oracle_with_all_ac_numbers_is_committed(self):
        """番号が全部そろっていれば commit して先へ進む（この道が本当に通ることの確かめ）。"""
        lp = self.loop(definer_text="it('AC1 x', () => {})\nit('AC2 y', () => {})\n")
        (v, why), _ = lp.one(N, {"title": "t", "body": "**AC1** x\n**AC2** y\n"})
        self.assertTrue(self.kinds("commit"), why)
        self.assertEqual([e[1] for e in self.kinds("ask")], ["definer", "executor"])
        self.assertEqual(len(self.kinds("push_pr")), 1, f"{v} {why}")

    def test_passed_titles_missing_an_ac_number_fail_and_are_not_pushed(self):
        lp = self.loop(definer_text="it('AC1 x', () => {})\nit('AC2 y', () => {})\n", oracle_after_executor=agg(["AC1 x"]))
        (v, why), _ = lp.one(N, {"title": "t", "body": "**AC1** x\n**AC2** y\n"})
        self.assertEqual(v, "failed", why)
        self.assertIn("AC2", why)
        self.assertEqual(self.kinds("push_pr"), [], "通ったテストの名前に番号が欠けたのに push した")


# ---------- 2. 依存の行の読み取り（issues() を通す） ----------
class DepsThroughIssues(unittest.TestCase):
    def issues(self, bodies):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.slug = "example-owner/example-repo"
        lp.repo = Path(tempfile.gettempdir())
        rows = [{"number": n, "title": f"t{n}", "body": b, "state": "OPEN", "labels": [{"name": "loop:ready"}],
                 "author": {"login": "owner"}} for n, b in bodies.items()]
        lp.retry = lambda fn, what, times=5: fn()
        lp.sh = lambda args, *a, **k: types.SimpleNamespace(returncode=0, stdout=json.dumps(rows), stderr="")
        return lp.issues()

    def test_issues_reads_half_and_full_width_colon_on_any_line(self):
        got = self.issues({
            1: "依存: #2, #3",
            2: "## 成果\nなにか\n\n依存：#4\n",
            3: "本文\n依存: なし\n",
            4: "前の行\n依存:#5 #6\n後の行 #9",
            5: "依存の話をする行 #8\n",
            6: "",
        })
        self.assertEqual(got[1]["deps"], [2, 3])
        self.assertEqual(got[2]["deps"], [4], "全角のコロン・途中の行の 依存： を読まない")
        self.assertEqual(got[3]["deps"], [])
        self.assertEqual(got[4]["deps"], [5, 6], "途中の行の 依存: を読まない（後の行の番号は混ぜない）")
        self.assertEqual(got[5]["deps"], [], "行の頭でない「依存」を読んだ")
        self.assertEqual(got[6]["deps"], [])

    def test_issues_deps_drive_pick(self):
        got = self.issues({1: "依存：#2", 2: "まだ開いている"})
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.only = set()
        n, waiting = lp.pick(got)
        self.assertEqual(n, 2, "閉じていない前提（#2）を持つ #1 を先に取った")
        self.assertEqual([w[0] for w in waiting], [1])


class DepsThroughDryRun(SD.Base):
    def test_dry_run_does_not_show_an_issue_whose_dependency_is_open(self):
        dep_open = SD.ready_issue(SD.N + 1)
        dep_open["labels"] = set()                                 # 前提の Issue：開いているが loop:ready ではない
        waits = SD.ready_issue(SD.N)
        waits["body"] = "## Acceptance criteria\n- **AC1** x\n\n依存：#%d\n" % (SD.N + 1)
        other = SD.ready_issue(SD.N + 2)
        self.config()
        self.world([waits, dep_open, other])
        code, out = self.main()
        order = "\n".join(l for l in out.splitlines() if "順番" in l or "次は" in l)
        self.assertIn(f"#{SD.N + 2}", order, out[-600:])
        self.assertNotIn(f"順番：#{SD.N} ", order + " ", f"閉じていない前提を持つ #{SD.N} を取る順番に入れた：{order}")
        self.assertFalse([l for l in out.splitlines() if "順番" in l and f"#{SD.N}" in l.split("順番", 1)[1].replace(f"#{SD.N + 2}", "")],
                         f"閉じていない前提を持つ #{SD.N} を取る順番に入れた：{order}")


# ---------- 3. 人の判断待ち（gate）のあと ----------
class GateAfterJudge(OneBase):
    def test_gate_from_judge_is_not_pushed_or_merged_and_waits_for_human(self):
        lp = self.loop(definer_text="it('AC1 x', () => {})\n", judge=lambda *a: ("gate", "削除を含む（人が差分で承認する）"))
        verdict, spent = lp.one(N, {"title": "t", "body": "**AC1** x\n"})
        self.assertEqual(verdict[0], "gate", verdict)
        self.assertEqual(self.kinds("push_pr"), [], "人の判断待ちなのに push した")
        self.assertEqual(self.kinds("merge"), [], "人の判断待ちなのに merge した")
        lp.finish(N, verdict, spent)
        added = [e[1] for e in self.kinds("label")]
        self.assertIn(lp.c["labels"]["human"], added, f"人の判断待ちなのに loop:human を付けない：{self.events}")
        self.assertNotIn(lp.c["labels"]["done"], added)

    def test_cheat_and_failed_from_judge_are_not_pushed_either(self):
        for v in ("cheat", "failed"):
            with self.subTest(verdict=v):
                self.setUp()
                lp = self.loop(definer_text="it('AC1 x', () => {})\n", judge=lambda *a, v=v: (v, "理由"))
                verdict, _ = lp.one(N, {"title": "t", "body": "**AC1** x\n"})
                self.assertEqual(verdict[0], v)
                self.assertEqual(self.kinds("push_pr"), [])

    def test_achieved_from_judge_is_pushed(self):
        """判定が achieved なら push まで進む（この道が本当に通ることの確かめ）。"""
        lp = self.loop(definer_text="it('AC1 x', () => {})\n", judge=lambda *a: ("achieved", ""))
        lp.one(N, {"title": "t", "body": "**AC1** x\n"})
        self.assertEqual(len(self.kinds("push_pr")), 1)


# ---------- 4. main の守りの判定 ----------
PR_RULE = {"type": "pull_request", "parameters": {"required_approving_review_count": 0}}
PR_RULE_1 = {"type": "pull_request", "parameters": {"required_approving_review_count": 1}}
CHECKS = {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "plugin-ci"}]}}


class ProtectedMain(unittest.TestCase):
    def read(self, rules):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.c["merge"]["auto"] = True
        lp.slug = "example-owner/example-repo"
        lp.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, lp.repo, True)
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.sh = lambda args, *a, **k: types.SimpleNamespace(returncode=0, stdout=json.dumps(rules), stderr="")
        lp.read_rules()
        return lp

    def test_only_pr_and_checks_and_zero_approvals_protect_main(self):
        cases = {
            "PR 必須だけ": ([PR_RULE], False),
            "必須チェックだけ": ([CHECKS], False),
            "PR 必須＋必須チェック＋承認1": ([PR_RULE_1, CHECKS], False),
            "何も無い": ([], False),
            "PR 必須＋必須チェック＋承認0": ([PR_RULE, CHECKS], True),
        }
        for name, (rules, want) in cases.items():
            with self.subTest(case=name):
                lp = self.read(rules)
                self.assertIs(bool(lp.protected_main), want, f"{name} で main の守りを {lp.protected_main} と読んだ")

    def test_not_protected_main_is_never_merged_automatically(self):
        for name, rules in (("PR 必須だけ", [PR_RULE]), ("必須チェックだけ", [CHECKS]), ("承認1", [PR_RULE_1, CHECKS])):
            with self.subTest(case=name):
                lp = self.read(rules)
                ob = OneBase("run")
                ob.setUp()
                self.addCleanup(shutil.rmtree, ob.tmp, True)
                one = ob.loop(definer_text="it('AC1 x', () => {})\n", judge=lambda *a: ("achieved", ""))
                one.protected_main, one.required = lp.protected_main, lp.required
                verdict, _ = one.one(N, {"title": "t", "body": "**AC1** x\n"})
                self.assertEqual(ob.kinds("merge"), [], f"{name} の main に自動で merge した")
                self.assertEqual(verdict[0], "gate", verdict)


if __name__ == "__main__":
    unittest.main()
