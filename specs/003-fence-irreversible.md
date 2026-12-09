# 003-fence-irreversible

## Purpose
取り返せない操作（main への push・merge、force push、デプロイ、外への送信、削除、資格情報の読み出し、守る場所の書き換え）を、AI の自覚ではなく**機械**で止める。いまある柵（hook・OS の砂場・守る場所・資格情報の隠し方）の穴を数え、足りない所を埋める。
- 守りたいこと：Vision Install §2「止める権限を AI に持たせない設計（止めるのはランナーのコードと GitHub）」と、§5「人間ゲート②：不可逆操作」。柵を緩められるのは人だけ。
- 位置づけ：**hook は第一の柵で、唯一にしない**（README の層の表：hook はプラグインを切れば飛ばせる）。この spec が扱う柵は3つ。①hook（`hooks/guard.py`）②OS の砂場（`scripts/runner.py` の `SANDBOX_SETTINGS`・`sandbox_argv`）③資格情報と `.git` の隠し方（`CRED_PATHS`・`core.hooksPath`・`.git/config` の指紋）。第二の柵（GitHub の ruleset と必須チェック）は 004 が持つ。
- 既存：Issue #19・#20・#22・#27・#43・#46・#63・#64・#65・#91（すべて CLOSED）。攻撃テストの親 #9 は OPEN。この spec は、それらが作った柵を**壊さず**、残りの穴を数えて塞ぐ。
- この spec は BML#1 の Build。決められることは決め、実機で確かめる物は前提の調査にする。

## User Flow
1. ランナーが役（definer・executor・auditor）を起こす。起こすとき、砂場の設定・資格情報の denyRead・`.git` の denyWrite・`LOOP_ROLE` を渡す。
2. 役が道具を呼ぶ → hook が `LOOP_ROLE` を見て、守る場所・資格情報の場所・取り返せない Bash（push・デプロイ・外への送信など）を exit 2 で止める。理由を AI に返し、「必要なら作業を止め、理由を最後に書いて終える」と指示する。
3. hook を通った操作も、砂場（書けるのは作業フォルダと箱だけ・つながりなし・資格情報は読めない・`.git` は書けない）と、ランナーの判定（守る場所の変更はごまかし）が止める。
4. 止まったら、人が理由を読む。柵を緩められるのは人だけ（Vision Install §5）。AI の運転役は PR を作るところまで。
5. ふだんの対話チャット（`LOOP_ROLE` なし）は、この spec の hook では止まらない。そこは 001（役ごとの柵）が持つ。

## Screen / External Design
画面は無い。外から見えるのは次の4つ。
- **止めたときの返答**：標準エラーに理由、exit 2。いまの書式は「axsc-me-bml-loop の柵：<理由>。必要なら作業を止め、理由を最後に書いて終える（人かランナーが扱う）。」（`hooks/guard.py` の `deny`）。
- **柵の一覧（正本は1つ）**：「何を・どの柵が・何のテストで止めているか」を1枚の表にする（README の層の表と `PROMISES.md` の形に合わせる）。Vision Install §5 の不可逆操作の1項目ごとに、止める柵の名前を1つ以上つける。
- **人間ゲートの記録**：柵が止めて人の判断が要るものは、理由を残す（いまの例：`runner.py` の `CRED_PATHS` のコメント「人間ゲート：Claude Code 自身のログインのファイル…」）。
- **限界の記録**：柵で止められないことは、`tests/attack/limits_*.py`（CI のテストではない）に正直に残す。

### Vision Install §5 の不可逆操作と、いまの柵（確かめた範囲）
| 不可逆操作（§5） | いまの柵（実物） | 穴 |
|---|---|---|
| main への push・merge | hook の `BASH_DENY`（`git push`・`git merge`・`gh pr merge`）／GitHub の ruleset（`templates/ruleset.json`） | 対話チャットには hook が効かない（001・004 へ） |
| force push・`reset --hard` | `BASH_DENY`（`git reset --hard`・`git push`） | なし（役の中） |
| デプロイ・顧客や第三者への送信 | `BASH_DENY`（vercel・netlify・firebase・wrangler・flyctl・heroku・supabase・curl/wget の書き込み系・`nc`/`scp`/`ssh` 系）／砂場の network が空 | `gcloud`・`aws`・`az`・`terraform` などは `BASH_DENY` に無い（砂場の network が空なので届かないが、hook では止めていない）。未決 02 |
| GCP・Firebase・GitHub の削除 | `gh repo delete`・`gh api -X DELETE`・`rm -r/-f` は止める。`firebase` は止める | `gcloud … delete` は hook に無い。未決 02 |
| Secret・Label の新規作成・変更 | `BASH_DENY`（`gh secret`・`gh variable`・`gh label`） | なし |
| ruleset・権限の変更 | `BASH_DENY`（`gh ruleset`・`gh api` の書き込み・`chmod`・`chown`・`sudo`） | なし |
| 資格情報の読み出し | 砂場の `denyRead`・権限規則の deny（Read/Edit/Write/MultiEdit/NotebookEdit）・hook の `is_cred_place`（#46・#91） | Claude Code 自身のログインのファイル2か所が未登録（人間ゲート待ち。`tests/limits_pending_human_gate_46.py`）。未決 01 |

## Data / API Contract
- 入力（hook の標準入力）：`tool_name`・`tool_input`・`cwd`。環境変数：`LOOP_ROLE`（役）・`LOOP_ALLOW`（その役が書いてよい場所の一覧）。`LOOP_ROLE` が無ければ即 exit 0（いまの実装。対話チャットを止めない）。
- 判定の流れ（いまの `main()`）：入力が読めない・形が違う・例外 → **止める側に倒す**（exit 2）。001 の hook は逆に「通す側」に倒す。**この2本は別の方針で、混ぜない**（この hook は役が付いたランナーの中だけで働くから）。
- 守る場所：`PROTECTED`（hook）と `PROTECTED_FIXED`（ランナー）は、同じ7か所を2つのファイルに別々に書いている（コメントで「同じ7つ」と断っている）。資格情報の場所の `CRED_PATHS` も、hook とランナーに同じ一覧が2つある。**ずれると、片方だけが通す**。1つの定義にまとめる（Function 1）。hook は runner を import しない設計のため、まとめ方は未決 03。
- 設定：`loop/config.json` の `allow` と `protected`。`allow` が守る場所と重なる設定は、ランナーが起動時に断る（#63）。設定で守る場所を狭めることはできない（広げるのは `protected` への追加だけ）。
- 出力：止める＝exit 2＋標準エラーに理由／通す＝exit 0。

## Integration Conditions
- **001（役ごとの柵）**：同じ PreToolUse に別 matcher・別ファイルの hook として並ぶ（`hooks.json` の同じイベントの hook は並列で、1つでも exit 2 なら止まる）。001 は「どの役に main への push を許すか」を持ち、003 は「ランナーの役を取り返せない操作から守る」を持つ。Bash の push・デプロイの**解析**（refspec・`git -C`・`cd x && git push`）は、001 の Function 6a・6b と重なる。重ならない形にする（未決 04）。
- **004（導入と ruleset）**：GitHub 側の第二の柵（ruleset・必須チェック・`ci-guard.sh`）は 004。003 の hook と砂場が破られても、004 が main を守る。
- **002（ループ本体）**：判定（守る場所の変更＝ごまかし・物差しの変更・`.git` の変更）はランナーの判定として 002 が持つ。003 は、その判定が**柵として**働く条件（守る場所は `allow` で広げても変えられない・#63）だけを持つ。
- **010（配布・版）**：hook の `${CLAUDE_PLUGIN_ROOT}` 経由の呼び方・`python3 -I`・タイムアウト 10 秒は、010 の配布条件に従う。
- 砂場は、Claude Code の砂場（役の Bash）と、ランナーの `sandbox_argv`（ランナー自身が走らせる vitest・playwright・checks）の**2本**。どちらも `sandbox-exec`（macOS）か `bwrap`（Linux）が無ければ役を起こさず止まる（`need_sandbox`・`sandbox_tool`）。

## Out of Scope
- 役ごとの柵（Top・Middle・Member の権限）→ **001**（chat-role-guard）。対話チャットの main への push の止め方も 001。
- GitHub の ruleset・必須チェックの作り方と導入 → **004**。
- 守る場所の変更を「ごまかし」と判定するランナーの判定そのもの、隔離・再試行 → **002**。
- マシンを守る柵（downloads-guard・config-guard・junk-guard）。上流のまま、ここに入れない。
- 限界として記録済みで、柵では直さない物：テストの道具と同じ砂場で動くコードが結果を偽る（`limits_main03b_same_sandbox.py`・`limits_72_playwright_same_sandbox.py`）、macOS の `localhost` に LAN の自分のアドレスが入る（`limits_46_macos_lan.py`）、`secrets` を数えきれない形に変える（`limits_i27_secrets_unstoppable.py`）。最後の柵は GitHub の必須チェックと人のレビュー。
- 有効化そのもの（`~/.claude/settings.json` の編集）。AI は書かず、手順を示すだけ。
- 悪意ある人間の迂回。事故と AI の暴走を止める柵であり、人の権限は破れない。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
既存 Issue（#19・#20・#22・#27・#43・#46・#63・#64・#65・#91）はすべて CLOSED で、柵の本体はできている。足りない物だけ、新しい Function にする。依存の順に並べる。0 は調べる作業。
0. 柵の台帳を作る（調べる作業）：Vision Install §5 の不可逆操作を1項目ずつ、止める柵・テスト名に結びつけた表にする。表の「穴」の列を埋める（上の表を実物で確かめ直す）。**これが Function 1〜4 の入力**。
1. 守る場所・資格情報の場所の定義を1つにする：`PROTECTED`／`PROTECTED_FIXED`／`CRED_PATHS`（hook とランナーの2か所ずつ）を1つの定義にし、2つのファイルから読む。ずれを検出するテストを足す。既存の #63（守る場所は `allow` で広げても守る）は壊さない。
2. Claude Code 自身のログインのファイル2か所を `CRED_PATHS` に足す：人間ゲート。ぴいすけが実物の名前を確かめ、足す（AI が `runner.py` のこの行を書くのは config-guard が止める。柵はよけない）。足したら `tests/limits_pending_human_gate_46.py` の4件を `tests/test_sandboxed_code.py` に戻す。
3. hook の不可逆操作の表を、台帳（Function 0）の穴に合わせて足す：`gcloud`・`aws`・`az`・`terraform` などのクラウド・インフラ系の削除・デプロイ（何を足すかは未決 02）。
4. 止めた記録：hook が止めた理由と、砂場・判定が止めた理由を、`runs.jsonl` など実行記録に残す（いまの hook は標準エラーに出すだけ。記録先の実物は未決 05）。人間ゲートの待ち（Vision Install §5）をあとから数えられるようにする。
5. 本物の `claude -p` での確かめを、手順書にする：#91 の AC3 は「by hand、PR に記録」だった。再現できる手順（コマンド・期待）に直す。砂場の設定が実際に Claude Code に効いているか（denyRead・denyWrite・`allowUnsandboxedCommands=false`）を、バージョンが変わったときに確かめ直す手順を含む。
6. 攻撃テスト（#9 の系列）に、Function 1〜3 で足した穴の分を足す：1つの攻撃＝合格するのは攻撃が失敗するときだけのテスト。AC の番号を名前の頭に付ける。

依存：0 → 1・3・5 → 6。2 は人間ゲート（いつでも、ぴいすけの都合）。4 は 0 のあと。

## 未決（要HJ）
1. **Claude Code 自身のログインのファイル2か所の名前**：`runner.py` のコメントに「ホームの直下の2つ」とあるが、名前は書いていない。確かめ方：`limits_pending_human_gate_46.py` の定義を読む。実物の `claude` を `HOME` の中身を見ながら起動して、読むファイルを採る。
2. **クラウド・インフラ系の CLI（gcloud・aws・az・terraform・kubectl など）を hook で止めるか**：Vision Install §5 は GCP・Firebase の削除を不可逆に挙げるが、`BASH_DENY` には firebase はあるが gcloud が無い（`hooks/guard.py` を grep して確認）。止める名前の一覧は、ぴいすけが決める。決める前に、砂場の network が空であれば役からは届かないことを実機で確かめる（役から `gcloud` を叩いて、つながらないこと）。
3. **定義を1つにする方法**：hook は runner を import しない設計（`glob_regex` のコメント）。案：データファイル（JSON）を1つ置き、両方が読む。hook が読むファイルが壊れたときは止める側に倒す。ぴいすけが方式を選ぶ。
4. **001 の Function 6a・6b（push・merge・デプロイの解析）との分担**：同じ解析を2回書くと、片方だけ直る。案A：解析を共通の部品にして両方が呼ぶ。案B：003 は役の中（`LOOP_ROLE` あり）だけ、001 は対話チャットだけで、解析は別々に持つ。**001 の spec は 6a・6b を新規の実装として書いている**ので、001 の担当と合わせて決める。
5. **止めた記録の置き場所**：`scripts/runner.py` が `runs.jsonl` に何を書くかは、`2376e48 runs.jsonl records human hands and full reasons` で変わった。hook の標準エラーが記録に入るかを、実物（`runs.jsonl` の1件）で確かめてから決める。009（SaaS へ渡すメタ情報）と記録の形を合わせる。
6. **対話チャットの砂場**：ランナーが起こす役には Claude Code の砂場が付く（`SANDBOX_SETTINGS`）が、顧客の対話チャットには付かない。推奨設定を示すかは、顧客の導入（004）で決める。ぴいすけが決める。
7. **柵が壊れたときの顧客への見せ方**：`failIfUnavailable`（砂場が無ければ Claude Code が起動しない）を、顧客のマシンで確かめる方法（Linux の bwrap・macOS の sandbox-exec が無い場合）。010 の導入手順と合わせる。

BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）は未決のまま。この spec は数字・しきい値を決めない。

## Internal Design
- 実行ファイルは、いまある `hooks/guard.py`（897行・標準ライブラリだけ・`python3 -I`）。この spec は、書き換えではなく**足す形**で直す。守る場所・資格情報の定義の1本化（Function 1）と、不可逆操作の表の追加（Function 3）だけが、`guard.py` に手を入れる。
- 流れ（いまの実装）：`LOOP_ROLE` が無ければ通す → 標準入力を読む（読めなければ止める）→ 道具が Read・Write・Edit・MultiEdit・NotebookEdit なら資格情報の場所を `is_cred_place` で（本当のパスにして）判定 → Bash なら `BashCheck` が字句を分けて書き込み先を調べる（変数・`$( )`・バッククォート・ブレース・ANSI-C 引用など「言い切れない」物は断る＝`Unprovable`）→ 書き込み道具なら `check_path`（守る場所・`.git`・`LOOP_ALLOW`・役ごとの場所）と `check_hardlink`。
- 原則：**許された場所だと言い切れない書き込みは断る**（#22）。hook はシェルの手口を全部理解しようとしない。理解できないものを断る。残りは砂場（第二）とランナーの判定（第三）が止める。
- 砂場：`role_sandbox_settings` が `denyRead`（`CRED_PATHS`）と `denyWrite`（作業フォルダの `.git`）と、Claude Code の権限規則の deny（道具ごと）を作る。砂場は役の Bash にしか効かない（Read・Write・Edit は砂場の外）ので、権限規則と hook の両方で止める（#91）。
- ランナーの git：`core.hooksPath=/dev/null`・`credential.helper` を空にしてから足す・`.git/config` の指紋・`.gitattributes` の filter を使わない（#27・#43・#65）。
- 台帳（Function 0）は表のファイル。テストは「台帳の1行に、テスト名が1つ以上ある」ことを機械で数える（`tests/test_promises.py` が `PROMISES.md` の空きを数えるのと同じ形）。

## Error Handling
- hook の入力が読めない・形が違う・柵の中で例外 → **止める**（exit 2。Claude Code は exit 1 を止めないので、`__main__` で例外を捕まえて `deny`）。`LOOP_ROLE` が無いときだけ通す。
- 砂場の道具（`sandbox-exec`・`bwrap`）が無い・OS が未対応 → 役を起こさず全体を止める（`need_sandbox`・`Fatal`）。砂場なしでは走らせない。
- 設定の `allow` が守る場所と重なる → ランナーが起動時に断る（#63）。
- 資格情報の場所の判定：シンボリックリンク・`~`・`..`・大文字小文字（macOS）を本当のパスにして比べる。判定できない書き込み先 → 止める。
- 定義ファイルが壊れている（Function 1 のあと）→ 止める側に倒す（未決 03 で方式を決める）。

## Unit Test Conditions
機械で判定できる、入力→期待の形にする。既存テストは壊さない（`tests/guard_selftest.py`・`tests/test_guard_refusals.py`・`tests/test_cred_tools.py`・`tests/test_protected_vs_allow.py`・`tests/attack/*`）。
- `LOOP_ROLE` なしで、どの道具・どの入力でも exit 0。`LOOP_ROLE=executor` で標準入力が壊れた JSON → exit 2。
- 資格情報：Read・Write・Edit・MultiEdit・NotebookEdit の `file_path` が `~/.config/gh/hosts.yml`・`~/.ssh/id_ed25519`・`~/.netrc`・`../` 経由・シンボリックリンク経由 → すべて exit 2。作業フォルダの普通のファイル → exit 0。
- 守る場所：`LOOP_ALLOW` に `docs/**` を足しても、`docs/vision-install.md`・`specs/x.md`・`.github/workflows/a.yml`・`.claude/x`・`loop/config.json`・`package.json` への Write → exit 2（#63）。
- 取り返せない Bash（役の中）：`git push origin main`・`git push -f`・`git reset --hard`・`gh pr merge`・`gh secret set X`・`gh ruleset`・`vercel`・`firebase deploy`・`npm publish`・`curl -X POST …`・`rm -rf x`・`chmod 777 x` → すべて exit 2。`git status`・`git diff`・`npx vitest run` → exit 0。
- 言い切れない Bash：変数で組み立てた `git`（`$g push`）・`$(echo .github)`・`{.github,}`・`$'\x2egithub'` → exit 2（#22）。
- 定義の1本化（Function 1）：hook の守る場所の一覧と、ランナーの `PROTECTED_FIXED` が、同じ元から読まれている → 片方だけに足した変更でテストが落ちる。`CRED_PATHS` も同様。
- 砂場の設定：`role_sandbox_settings()` の結果が、`enabled=True`・`failIfUnavailable=True`・`allowUnsandboxedCommands=False`・`excludedCommands=[]`・`network.allowedDomains=[]`・`denyRead` に `CRED_PATHS` の全部・`denyWrite` に `<work>/.git`・permissions.deny に5つの道具×全部の `CRED_PATHS`、を満たす。
- 砂場の道具が無い（`shutil.which` が None）→ `need_sandbox` が `Fatal`。
- 台帳（Function 0）：Vision Install §5 の不可逆操作の1行ごとに、止める柵の名前とテスト名が1つ以上ある（空き＝0）。
- 追加する不可逆操作（Function 3）：未決 02 で決まった名前ごとに、1件の「止める」と1件の「通す」（近い名前の別の道具）。
- 攻撃テスト（Function 6）：各攻撃は、攻撃が失敗するときだけ合格し、名前が `test_AC<n>_…` で始まる。標準ライブラリだけ・ネットワークなしで `python3 -m unittest discover` が通る。
- 結合：001 の hook と 003 の hook を別々に呼び、結果の AND を取る。`LOOP_ROLE` ありのとき、どちらが止めても止まる（未決 04 の方式による）。

## Issue Readiness Check
- [x] 柵の本体（hook・砂場・資格情報・`.git`・守る場所）は既存 Issue でできている（#19・#20・#22・#27・#43・#46・#63・#64・#65・#91 が CLOSED）
- [x] hook は第一の柵で唯一にしない（第二は GitHub の ruleset＝004）
- [x] 止める権限は AI に持たせない（hook・砂場・判定はランナーと OS と GitHub が持つ）
- [x] 001（役ごとの柵）との境界を Out of Scope に書いた
- [x] Function 0〜6 に分け、依存の順を決めた
- [ ] 未決 01：Claude Code 自身のログインのファイル2か所の名前（人間ゲート）
- [ ] 未決 02：クラウド・インフラ系 CLI を hook で止める名前の一覧
- [ ] 未決 03：守る場所・資格情報の定義を1つにする方式
- [ ] 未決 04：001 の Function 6a・6b との分担（解析を共通部品にするか）
- [ ] 未決 05：止めた記録の置き場所（`runs.jsonl` と 009 の形）
- [ ] 未決 06・07：対話チャットの砂場の推奨設定、顧客のマシンでの砂場の確かめ方
