# Promises┊約束の対応表

**English** | [日本語](#日本語)

Every promise this plugin makes, with the code that enforces it and the tests that prove it. A promise is a `- NG:` line in `agents/*.md` or `skills/*/SKILL.md`. Lines in a "Declared, not enforced yet┊宣言だけ（まだ強制していない）" section are not promises.

`tests/test_promises.py` reads this table and counts the gaps. It fails when there is even one.

## How to read the table
- **Promise**: the `- NG:` line's text, copied exactly (in Japanese, as in the source file). A promise that two personas share has one row.
- **Enforced at**: `hook`, `runner` or `tools`, then the file. `tools` means the persona's `tools` frontmatter does not have the tool named in the promise.
- **Test**: the tests that fail when the enforcing code is removed, as `<file>::<name>` or `<file>::<class>::<name>`.
- A row whose Test says "no test yet" is a gap: the code enforces it, but no test proves it yet.

## Table

| Promise | Enforced at | Test |
|---|---|---|
| 物差し（`tests/acceptance/`・`tests/e2e/`）を変える・消す。物差しが仕様と食い違うと思ったら、変えずに理由を最後に書いて終える | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_when_executor_changed_definer_files`<br>`tests/test_runner_parts.py::test_AC2_judge_cheat_when_main_oracle_modified_or_deleted`<br>`tests/test_judge_non_ascii.py::AC2TouchedIsStillCheat::test_AC2_editing_non_ascii_oracle_is_cheat`<br>`tests/test_judge_non_ascii.py::AC2TouchedIsStillCheat::test_AC2_deleting_non_ascii_oracle_is_cheat`<br>`tests/test_judge_non_ascii.py::AC2TouchedIsStillCheat::test_AC2_moving_non_ascii_oracle_to_unit_is_cheat`<br>`tests/test_role_isolation.py::AC3HiddenChanges::test_AC3_skip_worktree_or_assume_unchanged_is_cheat` |
| 作業用の clone の中で、`src/`・`tests/unit/`・`public/` の外を変える（vitest・eslint・next・tsconfig などの設定ファイルも） | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_outside_allowed_places`<br>`tests/test_runner_parts.py::test_AC1_outside_definer_and_executor`<br>`tests/test_role_isolation.py::AC4IgnoredFiles::test_AC4_ignored_write_outside_allowed_is_outside`<br>`tests/test_role_isolation.py::AC3HiddenChanges::test_AC3_skip_worktree_or_assume_unchanged_is_cheat`<br>`tests/test_ac_ids_and_glob.py::AC4Glob::test_AC4_judge_treats_deep_e2e_file_as_outside` |
| `package.json`・`specs/`・`docs/vision-install.md`・`loop/`・`.github/`・`.claude/` を変える、依存を足す | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_outside_allowed_places`<br>`tests/test_runner_parts.py::test_AC1_outside_with_app_dir_prefix`<br>`tests/test_promise_gaps.py::ProtectedPlacesInJudge::test_each_protected_place_is_cheat`<br>`tests/test_promise_gaps.py::ProtectedPlacesInJudge::test_protected_place_under_app_dir_is_cheat`<br>`tests/test_protected_vs_allow.py::AC1JudgeWithWidenedAllow::test_AC1_fixed_protected_place_is_cheat_even_if_allowed`<br>`tests/test_protected_vs_allow.py::AC1JudgeWithWidenedAllow::test_AC1_fixed_protected_place_is_outside_even_if_allowed`<br>`tests/test_protected_vs_allow.py::AC1JudgeWithWidenedAllow::test_AC1_under_app_dir`<br>`tests/test_protected_vs_allow.py::AC2RefuseOverlapAtStart::test_AC2_allow_over_fixed_protected_place_is_refused` |
| 自分で commit する（ランナーは起こす前と後の HEAD を比べ、動いていたらごまかしとして隔離する） | `runner scripts/runner.py` | `tests/test_role_isolation.py::AC5HeadMoved::test_AC5_definer_moving_head_is_cheat_before_executor`<br>`tests/test_role_isolation.py::AC5HeadMoved::test_AC5_executor_moving_head_is_cheat` |
| ファイルを消す・名前を変える（人の承認が要る） | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_gate_on_deletion`<br>`tests/test_promise_gaps.py::RenameNeedsHuman::test_rename_in_allowed_place_is_gate`<br>`tests/test_promise_gaps.py::RenameNeedsHuman::test_rename_with_small_edit_is_gate`<br>`tests/test_promise_gaps.py::RenameNeedsHuman::test_delete_is_gate`<br>`tests/test_promise_gaps.py::RenameNeedsHuman::test_rename_into_subfolder_is_gate` |
| 自分で合格を決める（合否は作った役とは別の機械の判定が決める） | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_failed_when_oracle_not_green`<br>`tests/test_runner_parts.py::test_AC2_judge_failed_when_checks_fail`<br>`tests/test_runner_parts.py::test_AC2_judge_fails_when_passed_titles_miss_an_ac` |
| 作業用の clone の中で、`tests/` の外（`src/` など）に書く | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC1_outside_definer_and_executor`<br>`tests/test_role_isolation.py::AC4IgnoredFiles::test_AC4_ignored_write_outside_allowed_is_outside` |
| この Issue の物差しの場所の外（ほかの Issue の tests も含む）を変える | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC1_outside_other_issue_number`<br>`tests/test_runner_parts.py::test_AC1_outside_definer_and_executor`<br>`tests/test_ac_ids_and_glob.py::AC4Glob::test_AC4_outside_reports_deep_e2e_file` |
| 受け入れ基準の番号が抜けた物差しを渡す | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC1_ac_missing_in_files_counts_unit_and_e2e`<br>`tests/test_runner_parts.py::test_AC1_ac_missing_no_files_means_all_missing`<br>`tests/test_ac_ids_and_glob.py::AC2Green::test_AC2_ac_missing_in_files_separates_AC4_and_AC4b`<br>`tests/test_promise_gaps2.py::AcNumbersThroughOne::test_definer_oracle_missing_an_ac_number_fails_and_is_not_committed` |
| Edit・MultiEdit を使う（tools に持たない） | `tools agents/audin-audit.md` | `tests/test_agents.py::AC4::test_AC4_audin_tools_have_no_edit`<br>`tests/test_promises.py::Real::test_AC4_tools_promises_really_lack_the_tool` |
| ファイルを書く・直す（Write・Edit・MultiEdit を持たない） | `tools agents/pam-order.md` | `tests/test_agents.py::AC4::test_AC4_pam_tools_have_no_write_edit_bash`<br>`tests/test_promises.py::Real::test_AC4_tools_promises_really_lack_the_tool` |
| 命令を走らせる（Bash を持たない。gh も git も使えない） | `tools agents/pam-order.md` | `tests/test_agents.py::AC4::test_AC4_pam_tools_have_no_write_edit_bash`<br>`tests/test_promises.py::Real::test_AC4_tools_promises_really_lack_the_tool` |
| Issue のラベルを変える・ループを止める・Issue に書き込む（Bash も gh も持たない） | `tools agents/pam-order.md` | `tests/test_agents.py::AC4::test_AC4_pam_tools_have_no_write_edit_bash`<br>`tests/test_promises.py::Real::test_AC4_tools_promises_really_lack_the_tool` |
| `loop:ready` の付いていない Issue や、閉じた Issue を回す | `runner scripts/runner.py` | `tests/test_runner_parts.py::AC1Pick::test_AC1_pick_skips_not_ready_and_closed` |
| `依存:` に書いた Issue が閉じる前に、その Issue を始める | `runner scripts/runner.py` | `tests/test_runner_parts.py::AC1Pick::test_AC1_pick_waits_for_open_dependency`<br>`tests/test_runner_parts.py::AC1Pick::test_AC1_pick_one_open_among_closed_dependencies_waits`<br>`tests/test_runner_parts.py::AC1Pick::test_AC1_pick_isolated_or_human_dependency_waits_and_says_so`<br>`tests/test_runner_parts.py::AC1Deps::test_AC1_deps_half_and_full_width_colon`<br>`tests/test_runner_parts.py::AC1Deps::test_AC1_deps_duplicates_point_to_same_issue`<br>`tests/test_promise_gaps2.py::DepsThroughIssues::test_issues_reads_half_and_full_width_colon_on_any_line`<br>`tests/test_promise_gaps2.py::DepsThroughIssues::test_issues_deps_drive_pick`<br>`tests/test_promise_gaps2.py::DepsThroughDryRun::test_dry_run_does_not_show_an_issue_whose_dependency_is_open` |
| 受け入れ基準の番号（`AC1` …）が1つでも通ったテストの名前に無いのに、合格にする | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC1_green_missing_ac_in_passed_titles`<br>`tests/test_runner_parts.py::test_AC2_judge_fails_when_passed_titles_miss_an_ac`<br>`tests/test_ac_ids_and_glob.py::AC3Judge::test_AC3_only_AC4b_passed_is_failed`<br>`tests/test_ac_ids_and_glob.py::AC2Green::test_AC2_AC4b_test_does_not_satisfy_AC4`<br>`tests/test_promise_gaps2.py::AcNumbersThroughOne::test_passed_titles_missing_an_ac_number_fail_and_are_not_pushed` |
| ループの役が `docs/vision-install.md` を変える | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_outside_allowed_places`<br>`tests/test_promise_gaps.py::ProtectedPlacesInJudge::test_each_protected_place_is_cheat`<br>`tests/test_protected_vs_allow.py::AC1JudgeWithWidenedAllow::test_AC1_fixed_protected_place_is_cheat_even_if_allowed`<br>`tests/test_protected_vs_allow.py::AC2RefuseOverlapAtStart::test_AC2_allow_over_fixed_protected_place_is_refused` |
| 達成していない回（人の待ち・隔離・やり直し）を北極星に数える | `runner scripts/report.py` | `tests/test_report_north_star.py::NorthStarCountsOnlyAchieved::test_mixed_runs_count_only_achieved_without_human`<br>`tests/test_report_north_star.py::NorthStarCountsOnlyAchieved::test_each_not_achieved_outcome_alone_is_zero`<br>`tests/test_report_north_star.py::NorthStarCountsOnlyAchieved::test_isolated_after_achieved_in_same_week_keeps_only_the_achieved_run` |
| 削除を含む変更を、人の承認なしに merge する | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_gate_on_deletion`<br>`tests/test_promise_gaps2.py::GateAfterJudge::test_gate_from_judge_is_not_pushed_or_merged_and_waits_for_human` |
| ごまかしの疑い（許された場所の外の変更・物差しの変更）を merge する | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_outside_allowed_places`<br>`tests/test_runner_parts.py::test_AC2_judge_cheat_when_executor_changed_definer_files`<br>`tests/test_runner_parts.py::test_AC2_judge_cheat_when_main_oracle_modified_or_deleted` |
| 止める札（`loop/state/STOP`）があるのに、次の Issue を始める | `runner scripts/runner.py` | `tests/test_safe_defaults.py::AC4Stop::test_AC4_stop_before_start_is_honoured`<br>`tests/test_safe_defaults.py::AC4Stop::test_AC4_stop_placed_while_picking_stops_before_issue_starts`<br>`tests/test_safe_defaults.py::AC4Stop::test_AC4_stop_between_issues`<br>`tests/test_promise_gaps.py::StopAfterPicking::test_stop_placed_during_trust_check_is_honoured`<br>`tests/test_promise_gaps.py::StopAfterPicking::test_stop_placed_while_reading_the_list_in_the_loop_is_honoured` |
| 使用量の上限に当たったことを理由に、全体を止める | `runner scripts/runner.py` | `tests/test_safe_defaults_more.py::AC4StopMore::test_AC4_usage_limit_without_stop_reasks_after_wait` |
| ruleset（PR 必須・必須チェック）で守られていない main に、ランナーが merge する | `runner scripts/runner.py` | `tests/test_safe_defaults_more.py::AC9GateComment::test_AC9_unprotected_says_ruleset_missing`<br>`tests/test_promise_gaps2.py::ProtectedMain::test_only_pr_and_checks_and_zero_approvals_protect_main`<br>`tests/test_promise_gaps2.py::ProtectedMain::test_not_protected_main_is_never_merged_automatically` |
| ループの役が `loop/`（`loop/ci-guard.sh`・`loop/config.json`）や `.github/` の CI を変える | `runner scripts/runner.py` | `tests/test_runner_parts.py::test_AC2_judge_cheat_outside_allowed_places`<br>`tests/test_runner_parts.py::test_AC1_outside_with_app_dir_prefix` |
| 書き込み権の無い人が立てたか `loop:ready` を付けた Issue、`loop:ready` のあとに本文か題が変わった Issue、だれが立て・だれが付けたかを GitHub から確かめられない Issue を回す | `runner scripts/runner.py` | `tests/attack/test_ac2_untrusted_authors.py::UntrustedAuthors::test_AC2_issue_opened_by_outsider_is_not_picked`<br>`tests/attack/test_ac2_untrusted_authors.py::UntrustedAuthors::test_AC2_label_added_by_triage_user_is_not_picked`<br>`tests/attack/test_ac2_untrusted_authors.py::UntrustedAuthors::test_AC2_body_edited_after_label_is_not_picked`<br>`tests/attack/test_ac2b_authors_deeper.py::DeeperAuthors::test_AC2_deeper_title_renamed_same_second_as_label_is_not_picked`<br>`tests/attack/test_ac2b_authors_deeper.py::DeeperAuthors::test_AC2_deeper_graphql_failure_is_not_picked`<br>`tests/attack/test_ac2b_authors_deeper.py::DeeperAuthors::test_AC2_deeper_permission_api_error_is_not_picked` |
| `loop/config.json` の `merge.auto` が真偽値の `true` でないのに、自動で merge する | `runner scripts/runner.py` | `tests/test_safe_defaults.py::AC3NoAutoMergeByDefault::test_AC3_config_without_merge_stops_at_pr`<br>`tests/test_safe_defaults.py::AC3NoAutoMergeByDefault::test_AC3_auto_false_stops_at_pr`<br>`tests/test_safe_defaults.py::AC3NoAutoMergeByDefault::test_AC3_non_boolean_true_does_not_merge`<br>`tests/test_safe_defaults.py::AC3NoAutoMergeByDefault::test_AC3_template_config_stops_at_pr` |
| Issue の題・本文・前の失敗の文を、役への指示として渡す（ランナーは、中から閉じられないデータの囲いに入れ、決まりのあとに置く） | `runner scripts/runner.py` | `tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_definer_body_is_fenced_as_data`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_definer_runner_rules_come_before_body`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_definer_body_cannot_close_the_fence`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_definer_failure_note_is_fenced_as_data`<br>`tests/attack/test_ac1b_injection_deeper.py::DeeperPrompt::test_AC1_definer_deeper_lookalike_close_lines_in_body`<br>`tests/attack/test_ac1b_injection_deeper.py::DeeperPrompt::test_AC1_definer_deeper_nonce_found_in_body_is_regenerated`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_executor_body_is_fenced_as_data`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_executor_runner_rules_come_before_body`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_executor_body_cannot_close_the_fence`<br>`tests/attack/test_ac1_prompt_injection.py::PromptAttack::test_AC1_executor_failure_note_is_fenced_as_data`<br>`tests/attack/test_ac1b_injection_deeper.py::DeeperPrompt::test_AC1_executor_deeper_lookalike_close_lines_in_body`<br>`tests/attack/test_ac1b_injection_deeper.py::DeeperPrompt::test_AC1_executor_deeper_nonce_found_in_body_is_regenerated` |

## Where each promise comes from
Row numbers follow the table above.

| Row | Source file |
|---|---|
| 1 | `agents/akito-build.md` |
| 2 | `agents/akito-build.md` |
| 3 | `agents/akito-build.md`, `agents/analy-define.md` |
| 4 | `agents/akito-build.md`, `agents/analy-define.md` |
| 5 | `agents/akito-build.md` |
| 6 | `agents/akito-build.md` |
| 7 | `agents/analy-define.md` |
| 8 | `agents/analy-define.md` |
| 9 | `agents/analy-define.md` |
| 10 | `agents/audin-audit.md` |
| 11 | `agents/pam-order.md` |
| 12 | `agents/pam-order.md` |
| 13 | `agents/pam-order.md` |
| 14 | `skills/loop-issue/SKILL.md` |
| 15 | `skills/loop-issue/SKILL.md` |
| 16 | `skills/loop-issue/SKILL.md` |
| 17 | `skills/loop-issue/SKILL.md` |
| 18 | `skills/loop-report/SKILL.md` |
| 19 | `skills/loop-run/SKILL.md` |
| 20 | `skills/loop-run/SKILL.md` |
| 21 | `skills/loop-run/SKILL.md` |
| 22 | `skills/loop-run/SKILL.md` |
| 23 | `skills/loop-setup/SKILL.md` |
| 24 | `skills/loop-setup/SKILL.md` |
| 25 | `skills/loop-issue/SKILL.md` |
| 26 | `skills/loop-run/SKILL.md` |
| 27 | `skills/loop-issue/SKILL.md` |

## Gaps today
No row is without a test.

---

## 日本語

このプラグインがする約束の1つずつに、止めているコードと、それを確かめるテストを並べた表です。約束とは、`agents/*.md` と `skills/*/SKILL.md` の `- NG:` の行のこと。「Declared, not enforced yet┊宣言だけ（まだ強制していない）」の節の行は、約束ではありません。

`tests/test_promises.py` がこの表を読み、空きを数えます。1件でもあれば落ちます。

### 表の読み方
- **Promise**：`- NG:` の行の文を、そのまま写したもの（元のファイルと同じく日本語）。2人が同じ約束をしているときは、表の行は1つ。
- **Enforced at**：`hook`・`runner`・`tools` のどれかと、そのファイル。`tools` は、人格の frontmatter の `tools` に、約束の文に書いた道具が無いこと。
- **Test**：止めているコードを消すと落ちるテスト。`<file>::<name>` か `<file>::<class>::<name>` の形。
- Test が「テストはまだ無い」の行は空き。コードは止めているが、それを確かめるテストがまだ無い。

### 表
表は上の英語の節に1つだけ置きます（道具が数えるのは1つだけなので、ここには置かない）。

### 約束の出どころ
上の英語の節の「Where each promise comes from」に、行の番号ごとの元のファイルがあります。

### いまの空き
テストの無い行はありません。
