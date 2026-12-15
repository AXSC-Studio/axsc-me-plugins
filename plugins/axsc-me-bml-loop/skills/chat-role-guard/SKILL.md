---
name: chat-role-guard
description: Tutorial for chat-role-guard, the hook that stops tools by the role tag in a chat's name (Top, Middle, Member). Shows the current stage (off, warn, block), how to move to the next stage, and how to go back. Use when someone asks to turn on, check, tighten, or loosen the role fence. 日本語：チャット名の役割タグ（【Top】【Middle】【Member】）で道具を止める柵の、段階（off・warn・block）の案内。
---

# chat-role-guard の段階導入

チャット名の先頭の役割タグ（`【Top】`・`【Middle】`・`【Member】`）を見て、役割に許されていない道具を、PreToolUse の hook（`hooks/chat_role_guard.py`）が止めます。出荷時は **off**（何も言わず通す）。段階を上げるのは本人です。このスキルは、案内するだけで、自分で段階を進めない。

- NG: スイッチ（`~/.claude/chat-role-guard.json`）を、プラグインや AI が書く・書き換える — enforced: hook hooks/chat_role_guard.py
- NG: 役割に許されていない道具を、`block` のときに通す（Top の Bash・ファイル編集、Member から Top への直接連絡、Middle と Member の main への反映など） — enforced: hook hooks/chat_role_guard.py

## いまの段階を知る
`~/.claude/chat-role-guard.json` の `mode` を読む（読むだけ）。ファイルが無い・壊れている・`mode` が `off`・`warn`・`block` 以外 → **off**。

## 3つの段階
| 段階 | 何が起きる | ねらい |
|---|---|---|
| `off` | 何も言わず通す（出荷時） | 顧客の対話チャット（タグなし＝Member 扱い）を止めない |
| `warn` | 止めない。止まるはずだった操作に、`additionalContext` で「【役割】には…は許されていません。渡し先は…（chat-role-guard）」と注意が出る | 何が止まるはずかを見る。当たりすぎる規則があれば、ここで直す |
| `block` | exit 2 で止め、理由と渡し先（どの役に頼むか）を返す | 確定的に守る |

## 次の段階に進む手順（ぴいすけが自分で書く）
1. `off` → `warn`：`~/.claude/chat-role-guard.json` を次の内容で作る。
   ```json
   {"mode": "warn", "sessions": {}, "top_sessions": [], "special": {"vision_install": [], "design_system": []}}
   ```
2. しばらく `warn` で使い、注意の出方を見る。チャット名にタグが無いチャットは Member として扱われるので、**`block` にする前に、タグのないチャットの名前を棚卸しする**（Top のチャットなのにタグが無いと、Top の操作が止まる）。
3. `warn` → `block`：`"mode": "block"` に変える。

`top_sessions`（Top のチャットの ID。SendMessage の `local_…` と、hook の `session_id` のどちらでも当たる）と `special`（Vision Install・デザインシステムの専用チャットの `session_id`）は、必要なときだけ手で書く。

## 戻す手順
`"mode"` を `"off"`（または `"warn"`）に書き換えるか、ファイルを消す。すぐ効く（hook は呼ばれるたびに読む）。プラグインごと切るなら `claude plugin disable axsc-me-bml-loop`。

## 止まるもの（ざっくり）
- Top：ファイル編集・Bash（main への push・マージ・デプロイだけ通す）・Agent・Workflow・外の人やサービスへの送信
- Middle：守る場所（`specs/`・`docs/`・`.github/`・`.claude/`）以外のファイル編集・main への反映・外への送信・定期タスク
- Member：守る場所の編集・main への反映・他のチャットを動かすこと・Top への直接連絡・定期タスク
- 役割タグを変える・消すのは Top だけ（`[✓]` の付け外しと「┊フォルダ名」はできる）

正本は `specs/001-guard-chat-roles.md` と `hooks/chat_role_rules/*.json`。hook は切れるので、これは第一の柵です。本当に main を守るのは GitHub の ruleset と必須チェック。
