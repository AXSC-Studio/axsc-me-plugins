"""BML Gate のテスト。実行：python3 -m unittest discover -s plugins/axsc-me-bml-gate/tests"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
import bml_gate as g  # noqa: E402

FAKE_ROOT, FAKE_SLUG = Path("/work/example-app"), "example-org/example-app"
g.configure(FAKE_ROOT, FAKE_SLUG)

TOP_SID = "top-session"
VISION_SID = "vision-session"
OTHER_SID = "other-session"


def make_list(**kw):
    bml = json.loads((PLUGIN / "templates/current.example.json").read_text(encoding="utf-8"))
    bml["top_sessions"] = [TOP_SID]
    bml["vision"]["editor_sessions"] = [VISION_SID]
    bml["vision"]["orders"] = []
    bml.update(kw)
    return bml


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.bml = make_list()

    def test_no_line(self):
        self.assertFalse(g.judge("ただの本文", self.bml)["ok"])

    def test_listed_id(self):
        self.assertTrue(g.judge("BML: B-APP\n本文", self.bml)["ok"])

    def test_unknown_id(self):
        r = g.judge("BML: CORP-ENGLISH", self.bml)
        self.assertFalse(r["ok"])
        self.assertIn("リストにありません", r["reason"])

    def test_one_unknown_among_known(self):
        self.assertFalse(g.judge("BML: B-SITE\nBML: XYZ", self.bml)["ok"])

    def test_fullwidth_colon_and_backticks(self):
        self.assertTrue(g.judge("- BML：`M-CALL`", self.bml)["ok"])

    def test_emergency_needs_reason(self):
        self.assertFalse(g.judge("BML: 緊急", self.bml)["ok"])
        r = g.judge("BML: 緊急 本番の画面が表示されない", self.bml)
        self.assertTrue(r["ok"])
        self.assertTrue(r["emergency"])

    def test_protected_files_need_top(self):
        self.assertFalse(g.judge("BML: R-GATE", self.bml, ["docs/bml/current.json"])["ok"])
        self.assertFalse(g.judge("BML: B-SITE", self.bml, ["scripts/bml/bml_gate.py"])["ok"])
        self.assertFalse(g.judge("BML: B-SITE", self.bml, [".github/workflows/bml-gate.yml"])["ok"])
        self.assertFalse(g.judge("BML: B-SITE", self.bml, [".github/workflows/other.yml"])["ok"])
        self.assertTrue(g.judge("BML: TOP", self.bml, ["docs/bml/current.json"])["ok"])

    def test_top_only_for_top_session(self):
        self.assertFalse(g.judge("BML: TOP", self.bml, session_id=OTHER_SID)["ok"])
        self.assertTrue(g.judge("BML: TOP", self.bml, session_id=TOP_SID)["ok"])
        # CI ではチャットを見分けられないので通す
        self.assertTrue(g.judge("BML: TOP", self.bml)["ok"])

    def test_issue_exempt_vision(self):
        self.assertTrue(g.judge_issue("", 1, self.bml)["ok"])
        self.assertFalse(g.judge_issue("", 300, self.bml)["ok"])


class VisionTest(unittest.TestCase):
    def test_other_session_refused(self):
        bml = make_list()
        bml["vision"]["orders"] = [{"id": "V-001", "status": "open"}]
        self.assertFalse(g.judge_vision(bml, OTHER_SID)["ok"])
        self.assertFalse(g.judge_vision(bml, TOP_SID)["ok"])
        self.assertFalse(g.judge_vision(bml, None)["ok"])

    def test_editor_needs_open_order(self):
        bml = make_list()
        self.assertFalse(g.judge_vision(bml, VISION_SID)["ok"])
        bml["vision"]["orders"] = [{"id": "V-001", "status": "done"}]
        self.assertFalse(g.judge_vision(bml, VISION_SID)["ok"])
        bml["vision"]["orders"].append({"id": "V-002", "status": "open"})
        self.assertTrue(g.judge_vision(bml, VISION_SID)["ok"])


class HookTest(unittest.TestCase):
    """フックの判定。cwd は見本のリポジトリとみなす。"""

    def setUp(self):
        self.bml = make_list()
        p1 = mock.patch.object(g, "_is_this_repo", return_value=True)
        p2 = mock.patch.object(g, "load_current", return_value=self.bml)
        p3 = mock.patch.object(g, "find_repos", return_value=[(FAKE_ROOT, FAKE_SLUG)])
        p1.start(); p2.start(); p3.start()
        self.addCleanup(mock.patch.stopall)

    def check(self, cmd, sid=OTHER_SID):
        return g.check_command(cmd, "/tmp", sid, self.bml)

    def test_issue_create(self):
        self.assertFalse(self.check('gh issue create --title t --body "本文だけ"')["ok"])
        self.assertTrue(self.check('gh issue create --title t --body "BML: B-APP"')["ok"])
        self.assertFalse(self.check('gh pr create -t t -b "BML: CORP-ENGLISH"')["ok"])

    def test_heredoc_body(self):
        cmd = 'gh pr create --title t --body "$(cat <<\'EOF\'\nBML: B-APP\n本文\nEOF\n)"'
        self.assertTrue(self.check(cmd)["ok"])

    def test_body_file(self):
        f = Path(self.id().replace(".", "_") + ".md")
        tmp = Path("/tmp") / f
        tmp.write_text("BML: M-CALL\n", encoding="utf-8")
        self.addCleanup(tmp.unlink)
        self.assertTrue(self.check(f"gh issue create -t t -F {tmp}")["ok"])
        self.assertFalse(self.check("gh issue create -t t -F -")["ok"])

    def test_compound_command(self):
        cmd = 'git push -u origin x && gh pr create -t t -b "なし"'
        self.assertFalse(self.check(cmd)["ok"])

    def test_top_from_other_chat(self):
        self.assertFalse(self.check('gh pr create -t t -b "BML: TOP"')["ok"])
        self.assertTrue(self.check('gh pr create -t t -b "BML: TOP"', TOP_SID)["ok"])

    def test_other_repo_ignored(self):
        self.assertTrue(self.check('gh issue create -R other-org/other -t t -b x')["ok"])
        self.assertTrue(self.check('gh issue comment 1 --repo other-org/template -b x')["ok"])
        # 名前の似た別リポジトリや、別リポジトリの Vision #1 は、この Gate では見ない
        self.assertTrue(self.check('gh issue create -R other-org/example-app-two -t t -b x')["ok"])
        self.assertTrue(self.check('gh issue edit 1 -R other-org/example-app-two -b x')["ok"])

    def test_other_repo_cwd_but_targets_repo(self):
        with mock.patch.object(g, "_is_this_repo", return_value=False):
            self.assertFalse(self.check('gh issue create -R example-org/example-app -t t -b x')["ok"])
            self.assertTrue(self.check('gh issue create -t t -b x')["ok"])

    def test_vision_edit_blocked(self):
        for cmd in ("gh issue edit 1 --body-file v.md",
                    "gh issue edit #1 --title x",
                    "gh issue close 1",
                    "gh issue edit https://github.com/example-org/example-app/issues/1 -b x",
                    "gh api repos/example-org/example-app/issues/1 -X PATCH -f body=x",
                    "gh api -X PATCH /repos/example-org/example-app/issues/1 --input b.json",
                    "gh api repos/example-org/example-app/issues/1 -f body=x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])
                self.assertFalse(self.check(cmd, TOP_SID)["ok"])

    def test_vision_edit_with_order(self):
        self.bml["vision"]["orders"] = [{"id": "V-001", "status": "open"}]
        self.assertTrue(self.check("gh issue edit 1 --body-file v.md", VISION_SID)["ok"])
        self.assertFalse(self.check("gh issue edit 1 --body-file v.md", OTHER_SID)["ok"])

    def test_vision_read_allowed(self):
        self.assertTrue(self.check("gh issue view 1")["ok"])
        self.assertTrue(self.check("gh api repos/example-org/example-app/issues/1")["ok"])
        self.assertTrue(self.check("gh api repos/example-org/example-app/issues/1/comments")["ok"])
        self.assertTrue(self.check("gh issue edit 12 --add-label x")["ok"])

    def test_pr_merge(self):
        with mock.patch.object(g, "_pr_from_gh", return_value=(999, "本文", [])):
            self.assertFalse(self.check("gh pr merge 999 --squash")["ok"])
        with mock.patch.object(g, "_pr_from_gh", return_value=(999, "BML: B-SITE", ["src/x.ts"])):
            self.assertTrue(self.check("gh pr merge 999 --squash")["ok"])
        with mock.patch.object(g, "_pr_from_gh", return_value=(999, "BML: B-SITE", ["docs/bml/current.json"])):
            self.assertFalse(self.check("gh pr merge 999")["ok"])
        with mock.patch.object(g, "_pr_from_gh", return_value=(999, "BML: TOP", [".github/workflows/x.yml"])):
            self.assertFalse(self.check("gh pr merge 999")["ok"])
        with mock.patch.object(g, "_pr_from_gh", return_value=(999, "BML: TOP", ["docs/bml/current.json"])):
            self.assertFalse(self.check("gh pr merge 19", OTHER_SID)["ok"])
            self.assertTrue(self.check("gh pr merge 19", TOP_SID)["ok"])
        self.assertFalse(self.check("gh pr merge --squash")["ok"])

    def test_non_gh_ignored(self):
        self.assertTrue(self.check("git status && ls")["ok"])
        self.assertTrue(self.check("echo 'gh issue create' > note.txt")["ok"])

    def test_run_hook_exit_codes(self):
        ev = {"tool_name": "Bash", "cwd": "/tmp", "session_id": OTHER_SID,
              "tool_input": {"command": 'gh issue create -t t -b "x"'}}
        self.assertEqual(g.run_hook(json.dumps(ev)), 2)
        ev["tool_input"]["command"] = 'gh issue create -t t -b "BML: B-SITE"'
        self.assertEqual(g.run_hook(json.dumps(ev)), 0)
        self.assertEqual(g.run_hook(json.dumps({"tool_name": "Edit"})), 0)


class BypassTest(HookTest):
    """実際の検査で見つかった抜け道と、止めすぎ。"""

    def test_api_create_and_merge(self):
        for cmd in ("gh api -X POST repos/example-org/example-app/issues -f title=x -f body=no",
                    "gh api repos/example-org/example-app/issues -f title=x",
                    "gh api /repos/example-org/example-app/pulls -f title=x -f head=b -f base=main",
                    "gh api -X PUT repos/example-org/example-app/pulls/207/merge",
                    "gh api -XPOST repos/{owner}/{repo}/issues -f title=x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])
        self.assertTrue(self.check("gh api repos/example-org/example-app/issues")["ok"])
        self.assertTrue(self.check("gh api repos/example-org/example-app/issues/12/comments -f body=x")["ok"])

    def test_graphql(self):
        for cmd in ("gh api graphql -f query='mutation{updateIssue(input:{id:\"I_1\",body:\"x\"}){issue{id}}}'",
                    "gh api graphql -f query='mutation{createIssue(input:{}){issue{id}}}'",
                    "gh api graphql -F query=@m.graphql"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])
        self.assertTrue(self.check("gh api graphql -f query='query{viewer{login}}'")["ok"])

    def test_vision_api_forms(self):
        for cmd in ("gh api -X PATCH repos/{owner}/{repo}/issues/1 -f body=x",
                    "gh api -X PATCH repos/:owner/:repo/issues/1 -f body=x",
                    "gh api -X PATCH repos/example-org/example-app/issues/1?x=1 -f body=x",
                    "gh api -X PATCH https://api.github.com/repos/example-org/example-app/issues/1 -f body=x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])

    def test_vision_flag_order(self):
        for cmd in ("gh issue edit --body x 1", "gh issue edit -b x 1", "gh issue edit --add-label x 1",
                    "gh issue edit 2 1 --body x", "gh issue edit -R example-org/example-app 1 -b x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])

    def test_cd_from_outside(self):
        with mock.patch.object(g, "_is_this_repo", side_effect=lambda c: "example-app" in c):
            self.assertFalse(g.check_command("cd /work/example-app && gh pr create -t x -b no",
                                             "/work", OTHER_SID, self.bml)["ok"])
            self.assertTrue(g.check_command("cd /work/other && gh issue create -t x -b no",
                                            "/work/example-app", OTHER_SID, self.bml)["ok"])
            self.assertTrue(g.check_command("gh issue create -t x -b no", "/tmp", OTHER_SID, self.bml)["ok"])

    def test_outside_cwd_but_names_repo(self):
        with mock.patch.object(g, "_is_this_repo", return_value=False):
            self.assertFalse(self.check("gh api -X PATCH repos/example-org/example-app/issues/1 -f body=x")["ok"])
            self.assertFalse(self.check("gh issue edit https://github.com/example-org/example-app/issues/1 -b x")["ok"])
            self.assertFalse(self.check("gh issue create --repo https://github.com/example-org/example-app.git -t x -b no")["ok"])
            self.assertTrue(self.check("gh issue create -R other-org/other -t x -b no")["ok"])

    def test_wrappers(self):
        for cmd in ('bash -c "gh pr create -t x -b no"', "sh -c 'gh issue create -t x -b no'",
                    "eval gh pr create -t x -b no", "echo 1 | xargs gh pr create -t x -b",
                    "(gh pr create -t x -b no)", "{ gh pr create -t x -b no; }",
                    "if true; then gh pr create -t x -b no; fi", "for i in 1; do gh pr create -t x -b no; done",
                    "$(which gh) pr create -t x -b no", "G=gh; $G issue create -t x -b no",
                    "git status\ngh pr create -t t -b none", "echo hi\ngh issue edit 1 --body x",
                    "gh issue new -t x -b no", "gh pr new -t x -b no"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.check(cmd)["ok"])

    def test_listed_numbers_pass(self):
        self.assertTrue(g.judge_issue("- [ ] チェック", 21, self.bml)["ok"])
        self.assertFalse(g.judge_issue("- [ ] チェック", 99, self.bml)["ok"])
        self.assertTrue(g.judge_pr("本文だけ", 19, self.bml)["ok"])
        self.assertFalse(g.judge_pr("本文だけ", 999, self.bml)["ok"])
        with mock.patch.object(g, "_pr_from_gh", return_value=(17, "本文だけ", ["src/x.ts"])):
            self.assertTrue(self.check("gh pr merge 17")["ok"])

    def test_merge_flag_order(self):
        with mock.patch.object(g, "_pr_from_gh", return_value=(19, "", [])) as m:
            self.assertTrue(self.check("gh pr merge -R example-org/example-app --squash 19")["ok"])
            self.assertEqual(m.call_args[0][0], "19")
            self.assertTrue(self.check("gh pr merge --subject fix 19")["ok"])
            self.assertEqual(m.call_args[0][0], "19")

    def test_body_forms(self):
        tmp = Path("/tmp/bml_gate_test_body.md")
        tmp.write_text("BML: B-SITE\n", encoding="utf-8")
        self.addCleanup(tmp.unlink)
        self.assertTrue(self.check("gh pr create -t t --body-file - <<'EOF'\nBML: B-SITE\nEOF")["ok"])
        self.assertTrue(self.check(f'gh pr create -t t --body "$(cat {tmp})"')["ok"])
        self.assertTrue(self.check("cd /tmp && gh pr create -t t -F bml_gate_test_body.md")["ok"])
        self.assertTrue(self.check('gh pr create -t t --body="BML: B-SITE"')["ok"])
        self.assertTrue(self.check("cat > /tmp/b.md <<'EOF'\nI don't use it\nEOF\ngh pr create -t t -b \"BML: B-SITE\"")["ok"])

    def test_unparsable_elsewhere_ignored(self):
        with mock.patch.object(g, "_is_this_repo", return_value=False):
            self.assertTrue(self.check("echo \"gh is 'odd")["ok"])

    def test_refetch_on_unknown(self):
        newer = make_list()
        newer["items"].append({"id": "NEW-1", "kind": "作る", "title": "x", "issues": [], "prs": []})
        with mock.patch.object(g, "load_current", return_value=newer):
            self.assertTrue(self.check('gh issue create -t t -b "BML: NEW-1"')["ok"])


class PluginTest(unittest.TestCase):
    """プラグイン版で増えた所。"""

    def test_slug_from_url(self):
        for url in ("https://github.com/a-org/-name.git", "git@github.com:a-org/-name.git", "https://github.com/a-org/-name"):
            self.assertEqual(g.slug_from_url(url), "a-org/-name")
        self.assertEqual(g.slug_from_url("/local/path"), "")

    def test_repo_without_list_is_ignored(self):
        ev = {"tool_name": "Bash", "cwd": "/tmp", "session_id": "x",
              "tool_input": {"command": 'gh issue create -t t -b "x"'}}
        with mock.patch.object(g, "find_repos", return_value=[]):
            self.assertEqual(g.run_hook(json.dumps(ev)), 0)

    def test_validate(self):
        bml = make_list()
        self.assertEqual(g.validate_list(bml), [])
        bml["require_money_or_evidence"] = True
        self.assertTrue(g.validate_list(bml))
        self.assertTrue(g.validate_list({"items": []}))

    def test_top_chat_name_comes_from_list(self):
        r = g.judge("BML: TOP", make_list(owner="Head office"), session_id=OTHER_SID)
        self.assertIn("Head office", r["reason"])


if __name__ == "__main__":
    unittest.main()
