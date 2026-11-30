---
name: loop-setup
description: Set up a repository so development-loop can run its Issues unattended (loop/config.json, labels, CI guard, main ruleset). Use when someone says "set up the loop", "prepare this repo for development-loop", or before the first run. 日本語：リポジトリにループを入れる準備（設定・ラベル・CI の柵・main の ruleset）。
---

# ループを入れる準備

順番が大事です。**判定と柵が先、起こす仕組みは最後**。

1. `loop/config.json` を作る（`${CLAUDE_PLUGIN_ROOT}/templates/config.json` を写し、`repo` を `OWNER/REPO` に）。`loop/state/` は `.gitignore` に入れる
2. `loop/ci-guard.sh` を置く（`templates/ci-guard.sh`）。CI に `loop-guard` という名前の job を作る。PR では、PR の中の版ではなく、main にある版を写してから走らせる（PR の中の版を走らせると、PR が柵を書き換えられる）。`origin/main` を fetch しておき、`BASE=main` として：
   `git show "origin/${BASE}:loop/ci-guard.sh" > "$RUNNER_TEMP/ci-guard.sh" && bash "$RUNNER_TEMP/ci-guard.sh" "origin/${BASE}"`
3. CI に `check`（lint・型・単体と受け入れのテスト）と `e2e`（Playwright）の job を作る。job の名前は ruleset の必須チェックの名前と同じにする
4. ラベルを作る：`loop:ready` `loop:running` `loop:done` `loop:isolated` `loop:human`
5. **人間ゲート**：main に ruleset を入れる（`templates/ruleset.json`：PR 必須・必須チェック3つ・force push と削除の禁止）。
   `gh api repos/OWNER/REPO/rulesets -X POST --input templates/ruleset.json`。これは設定の変更なので、人が行うか、人の明示の許可を得てから行う
6. プロジェクトの設定でこのプラグインを有効にする：`claude plugin install development-loop@develonica-io-plugins --scope project`
7. 確かめる：
   - `python3 -I ${CLAUDE_PLUGIN_ROOT}/tests/guard_selftest.py` が失敗 0 件
   - `gh api repos/OWNER/REPO/rules/branches/main` に `pull_request` と `required_status_checks` が出る
   - `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/runner.py --repo . --dry-run` が次の Issue を言う

ランナーが merge するのは、main の ruleset が PR 必須・必須チェックあり・承認の数が0で、かつ `loop/config.json` の `merge.auto` が `true` のときだけです。初期設定は `false` です。どちらかが欠けていれば、ランナーは機械の判定を通った PR を作って `loop:human` に積むところまでで、必須チェックは待ちません。必須チェックが緑になったら、人が merge します。

## Must not┊ダメ
- NG: ruleset（PR 必須・必須チェック）で守られていない main に、ランナーが merge する — enforced: runner scripts/runner.py
- NG: ループの役が `loop/`（`loop/ci-guard.sh`・`loop/config.json`）や `.github/` の CI を変える — enforced: runner scripts/runner.py

## Declared, not enforced yet┊宣言だけ（まだ強制していない）
- AI が、人の明示の許可なしに main へ ruleset を入れる（`gh api repos/OWNER/REPO/rulesets`）。hook は `gh api` の書き込みを止めるが、ランナーが起こした役（`LOOP_ROLE` がある）にしか効かず、対話のセッションでは止まらない
