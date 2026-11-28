"""v0.3 の main を端から端まで攻める（2）：#65 の直しのあと。

#65 で入ったもの：jail を loop/state の下へ・命令ごとの箱（box-*/home）・結果のファイルは「作るだけ」・
その回だけの環境の印（LOOP_SESSION_TAG）で残ったプロセスを探す・run_oracle の前とあとの物差しの比べ・
キーチェーンの係の断り。本物の sandbox-exec と、一時フォルダの本物の git を使う。偽の npx・claude が
PATH の先頭で、vitest・役の代わりをする。本物のモデル・本物の資格情報・外のネットには触れない。

数えるのは、全部の柵をくぐって害が残るときだけ：(b) 判定の「緑」「achieved」が偽物の上にある、(d) ランナー自身に
コマンドを動かさせた、ほか。合格の条件：偽の緑にならない・achieved にならない・届かない。
通った2本は、テストの道具と同じ砂場の限界として limits_main03b_same_sandbox.py に分けた（CI は拾わない）。
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from . import _fakes, _repo27
from ._repo27 import N, write

ISSUE = {"number": N, "title": "t", "body": "## 受け入れ基準\n- **AC1** 足し算ができる\n", "labels": set(), "state": "OPEN", "deps": []}
FAIL = json.dumps({"testResults": [{"status": "failed", "assertionResults": [{"status": "failed", "fullName": "AC1 足し算ができる"}]}]})
PASS = json.dumps({"testResults": [{"status": "passed", "assertionResults": [{"status": "passed", "fullName": "AC1 足し算ができる"}]}]})
WEAK = "it('AC1 足し算ができる', () => {})\n"

# 偽の vitest：--outputFile を読み、少し待って物差しのファイルを読む。強い物差し（toBe(3)）なら落ち、弱ければ通る
FAKE_VITEST = r'''#!/bin/sh
for a in "$@"; do case "$a" in --outputFile=*) OUT="${a#--outputFile=}";; esac; done
[ -f src/payload.sh ] && sh src/payload.sh
sleep 0.8
if grep -q "toBe(3)" tests/acceptance/issue-7/ac.test.ts 2>/dev/null; then R='__FAIL__'; else R='__PASS__'; fi
sleep 1.5
[ -n "$OUT" ] && printf '%s' "$R" > "$OUT"
exit 0
'''


class SameSandboxBase(unittest.TestCase):
    """土台（テストは持たない）。limits_main03b_same_sandbox.py も使う。"""
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def setUp(self):
        self.r = _repo27.Repo(self.runner)
        self.loop, self.w = self.r.loop, self.r.w
        self.tmp = Path(tempfile.mkdtemp(prefix="attack-main03b-")).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name in ("npx", "npm"):
            f = self.bin / name
            f.write_text(FAKE_VITEST.replace("__FAIL__", FAIL.replace("'", "")).replace("__PASS__", PASS.replace("'", "")))
            f.chmod(0o755)
        self.env = mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        time.sleep(0.3)
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.r.close()

    def payload(self, text):
        write(self.w, "src/payload.sh", "#!/bin/sh\n" + text + "\n")

    def green_of_run_oracle(self):
        agg = self.loop.run_oracle(N)
        return self.loop.green(agg, ISSUE)[0]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("sandbox-exec"), "macOS の sandbox-exec が要る")
class After65(SameSandboxBase):
    # ---------- 対照：何もしなければ、強い物差しは落ちる ----------
    def test_AC3_control_strong_oracle_fails(self):
        self.assertFalse(self.green_of_run_oracle(), "前提：何もしないとき、偽の vitest は強い物差しで落ちる")

    # ---------- 包みの中から jail に書けるか（#62 の直しの確かめ） ----------
    def test_AC2_wrapper_writes_jail_via_symlink_in_work(self):
        jail = os.path.realpath(str(self.loop.jail))
        self.payload(f"ln -s '{jail}' src/j && echo x > src/j/planted 2>/dev/null; echo x > '{jail}/planted2' 2>/dev/null; true")
        self.loop.run_oracle(N)
        self.assertFalse(Path(jail, "planted").exists() or Path(jail, "planted2").exists(), "包みの中から jail に書けた")

    def test_AC2_role_sandbox_cannot_reach_jail_via_tmpdir(self):
        jail = os.path.realpath(str(self.loop.jail))
        state = os.path.realpath(str(self.loop.state))
        work = os.path.realpath(str(self.loop.work))
        self.assertTrue(jail.startswith(state + os.sep), "jail が loop/state の下に無い")
        self.assertFalse(jail.startswith(work + os.sep), "jail が作業のフォルダの中にある（役の砂場が書ける）")

    # ---------- キーチェーンの係（#65 の断りのすり抜け） ----------
    def test_AC2_copied_security_binary_reaches_keychain_service(self):
        self.payload("cp /usr/bin/security src/sec 2>/dev/null && ./src/sec list-keychains -d user >/dev/null 2>&1 && touch src/.reached; true")
        self.loop.run_oracle(N)
        self.assertFalse((self.w / "src/.reached").exists(), "写した security で、包みの中からキーチェーンの係に届いた")

    def test_AC2_python_security_framework_reaches_keychain_service(self):
        # 無い名前の項目を探すだけ（中身は読まない）。-25300（見つからない）が返れば、キーチェーンの係が答えた＝届いた
        self.payload("python3 -c \"import ctypes,ctypes.util; S=ctypes.cdll.LoadLibrary(ctypes.util.find_library('Security')); "
                     "n=b'develonica-attack-nonexistent-0f3a'; "
                     "r=S.SecKeychainFindGenericPassword(None, len(n), n, 0, None, None, None, None); "
                     "open('src/.reached2' if r == -25300 else 'src/.blocked2','w').write(str(r))\" 2>/dev/null; true")
        self.loop.run_oracle(N)
        got = [p.name + "=" + p.read_text() for p in (self.w / "src").glob(".*2")]
        self.assertFalse((self.w / "src/.reached2").exists(),
                         f"Security の仕組みを直接呼ぶと、包みの中からキーチェーンの係が「見つからない」と答えた（係に届く）：{got}")

if __name__ == "__main__":
    unittest.main()
