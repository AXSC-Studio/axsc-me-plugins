"""spec 001（chat-role-guard：役割ごとに道具を止める柵）のテスト。標準ライブラリの unittest だけ。

走らせ方：python3 -m unittest discover -s plugins/axsc-me-bml-loop/tests -p "test_*.py" -v

hook は本物と同じく標準入力で呼ぶ（python3 -I hooks/chat_role_guard.py）。
スイッチ（~/.claude/chat-role-guard.json）は環境変数 CHAT_ROLE_GUARD_CONFIG で一時ファイルに向ける。
決まり（hooks/chat_role_rules/）は、ふつうは本物を使う。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
GUARD = PLUGIN / "hooks" / "chat_role_guard.py"
BML_GUARD = PLUGIN / "hooks" / "guard.py"
HOME = os.path.expanduser("~")

TOP = "↻【Top】BML#1┊axla-inc-marketing"
MIDDLE = "├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins"
MEMBER = "[✓]【Member】spec:001-guard-chat-roles┊axsc-me-plugins"
ROLES = {"Top": TOP, "Middle": MIDDLE, "Member": MEMBER}


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(os.path.realpath(self.tmp.name))
        # 本物の git のリポジトリ（git ルートの判定・いまのブランチの判定に使う）
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        git("init", "-q", cwd=self.repo)
        git("symbolic-ref", "HEAD", "refs/heads/main", cwd=self.repo)
        (self.repo / "src").mkdir()
        self.scratch = self.dir / "scratch"
        self.scratch.mkdir()

    # ---- 呼び出し ----
    def transcript(self, titles, name="t.jsonl", pad=0):
        p = self.dir / name
        with open(p, "w", encoding="utf-8") as f:
            for t in ([titles] if isinstance(titles, str) else titles or []):
                f.write(json.dumps({"type": "custom-title", "customTitle": t, "sessionId": "s1"}, ensure_ascii=False) + "\n")
            for i in range(pad):
                f.write(json.dumps({"type": "assistant", "message": {"content": "x" * 900}, "i": i}) + "\n")
        return p

    def switch(self, mode="block", **kw):
        p = self.dir / "chat-role-guard.json"
        p.write_text(json.dumps({"mode": mode, "sessions": {}, "top_sessions": [], "special": {}, **kw}), encoding="utf-8")
        return p

    def run_guard(self, role, tool, args=None, mode="block", cwd=None, switch_kw=None, raw=None,
                  event_extra=None, config_path="auto", title=None, rules=None, pad=0):
        title = title if title is not None else ROLES.get(role, role)
        event = {"session_id": "s1", "transcript_path": str(self.transcript(title, pad=pad)),
                 "tool_name": tool, "tool_input": args or {}, "cwd": str(cwd or self.repo),
                 "scratchpad_dir": str(self.scratch), "hook_event_name": "PreToolUse", **(event_extra or {})}
        cfg = self.switch(mode, **(switch_kw or {})) if config_path == "auto" else config_path
        env = {**os.environ, "CHAT_ROLE_GUARD_CONFIG": str(cfg)}
        if rules:
            env["CHAT_ROLE_GUARD_RULES"] = str(rules)
        return subprocess.run([sys.executable, "-I", str(GUARD)], text=True, capture_output=True, env=env,
                              input=raw if raw is not None else json.dumps(event, ensure_ascii=False), timeout=30)

    def code(self, *a, **k):
        return self.run_guard(*a, **k).returncode

    def assertBlocked(self, role, tool, args=None, msg="", **k):
        r = self.run_guard(role, tool, args, **k)
        self.assertEqual(r.returncode, 2, f"{role} {tool} {args} は止まるはず：{msg} {r.stdout} {r.stderr}")
        return r

    def assertPassed(self, role, tool, args=None, msg="", **k):
        r = self.run_guard(role, tool, args, **k)
        self.assertEqual(r.returncode, 0, f"{role} {tool} {args} は通るはず：{msg} {r.stderr}")
        return r

    def matrix(self, tool, args, allowed, **k):
        """allowed：通る役の集まり。それ以外は止まる。"""
        for role in ("Top", "Middle", "Member"):
            (self.assertPassed if role in allowed else self.assertBlocked)(role, tool, args, **k)


class Skeleton(Base):
    """Function 1：スイッチ・段階・フェイルオープン"""

    def test_off_when_no_switch_file(self):
        r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, config_path=self.dir / "nothing.json")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_off_when_broken_or_bad_mode(self):
        bad = self.dir / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        for cfg in (bad,):
            r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, config_path=cfg)
            self.assertEqual((r.returncode, r.stdout), (0, ""))
        for mode in ("blok", "", None, 3, "BLOCK "):
            r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, mode=mode)
            self.assertEqual((r.returncode, r.stdout), (0, ""), mode)

    def test_off_mode_is_silent(self):
        r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, mode="off")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_block_exits_2_with_reason(self):
        r = self.assertBlocked("Member", "mcp__ccd_session__start_session", {})
        self.assertIn("【Member】", r.stderr)
        self.assertIn("chat-role-guard", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_warn_does_not_stop_and_never_decides_permission(self):
        r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, mode="warn")
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PreToolUse")
        self.assertIn("additionalContext", out)
        self.assertNotIn("permissionDecision", out)

    def test_broken_input_passes(self):
        for raw in ("not json", "[]", "null", ""):
            r = self.run_guard("Member", "x", raw=raw)
            self.assertEqual(r.returncode, 0, raw)

    def test_unreadable_transcript_passes_as_member(self):
        # 読めない会話記録＝役割が決まらない＝Member（Member に許されない物は止まり、許される物は通る）
        e = {"session_id": "s1", "transcript_path": str(self.dir / "none.jsonl"), "tool_name": "mcp__ccd_session__start_session",
             "tool_input": {}, "cwd": str(self.repo)}
        r = self.run_guard("Member", "x", raw=json.dumps(e))
        self.assertEqual(r.returncode, 2)

    def test_broken_rules_directory_passes(self):
        r = self.run_guard("Member", "mcp__ccd_session__start_session", {}, rules=self.dir / "no-such-dir")
        self.assertEqual(r.returncode, 0)

    def test_rule_level_warn_survives_block_mode(self):
        r = self.run_guard("Member", "Write", {"file_path": "/tmp/elsewhere/a.py"})
        self.assertEqual(r.returncode, 0)
        self.assertIn("additionalContext", r.stdout)


class RoleDecision(Base):
    """Function 2：役割の判定"""
    START = "mcp__ccd_session__start_session"

    def role_blocks(self, title):
        """start_session が止まる＝Member。通る＝Top か Middle。Write で Top と Middle を分ける。"""
        member = self.code(None, self.START, {}, title=title) == 2
        if member:
            return "Member"
        write = self.code(None, "Write", {"file_path": str(self.repo / "src/a.py")}, title=title) == 2
        return "Top" if self.code(None, "Agent", {}, title=title) == 2 else ("Middle" if write else "?")

    def test_real_names(self):
        self.assertEqual(self.role_blocks(MIDDLE), "Middle")
        self.assertEqual(self.role_blocks(TOP), "Top")
        self.assertEqual(self.role_blocks(MEMBER), "Member")
        for t, role in (("[✓]【Middle】x", "Middle"), ("[✓] 【Top】x", "Top"), ("├ ↻【Middle】BML#1-Build┊a", "Middle"),
                        ("├ ⚒【Middle】x", "Middle"), ("【Top】20261204_x", "Top"), ("└ ↻ ⚒︎ 【Middle】x", "Middle")):
            self.assertEqual(self.role_blocks(t), role, t)

    def test_untagged_is_member(self):
        for t in ("名前なし", "Middle ware refactor", "foo 【Top】 bar", "【Top 】x", "BML#1 【Middle】", "", "├ ↻ BML#1-Build┊x"):
            self.assertEqual(self.role_blocks(t), "Member", t)

    def test_no_title_row_is_member(self):
        self.assertEqual(self.code(None, self.START, {}, title=[]), 2)

    def test_latest_custom_title_wins(self):
        self.assertEqual(self.role_blocks([MEMBER, TOP, MIDDLE]), "Middle")
        self.assertEqual(self.role_blocks([TOP, MEMBER]), "Member")

    def test_fixed_session_wins(self):
        self.assertEqual(self.code(None, "Agent", {}, title="名前なし", switch_kw={"sessions": {"s1": "Top"}}), 2)
        self.assertEqual(self.code(None, self.START, {}, title=MIDDLE, switch_kw={"sessions": {"s1": "Member"}}), 2)
        # 不正な固定指定は無視して会話記録で決める
        self.assertEqual(self.code(None, self.START, {}, title=MIDDLE, switch_kw={"sessions": {"s1": "King"}}), 0)

    def test_last_title_far_from_tail_and_big_transcript(self):
        # 末尾から読んでも、最後の custom-title が遠く（数 MB 前）にあっても見つかる。10 秒に収まる
        p = self.dir / "big.jsonl"
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "custom-title", "customTitle": MIDDLE}, ensure_ascii=False) + "\n")
            for i in range(4000):
                f.write(json.dumps({"type": "assistant", "text": "y" * 1000}) + "\n")
        e = {"session_id": "s1", "transcript_path": str(p), "tool_name": "mcp__ccd_session__start_session",
             "tool_input": {}, "cwd": str(self.repo)}
        t0 = time.time()
        r = self.run_guard(None, "x", raw=json.dumps(e), title="x")
        self.assertEqual(r.returncode, 0, "Middle と読めて通るはず（4MB を超える記録で、先頭の題名を見つける）")
        self.assertLess(time.time() - t0, 10)

    def test_subagent_event_uses_parent_role(self):
        # 実機の採取：サブエージェントのイベントの transcript_path は親の会話記録。agent_id が付く
        self.assertEqual(self.code("Middle", "Write", {"file_path": str(self.repo / "src/a.py")},
                                   event_extra={"agent_id": "a1", "agent_type": "general-purpose"}), 2)
        self.assertEqual(self.code("Member", "Write", {"file_path": str(self.repo / "src/a.py")},
                                   event_extra={"agent_id": "a1"}), 0)

    def test_subagent_transcript_path_falls_back_to_parent_file(self):
        parent = self.transcript(MIDDLE, name="sess1.jsonl")
        sub = self.dir / "sess1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a1.jsonl").write_text("{}\n", encoding="utf-8")
        e = {"session_id": "sess1", "transcript_path": str(sub / "agent-a1.jsonl"), "tool_name": "Write",
             "tool_input": {"file_path": str(self.repo / "src/a.py")}, "cwd": str(self.repo), "agent_id": "a1"}
        self.assertEqual(self.run_guard(None, "x", raw=json.dumps(e), title="x").returncode, 2)
        self.assertTrue(parent.exists())


class FileEdits(Base):
    """Function 3：ファイル編集を場所で止める（権限の表 2）"""

    def edit(self, rel, tools=("Write",)):
        return self.repo / rel

    def test_table2_every_cell(self):
        cases = {
            "src/app.py": {"Member"},
            "tests/test_a.py": {"Member"},
            "specs/001.md": {"Middle"},
            "docs/readme.md": {"Middle"},
            "plugins/x/docs/a.md": {"Middle"},
            ".github/workflows/ci.yml": {"Middle"},
            ".claude/settings.json": {"Middle"},
            "plugins/x/.claude/skills/a.md": {"Middle"},
            "docs/bml/ledger.md": {"Top", "Middle", "Member"},
            "a/b/docs/bml/ledger.md": {"Top", "Middle", "Member"},
        }
        for rel, allowed in cases.items():
            for tool in ("Write", "Edit", "MultiEdit"):
                with self.subTest(rel=rel, tool=tool):
                    self.matrix(tool, {"file_path": str(self.repo / rel)}, allowed)
        self.matrix("NotebookEdit", {"notebook_path": str(self.repo / "src/n.ipynb")}, {"Member"})

    def test_relative_path_uses_cwd(self):
        self.assertBlocked("Top", "Write", {"file_path": "src/a.py"})
        self.assertPassed("Member", "Write", {"file_path": "src/a.py"})
        self.assertBlocked("Member", "Write", {"file_path": "specs/a.md"})

    def test_git_root_from_subdirectory_cwd(self):
        self.assertBlocked("Member", "Write", {"file_path": "../specs/a.md"}, cwd=self.repo / "src")
        self.assertPassed("Middle", "Write", {"file_path": "../specs/a.md"}, cwd=self.repo / "src")

    def test_worktree_root_is_its_own_root(self):
        wt = self.repo / ".claude" / "worktrees" / "w1"
        (wt / "src").mkdir(parents=True)
        (wt / ".git").write_text("gitdir: /nowhere\n", encoding="utf-8")   # worktree は .git がファイル
        self.assertPassed("Member", "Write", {"file_path": str(wt / "src/a.py")}, cwd=wt)
        self.assertBlocked("Member", "Write", {"file_path": str(wt / "specs/a.md")}, cwd=wt)

    def test_special_only_for_dedicated_middle(self):
        vi = {"file_path": str(self.repo / "docs/vision-install.md")}
        ds = {"file_path": str(self.repo / "web/design-system/tokens.css")}
        for args in (vi, ds):
            self.assertBlocked("Middle", "Write", args)
            self.assertBlocked("Top", "Write", args)
            self.assertBlocked("Member", "Write", args)
        self.assertPassed("Middle", "Write", vi, switch_kw={"special": {"vision_install": ["s1"]}})
        self.assertBlocked("Middle", "Write", ds, switch_kw={"special": {"vision_install": ["s1"]}})
        self.assertPassed("Middle", "Write", ds, switch_kw={"special": {"design_system": ["s1"]}})
        self.assertBlocked("Member", "Write", vi, switch_kw={"special": {"vision_install": ["s1"]}})
        self.assertBlocked("Top", "Write", ds, switch_kw={"special": {"design_system": ["s1"]}})

    def test_everyone_may_write_memory_plans_scratch_notes(self):
        for p in (f"{HOME}/.claude/projects/-x/memory/a.md", f"{HOME}/.claude/plans/p.md",
                  str(self.scratch / "a.py"),
                  f"{HOME}/Library/Application Support/Claude/side-session-notes/local_1/n.md"):
            self.matrix("Write", {"file_path": p}, {"Top", "Middle", "Member"})

    def test_claude_home_settings_blocked_for_everyone(self):
        for p in (f"{HOME}/.claude/settings.json", f"{HOME}/.claude/chat-role-guard.json",
                  f"{HOME}/.claude/CLAUDE.md", f"{HOME}/.claude/hooks/x.sh",
                  f"{HOME}/.claude/projects/-x/memory/../../../CLAUDE.md",
                  f"{HOME}/.claude/projects/-x/notes.md",
                  f"{HOME}/.claude/plans/../settings.json"):
            self.matrix("Write", {"file_path": p}, set())

    def test_dotdot_cannot_escape_the_allowed_places(self):
        self.assertBlocked("Middle", "Write", {"file_path": str(self.scratch / ".." / "repo" / "src" / "a.py")})
        self.assertBlocked("Middle", "Write", {"file_path": "/Users/peaske/Development/x/.claude/projects/a/memory/b.md"})

    def test_symlink_into_protected_place_is_followed(self):
        link = self.repo / "src" / "link"
        os.symlink(self.repo / "specs", link)
        (self.repo / "specs").mkdir()
        self.assertBlocked("Member", "Write", {"file_path": str(link / "a.md")})

    def test_member_outside_git_root_is_only_warned_even_in_block(self):
        r = self.assertPassed("Member", "Write", {"file_path": str(self.dir / "other" / "a.py")})
        self.assertIn("additionalContext", r.stdout)
        self.assertNotIn("permissionDecision", r.stdout)
        self.assertBlocked("Middle", "Write", {"file_path": str(self.dir / "other" / "a.py")})
        self.assertBlocked("Top", "Write", {"file_path": str(self.dir / "other" / "a.py")})

    def test_no_path_passes(self):
        self.assertPassed("Top", "Write", {})


class OutsideWrites(Base):
    """Function 4a・4b：外への書き込み"""
    OUT = {"Member"}

    def test_external_tools(self):
        for t in ("mcp__abc__slack_send_message", "mcp__abc__create_file", "mcp__abc__manage_landing_page",
                  "mcp__abc__send_message", "mcp__abc__freee_api_post", "mcp__abc__freee_api_bulk_write",
                  "mcp__abc__freee_file_upload", "mcp__abc__reply_comment", "mcp__abc__reply-to-comment",
                  "mcp__abc__comment-on-design", "mcp__abc__move_item_to_folder", "mcp__abc__label_message",
                  "mcp__abc__slack_add_reaction", "mcp__abc__trash_file", "mcp__abc__update_file",
                  "mcp__abc__share_file", "mcp__abc__copy_file", "mcp__abc__manage_crm_objects",
                  "mcp__abc__create_draft", "mcp__abc__slack_schedule_message", "mcp__abc__forward"):
            with self.subTest(t=t):
                self.matrix(t, {}, self.OUT)

    def test_read_tools_pass_for_everyone(self):
        for t in ("mcp__abc__search_files", "mcp__abc__get_event", "mcp__abc__slack_read_channel",
                  "mcp__abc__freee_api_get", "mcp__abc__freee_api_bulk_get", "mcp__abc__get_social_post_analytics",
                  "mcp__abc__read_social_posts", "mcp__abc__list_events", "mcp__abc__query_crm_data",
                  "mcp__abc__download_file_content", "mcp__abc__render_asset", "mcp__abc__crm_property_history",
                  "mcp__abc__slack_search_public", "mcp__abc__tool_guidance", "mcp__visualize__show_widget",
                  "mcp__visualize__read_me", "mcp__ccd_turn__update_plan", "mcp__ccd_turn__wrap_up"):
            with self.subTest(t=t):
                self.matrix(t, {}, {"Top", "Middle", "Member"})

    def test_visible_tools_pass_for_everyone(self):
        for t in ("mcp__claude-artifacts__publish_files", "mcp__claude-artifacts__publish_version",
                  "mcp__claude-artifacts__edit_version",
                  "mcp__claude-artifacts__upload_asset", "mcp__claude-artifacts__db_write",
                  "mcp__visualize__show_widget"):
            with self.subTest(t=t):
                self.matrix(t, {"slug": "abc"}, {"Top", "Middle", "Member"})

    def test_new_artifact_only_by_top(self):
        a = "mcp__claude-artifacts__"
        self.matrix(a + "create_from_type", {"title": "x"}, {"Top"})
        self.matrix(a + "publish_version", {"content": "<html>"}, {"Top"})
        self.matrix(a + "publish_files", {"files": []}, {"Top"})
        for tool in ("publish_version", "publish_files"):
            self.matrix(a + tool, {"slug": "abc"}, {"Top", "Middle", "Member"})
        for tool in ("edit_version", "db_write", "upload_asset", "read_artifact"):
            self.matrix(a + tool, {"slug": "abc"}, {"Top", "Middle", "Member"})
        r = self.assertBlocked("Middle", a + "create_from_type", {})
        self.assertIn("Top", r.stderr)
        self.assertIn("slug", r.stderr)

    def test_google_drive_upload_and_trash_blocked_for_top_real_case(self):
        drive = "mcp__368037fe-4886-4a24-adff-a792fea92cf2__"
        for t in ("create_file", "trash_file", "update_file", "share_file", "copy_file"):
            self.assertBlocked("Top", drive + t, {})
            self.assertPassed("Member", drive + t, {})
        self.assertPassed("Top", drive + "read_file_content", {})

    def test_terminal_and_computer_use(self):
        for t in ("mcp__terminal__run_in_terminal", "mcp__computer-use__app_type", "mcp__computer-use__app_click",
                  "mcp__computer-use__app_key", "mcp__computer-use__write_clipboard"):
            with self.subTest(t=t):
                self.matrix(t, {}, self.OUT)
        for t in ("mcp__terminal__read_terminal", "mcp__computer-use__app_screenshot", "mcp__computer-use__list_apps"):
            self.matrix(t, {}, {"Top", "Middle", "Member"})

    def test_browser(self):
        comp = "mcp__Claude_Browser__computer"
        self.matrix(comp, {"action": "screenshot"}, {"Top", "Middle", "Member"})
        self.matrix(comp, {"action": "type", "text": "x"}, self.OUT)
        self.matrix(comp, {"action": "key", "text": "Return"}, self.OUT)
        self.matrix("mcp__Claude_Browser__form_input", {"ref": "r", "value": "x"}, self.OUT)
        self.matrix("mcp__Claude_Browser__navigate", {"url": "https://x"}, {"Top", "Middle", "Member"})
        ok = {"actions": [{"name": "navigate", "input": {}}, {"name": "computer", "input": {"action": "screenshot"}}]}
        bad = {"actions": [{"name": "navigate", "input": {}}, {"name": "form_input", "input": {}}]}
        bad2 = {"actions": [{"name": "computer", "input": {"action": "type"}}]}
        self.matrix("mcp__Claude_Browser__browser_batch", ok, {"Top", "Middle", "Member"})
        self.matrix("mcp__Claude_Browser__browser_batch", bad, self.OUT)
        self.matrix("mcp__Claude_Browser__browser_batch", bad2, self.OUT)

    def test_ccd_and_unknown_do_not_count_as_outside_writes(self):
        for t in ("mcp__ccd_turn__update_plan", "mcp__ccd_settings__get_settings", "mcp__ccd_session__list_start_targets"):
            self.matrix(t, {}, {"Top", "Middle", "Member"})
        self.assertPassed("Top", "Read", {})
        self.assertPassed("Top", "mcp__unknown__thing", {})


class ChatOps(Base):
    """Function 5a・5b：チャットを動かす・メッセージ"""
    MOVE = ("mcp__ccd_session__start_session", "mcp__ccd_session__hand_off_to_session",
            "mcp__ccd_session_mgmt__stop_session", "mcp__ccd_session_mgmt__archive_session",
            "mcp__ccd_session_mgmt__delete_session", "mcp__ccd_session_mgmt__clear_session",
            "mcp__ccd_session_mgmt__set_session_permission_mode", "mcp__ccd_session_mgmt__set_session_model",
            "mcp__ccd_session_mgmt__set_session_effort")

    def test_moving_other_chats(self):
        for t in self.MOVE:
            with self.subTest(t=t):
                self.matrix(t, {"session_id": "local_abc"}, {"Top", "Middle"})

    def test_own_settings_with_self_are_ok(self):
        for t in ("mcp__ccd_session_mgmt__set_session_model", "mcp__ccd_session_mgmt__set_session_effort"):
            self.assertPassed("Member", t, {"session_id": "self"})
            self.assertBlocked("Member", t, {"session_id": "local_x"})

    def test_own_tools_for_everyone(self):
        for t in ("mcp__ccd_turn__update_plan", "mcp__ccd_turn__wrap_up", "mcp__ccd_session__mark_chapter",
                  "mcp__ccd_pr__get_status", "mcp__ccd_pr__bind_pr", "mcp__ccd_view__show_pane",
                  "mcp__ccd_session_mgmt__list_sessions", "mcp__ccd_session_mgmt__get_session",
                  "mcp__ccd_session__dismiss_task", "mcp__ccd_sidebar__list_groups"):
            self.matrix(t, {}, {"Top", "Middle", "Member"})

    def test_agents_and_workflows_blocked_only_for_top(self):
        for t in ("Agent", "Task", "Workflow"):
            self.matrix(t, {"prompt": "x"}, {"Middle", "Member"})
        r = self.assertBlocked("Top", "Agent", {})
        self.assertIn("Middle", r.stderr)
        self.assertIn("Member", r.stderr)

    def test_send_message_member_to_top_blocked(self):
        sm = "SendMessage"
        self.assertPassed("Member", sm, {"to": "【Middle】BML#1-Build┊axsc-me-plugins", "message": "m"})
        self.assertPassed("Member", sm, {"to": "├ ⚒︎【Middle】BML#1-Build┊x", "message": "m"})
        self.assertPassed("Member", sm, {"to": "local_039e4595-fe20-4df8-988d-de1cc3fce9b1", "message": "m"})
        self.assertPassed("Member", sm, {"to": "main", "message": "m"})
        self.assertBlocked("Member", sm, {"to": "↻【Top】BML#1┊axla-inc-marketing", "message": "m"})
        self.assertBlocked("Member", sm, {"to": "【Top】x [3fa9c1]", "message": "m"})
        self.assertBlocked("Member", sm, {"to": "local_top1", "message": "m"}, switch_kw={"top_sessions": ["local_top1"]})
        self.assertBlocked("Member", sm, {"to": "uuid-top", "message": "m"}, switch_kw={"top_sessions": ["uuid-top"]})
        self.assertPassed("Member", sm, {"to": "local_other", "message": "m"}, switch_kw={"top_sessions": ["local_top1"]})
        for role in ("Top", "Middle"):
            self.assertPassed(role, sm, {"to": "【Top】x", "message": "m"})

    def test_ccd_send_message_same_rule(self):
        t = "mcp__ccd_session_mgmt__send_message"
        self.assertBlocked("Member", t, {"session_id": "local_top1", "message": "m"}, switch_kw={"top_sessions": ["local_top1"]})
        self.assertPassed("Member", t, {"session_id": "parent", "message": "m"})
        self.assertPassed("Member", t, {"session_id": "local_mid", "message": "m"}, switch_kw={"top_sessions": ["local_top1"]})
        self.assertPassed("Middle", t, {"session_id": "local_top1", "message": "m"}, switch_kw={"top_sessions": ["local_top1"]})

    def test_send_message_unknown_destination_passes(self):
        self.assertPassed("Member", "SendMessage", {})
        self.assertPassed("Member", "SendMessage", {"to": 5})


class Titles(Base):
    """Function 7a：チャット名のタグ"""
    T = "mcp__ccd_session_mgmt__set_session_title"

    def test_own_name_same_role_ok(self):
        self.assertPassed("Member", self.T, {"session_id": "self", "title": "[✓]【Member】spec:001┊x"})
        self.assertPassed("Middle", self.T, {"session_id": "self", "title": "[✓]├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins"})
        self.assertPassed("Middle", self.T, {"session_id": "self", "title": "【Middle】BML#1-Build┊x"})
        self.assertPassed("Top", self.T, {"session_id": "self", "title": "[✓]【Top】BML#1┊x"})

    def test_own_role_change_or_removal_only_by_top(self):
        self.assertBlocked("Member", self.T, {"session_id": "self", "title": "【Top】x"})
        self.assertBlocked("Member", self.T, {"session_id": "self", "title": "【Middle】x"})
        self.assertBlocked("Middle", self.T, {"session_id": "self", "title": "【Top】x"})
        self.assertBlocked("Middle", self.T, {"session_id": "self", "title": "【Member】x"})
        self.assertBlocked("Middle", self.T, {"session_id": "self", "title": "名前だけ"})
        self.assertPassed("Top", self.T, {"session_id": "self", "title": "【Member】x"})
        self.assertPassed("Top", self.T, {"session_id": "self", "title": "名前だけ"})

    def test_other_and_new_chats_cannot_get_a_higher_tag(self):
        self.assertBlocked("Member", self.T, {"session_id": "local_x", "title": "【Middle】x"})
        self.assertPassed("Member", self.T, {"session_id": "local_x", "title": "【Member】x"})
        self.assertPassed("Middle", self.T, {"session_id": "local_x", "title": "【Member】x"})
        self.assertPassed("Middle", self.T, {"session_id": "local_x", "title": "├ ↻【Middle】x"})
        self.assertBlocked("Middle", self.T, {"session_id": "local_x", "title": "↻【Top】x"})
        self.assertPassed("Top", self.T, {"session_id": "local_x", "title": "↻【Top】x"})

    def test_start_session_and_hand_off_titles(self):
        for t in ("mcp__ccd_session__start_session", "mcp__ccd_session__hand_off_to_session"):
            self.assertBlocked("Middle", t, {"title": "【Top】x"})
            self.assertPassed("Middle", t, {"title": "【Member】x"})
            self.assertPassed("Middle", t, {"title": "x"})
            self.assertPassed("Top", t, {"title": "【Top】x"})
            self.assertBlocked("Member", t, {"title": "【Member】x"}, msg="Member は動かせない")


class Schedule(Base):
    """Function 7b：定期タスク"""

    def test_schedule_tools_top_only(self):
        for t in ("CronCreate", "CronDelete", "RemoteTrigger", "ScheduleWakeup",
                  "mcp__scheduled-tasks__create_scheduled_task", "mcp__scheduled-tasks__update_scheduled_task",
                  "mcp__scheduled-tasks__delete_scheduled_task", "mcp__scheduled-tasks__run_scheduled_task"):
            with self.subTest(t=t):
                self.matrix(t, {}, {"Top"})

    def test_reads_pass_for_everyone(self):
        for t in ("mcp__scheduled-tasks__list_scheduled_tasks", "mcp__scheduled-tasks__list_task_runs", "CronList"):
            self.matrix(t, {}, {"Top", "Middle", "Member"})


class BashRules(Base):
    """Function 6a・6b：main への反映（Bash）と、Top の Bash"""
    MAINLINE = (
        "git push origin main", "git push origin HEAD:main", "git push origin feature:main", "git push origin +main",
        "git push origin HEAD:refs/heads/main", "git push -f origin main", "git push --force origin main",
        "git push --force-with-lease origin main", "git push --all", "git push --mirror origin", "git push origin --all",
        "git -C {repo} push origin main", "cd {repo} && git push origin main", "git push origin :main",
        "git push -u origin main", "git push origin master", "GIT_TERMINAL_PROMPT=0 git push origin main",
        "git status && git push origin main", "echo ok; git push origin main", "bash -c 'git push origin main'",
        "sh -c \"git push origin main\"", "gh pr merge 12", "gh pr merge --auto --squash 12", "gh -R a/b pr merge 3",
        "gh api repos/a/b/pulls/12/merge -X PUT", "gh api repos/a/b/merges -f base=main",
        "vercel --prod", "netlify deploy --prod", "firebase deploy", "wrangler deploy", "flyctl deploy", "heroku releases",
        "supabase db push", "npx vercel", "npm publish", "pnpm publish", "gh release create v1", "gh release delete v1",
        "sudo git push origin main", "env FOO=1 git push origin main",
    )
    FEATURE = (
        "git push origin feature", "git push -u origin feature/x", "git push origin HEAD:feature", "git push origin feature:feature2",
        "git status", "git log --oneline", "git diff", "ls -la", "python3 -m unittest", "npm test", "gh pr view 12",
        "gh pr create --title x", "gh issue list", "gh release list", "gh release view v1", "gh api repos/a/b/pulls/12",
        "git push --tags", "git commit -m 'merge main'", "echo git push origin main", "grep -r 'git push origin main' .",
        "cat deploy.md", "git branch -a",
    )

    def test_mainline_blocked_for_middle_and_member_allowed_for_top(self):
        for c in self.MAINLINE:
            cmd = c.format(repo=self.repo)
            with self.subTest(cmd=cmd):
                self.assertBlocked("Middle", "Bash", {"command": cmd}, cwd=self.dir)
                self.assertBlocked("Member", "Bash", {"command": cmd}, cwd=self.dir)
                # Top は main への反映だけ通す。ほかのコマンドが混ざっていれば止める（読むだけの git status も）
                mixed = cmd.startswith(("git status", "echo "))
                (self.assertBlocked if mixed else self.assertPassed)("Top", "Bash", {"command": cmd}, cwd=self.dir)

    def test_not_mainline_passes_for_member_and_middle_but_not_top(self):
        for cmd in self.FEATURE:
            with self.subTest(cmd=cmd):
                self.assertPassed("Middle", "Bash", {"command": cmd}, cwd=self.repo)
                self.assertPassed("Member", "Bash", {"command": cmd}, cwd=self.repo)
                self.assertBlocked("Top", "Bash", {"command": cmd}, cwd=self.repo)

    def test_current_branch_main(self):
        # いまのブランチが main の `git push`・`git merge`・`git push origin HEAD`
        for cmd in ("git push", "git push origin", "git push origin HEAD", "git merge feature", "git merge --no-ff x"):
            with self.subTest(cmd=cmd):
                self.assertBlocked("Member", "Bash", {"command": cmd}, cwd=self.repo)
                self.assertPassed("Top", "Bash", {"command": cmd}, cwd=self.repo)
        git("symbolic-ref", "HEAD", "refs/heads/feat/x", cwd=self.repo)
        for cmd in ("git push", "git push origin", "git push origin HEAD", "git merge main", "git -C . push"):
            with self.subTest(cmd=cmd, branch="feat/x"):
                self.assertPassed("Member", "Bash", {"command": cmd}, cwd=self.repo)
        # -C や cd で別のリポジトリを見る
        other = self.dir / "other"
        other.mkdir()
        git("init", "-q", cwd=other)
        git("symbolic-ref", "HEAD", "refs/heads/main", cwd=other)
        self.assertBlocked("Member", "Bash", {"command": f"git -C {other} push"}, cwd=self.repo)
        self.assertBlocked("Member", "Bash", {"command": f"cd {other} && git push"}, cwd=self.repo)

    def test_cannot_tell_current_branch_passes(self):
        # git で調べられない（リポジトリではない）→ 通す
        plain = self.dir / "plain"
        plain.mkdir()
        self.assertPassed("Member", "Bash", {"command": "git push"}, cwd=plain)
        self.assertPassed("Member", "Bash", {"command": "git push origin HEAD"}, cwd=plain)
        # ただし main を名指しした push は、調べなくても止まる
        self.assertBlocked("Member", "Bash", {"command": "git push origin main"}, cwd=plain)

    def test_top_blocked_real_case(self):
        r = self.assertBlocked("Top", "Bash", {"command": "python3 make_image.py --out hero.png"})
        self.assertIn("Middle", r.stderr)
        self.assertIn("Member", r.stderr)
        for c in ("cd repo && python3 x.py", "echo hi > a.txt", "git status", "ls",
                  "git push origin feature && git push origin main"):
            self.assertBlocked("Top", "Bash", {"command": c})

    def test_top_cd_then_mainline_passes(self):
        self.assertPassed("Top", "Bash", {"command": f"cd {self.repo} && git push origin main"})

    def test_bad_bash_input_passes(self):
        self.assertPassed("Member", "Bash", {})
        self.assertPassed("Member", "Bash", {"command": 5})
        self.assertPassed("Member", "Bash", {"command": "echo 'unterminated"}, msg="パースできなくても、main の push でなければ通す")

    def test_unparseable_main_push_still_blocked(self):
        self.assertBlocked("Member", "Bash", {"command": "git push origin main 'unterminated"})


class Integration(Base):
    """Function 8：hooks.json と、bml-loop の hook との AND"""

    def test_hooks_json_has_second_entry(self):
        data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        entries = data["hooks"]["PreToolUse"]
        self.assertGreaterEqual(len(entries), 2)
        old = [e for e in entries if "guard.py" in json.dumps(e) and "chat_role_guard" not in json.dumps(e)]
        new = [e for e in entries if "chat_role_guard.py" in json.dumps(e)]
        self.assertEqual(len(old), 1)
        self.assertEqual(len(new), 1)
        self.assertEqual(old[0]["matcher"], "Bash|Read|Write|Edit|MultiEdit|NotebookEdit")
        m = new[0]["matcher"].split("|")
        for name in ("Bash", "Write", "Edit", "MultiEdit", "NotebookEdit", "Agent", "Task", "Workflow", "SendMessage",
                     "CronCreate", "CronDelete", "RemoteTrigger", "ScheduleWakeup", "mcp__.*"):
            self.assertIn(name, m)
        cmd = new[0]["hooks"][0]
        self.assertEqual(cmd["command"], 'python3 -I "${CLAUDE_PLUGIN_ROOT}/hooks/chat_role_guard.py"')
        self.assertLessEqual(cmd.get("timeout", 10), 10)

    def run_bml(self, event, loop_role=None):
        env = {k: v for k, v in os.environ.items() if k not in ("LOOP_ROLE", "LOOP_ALLOW")}
        if loop_role:
            env["LOOP_ROLE"] = loop_role
        return subprocess.run([sys.executable, "-I", str(BML_GUARD)], input=json.dumps(event), text=True,
                              capture_output=True, env=env, cwd=str(self.repo))

    def and_of(self, role, event, loop_role=None):
        title = ROLES.get(role, role)
        ev = {**event, "session_id": "s1", "transcript_path": str(self.transcript(title)), "cwd": str(self.repo),
              "scratchpad_dir": str(self.scratch)}
        a = self.run_bml(ev, loop_role)
        b = subprocess.run([sys.executable, "-I", str(GUARD)], input=json.dumps(ev), text=True, capture_output=True,
                           env={**os.environ, "CHAT_ROLE_GUARD_CONFIG": str(self.switch("block"))})
        return a.returncode, b.returncode

    def test_either_blocking_blocks(self):
        # LOOP_ROLE なしの対話：bml-loop の hook は何もしない。この柵が決める
        ev = {"tool_name": "Write", "tool_input": {"file_path": str(self.repo / "src/a.py")}}
        self.assertEqual(self.and_of("Middle", ev), (0, 2))
        self.assertEqual(self.and_of("Member", ev), (0, 0))
        # LOOP_ROLE ありのランナーの役（チャット名なし＝Member）：どちらが止めても止まる
        ev2 = {"tool_name": "Write", "tool_input": {"file_path": str(self.repo / "specs/a.md")}}
        a, b = self.and_of("名前なし", ev2, loop_role="executor")
        self.assertEqual((a, b), (2, 2))
        ev3 = {"tool_name": "Bash", "tool_input": {"command": "git push origin feature"}}
        a, b = self.and_of("名前なし", ev3, loop_role="executor")
        self.assertEqual((a, b), (2, 0), "bml-loop の hook は push を止め、この柵は feature の push を通す")
        ev4 = {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
        a, b = self.and_of("名前なし", ev4, loop_role="executor")
        self.assertEqual((a, b), (2, 2))
        a, b = self.and_of("名前なし", {"tool_name": "Write", "tool_input": {"file_path": str(self.repo / "src/ok.py")}},
                           loop_role="executor")
        self.assertEqual(b, 0)

    def test_docs_bml_is_never_a_dead_end(self):
        ev = {"tool_name": "Write", "tool_input": {"file_path": str(self.repo / "docs/bml/ledger.md")}}
        for role in ("Top", "Middle", "Member"):
            self.assertEqual(self.and_of(role, ev)[1], 0, role)


class RulesFiles(unittest.TestCase):
    """決まりのデータファイル：規則ごとに分かれ、どれも読めること（Issue を並行して進めても衝突しない）"""

    def test_rule_files_exist_and_parse(self):
        d = PLUGIN / "hooks" / "chat_role_rules"
        for name in ("places.json", "outside_writes.json", "chat_ops.json", "bash.json", "titles.json"):
            data = json.loads((d / name).read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, name)

    def test_shipped_config_is_not_written_by_the_plugin(self):
        src = GUARD.read_text(encoding="utf-8")
        self.assertNotRegex(src, r"open\([^)]*['\"][wax]\+?b?['\"]", "プラグインは ~/.claude に書かない")


if __name__ == "__main__":
    unittest.main()
