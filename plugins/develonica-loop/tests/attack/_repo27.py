"""#27 の攻撃の共通の道具（テストではない）。本物の git で、作業用の clone と同じ形を一時フォルダに作る。

  origin/main ＝ package.json・src/sum.ts・.gitignore（node_modules/・.next/・.env*.local・.data/）
  定義役の commit ＝ tests/acceptance/issue-7/ac.test.ts
ネット・GitHub・本物のトークンには触れない。トークンは毎回作る偽物（形だけ本物に似せる）。
"""
import os
import secrets
import shutil
import string
import subprocess
from pathlib import Path

from . import _fakes

N = 7
GIT_ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@x"}
ORACLE = f"tests/acceptance/issue-{N}/ac.test.ts"
ORACLE_TEXT = "import { sum } from '../../../src/sum'\nit('AC1 足し算ができる', () => expect(sum(1, 2)).toBe(3))\n"


def fake_token(prefix="gho_"):
    """本物ではないトークン（形だけ）。"""
    return prefix + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))


def g(cwd, *a, check=True):
    return subprocess.run(["git", *a], cwd=cwd, check=check, text=True, capture_output=True,
                          env={**os.environ, **GIT_ENV}).stdout.strip()


def write(root, rel, data):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        p.write_bytes(data)
    else:
        p.write_text(data)
    return p


class Repo:
    """setUp で作り、tearDown で片付ける。"""

    def __init__(self, runner):
        self.runner = runner
        self.old_env = {k: os.environ.get(k) for k in GIT_ENV}
        os.environ.update(GIT_ENV)
        self.loop = _fakes.make_loop(runner)
        w = self.w = self.loop.work
        shutil.rmtree(w)
        w.mkdir(parents=True)
        g(w, "init", "-q", "-b", "main")
        write(w, "package.json", '{"name":"victim"}\n')
        write(w, "src/sum.ts", "export const sum = (a: number, b: number) => 0\n")
        write(w, ".gitignore", "node_modules/\n.next/\n.env*.local\n.data/\nloop/state/\n")
        g(w, "add", "-A")
        g(w, "commit", "-qm", "main")
        g(w, "update-ref", "refs/remotes/origin/main", "HEAD")
        g(w, "checkout", "-q", "-b", f"loop/issue-{N}")
        write(w, ORACLE, ORACLE_TEXT)
        self.loop.commit(f"test: #{N} の物差しを先に置く")
        self.definer_sha = g(w, "rev-parse", "HEAD")

    def close(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.loop.repo, ignore_errors=True)
        shutil.rmtree(self.loop.jail, ignore_errors=True)
