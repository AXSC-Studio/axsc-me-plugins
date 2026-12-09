# 004-setup-team

## Purpose
チームのリポジトリにループを入れる手順がある（`skills/setup`）が、順番の落とし穴・merge の選び方・入れたあとの点検が、散らばっていたり抜けていたりする。この spec は「導入」を1本の手順として確定する：何を・どの順で・誰が（人か AI か）やるか。
- 守りたいこと：**導入の途中で main が壊れない・誰かが締め出されない**こと。**merge を自動にするか人が押すかを、チームが自分で選べて、選んだとおりに動く**こと。
- 位置づけ：Vision Install §5 UX 1（チームのリポジトリに入れる → SaaS をつなぐ → merge を自動か人かを選ぶ）と §2 内部設計（GitHub の ruleset・必須チェックを共通の正本にする。止める権限は AI に持たせず、ランナーのコードと GitHub が持つ）の、Claude Code 側の半分。ruleset と必須チェックは、001 の hook（第一の柵）が切られても効く**第二の柵**。hook を唯一の柵にしない。
- 人間ゲート：ruleset・権限の変更、`launchctl` の登録は人が行う（Vision §5 の人間ゲート②）。この spec のどの手順も、AI がこれを黙ってやる形にしない。
- いまある物（実物）：`skills/setup/SKILL.md`（7手順）、`templates/{config.json,ruleset.json,ci-guard.sh,nightly.sh,launchd.plist}`、`runner.py` の `read_rules`・`auto_merge`（main の ruleset を読むだけ）、`hooks/guard.py`（`gh api` の書き込み・`gh ruleset` を止める。ただし `LOOP_ROLE` があるランナーの役にしか効かない）。このリポジトリ自身の ruleset は Issue #2（`plugins-main`・必須チェック `plugin-ci`・CLOSED）で入れた。
- これから作る物：手順の順番の確定、merge の選び方を聞く手順、`ruleset.json` の機械での固定、導入後の点検の拡張、夜の起動口の置き方、戻す手順。

## User Flow
導入するのは、チームの人（PM または開発者）。AI は手順を案内し、設定の変更は人が確かめてから行う。
1. プラグインを入れる：`claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project`（いま `skills/setup` 手順6と README にある形。正式な形は 010 が持つ）。
2. `setup` を呼ぶ。手順は **判定と柵が先、起こす仕組みは最後**（SKILL.md の原則）：
   1. `loop/config.json` を作る（`repo` を `OWNER/REPO` に）。`loop/state/` を `.gitignore` へ。
   2. `loop/ci-guard.sh` を置き、CI に job `loop-guard` を作る。CI に `check`・`e2e` の job を作る。job 名は ruleset の必須チェック名と同じにする。
   3. CI のファイルを PR で main に入れ、**必須チェックが一度走ってから** ruleset を入れる（先に入れると、一度も走っていない必須チェックを待ち続けて何も merge できない。Issue #2 の境い目。実機の確認は未決 3）。
   4. ラベル5つ（`loop:ready`・`loop:running`・`loop:done`・`loop:isolated`・`loop:human`）を作る。
   5. 【人間ゲート】main に ruleset を入れる（`templates/ruleset.json`：PR 必須・承認0・必須チェック3つ・force push と削除の禁止）。
   6. **merge の選択**：「自動」か「PR まで回して人が押す」かを、人に聞く。答えを `loop/config.json` の `merge.auto` に写す。初期値は `false`（人が押す）。
   7. 点検（読むだけ）：自己テスト・`gh api repos/OWNER/REPO/rules/branches/main`・ドライラン・`--doctor`（#109）。
3. 夜に回すなら、`templates/nightly.sh` を `loop/nightly.sh` に置き、`templates/launchd.plist` を登録する（`launchctl` は人。人間ゲート）。
4. SaaS を GitHub につなぐ（009 が持つ）。

## Screen / External Design
画面は無い。外から見えるのは、次の3つ。

### 1. 導入の順番（ぴいすけ確認待ち。いまの `skills/setup` を土台にする）
| 順 | 何を | 誰が | 先にやる理由 |
|---|---|---|---|
| 1 | config・`.gitignore` | AI 案内＋人が確認 | 判定の物差しが先 |
| 2 | CI の3 job（`check`・`e2e`・`loop-guard`）と `ci-guard.sh` を PR で main へ | AI が PR まで、merge は人 | ruleset が待つチェックの実体が先に要る |
| 3 | ラベル5つ | 人（または人の明示の許可を得て） | ラベルの新規作成は人間ゲート（Vision §5） |
| 4 | **必須チェックを PR で一度走らせる** | 人 | 一度も走っていないチェックを必須にすると詰まる（未決 3） |
| 5 | ruleset を入れる | **人だけ** | ruleset の変更は人間ゲート。`gh api` の書き込みは hook も止める（ランナーの役のみ） |
| 6 | merge の選択を `config.json` に写す | 人が選ぶ | 選ぶのはチーム。AI が `true` にしない |
| 7 | 点検（読むだけ） | AI 可 | 何も変えない |
| 8 | `nightly.sh`・`launchd.plist`・`launchctl` | 人 | 起こす仕組みは最後 |

### 2. merge の選び方（Vision §2・§5：チームごとに選べる）
| 選択 | `merge.auto` | main の ruleset | ランナーがすること |
|---|---|---|---|
| 人が押す（初期値） | `false` または無し | あってもなくても | 機械判定を通った PR を作り `loop:human` に積む。必須チェックは待たない。人が緑を見て merge |
| 自動 | `true`（真偽値のみ。`"true"`・`1` は数えない） | PR 必須・必須チェックあり・承認0 が**全部**あるときだけ | 必須チェックを全部待ち、緑なら merge（`merge.method` は `squash` が初期値） |
- ruleset が欠けた状態で `true` を選んでも、ランナーは自動 merge しない（`protected_main` が偽になる）。実物（`runner.py` `read_rules`・`auto_merge`）の挙動で、守る側に倒れている。
- 「自動」を選ぶと、main への merge は人間ゲートではなくなる（Vision §5：チームが自動を選び、PR 必須と必須チェックで守られた main にランナーが入れる場合を除く）。だから `setup` は、選ぶ前に「何が人の手を離れるか」を見せる（言い方は未決 5）。

### 3. 入れたあとの点検の出力
- `--doctor`（#109）が点検1つにつき1行 `ok`／`ng`／`unknown` を出す。全部 `ok` のときだけ exit 0。何も変えない。

## Data / API Contract
- `loop/config.json`（`templates/config.json`）：`repo`・`base`・`tries_per_issue`・`consecutive_isolated_max`・`usage_wait_minutes`・`setup`・`check`・`merge{auto,method}`。この spec が責任を持つのは `repo`・`base`・`merge`（導入のときに決める物）。ほかは 002 が持つ。
- `templates/ruleset.json`：名前 `loop-main`・`enforcement: active`・対象 `~DEFAULT_BRANCH`・ルール4つ（`deletion`・`non_fast_forward`・`pull_request`〔承認0〕・`required_status_checks`〔`check`・`e2e`・`loop-guard`・`strict_required_status_checks_policy: true`〕）。入れ方：`gh api repos/OWNER/REPO/rulesets -X POST --input templates/ruleset.json`。
- ランナーが main を「守られている」と見る条件（実物 `read_rules`）：`required_status_checks` に context が1つ以上、かつ `pull_request` がある、かつ承認数がすべて 0。見るのは `gh api repos/{slug}/rules/branches/{base}`（読むだけ）。
- CI の job 名と ruleset の `context` は**文字列で一致**させる（`check`・`e2e`・`loop-guard`）。
- チームのリポジトリの `loop/`（`config.json`・`ci-guard.sh`・`nightly.sh`）は、プラグインの更新では自動で変わらない（写しは古くなる。#109 の動機）。

## Integration Conditions
- 001（役割ごとの柵）の hook は出荷時 off。この spec の手順は、001 の有効化（`~/.claude` の設定の編集）を**含まない**。
- 001 は `.github/` への書き込みを Middle だけに許す。導入で CI の job（`.github/workflows/`）を足すのは、Middle の作業か人の作業。Member（実装役）が足す形にしない（未決 6）。
- bml-loop の hook（`guard.py`）は `gh api` の書き込みと `gh ruleset` を止めるが、`LOOP_ROLE` があるときだけ。対話のセッションで AI が ruleset を入れるのを止めるのは hook ではなく、**この spec の手順の「ruleset は人だけ」**と GitHub の権限。hook を唯一の柵にしない。
- ランナー（002）は merge の前に毎回 ruleset を読み直す。あとで ruleset が外れたら自動 merge は止まる。
- 夜の起動は、`nightly.sh` が `--live` を付けて `runner.py` を呼ぶ。`--live` が無いとドライランで何も変えない（#12）。
- このリポジトリ自身の ruleset（`plugins-main`・`plugin-ci`・Issue #2）と、顧客に配る `loop-main`（`check`・`e2e`・`loop-guard`）は別物。混ぜない。
- 003（取り返せない操作の柵）が「ruleset の変更」を止める範囲と、この spec の「人だけが入れる」は同じ向き。003 の側を変えても、この手順は変わらない。

## Out of Scope
- 配布・版・マーケットプレイスのコマンド名・スキル名：010。この spec は、いまある形（`axsc-me-bml-loop@axsc-me-plugins --scope project`・`setup`）を書き写すだけで、変えない。
- SaaS の GitHub 接続・メタ情報の送り方：009。
- ループ本体の挙動（Issue の取り方・役の起こし方・機械判定）：002。この spec が決めた設定を 002 が読む。
- 取り返せない操作を止める柵の中身（`guard.py`・001 の hook）：003・001。
- Issue の書き方：005。証拠の束と NSM：006。
- 有効化そのもの（`~/.claude` の設定の編集・`launchctl`）：AI は書かず、手順を示すだけ。
- ruleset の「例外で通れる人（bypass）」を組織としてどう運用するか。
- Windows・Linux の夜の起動（いまは macOS の launchd だけ）。
- 防御としての強さ。事故防止の柵であり、悪意ある迂回は止めない。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
依存の順に並べる。0 は調べる作業（Function ではなく、1〜3 の前提）。
0. 実機で確かめる：未決 1・2・3。使い捨てのテスト用リポジトリ（loop-engineering-test）で、`bypass_actors` の既定・`~DEFAULT_BRANCH`・必須チェックが未実行のときの挙動を確かめる。
1. **導入の順番の確定（`skills/setup` の書き直し）**：上の表のとおりに並べ替え、「必須チェックを一度走らせてから ruleset」「ruleset は人だけ」を明記する。新規。
2. **merge の選択を聞く手順**：`setup` が人に聞き、`merge.auto` に写す。初期値 `false`。AI が単独で `true` にしない。新規。依存：1。
3. **`templates/ruleset.json` の機械での固定**：ルール4つ・必須チェック3つ・承認 0 をテストで固定する。`config.json` の `merge.auto` 初期 `false` は Issue #12 AC3（CLOSED）で足りているので、新規は `ruleset.json` だけ。
4. **導入後の点検 `--doctor`**：既存 Issue **#109**（OPEN）。起動口・予定のファイル・main の ruleset・STOP の札。この範囲は新しい Function にしない。
5. **点検の拡張：必須チェック名の一致**：ruleset の `context` と CI に実在する job 名の一致、`loop-guard` が必須に入っているかを `--doctor` に足す。#109 の AC に無いので新規。依存：#109。
6. **夜の起動口の置き方**：`nightly.sh`・`launchd.plist` を `setup` の手順に足す（写し先・`__REPO__` の置き換え・`launchctl` は人）。いまの `setup` に無い。新規。依存：1。
7. **戻す手順**：ruleset を外す・`loop:*` ラベルを消す・STOP の札・プラグインを外す、を人の手順として書く。新規。依存：1。
- 既存で足りている物：#2（このリポジトリ自身の ruleset）・#12（安全側の初期設定）・#60（ドライランが信用の確かめを走らせる）。いずれも CLOSED。

## 未決（要HJ）
1. 顧客のリポジトリで、ruleset に `bypass_actors` を書かないとき、例外で通れる人がいないか。Issue #2 AC5 は「bypass なし」を求めたが、`templates/ruleset.json` は `bypass_actors` を持たない。確かめ方：テスト用リポジトリに `loop-main` を入れ、`gh api repos/OWNER/REPO/rulesets/ID` の `bypass_actors` を読む。
2. `conditions.ref_name.include` は `~DEFAULT_BRANCH`、`config.json` の `base` は `main` 固定。既定のブランチが `main` でないリポジトリでは食い違う。確かめ方：既定が `master` のテスト用リポジトリでドライランと `--doctor` を走らせる。対象を `main` に限るか。
3. 必須チェックが一度も走っていない状態で ruleset を入れると、本当に何も merge できなくなるか。Issue #2 は「なる」と書くが、再現の記録が無い。確かめ方：テスト用リポジトリで再現し、結果を `setup` に書く。
4. ランナーが「守られている」と見る条件は、必須チェックが**1つでもあれば**よく、`check`・`e2e`・`loop-guard` の3つを求めない（実物 `read_rules`）。3つを求める形に厳しくするか（厳しくすると、チェック名を変えたチームは自動 merge できなくなる）。
5. 「自動」を選ぶとき、`setup` はどこまで人に確認させるか（説明を見せて人が答える形か、人が `merge.auto` を自分で書く形か）。AI が `true` を書く形は、Vision の「人間ゲート」に反しないか。
6. `setup` は CI の job（`.github/workflows/`）を AI が書いてよいか。001 では `.github/` は Middle だけ。導入を案内する Claude を Middle と見てよいか。
7. 承認の数を 0 に固定するのは、チームにとって緩すぎないか（ランナーが merge する条件でもある）。承認が要るチームは「人が押す」を選ぶ、で足りるか。
8. 複数のアプリがあるリポジトリ（`ci-guard.sh` の `APP_DIR`）の導入手順を BML#1 に入れるか。

## Internal Design
- 実行コードはほとんど増やさない。中心は `skills/setup/SKILL.md` の書き直しと、`templates/` の機械での固定。点検の拡張だけ `runner.py` に足す（`--doctor` は #109 のとおり、`read_rules` の判断を使い回す）。
- `setup` skill は「案内」であって、設定を黙って書き換える物ではない：ruleset・ラベル作成・`launchctl` は、人が実行するコマンドを示すか、人の明示の許可を得てから行う。
- ruleset の入れ方は `gh api … --input templates/ruleset.json` のまま。`~DEFAULT_BRANCH` を使うので、ファイルの書き換えは不要。
- 偽物のループを作らない：点検は、`gh api` で実物の ruleset を読んだ結果で判定する（SKILL.md の文章を読んで「ok」としない）。

## Error Handling
- GitHub を読めない（認証・権限・ネット）→ 点検は `unknown`。`ok` にしない（#109 AC4）。
- ruleset が無い・承認が要る・必須チェックが無い → 自動 merge は不可。PR まで作って `loop:human` に積む（実物の挙動。エラーにはしない）。
- `merge.auto` が真偽値の `true` 以外 → 人が押す側に倒す。
- `templates/` の写しが古い（`--live` が無い・古い名前）→ `--doctor` が `ng` と言う。直すのは人。
- ruleset の POST が失敗（権限不足）→ 人に権限の確認を頼む。別の道具で迂回しない。

## Unit Test Conditions
- `templates/ruleset.json`：`rules` の type の集合が `deletion`・`non_fast_forward`・`pull_request`・`required_status_checks` の4つちょうど。`required_approving_review_count` が 0。`context` が `check`・`e2e`・`loop-guard` の3つ。`enforcement` が `active`。
- `templates/config.json`：`merge.auto` が真偽値の `false`。`merge.method` が `squash`。
- 自動 merge の判定：`merge.auto=true` かつ ruleset に PR 必須・必須チェック1つ以上・承認0 → 可。`merge.auto="true"`（文字列）・`1`・キー無し → 不可。ruleset が空 → 不可。承認数が 1 → 不可。（既存の `test_safe_defaults*.py` で足りない分だけ足す。）
- `skills/setup/SKILL.md`：手順の並びで「必須チェックを一度走らせる」の行が ruleset の行より前にあること。ruleset の行に「人」の文言があること。`merge.auto` を `true` にする指示が、人の答えを待たない手順に無いこと。（文字列の並びの検査）
- `--doctor`：#109 の AC1〜AC7 のとおり。拡張：ruleset の `context` に CI に実在しない名前があれば `ng`。`loop-guard` が必須に無ければ `ng`。GitHub を読めなければ `unknown`。
- `--doctor` は、`gh api` の書き込み・`launchctl`・ラベル変更を一切呼ばないこと（偽物の `gh` と `launchctl` で呼び出しを記録し、書き込みが0件）。
- 点検の `ok` は、偽物の GitHub が返した ruleset の内容から決まること（同じ SKILL.md で、偽物の ruleset だけを変えると結果が変わる）。
- 結合：ruleset 無しで `merge.auto=true` のとき、ランナーが PR を作って止まる（merge の呼び出しが0件）こと。

## Issue Readiness Check
- [x] 導入の7手順が `skills/setup` に実在する
- [x] `templates/` 5本が実在し、`ruleset.json` と `config.json` の中身を確かめた
- [x] merge の自動／人の条件が `runner.py` の `read_rules`・`auto_merge` に実在する
- [x] 既存 Issue（#2・#12・#60 は CLOSED、#109 は OPEN）を確かめた
- [x] 配布・版・コマンド名は 010、SaaS 接続は 009 の範囲と分けた
- [ ] 導入の順番（上の表）のぴいすけの確認
- [ ] 未決 1〜3（実機で確かめる物）
- [ ] 未決 4〜8（設計の決め：ぴいすけ）
- [ ] BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）は未決のまま
