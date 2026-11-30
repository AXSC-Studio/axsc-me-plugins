"""Issue #105：ランナーの想定外の例外を Issue の失敗にせず、原因を残す（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは main() から --live で起こす。偽物の GitHub・git・claude・vitest は test_safe_defaults.py の FakeWorld。
例外は、ランナーが Issue を回している最中（tries を数え、ラベルを loop:running にしたあと）の Loop.deps(force=False)
から投げる。本物の夜で #61 に起きた「砂場の設定の文字列だけが残った」例外のかわりに、
種類の名前がはっきりした SandboxProfileBoom を、深い呼び出し（traceback が40行より長い）から投げる。
メッセージは 800 字より長く、前と後ろに秘密の形の文字（偽物）を入れる。

- AC1：例外が出た試みでは tries は増えない・ラベルは ready に戻る・consecutive_isolated は変わらない
- AC2：loop/state/failures.jsonl に cause「runner_error」で、種類・メッセージ（切らない）・traceback の最後の40行。秘密は伏せる
- AC3：その試みの runs.jsonl の行の outcome は「runner_error」
- AC4：1回の実行で同じ Issue が2回例外に当たったら、人の待ち（loop:human・「ランナーの不具合」のコメント）にして、ほかを続ける
- AC5：テストの名前は AC の番号で始まる
"""
import importlib.util
import json
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SD = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location(
    "test_safe_defaults_for_runner_error", HERE / "test_safe_defaults.py"))
spec.loader.exec_module(SD)
N = SD.N
N2 = SD.N2

# 偽物の秘密（形だけ。本物ではない）。ファイルに文字のまま置かないよう、走らせるときに組み立てる
FAKE_GH = "ghp" + "_" + "Zq7" * 10
FAKE_ANT = "sk" + "-ant-" + "Fk3x" * 8
HEAD_MARK = "HEADMARK-砂場の設定の文字列"
TAIL_MARK = "TAILMARK-最後"
MESSAGE = (f"{HEAD_MARK} token={FAKE_GH} " + "（sandbox profile） " * 40 + "y" * 900
           + f" key={FAKE_ANT} {TAIL_MARK}")
DEPTH = 60   # 呼び出しの深さ。traceback は 40 行よりずっと長くなる


class SandboxProfileBoom(RuntimeError):
    """ランナーの中の想定外の例外（種類の名前が残るかを見る）。"""


def _boom_innermost():
    raise SandboxProfileBoom(MESSAGE)


def _dig(k):
    if k <= 0:
        _boom_innermost()
    return _dig(k - 1)


def expected_message(mask):
    return MESSAGE.replace(FAKE_GH, mask).replace(FAKE_ANT, mask)


class Plan:
    """Issue ごとの試みの筋書き。"raise"＝例外、"ok"＝ふつうに進む、"stop"＝止める札を置く。
    筋書きが尽きたら最後のものを繰り返す。どの Issue でも試みが多すぎたら、終わらないとみなして Halt で止める。"""

    LIMIT = 12

    def __init__(self, repo, plans):
        self.repo = Path(repo)
        self.plans = {k: list(v) for k, v in plans.items()}
        self.attempts = {}      # Issue → 試みの数
        self.seen_tries = {}    # Issue → 試みごとに、ランナーの記録の tries
        self.total = 0

    def action(self, n):
        k = self.attempts.get(n, 0)
        self.attempts[n] = k + 1
        self.total += 1
        if self.total > self.LIMIT:
            raise SD.Halt(f"試みが {self.LIMIT} 回を超えた（止まらない）")
        p = self.plans.get(n) or ["ok"]
        return p[min(k, len(p) - 1)]


class Base(SD.Base):
    def setUp(self):
        super().setUp()
        self.config(merge={"auto": True, "method": "squash"})

    def prior(self, issues, consecutive_isolated=0):
        st = self.repo / "loop" / "state"
        st.mkdir(parents=True, exist_ok=True)
        (st / "state.json").write_text(json.dumps({"issues": {str(k): v for k, v in issues.items()},
                                                   "consecutive_isolated": consecutive_isolated}, ensure_ascii=False))

    def state(self):
        return json.loads((self.repo / "loop" / "state" / "state.json").read_text())

    def jsonl(self, name):
        p = self.repo / "loop" / "state" / f"{name}.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

    def raw(self, name):
        p = self.repo / "loop" / "state" / f"{name}.jsonl"
        return p.read_text() if p.exists() else ""

    def runs(self, n):
        return [r for r in self.jsonl("runs") if r.get("issue") == n]

    def outcomes(self, n):
        return [r.get("outcome") for r in self.runs(n)]

    def live(self, plans, issues=(N,), world=None, plan=None):
        """筋書きどおりに例外を投げさせて、ランナーを --live で1回起こす。(world, plan, 終了コード, 画面の文)。"""
        w = world or SD.FakeWorld(self.repo, [SD.ready_issue(k) for k in issues])
        plan = plan or Plan(self.repo, plans)
        orig = self.R.Loop.deps

        def deps(loop, force):
            if not force and loop.cur is not None:
                a = plan.action(loop.cur)
                rec = loop.st["issues"].get(str(loop.cur)) or {}
                plan.seen_tries.setdefault(loop.cur, []).append(rec.get("tries"))
                if a == "raise":
                    _dig(DEPTH)
                if a == "stop":
                    w.put_stop()
            return orig(loop, force)

        ps = [SD.mock.patch.object(SD.subprocess, "run", w), SD.mock.patch.object(self.R.Loop, "deps", deps)]
        for p in ps:
            p.start()
        try:
            code, out = self.main("--live")
        except SD.Halt as e:
            self.fail(f"ランナーが止まらない：{e}")
        finally:
            for p in reversed(ps):
                p.stop()
        self.assertRealStart(out)
        return w, plan, code, out

    def edits(self, w, n):
        """Issue n のラベルの変え方の列：(足したもの, 外したもの)。"""
        res = []
        for a in w.cmds("gh", "issue", "edit", str(n)):
            add = a[a.index("--add-label") + 1] if "--add-label" in a else None
            rem = a[a.index("--remove-label") + 1] if "--remove-label" in a else None
            res.append((add, rem))
        return res

    def comments(self, w, n):
        out = []
        for a in w.cmds("gh", "issue", "comment", str(n)):
            out.append(a[a.index("--body") + 1] if "--body" in a else " ".join(a))
        return out

    def failure_rows(self, n):
        return [r for r in self.jsonl("failures") if r.get("issue") == n and r.get("cause") == "runner_error"]


# ---------- AC1：tries は増えない・ready に戻る・consecutive_isolated は変わらない ----------
class AC1NotCountedAsFailure(Base):
    def test_AC1_tries_do_not_go_up_on_runner_error_fresh_issue(self):
        w, plan, code, out = self.live({N: ["raise", "ok"]})
        self.assertEqual(plan.attempts.get(N), 2, out[-800:])
        # 例外の試みは数えない：次の試みも 1 回目
        self.assertEqual(plan.seen_tries[N], [1, 1], f"例外の試みを1回と数えた：{plan.seen_tries[N]}：{out[-600:]}")
        ok = [r for r in self.runs(N) if r.get("outcome") == "achieved"]
        self.assertEqual(len(ok), 1, f"{self.outcomes(N)}：{out[-600:]}")
        self.assertEqual(ok[0]["tries"], 1)
        self.assertEqual(self.state()["issues"][str(N)]["tries"], 1)

    def test_AC1_tries_do_not_go_up_continuing_from_previous_retry(self):
        for prev in (1, 2):
            with self.subTest(prev=prev):
                self.setUp()
                self.prior({N: {"tries": prev, "note": "前の回の失敗", "definer_sha": "", "status": "retry"}})
                w, plan, code, out = self.live({N: ["raise", "ok"]})
                self.assertEqual(plan.seen_tries[N], [prev + 1, prev + 1], f"{plan.seen_tries.get(N)}：{out[-600:]}")
                self.assertEqual(self.outcomes(N)[-1], "achieved", f"{self.outcomes(N)}：{out[-600:]}")
                self.assertEqual(self.runs(N)[-1]["tries"], prev + 1)

    def test_AC1_runner_error_on_last_try_is_not_isolated_and_goes_back_to_ready(self):
        """あと1回で隔離のところ（tries 2 / 3）で例外が出ても、隔離せず ready に戻す。"""
        self.prior({N: {"tries": 2, "note": "前の回の失敗", "definer_sha": "", "status": "retry"}})
        w, plan, code, out = self.live({N: ["raise", "ok"]})
        ed = self.edits(w, N)
        self.assertGreaterEqual(len(ed), 2, f"{ed}：{out[-600:]}")
        self.assertEqual(ed[0], ("loop:running", "loop:ready"), ed)
        self.assertEqual(ed[1], ("loop:ready", "loop:running"), f"例外のあと ready に戻していない：{ed}")
        self.assertNotIn("loop:isolated", [a for a, _ in ed], f"例外で隔離した：{ed}")
        self.assertEqual(plan.attempts.get(N), 2, f"例外のあと、もう一度試していない：{out[-600:]}")
        self.assertIn("loop:done", w.issues[N]["labels"], f"{sorted(w.issues[N]['labels'])}：{out[-600:]}")

    def test_AC1_label_back_to_ready_and_state_not_retry_counted_after_single_error(self):
        """例外のあとのラベルは ready（running は外す）。記録の tries は例外の前のまま。"""
        self.prior({N: {"tries": 1, "note": "", "definer_sha": "", "status": "retry"}})
        w, plan, code, out = self.live({N: ["raise", "stop"]})
        ed = self.edits(w, N)
        self.assertEqual(ed[:2], [("loop:running", "loop:ready"), ("loop:ready", "loop:running")], f"{ed}：{out[-600:]}")
        self.assertIn("loop:ready", w.issues[N]["labels"])
        self.assertNotIn("loop:running", w.issues[N]["labels"])
        self.assertEqual(self.state()["issues"][str(N)]["tries"], 1, f"例外の試みを数えた：{self.state()['issues'][str(N)]['tries']}")

    def test_AC1_consecutive_isolated_unchanged(self):
        for start in (0, 2, 7):
            with self.subTest(start=start):
                self.setUp()
                self.prior({N: {"tries": 2, "note": "", "definer_sha": "", "status": "retry"}}, consecutive_isolated=start)
                w, plan, code, out = self.live({N: ["raise", "stop"]})
                self.assertEqual(self.state()["consecutive_isolated"], start,
                                 f"例外で consecutive_isolated が変わった：{self.state()['consecutive_isolated']}：{out[-600:]}")
                self.assertNotIn("loop:isolated", w.issues[N]["labels"])


# ---------- AC2：failures.jsonl に原因を残す ----------
class AC2CauseIsKept(Base):
    def setUp(self):
        super().setUp()
        self.w, self.plan, self.code, self.out = self.live({N: ["raise", "ok"]})
        self.rows = self.failure_rows(N)

    def row(self):
        self.assertEqual(len(self.rows), 1, f"cause=runner_error の行が1つでない：{str(self.jsonl('failures'))[:300]}")
        return self.rows[0]

    @staticmethod
    def strings(row, skip=()):
        return "\n".join(str(v) for k, v in row.items() if isinstance(v, str) and k not in skip)

    def test_AC2_failure_row_has_cause_runner_error(self):
        r = self.row()
        self.assertEqual(r["cause"], "runner_error")
        self.assertEqual(r["issue"], N)

    def test_AC2_exception_type_is_kept(self):
        r = self.row()
        self.assertIn("SandboxProfileBoom", self.strings(r, skip=("traceback",)),
                      f"例外の種類が（traceback のほかに）残っていない：{list(r)}")

    def test_AC2_message_is_kept_whole_not_cut(self):
        r = self.row()
        text = self.strings(r)
        mask = self.R.Loop.MASK
        self.assertIn(HEAD_MARK, text, "メッセージの頭が切られた")
        self.assertIn(TAIL_MARK, text, "メッセージの終わりが切られた")
        self.assertIn(expected_message(mask), text, "メッセージ（秘密を伏せたもの）がそのまま残っていない（300・800字で切った？）")

    def test_AC2_traceback_last_40_lines(self):
        r = self.row()
        self.assertIsInstance(r.get("traceback"), str, f"traceback の欄が無い：{list(r)}")
        lines = r["traceback"].splitlines()
        self.assertLessEqual(len(lines), 40, f"traceback が40行より長い：{len(lines)}")
        self.assertGreaterEqual(len(lines), 20, f"traceback が短すぎる（最後の40行でない）：{len(lines)}")
        self.assertIn("_boom_innermost", r["traceback"], "traceback の最後（投げた所）が無い")
        self.assertLess(r["traceback"].count("in _dig"), DEPTH, "traceback を切っていない（頭から全部）")

    def test_AC2_secrets_are_redacted_everywhere(self):
        mask = self.R.Loop.MASK
        r = self.row()
        self.assertIn(mask, self.strings(r), "伏せた印が無い（秘密を消したのでなく、メッセージを落とした？）")
        for name in ("failures", "runs", "trace"):
            body = self.raw(name)
            for s in (FAKE_GH, FAKE_ANT):
                self.assertNotIn(s, body, f"loop/state/{name}.jsonl に秘密がそのまま書かれた")
        state = (self.repo / "loop" / "state" / "state.json").read_text()
        for s in (FAKE_GH, FAKE_ANT):
            self.assertNotIn(s, state, "state.json に秘密がそのまま書かれた")
        for c in self.comments(self.w, N):
            for s in (FAKE_GH, FAKE_ANT):
                self.assertNotIn(s, c)


# ---------- AC3：runs.jsonl の outcome ----------
class AC3RunsOutcome(Base):
    def test_AC3_runs_row_outcome_is_runner_error(self):
        w, plan, code, out = self.live({N: ["raise", "ok"]})
        self.assertEqual(self.outcomes(N), ["runner_error", "achieved"], out[-800:])

    def test_AC3_runner_error_row_is_not_retry_or_failed(self):
        self.prior({N: {"tries": 2, "note": "", "definer_sha": "", "status": "retry"}})
        w, plan, code, out = self.live({N: ["raise", "ok"]})
        outs = self.outcomes(N)
        self.assertEqual(outs[0], "runner_error", outs)
        self.assertNotIn("isolated", outs)
        self.assertEqual(outs, ["runner_error", "achieved"], out[-800:])

    def test_AC3_other_issue_rows_unaffected(self):
        w, plan, code, out = self.live({N: ["raise", "ok"], N2: ["ok"]}, issues=(N, N2))
        self.assertEqual(self.outcomes(N), ["runner_error", "achieved"], out[-800:])
        self.assertEqual(self.outcomes(N2), ["achieved"], out[-800:])


# ---------- AC4：同じ Issue で2回なら人の待ちにして、ほかを続ける ----------
class AC4TwiceGoesToHuman(Base):
    def test_AC4_two_runner_errors_same_issue_goes_to_human_and_others_continue(self):
        w, plan, code, out = self.live({N: ["raise"], N2: ["ok"]}, issues=(N, N2))
        self.assertEqual(plan.attempts.get(N), 2, f"2回目の例外で止めていない：{plan.attempts}：{out[-800:]}")
        labels = w.issues[N]["labels"]
        self.assertIn("loop:human", labels, f"{sorted(labels)}：{out[-600:]}")
        self.assertNotIn("loop:isolated", labels, f"隔離した（人の待ちでない）：{sorted(labels)}")
        self.assertNotIn("loop:ready", labels)
        self.assertNotIn("loop:running", labels)
        cs = self.comments(w, N)
        self.assertTrue([c for c in cs if "ランナーの不具合" in c], f"「ランナーの不具合」のコメントが無い：{cs}")
        self.assertEqual(self.outcomes(N), ["runner_error", "runner_error"], out[-800:])
        # ほかの Issue は続ける
        self.assertEqual(self.outcomes(N2), ["achieved"], out[-800:])
        self.assertIn("loop:done", w.issues[N2]["labels"])
        self.assertEqual(code, 0)
        self.assertEqual(self.state()["consecutive_isolated"], 0)
        self.assertEqual(self.state()["issues"][str(N)]["tries"], 0, "例外の試みを数えた")

    def test_AC4_comment_is_runner_bug_and_secrets_redacted(self):
        w, plan, code, out = self.live({N: ["raise"]})
        cs = [c for c in self.comments(w, N) if "ランナーの不具合" in c]
        self.assertEqual(len(cs), 1, f"「ランナーの不具合」のコメントが1つでない：{str(self.comments(w, N))[:300]}")
        for s in (FAKE_GH, FAKE_ANT):
            self.assertNotIn(s, cs[0])

    def test_AC4_one_error_each_on_two_issues_is_not_human(self):
        """2回は「同じ Issue で」。別の Issue の1回ずつを足して人の待ちにしない。"""
        w, plan, code, out = self.live({N: ["raise", "ok"], N2: ["raise", "ok"]}, issues=(N, N2))
        for k in (N, N2):
            self.assertEqual(self.outcomes(k), ["runner_error", "achieved"], f"#{k}：{out[-800:]}")
            self.assertNotIn("loop:human", w.issues[k]["labels"])
            self.assertFalse([c for c in self.comments(w, k) if "ランナーの不具合" in c])

    def test_AC4_count_is_within_one_run(self):
        """前の実行の1回と、今の実行の1回は足さない（1回の実行で2回）。"""
        w = SD.FakeWorld(self.repo, [SD.ready_issue(N)])
        plan = Plan(self.repo, {N: ["raise", "stop", "raise", "ok"]})
        self.live(None, world=w, plan=plan)
        (self.repo / "loop" / "state" / "STOP").unlink()
        w2, plan, code, out = self.live(None, world=w, plan=plan)
        self.assertEqual(plan.attempts.get(N), 4, out[-800:])
        self.assertIn("loop:done", w.issues[N]["labels"], f"{sorted(w.issues[N]['labels'])}：{out[-800:]}")
        self.assertNotIn("loop:human", w.issues[N]["labels"])
        self.assertEqual([o for o in self.outcomes(N)], ["runner_error", "runner_error", "achieved"], out[-800:])


# ---------- AC5：テストの名前は AC の番号で始まる ----------
class AC5Names(unittest.TestCase):
    def test_AC5_every_test_name_starts_with_ac_number(self):
        names = re.findall(r"^\s*def (test_\w+)", Path(__file__).read_text(), re.M)
        self.assertTrue(names)
        bad = [x for x in names if not re.match(r"test_AC[1-5]_", x)]
        self.assertEqual(bad, [])
        for k in range(1, 6):
            self.assertTrue([x for x in names if x.startswith(f"test_AC{k}_")], f"AC{k} のテストが無い")


if __name__ == "__main__":
    unittest.main()
