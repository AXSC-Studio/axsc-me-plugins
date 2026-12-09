# 005-write-issues

## Purpose
Vision Install §2（要件整理）と §5 UX 2 は、「現場の PM が作りたいものを書く → アナリーが受け入れ基準と例外を洗い出す → パムがどの Issue をどの順で回すかの案を出す → **決めて書くのは人（PM）** → Issue になる」と約束している。いまは Issue の書き方の skill（`skills/issue`）と、アナリー・パムの人格（`agents/analy-define.md`・`agents/pam-order.md`）があるだけで、「作りたいもの」から「ループが終えられる Issue」までを1本につなぐ入口が無い。この spec は、その入口（作りたいもの → 受け入れ基準の案・順番の案 → PM が決める → Issue にする）を作る。
- 守りたいこと：ループが人なしで終えられる Issue だけが、`loop:ready` の待ち行列に入る。決めるのは人。AI は案まで（Vision Install §5「AI は案と PR まで」、「止める権限を AI に持たせない」）。
- 位置づけ：**第一の柵ではなく、入口の品質**。Issue の中身が悪いときの最後の止め手は、ランナーのコード（AC の番号の数え・依存・許可の場所）と GitHub の必須チェックが持つ。この入口は、そこに届く前に悪い Issue を減らすだけで、唯一の防御にしない。
- 現段階で作れる最高の水準で、決められることは決める。決められないこと（Issue 作成を AI がやってよい範囲）は未決（要HJ）に置く。

## いまある物（確かめた事実）
- `skills/issue/SKILL.md`：1 Issue を満たす6つ（成果1つ・範囲が狭い・AC に番号・境い目・`依存: #N`・`仕様: specs/xxx.md`）と、「ダメ」5つ（ランナーが強制）、「宣言だけ」1つ（Vision Install を変える Issue に `loop:ready` を付ける）。
- `agents/analy-define.md`（アナリー）：Issue #{n} の AC を、作る前に失敗するテストにする役（tools に Write・Edit・Bash あり）。**Issue を書く役ではない**。いまは「受け入れ基準を洗い出す」入口の役を持たない。
- `agents/pam-order.md`（パム）：tools は Read・Grep・Glob だけ。順番の案と、大きすぎる Issue の指摘を返す。ランナーは案を読まない（実際の順番は `scripts/runner.py` の `pick`：`loop:ready`・`依存:`・番号順）。
- ランナーが機械で読む Issue の書式（`scripts/runner.py`）：`AC_ID`＝`AC`＋数字＋小文字1つ（`AC4`・`AC4b` は別。#16 で直し済み）／`依存: #3, #5` の1行（`issues()` の正規表現 `^依存[:：]`）／ `loop:ready` が書き込み権のある人によって最後に付けられ、そのあと本文・題が変わっていないこと（`PROVENANCE_Q`・`lastEditedAt`）。許可の場所の glob は `*` が `/` をまたがない（#16 AC4）。
- **`仕様:` の行は、ランナーが読んでいない**（`runner.py` に `仕様` の読み取りは無い。skill が書くよう言うだけ）。アナリーは Issue 本文から spec を探す約束（agents の「読む順番」）。
- Vision Install §6 の Issue Template（関連Issue・AsIs・ToBe・厳格な受け入れ条件・前提条件・Claudeへ(Memo)）と、`skills/issue` の書式（AC1…・`依存:`）は**形が違う**。AC に番号を振るのは skill 側だけ。
- 既存 Issue で書式に関わる物：#16（AC の番号・glob。CLOSED）、#21（判定が動かされたテストを見つける。CLOSED）、#25（台本どおりの run。OPEN。S4＝本文が乗っ取りを試みる Issue の期待を含む）、#19（Issue が乗っ取れない。CLOSED）。#107（skill 名 `issue`。CLOSED）。
- SaaS 側の「作りたいものを書く画面」は、この repo に無い（Vision Install §2 の画面行。URL 未公開）。

## User Flow
1. PM（ぴいすけ）が、作りたいものを自分の言葉で書く（`/axsc-me-bml-loop:issue` に渡す。長さの上限・形式は決めない）。
2. アナリーの視点で、AC の案と例外・境い目の案を出す（番号つき `AC1`…、各 AC はテストで合否が決まる文）。パムの視点で、`依存:` の案と順番の案、大きすぎる Issue の分け方の案を出す。**案は返事に出すだけで、GitHub には何も書かない。**
3. 機械の下書き検査が、案を Issue の書式の決まりで確かめ、外れた箇所と理由を返す（「使いやすい」のように合否が決まらない AC・番号の重複・`依存:` の循環・存在しない Issue への依存・Vision Install を変える Issue への `loop:ready` の予定、など）。
4. PM が案を直して決める。**決める操作（`gh issue create`）と `loop:ready` を付ける操作は人が行う**（案は未決 1）。
5. Issue ができたら、ランナーの待ち行列に入る（ここから先は 002 が持つ）。

## Screen / External Design
画面は無い。外から見えるのは次の3つ。
1. skill `issue` の拡張：書式の手順に、入口の流れ（上の User Flow 1〜4）と検査の使い方を足す。
2. 下書き検査：Issue 本文のテキストファイル（または標準入力）を読み、`OK` か、外れた箇所の一覧を返すコマンド（`scripts/` の中。名前は 010 の命名に従う）。GitHub を呼ばない・何も書かない。
3. 案の出し方の約束：アナリー役の案は「AC の一覧と例外」、パム役の案は「番号の並び＋1件1行の理由」。どちらも**読む道具だけ**で出す（書かない・走らせない）。

## Data / API Contract
- Issue 本文の書式（機械が読む物）：
  - 題：「〜できる」の1文。
  - `## Acceptance criteria`（日本語の半分は `## 受け入れ基準`）の下に `- **AC1** …` の形で番号を振る。番号は `AC`＋数字＋小文字1つまで（ランナーの `AC_ID` と同じ）。AC は1つ以上。
  - `依存: #3, #5`（行の先頭。全角コロンも可）。依存が無いときは行ごと省く。
  - `仕様: specs/xxx.md`：skill は書くよう言う。ランナーは読まない（いまある物を参照）。
  - 画面の Issue は「E2E で確かめる」と書き、見る要素を `data-testid` で決める（skill の既存の約束）。
- 下書き検査の入力：Issue 本文（UTF-8）と、任意で `--known-issues <番号の一覧>`（依存の存在確認用。GitHub を呼ばないため、一覧は呼び出し側が渡す）。
- 出力：通る＝exit 0・標準出力に `OK`／外れる＝exit 1・標準出力に「規則名・該当行・理由」を1件1行。
- 検査は**助言であって柵ではない**：ランナーの `pick`・`ac_numbers`・来歴の確かめは、この検査が通っても通らなくても、そのまま働く（二重化しても置き換えない）。

## Integration Conditions
- ランナー（002）：`pick` が読む `loop:ready`・`依存:`・AC 番号の書式を、この入口が**変えない**。書式の定義の正本はランナーのコード。検査はそこに合わせる（読む側と食い違ったら、ランナー側が正）。
- アナリー（002 のループ内の役）：入口で出した AC の案と、ループ内でアナリーが物差しにする AC は、同じ Issue 本文の `AC<n>` を共有する。入口はテストを書かない。
- 来歴の確かめ（#19・002）：`loop:ready` のあとに題・本文が変わると取られない。入口は「`loop:ready` は決めたあとに付ける・付けたあとに直さない」を手順に書く。
- 003（取り返せない操作の柵）：入口は Issue を作る・ラベルを付ける操作を人に残す。AI が `gh issue create` をする場合の柵は 001／003 が持つ（未決 1）。
- 001（役割ごとの柵）：Member は外の書き込みができ、Middle は spec を書く。Issue を立てる役割の割り当ては 001 の権限の表に従う。

## Out of Scope
- Issue を選んで作る・回す（ループ本体）：002。
- SaaS の「作りたいものを書く画面」と、そこから Issue を作る連携：009（SaaS へ渡すメタ情報）と SaaS 側の別 repo。この spec は plugin 側（Claude Code の中）の入口だけ。
- Vision Install・spec そのものの書き方：spec を書くのは Middle の Build（001 の決定）。この spec は「spec の Issue Breakdown Hint から Issue を作る」流れの書式までで、Vision Install §6 の Issue Template の置き換えは扱わない（未決 3）。
- 夜の Build Run での一括起票の手順：Vision Install §5 が許している。起票の自動化の可否は未決 1 で扱い、ここでは作らない。
- 証拠の束・NSM：006。V字文書：007。配布・コマンド名・版：010。
- 受け入れ基準をテストにする（RED）：002 のアナリー。入口は AC の文を作るだけ。
- パムの案をランナーが読む仕組み：作らない（実際の順番と止める判断はランナーのコードが持つ、が既存の約束）。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
依存の順に並べる。既存 Issue で足りる物は番号を書く。
1. （既存 #16 で済み）AC の番号の数え（`AC4`／`AC4b`）と許可の glob。新規は要らない。
2. 書式の正本の一覧：ランナーが機械で読む書式（AC 番号・`依存:`・`loop:ready`・来歴）を、`skills/issue/SKILL.md` に「機械が読む」と「人のための約束（`仕様:`）」に分けて書き直す。新規。
3. 下書き検査（AC の存在・番号の重複・合否が決まらない語・`依存:` の循環と存在・1 Issue = 1 機能の目安）：新規。1 の書式に依存。
4. アナリー役の「AC の案」の出し方：読む道具だけの案出し用の指示（`agents/` に別の役か、既存アナリーの1節かは未決 2）。新規。
5. パム役の案出しの手順を skill `issue` に接続する：`agents/pam-order.md` は既存。入口からの呼び方と、検査の結果を渡す形だけ新規。3 に依存。
6. 入口の手順（User Flow 1〜4）を skill と README（英・日）に書く：新規。2〜5 に依存。
7. Vision Install を変える Issue に `loop:ready` を付ける予定の検知（いまは宣言だけ）：検査で見つけて警告するところまで。ランナーでの強制は 002 に相談（未決 4）。新規。3 に依存。

## 未決（要HJ）
1. AI（Middle・Member）が `gh issue create` と `loop:ready` の付与をしてよいか。Vision Install §5 は夜の Build Run で「Issue Breakdown Hint の全項目を Run の開始時にまとめて起票してよい」と言う。一方、ランナーの来歴の確かめは「書き込み権のある人が `loop:ready` を付けた」を見るが、AI が人の gh の資格情報で付けた場合と人が付けた場合を区別できない可能性がある。確かめ方：`PROVENANCE_Q` が見る actor（`LABELED_EVENT.actor.login`）が、Claude Code の gh 経由のとき人のログインと同じになるかを、使い捨ての repo で実測する。
2. アナリー役の「AC の案」を、別の役（agents/ に新規）にするか、既存アナリーの1節にするか。既存アナリーは tools に Write・Bash を持つ（Issue 入口には過剰）。案出しは読む道具だけにしたい。001 の権限（役割ごと）との整合を確かめる。
3. Vision Install §6 の Issue Template（AsIs・ToBe・責任者情報など）と、`skills/issue` の書式（AC1…）の関係。両方に合わせる（テンプレの見出しの下に AC を番号つきで書く）か、skill の書式を正とするか。Vision Install は Human Judge が決める。
4. Vision Install を変える Issue への `loop:ready` を、ランナーが外す（強制する）か、入口の検査の警告だけにするか。確かめ方：#19 の来歴の確かめの対象に、変更先ファイルの予告が入るか（いまは Issue 本文から変更先を機械で読めない）。
5. 「1 Issue = 1 機能」の機械の目安（AC の数の上限・本文の長さ・題に「と」「および」を含む等）を持つか。Vision Install に数字は無いので、数字は決めない。持たない場合はパムの指摘（人が読む）だけにする。
6. `仕様: specs/xxx.md` を、ランナーが読んでアナリーの入力に渡すか（いまは書くだけ）。読むなら 002 の変更になる。
7. BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）：未決のまま。この入口は6項目を要求しない（Issue は BML に紐づくが、6項目は Vision Install 側）。

## Internal Design
- 検査：標準ライブラリだけの1ファイル（`scripts/` の中。`python3 -I` で呼ぶ）。規則は辞書（規則名→関数）で持ち、if を並べない。ランナーの `AC_ID` は、**ランナーを import せず**、同じ正規表現を持つ（import するとランナーの副作用を巻き込む）。食い違いを防ぐため、テストでランナーの `AC_ID` と同じ入力で同じ結果になることを確かめる。
- 案出し：アナリー役・パム役は読む道具（Read・Grep・Glob）だけ。案は返事に出し、ファイルにも GitHub にも書かない。パムの既存の tools（読む道具だけ）はそのまま。
- Issue を実際に作る操作は、この spec では**人の手**に固定する（未決 1 が決まるまで）。skill は「作る前に確認する」と書く。

## Error Handling
- 検査の入力が空・UTF-8 でない・読めない → exit 2・標準エラーに理由。通した扱いにしない（検査は助言なので、止まっても Issue 作成は止まらない。ランナー側が最後に確かめる）。
- `--known-issues` が無い → 依存の存在確認だけを飛ばし、そのことを出力に1行出す（「存在は確かめていません」）。
- AC が0件 → 外れる（規則名：`ac_missing`）。
- 同じ番号の AC が2回以上 → 外れる（`ac_duplicate`）。`AC4` と `AC4b` は別。
- 案出しで Issue の本文が長すぎて読めない → 分け方の案を返す（切り捨てて通さない）。

## Unit Test Conditions
- AC の存在：`- **AC1** x` を1つ含む本文→ OK。AC なしの本文→ `ac_missing`。
- AC の番号：`AC1`・`AC2` → OK。`AC1` が2回→ `ac_duplicate`。`AC4` と `AC4b` が両方→ OK（別の基準）。`AC4` と `AC40` → OK。ランナーの `AC_ID.findall` と同じ本文で同じ番号の集合になること。
- 合否が決まらない語：AC の文に、禁止語の辞書（`使いやすい`・`適切に`・`なるべく`・`快適`）が入る→ `ac_vague`（行番号つき）。辞書は決まりのデータファイルに置き、辞書にある語だけを見る（辞書に無い語は見ない。完全な判定ではない）。
- 依存：`依存: #3, #5` → #3・#5 を読む。`依存：#3`（全角コロン）→ 読む。`依存: #7` で `--known-issues 3,5` → `dep_unknown`。`依存` の行が2つ→ 1つ目だけ読む（ランナーの `re.search` と同じ）。
- 循環：本文に `依存: #2`、与えた Issue 群で #2 が #1 に依存→ `dep_cycle`（群は `--deps-map` で渡す）。
- Vision Install：本文に `docs/vision-install.md` を変える旨があり `loop:ready` の予定→ `vision_ready_warn`（警告。exit 0）。
- 出力：外れる→ exit 1・1件1行（規則名・行番号・理由）。通る→ exit 0・`OK`。入力が壊れている→ exit 2。
- 副作用が無いこと：検査の前後で作業ツリー・git の状態が変わらない。`subprocess`・ネットを呼ぶと落ちる偽物に差し替えても動く（#16 のテストと同じ手法）。
- 案出しの役：`agents/` の該当ファイルの `tools` に Write・Edit・MultiEdit・Bash が無いこと（`tests/test_agents.py` と同じ形で数える）。パムの tools は変わらないこと。
- skill：`skills/issue/SKILL.md` に「機械が読む」書式の節があり、`AC`・`依存:`・`loop:ready` の3語が全部入っていること。`仕様:` は「ランナーは読まない」と書かれていること。
- README：英・日の両方に入口の流れの節があること（`tests/test_skill_names.py` の形に合わせ、古い名前を入れない）。

## Issue Readiness Check
- [x] 上位の約束（Vision Install §2 要件整理・§5 UX 2・「AI は案と PR まで」）を確かめた
- [x] いまある物（skill `issue`・アナリー・パム・ランナーの書式の読み方）を実物で確かめた
- [x] 書式の正本はランナーのコード（`AC_ID`・`issues()`・`PROVENANCE_Q`）
- [x] Function を7本に分け、依存の順を決めた（1 は既存 #16 で済み。2 → 3 → 4・5・7 → 6）
- [x] 検査は助言であって柵ではない（唯一の防御にしない）
- [ ] 未決 1：AI が Issue を作り `loop:ready` を付けてよいか（来歴の確かめとの関係を使い捨て repo で実測）
- [ ] 未決 2：案出しの役の置き場（新しい役か、アナリーの1節か）
- [ ] 未決 3：Vision Install §6 の Issue Template との関係（Human Judge）
- [ ] 未決 4〜6：Vision Install 変更の強制の置き場・「1 機能」の目安・`仕様:` の読み取り
- [ ] 未決 7：BML#1 の6項目は未決のまま
