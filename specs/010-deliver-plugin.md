# 010-deliver-plugin

## Purpose
プラグインを利用者に届ける道（マーケットプレイスでの公開・版の付け方・新しい版の知らせ・コマンド名の規則・README）を、1つの責務として決める。Vision Install §5 UX 1（`claude plugin install …@axsc-me-plugins --scope project`）と §2 リリース判定（「plugin marketplace での公開」）の入口に当たる。
- 守りたいこと：(1) 入れた人が、直した物を受け取れる（または、新しい版があると知らされる）。直したのに版が据え置きで、利用者に届かない事故を作らない。(2) 公開のあとにコマンド名が変わらない（変えるなら公開の前）。(3) README が英語・日本語で同じことを言い、動かない手順を載せない。
- 位置づけ：知らせは**お知らせだけ**。取ってくる・入れる・利用者の設定を書き換える、は plugin もその役もやらない（Vision Install：止める権限・書き換える権限を AI に持たせない。Governance の「公開・リリースの確定は Human Judge」）。版の知らせの仕組みはランナーのコードが持ち、プロンプトだけにしない。
- いまある物（実物）：
  - `.claude-plugin/marketplace.json`（`name: axsc-me-plugins`・`renames: {develonica-loop→development-loop, development-loop→axsc-me-bml-loop}`・`plugins[0]` の `source: ./plugins/axsc-me-bml-loop`）
  - `plugins/axsc-me-bml-loop/.claude-plugin/plugin.json`（`version: 0.2.9`）。`scripts/runner.py` の `VERSION` はここから読む（48 行目）。
  - skill は `run`・`setup`・`issue`・`report`（#107、`tests/test_skill_names.py`）。名前の変更は `tests/test_rename_axsc_me_bml_loop.py`（#98）。
  - README は2本（ルートと plugin。英語→`---`→`## 日本語`）。#4（英日化）・#7（端末で動くコマンド）は CLOSED。
  - `.github/workflows/plugin-ci.yml` は、自己テストと `test_*.py` を走らせるだけ。版の上げ忘れは見ない。
- これから作る物：版の上げ忘れを CI で止める（#122）、版の知らせ（#122）、コマンド名を `verb-noun` にする（#124）、コマンド一覧の skill（#121）、0.3.0 の公開の準備（#51）、PROMISES.md をやめてテストだけにする（#123）。
- この spec は BML#1 の Build。出来る範囲で決め、確かめられない物（公式の挙動）は前提の調査にして「未決（要HJ）」に置く。

## User Flow
1. 利用者が `claude plugin marketplace add AXSC-Studio/axsc-me-plugins` → `claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project` を打つ（README の Install と同じ）。
2. 開発者（ぴいすけ・Middle・Member）が plugin の出荷物を直す PR を出す。**版を上げていなければ CI が落ちる**（#122 AC1）。
3. main に入り、版が上がった plugin.json が公開される。タグ・GitHub Release・告知は **人間ゲート**（#51 が「No tag, release, announcement」と明記）。AI は用意するところまで。
4. 利用者が `/plugin` を開く、またはランナーを `--live` で起こすと、
   - 手元のマーケットプレイスの写しにもっと新しい版があれば、**警告と更新のコマンド**を出す（取りに行かない・入れない）。
   - 比べられないときは「比べられない」と言う。「最新です」とは言わない（#122 AC3）。
5. 自動更新を使いたい人は、README と `setup` skill が示す手順で、**本人が**自分の設定に書く（plugin は利用者の settings を書かない。#122 AC2）。
6. 利用者が `/axsc-me-bml-loop:` と打つと、コマンド名は `動詞-名詞`（例：`run-issues`）で、何をするか名前から分かる（#124）。一覧は `list-commands` が出す（#121）。

## Screen / External Design
画面は無い。外から見えるのは次の5つ。
1. **マーケットプレイスの形**：`marketplace.json` に plugin が1つ。名前が変わったときは `renames` に旧名→新名を足し、旧名で入れた人を新名に移す（0.2.9 の実績。README に「Renamed to …」の注記が英日1行ずつ）。
2. **版**：plugin.json の `version`（`MAJOR.MINOR.PATCH`）。公式の挙動（#122 が引用）：`version` を書いたとき、利用者が更新を受け取るのは**その文字列が変わったときだけ**。数え方は Vision Install §5「製品の版番号はステージと切り離し、公開リリースの回数で数える／増える一方／Issue 番号を埋め込まない」に従う。
3. **版の警告**：ランナーの開始表示（`runner.py` が `main の ruleset：…` を出す所、787 行目付近）と `report.py` の出力に1行。形は「いま 0.2.9／見えている最新 0.3.0／更新するコマンド」。比べられないとき「版を比べられません（理由）」。
4. **コマンド名の規則**：`verb-noun`・kebab-case・plugin 名を繰り返さない。許す動詞は、テストの中の短い一覧で決める（一覧そのものは未決 3）。
5. **README**：英語の半分→`---`→`## 日本語`。見出し・コードブロックが両方で同じ。Skills の節に、コマンド名の規則と「renamed from」の注記を英日1行ずつ。

## Data / API Contract
- 入力：`plugin.json`（`version`）・`marketplace.json`・`skills/*/SKILL.md` の frontmatter `name`・README 2本・手元のマーケットプレイスの写し（`~/.claude/plugins/` の下。置き場と形式は未決 1 で確かめる）。
- 版の比べ方：数字3つ（`MAJOR.MINOR.PATCH`）を数として比べる（`0.19.0` は `0.2.1` より新しい。README 69 行目の `sort -V` の注意と同じ理由）。`1.0.0-rc1` のような物の扱いは未決 2。
- 出力：
  - 警告：標準出力に1行（ランナー・レポート）。終了コードは変えない（知らせで夜の走りを止めない）。
  - 版の上げ忘れ：CI が exit 1 と「どのファイルを直したのに版が同じか」を出す。
  - コマンド名：テストが、規則に合わないフォルダ名を列挙して落ちる。
- 書かない物：利用者の `settings.json`・`~/.claude` 全般（読むだけ。001 の「プラグインは `~/.claude` に書かない」と同じ）。

## Integration Conditions
- ランナーの版の比べは `runner.py` の既存の `VERSION`（plugin.json 由来）を使い、新しい読み込みを増やさない。ネットワークに出ない（#122 AC3 の「fetches and installs nothing」）。
- コマンド名を変えると、`README.md`（ルート・plugin）・`PROMISES.md`（または #123 のあとはテスト）・`templates/nightly.sh`・`skills/*/SKILL.md` の相互参照・`test_skill_names.py` の `NEW` が連動する。**1 Issue（#124）で全部そろえる**（途中で一部だけ変えると `test_promises.py` が落ちる）。
- 版を上げる規則（CI）が「出荷物」と呼ぶ範囲：`plugins/axsc-me-bml-loop/` の下から `tests/`・`README.md`・`PROMISES.md` を除いた物と `.claude-plugin/marketplace.json`（範囲の最終決めは未決 4）。
- 004（導入と ruleset）：この CI のジョブ名を必須チェックに入れるかは 004 が決める。010 は版のチェックを**既存の `plugin-ci` ジョブの中の1ステップ**として足し、ジョブを増やさない（ruleset の必須チェック名を変えないため）。
- 011（V字の確かめ方）：Vision Install「リリース判定」の中身（ヒアリング10件・ボイス3件・公開）は 011 が持つ。010 は「公開の道が通る」ことだけを持つ。

## Out of Scope
- 導入の手順そのもの（ruleset・必須チェック・ラベル・`setup` skill の本体）。→ 004。010 は `setup` skill に「自動更新の手順を示す1節」を足すところだけ。
- 実行ファイル（ランナー）の動き全般、`--doctor`（#109）。→ 002。版の警告の1行を足す所だけが 010。
- 各 skill の中身、新しい skill（`audit`・`order`・`tour`・`doctor`）。→ それぞれの spec。010 は名前の規則と一覧（`list-commands`）だけ。
- NG 行ごとのテストの対応づけの仕組みそのもの（#123）。→ 002／011 と重なる。010 は「PROMISES.md を README から外す・リンクを残さない」ところまで（未決 6）。
- Vision Install 本文の plugin 名（いま `development-loop`）の直し。→ 変えるのは Human Judge だけ。010 は食い違いを報告するだけ（下の未決 5）。
- タグ・GitHub Release・告知・ブログ・Directory 登録（「Developer unknown」の解消）。→ 人間ゲート。
- 通知（プッシュ・スマホ）。#122 の Not in this Issue と同じ。
- SaaS 側の版の表示。→ 009。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
依存の順に並べる。0 は調べる作業（Function ではなく、2・3 の前提）。
0. 公式の挙動の確認：(a) `renames` が公式の marketplace スキーマの項目か（実物は使っているが、公式の文面で未確認）、(b) マーケットプレイスの写しの置き場・形式と、そこから最新の版を読めるか、(c) `version` を省いたときの更新（コミットごと）との違い、(d) 自動更新の設定名（`/plugin` → Marketplaces、`extraKnownMarketplaces` の `autoUpdate`）。公式の Plugins reference／Install and manage plugins／Marketplaces の文面を引用して記録する。
1. **コマンド名を `verb-noun` にする**：既存 **#124**（OPEN）。0.3.0 より前。`run-issues`・`prepare-repo`・`write-issue`・`show-report`。`test_skill_names.py` の `NEW`・README・PROMISES の参照を同じ PR で直す。
2. **版の上げ忘れを CI で止める**：既存 **#122 の AC1**。ただし #122 は AC1（CI）・AC2（README と `setup`）・AC3（警告）の3つが入っていて、1 Issue = 1 Function に反する。**#122 を3本に分ける案**：2a CI（#122 の AC1）／2b 自動更新の手順（AC2・AC4）／2c ランナーの警告（AC3）。分けるかは未決 7。
3. **版の警告**（2c）：Function 0(b) に依存。
4. **コマンド一覧の skill**：既存 **#121**。Function 1 のあと（新しい名前を一覧に出すため）。
5. **0.3.0 の公開の準備**：既存 **#51**（PR #55）。Function 1・2a のあと。README の「守れていること・まだのこと」と版・説明の更新まで。タグ・Release は含めない。
6. **PROMISES.md をやめる**：既存 **#123**。010 では README のリンクを外す所まで見る（未決 6）。
7. 既存で足りている物：#4・#7（README の英日化と端末のコマンド。CLOSED）、#107（現在の4つの名前。CLOSED）。新規の Function は無い。ただし README の「規則を述べる節」（コマンド名の規則）は #124 AC2 に入っている。

## 未決（要HJ）
1. マーケットプレイスの写しの置き場所と形式、最新の版を安全に読めるか。確かめ方：`ls ~/.claude/plugins/` と `known_marketplaces.json` 相当を実機で読み、公式の Install and manage plugins と突き合わせる（Function 0）。読めないなら、#122 AC3 は「比べられない」と言うだけの形になる。
2. 版の書式：`MAJOR.MINOR.PATCH` だけにするか、`-rc` などを許すか。0.x の間の上げ方（修正＝PATCH・機能＝MINOR か）。Vision Install は「公開リリースの回数で数える」までしか書いていない。
3. 動詞の許可一覧（#124 AC3 の「テストの中の短い一覧」）。案：`run`・`prepare`・`write`・`show`・`list`・`audit`・`order`・`check`。ぴいすけが決める。
4. 「出荷物」の範囲（CI が版の上げ忘れを見る対象）。案：`plugins/axsc-me-bml-loop/` のうち `tests/`・`README.md`・`PROMISES.md` 以外。`agents/`・`skills/`・`hooks/`・`scripts/`・`templates/` を含めてよいか。
5. Vision Install の `development-loop`（§2・§3・§5。`claude plugin install development-loop@axsc-me-plugins`）が、実物の `axsc-me-bml-loop`（0.2.9）と食い違う。Vision を直すのは Human Judge だけ。いまは旧名の `renames` で移されるが、いつ本文を直すか。
6. #123（PROMISES.md の廃止）を 010 に置くか、002／011 に置くか。NG 行の ID とテストの対応づけの設計は 010 の責務ではない。
7. #122 を 3本に分けるか（1 Issue = 1 Function）。分けるなら既存 Issue を直す人（Middle）と手順。
8. 0.3.0 を出す条件：#124 と #122 の2a が入ったら出す、でよいか。公開の確定は Human Judge。
9. 版を上げる手：PR ごとに人が上げるか、ランナーが PR に版の上げを含めてよいか。案：含めてよい（出荷物を触る PR だけ）。ただし公開（タグ）は人。

## Internal Design
- 版の比べ：`scripts/version_check.py`（新規・標準ライブラリだけ）に、`parse(v)`・`compare(a, b)`・`newest_in(marketplace_copy)`・`message(running, newest)` を置く。`runner.py` と `report.py` は、これを呼んで1行を出すだけ（ランナーに分岐を増やさない）。`python3 -I` で呼ぶ。
- CI：`plugin-ci.yml` の既存ジョブに1ステップ足す。`scripts/check_version_bump.py` が、PR の基点（`origin/main`）との差分から出荷物の変更を見つけ、`plugin.json` の `version` が基点より大きいかを数として比べる。差分が取れない（浅い checkout）ときは `fetch-depth: 0` を使う。
- コマンド名の検査：`tests/test_skill_names.py` に、`verb-noun` の正規表現（`^[a-z]+(-[a-z]+)+$`）と動詞の一覧で、`skills/` のフォルダを検査するテストを足す。frontmatter `name` とフォルダ名の一致は既存。
- README の検査：既存の半分ずつの検査（`readme_halves()`）を、見出しの数・順序・コードブロックの一致（#4 の AC3・AC5）に広げる。#4 は CLOSED だが、検査が機械で残っているかは Function 0 の序でに確かめる（`test_skill_names.py` は注記の行だけを見ている）。
- 偽物にしない：版の警告・上げ忘れの検査はコードとテストが持つ。skill の文面（「新しい版があれば知らせて」）だけで済ませない。

## Error Handling
- 手元の写しが無い・読めない・版が読めない → 「版を比べられません（理由）」を1行出して進む。「最新です」は言わない。夜の走りは止めない（知らせは止める権限を持たない）。
- 版の文字列が規則外（`0.3`・`v0.3.0`・空） → 比べない。警告に「版の書式が読めない」と出す。CI では落とす。
- CI で基点が取れない → 落とす（通すと上げ忘れを見逃す）。メッセージに「`fetch-depth: 0` が要る」と出す。
- コマンド名が規則に外れる・frontmatter とフォルダ名が違う → テストが落ち、該当のフォルダを列挙する。
- 旧名で入れた人：`renames` が効かないときは、README の「Renamed to」に旧→新の入れ直しの手順を残す（動くかは Function 0(a)）。

## Unit Test Conditions
- 版の比べ：`compare("0.19.0","0.2.1")` → 新しいのは `0.19.0`。`compare("0.2.9","0.2.9")` → 同じ。`compare("0.2.9","0.3.0")` → 古い。`parse("v0.3.0")`・`parse("0.3")`・`parse("")` → 不正（例外または None）。
- 警告：running=`0.2.9`・newest=`0.3.0` → 出力に `0.2.9`・`0.3.0` と更新のコマンドを含む1行。running=newest → 警告なし。写しが無い・版が読めない → 「比べられません」を含み、「最新」「up to date」を含まない。
- 警告で何もしない：テストの中で `urllib`・`subprocess`（git fetch・`claude plugin`）の呼び出しがゼロであること（モックで数える）。終了コードが警告の有無で変わらないこと。
- CI の版チェック：一時の git リポジトリで、(a) `scripts/runner.py` を変えて版が同じ → exit 1。(b) 変えて版を `0.2.9→0.2.10` → exit 0。(c) `README.md` だけ変えて版が同じ → exit 0。(d) `tests/` だけ → exit 0。(e) 版を下げた → exit 1。(f) 基点が無い → exit 1。
- コマンド名：`skills/` の全フォルダが `verb-noun` で動詞が一覧にある。`loop-` で始まる・plugin 名を含む名前 → 落ちる。frontmatter `name` ≠ フォルダ名 → 落ちる。旧名（`run`・`setup`・`issue`・`report`）が #124 のあと、README の注記の行以外のどのファイルにも無い。
- `list-commands`（#121）：`skills/` のフォルダが一覧に無いと落ちる。一覧が存在しない skill を挙げると落ちる。skill の `allowed-tools` に書き込みの道具（Write・Edit・Bash）が無い。
- README：ルートと plugin の2本で、英語の半分に日本語の文字（ひらがな・カタカナ・漢字）が無い。`## 日本語` の行が1つ。2つの半分の見出しの数が等しい。コードブロックの本文が英日で一致。
- `marketplace.json`：`plugins[].source` が実在するフォルダ。`plugins[].name` が plugin.json の `name` と同じ。`renames` の値が現在の plugin 名か、その連鎖の途中の名前。
- 端末のコマンド（#7）：README の端末向けのブロックに `${CLAUDE_PLUGIN_ROOT}` が無く、自己テストのコマンドをリポジトリのルートで打つと exit 0。
- テスト名が AC 番号で始まる（既存の規約。`test_AC[0-9]+_`）。

## Issue Readiness Check
- [x] 実物の確認：plugin.json の版・marketplace.json・skill 名・README の構造・plugin-ci.yml が、いまの main の実物のとおり
- [x] 既存 Issue の割り当て：#124・#122・#121・#51・#123 が OPEN、#4・#7・#107 が CLOSED
- [x] 版の知らせは「お知らせだけ」（取らない・入れない・設定を書かない）。止める権限を AI に持たせない設計に反しない
- [x] 公開・タグ・Release・告知は人間ゲートに置いた
- [ ] Function 0：公式の挙動（`renames`・写しの場所・`autoUpdate`）の確認（未決 1）
- [ ] 動詞の一覧（未決 3）・出荷物の範囲（未決 4）・版の書式（未決 2）
- [ ] #122 を分けるか（未決 7）・#123 の置き場（未決 6）
- [ ] Vision Install の plugin 名の食い違い（未決 5。Human Judge）
