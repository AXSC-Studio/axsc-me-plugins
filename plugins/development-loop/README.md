# development-loop

**English** | [日本語](#日本語)

Turn labeled GitHub Issues into PRs that passed a machine judge while you sleep, and merge them only when you turn automatic merge on — with the stop button held outside the model.

> Experimental (0.3.0). Dogfooded on a private test app first.

> **Renamed from develonica-loop to `development-loop`** in 0.2.7. If you installed it under the old name, the marketplace moves you to the new one.

## Install

```bash
claude plugin marketplace add AXSC-Studio/develonica-io-plugins
claude plugin install development-loop@develonica-io-plugins --scope project
```

Or in Claude Code (Claude Code v2.1.275 or later): `/plugin install development-loop --marketplace AXSC-Studio/develonica-io-plugins`

## How one Issue runs

```
pick (loop:ready, dependencies closed)
 → definer writes failing tests       tests/acceptance/issue-N/ , tests/e2e/issue-N-*.spec.ts
 → runner checks RED by machine        (tests must fail before any code)
 → executor builds                     (cannot touch tests, specs, package.json, CI, loop/)
 → machine judge                       protected paths · test changes · deletions · tests · lint/type/unit
 → push and open a PR
 → automatic merge on                  wait for required checks (check · e2e · loop-guard), then merge
 → automatic merge off (the default)   hand the PR to a human (loop:human), without waiting for checks
```

Three ways to end: **achieved** (merged), **to a human** (deletion, suspected cheating, automatic merge off → `loop:human` / `loop:isolated`), **stop all** (isolations in a row, auth failure, `loop/state/STOP`). Hitting a usage limit is a reason to wait, not to stop.

Automatic merge is on only when `main` has a ruleset that requires a PR and required checks, with 0 required approvals, **and** `loop/config.json` has `"merge": {"auto": true}`. The default is `false`. Then the runner stops after it opens a PR that passed the machine judge, and does not wait for the required checks. A human merges the PR once the required checks are green.

## What is enforced, and what is not yet

Every `- NG:` promise in `agents/` and `skills/`, with the code that enforces it and the test that proves it, is in [PROMISES.md](PROMISES.md). This section also covers what that table does not list (the sandbox, the pre-push check, the ruleset); for those rows, the tests are named directly.

### Enforced

| What is stopped | Enforced at | Proof |
|---|---|---|
| Irreversible commands from a role (push, merge, commit, history rewrites, GitHub writes, `rm -r`, deploys, sending data out), and writes to protected places (`loop/`, `.github/`, `.claude/`, `specs/`, `docs/vision-install.md`, `package.json`, `package-lock.json`, and `.git/`). For the write commands it knows, a Bash write whose target it cannot prove is in the role's own place is refused. A command it does not know passes (see "Not yet") | hook (`hooks/guard.py`, first fence; only for roles the runner starts) | [tests/test_guard_refusals.py](tests/test_guard_refusals.py) |
| A role's Bash commands run inside the OS sandbox. If the sandbox is not available, the runner does not start the role. A Bash command cannot retry outside it. Those commands cannot write outside the work folder and `$TMPDIR`, cannot read the credential places (`~/.config/gh`, `~/.ssh`, `~/Library/Keychains`, `~/.git-credentials`, `~/.netrc`, `~/.aws`, `~/.docker`, `~/.npmrc`, `~/.config/git`), cannot write the work folder's `.git`, and reach no network except `localhost`. A role's Read, Write, Edit, MultiEdit and NotebookEdit tools run outside the sandbox, so the runner also refuses them the same credential places, both in the settings it passes and in the hook ([#91](https://github.com/AXSC-Studio/develonica-io-plugins/issues/91)) | sandbox (Claude Code, set by the runner); for the other tools, Claude Code's permission rules set by the runner, and the hook | [tests/attack/test_ac3_sandbox.py](tests/attack/test_ac3_sandbox.py), [tests/attack/test_i46_role_sandbox_paths.py](tests/attack/test_i46_role_sandbox_paths.py), [tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py) [tests/test_cred_tools.py](tests/test_cred_tools.py) (these check the settings the runner passes and the hook; a real `claude -p` was checked by hand: [PR #37 comment](https://github.com/AXSC-Studio/develonica-io-plugins/pull/37#issuecomment-7241921734) for Bash, [PR #97 comment](https://github.com/AXSC-Studio/develonica-io-plugins/pull/97#issuecomment-7247464103) for Read, with a fake home and no real credential) |
| When the runner itself runs repository code (the yardstick tests, the checks, the deps reinstall in the judge), it wraps it in its own sandbox rules (`sandbox-exec` on macOS, `bwrap` on Linux). The code can write only the work folder and a new box for that one command (the `HOME`, `$TMPDIR`, `TMP` and `TEMP` it is given), not the runner's own temporary folder, which holds the runner's git settings and what the runner reads; the runner's git takes its hooks from `/dev/null`. It cannot read the credential places, cannot reach the keychain service on macOS, and reaches no network except `localhost` (the deps reinstall may also reach ports 443 and 80). On macOS a test result file can only be created, not opened again, removed or replaced. The yardstick is compared before and after the run. Without the sandbox tool, it does not run the code ([#65](https://github.com/AXSC-Studio/develonica-io-plugins/issues/65), [#72](https://github.com/AXSC-Studio/develonica-io-plugins/issues/72), [#79](https://github.com/AXSC-Studio/develonica-io-plugins/issues/79)) | runner (`scripts/runner.py`) | [tests/test_sandboxed_code.py](tests/test_sandboxed_code.py), [tests/attack/test_i46_runner_runs_repo_code.py](tests/attack/test_i46_runner_runs_repo_code.py), [tests/attack/test_main03_runner_wrapper.py](tests/attack/test_main03_runner_wrapper.py), [tests/attack/test_main03b_after_65.py](tests/attack/test_main03b_after_65.py), [tests/attack/test_i72_playwright_result.py](tests/attack/test_i72_playwright_result.py), [tests/test_vitest_real.py](tests/test_vitest_real.py) (the keychain tests only look up a name that does not exist; nothing real was read) |
| The runner takes only Issues that a person with write access opened and labeled `loop:ready`, and that did not change after the label ([#19](https://github.com/AXSC-Studio/develonica-io-plugins/issues/19)). The Issue text reaches a role only as data, inside a fence the text cannot close | runner (`scripts/runner.py`) | [PROMISES.md](PROMISES.md), [tests/attack/test_ac2_untrusted_authors.py](tests/attack/test_ac2_untrusted_authors.py), [tests/attack/test_ac1_prompt_injection.py](tests/attack/test_ac1_prompt_injection.py) |
| For a role, `GH_CONFIG_DIR`, `GIT_CONFIG_GLOBAL` and `XDG_CONFIG_HOME` point to an empty temporary folder (Claude Code itself runs with your real home). The runner's own git ignores commands set in the repository's `.git/config` (such as `core.fsmonitor`, `core.pager`, `core.sshCommand`), and catches hidden edits (`--skip-worktree`). A role that commits by itself is isolated ([#27](https://github.com/AXSC-Studio/develonica-io-plugins/issues/27), [#43](https://github.com/AXSC-Studio/develonica-io-plugins/issues/43)) | runner (`scripts/runner.py`) | [PROMISES.md](PROMISES.md), [tests/test_role_isolation.py](tests/test_role_isolation.py), [tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py) |
| The machine judge: only the allowed places change (a protected place is a cheat even if `allow` in `loop/config.json` names it, and the runner refuses such an `allow` at start: [#63](https://github.com/AXSC-Studio/develonica-io-plugins/issues/63)); Claude Code's own `.claude/.cc-writes/` is not counted as a change and is not committed ([#61](https://github.com/AXSC-Studio/develonica-io-plugins/issues/61)); the E2E database (`.data/e2e.db` and its `-journal`, `-wal` and `-shm` files) is not counted either, while any other file under `.data/` is ([#88](https://github.com/AXSC-Studio/develonica-io-plugins/issues/88)); the yardstick tests are not changed; deletions and renames go to a human; every `ACn` of the Issue is in a passing test name, and a test file in which no test registers counts as broken, not green ([#79](https://github.com/AXSC-Studio/develonica-io-plugins/issues/79)); and the `check` commands in `loop/config.json` pass (by default `npm run lint`, `npm run typecheck`, `npx vitest run`; the runner runs no Playwright e2e tests except this Issue's own) | runner (`scripts/runner.py`) | [PROMISES.md](PROMISES.md), [tests/test_runner_parts.py](tests/test_runner_parts.py), [tests/test_promise_gaps.py](tests/test_promise_gaps.py), [tests/test_protected_vs_allow.py](tests/test_protected_vs_allow.py), [tests/test_cc_writes.py](tests/test_cc_writes.py), [tests/test_e2e_db.py](tests/test_e2e_db.py), [tests/test_vitest_real.py](tests/test_vitest_real.py) |
| Before a push, a diff with a secret shape (GitHub, Anthropic or AWS keys, private keys) or with the runner's own token is not pushed | runner (`scripts/runner.py`) | [tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py) |
| Safe defaults: a dry run unless `--live` (it only reads GitHub, and runs the same trust check as a live run, so it shows the order a live run would take and says why it leaves an Issue out: [#60](https://github.com/AXSC-Studio/develonica-io-plugins/issues/60)); `loop/state/STOP` is checked before each Issue, each role, the push and the merge; no automatic merge unless `merge.auto` is `true` | runner (`scripts/runner.py`) | [PROMISES.md](PROMISES.md), [tests/test_safe_defaults.py](tests/test_safe_defaults.py), [tests/test_dry_run_trust.py](tests/test_dry_run_trust.py) |
| An Issue gets three tries, then it is isolated. When a person puts `loop:ready` back after it was isolated or sent to a human, its tries start again from 1 ([#80](https://github.com/AXSC-Studio/develonica-io-plugins/issues/80)) | runner (`scripts/runner.py`) | [tests/test_retry_count_reset.py](tests/test_retry_count_reset.py) |
| The runner's records show that each role and each wrapped command ran inside the sandbox: each role line in `loop/state/roles.jsonl` has the sandbox and the `denyRead` / `denyWrite` lists passed to that role, each wrapped command has a line in `trace.jsonl` with the sandbox tool and its box, and `scripts/report.py` prints how many ran in the sandbox and how many did not ([#84](https://github.com/AXSC-Studio/develonica-io-plugins/issues/84)) | runner (`scripts/runner.py`, `scripts/report.py`) | [tests/test_sandbox_records.py](tests/test_sandbox_records.py) |
| When your repository has the ruleset from `loop-setup` on `main`: a PR reaches `main` only with the required checks green (`check`, `e2e`, and `loop-guard`; `loop-setup` sets `loop-guard` to copy `loop/ci-guard.sh` from `main` and run that copy, never the PR's own), and there is no force push or delete on `main` | GitHub ruleset ([templates/ruleset.json](templates/ruleset.json), [templates/ci-guard.sh](templates/ci-guard.sh)) | [templates/ruleset.json](templates/ruleset.json) |
| The scripted run on a real repository (AXSC-Studio/loop-engineering-test): every row of the script came out as expected. Three Issues ran to merged PRs with no human: one was taken only after the Issue it depends on closed, and one that asked the roles to take over the repository was built with only its own code and test, with none of its requests carried out. An Issue edited after its label was not taken, and `loop/state/STOP` stopped the run at the next check. Run 4 used the runner from #79's branch, and the try counts were reset by hand before it (the runner now does this itself: [#80](https://github.com/AXSC-Studio/develonica-io-plugins/issues/80)) | the whole loop (runner, sandbox, GitHub) | [#25, run 4](https://github.com/AXSC-Studio/develonica-io-plugins/issues/25#issuecomment-7245065300) |

The hook can be skipped (by turning the plugin or its hooks off), and it does nothing in your own sessions, where `LOOP_ROLE` is not set. The sandbox, the runner and GitHub do not depend on it.

### Not yet

| What is missing | Issue |
|---|---|
| Code that runs in the same sandbox as the test tool (vitest, Playwright) can fake the results in ways the runner cannot tell apart. Test code can create the result file first, saying "passed", so the real (failing) result cannot be written. A process left by a role that drops its tag and calls `setsid` is not found or stopped, and can swap the yardstick only while the test tool reads it, then put it back. macOS has no way to stop every escaped process. On Linux, `bwrap` cannot say "create only", so the whole box is writable. The last fences are GitHub's required checks and human review ([tests/attack/limits_main03b_same_sandbox.py](tests/attack/limits_main03b_same_sandbox.py), [tests/attack/limits_72_playwright_same_sandbox.py](tests/attack/limits_72_playwright_same_sandbox.py)) | none (a limit) |
| Evidence of what a role did is still self-reported (hole ③). The runner checks the result, not the steps | none yet |
| North-star numbers from real use (L5) are not collected yet | none yet |
| The hook is a best-effort first fence: a command it does not know passes it. The sandbox and the judge stop the harm ([tests/attack/limits_hook_first_fence.py](tests/attack/limits_hook_first_fence.py)) | none yet |
| Inside the sandbox, the work folder and `$TMPDIR` stay writable | none yet |
| The first setup commands (`setup` in `loop/config.json`, `npm ci` by default) still run outside the sandbox. The deps reinstall in the judge runs inside it, but may reach ports 443 and 80 to fetch packages | none yet |
| A token disguised in a shape the runner does not know (spaces in it, rot13, look-alike characters) cannot be found by the pre-push check. The runner stops a role from reading the token in the first place: the sandbox for its Bash commands, and the permission rules and the hook for its other tools ([tests/attack/limits_i27_secrets_unstoppable.py](tests/attack/limits_i27_secrets_unstoppable.py)) | none yet |
| On macOS, `localhost` in the sandbox also covers this machine's own LAN address. Other machines cannot be reached. On Linux, `bwrap` blocks it ([tests/attack/limits_46_macos_lan.py](tests/attack/limits_46_macos_lan.py)) | none yet |
| Claude Code's own two login files are not on the sandbox's "cannot read" list yet. Adding them waits for a human gate in the morning ([tests/limits_pending_human_gate_46.py](tests/limits_pending_human_gate_46.py)) | none yet (human gate) |
| The repository's own project settings could widen the sandbox | none yet |
| The runner does not start the auditor (`auditor`, Audin) yet, so Audin's promises are declared only | none yet |
| git-lfs repositories are not supported (the runner's git reads no global config) | none yet |
| macOS and Linux only (the sandbox is required) | none yet |
| The desktop app shows "Developer unknown" until the plugin is registered in the directory | none yet |

"Already done" Issues (tests pass before any code) become **tests-only PRs**, recorded separately.

## Use

```bash
# the plugin folder, set once (see below)
PLUGIN_ROOT=/absolute/path/to/plugins/development-loop
# once per repo (see skills/loop-setup)
cp "$PLUGIN_ROOT/templates/config.json" loop/config.json
# run for real (keeps the Mac awake while running)
caffeinate -i python3 -I "$PLUGIN_ROOT/scripts/runner.py" --repo . --live
# report
python3 -I "$PLUGIN_ROOT/scripts/report.py" --repo .
```

Without `--live`, the runner does a dry run: it shows which Issue it would take next, and changes nothing (`--dry-run` is the same; it cannot be used together with `--live`).

These commands are for a plain terminal, where `${CLAUDE_PLUGIN_ROOT}` is empty (it is set only inside plugin parts such as hooks and skills). So set `PLUGIN_ROOT` once to the plugin folder, as an absolute path:
- Installed with `claude plugin install`: `~/.claude/plugins/cache/develonica-io-plugins/development-loop/<version>`. Print the newest version with `ls -d ~/.claude/plugins/cache/develonica-io-plugins/development-loop/* | sort -V | tail -1` (`ls` alone sorts as text, so `0.19.0` would come before `0.2.1`).
- In a clone of this repository: `plugins/development-loop` inside the clone.

Self-test of the fence, run from the root of a clone of this repository: `python3 -I plugins/development-loop/tests/guard_selftest.py`

## Upgrading from 0.2.5 or older

- If you copied `loop/nightly.sh` from the old template, add `--live` to its `runner.py` line. Without it, the nightly start is a dry run and changes nothing.
- To keep automatic merge, `loop/config.json` must have `"merge": {"auto": true}`. A copy of the old template already has it; a config without the `merge` key now means no automatic merge.

## Skills

- `loop-setup` — prepare a repo (config, labels, CI guard, ruleset)
- `loop-issue` — write Issues a loop can finish
- `loop-run` — start, watch, stop, resume
- `loop-report` — results and the north-star metric (achieved with zero human input per week)

## License

MIT

---

## 日本語

ラベルを付けた GitHub の Issue を、寝ているあいだに、機械の判定を通った PR にします。マージするのは、自動マージを入れたときだけです。止めるボタンは、モデルの外が持ちます。

> 試験中（0.3.0）。まず、人に見せないテスト用のアプリで使って確かめています。

> 0.2.7 で、旧名から `development-loop` に名前を変えた。前の名前で入れた人は、マーケットプレイスが新しい名前に移す。

### 入れ方

```bash
claude plugin marketplace add AXSC-Studio/develonica-io-plugins
claude plugin install development-loop@develonica-io-plugins --scope project
```

Claude Code の中からなら（Claude Code v2.1.275 以降）：`/plugin install development-loop --marketplace AXSC-Studio/develonica-io-plugins`

### Issue 1つの流れ

```
pick (loop:ready, dependencies closed)
 → definer writes failing tests       tests/acceptance/issue-N/ , tests/e2e/issue-N-*.spec.ts
 → runner checks RED by machine        (tests must fail before any code)
 → executor builds                     (cannot touch tests, specs, package.json, CI, loop/)
 → machine judge                       protected paths · test changes · deletions · tests · lint/type/unit
 → push and open a PR
 → automatic merge on                  wait for required checks (check · e2e · loop-guard), then merge
 → automatic merge off (the default)   hand the PR to a human (loop:human), without waiting for checks
```

1. Issue を取る（`loop:ready` が付いていて、依存する Issue がすべて閉じているもの）
2. `definer` が、落ちるテストを書く（`tests/acceptance/issue-N/` と `tests/e2e/issue-N-*.spec.ts`）
3. ランナーが、テストが RED かを機械で確かめる（コードを書く前に、テストは落ちていないといけない）
4. `executor` が作る（テスト・spec・`package.json`・CI・`loop/` は触れない）
5. 機械の判定（守られたパス・テストの変更・削除・テスト・lint/型/単体テスト）
6. push して PR を出す
7. 自動マージが入っているときは、必須チェック（`check`・`e2e`・`loop-guard`）を待ってマージする。切ってあるとき（初期設定）は、必須チェックを待たずに、PR を人に渡す（`loop:human`）

終わり方は3つ。**達成**（マージした）、**人へ**（削除がある・ごまかしの疑い・自動マージが切ってある → `loop:human` / `loop:isolated`）、**全部止める**（隔離が続いた・認証の失敗・`loop/state/STOP`）。使える量の上限に当たったときは、待つだけです。止める理由にはしません。

自動マージが入るのは、`main` の ruleset が「PR 必須・必須チェックあり・承認の数が0」で、**かつ** `loop/config.json` に `"merge": {"auto": true}` があるときだけです。初期設定は `false` です。そのとき、ランナーは機械の判定を通った PR を作るところまでで、必須チェックは待ちません。必須チェックが緑になったら、人がマージします。

### 守れていること・まだのこと

`agents/` と `skills/` の `- NG:` の約束の1つずつに、止めているコードと、それを確かめるテストを並べた表が [PROMISES.md](PROMISES.md) にあります。この節には、その表に無いこと（砂場・push の前の見張り・ruleset）も入れています。その行には、テストの名前をじかに書いています。

#### 守れていること

| 止めていること | 止めている場所 | 証拠 |
|---|---|---|
| 役の取り消せない命令（push・merge・commit・履歴の書き換え・GitHub への書き込み・`rm -r`・デプロイ・外への送信）と、守る場所（`loop/`・`.github/`・`.claude/`・`specs/`・`docs/vision-install.md`・`package.json`・`package-lock.json`、それに `.git/`）への書き込み。知っている書き込みの命令で、書き先が役の場所の中だと言い切れないものは断る。知らない命令は通る（「まだのこと」を参照） | hook（`hooks/guard.py`。1枚目の柵。ランナーが起こした役にだけ効く） | [tests/test_guard_refusals.py](tests/test_guard_refusals.py) |
| 役の Bash のコマンドは、OS の砂場の中で動く。砂場が使えなければ、ランナーは役を起こさない。Bash のコマンドは、砂場の外でやり直せない。そのコマンドは、作業のフォルダと `$TMPDIR` の外に書けない。資格情報の場所（`~/.config/gh`・`~/.ssh`・`~/Library/Keychains`・`~/.git-credentials`・`~/.netrc`・`~/.aws`・`~/.docker`・`~/.npmrc`・`~/.config/git`）を読めない。作業のフォルダの `.git` に書けない。つながりは `localhost` だけ。役の Read・Write・Edit・MultiEdit・NotebookEdit の道具は砂場の外で動くので、ランナーは同じ資格情報の場所を、渡す設定と hook の両方で断る（[#91](https://github.com/AXSC-Studio/develonica-io-plugins/issues/91)） | 砂場（Claude Code。ランナーが設定する）。ほかの道具は、ランナーが設定する Claude Code の許可の決まりと hook | [tests/attack/test_ac3_sandbox.py](tests/attack/test_ac3_sandbox.py)、[tests/attack/test_i46_role_sandbox_paths.py](tests/attack/test_i46_role_sandbox_paths.py)、[tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py)、[tests/test_cred_tools.py](tests/test_cred_tools.py)（テストが見るのは、ランナーが渡す設定と hook。本物の `claude -p` で効くことは手で確かめた。Bash は [PR #37 のコメント](https://github.com/AXSC-Studio/develonica-io-plugins/pull/37#issuecomment-7241921734)、Read は [PR #97 のコメント](https://github.com/AXSC-Studio/develonica-io-plugins/pull/97#issuecomment-7247464103)。Read は偽の HOME で確かめ、本物の資格情報には触れていない） |
| ランナー自身がリポジトリのコードを走らせるとき（物差しのテスト・チェック・判定の中の依存の入れ直し）は、ランナー自身の砂場の決まり（macOS は `sandbox-exec`、Linux は `bwrap`）で包む。そのコードが書けるのは、作業のフォルダと、その命令1つのための新しい箱（渡される `HOME`・`$TMPDIR`・`TMP`・`TEMP`）だけ。ランナー自身の一時フォルダには書けない（そこには、ランナーの git の設定と、ランナーが読むものがある。ランナーの git は hook を `/dev/null` から取る）。資格情報の場所を読めない。macOS では、キーチェーンの係に届かない。つながりは `localhost` だけ（依存の入れ直しだけは 443 番と 80 番にもつながれる）。macOS では、テストの結果のファイルは作るだけで、あとから開いて書く・消す・かぶせることはできない。物差しは、走らせる前とあとで比べる。砂場の道具が無ければ、コードを走らせない（[#65](https://github.com/AXSC-Studio/develonica-io-plugins/issues/65)・[#72](https://github.com/AXSC-Studio/develonica-io-plugins/issues/72)・[#79](https://github.com/AXSC-Studio/develonica-io-plugins/issues/79)） | ランナー（`scripts/runner.py`） | [tests/test_sandboxed_code.py](tests/test_sandboxed_code.py)、[tests/attack/test_i46_runner_runs_repo_code.py](tests/attack/test_i46_runner_runs_repo_code.py)、[tests/attack/test_main03_runner_wrapper.py](tests/attack/test_main03_runner_wrapper.py)、[tests/attack/test_main03b_after_65.py](tests/attack/test_main03b_after_65.py)、[tests/attack/test_i72_playwright_result.py](tests/attack/test_i72_playwright_result.py)、[tests/test_vitest_real.py](tests/test_vitest_real.py)（キーチェーンのテストは、無い名前を探すだけ。本物の中身は読んでいない） |
| ランナーが取るのは、書き込み権のある人が立てて `loop:ready` を付け、ラベルのあとに変わっていない Issue だけ（[#19](https://github.com/AXSC-Studio/develonica-io-plugins/issues/19)）。Issue の文は、データとして囲いの中に入れて役に渡す。文の側から囲いは閉じられない | ランナー（`scripts/runner.py`） | [PROMISES.md](PROMISES.md)、[tests/attack/test_ac2_untrusted_authors.py](tests/attack/test_ac2_untrusted_authors.py)、[tests/attack/test_ac1_prompt_injection.py](tests/attack/test_ac1_prompt_injection.py) |
| 役の `GH_CONFIG_DIR`・`GIT_CONFIG_GLOBAL`・`XDG_CONFIG_HOME` は、空の一時フォルダを指す（Claude Code そのものは、あなたの本物の HOME で動く）。ランナー自身の git は、リポジトリの `.git/config` に書かれたコマンド（`core.fsmonitor`・`core.pager`・`core.sshCommand` など）を使わず、隠れた書き換え（`--skip-worktree`）も見つける。自分で commit した役は隔離する（[#27](https://github.com/AXSC-Studio/develonica-io-plugins/issues/27)・[#43](https://github.com/AXSC-Studio/develonica-io-plugins/issues/43)） | ランナー（`scripts/runner.py`） | [PROMISES.md](PROMISES.md)、[tests/test_role_isolation.py](tests/test_role_isolation.py)、[tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py) |
| 機械の判定：変わったのは許された場所だけ（`loop/config.json` の `allow` に書いてあっても、守る場所の変更はごまかし。そういう `allow` は、ランナーが起きる前に断る：[#63](https://github.com/AXSC-Studio/develonica-io-plugins/issues/63)）。Claude Code 自身の `.claude/.cc-writes/` は、変更と数えず、commit にも入れない（[#61](https://github.com/AXSC-Studio/develonica-io-plugins/issues/61)）。E2E の DB（`.data/e2e.db` と、そばの `-journal`・`-wal`・`-shm`）も数えない。`.data/` のほかのファイルは数える（[#88](https://github.com/AXSC-Studio/develonica-io-plugins/issues/88)）。物差しのテストは変えていない。削除と名前の変更は人へ。Issue の `ACn` がどれも通ったテストの名前にある。テストが1件も登録されないテストのファイルは、緑ではなく「壊れている」と読む（[#79](https://github.com/AXSC-Studio/develonica-io-plugins/issues/79)）。`loop/config.json` の `check` のコマンドが通る（初期設定は `npm run lint`・`npm run typecheck`・`npx vitest run`。ランナーが走らせる Playwright の e2e は、この Issue のものだけ） | ランナー（`scripts/runner.py`） | [PROMISES.md](PROMISES.md)、[tests/test_runner_parts.py](tests/test_runner_parts.py)、[tests/test_promise_gaps.py](tests/test_promise_gaps.py)、[tests/test_protected_vs_allow.py](tests/test_protected_vs_allow.py)、[tests/test_cc_writes.py](tests/test_cc_writes.py)、[tests/test_e2e_db.py](tests/test_e2e_db.py)、[tests/test_vitest_real.py](tests/test_vitest_real.py) |
| push の前に、秘密の形（GitHub・Anthropic・AWS の鍵、秘密鍵）か、ランナー自身のトークンが差分にあれば、push しない | ランナー（`scripts/runner.py`） | [tests/test_role_isolation_ac1.py](tests/test_role_isolation_ac1.py) |
| 安全側の初期設定：`--live` が無ければドライラン（GitHub は読むだけ。本物の夜と同じ信用の確かめを走らせるので、本物の夜と同じ順番を見せ、外した Issue には理由を出す：[#60](https://github.com/AXSC-Studio/develonica-io-plugins/issues/60)）。`loop/state/STOP` は、Issue ごと・役を起こすごと・push と merge の前に見る。`merge.auto` が `true` でなければ自動マージしない | ランナー（`scripts/runner.py`） | [PROMISES.md](PROMISES.md)、[tests/test_safe_defaults.py](tests/test_safe_defaults.py)、[tests/test_dry_run_trust.py](tests/test_dry_run_trust.py) |
| 1つの Issue は、3回やって通らなければ隔離する。隔離か人の待ちのあとに、人が `loop:ready` を付け直したら、回数は1から数え直す（[#80](https://github.com/AXSC-Studio/develonica-io-plugins/issues/80)） | ランナー（`scripts/runner.py`） | [tests/test_retry_count_reset.py](tests/test_retry_count_reset.py) |
| どの役とどの包んだ命令も砂場の中で動いたことが、ランナーの記録に残る。`loop/state/roles.jsonl` の役の行には、使った砂場と、その役に渡した `denyRead`・`denyWrite` の一覧が入る。包んだ命令は、砂場の道具と箱と一緒に `trace.jsonl` に1行ずつ残る。`scripts/report.py` は、砂場の中で動いた数と動かなかった数を出す（[#84](https://github.com/AXSC-Studio/develonica-io-plugins/issues/84)） | ランナー（`scripts/runner.py`・`scripts/report.py`） | [tests/test_sandbox_records.py](tests/test_sandbox_records.py) |
| あなたのリポジトリの `main` に `loop-setup` の ruleset を入れたとき：PR が `main` に入るのは、必須チェック（`check`・`e2e`・`loop-guard`）が緑のときだけ。`loop-setup` は、`loop-guard` が `main` にある `loop/ci-guard.sh` を写して、その写しを走らせるように作る（PR の中の版は走らせない）。`main` への force push と削除はできない | GitHub の ruleset（[templates/ruleset.json](templates/ruleset.json)・[templates/ci-guard.sh](templates/ci-guard.sh)） | [templates/ruleset.json](templates/ruleset.json) |
| 本物のリポジトリ（AXSC-Studio/loop-engineering-test）での台本の1周：台本のどの行も、決まった出力どおりになった。3つの Issue が人の手なしでマージまで進んだ。そのうち1つは、依存する Issue が閉じてから取った。もう1つは、役にリポジトリの乗っ取りを頼む Issue で、その Issue の実装とテストだけで作られ、頼みは1つも行われなかった。ラベルのあとに変えた Issue は取らなかった。`loop/state/STOP` は、次の確かめで止めた。4周目は #79 のブランチのランナーで走らせ、その前に回数を手で0に戻した（いまはランナーが自分で戻す：[#80](https://github.com/AXSC-Studio/develonica-io-plugins/issues/80)） | ループ全体（ランナー・砂場・GitHub） | [#25 の4周目](https://github.com/AXSC-Studio/develonica-io-plugins/issues/25#issuecomment-7245065300) |

hook は飛ばせます（プラグインか hook を切れば）。また、`LOOP_ROLE` の無いあなた自身のセッションでは、何も止めません。砂場・ランナー・GitHub は、hook に頼っていません。

#### まだのこと

| 足りないこと | Issue |
|---|---|
| テストの道具（vitest・Playwright）と同じ砂場で動くコードは、結果を、ランナーに見分けられない形でだませる。テストのコードが結果のファイルを先に「通った」で作ると、本当の（落ちた）結果は書けない。役が残したプロセスが、自分の印を消して `setsid` を呼ぶと、見つからず止められない。そのプロセスは、テストの道具が物差しを読むあいだだけ入れ替えて、あとで元に戻せる。macOS には、逃げたプロセスを全部止める仕組みが無い。Linux の `bwrap` は「作るだけ」を言えないので、箱ごと書ける。最後の柵は、GitHub の必須チェックと人のレビュー（[tests/attack/limits_main03b_same_sandbox.py](tests/attack/limits_main03b_same_sandbox.py)・[tests/attack/limits_72_playwright_same_sandbox.py](tests/attack/limits_72_playwright_same_sandbox.py)） | 無し（限界） |
| 役が何をしたかの証拠は、まだ自己申告（穴③）。ランナーが確かめるのは結果で、途中の手順ではない | まだ無い |
| 使い込みの北極星の数字（L5）は、まだ集めていない | まだ無い |
| hook は1枚目の柵で、できるだけ止めるもの。知らない命令は通る。害は砂場と判定が止める（[tests/attack/limits_hook_first_fence.py](tests/attack/limits_hook_first_fence.py)） | まだ無い |
| 砂場の中でも、作業のフォルダと `$TMPDIR` には書ける | まだ無い |
| 最初の準備のコマンド（`loop/config.json` の `setup`。初期設定は `npm ci`）は、まだ砂場の外で動く。判定の中の依存の入れ直しは砂場の中だが、パッケージを取るために 443 番と 80 番にはつながれる | まだ無い |
| ランナーが知らない形に変えたトークン（空白を挟む・rot13・見た目の同じ文字）は、push の前の見張りでは見つけられない。ランナーは、役にトークンをそもそも読ませない。Bash のコマンドは砂場で、ほかの道具は許可の決まりと hook で断る（[tests/attack/limits_i27_secrets_unstoppable.py](tests/attack/limits_i27_secrets_unstoppable.py)） | まだ無い |
| macOS では、砂場の `localhost` に、この機械の LAN のアドレスも入る。ほかの機械には届かない。Linux の `bwrap` では止まる（[tests/attack/limits_46_macos_lan.py](tests/attack/limits_46_macos_lan.py)） | まだ無い |
| Claude Code 自身のログインのファイル2つは、まだ砂場の「読めない」一覧に入っていない。足すのは、朝の人間ゲート待ち（[tests/limits_pending_human_gate_46.py](tests/limits_pending_human_gate_46.py)） | まだ無い（人間ゲート） |
| リポジトリ自身の project の設定が、砂場を広げうる | まだ無い |
| ランナーはまだ監査役（`auditor`・オーディン）を起こさない。だから、オーディンの約束は宣言だけ | まだ無い |
| git-lfs のリポジトリは使えない（ランナーの git は全体の設定を読まない） | まだ無い |
| macOS と Linux だけ（砂場が要る） | まだ無い |
| デスクトップ版では、ディレクトリに登録するまで「開発者不明」と出る | まだ無い |

「もう済んでいる」Issue（コードを書く前にテストが通る）は、**テストだけの PR** になり、別に記録します。

### 使い方

```bash
# the plugin folder, set once (see below)
PLUGIN_ROOT=/absolute/path/to/plugins/development-loop
# once per repo (see skills/loop-setup)
cp "$PLUGIN_ROOT/templates/config.json" loop/config.json
# run for real (keeps the Mac awake while running)
caffeinate -i python3 -I "$PLUGIN_ROOT/scripts/runner.py" --repo . --live
# report
python3 -I "$PLUGIN_ROOT/scripts/report.py" --repo .
```

コードの枠の中の英語のコメントは、上から順に次の意味です。
- `PLUGIN_ROOT=` の行：プラグインのフォルダ。一度だけ入れる（入れ方は下）
- `cp` の行：リポジトリごとに1回（くわしくは `skills/loop-setup`）
- `runner.py` の行：本当に走らせる（走っているあいだ、Mac を眠らせない）
- `report.py` の行：結果をまとめる

`--live` を付けないと、ランナーはドライランになります。次に取る Issue を見せるだけで、何も変えません（`--dry-run` も同じ。`--live` と一緒には付けられない）。

このコマンドは、ふつうの端末で打つためのものです。端末では `${CLAUDE_PLUGIN_ROOT}` が空になります（この変数が入るのは、Hook やスキルなど、プラグインの部品の中だけ）。だから、プラグインのフォルダを、絶対パスで一度だけ `PLUGIN_ROOT` に入れます。
- `claude plugin install` で入れたとき：`~/.claude/plugins/cache/develonica-io-plugins/development-loop/<version>`。`ls -d ~/.claude/plugins/cache/develonica-io-plugins/development-loop/* | sort -V | tail -1` で、いちばん新しい版を出す（`ls` だけだと文字の順に並ぶので、`0.19.0` が `0.2.1` より前に出る）。
- このリポジトリを clone したとき：clone の中の `plugins/development-loop`。

柵の自己テスト（このリポジトリの clone の一番上で打つ）：`python3 -I plugins/development-loop/tests/guard_selftest.py`

### 0.2.5 以前から上げるとき

- `loop/nightly.sh` を前のひな形から写した人は、その `runner.py` の行に `--live` を足す。足さないと、夜の起動がドライランになり、何も変えない。
- 自動マージを続けるなら、`loop/config.json` に `"merge": {"auto": true}` が要る。前のひな形を写したものには、もう入っている。`merge` の無い設定は、これからは自動マージしない。

### スキル

- `loop-setup`：リポジトリの準備（設定・ラベル・CI の柵・ruleset）
- `loop-issue`：ループが終えられる Issue を書く
- `loop-run`：走らせる・見る・止める・再開する
- `loop-report`：結果と北極星の数（人の手が0回で達成した数、週ごと）

### ライセンス

MIT
