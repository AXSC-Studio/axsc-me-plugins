# 001-guard-chat-roles

## Purpose
チャット名の役割タグ（【Top】【Middle】【Member】）を、いまは付けているだけで、Member が Top 専用の操作をしても通ってしまう。タグをきっかけに、役割ごとに使えない道具を PreToolUse の hook で確定的に止める（役割ごとの柵＝chat-role-guard）。
- 守りたいこと：ミドルアップダウンの分担を、AI の自覚ではなく仕組みで守る。Top はビジョンに専念して開発の現場に入らない。Middle は決めて指示する（spec も Middle の Build が書く）。Member は手を動かす。本流への反映は Top だけ。
- 位置づけ：**第一の柵**。hook は切れる（プラグインを切る・hook を飛ばす）ので、唯一の柵にしない。第二の柵は GitHub の ruleset と必須チェック（main への直 push・merge を GitHub 側で止める）。
- 元：`_admin/chat-role-guard`（guard.py・test_guard.py・roles.json・hooks/hooks.json・.claude-plugin/）。いまは【Middle】だけを見て注意を添えるだけ（`mode: warn`）で、どこにも未登録。テスト9件は通る。これを、3役すべてを見て止められる形に作り直す。

## User Flow
1. ぴいすけが、チャットに役割タグ付きの名前を付ける（例：`├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins`）。
2. チャットが道具を呼ぶ → hook が会話記録の最後の `custom-title` から役割を読む。
3. 役割に許されない道具なら、`block` では exit 2 で止め、理由と渡し先（どの役に頼むか）を AI に返す。`warn` では止めずに注意を添える。
4. 許される道具、または判定できないときは、そのまま通す（柵の不具合で全チャットを止めない）。
5. 出荷時は **off**（何も言わず通す）。ぴいすけが自分で warn → block と段階を上げる（チュートリアルで少しずつ慣らす）。
6. 有効化する（`~/.claude/settings.json` は AI が書けない。手順は実装の最後に示すだけ）。

## Screen / External Design
画面は無い。外から見えるのは、次の3つ。

### 権限（ぴいすけ確定。2026-12-09）
**1. 操作は役割で決める**
| 操作 | Top | Middle | Member |
|---|---|---|---|
| チャットを開く・他のチャットを動かす（`start_session`・`hand_off`・stop・archive・delete） | ○ | ○ | ✗ |
| チャット間のメッセージ送信（SendMessage） | ○ | ○ | ○（ただし Top あては ✗。Middle を飛ばさない） |
| main への push・マージ・デプロイ | ○ | ✗ | ✗ |
| タグの付け替え（役割を変える・消す） | ○ | ✗ | ✗ |
| 定期タスクの作成・変更 | ○ | ✗ | ✗ |
| 外への書き込み：見える化（自分の Artifact・ホワイトボード・資料の作成と公開） | ○ | ○ | ○ |
| 外への書き込み：外の人・サービスへの送信と書き込み（Slack・Gmail・freee・HubSpot・Drive など。ブラウザや端末への入力も） | ✗ | ✗ | ○ |
| メモリー・計画・scratchpad・共有メモ（`side-session-notes`）への書き込み | ○ | ○ | ○ |
| ccd_ の自分用の道具（update_plan・wrap_up・タイトル・画面・PR など） | ○ | ○ | ○ |
| サブエージェントの起動（`Agent`） | ○ | ○ | ○ |

**2. ファイル編集は場所で決める（案B・ぴいすけ確定）**
| 場所 | Top | Middle | Member |
|---|---|---|---|
| `specs/`・`docs/`・計画（守る場所） | ✗ | ○ | ✗ |
| Vision Install（Issue #1 など） | ✗ | 専用のみ | ✗ |
| デザインシステム | ✗ | 専用のみ | ✗ |
| 上のどれでもない場所（コード・テストなど） | ✗ | ✗ | ○ |

- 「専用のみ」＝決まった専用チャットだけ（Top の指示つき）。固定指定（`sessions`）で決める。plugin の Vision Install は、axsc-me 本体の専用 Middle が書く（別フォルダ）。通常のプロダクトは同じフォルダの中にある。
- Member の書ける場所は「**守る場所以外ぜんぶ**」（案ア）。その spec と関係なさそうなファイルは、止めずに**注意だけ**（warn）出す（案C は、注意が当たると分かってから）。
- `docs/bml/`（最上位の台帳）を Top だけが書ける、は bml_gate がすでに守っている決まり。二重にすると食い違うので、この柵の表には入れない（bml_gate を移す別の spec で扱う）。この柵の Top は、ファイル編集なし。
- 守る場所の一覧（確定）：`specs/`・`docs/`・`.github/`・`.claude/`。足りない物は実装のときに足す。
- タグなしは Member として扱う。

### 止めたときの返答
- 理由の文（例：「【Member】は Top に直接送れません。Middle を通してください。（chat-role-guard）」）を標準エラーに出し、exit 2。`warn` のときは `additionalContext` で注意を添える（`permissionDecision` は付けない。付けると承認の確認を飛ばしてしまう）。

## Data / API Contract
- 入力（hook の標準入力）：`session_id`・`transcript_path`・`tool_name`・`tool_input`・`agent_id`（サブエージェントのとき）・`scratchpad_dir`。
- 役割の決め方（上が優先）：
  1. 設定の `sessions[<session_id>]` の固定指定
  2. 会話記録の最後の `custom-title`。先頭の印（`[✓]`・`├`・`↻`・`⚒︎`＝U+2692＋U+FE0E など）を飛ばしたあとの、最初の `【Top|Middle|Member】`。名前の途中にある【Top】は読まない。
  3. 決められない・タグなし → **Member**
- 設定：決まり（権限の表・守る場所の一覧）はプラグインの中のファイル。スイッチは手元の `~/.claude` の下のファイル（例：`~/.claude/chat-role-guard.json`。決定済み）。内容は `{"mode": "off|warn|block", "sessions": {}, "top_sessions": []}`。**設定が無い・壊れている → off（何も言わず通す）**。
- タグの付け替え：`set_session_title` の新しい題名の役割タグが今の役割と同じなら通す（`[✓]` の付け外し・「┊フォルダ名」の付与ができる）。役割を変える・消すときは Top だけ。
- 出力：通す＝exit 0（標準出力なし、または `additionalContext`）／止める＝exit 2＋標準エラーに理由。

## Integration Conditions
- `plugins/axsc-me-bml-loop` の hook（`hooks/guard.py`）と同じ操作に両方が反応しても、どちらかが止めれば止まる（同じイベントの hook は並列に走り、1つでも exit 2 なら止まる）。bml-loop の hook は `LOOP_ROLE` があるときだけ働くので、ふだんの対話チャットには効かず、この柵と重ならない。
- ランナーが起こすループの役（アナリー・アキト・オーディン）にはチャット名が無く、「タグなし＝Member」になる。Member に許す範囲が、bml-loop の役ごとの範囲より広くならないこと（広い分は bml-loop の hook が止める）。
- サブエージェントは親の役割を引き継ぐ（`agent_id` があっても、親の会話記録で判定する）。ただし、サブエージェントのイベントの `transcript_path` が親の会話記録を指すかは未確認。実機の入力を1件採って確かめることを、Function 1 の前提にする。
- Member から Top への直接連絡を止めるには、宛先が Top かを見分ける必要がある。宛先が名前（`【Top】…`）か、`top_sessions` の ID に当たるときだけ止める。見分けられないときは通す。

## Out of Scope
- マシンを守る柵（downloads-guard・config-guard・junk-guard）。これらは上流のまま、ここに入れない。
- bml_gate（各リポジトリの柵）の移し替え。別の spec で扱う。
- Bash でのファイル書き込み（`sed -i`・リダイレクトなど）の検出。見るのは push・merge・デプロイだけ（bml-loop の hook にも同じ限界がある）。
- Issue に結びつくファイルだけを Member に許す案C。まず注意だけ（warn）で試し、当たりが多ければ別の spec にする。
- 有効化そのもの（`~/.claude/settings.json` の編集）。AI は書かず、手順を示すだけ。
- 防御としての強さ。事故防止の柵であり、悪意ある迂回は止めない。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
1. 役割の判定：会話記録の最後の `custom-title` から3役を読む（印つきの名前に対応。タグなし＝Member。固定指定が優先）。前提：実機のイベントを1件採り、`transcript_path`（サブエージェント）と `scratchpad_dir` の中身を確かめる。会話記録は末尾から読む（大きい記録で遅くならない）。
2. ファイル編集を場所で止める：Write・Edit・MultiEdit・NotebookEdit を、権限の表 2 のとおりに止める。メモリー・計画・scratchpad は全員可。
3. 外への書き込みを止める：外の人・サービスへの送信と書き込み（外へ書く MCP とブラウザ・端末の入力）を、Top と Middle で止める。見える化（自分の Artifact・ホワイトボード・資料）は全員可。個々の道具の仕分け表は実装で作り、Unit Test で固定する。
4. チャットを開く・動かす・連絡：`start_session`・`hand_off`・stop・archive・delete は Top と Middle だけ。SendMessage は全員可（Member → Top は止める）。
5. main への push・マージ・デプロイ（Bash）を、Top 以外で止める（feature ブランチの push は可）。
6. タグの付け替え（役割を変えるとき）と定期タスク（`CronCreate`・`CronDelete`・`RemoteTrigger`・`ScheduleWakeup`・`mcp__scheduled-tasks__*`）を Top だけにする。
7. 段階（off・warn・block）と設定：設定が無い・壊れている＝off、判定に失敗したら通す（フェイルオープン）。設定の置き場所は未決 008。
8. 段階導入のチュートリアル：「いまの段階」「次の段階に進む手順」「戻す手順」を示す。止めた理由の文に、役割と渡し先を必ず含める。段階を自動で進めることはしない。形は未決 009。
9. bml-loop の `hooks/hooks.json` に2本目の hook を足す（別の matcher・別ファイル）。
10. 有効化の手順書（`~/.claude/settings.json` はぴいすけが編集）。

## 未決（要HJ）
- 008：（決定済み。下の「決定済み」を見る。残る確認：顧客の `~/.claude` をプラグインが読むだけで済むこと）
- 009：（決定済み。skill と README の両方）
- 010：（決定済み。下の「決定済み」を見る）
- 011：（決定済み。表から外す）
- 012：（決定済み。個々の道具の仕分け表は実装で作る）
- 013：Bash の「いまのブランチが main か」は、hook が `cwd` で git を呼んで調べる。失敗したときは、既存の方針（判定に失敗したら通す）のとおり通す案。
- 014：Member → Top の宛先の見分け方（名前か ID か）を、実機の SendMessage で確かめる。

### 決定済み（ぴいすけ指示 2026-12-09）
- 設定は2つに分ける。「何を止めるか」の決まり（権限の表・守る場所の一覧）は axsc-me-plugins に置き、PR とレビューで管理する。スイッチ（off／warn／block）と、専用チャット・Top の ID の一覧は、手元の `~/.claude` の下のファイルに置く（ぴいすけが手で書く。AI は書けない）。
- このプラグインは `~/.claude` に**書かない**（読むだけ）。顧客に配るとき、外部のプラグインが顧客の設定を書き換えることはしない。skill は書き方を示すだけ。
- チュートリアルは skill と README の両方。skill は「いまの段階」「次の段階に進む手順」「戻す手順」を案内する。
- `docs/bml/` の行は、この柵の表に入れない（bml_gate が守っている）。
- 外への書き込みは種類で分ける。見える化（自分の Artifact・ホワイトボード・資料）は全員可。外の人・サービスへの送信と書き込みは Member だけ。
- 守る場所の一覧：`specs/`・`docs/`・`.github/`・`.claude/`。
- Bash のデプロイ系：bml-loop と同じ（vercel・netlify・firebase・wrangler・flyctl・heroku・supabase）＋ `npm publish`・`gh release`。
- 入れる先：`plugins/axsc-me-bml-loop` の中。理由：マーケットプレイスの中のプラグインは、利用者がプラグインごとに `/plugin install <名前>@<マーケットプレイス>` を実行する必要がある（公式の Install and manage plugins／Plugin dependencies で確認。束ね用プラグインや dependencies を使えば1回にできるが、プラグインを増やす手間は残る）。1つのプラグインの `hooks/hooks.json` には、同じ PreToolUse に matcher の違う hook を複数並べられ（公式 Hooks reference）、並列に走って、1つでも exit 2 なら止まる。
- 出荷時はオフ。顧客の対話チャット（タグなし）が Member 扱いで main への push を止められないようにする。設定が無い・壊れている＝off。
- spec を書くのは Middle（Build）。Top はビジョンに専念し、開発の現場に入らない。
- ファイル編集は案B（役割 × 場所）。Member は「守る場所以外ぜんぶ」（案ア）。関係なさそうなファイルは注意だけ。
- Bash は push・merge・デプロイだけ見る。Member の feature ブランチへの push は可。
- サブエージェントの起動（`Agent`）は「他へ指示」に数えない。
- タグなしは Member のまま。旧 `├ ↻ BML#` を Middle と見る救済は入れない。`block` にする前に、タグのないチャットの名前を棚卸しする。
- タグの付け替えと定期タスクは Top だけ。ただしタグは、同じ役割なら通す。
- SendMessage は全員可。Member から Top への直接連絡だけ止める（Middle を飛ばさない）。
- ccd_ の道具は、他のチャットを動かす物（`start_session`・`hand_off`・stop・archive・delete）だけ止める。自分用の道具は全員可。

## Internal Design
- 1 ファイル（例：`hooks/chat_role_guard.py`）＋設定＋テスト。標準ライブラリだけ。`python3 -I` で呼ぶ。bml-loop の `guard.py`（897行）には手を入れない。
- 流れ：標準入力を読む → 設定が off なら即通す → 道具を「分類」にする → 役割を決める → 権限の表で引く → 止める・注意・通す。
- 分類と権限の表は辞書で持ち、コードに if を並べない。表を変えるだけで権限が変わる。
- 元の guard.py から引き継ぐ：`last_title`・`allowed_path`（メモリー・計画・scratchpad。`..` を実パスにして確かめる）・`EXTERNAL_WRITE`・ブラウザ入力・フェイルオープン・`warn` で `permissionDecision` を付けないこと。
- 入れる先：`plugins/axsc-me-bml-loop/hooks/hooks.json` の PreToolUse に、いまの hook（`Bash|Read|Write|Edit|MultiEdit|NotebookEdit`、LOOP_ROLE 用）とは別の matcher のエントリを足す。コマンドは `python3 -I "${CLAUDE_PLUGIN_ROOT}/hooks/chat_role_guard.py"`。matcher は `Bash|Write|Edit|MultiEdit|NotebookEdit|SendMessage|CronCreate|CronDelete|RemoteTrigger|ScheduleWakeup|mcp__.*`。bml-loop の hook の `timeout` は 10 秒なので、同じくらいを目安にする。
- 入力に `transcript_path`・`session_id`・`scratchpad_dir` があること、`agent_id` はサブエージェントの中でだけ入ることは、公式の Hooks reference で確認済み（PreToolUse 固有の項目の完全な一覧は未確認）。
- 直すところ：元は `├ ↻` の後ろの `【` しか読まず、`├ ⚒︎【Middle】…` の名前で役割が決まらない。印を飛ばす形にする。

## Error Handling
- 標準入力が壊れている・会話記録が読めない・設定が壊れている → 通す（標準エラーに「判定できないので通します」）。柵の不具合で全チャットを止めない（bml-loop の hook は逆に止める側に倒すが、あちらは役が付いたランナーの中だけ）。
- 役割が決まらない → Member として扱う（タグなし）。これは「決める」であって失敗ではない。

## Unit Test Conditions
- 役割：実物の名前（`├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins`・`↻【Top】BML#1┊…`・`[✓]【Member】…`）から3役を読み、最後の `custom-title` が勝つこと。固定指定が勝つこと。タグなし・`Middle ware refactor`・名前の途中の【Top】は Member。
- 権限の表 1 の全マス：3役 × 各操作で、表のとおり通る／止まる。
- 権限の表 2 の全マス：3役 × 各場所（`specs/`・`docs/`・`.github/`・Vision・デザインシステム・`docs/bml/`・コード）で、表のとおり通る／止まる。専用の固定指定のチャットだけが「専用のみ」の場所に書けること。
- 書き込みの許可の場所：メモリー・計画・scratchpad・side-session-notes は全員可。`..` や別の `.claude/projects/` で外へ出る道は止まる。
- Member が守る場所の外で「その spec と関係なさそうなファイル」を触ったとき、止めずに注意だけ出ること。
- SendMessage：Member → Middle は通り、Member → Top（`【Top】…` の名前・`top_sessions` の ID）は止まること。宛先を見分けられないときは通ること。
- ccd_：`update_plan`・`wrap_up`・`mark_chapter`・画面・PR の道具は全員が通り、`start_session`・`hand_off`・stop・archive・delete は Member で止まること。
- タグ：同じ役割のタグで `[✓]` を付ける・「┊フォルダ名」を付ける→通る。【Member】→【Top】・タグを消す→止まる（Top 以外）。
- 定期タスク：`CronCreate`・`CronDelete`・`RemoteTrigger`・`ScheduleWakeup`・`mcp__scheduled-tasks__*` が Top 以外で止まること。
- 外への書き込みの MCP：`slack_send`・`create`・`manage_`・`freee_api_post`・`freee_api_bulk_write`・`freee_file_upload`・`reply_comment`・`slack_add_reaction`・`run_in_terminal`・computer-use の `app_type` などが、Top と Middle で止まり Member で通ること。自分の Artifact・ホワイトボード・資料の作成と公開は全員が通ること。取得系・`ccd_` 系・`visualize` は通ること。
- ブラウザ：スクリーンショットは通り、type/key・form_input・batch の中の入力は止まる。
- Bash：`git push origin main`・`git push origin HEAD:main`・`feature:main`・`+main`・`refs/heads/main`・`-f`・`--force`・`--all`・`--mirror`・`git -C dir push`・`cd x && git push`・`gh pr merge`・`gh pr merge --auto`・`gh api …/merge`・現在のブランチが main の `git push`／`git merge`・デプロイ系 CLI は Top 以外で止まり、feature ブランチの push・ふつうの `git status` などは通ること。
- 段階：off は何も言わずに通す。`warn` は止めず `permissionDecision` を付けない。`block` は exit 2 で理由を返す。設定が無い・壊れている＝off。
- 壊れた入力・読めない会話記録・壊れた設定は通ること。
- 大きい会話記録（数 MB）でも、timeout（10 秒）に収まること（末尾から読む）。
- サブエージェント（`agent_id` あり）が親の役割で判定されること（実機の入力で確かめた形で）。
- bml-loop の hook と同時のとき：実際には2つのスクリプトを別々に呼んで、結果の AND を取る形で試す。`LOOP_ROLE` ありのランナーの役で、どちらが止めても止まること。

## Issue Readiness Check
- [x] 権限の表 1・2 がぴいすけに確定済み（2026-12-09）
- [x] 入れる先は bml-loop の中・出荷時オフ・設定が無い＝off
- [x] spec を書くのは Middle
- [x] Bash の見る範囲・Member の feature ブランチの push・`Agent` の扱い・タグなしの扱い
- [x] SendMessage（Member → Top だけ止める）・ccd_ の分類・タグの付け替え（同じ役割なら通す）
- [x] 役割の読み方（最後の `custom-title`）と元の実装・テスト9件がある
- [x] 設定の置き場所：決まりは axsc-me-plugins、スイッチと ID は手元の `~/.claude`（プラグインは書かない）
- [x] チュートリアルは skill と README の両方
- [x] 守る場所の一覧（`specs/`・`docs/`・`.github/`・`.claude/`）
- [x] `docs/bml/` は表から外す（bml_gate に任せる）
- [x] 外への書き込みは種類で分ける（個々の道具の仕分け表は実装で作る）
- [x] デプロイ系 CLI の一覧（bml-loop と同じ＋ `npm publish`・`gh release`）
- [ ] 「いまのブランチが main か」の調べ方と、失敗したときの扱い：未決 013
- [ ] Member → Top の宛先の見分け方（実機で確かめる）：未決 014
- [ ] 有効化の手順（`~/.claude/settings.json` はぴいすけが編集）：実装の最後に示す
