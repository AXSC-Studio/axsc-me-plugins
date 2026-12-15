# 001-guard-chat-roles

## Purpose
チャット名の役割タグ（【Top】【Middle】【Member】）を、いまは付けているだけで、Member が Top 専用の操作をしても通ってしまう。タグをきっかけに、役割ごとに使えない道具を PreToolUse の hook で確定的に止める（役割ごとの柵＝chat-role-guard）。
- 守りたいこと：ミドルアップダウンの分担を、AI の自覚ではなく仕組みで守る。Top はビジョンに専念して開発の現場に入らない。Middle は決めて指示する（spec も Middle の Build が書く）。Member は手を動かす。本流への反映は Top だけ。
- 位置づけ：**第一の柵**。hook は切れる（プラグインを切る・hook を飛ばす）ので、唯一の柵にしない。第二の柵は GitHub の ruleset と必須チェック（main への直 push・merge を GitHub 側で止める）。
- 元：`_admin/chat-role-guard`（guard.py・test_guard.py・roles.json・hooks/hooks.json・.claude-plugin/）。いまは【Middle】だけを見て注意を添えるだけ（`mode: warn`）で、どこにも未登録。テスト9件は通る。これを、3役すべてを見て止められる形に作り直す。
- この spec は BML#1 の Build。現段階で作れる最高の水準で、決められることは決め、決められないこと（実機で確かめる物）は前提の調査にする。

## User Flow
1. ぴいすけが、チャットに役割タグ付きの名前を付ける（例：`├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins`）。
2. チャットが道具を呼ぶ → hook が会話記録から役割を読む。
3. 役割に許されない道具なら、`block` では exit 2 で止め、理由と渡し先（どの役に頼むか）を AI に返す。`warn` では止めずに注意を添える。
4. 許される道具、または判定できないときは、そのまま通す（柵の不具合で全チャットを止めない）。
5. 出荷時は **off**（何も言わず通す）。ぴいすけが自分で warn → block と段階を上げる（チュートリアルで少しずつ慣らす）。
6. 有効化する（`~/.claude/settings.json` は AI が書けない。手順は実装の最後に示すだけ）。

## Screen / External Design
画面は無い。外から見えるのは、次の3つ。

### 権限（ぴいすけ確定。2026-12-09）
**1. 操作は役割で決める**（△＝条件つき。下の注を見る）
| 操作 | Top | Middle | Member |
|---|---|---|---|
| チャットを開く・他のチャットを動かす（`start_session`・`hand_off`・stop・archive・delete・`clear_session`・`set_session_permission_mode`・`set_session_model`・`set_session_effort` など、他のチャットの設定を変える物） | ○ | ○ | ✗ |
| チャット間のメッセージ送信（SendMessage・`ccd_session_mgmt__send_message`） | ○ | ○ | △ |
| main への push・マージ・デプロイ | ○ | ✗ | ✗ |
| Bash（上の push・マージ・デプロイ以外のコマンド全部。読むだけの物も） | ✗ | ○ | ○ |
| チャット名のタグ（付け方は下の注） | ○ | △ | △ |
| 定期タスクの作成・変更・削除・実行（`CronCreate`・`CronDelete`・`RemoteTrigger`・`ScheduleWakeup`・`mcp__scheduled-tasks__` の create／update／delete／run）。一覧と実行履歴の読みは全員可 | ○ | ✗ | ✗ |
| 見える化：Artifact（ホワイトボード・資料・スライドなど）を**新しく作る**（`create_from_type`、slug なしの `publish_version`・`publish_files`） | ○ | ✗ | ✗ |
| 見える化：**今ある** Artifact の中身を書く・直す（slug ありの publish・`edit_version`・`db_write` など） | ○ | ○ | ○ |
| 外への書き込み：外の人・サービスへの送信と書き込み（Slack・Gmail・freee・HubSpot・Drive など。ブラウザ・端末・computer-use への入力も） | ✗ | ✗ | ○ |
| メモリー・計画（`~/.claude/plans`）・scratchpad・共有メモ（`side-session-notes`）への書き込み | ○ | ○ | ○ |
| ccd_ の自分用の道具（`update_plan`・`wrap_up`・`mark_chapter`・画面・PR など） | ○ | ○ | ○ |
| サブエージェント・ワークフローの起動（`Agent`・`Workflow`） | ✗ | ○ | ○ |

- SendMessage の△：Member から **Top への直接連絡だけ ✗**（Middle を飛ばさない）。`"parent"` は Middle なので通す。宛先は、名前が `【Top】` で始まる、または設定の `top_sessions`（`session_id` と `local_…` の両方の ID）に当たる物。見分けられないときは通す。
- チャット名のタグの付け方（ランク：Top ＞ Middle ＞ Member）：
  - **自分の名前**：役割タグは今のまま（`[✓]` の付け外し・「┊フォルダ名」の付与はできる）。役割を変える・消すのは Top だけ。（Middle が Member に下げると、ファイル編集が許されてしまう抜け道になるため。）
  - **他のチャット・新しいチャットの名前**（`set_session_title` の他の ID、`start_session`・`hand_off` の `title`）：自分より上の役割のタグは付けられない。Top は全部、Middle は【Middle】【Member】まで、Member は【Member】だけ。

**2. ファイル編集は場所で決める（案B・ぴいすけ確定）**
| 場所 | Top | Middle | Member |
|---|---|---|---|
| `specs/`・`docs/`・`.github/`・`.claude/`（守る場所。入れ子も含む） | ✗ | ○ | ✗ |
| Vision Install のファイル | ✗ | 専用のみ | ✗ |
| デザインシステムのフォルダ | ✗ | 専用のみ | ✗ |
| 上のどれでもない場所（コード・テストなど） | ✗ | ✗ | ○ |
| `docs/bml/` | この柵の対象外（常に通す。bml_gate が守る） | | |
| `~/.claude` の設定（`settings.json`・`chat-role-guard.json` など）。許す場所（plans・memory・side-session-notes・scratchpad）以外の `~/.claude` 全般 | ✗ | ✗ | ✗ |

- 「専用のみ」＝決まった専用チャットだけ（Top の指示つき）。手元のスイッチのファイルの `special`（`vision_install`・`design_system`、それぞれ ID の一覧）で決める。plugin の Vision Install は、axsc-me 本体の専用 Middle が書く（別フォルダ）。通常のプロダクトは同じフォルダの中にある。Vision Install と デザインシステムを指すパスは、決まりのファイルに書く（初期案：`docs/vision-install.md`・`**/design-system/**`）。Issue #1 を `gh` で書き換える操作は、ファイルではないので対象外（bml_gate が守る）。
- 守る場所は、git ルート（cwd の git ルート。worktree はその worktree のルート）から見て、**どの深さの `specs/`・`docs/`・`.github/`・`.claude/` も**守る（入れ子を含む。例：`plugins/x/docs/`）。足りない物は実装のときに足す。
- Member の書ける場所は「**守る場所以外ぜんぶ**」。ただし **git ルートの外のファイルを触ったときは、`block` のなかでも注意だけ**（その規則だけ warn。規則ごとの強さ `level` を決まりのファイルに持つ）。「その spec と関係なさそう」の判定は、hook の入力に Issue も spec も入らないので、案C（別の spec）に回す。
- `docs/bml/` は、bml_gate がすでに守っている決まり。二重にすると両方が AND で効いて誰も書けなくなるので、この柵は**触らず、常に通す**。
- この柵の Top は、ファイル編集なし。
- タグなしは Member として扱う。

### 止めたときの返答
- 理由の文（例：「【Member】は Top に直接送れません。Middle を通してください。（chat-role-guard）」）を標準エラーに出し、exit 2。`warn` のときは `additionalContext` で注意を添える（`permissionDecision` は付けない。付けると承認の確認を飛ばしてしまう）。

## Data / API Contract
- 入力（hook の標準入力）：`session_id`・`transcript_path`・`tool_name`・`tool_input`・`agent_id`（サブエージェントのとき）・`scratchpad_dir`・`cwd`。
- 役割の決め方（上が優先）：
  1. 設定の `sessions[<session_id>]` の固定指定
  2. 会話記録の最後の `custom-title`。先頭の印（`[✓]`・`├`・`↻`・`⚒︎`＝U+2692＋U+FE0E など）を飛ばしたあとの、最初の `【Top|Middle|Member】`。名前の途中にある【Top】は読まない。会話記録は**末尾から読む**（実物で、最後の `custom-title` は末尾から 113〜21,000 バイトの位置にあった）。見つからないときは全体を読む逃げ道を残す。
  3. 決められない・タグなし → **Member**
- サブエージェントの役割：サブエージェントの会話記録は別ファイル（`<プロジェクト>/<session_id>/subagents/agent-*.jsonl`）で、`custom-title` が入っていない。そのままだと Middle のサブエージェントが Member になり、権限が広がる。案1：`transcript_path` が `/subagents/` を含むときは、2つ上の `<session_id>.jsonl` を読む。案2：`<プロジェクト>/<session_id>/custom-title.json`（host が書く `{"customTitle":…,"by":"host"}`）を読む。どちらにするかは、Function 0（実機の採取）の結果で決める。
- 設定は2つ：
  - **決まり**（何を止めるか）：プラグインの中の、規則ごとの独立したデータファイル（`hooks/chat_role_rules/places.json`・`outside_writes.json`・`chat_ops.json`・`bash.json`・`titles.json`）。PR とレビューで管理する。規則ごとの強さ `level`（`block`／`warn`）もここ。
  - **スイッチ**：手元の `~/.claude/chat-role-guard.json`（ぴいすけが手で書く。このプラグインは**書かない**。読むだけ）。内容は `{"mode": "off|warn|block", "sessions": {}, "top_sessions": [], "special": {"vision_install": [], "design_system": []}}`。
  - **設定が無い・壊れている・`mode` が不正な値（例：`blok`）→ off（何も言わず通す）**。
  - テスト用に、どちらも環境変数で場所を変えられる（`CHAT_ROLE_GUARD_CONFIG`＝スイッチ、`CHAT_ROLE_GUARD_RULES`＝決まりのフォルダ）。
- `top_sessions` と `special` の ID：hook の `session_id`（会話記録の UUID）と、SendMessage の `to`（`local_…`）は別の種類。両方を受け取り、どちらでも当たるようにする。対応は Function 0 で確かめる。
- 出力：通す＝exit 0（標準出力なし、または `additionalContext`）／止める＝exit 2＋標準エラーに理由。

## Integration Conditions
- `plugins/axsc-me-bml-loop` の hook（`hooks/guard.py`）と同じ操作に両方が反応しても、どちらかが止めれば止まる（同じイベントの hook は並列に走り、1つでも exit 2 なら止まる）。bml-loop の hook は `LOOP_ROLE` があるときだけ働くので、ふだんの対話チャットには効かず、この柵と重ならない。
- ランナーが起こすループの役（アナリー・アキト・オーディン）にはチャット名が無く、「タグなし＝Member」になる。Member に許す範囲が、bml-loop の役ごとの範囲より広くならないこと（広い分は bml-loop の hook が止める）。
- bml_gate と同時に効いても、誰も書けない行き止まりを作らない（`docs/bml/` は常に通す）。
- Claude Code 本体は動かせないので、結合テストは、2つのスクリプトを別々に呼んで結果の AND を取る形にする。

## Out of Scope
- マシンを守る柵（downloads-guard・config-guard・junk-guard）。これらは上流のまま、ここに入れない。
- bml_gate（各リポジトリの柵）の移し替え。別の spec で扱う。
- Bash でのファイル書き込み（`sed -i`・リダイレクトなど）の検出。見るのは push・merge・デプロイだけ（bml-loop の hook にも同じ限界がある）。
- 「その spec と関係なさそうなファイル」の判定と、Issue に結びつくファイルだけを Member に許す案C。別の spec にする。
- Issue #1 など、`gh` での Vision Install の書き換え（bml_gate が守る）。
- 有効化そのもの（`~/.claude/settings.json` の編集）。AI は書かず、手順を示すだけ。
- 防御としての強さ。事故防止の柵であり、悪意ある迂回は止めない。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
依存の順に並べる。0 は調べる作業（Function ではなく、1・2 の前提）。
0. 実機の入力の採取：サブエージェントの `transcript_path`・`session_id`・フィールドの完全な一覧、`scratchpad_dir` が本当に入るか、SendMessage の `to` が `local_…` か名前か、`session_id` と `local_…` の対応を確かめる。案1：`claude -p --settings '<hook だけの JSON>'` を scratchpad で使い捨てに起動し、hook が標準入力を scratchpad のファイルに書くだけにする（`~/.claude/settings.json` は触らない）。デスクトップのセッションでしか入らない物は、案2：ぴいすけが使い捨ての hook を一時的に足して外す（手順だけ書く）。補助：`<プロジェクト>/<session_id>/custom-title.json` が会話記録の題名と一致するか。
1. 骨組み：設定2つの読み込み・`off`／`warn`／`block`・規則ごとの強さ・分類表（規則ごとのデータファイル）の読み込み・フェイルオープン・exit コード。
2. 役割の判定：最後の `custom-title` から3役を読む（印つきの名前に対応。タグなし＝Member。固定指定が優先。末尾から読む。サブエージェントは Function 0 の結果に従う）。
3. ファイル編集を場所で止める：Write・Edit・MultiEdit・NotebookEdit を、権限の表 2 のとおりに止める（守る場所・入れ子・git ルート・専用のみ・`~/.claude` 全員 ✗・`docs/bml/` は対象外・git ルートの外は注意だけ）。メモリー・計画・scratchpad・共有メモは全員可。
4a. 外への書き込みの仕分け表：MCP（Slack・Gmail・freee・HubSpot・Drive・Artifact など）を「見える化＝全員可」と「外の人・サービスへの送信＝Member だけ」に分ける。仕分け表は実機で試して作り、Unit Test で固定する。
4b. ブラウザ・端末・computer-use の入力：`form_input`・`computer` の type／key・`browser_batch` の中身・`run_in_terminal`・`app_type`／`app_click` などを、Top と Middle で止める。
5a. チャットを開く・他のチャットを動かす（ccd_）：権限の表 1 の1行目の道具を、Top と Middle だけにする。自分用の道具は全員可。
5b. SendMessage の Member → Top：宛先が Top のときだけ止める（Function 0 の結果に依存）。
6a. `git push`・`git merge` の解析：refspec（`HEAD:main`・`feature:main`・`+main`・`refs/heads/main`）・`-f`／`--force`・`--all`／`--mirror`・`git -C dir`・`cd x && git push`・現在のブランチが main の `git push`／`git merge`。現在のブランチは、hook が `cwd` で git を呼んで調べる（未決 013）。
6b. `gh pr merge`（`--auto` を含む）・`gh api …/merge`・デプロイ系 CLI（vercel・netlify・firebase・wrangler・flyctl・heroku・supabase）・`npm publish`・`gh release`。
7a. チャット名のタグ：権限の表 1 の注のとおり（自分の名前は役割そのまま、他と新規は自分以下）。
7b. 定期タスク：`CronCreate`・`CronDelete`・`RemoteTrigger`・`ScheduleWakeup`・`mcp__scheduled-tasks__` の create／update／delete／run を Top だけにする（一覧と実行履歴の読みは通す）。
8. bml-loop の `hooks/hooks.json` に2本目の hook を足す（別の matcher・別ファイル）。結合テスト（2つのスクリプトの AND）をここで。出荷時 off なので、骨組みと Function 2 が済めば先に入れても安全。
9. 段階導入のチュートリアル：skill と README の両方。「いまの段階」「次の段階に進む手順」「戻す手順」を示す。止めた理由の文に、役割と渡し先を必ず含める。段階を自動で進めることはしない。
10. 有効化の手順書（`~/.claude/settings.json` はぴいすけが編集）。

## 未決（要HJ）
- 013：Bash の「いまのブランチが main か」は、hook が `cwd` で git を呼んで調べる。失敗したときは、既存の方針（判定に失敗したら通す）のとおり通す案。
- 014：Member → Top の宛先の見分け方と、ID の種類の対応を、実機の SendMessage で確かめる（Function 0）。

### 決定済み（ぴいすけ指示 2026-12-15）
- Artifact を**新しく作るのは Top だけ**。中身を書く・直すのは全員。理由：まとめの図があちこちのチャットで生まれて散らばるのを止めるため。Middle・Member が新しく作ろうとしたら止め、「Top に作ってもらい、slug をもらって書く」と返す（ディベートで、「作る・直すのも Top だけ」案より採用）。
- Top は Bash を止める。通すのは main への push・マージ・デプロイのコマンドだけ。読むだけのコマンドも止める（Top は Read・Grep と Middle からの報告で読む）。
- Top は `Agent`・`Workflow` も止める（現場の作業と調べものは Middle・Member に渡す）。Middle・Member は今のまま使える。
- 全フォルダで `block` にする。順番は、Member が実機の採取（Function 0）→実装→テスト→PR、のあと、ぴいすけが有効化する。
- きっかけ（2026-12-15、axla-inc-marketing の Top）：Top が画像と動画を作り（Python の実行・ファイルの作成と編集）、Google ドライブにアップロードしてゴミ箱にも移し、台帳と README を直し、調べもののワークフローを起動した。どれも止まらなかった。

### 決定済み（ぴいすけ指示 2026-12-09）
- 入れる先：`plugins/axsc-me-bml-loop` の中。理由：マーケットプレイスの中のプラグインは、利用者がプラグインごとに `/plugin install <名前>@<マーケットプレイス>` を実行する必要がある（公式の Install and manage plugins／Plugin dependencies で確認。束ね用プラグインや dependencies を使えば1回にできるが、プラグインを増やす手間は残る）。1つのプラグインの `hooks/hooks.json` には、同じ PreToolUse に matcher の違う hook を複数並べられ（公式 Hooks reference）、並列に走って、1つでも exit 2 なら止まる。
- 出荷時はオフ。顧客の対話チャット（タグなし）が Member 扱いで main への push を止められないようにする。設定が無い・壊れている＝off。
- spec を書くのは Middle（Build）。Top はビジョンに専念し、開発の現場に入らない。
- ファイル編集は案B（役割 × 場所）。Member は「守る場所以外ぜんぶ」。git ルートの外は注意だけ。守る場所は入れ子も守る。
- Bash は push・merge・デプロイだけ見る。Member の feature ブランチへの push は可。デプロイ系は bml-loop と同じ（vercel・netlify・firebase・wrangler・flyctl・heroku・supabase）＋ `npm publish`・`gh release`。
- サブエージェントの起動（`Agent`）は「他へ指示」に数えない。※2026-12-15 に変更：Top は `Agent`・`Workflow` を止める。
- タグなしは Member のまま。旧 `├ ↻ BML#` を Middle と見る救済は入れない。`block` にする前に、タグのないチャットの名前を棚卸しする。
- 定期タスクは Top だけ。
- SendMessage は全員可。Member から Top への直接連絡だけ止める。
- ccd_ の道具は、他のチャットを動かす物だけ止める。自分用の道具は全員可。
- 外への書き込みは種類で分ける。見える化は全員可。外の人・サービスへの送信と書き込みは Member だけ。
- 守る場所の一覧：`specs/`・`docs/`・`.github/`・`.claude/`。
- 設定は2つに分ける。決まり（何を止めるか）は axsc-me-plugins に置き、PR とレビューで管理する。スイッチと、専用チャット・Top の ID の一覧は、手元の `~/.claude` の下のファイル。このプラグインは `~/.claude` に**書かない**（読むだけ）。顧客に配るとき、外部のプラグインが顧客の設定を書き換えることはしない。
- チュートリアルは skill と README の両方。
- `docs/bml/` は、この柵の対象外（bml_gate が守る）。
- チャット名のタグ：他と新規は自分より上の役割のタグを付けられない。自分の名前は役割そのまま（Top は変えられる）。※下の方は、ぴいすけの決定「自分より上の役割のタグは付けられない」を、Middle が Member に下げる抜け道を塞ぐ形に具体化した物。異論があれば直す。
- 決まりの分類表は、規則ごとの独立したデータファイルに分ける（Issue を並行して進めても衝突しない）。

## Internal Design
- 実行ファイル 1 本（`hooks/chat_role_guard.py`）＋決まりのデータファイル（規則ごと。上の Data／API を見る）＋テスト。標準ライブラリだけ。`python3 -I` で呼ぶ。bml-loop の `guard.py`（897行）には手を入れない。
- 流れ：標準入力を読む → スイッチが off なら即通す → 道具を「分類」にする（規則ごとのデータファイルで引く）→ 役割を決める → 権限の表で引く → 止める・注意・通す。
- 分類と権限の表は辞書（データファイル）で持ち、コードに if を並べない。表を変えるだけで権限が変わる。規則ごとの強さ `level` で、`block` のなかでも特定の規則だけ `warn` にできる。
- 元の guard.py から引き継ぐ：`last_title`（末尾から読む形に直す）・`allowed_path`（メモリー・計画・scratchpad・共有メモ。`..` を実パスにして確かめる）・`EXTERNAL_WRITE`（穴を直す）・ブラウザ入力・フェイルオープン・`warn` で `permissionDecision` を付けないこと。
- 入れる先：`plugins/axsc-me-bml-loop/hooks/hooks.json` の PreToolUse に、いまの hook（`Bash|Read|Write|Edit|MultiEdit|NotebookEdit`、LOOP_ROLE 用）とは別の matcher のエントリを足す。コマンドは `python3 -I "${CLAUDE_PLUGIN_ROOT}/hooks/chat_role_guard.py"`。matcher は `Bash|Write|Edit|MultiEdit|NotebookEdit|Agent|Task|Workflow|SendMessage|CronCreate|CronDelete|RemoteTrigger|ScheduleWakeup|mcp__.*`。`timeout` は bml-loop の hook と同じ 10 秒を目安にする。
- 入力に `transcript_path`・`session_id` があること、`agent_id` はサブエージェントの中でだけ入ることは、公式の Hooks reference で確認済み。`scratchpad_dir`・`cwd` が PreToolUse の入力に入るかは Function 0 で確かめる（入らないと、scratchpad への書き込みが止まる）。
- 直すところ：元は `├ ↻` の後ろの `【` しか読まず、`├ ⚒︎【Middle】…` の名前で役割が決まらない。印を飛ばす形にする。

## Error Handling
- 標準入力が壊れている・会話記録が読めない・設定が壊れている・`mode` が不正 → 通す（標準エラーに「判定できないので通します」）。柵の不具合で全チャットを止めない（bml-loop の hook は逆に止める側に倒すが、あちらは役が付いたランナーの中だけ）。
- 役割が決まらない → Member として扱う（タグなし）。これは「決める」であって失敗ではない。
- 「いまのブランチ」を git で調べられない → 通す（未決 013）。

## Unit Test Conditions
- 役割：実物の名前（`├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins`・`↻【Top】BML#1┊…`・`[✓]【Member】…`）から3役を読み、最後の `custom-title` が勝つこと。固定指定が勝つこと。タグなし・`Middle ware refactor`・名前の途中の【Top】は Member。
- 会話記録：大きい記録（数 MB）でも timeout（10 秒）に収まること（末尾から読む）。最後の `custom-title` が見つからないときは、全体を読む逃げ道で見つけること。
- サブエージェント（`agent_id` あり）が、Function 0 で決めた方法で親の役割に判定されること。
- 実例（2026-12-15、axla-inc-marketing の Top）：Top の `Bash`（`python3 make_image.py` など）、`Write`・`Edit`（台帳・README）、Google ドライブのアップロードとゴミ箱への移動、`Workflow` の起動、`Agent` の起動が、すべて `block` で止まり、理由に「Middle か Member に渡す」が入ること。同じ操作が Member では通ること（Drive への書き込みも Member は通る）。Top の `git push origin main`・`gh pr merge` は通ること。
- 権限の表 1 の全マス：3役 × 各操作で、表のとおり通る／止まる。
- 権限の表 2 の全マス：3役 × 各場所（`specs/`・`docs/`・`.github/`・`.claude/`・入れ子の `plugins/x/docs/`・Vision・デザインシステム・コード）で、表のとおり通る／止まる。専用の固定指定のチャットだけが「専用のみ」の場所に書けること。`docs/bml/` は全員通ること。
- `~/.claude/settings.json`・`~/.claude/chat-role-guard.json` への書き込みは、全役割で止まること。plans・memory・side-session-notes・scratchpad は全員通ること。`..` や別の `.claude/projects/` で外へ出る道は止まる。
- Member が git ルートの外を触ったとき、`block` でも止めず注意だけ出ること（規則ごとの強さ）。
- チャット間：Member → Middle・`"parent"` は通り、Member → Top（`【Top】…` の名前・`top_sessions` の ID。UUID と `local_…` の両方）は止まること。宛先を見分けられないときは通ること。
- ccd_：`update_plan`・`wrap_up`・`mark_chapter`・画面・PR の道具は全員が通り、`start_session`・`hand_off`・stop・archive・delete・`clear_session`・`set_session_permission_mode`・`set_session_model`・`set_session_effort` は Member で止まること。
- チャット名：自分の名前に同じ役割のタグで `[✓]` や「┊フォルダ名」を付ける→通る。Middle が【Member】→【Top】や、タグを消す→止まる。Middle が他のチャットを【Member】と名づける→通る。Middle が `start_session`・`hand_off` の `title` に【Top】→止まる。Top は全部通る。
- 定期タスク：`CronCreate`・`CronDelete`・`RemoteTrigger`・`ScheduleWakeup`・`mcp__scheduled-tasks__` の create／update／delete／run が Top 以外で止まり、`list_scheduled_tasks`・`list_task_runs` は全員通ること。
- 外への書き込みの MCP：`slack_send`・`create`・`manage_`・`freee_api_post`・`freee_api_bulk_write`・`freee_file_upload`・`reply_comment`・`reply-to-comment`・`comment-on-design`・`move_item_to_folder`・`label_message`・`slack_add_reaction`・`run_in_terminal`・computer-use の `app_type`／`app_click` などが、Top と Middle で止まり Member で通ること。自分の Artifact・ホワイトボード・資料の作成と公開は全員が通ること。取得系・`ccd_` 系・`visualize` は通ること。
- ブラウザ：スクリーンショットは通り、type/key・form_input・batch の中の入力は止まる。
- Bash：`git push origin main`・`git push origin HEAD:main`・`feature:main`・`+main`・`refs/heads/main`・`-f`・`--force`・`--all`・`--mirror`・`git -C dir push`・`cd x && git push`・`gh pr merge`・`gh pr merge --auto`・`gh api …/merge`・現在のブランチが main の `git push`／`git merge`・デプロイ系 CLI・`npm publish`・`gh release` は Top 以外で止まり、feature ブランチの push・ふつうの `git status` などは通ること。
- 段階：off は何も言わずに通す。`warn` は止めず `permissionDecision` を付けない。`block` は exit 2 で理由を返す。設定が無い・壊れている・`mode` が `blok` のような不正な値＝off。
- 壊れた入力・読めない会話記録・壊れた設定は通ること。
- 結合：bml-loop の hook と、この hook を別々に呼んで、結果の AND を取る。`LOOP_ROLE` ありのランナーの役で、どちらが止めても止まること。bml_gate と同時でも `docs/bml/` が行き止まりにならないこと。

## Issue Readiness Check
- [x] 権限の表 1・2 がぴいすけに確定済み（2026-12-09）
- [x] 入れる先は bml-loop の中・出荷時オフ・設定が無い＝off
- [x] spec を書くのは Middle
- [x] Bash の見る範囲・デプロイ系の一覧・Member の feature ブランチの push・`Agent` の扱い・タグなしの扱い
- [x] SendMessage（Member → Top だけ止める）・ccd_ の分類・タグの付け方・定期タスク
- [x] 外への書き込みは種類で分ける・守る場所の一覧と入れ子・`docs/bml/` は対象外
- [x] 設定の分け方（決まり＝リポジトリ、スイッチ＝手元の `~/.claude`。プラグインは書かない）・分類表は規則ごとのファイル
- [x] チュートリアルは skill と README の両方
- [x] 役割の読み方（最後の `custom-title`）と元の実装・テスト9件がある
- [x] Function を14本に分け、依存の順を決めた（0 → 1 → 2 → 3〜7b → 8 → 9 → 10）
- [ ] Function 0（実機の入力の採取）：サブエージェントの役割の読み方、`scratchpad_dir`・`cwd` の有無、ID の種類の対応（未決 014）
- [ ] 「いまのブランチが main か」を調べられないときの扱い（未決 013。通す案）
- [ ] 有効化の手順（`~/.claude/settings.json` はぴいすけが編集）：実装の最後に示す
