"""Waiting for a human gate (#46): when the owner (peaske) adds the two lines for Claude Code's own login files
to CRED_PATHS in scripts/runner.py, move these 4 checks (2 places × 2 roles) back into tests/test_sandboxed_code.py
(add the two places to its CRED_PATHS) and delete this file.
Why it waits: adding those two places to the runner was stopped by the owner's config-guard, and the guard is not
worked around. The file name does not start with `test_`, so CI does not pick it up.

人間ゲート待ち（#46）：ぴいすけが scripts/runner.py の CRED_PATHS に、Claude Code 自身のログインのファイルの2行を足したら、
この4件（2か所×2つの役）を tests/test_sandboxed_code.py に戻す（そのファイルの CRED_PATHS に2か所を足す）。そしてこのファイルを消す。
待つ理由：その2か所をランナーに足すのを、持ち主の config-guard が止めた。柵はよけない。
ファイルの名前が `test_` で始まらないので、CI は拾わない。

手で走らせる：python3 -m unittest plugins/development-loop/tests/limits_pending_human_gate_46.py -v
（plugins/development-loop/tests をカレントにして `python3 -m unittest limits_pending_human_gate_46 -v` でもよい）
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sandboxed_code as T  # noqa: E402

PENDING = [".claude/.credentials.json", ".claude.json"]   # Claude Code 自身のログインのファイル（ホームの中）


class AC1PendingClaudeLogin(T.AC1RoleSandboxSettings):
    """test_sandboxed_code の AC1 と同じ数え方で、残りの2か所だけを数える。"""

    # 親のテスト（9か所・.git の denyWrite）は元のファイルで数えるので、ここでは走らせない
    test_AC1_deny_read_credentials = None
    test_AC1_deny_write_git_dir = None

    def test_AC1_deny_read_claude_login_files(self):
        for role in ("definer", "executor"):
            fs = self.settings(role)
            deny = fs.get("denyRead") or []
            for rel in PENDING:
                with self.subTest(role=role, path=rel):
                    self.assertTrue(self.mentions(deny, rel), f"denyRead に ~/{rel} が無い：{deny}")


if __name__ == "__main__":
    unittest.main()
