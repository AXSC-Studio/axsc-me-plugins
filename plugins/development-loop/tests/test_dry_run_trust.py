"""Issue #60：ドライランも、本物の夜と同じ信用の確かめ（#19）を走らせ、本物の夜が取らない Issue を外す
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

ランナーは main() から、何も付けずに（ドライラン）起こす。偽物の GitHub（test_safe_defaults.py の FakeWorld）が、
Issue ごとに「だれが立てたか・だれが loop:ready を付けたか・そのあと本文が変わったか」（GraphQL）と、
その人の書き込み権（権限の API）を答え分ける。

Issue の場面：
  41：書き込み権のある owner が立て、owner が付けた。そのあと変わっていない → 取る
  42：書き込み権の無い stranger が立てた → 外す（書き込み権）
  43：owner が付けたあとに本文が変わった → 外す（ラベルのあとに変わった）
  44：GitHub の答えが欠けている → 外す（分からない）
  45：stranger が loop:ready を付けた → 外す（書き込み権）
  46：書き込み権を確かめられない（権限の API が 500）→ 外す（分からない）
  47：41 と同じく取る（取る順番が 41 → 47 になることの確かめ）
"""
import importlib.util
import json
import re
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SD = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location(
    "test_safe_defaults_for_dry_run_trust", HERE / "test_safe_defaults.py"))
spec.loader.exec_module(SD)

LABEL_AT = "2026-11-02T00:00:00Z"
SCENES = {
    41: {"author": "owner", "labeler": "owner", "edited": None},
    42: {"author": "stranger", "labeler": "owner", "edited": None},
    43: {"author": "owner", "labeler": "owner", "edited": "2026-11-03T00:00:00Z"},
    44: "missing",
    45: {"author": "owner", "labeler": "stranger", "edited": None},
    46: {"author": "flaky", "labeler": "owner", "edited": None},
    47: {"author": "owner", "labeler": "owner", "edited": None},
}
TAKEN = [41, 47]
EXCLUDED = {42: "書き込み権", 43: "変わ", 44: "分から", 45: "書き込み権", 46: "分から"}


def scene_world(w):
    """FakeWorld の gh の答えを、Issue ごと・人ごとに答え分けるようにする。"""
    orig = w._gh

    def gh(args):
        a = args[1:]
        if a[:2] == ["api", "graphql"]:
            n = int(next(x.split("=", 1)[1] for x in a if x.startswith("number=")))
            sc = SCENES.get(n)
            if sc == "missing":
                return w._ok(json.dumps({"data": {"repository": {"issue": None}}}))
            return w._ok(json.dumps({"data": {"repository": {"issue": {
                "author": {"login": sc["author"]}, "createdAt": "2026-11-01T00:00:00Z", "lastEditedAt": sc["edited"],
                "timelineItems": {"nodes": [{"__typename": "LabeledEvent", "createdAt": LABEL_AT,
                                             "actor": {"login": sc["labeler"]}, "label": {"name": "loop:ready"}}]}}}}}))
        if a[:1] == ["api"] and "/collaborators/" in " ".join(a):
            who = " ".join(a).split("/collaborators/")[1].split("/")[0]
            if who == "owner":
                return w._ok(json.dumps({"permission": "admin", "role_name": "admin"}))
            if who == "flaky":
                return types.SimpleNamespace(returncode=1, stdout="", stderr="HTTP 500: Internal Server Error")
            return types.SimpleNamespace(returncode=1, stdout="", stderr="HTTP 404: Not Found (not a collaborator)")
        return orig(args)
    w._gh = gh
    return w


class DryRunTrust(SD.Base):
    def run_dry(self, *flags):
        self.config()
        w = scene_world(self.world([SD.ready_issue(n) for n in SCENES]))
        code, out = self.main(*flags)
        self.assertRealStart(out)
        return w, code, out

    @staticmethod
    def order_lines(out):
        return [ln for ln in out.splitlines() if "順番" in ln or re.search(r"次は\s*#", ln)]

    def test_AC1_dry_run_runs_the_trust_check(self):
        w, code, out = self.run_dry()
        asked = {int(next(x.split("=", 1)[1] for x in c if x.startswith("number="))) for c in w.cmds("gh", "api", "graphql")}
        self.assertTrue(set(TAKEN) | set(EXCLUDED) <= asked or set(EXCLUDED) <= asked,
                        f"ドライランが信用の確かめ（GraphQL）を走らせていない：{sorted(asked)}")

    def test_AC1_dry_run_order_shows_only_issues_the_night_would_take(self):
        w, code, out = self.run_dry()
        self.assertEqual(code, 0, out[-600:])
        lines = self.order_lines(out)
        self.assertTrue(lines, f"取る順番の行が無い：{out[-600:]}")
        joined = "\n".join(lines)
        self.assertIn("#41", joined)
        self.assertIn("#47", joined)
        for n in EXCLUDED:
            with self.subTest(issue=n):
                self.assertNotRegex(joined, rf"#{n}(?!\d)", f"本物の夜が取らない #{n} を、取る順番に見せた：\n{joined}")
        order = [ln for ln in lines if "順番" in ln]
        if order:
            self.assertLess(order[0].index("#41"), order[0].index("#47"), order[0])

    def test_AC2_each_excluded_issue_has_one_line_with_number_and_reason(self):
        w, code, out = self.run_dry()
        for n, word in EXCLUDED.items():
            with self.subTest(issue=n):
                hits = [ln for ln in out.splitlines() if re.search(rf"#{n}(?!\d)", ln) and ln not in self.order_lines(out)]
                self.assertEqual(len(hits), 1, f"#{n} を外した理由の行が1つでない：{hits}\n{out[-800:]}")
                self.assertIn(word, hits[0], f"#{n} の理由に「{word}」が無い：{hits[0]}")

    def test_AC3_dry_run_changes_nothing_and_wakes_no_model(self):
        for flags in ((), ("--dry-run",)):
            with self.subTest(flags=flags):
                self.setUp()
                w, code, out = self.run_dry(*flags)
                self.assertEqual(w.claude_calls(), [])
                self.assertEqual(w.side_effects(), [], "ドライランが GitHub を変えた（人の待ちのラベル・コメントなど）")
                for n in EXCLUDED:
                    self.assertEqual(w.issues[n]["labels"], {"loop:ready"}, f"#{n} のラベルを変えた")

    def test_AC3_only_reads_github(self):
        """信用の確かめで使う GitHub は、読むだけ（GraphQL の query と権限の API の GET）。"""
        w, code, out = self.run_dry()
        for c in w.cmds("gh", "api"):
            j = " ".join(c)
            with self.subTest(cmd=j[:80]):
                self.assertNotRegex(j, r"(-X|--method)\s*(POST|PUT|PATCH|DELETE)|\bmutation\b", f"書き込みの API を呼んだ：{j[:200]}")

    def test_all_trusted_issues_are_shown_as_before(self):
        """どれも信用できれば、今までどおり全部を順番に見せる（この道が本当に通ることの確かめ）。"""
        self.config()
        w = self.world([SD.ready_issue(n) for n in (41, 47)])
        code, out = self.main()
        joined = "\n".join(self.order_lines(out))
        self.assertIn("#41", joined)
        self.assertIn("#47", joined)


if __name__ == "__main__":
    unittest.main()
