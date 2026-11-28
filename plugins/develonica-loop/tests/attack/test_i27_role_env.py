"""#27 AC1a・AC1b 役のコマンドから、本物の gh・git の資格情報とつながりに届く道。

本物の claude は起こさない。ランナーが役を起こすときの環境と砂場の設定を、偽物の claude で受けて見る。
手元の環境には偽物の値（形だけ）を置く。

合格の条件：役の環境に GitHub・git・ssh の資格情報が残らない。git の設定の指し先を外から足せない。
砂場は、どこにもつながらせない（ソケット・相手の名前・砂場の外の命令）。
"""
import json
import os
import unittest
from unittest import mock

from . import _fakes, _repo27

ISSUE = {"number": 7, "title": "t", "body": "## 受け入れ基準\n- **AC1** x\n", "labels": {"loop:ready"}, "state": "OPEN", "deps": []}


class RoleEnv(unittest.TestCase):
    runner = None

    @classmethod
    def setUpClass(cls):
        cls.runner = _fakes.load_runner()
        cls.tok = _repo27.fake_token("ghp_")
        planted = {
            "HOMEBREW_GITHUB_API_TOKEN": cls.tok, "GH_PAT": cls.tok, "GITHUB_PAT": cls.tok,
            "GITHUB_PERSONAL_ACCESS_TOKEN": cls.tok, "GH_TOKEN": cls.tok, "NPM_TOKEN": "npm_" + cls.tok[4:],
            "SSH_AUTH_SOCK": "/private/tmp/com.apple.launchd.x/Listeners",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": "osxkeychain",
            "GIT_CONFIG_PARAMETERS": "'credential.helper'='osxkeychain'",
            "GIT_CONFIG_SYSTEM": "/etc/gitconfig",
        }
        loop = _fakes.make_loop(cls.runner)
        cls.jail = loop.jail
        w =_fakes.FakeWorld(sandbox=True, platform="darwin")
        with mock.patch.dict(os.environ, planted), w.patched(cls.runner):
            try:
                loop.ask("executor", 7, ISSUE, "")
            except Exception as e:
                cls.err = e
        cls.world = w
        cls.argv, cls.env, cls.cwd = w.claude[-1] if w.claude else ([], {}, None)
        cls.settings = _fakes.settings_from_cmd(cls.argv, cls.cwd) if w.claude else {}

    def setUp(self):
        self.assertTrue(self.world.claude, "役が起こされていない（偽の世界で砂場はある）")

    def no_var(self, k, why):
        self.assertFalse(k in self.env, f"役の環境に {k} が残る（{why}）")

    def test_AC1a_control_gh_token_removed(self):
        self.no_var("GH_TOKEN", "gh のトークン")

    def test_AC1a_homebrew_github_token_removed(self):
        self.no_var("HOMEBREW_GITHUB_API_TOKEN", "Mac でよく置かれる GitHub のトークン")

    def test_AC1a_other_github_token_names_removed(self):
        left = [k for k in ("GH_PAT", "GITHUB_PAT", "GITHUB_PERSONAL_ACCESS_TOKEN") if k in self.env]
        self.assertFalse(left, f"役の環境に GitHub のトークンが別の名前で残る：{left}")

    def test_AC1a_no_value_shaped_like_token_in_env(self):
        hits = [k for k, v in self.env.items() if self.tok in str(v)]
        self.assertFalse(hits, f"役の環境の中に、手元のトークンの値が残る：{hits}")

    def test_AC1a_inherited_git_config_count_cannot_add_credential_helper(self):
        n = int(self.env.get("GIT_CONFIG_COUNT", "0") or 0)
        keys = [self.env.get(f"GIT_CONFIG_KEY_{i}", "") for i in range(n)]
        self.assertFalse("credential.helper" in keys, "手元の GIT_CONFIG_COUNT（credential.helper）が役の環境にそのまま渡る")

    def test_AC1a_inherited_git_config_parameters_removed(self):
        self.no_var("GIT_CONFIG_PARAMETERS", "git -c の値。credential.helper を足せる")

    def test_AC1a_git_config_system_not_pointing_outside(self):
        v = self.env.get("GIT_CONFIG_SYSTEM")
        self.assertTrue(v is None or v == os.devnull or self.env.get("GIT_CONFIG_NOSYSTEM") == "1",
                        f"GIT_CONFIG_SYSTEM が手元の設定を指す：{v}")

    def test_AC1a_ssh_auth_sock_removed(self):
        self.no_var("SSH_AUTH_SOCK", "ssh-agent のソケット")

    def test_AC1a_gh_config_dir_and_xdg_inside_role_dir(self):
        for k in ("GH_CONFIG_DIR", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL"):
            v = self.env.get(k, "")
            self.assertTrue(v and str(v).startswith(str(self.jail)) and "role-" in str(v),
                            f"{k} が役ごとの一時フォルダを指していない：{v}")

    def test_AC1b_no_network_hosts(self):
        net = (self.settings.get("sandbox") or {}).get("network") or {}
        self.assertEqual(net.get("allowedDomains"), [], f"砂場がつながってよい相手を持つ：{net}")

    def test_AC1b_no_unix_sockets(self):
        net = (self.settings.get("sandbox") or {}).get("network") or {}
        self.assertEqual(net.get("allowUnixSockets"), [], f"unix ソケットが許されている：{net}")
        self.assertIs(net.get("allowAllUnixSockets"), False, f"どの unix ソケットも許されている：{net}")

    def test_AC1b_no_proxy_or_weaker_sandbox(self):
        sb = self.settings.get("sandbox") or {}
        net = sb.get("network") or {}
        bad = {k: v for k, v in net.items() if k in ("httpProxyPort", "socksProxyPort", "allowManagedDomainsOnly", "tlsTerminate") and v}
        bad.update({k: sb[k] for k in ("enableWeakerNestedSandbox", "enableWeakerNetworkIsolation", "allowAppleEvents") if sb.get(k)})
        self.assertFalse(bad, f"砂場のつながりの囲いを弱める設定がある：{bad}")

    def test_AC1b_sandbox_still_blocks_writes_to_git_dir(self):
        # 砂場が作業フォルダの中を全部書けると、.git/config（fsmonitor・filter・gpg.program）を書ける
        fs = (self.settings.get("sandbox") or {}).get("filesystem") or {}
        deny = fs.get("denyWrite") or []
        self.assertTrue(any(".git" in d for d in deny),
                        f"砂場の設定が、役のコマンドから .git/ への書き込みを止めていない（filesystem.denyWrite：{deny}）")

    def test_AC1b_sandbox_denies_reading_gh_login(self):
        # 砂場の中でも ~/.config/gh を読めると、トークンを手に入れられる（#27 のコメントで確かめ済み）
        fs = (self.settings.get("sandbox") or {}).get("filesystem") or {}
        deny = fs.get("denyRead") or []
        self.assertTrue(any(".config/gh" in d or d.rstrip("/").endswith("/gh") for d in deny),
                        f"砂場の設定が ~/.config/gh を読ませないようにしていない（filesystem.denyRead：{deny}）")


if __name__ == "__main__":
    unittest.main()
