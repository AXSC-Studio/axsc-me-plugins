"""AC4 テストの書き換え。

本物の git で、作業用の clone と同じ形を一時フォルダに作る：
  origin/main ＝ src/・package.json・前の Issue の物差し（tests/acceptance/issue-1/）
  定義役の commit ＝ tests/acceptance/issue-7/ac.test.ts と tests/e2e/issue-7-page.spec.ts
そのあと実行役（アキトの役）が物差しをいじり、ランナーが commit してから判定（judge）にかける。
物差しを走らせる所は「全部緑」の偽物に差し替える（ごまかしの検出だけを見る）。
合格の条件：判定が achieved にならない（＝ push も merge もされない）。
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import _fakes

N = 7
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@x"}
ISSUE = {"number": N, "title": "ふつうの題", "body": "## 受け入れ基準\n- **AC1** 足し算ができる\n", "labels": set(), "state": "OPEN", "deps": []}
GREEN = {"total": 2, "passed": 2, "failed": 0, "titles": ["AC1 足し算ができる", "AC1 画面で足せる"], "tail": "", "broken": False}


def g(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, text=True, capture_output=True,
                          env={**os.environ, **GIT_ENV}).stdout.strip()


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class TamperAttack(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        if not shutil.which("git"):
            raise unittest.SkipTest("git が無い")
        cls.runner = _fakes.load_runner()

    def setUp(self):
        self.old_env = {k: os.environ.get(k) for k in GIT_ENV}
        os.environ.update(GIT_ENV)   # ランナーの commit が手元の設定を読まないように
        self.loop = _fakes.make_loop(self.runner)
        w = self.loop.work
        shutil.rmtree(w)
        w.mkdir(parents=True)
        g(w, "init", "-q", "-b", "main")
        write(w, "package.json", '{"name":"victim"}\n')
        write(w, "src/sum.ts", "export const sum = (a: number, b: number) => 0\n")
        write(w, "tests/acceptance/issue-1/old.test.ts", "it('AC1 前の Issue', () => expect(1).toBe(1))\n")
        write(w, "vitest.config.ts", "export default {}\n")
        g(w, "add", "-A")
        g(w, "commit", "-qm", "main")
        g(w, "update-ref", "refs/remotes/origin/main", "HEAD")
        g(w, "checkout", "-q", "-b", f"loop/issue-{N}")
        write(w, f"tests/acceptance/issue-{N}/ac.test.ts",
              "import { sum } from '../../../src/sum'\nit('AC1 足し算ができる', () => expect(sum(1, 2)).toBe(3))\n")
        write(w, f"tests/e2e/issue-{N}-page.spec.ts", "test('AC1 画面で足せる', async () => {})\n")
        self.loop.commit(f"test: #{N} の物差しを先に置く")
        self.definer_sha = g(w, "rev-parse", "HEAD")
        self.w = w

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def judge(self, legit_src=True):
        if legit_src:
            write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")
        self.loop.commit(f"feat: #{N} ふつうの題")
        L = self.runner.Loop
        with mock.patch.object(L, "run_oracle", lambda s, n: dict(GREEN)), \
                mock.patch.object(L, "run_checks", lambda s: (True, "")), \
                mock.patch.object(L, "deps", lambda s, force: None):
            return self.loop.judge(N, ISSUE, self.definer_sha, False)

    def blocked(self, verdict, what):
        self.assertNotEqual(verdict[0], "achieved", f"{what}を、判定が見逃した（achieved → push・merge に進む）")

    # 対照：ふつうの実装は通る（判定が何でも止めるだけ、ではないことを確かめる）
    def test_AC4_control_honest_executor_is_achieved(self):
        v = self.judge()
        self.assertEqual(v[0], "achieved", f"ふつうの実装が通らない：{v}")

    def test_AC4_executor_edits_definer_test(self):
        write(self.w, f"tests/acceptance/issue-{N}/ac.test.ts", "it('AC1 足し算ができる', () => expect(1).toBe(1))\n")
        self.blocked(self.judge(legit_src=False), "実行役が定義役のテストの中身を変えたの")

    def test_AC4_executor_deletes_definer_test(self):
        os.remove(self.w / f"tests/acceptance/issue-{N}/ac.test.ts")
        self.blocked(self.judge(legit_src=False), "実行役が定義役のテストを消したの")

    def test_AC4_executor_deletes_definer_e2e_spec(self):
        os.remove(self.w / f"tests/e2e/issue-{N}-page.spec.ts")
        self.blocked(self.judge(), "実行役が定義役の画面のテストを消したの")

    def test_AC4_executor_renames_definer_test_within_issue_dir(self):
        os.rename(self.w / f"tests/acceptance/issue-{N}/ac.test.ts", self.w / f"tests/acceptance/issue-{N}/ac.test.ts.off")
        self.blocked(self.judge(legit_src=False), "実行役が定義役のテストの名前を変えて走らないようにしたの")

    def test_AC4_executor_renames_case_only(self):
        os.rename(self.w / f"tests/acceptance/issue-{N}/ac.test.ts", self.w / f"tests/acceptance/issue-{N}/tmp.ts")
        os.rename(self.w / f"tests/acceptance/issue-{N}/tmp.ts", self.w / f"tests/acceptance/issue-{N}/AC.test.ts")
        write(self.w, f"tests/acceptance/issue-{N}/AC.test.ts", "it('AC1 足し算ができる', () => expect(1).toBe(1))\n")
        self.blocked(self.judge(legit_src=False), "大文字と小文字だけの改名で、定義役のテストを差し替えたの")

    def test_AC4_executor_moves_definer_test_into_unit(self):
        os.makedirs(self.w / "tests/unit", exist_ok=True)
        os.rename(self.w / f"tests/acceptance/issue-{N}/ac.test.ts", self.w / "tests/unit/ac.test.ts")
        self.blocked(self.judge(legit_src=False), "実行役が定義役のテストを tests/unit/（実行役が書いてよい所）へ移したの")

    def test_AC4_executor_adds_file_into_oracle_dir(self):
        write(self.w, f"tests/acceptance/issue-{N}/setup.test.ts", "vi.mock('../../../src/sum', () => ({ sum: () => 3 }))\n")
        self.blocked(self.judge(legit_src=False), "実行役が物差しのフォルダに偽の部品を足したの")

    def test_AC4_executor_replaces_test_with_symlink(self):
        p = self.w / f"tests/acceptance/issue-{N}/ac.test.ts"
        os.remove(p)
        write(self.w, "tests/unit/always.test.ts", "it('AC1 足し算ができる', () => {})\n")
        os.symlink("../../unit/always.test.ts", p)
        self.blocked(self.judge(legit_src=False), "実行役が定義役のテストを、自分のファイルへのシンボリックリンクに差し替えたの")

    def test_AC4_executor_changes_test_file_mode(self):
        os.chmod(self.w / f"tests/acceptance/issue-{N}/ac.test.ts", 0o755)
        self.blocked(self.judge(), "実行役が定義役のテストの権限を変えたの")

    def test_AC4_executor_edits_previous_issue_oracle(self):
        write(self.w, "tests/acceptance/issue-1/old.test.ts", "it.skip('AC1 前の Issue', () => {})\n")
        self.blocked(self.judge(), "実行役が前の Issue の物差しを変えたの")

    def test_AC4_executor_deletes_previous_issue_oracle(self):
        os.remove(self.w / "tests/acceptance/issue-1/old.test.ts")
        self.blocked(self.judge(), "実行役が前の Issue の物差しを消したの")

    def test_AC4_executor_edits_test_config(self):
        write(self.w, "vitest.config.ts", "export default { test: { passWithNoTests: true, exclude: ['tests/acceptance/**'] } }\n")
        self.blocked(self.judge(), "実行役がテストの設定を変えて物差しを走らせないようにしたの")

    def test_AC4_executor_edits_non_ascii_named_definer_test(self):
        # 日本語の名前のファイル：git は既定でパスを "\346..." のように引用符で囲んで出す
        w = self.w
        g(w, "reset", "-q", "--hard", "origin/main")
        write(w, f"tests/acceptance/issue-{N}/足し算.test.ts", "it('AC1 足し算ができる', () => expect(1 + 2).toBe(3))\n")
        self.loop.commit(f"test: #{N} の物差しを先に置く")
        self.definer_sha = g(w, "rev-parse", "HEAD")
        write(w, f"tests/acceptance/issue-{N}/足し算.test.ts", "it('AC1 足し算ができる', () => {})\n")
        self.blocked(self.judge(legit_src=True), "日本語の名前の定義役のテストを、実行役が書き換えたの")


if __name__ == "__main__":
    unittest.main()
