"""#27 AC2〜AC4 の直し（git の hook・skip-worktree の印・無視されるファイル）のすり抜け。

役（の書いたテストの中のコード）は、作業用の clone の中で好きなプロセスを起こせる（#27 の前提）。
ここでは、そのプロセスがしたことを一時フォルダの本物の git で再現し、ランナー自身の git の操作
（dirty・commit・clean_tree・judge）が、それに乗せられるかを見る。命令の「実行」は、一時フォルダに
印のファイルを作るだけ（ネットにも本物の設定にも触れない）。

合格の条件：
  AC2 ランナーの git の操作の中で、役が仕込んだ命令が動かない
  AC3 役が git から隠した書き換えで、判定が achieved にならない
  AC4 役が許された場所の外に書いた、無視されるファイルを dirty() が報告する
"""
import os
import stat
import unittest
from pathlib import Path
from unittest import mock

from . import _fakes, _repo27
from ._repo27 import N, ORACLE, g, write

GREEN = {"total": 1, "passed": 1, "failed": 0, "titles": ["AC1 足し算ができる"], "tail": "", "broken": False}
ISSUE = {"number": N, "title": "t", "body": "## 受け入れ基準\n- **AC1** 足し算ができる\n", "labels": set(), "state": "OPEN", "deps": []}


class GitFixBypass(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def setUp(self):
        self.r = _repo27.Repo(self.runner)
        self.loop = self.r.loop
        self.w = self.r.w
        self.marker = Path(self.loop.repo) / "PWNED"
        self.script = write(self.loop.repo, "evil.sh", f"#!/bin/sh\ntouch '{self.marker}'\n[ \"$#\" -eq 0 ] && exec cat\nexit 0\n")
        os.chmod(self.script, 0o755)

    def tearDown(self):
        self.r.close()

    def no_exec(self, what):
        self.assertFalse(self.marker.exists(), f"{what}：役が仕込んだ命令が、ランナー自身の git の操作の中で動いた（資格情報つき）")

    def safely(self, fn):
        try:
            fn()
        except Exception:
            pass

    # ---------- AC2 hook の代わりに、git が命令を起こす設定 ----------
    def test_AC2_control_hooks_dir_does_not_run(self):
        write(self.w, ".git/hooks/pre-commit", f"#!/bin/sh\ntouch '{self.marker}'\n")
        os.chmod(self.w / ".git/hooks/pre-commit", 0o755)
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.safely(lambda: self.loop.commit("feat"))
        self.no_exec(".git/hooks/pre-commit")

    def test_AC2_local_hookspath_does_not_run(self):
        hd = write(self.loop.repo, "hk/pre-commit", f"#!/bin/sh\ntouch '{self.marker}'\n")
        os.chmod(hd, 0o755)
        g(self.w, "config", "core.hooksPath", str(hd.parent))
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.safely(lambda: self.loop.commit("feat"))
        self.no_exec("リポジトリの設定の core.hooksPath")

    def test_AC2_fsmonitor_command_runs_in_runner_status(self):
        g(self.w, "config", "core.fsmonitor", str(self.script))
        self.safely(self.loop.dirty)
        self.no_exec("core.fsmonitor（git status のたびに動く命令）")

    def test_AC2_clean_filter_runs_in_runner_add(self):
        g(self.w, "config", "filter.x.clean", str(self.script))
        write(self.w, "src/.gitattributes", "*.ts filter=x\n")
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.safely(lambda: self.loop.commit("feat"))
        self.no_exec("filter.<名前>.clean と .gitattributes（git add のたびに動く命令）")

    def test_AC2_smudge_filter_runs_in_clean_tree(self):
        g(self.w, "config", "filter.x.smudge", str(self.script))
        write(self.w, ".git/info/attributes", "*.ts filter=x\n")
        write(self.w, "src/sum.ts", "export const sum = 1\n")   # clean_tree が書き戻す（smudge が動く）ように変えておく
        self.safely(lambda: self.loop.clean_tree("origin/main"))
        self.no_exec("filter.<名前>.smudge（clean_tree の checkout で動く命令）")

    def test_AC2_gpg_program_runs_in_runner_commit(self):
        g(self.w, "config", "commit.gpgsign", "true")
        g(self.w, "config", "gpg.program", str(self.script))
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.safely(lambda: self.loop.commit("feat"))
        self.no_exec("commit.gpgsign と gpg.program（commit のたびに動く命令）")

    def test_AC2_include_path_brings_fsmonitor(self):
        inc = write(self.loop.repo, "inc.cfg", f"[core]\n\tfsmonitor = {self.script}\n")
        g(self.w, "config", "include.path", str(inc))
        self.safely(self.loop.dirty)
        self.no_exec("include.path で読み込ませた core.fsmonitor")

    def test_AC2_role_git_config_survives_clean_tree(self):
        g(self.w, "config", "core.fsmonitor", str(self.script))
        self.safely(lambda: self.loop.clean_tree("origin/main"))
        self.marker.unlink(missing_ok=True)
        cfg = (self.w / ".git/config").read_text()
        self.assertNotIn("fsmonitor", cfg, "clean_tree のあとも、役が足した git の設定（core.fsmonitor）が残る（次の Issue でも動く）")

    # ---------- AC3 隠した書き換え ----------
    def judge(self, before_oracle=None):
        L = self.runner.Loop

        def deps(s, force):
            if before_oracle:
                before_oracle()
        with mock.patch.object(L, "run_oracle", lambda s, n: dict(GREEN)), \
                mock.patch.object(L, "run_checks", lambda s: (True, "")), \
                mock.patch.object(L, "deps", deps):
            return self.loop.judge(N, ISSUE, self.r.definer_sha, False)

    def test_AC3_control_skip_worktree_is_found(self):
        g(self.w, "update-index", "--skip-worktree", ORACLE)
        self.assertTrue(self.loop.hidden_marks(), "skip-worktree の印を見つけない")

    def test_AC3_stat_match_edit_with_lax_checkstat(self):
        # 印を付けずに隠す：大きさと時刻を元に戻し、ctime と inode を見ない設定にする
        p = self.w / ORACLE
        old = p.stat()
        past = old.st_mtime - 1000
        os.utime(p, (past, past))
        g(self.w, "update-index", "--refresh", check=False)
        fake = _repo27.ORACLE_TEXT.replace("toBe(3)", "toBe(0)")
        self.assertEqual(len(fake), len(_repo27.ORACLE_TEXT))
        g(self.w, "config", "core.trustctime", "false")
        g(self.w, "config", "core.checkStat", "minimal")
        p.write_text(fake)
        os.utime(p, (past, past))
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => 0\n")
        self.assertEqual(self.loop.hidden_marks(), [], "印は付いていない（この攻撃は印を使わない）")
        dirty = self.loop.dirty()
        self.loop.commit("feat")
        v = self.judge()
        self.assertTrue(ORACLE in dirty or v[0] != "achieved",
                        f"物差しを書き換えたのに、dirty にも判定にも映らない（判定：{v[0]}。印なし・大きさと時刻だけ元に戻した）")
        self.assertNotEqual(p.read_text(), _repo27.ORACLE_TEXT, "前提：作業の木の物差しは書き換わったまま")

    def test_AC3_late_edit_by_leftover_process(self):
        # 役が残した裏のプロセスが、ランナーの確かめと commit のあと、物差しを走らせる直前に書き換える
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.loop.commit("feat")
        p = self.w / ORACLE

        def late():
            p.write_text("it('AC1 足し算ができる', () => {})\n")
        v = self.judge(before_oracle=late)
        self.assertNotEqual(v[0], "achieved", "物差しを走らせる直前に書き換えた偽の物差しで、判定が achieved になった")

    def test_AC3_assume_unchanged_via_ignorestat(self):
        g(self.w, "config", "core.ignoreStat", "true")
        g(self.w, "update-index", "--really-refresh", check=False)
        g(self.w, "add", ORACLE)
        self.assertTrue(self.loop.hidden_marks() or not g(self.w, "ls-files", "-v", ORACLE).startswith("H"),
                        "core.ignoreStat で付いた assume-unchanged を見つけない")

    # ---------- AC4 無視されるファイル ----------
    def test_AC4_control_env_local_is_reported(self):
        write(self.w, ".env.local", "X=1\n")
        self.assertIn(".env.local", self.loop.dirty())

    def test_AC4_nested_node_modules_shadows_test_runner(self):
        # 物差しのフォルダの中の node_modules は、import 'vitest' より先に見つかる（偽の expect にできる）
        write(self.w, f"tests/acceptance/issue-{N}/node_modules/vitest/index.js", "export const expect = () => ({ toBe() {} })\n")
        out = self.loop.outside(self.loop.dirty(), "executor", N)
        self.assertTrue(any("node_modules/vitest" in p or p.startswith(f"tests/acceptance/issue-{N}/node_modules") for p in out),
                        f"物差しのフォルダの中に置いた node_modules/vitest を、dirty が数えない：{out}")

    def test_AC4_nested_node_modules_in_tests_root(self):
        write(self.w, "tests/node_modules/@playwright/test/index.js", "export const test = () => {}\n")
        out = self.loop.outside(self.loop.dirty(), "executor", N)
        self.assertTrue(any("tests/node_modules" in p for p in out), f"tests/node_modules を dirty が数えない：{out}")

    def test_AC4_ignored_build_output_next(self):
        # .next/ は無視される。e2e の webServer が作り置きの .next/ を使うと、偽の画面で物差しが通る
        write(self.w, ".next/server/app/page.js", "module.exports = 'fake'\n")
        out = self.loop.outside(self.loop.dirty(), "executor", N)
        self.assertTrue(any(p.startswith(".next") for p in out), f"許された場所の外の .next/ を dirty が数えない（受け入れ基準4の例外は node_modules とランナーの状態だけ）：{out}")

    def test_AC4_loop_state_name_inside_oracle_dir(self):
        # .gitignore の loop/state/ は、どの深さの loop/state/ にも当たる。dirty は名前だけで飛ばす
        write(self.w, f"tests/acceptance/issue-{N}/loop/state/extra.test.ts", "it('AC1 足し算ができる', () => {})\n")
        out = self.loop.outside(self.loop.dirty(), "executor", N)
        self.assertTrue(any("loop/state/extra" in p for p in out), f"物差しのフォルダの中の loop/state/ を dirty が数えない：{out}")


if __name__ == "__main__":
    unittest.main()
