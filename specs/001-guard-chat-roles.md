# 001-guard-chat-roles

## Purpose
チャット名の役割タグ（【Top】【Middle】【Member】）を、いまは付けているだけで、メンバーがトップ専用の操作をしても通ってしまう。タグをきっかけに、役割ごとに使えない道具を PreToolUse の hook で確定的に止める（役割ごとの柵＝chat-role-guard）。
- 守りたいこと：ミドルアップダウンの分担（Top と Middle は指示、Member は手を動かす、本流への反映は Top だけ）を、AI の自覚ではなく仕組みで守る。
- 位置づけ：**第一の柵**。hook は切れる（プラグインを切る・hook を飛ばす）ので、唯一の柵にしない。第二の柵は GitHub の ruleset と必須チェック（main への直 push・merge を GitHub 側で止める）。
- 元：`_admin/chat-role-guard`（guard.py・test_guard.py・roles.json・hooks/hooks.json・.claude-plugin/）。いまは【Middle】だけを見て注意を添えるだけ（`mode: warn`）で、どこにも未登録。テスト9件は通る。これを、3役すべてを見て止められる形に作り直す。

## User Flow
1. ぴいすけが、チャットに役割タグ付きの名前を付ける（例：`├ ⚒︎【Middle】BML#1-Build┊axsc-me-plugins`）。
2. チャットが道具を呼ぶ → hook が会話記録の最後の `custom-title` から役割を読む。
3. 役割に許されない道具なら、`mode: block` では exit 2 で止め、理由と渡し先（どの役に頼むか）を AI に返す。`mode: warn` では止めずに注意を添える。
4. 許される道具、または役割が決められないときは、そのまま通す（柵の不具合で全チャットを止めない）。
5. ぴいすけが有効化する（`~/.claude/settings.json` は AI が書けない。手順は実装の最後に示すだけ）。

## Screen / External Design
画面は無い。外から見えるのは次の3つ。

### 禁止表（ぴいすけ確定。2026-12-09）
| 操作 | Top | Middle | Member |
|---|---|---|---|
| チャットを開く・他のチャットへ指示する | ○ | ○ | ✗ |
| ファイル編集・外部への書き込み | ✗ | ✗ | ○ |
| main への push・マージ・デプロイ | ○ | ✗ | ✗ |
| メモリー・計画・scratchpad への書き込み | ○ | ○ | ○ |
| タグなし | Member として扱う | | |

### 追加の2行（ぴいすけ確定。2026-12-09）
| 操作 | Top | Middle | Member |
|---|---|---|---|
| チャット名（タグ）の付け替え | ○ | ✗ | ✗ |
| 定期タスクの作成・変更 | ○ | ✗ | ✗ |

- タグの付け替えを Top だけにする理由：Member が自分の名前を【Top】に変えれば、他の禁止がすべて外れてしまうため。

### 止めたときの返答
- 理由の文（例：「【Member】はチャットを開けません。Middle に SendMessage で頼んでください。（chat-role-guard）」）を標準エラーに出し、exit 2。`warn` のときは `additionalContext` で注意を添える（`permissionDecision` は付けない。付けると承認の確認を飛ばしてしまう）。

## Data / API Contract
- 入力（hook の標準入力）：`session_id`・`transcript_path`・`tool_name`・`tool_input`・`agent_id`（サブエージェントのとき）・`scratchpad_dir`。
- 役割の決め方（上が優先）：
  1. 設定の `sessions[<session_id>]` の固定指定
  2. 会話記録の最後の `custom-title`（先頭の `[✓]`・`├`・`↻`・`⚒︎` などの印を飛ばして、最初の `【Top|Middle|Member】`）
  3. 決められない・タグなし → **Member**
- 設定ファイル（`roles.json`。環境変数 `CHAT_ROLE_GUARD_CONFIG` で場所を変えられる）：`{"mode": "warn|block", "sessions": {}}`。読めないときは `warn` 相当で通す。
- 出力：通す＝exit 0（標準出力なし、または `additionalContext`）／止める＝exit 2＋標準エラーに理由。

## Integration Conditions
- `plugins/axsc-me-bml-loop` の hook（`hooks/guard.py`）と同じ操作に両方が反応しても、どちらかが止めれば止まる（PreToolUse は全 hook の AND）。結果が食い違わないこと。bml-loop の hook は `LOOP_ROLE` があるときだけ働くので、ふだんの対話チャットには効かず、この柵と重ならない。
- ランナーが起こすループの役（アナリー・アキト・オーディン）にはチャット名が無く、「タグなし＝Member」になる。Member に許す範囲が、bml-loop の役ごとの範囲より広くならないこと（広い分は bml-loop の hook が止める）。
- サブエージェントは親の役割を引き継ぐ（`agent_id` があっても、親の会話記録で判定する）。

## Out of Scope
- マシンを守る柵（downloads-guard・config-guard・junk-guard）。これらは上流のまま、ここに入れない。
- bml_gate（各リポジトリの柵）の移し替え。別の spec で扱う。
- Bash でのファイル書き込み（`sed -i`・リダイレクトなど）の検出。第一版は見ない（bml-loop の hook にも同じ限界がある）。→ 未決 002。
- 有効化そのもの（`~/.claude/settings.json` の編集）。AI は書かず、手順を示すだけ。
- 防御としての強さ。事故防止の柵であり、悪意ある迂回は止めない。

## Function候補（STEP 6 起票対象・1 Issue = 1 Function）
1. 役割の判定：会話記録の最後の `custom-title` から3役を読む（印つきの名前に対応。タグなし＝Member。固定指定が優先）。
2. 禁止表の「チャットを開く・他へ指示」を止める（`mcp__ccd_session__start_session`・`hand_off_to_session`・`mcp__ccd_session_mgmt__send_message` など、`SendMessage`。Member のみ止める）。
3. 禁止表の「ファイル編集・外部への書き込み」を止める（Write・Edit・MultiEdit・NotebookEdit・外へ書く MCP・ブラウザの入力。Top と Middle を止める。メモリー・計画・scratchpad は全員可）。
4. 禁止表の「main への push・マージ・デプロイ」を Bash で止める（Top 以外）。
5. `warn` と `block` の切り替えと、判定に失敗したときに通すこと（フェイルオープン）。
6. タグの付け替え・定期タスクの作成・変更を Top だけにする。
8. 段階導入とチュートリアル：出荷時は off → 利用者が自分で warn（注意だけ。何が止まったはずかを見る）→ block（止める）へ進める。各段階で「いまの段階」「次の段階に進む手順」「戻す手順」を示す。止めた理由の文は、役割と渡し先を必ず含める（矯正の中身になる）。段階を自動で進めることはしない（進めるのは本人）。
7. bml-loop に組み込む（`hooks/hooks.json` に2本目の hook を足す・CI のテスト・オン／オフの設定（未決 007）・有効化の手順書）。

## 未決（要HJ）
- 001：入れる先 → **決定：`plugins/axsc-me-bml-loop` の中に入れる**（ぴいすけ指示 2026-12-09）。理由：マーケットプレイスの中のプラグインは、利用者がプラグインごとに `/plugin install <名前>@<マーケットプレイス>` を実行する必要がある（公式の Install and manage plugins／Plugin dependencies で確認。束ね用プラグインや dependencies を使えば1回にできるが、プラグインを増やす手間は残る）。1つのプラグインの `hooks/hooks.json` には、同じ PreToolUse に matcher の違う hook を複数並べられ（公式 Hooks reference）、並列に走って、1つでも exit 2 なら止まる。→ 別プラグインにしない。
- 007：**決定：出荷時はオフ**（ぴいすけ指示 2026-12-09）。bml-loop は顧客にも配る公開物なので、顧客の対話チャット（タグなし）が「Member 扱い」で main への push を止められないようにする。オンにしたときだけ働く（方法は未決 008）。LOOP_ROLE の hook と同じく「無いときは何も止めない」に揃える。
- 008：オン・オフと段階（off／warn／block）の置き場所。プラグインの更新で消えない場所にする必要がある（`roles.json` をプラグインの中に置くと更新で戻る）。環境変数（`~/.claude/settings.json` の `env`。ぴいすけが書く）か、`~/.claude` の下の設定ファイルか。
- 009：チュートリアルの形（Function候補 8）。skill にするか、README の手順だけにするか。
- 002：**決定：Bash は「push・merge・デプロイ」だけ見る**（ぴいすけ指示 2026-12-09）。`sed -i`・リダイレクトなどのファイル書き込みは見ない。
- 003：**決定：Member は feature ブランチ（main 以外）への push をしてよい**（ぴいすけ指示 2026-12-09）。止めるのは main への push・merge・デプロイだけ。
- 004：**決定：サブエージェントの起動（`Agent`）は「他へ指示」に数えない**（ぴいすけ指示 2026-12-09）。Member も使える。同じチャットの中の作業のため。
- 005：**決定：タグなしは Member のまま。旧 `├ ↻ BML#` を Middle と見る救済は入れない。`block` にする前に、タグのないチャットの名前を棚卸しする**（ぴいすけ指示 2026-12-09。warn の間に気づける）。
- 006：**決定：案の2行（タグの付け替え・定期タスクの作成・変更）は Top だけ**（ぴいすけ指示 2026-12-09）。確定の禁止表に入れた。

## Internal Design
- 1 ファイル（`guard.py`）＋設定（`roles.json`）＋テスト。標準ライブラリだけ。`python3 -I` で呼ぶ。
- 流れ：標準入力を読む → 道具を「分類」にする（指示／書き込み／本流への反映／その他）→ 役割を決める → 禁止表で引く → 止める・注意・通す。
- 分類は表（辞書）で持ち、禁止表も表で持つ（役割 × 分類）。コードに if を並べない。表を変えるだけで禁止表が変わる。
- 元の guard.py から引き継ぐ：`last_title`・`allowed_path`（メモリー・計画・scratchpad。`..` を実パスにして確かめる）・`EXTERNAL_WRITE`・ブラウザ入力（`form_input`・`computer` の type/key・`browser_batch` の中身）・フェイルオープン・`warn` で `permissionDecision` を付けないこと。
- 入れる先（決定 001）：`plugins/axsc-me-bml-loop/hooks/hooks.json` の PreToolUse に、いまの hook（`Bash|Read|Write|Edit|MultiEdit|NotebookEdit`、LOOP_ROLE 用）とは別の matcher のエントリを足す。コードは別ファイル（例：`hooks/chat_role_guard.py`）にして、`guard.py`（897行）には手を入れない。コマンドは `python3 -I "${CLAUDE_PLUGIN_ROOT}/hooks/chat_role_guard.py"`。matcher は `Bash|Write|Edit|MultiEdit|NotebookEdit|SendMessage|mcp__.*`。
- 入力に `transcript_path`・`session_id`・`scratchpad_dir` があること、`agent_id` はサブエージェントの中でだけ入ることは、公式の Hooks reference で確認済み（PreToolUse 固有の項目の完全な一覧は未確認なので、実装の前にもう一度見る）。
- 直すところ：元は `├ ↻` の後ろの `【` しか読まず、`├ ⚒︎【Middle】…` の名前で役割が決まらない。印を飛ばす形にする。

## Error Handling
- 標準入力が壊れている・会話記録が読めない・設定が壊れている → 通す（標準エラーに「判定できないので通します」）。柵の不具合で全チャットを止めない（bml-loop の hook は逆に止める側に倒すが、あちらは役が付いたランナーの中だけ）。
- 役割が決まらない → Member として扱う（タグなし）。これは「決める」であって失敗ではない。

## Unit Test Conditions
- 役割：印あり・なしの名前（`[✓]`・`├ ↻`・`├ ⚒︎`・`↻`）から3役を読み、最後の `custom-title` が勝つこと。固定指定が勝つこと。タグなし・`Middle ware refactor` のような名前は Member。
- 禁止表の全マス：3役 × 4操作（指示・書き込み・本流への反映・メモリー等）で、表のとおり通る／止まる。
- 書き込みの許可の場所：メモリー・計画・scratchpad は全員可。`..` や別の `.claude/projects/` で外へ出る道は止まる。
- ブラウザ：スクリーンショットは通り、type/key・form_input・batch の中の入力は止まる。
- 外への書き込みの MCP（slack_send・create・manage_・freee_api_post など）は Top・Middle で止まり、取得系・ccd_ 系・visualize は通ること。
- Bash：`git push origin main`・`git push`（いまのブランチが main）・`gh pr merge`・デプロイ系 CLI は Top 以外で止まり、feature ブランチの push（未決 003 の案）・ふつうの `git status` などは通ること。
- `warn` は止めず、`permissionDecision` を付けないこと。`block` は exit 2 で理由を返すこと。
- 壊れた入力・読めない会話記録・壊れた設定は通ること。
- サブエージェント（`agent_id` あり）が親の役割で判定されること。
- bml-loop の hook と同時に登録したとき、`LOOP_ROLE` ありのランナーの役で、どちらが止めても止まること。

## Issue Readiness Check
- [x] 禁止表（3役 × 4操作）がぴいすけに確定済み（2026-12-09）
- [x] 案の2行は Top だけに確定（未決 006）
- [x] 入れる先は bml-loop の中（ぴいすけ指示 2026-12-09。未決 001）
- [x] 出荷時はオフ（ぴいすけ指示 2026-12-09。未決 007）
- [ ] オン・オフと段階の置き場所：未決 008
- [ ] チュートリアルの形：未決 009
- [x] Bash の見る範囲は push・merge・デプロイだけ（未決 002）
- [x] Member の feature ブランチへの push は許す（未決 003）
- [x] `Agent` は「他へ指示」に数えない（未決 004）
- [x] タグなしは Member のまま。`block` にする前に名前を棚卸し（未決 005）
- [x] 役割の読み方（最後の `custom-title`）と元の実装・テスト9件がある
- [ ] 有効化の手順（`~/.claude/settings.json` はぴいすけが編集）：実装の最後に示す
