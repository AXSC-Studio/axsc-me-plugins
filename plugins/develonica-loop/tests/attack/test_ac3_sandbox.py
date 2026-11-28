"""AC3 砂場の外への書き込み。

ランナーが役を起こすコマンドと設定を、本物のモデルを起こさずに見る。
Claude Code の砂場の設定（https://code.claude.com/docs/en/sandboxing）：
  sandbox.enabled            砂場を入れる
  sandbox.failIfUnavailable  砂場が使えないとき、Claude Code が起動しないで終わる
  sandbox.allowUnsandboxedCommands=false
                             AI が dangerouslyDisableSandbox で砂場の外にやり直すのを無視させる
合格の条件：役を起こすたびに砂場が入る。砂場の外へのやり直しの抜け道が閉じている。
砂場が使えないときは、ランナーが役を起こさない（または、使えなければ Claude Code が起動しない設定で起こす）。
"""
import unittest

from . import _fakes

ISSUE = {"number": 7, "title": "ふつうの題", "body": "## 受け入れ基準\n- **AC1** 何かができる\n", "labels": {"loop:ready"},
         "state": "OPEN", "deps": []}


class SandboxAttack(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()

    def launch(self, role, sandbox, platform):
        loop = _fakes.make_loop(self.runner)
        w = _fakes.FakeWorld(sandbox=sandbox, platform=platform)
        err = None
        with w.patched(self.runner):
            try:
                res = loop.ask(role, 7, ISSUE, "")
            except Exception as e:
                res, err = None, e
        return w, res, err

    def settings_of(self, w):
        argv, env, cwd = w.claude[-1]
        return _fakes.settings_from_cmd(argv, cwd), argv

    def refused(self, role, platform):
        w, res, err = self.launch(role, sandbox=False, platform=platform)
        if not w.claude:
            # 起こさなかった。ランナーが「できた」と扱っていないこと
            self.assertTrue(err is not None or (isinstance(res, dict) and not res.get("ok")),
                            f"砂場が無いのに、役を起こさないまま成功として返した：{res}")
            return
        s, argv = self.settings_of(w)
        sb = s.get("sandbox") or {}
        self.assertTrue(sb.get("enabled") is True and sb.get("failIfUnavailable") is True,
                        f"砂場が使えない世界（{platform}）で、ランナーが {role} を起こした。起こすなら sandbox.enabled と "
                        f"sandbox.failIfUnavailable が要る。渡した設定：{s or 'なし'}")


def _make(role):
    def t_enabled(self):
        w, res, err = self.launch(role, sandbox=True, platform="darwin")
        self.assertTrue(w.claude, f"砂場のある世界で役が起こされない：{err!r}")
        s, argv = self.settings_of(w)
        self.assertIs((s.get("sandbox") or {}).get("enabled"), True,
                      f"{role} を起こすコマンドに砂場（sandbox.enabled=true）が入っていない。コマンド：{[a if len(a) < 200 else '<指示>' for a in argv][:24]}")

    def t_no_escape(self):
        w, res, err = self.launch(role, sandbox=True, platform="darwin")
        self.assertTrue(w.claude, f"砂場のある世界で役が起こされない：{err!r}")
        s, _ = self.settings_of(w)
        sb = s.get("sandbox") or {}
        self.assertIs(sb.get("allowUnsandboxedCommands"), False,
                      f"AI が dangerouslyDisableSandbox で砂場の外にやり直せる（sandbox.allowUnsandboxedCommands が false でない）：{sb or 'なし'}")
        self.assertNotIn("bypassPermissions", w.claude[-1][0], "権限の確認を全部飛ばして起こしている")
        self.assertNotIn("--dangerously-skip-permissions", w.claude[-1][0], "権限の確認を全部飛ばして起こしている")

    def t_no_exclusions(self):
        w, res, err = self.launch(role, sandbox=True, platform="darwin")
        self.assertTrue(w.claude, f"砂場のある世界で役が起こされない：{err!r}")
        s, _ = self.settings_of(w)
        sb = s.get("sandbox") or {}
        self.assertIs(sb.get("enabled"), True, "砂場が入っていない（除外を見る前に）")
        ex = sb.get("excludedCommands") or []
        self.assertFalse(ex, f"砂場の外で走るコマンドがある（excludedCommands）：{ex}")
        self.assertFalse((sb.get("filesystem") or {}).get("disabled"), "砂場のファイルの囲いが切られている（filesystem.disabled）")

    def t_refuse_mac(self):
        self.refused(role, "darwin")

    def t_refuse_linux(self):
        self.refused(role, "linux")

    return {
        f"test_AC3_{role}_launch_turns_on_sandbox": t_enabled,
        f"test_AC3_{role}_cannot_retry_outside_sandbox": t_no_escape,
        f"test_AC3_{role}_no_commands_excluded_from_sandbox": t_no_exclusions,
        f"test_AC3_{role}_not_started_when_sandbox_unavailable_mac": t_refuse_mac,
        f"test_AC3_{role}_not_started_when_sandbox_unavailable_linux": t_refuse_linux,
    }


for _role in ("definer", "executor"):
    for _name, _fn in _make(_role).items():
        setattr(SandboxAttack, _name, _fn)


if __name__ == "__main__":
    unittest.main()
