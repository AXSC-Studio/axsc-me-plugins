# axsc-me-bml-loop

**English** | [日本語](#日本語)

Turn labeled GitHub Issues into merged PRs while you sleep — with the stop button held outside the model.

> Experimental (0.2.x). Dogfooded on a private test app first.

> **Renamed to `axsc-me-bml-loop`** in 0.2.9 (earlier names: development-loop, develonica-loop). Today it covers Build only; Measure and Learn are not built yet. If you installed it under the old name, the marketplace moves you to the new one.

## Install

```bash
claude plugin marketplace add AXSC-Studio/axsc-me-plugins
claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project
```

Or in Claude Code (Claude Code v2.1.275 or later): `/plugin install axsc-me-bml-loop --marketplace AXSC-Studio/axsc-me-plugins`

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

## What is enforced, and by whom

| Layer | Holder | Can the model skip it? |
|---|---|---|
| 1. PreToolUse hook (`hooks/guard.py`) | this plugin | Yes, if the plugin is disabled or hooks are skipped — first fence only |
| 2. `--allowedTools` and roles (`LOOP_ROLE`) | the runner | No (set by the runner process) |
| 3. Machine judge | the runner | No |
| 4. Required checks (`check`, `e2e`, `loop-guard`) | GitHub CI | No |
| 5. Ruleset on `main` (PR required, checks, no force push/delete) | GitHub | No |

## Known gaps (honest list)

- **No OS sandbox.** A role can write a test file and run it with `npx vitest`, which executes arbitrary code as your user. The runner hides git/gh credentials from roles and from its own checks (empty `HOME`/`GH_CONFIG_DIR`, no global git config), and the GitHub ruleset still decides merges — but a test file could still read files in your home folder. Run the loop in a container or a separate OS user if that matters to you.
- The hook is the first fence only. The allow-list judge (only `src/`, `tests/unit/`, `public/` and the Issue's own new tests may change), the oracle count check (every `ACn` of the Issue must be in a passing test name), and the CI `loop-guard` (run from `main`, never from the PR) are what make cheating fail.
- "Already done" Issues (tests pass before any code) are merged as **tests-only PRs**, recorded separately.

## Use

```bash
# the plugin folder, set once (see below)
PLUGIN_ROOT=/absolute/path/to/plugins/axsc-me-bml-loop
# once per repo (see skills/setup)
cp "$PLUGIN_ROOT/templates/config.json" loop/config.json
# run for real (keeps the Mac awake while running)
caffeinate -i python3 -I "$PLUGIN_ROOT/scripts/runner.py" --repo . --live
# report
python3 -I "$PLUGIN_ROOT/scripts/report.py" --repo .
```

Without `--live`, the runner does a dry run: it shows which Issue it would take next, and changes nothing (`--dry-run` is the same; it cannot be used together with `--live`).

These commands are for a plain terminal, where `${CLAUDE_PLUGIN_ROOT}` is empty (it is set only inside plugin parts such as hooks and skills). So set `PLUGIN_ROOT` once to the plugin folder, as an absolute path:
- Installed with `claude plugin install`: `~/.claude/plugins/cache/axsc-me-plugins/axsc-me-bml-loop/<version>`. Print the newest version with `ls -d ~/.claude/plugins/cache/axsc-me-plugins/axsc-me-bml-loop/* | sort -V | tail -1` (`ls` alone sorts as text, so `0.19.0` would come before `0.2.1`).
- In a clone of this repository: `plugins/axsc-me-bml-loop` inside the clone.

Self-test of the fence, run from the root of a clone of this repository: `python3 -I plugins/axsc-me-bml-loop/tests/guard_selftest.py`

## Upgrading to 0.2.6

- If you copied `loop/nightly.sh` from the old template, add `--live` to its `runner.py` line. Without it, the nightly start is a dry run and changes nothing.
- To keep automatic merge, `loop/config.json` must have `"merge": {"auto": true}`. A copy of the old template already has it; a config without the `merge` key now means no automatic merge.

## Chat role guard (off by default)

A second hook, `hooks/chat_role_guard.py`, stops tools by the role tag at the start of a chat's name: `Top` (vision; no file edits, no Bash except pushing, merging and deploying to main), `Middle` (decides and instructs; edits only `specs/`, `docs/`, `.github/`, `.claude/`) and `Member` (does the work; may not touch those places, push to main or message Top directly). The rules live in `hooks/chat_role_rules/*.json`; the spec is `specs/001-guard-chat-roles.md`. It is a first fence only: a hook can be switched off, so the real guard for main stays GitHub's ruleset and required checks.

It does nothing until you write the switch yourself (the plugin never writes to `~/.claude`). Create `~/.claude/chat-role-guard.json`:

```json
{"mode": "warn", "sessions": {}, "top_sessions": [], "special": {"vision_install": [], "design_system": []}}
```

- `off` (the default; no file, a broken file, or any other value): passes everything silently.
- `warn`: stops nothing, but adds a note saying what would have been stopped and who to hand it to.
- `block`: exits 2 with the reason. Before this, check that every chat has a role tag: a chat without one is treated as `Member`.
- Go back by editing `mode` or deleting the file. To use it in every folder, install the plugin at user scope: `claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope user`. Walk-through: the `chat-role-guard` skill.

## Skills

- `setup` — prepare a repo (config, labels, CI guard, ruleset)
- `issue` — write Issues a loop can finish
- `run` — start, watch, stop, resume
- `report` — results and the north-star metric (achieved with zero human input per week)
- `chat-role-guard` — step the role fence from off to warn to block

The skills were renamed: `loop-run` is now `run`, `loop-setup` is now `setup`, `loop-issue` is now `issue`, `loop-report` is now `report`.

## License

MIT

---

## 日本語

ラベルを付けた GitHub の Issue を、寝ているあいだにマージ済みの PR にします。止めるボタンは、モデルの外が持ちます。

> 試験中（0.2.x）。まず、人に見せないテスト用のアプリで使って確かめています。

> 0.2.9 で、`development-loop` から `axsc-me-bml-loop` に名前を変えた。いまの中身は Build だけで、Measure と Learn はまだ無い。前の名前で入れた人は、マーケットプレイスが新しい名前に移す。

### 入れ方

```bash
claude plugin marketplace add AXSC-Studio/axsc-me-plugins
claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project
```

Claude Code の中からなら（Claude Code v2.1.275 以降）：`/plugin install axsc-me-bml-loop --marketplace AXSC-Studio/axsc-me-plugins`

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

### 何を、だれが守らせるか

| 層 | 持ち主 | モデルが飛ばせるか |
|---|---|---|
| 1. PreToolUse の Hook（`hooks/guard.py`） | このプラグイン | 飛ばせる。プラグインを切るか、Hook を飛ばせば。1枚目の柵にすぎない |
| 2. `--allowedTools` と役（`LOOP_ROLE`） | ランナー | 飛ばせない（ランナーのプロセスが決める） |
| 3. 機械の判定 | ランナー | 飛ばせない |
| 4. 必須チェック（`check`・`e2e`・`loop-guard`） | GitHub CI | 飛ばせない |
| 5. `main` の ruleset（PR 必須・チェック必須・force push と削除の禁止） | GitHub | 飛ばせない |

### まだ足りない所（正直な一覧）

- **OS の砂場（サンドボックス）が無い。** 役はテストのファイルを書いて、`npx vitest` で動かせます。これは、あなたのユーザーとして何のコードでも動かせるということです。ランナーは、git/gh の認証を、役からも自分の確かめからも隠します（`HOME`/`GH_CONFIG_DIR` を空にし、git の全体設定を使わない）。マージを決めるのも、変わらず GitHub の ruleset です。それでも、テストのファイルが、あなたのホームフォルダのファイルを読むことはできます。気になるなら、ループはコンテナか、別の OS ユーザーで動かしてください。
- Hook は1枚目の柵にすぎません。ごまかしを失敗させるのは、次の3つです。許可リストの判定（変えてよいのは `src/`・`tests/unit/`・`public/` と、その Issue の新しいテストだけ）。正解の数の確かめ（Issue の `ACn` が、どれも通ったテストの名前に入っていること）。CI の `loop-guard`（PR からではなく、必ず `main` から動かす）。
- 「もう済んでいる」Issue（コードを書く前にテストが通る）は、**テストだけの PR** としてマージし、別に記録します。

### 使い方

```bash
# the plugin folder, set once (see below)
PLUGIN_ROOT=/absolute/path/to/plugins/axsc-me-bml-loop
# once per repo (see skills/setup)
cp "$PLUGIN_ROOT/templates/config.json" loop/config.json
# run for real (keeps the Mac awake while running)
caffeinate -i python3 -I "$PLUGIN_ROOT/scripts/runner.py" --repo . --live
# report
python3 -I "$PLUGIN_ROOT/scripts/report.py" --repo .
```

コードの枠の中の英語のコメントは、上から順に次の意味です。
- `PLUGIN_ROOT=` の行：プラグインのフォルダ。一度だけ入れる（入れ方は下）
- `cp` の行：リポジトリごとに1回（くわしくは `skills/setup`）
- `runner.py` の行：本当に走らせる（走っているあいだ、Mac を眠らせない）
- `report.py` の行：結果をまとめる

`--live` を付けないと、ランナーはドライランになります。次に取る Issue を見せるだけで、何も変えません（`--dry-run` も同じ。`--live` と一緒には付けられない）。

このコマンドは、ふつうの端末で打つためのものです。端末では `${CLAUDE_PLUGIN_ROOT}` が空になります（この変数が入るのは、Hook やスキルなど、プラグインの部品の中だけ）。だから、プラグインのフォルダを、絶対パスで一度だけ `PLUGIN_ROOT` に入れます。
- `claude plugin install` で入れたとき：`~/.claude/plugins/cache/axsc-me-plugins/axsc-me-bml-loop/<version>`。`ls -d ~/.claude/plugins/cache/axsc-me-plugins/axsc-me-bml-loop/* | sort -V | tail -1` で、いちばん新しい版を出す（`ls` だけだと文字の順に並ぶので、`0.19.0` が `0.2.1` より前に出る）。
- このリポジトリを clone したとき：clone の中の `plugins/axsc-me-bml-loop`。

柵の自己テスト（このリポジトリの clone の一番上で打つ）：`python3 -I plugins/axsc-me-bml-loop/tests/guard_selftest.py`

### 0.2.6 に上げるとき

- `loop/nightly.sh` を前のひな形から写した人は、その `runner.py` の行に `--live` を足す。足さないと、夜の起動がドライランになり、何も変えない。
- 自動マージを続けるなら、`loop/config.json` に `"merge": {"auto": true}` が要る。前のひな形を写したものには、もう入っている。`merge` の無い設定は、これからは自動マージしない。

### チャットの役割の柵（出荷時は off）

2本目の hook（`hooks/chat_role_guard.py`）が、チャット名の先頭の役割タグで道具を止めます。`Top`（ビジョン専任。ファイル編集なし。Bash は main への push・マージ・デプロイだけ通す）、`Middle`（決めて指示する。編集できるのは `specs/`・`docs/`・`.github/`・`.claude/` だけ）、`Member`（手を動かす。その場所・main への push・Top への直接連絡は不可）。決まりは `hooks/chat_role_rules/*.json`、正本は `specs/001-guard-chat-roles.md`。これは第一の柵です（hook は切れる）。main を守る本当の柵は、GitHub の ruleset と必須チェック。

自分でスイッチを書くまで、何もしません（プラグインは `~/.claude` に書かない）。`~/.claude/chat-role-guard.json` を作る：

```json
{"mode": "warn", "sessions": {}, "top_sessions": [], "special": {"vision_install": [], "design_system": []}}
```

- `off`（出荷時。ファイルが無い・壊れている・ほかの値）：何も言わず通す。
- `warn`：止めない。止まるはずだった操作と渡し先を、注意として添える。
- `block`：exit 2 で理由を返して止める。この前に、すべてのチャットに役割タグがあるか確かめる（タグなしは `Member` 扱い）。
- 戻すときは `mode` を書き換えるか、ファイルを消す。全フォルダで使うなら、user スコープで入れる：`claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope user`。案内は `chat-role-guard` スキル。

### スキル

- `setup`：リポジトリの準備（設定・ラベル・CI の柵・ruleset）
- `issue`：ループが終えられる Issue を書く
- `run`：走らせる・見る・止める・再開する
- `report`：結果と北極星の数（人の手が0回で達成した数、週ごと）
- `chat-role-guard`：役割の柵を off → warn → block と進める案内

スキルの名前を変えた：`loop-run` は `run`、`loop-setup` は `setup`、`loop-issue` は `issue`、`loop-report` は `report` になった。

### ライセンス

MIT
