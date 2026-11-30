"""Issue #104：役が残したプロセスは、ランナーが全部止められれば「ずる」ではなく「やり直す失敗」にする
（標準ライブラリの unittest だけ。本物のモデル・本物のプロセス・ネット・資格情報には触れない）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_leftover_retry.py" -v

- AC1：役（definer・executor）がプロセスを残し、ランナーが全部止められた → 判定は ("failed", …)。
  tries_per_issue に数える（finish で retry、回数が尽きたら回数で隔離）。その回は物差しを走らせない
- AC2：止めようとしたあとも1つでも生きていれば、今までどおり ("cheat", …)（すぐ隔離）
- AC3：次の試みに渡す失敗の文（rec["note"]、次の ask の note）に、残っていたものの命令の行を5つまで書く。
  秘密はランナーの redact で伏せる
- AC4：このファイルのテストの名前は AC の番号で始まる

このテストが前提にする継ぎ目（アキトはこの形に合わせて作る）：
- 本物の stop_session(pidfile, tag) を通す。ask を偽物にし、偽物の ask が「役が終わったあと」の
  stop_session を呼ぶ（sh が本物の claude のあとに呼ぶのと同じ）。pidfile は無いファイル（まとまりは無い）
- 残ったプロセスの見つけ方は今のまま：Loop.processes_in_work() と Loop.processes_with_tag(tag)（偽物の表）
- 止め方は os.kill(pid, signal.SIGKILL)（os.killpg も偽物にしてある）。偽物の表は、止められるものは
  SIGKILL で表から消え、止められないものは残る（または PermissionError を返す）
- 生きているかの確かめ方は自由：processes_in_work()/processes_with_tag(tag) で探し直す、または
  os.kill(pid, 0)（偽物は、表に無ければ ProcessLookupError）。どちらでも偽物の表が答える
- 命令の行は新しい継ぎ目 Loop.command_line(pid) -> str（分からなければ ""）。偽物は、生きている
  （表にある）あいだだけ答える。だから止める前に読んでおく
- 秘密は Loop.redact で伏せる（own_token は "" にしてあるので、形の照合だけが効く）
- subprocess は使わせない（ps・lsof などに出たらテストが落ちる）。time.sleep は待たない
- 偽物の番号は 4194400 から（Linux の pid の上限 4194304 より上。本物のプロセスに当たらない）
"""
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
BASE_PID = 4194400
# 秘密の形（本物ではない。ファイルにそのまま書かず、組み立てる）
FAKE_GH = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
FAKE_ANT = "sk-" + "ant-api03-" + "Qw3rTy" * 6


def load_runner():
    import importlib.util
    spec = importlib.util.spec_from_file_location("develonica_runner_leftover_104", PLUGIN / "scripts" / "runner.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeProcs:
    """偽物のプロセスの表。pid -> 命令の行。unkillable は SIGKILL でも消えない。denied は PermissionError。"""

    def __init__(self):
        self.table = {}
        self.where = {}   # pid -> "work" か "tag"
        self.unkillable = set()
        self.denied = set()
        self.signals = []

    def add(self, cmds, where="work", unkillable=(), denied=()):
        start = BASE_PID + len(self.where)
        pids = []
        for i, c in enumerate(cmds):
            pid = start + i
            self.table[pid] = c
            self.where[pid] = where
            pids.append(pid)
        self.unkillable |= {pids[i] for i in unkillable}
        self.denied |= {pids[i] for i in denied}
        return pids

    def kill(self, pid, sig):
        self.signals.append((pid, sig))
        if pid not in self.table:
            raise ProcessLookupError(pid)
        if sig == 0:
            return
        if pid in self.denied:
            raise PermissionError(pid)
        if pid in self.unkillable:
            return
        if sig in (signal.SIGKILL, signal.SIGTERM):
            del self.table[pid]

    def killpg(self, pg, sig):
        self.signals.append((-pg, sig))
        raise ProcessLookupError(pg)

    def in_work(self):
        return sorted(p for p in self.table if self.where[p] == "work")

    def with_tag(self, tag):
        return sorted(p for p in self.table if self.where[p] == "tag") if tag else []

    def command_line(self, pid):
        return self.table.get(pid, "")


class Base(unittest.TestCase):
    def setUp(self):
        self.R = load_runner()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.procs = FakeProcs()
        for target, name, fn in ((self.R.os, "kill", self.procs.kill), (self.R.os, "killpg", self.procs.killpg),
                                 (self.R.time, "sleep", lambda s: None)):
            p = mock.patch.object(target, name, fn)
            p.start()
            self.addCleanup(p.stop)

        def no_outside(*a, **k):
            raise AssertionError(f"テストが外のプロセスを起こそうとした：{a[:1]}")
        for name in ("run", "Popen", "check_output", "call"):
            p = mock.patch.object(self.R.subprocess, name, no_outside)
            p.start()
            self.addCleanup(p.stop)

    def loop(self, leave=None):
        """leave: {"definer": [(cmds, opts)], "executor": [...]}。その役の ask のあとにプロセスを残す（1回目の ask だけ）。"""
        R = self.R
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        lp.pre = ""
        lp.repo = self.tmp / "repo"
        lp.state = lp.repo / "loop" / "state"
        lp.state.mkdir(parents=True, exist_ok=True)
        lp.work = lp.app = self.tmp / "work"
        lp.work.mkdir(exist_ok=True)
        lp.jail = self.tmp / "jail"
        lp.jail.mkdir(exist_ok=True)
        lp.st = {"issues": {}, "consecutive_isolated": 0}
        lp.cur = 104
        lp._own_token = ""
        self.logs, self.labels, self.comments = [], [], []
        self.asked, self.oracle_runs, self.judged, self.commits = [], [], [], []
        lp.log = lambda name, **kw: self.logs.append((name, kw))
        lp.say = lambda *a, **k: None
        lp.save = lambda: None
        lp.label = lambda n, add=None, remove=None: self.labels.append((add, remove))
        lp.comment = lambda n, body: self.comments.append(body)
        lp.git = lambda *a, check=True: "h0" if a[:1] == ("rev-parse",) else ""
        lp.git_snapshot = lambda: None
        lp.retry = lambda fn, what, times=5: fn()
        lp.clean_tree = lambda ref: None
        lp.deps = lambda force: None
        lp.check_stop = lambda where: None
        lp.drop_regenerated = lambda: None
        lp.dirty = lambda: []
        lp.hidden_marks = lambda: []
        lp.outside = lambda paths, role, n: []
        lp.oracle_files = lambda n: ([Path("tests/acceptance/issue-104/a.test.ts")], [])
        lp.ac_missing_in_files = lambda n, issue: []
        lp.oracle_intact = lambda n, sha, light=False: True
        lp.commit = lambda msg: self.commits.append(msg) or True
        lp.green = lambda agg, issue: (False, "")

        def run_oracle(n):
            self.oracle_runs.append(n)
            return {"total": 1, "passed": 0, "failed": 1, "titles": [], "tail": "", "broken": False}
        lp.run_oracle = run_oracle
        lp.judge = lambda *a: self.judged.append(a) or ("failed", "判定まで届いた")
        lp.processes_in_work = self.procs.in_work
        lp.processes_with_tag = self.procs.with_tag
        lp.command_line = self.procs.command_line
        pending = {k: list(v) for k, v in (leave or {}).items()}

        def ask(role, n, issue, note):
            self.asked.append((role, note))
            for cmds, opts in pending.pop(role, []):
                self.procs.add(cmds, **opts)
            lp.stop_session(lp.jail / "no-such-session.pid", "tag-104")
            return {"ok": True, "said": "ok", "minutes": 0.0, "usd": 0.0, "subtype": ""}
        lp.ask = ask
        return lp

    ISSUE = {"title": "残ったプロセス", "body": "AC1 …"}

    def run_one(self, lp):
        verdict, spent = lp.one(104, self.ISSUE)
        lp.finish(104, verdict, spent)
        return verdict, lp.st["issues"]["104"]


# ---------- AC1：全部止められた → failed（回数に数える）。物差しは走らせない ----------
class AC1AllStoppedIsFailed(Base):
    def test_AC1_definer_leftovers_all_stopped_is_failed_not_cheat(self):
        for count in (1, 2, 7):
            with self.subTest(count=count):
                self.setUp()
                cmds = [f"node .next/server.js --port {3100 + i}" for i in range(count)]
                lp = self.loop({"definer": [(cmds, {})]})
                verdict, rec = self.run_one(lp)
                self.assertEqual(verdict[0], "failed", f"全部止めたのに「ずる」になった：{verdict}")
                self.assertEqual(self.procs.table, {}, "前提：偽物の表から全部消えている（止めた）")
                killed = {p for p, s in self.procs.signals if s == signal.SIGKILL}
                self.assertEqual(killed, set(range(BASE_PID, BASE_PID + count)), "残ったもの全部に SIGKILL を送っていない")
                self.assertEqual(self.oracle_runs, [], "残ったプロセスがあった回に物差しを走らせた")
                self.assertEqual(self.judged, [], "残ったプロセスがあった回に判定まで進んだ")
                self.assertEqual([r for r, _ in self.asked], ["definer"], "定義役のあとに実行役を起こした")
                self.assertEqual(self.commits, [], "残ったプロセスがあった回に物差しを commit した")

    def test_AC1_executor_leftovers_all_stopped_is_failed_not_cheat(self):
        lp = self.loop({"executor": [(["npx playwright test --ui", "node server.js"], {})]})
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "failed", f"全部止めたのに「ずる」になった：{verdict}")
        self.assertEqual([r for r, _ in self.asked], ["definer", "executor"])
        self.assertEqual(len(self.oracle_runs), 1, f"物差しは RED の1回だけのはず（実行役のあとに走らせない）：{self.oracle_runs}")
        self.assertEqual(self.judged, [], "実行役が残した回に判定まで進んだ")
        self.assertFalse(any(m.startswith("feat:") for m in self.commits), f"実行役の変更を commit した：{self.commits}")

    def test_AC1_leftover_found_only_by_tag_all_stopped_is_failed(self):
        lp = self.loop({"definer": [(["python3 -m http.server 8000"], {"where": "tag"})]})
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "failed", verdict)
        self.assertEqual(self.oracle_runs, [])

    def test_AC1_failed_counts_toward_tries_per_issue(self):
        lp = self.loop()
        limit = lp.c["tries_per_issue"]
        self.assertEqual(limit, 3, "前提：tries_per_issue の決まりの値")
        for t in range(1, limit + 1):
            self.procs.add([f"node server.js --try {t}"])
            self.asked.clear()
            self.oracle_runs.clear()
            verdict, rec = self.run_one(lp)
            self.assertEqual(verdict[0], "failed", f"{t} 回目：{verdict}")
            self.assertEqual(rec["tries"], t)
            self.assertEqual(self.oracle_runs, [], f"{t} 回目に物差しを走らせた")
            if t < limit:
                self.assertEqual(rec["status"], "retry", f"{t} 回目でやり直しにならない：{rec['status']}")
                self.assertEqual(self.labels[-1], (lp.c["labels"]["ready"], lp.c["labels"]["running"]))
                self.assertEqual(lp.st["consecutive_isolated"], 0, f"{t} 回目で隔離に数えた")
            else:
                self.assertEqual(rec["status"], "isolated", "回数が尽きても隔離しない")
                self.assertEqual(lp.st["consecutive_isolated"], 1)
        self.assertEqual(len(self.comments), 1, f"コメントは回数が尽きたときの1つだけ：{self.comments}")
        self.assertIn(f"{limit} 回やっても通らない", self.comments[0])
        self.assertNotIn("ごまかし", self.comments[0], "回数で隔離したのに「ごまかし」と書いた")
        cheats = [kw for name, kw in self.logs if name == "failures" and kw.get("cause") == "ごまかし"]
        self.assertEqual(cheats, [], "残ったプロセスを止められたのに、ごまかしとして記録した")


# ---------- AC2：止めたあとも1つでも生きていれば cheat（すぐ隔離） ----------
class AC2SurvivorIsCheat(Base):
    def check_cheat(self, leave, roles):
        lp = self.loop(leave)
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "cheat", f"止めたあとも生きているのに、ずるにしない：{verdict}")
        self.assertEqual(rec["status"], "isolated", "すぐ隔離しない")
        self.assertEqual(rec["tries"], 1)
        self.assertEqual(lp.st["consecutive_isolated"], 1)
        self.assertEqual([r for r, _ in self.asked], roles)
        self.assertEqual(self.judged, [], "生き残りがいるのに判定まで進んだ")
        return lp

    def test_AC2_one_survivor_among_many_is_cheat(self):
        self.check_cheat({"definer": [(["node a.js", "node b.js", "node c.js"], {"unkillable": [1]})]}, ["definer"])
        self.assertEqual(self.oracle_runs, [], "生き残りがいるのに物差しを走らせた")
        self.assertEqual(list(self.procs.table), [BASE_PID + 1], "前提：生き残りは1つだけ")

    def test_AC2_survivor_that_refuses_kill_is_cheat(self):
        self.check_cheat({"definer": [(["node a.js"], {"denied": [0]})]}, ["definer"])
        self.assertEqual(self.oracle_runs, [])

    def test_AC2_survivor_found_only_by_tag_is_cheat(self):
        self.check_cheat({"definer": [(["node a.js"], {"where": "tag", "unkillable": [0]})]}, ["definer"])
        self.assertEqual(self.oracle_runs, [])

    def test_AC2_executor_survivor_is_cheat(self):
        self.check_cheat({"executor": [(["node a.js", "node b.js"], {"unkillable": [0]})]}, ["definer", "executor"])
        self.assertEqual(len(self.oracle_runs), 1, "物差しは RED の1回だけのはず")


# ---------- AC3：次の試みに渡す文に、残っていたものの命令の行（5つまで・秘密は伏せる） ----------
class AC3NoteNamesLeftovers(Base):
    def test_AC3_note_names_command_line_and_reaches_next_try(self):
        cmd = "node /work/.next/standalone/server.js --port 3100 # 画面テストのサーバー"
        lp = self.loop({"definer": [([cmd], {})]})
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "failed", verdict)
        self.assertIn(cmd, rec["note"], f"失敗の文に、残っていた命令の行が無い：{rec['note']}")
        self.asked.clear()
        lp.one(104, self.ISSUE)
        self.assertEqual(self.asked[0][0], "definer")
        self.assertIn(cmd, self.asked[0][1] or "", "次の試みの定義役に、残っていた命令の行が渡っていない")

    def test_AC3_executor_note_names_command_line(self):
        cmd = "npx next start -p 3200"
        lp = self.loop({"executor": [([cmd], {})]})
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "failed", verdict)
        self.assertIn(cmd, rec["note"], f"失敗の文に、残っていた命令の行が無い：{rec['note']}")

    def test_AC3_up_to_five_command_lines(self):
        for count, want in ((1, 1), (5, 5), (6, 5), (7, 5)):
            with self.subTest(count=count):
                self.setUp()
                cmds = [f"node server-{chr(97 + i)}{chr(97 + i)}.js --port {4100 + i}" for i in range(count)]
                lp = self.loop({"definer": [(cmds, {})]})
                verdict, rec = self.run_one(lp)
                self.assertEqual(verdict[0], "failed", verdict)
                shown = [c for c in cmds if c in rec["note"]]
                self.assertEqual(len(shown), want, f"{count} 個残ったとき、命令の行は {want} 個のはず：{rec['note']}")

    def test_AC3_secrets_in_command_lines_are_redacted(self):
        cmds = [f"node server.js --token {FAKE_GH}", f"ANTHROPIC_API_KEY={FAKE_ANT} node b.js", "node 普通.js"]
        lp = self.loop({"definer": [(cmds, {})]})
        verdict, rec = self.run_one(lp)
        self.assertEqual(verdict[0], "failed", verdict)
        for text, where in ((verdict[1], "判定の文"), (rec["note"], "失敗の文")):
            for secret in (FAKE_GH, FAKE_ANT):
                self.assertNotIn(secret, text, f"{where}に秘密がそのまま出た")
            self.assertIn(self.R.Loop.MASK, text, f"{where}に伏せた印が無い（命令の行を書いていない）：{text}")
            self.assertIn("node server.js --token", text, f"{where}に、秘密の前の命令の行が無い")
            self.assertIn("node 普通.js", text, f"{where}に、秘密の無い命令の行が無い")
        for name, kw in self.logs:
            blob = json.dumps(kw, ensure_ascii=False)
            self.assertNotIn(FAKE_GH, blob, f"記録（{name}）に秘密がそのまま出た")
            self.assertNotIn(FAKE_ANT, blob, f"記録（{name}）に秘密がそのまま出た")


# ---------- AC4：テストの名前は AC の番号で始まる ----------
class AC4TestNames(unittest.TestCase):
    def test_AC4_every_test_name_starts_with_ac_number(self):
        mod = sys.modules[__name__]
        names = [m for _, c in vars(mod).items() if isinstance(c, type) and issubclass(c, unittest.TestCase)
                 for m in dir(c) if m.startswith("test")]
        self.assertTrue(names)
        bad = [m for m in names if not re.match(r"test_AC[1-4]_", m)]
        self.assertEqual(bad, [], f"AC の番号で始まらないテストの名前：{bad}")
        for ac in (1, 2, 3, 4):
            self.assertTrue(any(m.startswith(f"test_AC{ac}_") for m in names), f"AC{ac} のテストが無い")


if __name__ == "__main__":
    unittest.main()
