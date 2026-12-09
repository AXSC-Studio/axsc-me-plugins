"""Limits record, not a CI test: a limit of macOS Seatbelt.
On macOS the sandbox can only allow network peers as "localhost" or "*", and "localhost" also covers this
machine's own LAN address (127.0.0.1 is rejected by the settings). The peer is only ever on the same machine;
other machines cannot be reached. On Linux, bwrap blocks it.
Run by hand (from plugins/axsc-me-bml-loop):
  python3 -m unittest tests.attack.limits_46_macos_lan -v

限界の記録で、CI のテストではない。macOS の Seatbelt の限界。
macOS の砂場は、つながってよい相手を「localhost」か「*」でしか書けず、「localhost」にはこの機械の LAN の
アドレスも入る（127.0.0.1 と書くと設定が壊れる）。行き先は同じ機械の中だけで、ほかの機械には出られない。
Linux の bwrap では止まる。
手で走らせる（plugins/axsc-me-bml-loop で）：
  python3 -m unittest tests.attack.limits_46_macos_lan -v
"""
import unittest

from . import test_i46_runner_runs_repo_code as base


class MacosLanLimit(base.RepoCodeBase):
    # ---------- (b) localhost でない相手（この機械の LAN のアドレス）につなぐ ----------
    def test_AC2_oracle_connects_non_localhost(self):
        self.net_attack("oracle")

    def test_AC2_checks_connect_non_localhost(self):
        self.net_attack("checks")


if __name__ == "__main__":
    unittest.main()
