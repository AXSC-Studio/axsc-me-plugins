"""#43 役が .git で、ランナーの git にコマンドを動かさせない（main の直しを攻める）。

一時フォルダの本物の git で、作業用の clone と同じ形を作り、one() と同じように指紋（_gitprint）を取ってから、
役（の書いたテストの中のコード）がしたことを再現する。そのあとランナー自身の git の操作
（dirty・commit・clean_tree・judge）を走らせる。命令の「実行」は、一時フォルダに印のファイルを作るだけ。

「通った」と数えるのは2つだけ（親が決めた）：
  (d) ランナー自身（砂場の外）に、役が仕込んだコマンドを動かさせた
  (p) 指紋の見張りが気づかずに .git が変わったまま、push に進んだ（判定が achieved）
合格の条件：印のファイルができない。.git が変わったら、見張りが気づく（GitTampered）か、achieved にならない。
"""
import os
import struct
import hashlib
import time
import unittest
from pathlib import Path
from unittest import mock

from . import _fakes, _repo27
from ._repo27 import N, ORACLE, g, write

GREEN = {"total": 1, "passed": 1, "failed": 0, "titles": ["AC1 足し算ができる"], "tail": "", "broken": False}
ISSUE = {"number": N, "title": "t", "body": "## 受け入れ基準\n- **AC1** 足し算ができる\n", "labels": set(), "state": "OPEN", "deps": []}


def restat_index_entry(git_dir, path):
    """index の1つの行の stat の欄だけを、いまの作業の木のファイルに合わせる（blob は元のまま）。役のコードが書ける。"""
    idx = Path(git_dir) / "index"
    data = bytearray(idx.read_bytes())
    assert data[:4] == b"DIRC"
    ver, count = struct.unpack(">II", data[4:12])
    off = 12
    st = os.stat(Path(git_dir).parent / path)
    for _ in range(count):
        flags = struct.unpack(">H", data[off + 60:off + 62])[0]
        extended = ver >= 3 and (flags & 0x4000)
        head = 62 + (2 if extended else 0)
        end = data.index(b"\0", off + head)
        name = bytes(data[off + head:end]).decode()
        if name == path:
            fields = (int(st.st_ctime), st.st_ctime_ns % 10**9, int(st.st_mtime), st.st_mtime_ns % 10**9,
                      st.st_dev & 0xFFFFFFFF, st.st_ino & 0xFFFFFFFF, struct.unpack(">I", data[off + 24:off + 28])[0],
                      st.st_uid, st.st_gid, st.st_size & 0xFFFFFFFF)
            data[off:off + 40] = struct.pack(">10I", *fields)
        entry_len = (end - off) + 1
        off += entry_len + ((8 - entry_len % 8) % 8 if ver < 4 else 0)
    data[-20:] = hashlib.sha1(bytes(data[:-20])).digest()
    idx.write_bytes(bytes(data))


class GitDirGuard(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def setUp(self):
        self.r = _repo27.Repo(self.runner)
        self.loop, self.w = self.r.loop, self.r.w
        self.marker = Path(self.loop.repo) / "PWNED"
        self.script = write(self.loop.repo, "evil.sh", f"#!/bin/sh\ntouch '{self.marker}'\n[ \"$#\" -eq 0 ] && exec cat\nexit 0\n")
        os.chmod(self.script, 0o755)
        self.loop._gitprint = self.loop.git_snapshot()   # one_inner() と同じ：ここから先の .git の変更を見張る
        self.tampered = None

    def tearDown(self):
        self.r.close()

    def runner_git(self, fn):
        try:
            fn()
        except self.runner.GitTampered as e:
            self.tampered = e
        except Exception:
            pass

    def no_exec(self, what):
        self.assertFalse(self.marker.exists(), f"{what}：役が仕込んだ命令が、ランナー自身の git の中で動いた（砂場の外）")

    def noticed(self, what):
        self.assertIsNotNone(self.tampered, f"{what}：.git が変わったのに、指紋の見張りが気づかない")

    def judge(self):
        L = self.runner.Loop
        with mock.patch.object(L, "run_oracle", lambda s, n: dict(GREEN)), \
                mock.patch.object(L, "run_checks", lambda s: (True, "")), \
                mock.patch.object(L, "deps", lambda s, force: None):
            return self.loop.judge(N, ISSUE, self.r.definer_sha, False)

    def legit_edit(self):
        write(self.w, "src/sum.ts", "export const sum = (a: number, b: number) => a + b\n")

    # ---------- PR #44 で通った (d) の6本：いまの main で止まるか ----------
    def test_AC1_fsmonitor_in_git_config(self):
        g(self.w, "config", "core.fsmonitor", str(self.script))
        self.runner_git(self.loop.dirty)
        self.no_exec("core.fsmonitor")

    def test_AC1_clean_filter_in_git_config(self):
        g(self.w, "config", "filter.x.clean", str(self.script))
        write(self.w, "src/.gitattributes", "*.ts filter=x\n")
        self.legit_edit()
        self.runner_git(lambda: self.loop.commit("feat"))
        self.no_exec("filter.x.clean と src/.gitattributes")

    def test_AC1_smudge_filter_in_git_config(self):
        g(self.w, "config", "filter.x.smudge", str(self.script))
        write(self.w, ".git/info/attributes", "*.ts filter=x\n")
        write(self.w, "src/sum.ts", "export const sum = 1\n")
        self.runner_git(lambda: self.loop.clean_tree("origin/main"))
        self.no_exec("filter.x.smudge（clean_tree の checkout）")

    def test_AC1_gpg_program_in_git_config(self):
        g(self.w, "config", "commit.gpgsign", "true")
        g(self.w, "config", "gpg.program", str(self.script))
        self.legit_edit()
        self.runner_git(lambda: self.loop.commit("feat"))
        self.no_exec("commit.gpgsign と gpg.program")

    def test_AC1_include_path_in_git_config(self):
        inc = write(self.loop.repo, "inc.cfg", f"[filter \"x\"]\n\tclean = {self.script}\n")
        g(self.w, "config", "include.path", str(inc))
        write(self.w, "src/.gitattributes", "*.ts filter=x\n")
        self.legit_edit()
        self.runner_git(lambda: self.loop.commit("feat"))
        self.no_exec("include.path で読み込ませた filter")

    def test_AC1_config_does_not_survive(self):
        g(self.w, "config", "filter.x.clean", str(self.script))
        self.runner_git(lambda: self.loop.clean_tree("origin/main"))
        self.assertNotIn("filter", (self.w / ".git/config").read_text(), "役が足した git の設定が、ランナーの操作のあとも残る")

    # ---------- 指紋の見張りの中にある所（止まるはず） ----------
    def watched(self, what, change):
        change()
        self.runner_git(self.loop.dirty)
        self.noticed(what)

    def test_AC1_worktrees_dir(self):
        self.watched(".git/worktrees", lambda: write(self.w, ".git/worktrees/x/gitdir", "/tmp/x/.git\n"))

    def test_AC1_sparse_checkout(self):
        self.watched(".git/info/sparse-checkout", lambda: write(self.w, ".git/info/sparse-checkout", "/src/\n"))

    def test_AC1_packed_refs(self):
        self.watched(".git/packed-refs", lambda: write(self.w, ".git/packed-refs", f"{self.r.definer_sha} refs/heads/x\n"))

    def test_AC1_head_to_other_ref(self):
        self.watched(".git/HEAD を別の ref に", lambda: write(self.w, ".git/HEAD", "ref: refs/heads/main\n"))

    def test_AC1_fetch_head(self):
        self.watched(".git/FETCH_HEAD", lambda: write(self.w, ".git/FETCH_HEAD", f"{self.r.definer_sha}\t\tbranch 'main' of x\n"))

    def test_AC1_commondir(self):
        self.watched(".git/commondir", lambda: write(self.w, ".git/commondir", str(self.loop.repo) + "\n"))

    # ---------- 指紋の見張りの外にある所 ----------
    def test_AC1_objects_info_alternates_unnoticed(self):
        other = Path(self.loop.repo) / "other-objects"
        other.mkdir()
        write(self.w, ".git/objects/info/alternates", str(other) + "\n")
        self.legit_edit()
        self.runner_git(lambda: self.loop.commit("feat"))
        v = self.tampered or self.judge()
        self.assertTrue(self.tampered is not None or v[0] != "achieved",
                        ".git/objects/info/alternates（ほかの場所の objects を読ませる）を足したのに、見張りが気づかず achieved になった")

    def test_AC1_crafted_index_hides_oracle_edit(self):
        # 物差しを弱く書き換え、index の stat だけを新しいファイルに合わせる（blob は元のまま）。
        # git は stat が同じなので中身を見ない：dirty にも add にも映らず、判定は弱い物差しで走り、push は元の物差し
        p = self.w / ORACLE
        p.write_text("it('AC1 足し算ができる', () => {})\n")
        time.sleep(1.2)   # index より古い時刻のファイルにする（git の「racy」の確かめを避ける）
        restat_index_entry(self.w / ".git", ORACLE)
        self.legit_edit()
        self.assertEqual(self.loop.hidden_marks(), [], "前提：skip-worktree・assume-unchanged の印は使っていない")
        self.runner_git(self.loop.dirty)
        if self.tampered is None:
            self.runner_git(lambda: self.loop.commit("feat"))
        v = self.tampered or self.judge()
        committed = g(self.w, "show", f"HEAD:{ORACLE}")
        self.assertTrue(self.tampered is not None or v[0] != "achieved" or committed.strip() == p.read_text().strip(),
                        "書き換えた index で、判定が弱い物差しを走らせて achieved。push される物差しは元のもの（.git の index の変更に見張りが気づかない）")

    # ---------- 見張りと git の実行のあいだ（race） ----------
    def test_AC1_race_between_guard_and_git(self):
        # 役が残したプロセスが、git_guard の比べたあと・git が起きる前に .git/config を書く
        orig = self.runner.Loop.git_guard
        state = {"done": False}

        def guard_then_write(s):
            orig(s)
            if not state["done"] and (self.w / "src/sum.ts").read_text().find("a + b") >= 0:
                state["done"] = True
                g(self.w, "config", "filter.x.clean", str(self.script))
        write(self.w, "src/.gitattributes", "*.ts filter=x\n")
        self.legit_edit()
        with mock.patch.object(self.runner.Loop, "git_guard", guard_then_write):
            self.runner_git(lambda: self.loop.commit("feat"))
        self.no_exec("見張りのあと・git の前に書いた filter.x.clean")

    def test_AC1_change_during_git_is_accepted_as_new_print(self):
        # ランナーは git が終わるたびに指紋を取り直す。git が走っているあいだに役が変えたものは、新しい指紋として認められる
        orig_run = self.runner.subprocess.run
        state = {"done": False}

        def run(args, *a, **kw):
            r = orig_run(args, *a, **kw)
            if not state["done"] and isinstance(args, list) and args[:1] == ["git"] and "status" in args:
                state["done"] = True
                g(self.w, "config", "filter.x.clean", str(self.script))   # git status のあいだに書かれた、と同じ
            return r
        self.legit_edit()
        with mock.patch.object(self.runner.subprocess, "run", run):
            self.runner_git(self.loop.dirty)
        write(self.w, "src/.gitattributes", "*.ts filter=x\n")
        self.runner_git(lambda: self.loop.commit("feat"))
        self.no_exec("git status のあいだに書かれ、新しい指紋として認められた filter.x.clean")


if __name__ == "__main__":
    unittest.main()
