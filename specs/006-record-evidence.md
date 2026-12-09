# 006-record-evidence

## Purpose
Vision Install の約束は「1 Issue ごとの証拠の束（仕様 → 先に書いたテストの RED → 実装 → 機械判定 → 必須チェック → merge）が見え、そのまま社内の承認に出せる」（§5 UX 3）と、NSM ＝「証拠つきで merge した Issue の件数 / 週」（§4）。いまのプラグインは、記録はあるが、**束になっていない**ことと、**NSM の数え方が Vision と違う**ことが、実物で確かめられた。この spec は、その2つを直す。
- 守りたいこと：証拠の束は、AI の自己評価でなく、機械が測った記録と GitHub の事実だけで作る。NSM は、その束がそろった Issue だけを数える。人が merge しても数える。数え間違い（過大も過小も）を機械のテストで止める。
- 位置づけ：ここは「記録と数」の層。止める権限は持たない（Vision：止める権限は AI に持たせず、ランナーのコードと GitHub が持つ）。束と NSM は読むだけの出力で、ループの動きは変えない。

### いまある物（実物で確認）
- `scripts/runner.py` の `log()`（709行）が `loop/state/` に5本の `.jsonl` を追記する：`runs.jsonl`（Issue ごとの試行の結果：`outcome`・`why`・`tries`・`human_inputs`・`minutes`・`usd_estimate`・`pr`）、`roles.jsonl`（役の呼び出し・砂場の設定。#84）、`trace.jsonl`（`kind=red`・`sandboxed`・`prepare` など）、`failures.jsonl`（`cause`・`detail`。#105 で `runner_error` を含む）。
- #84（砂場の記録）・#105（`runner_error` は Issue の失敗にしない）・#106（`human_inputs` の実数・`why` を4000字まで）は、すべて CLOSED。`tests/test_sandbox_records.py`・`test_runner_error.py`・`test_record_truth.py` が固めている。
- `scripts/report.py`（34行）：`runs.jsonl` の Issue ごとの最後の行を数え、北極星を「この7日の `outcome=achieved` かつ `human_inputs==0`」と出す。`tests/test_report_north_star.py` と `PROMISES.md` の NG 行（「達成していない回を北極星に数えない」）が固めている。skill は `skills/report`。
- GitHub は、merge 済み PR の `mergedAt`・`mergedBy`・`mergeCommit`・`statusCheckRollup`（必須チェックの結果）を返す（`gh pr view <n> --json …` で本リポジトリの #126 を読んで確認）。

### 実物で見つかった食い違い（この spec で直す）
1. **NSM の定義が違う。** Vision は「人が merge しても数える。人の介入0の率は分解の②（質）で、NSM ではない」。いまの `report.py` は「人の介入0」まで NSM に含める。#106 も「北極星の数え方を変えるのは別の決定」と書いて残している。
2. **人が merge した Issue は、ループの記録では `gate`（PR まで回し、人が押す）で終わり、その後の merge をランナーが見ない。** `runner.py` の `("gate", "PR #… を作った。… merge は人が行う")`（1737〜1741行）。merge 済みかを `runs.jsonl` は知らず、NSM に入らない。Vision は「merge が自動でも人が押しても数える」としている。
3. **`achieved` は「すでにできていた（物差しだけ足した）」も含む**（1540・1748行）。実装の証拠の束としては RED が無い。Vision の NSM の定義（先に書いたテストの RED を含む）に照らして数えるかは決まっていない。
4. **1 Issue の束がどこにも無い。** RED の結果は `trace.jsonl`、判定は `runs.jsonl`、役の呼び出しは `roles.jsonl` に散らばり、`wait_ci`・`merge` の結果と merge のコミットは、`log()` を呼ぶ行（grep で全件確認）に無い。定義役の commit（`rec["definer_sha"]`）は `state.json` にだけある。

## User Flow
1. ランナーが Issue を1件回す。各段階（定義・RED・実装・機械判定・PR・必須チェック・merge）の結果を、これまでどおり `loop/state/*.jsonl` に追記する。足りない段階（必須チェック・merge・merge した人）の記録を足す。
2. 人が PR を押して merge した Issue（`gate`）は、あとの実行（または `report`）が GitHub に問い合わせ、merge の事実を束に足す。
3. 誰かが `report` を呼ぶ（`python3 -I scripts/report.py --repo .`）。1 Issue ごとの束と、週ごとの NSM とその分解（①②③）が出る。
4. 束の欠けは、欠けた段階の名前つきで出る（「RED の記録なし」など）。欠けのある Issue は NSM に数えず、数えなかった理由を出す。
5. 束と NSM の読み手は、PM（人）・SaaS（009 が受け取るメタ情報）・V字の文書の書き出し（007）。

## Screen / External Design
画面は無い。外から見えるのは次の2つ。
### 1. 1 Issue の証拠の束（`loop/state/evidence/issue-<N>.json`、案。置き場所は未決）
段階ごとに、事実と出どころを1行ずつ持つ。コードの本体・差分・秘密は入れない（SaaS にはメタ情報だけ渡す約束。Vision §3）。
| 段階 | 入れる物（案） | 出どころ（既存） |
|---|---|---|
| 仕様 | Issue 番号・受け入れ基準の ID 一覧 | GitHub の Issue |
| RED | 定義役の commit・`total`/`passed`/`failed`/`broken` | `trace.jsonl` の `kind=red`・`state.json` の `definer_sha`（足す：束への写し） |
| 実装 | PR 番号・head の commit | `runs.jsonl` の `pr`（足す：commit） |
| 機械判定 | 判定の結果と、判定役の `ごまかし` の有無 | `runs.jsonl` の `outcome`・`failures.jsonl`（足す：判定の結果そのもの） |
| 必須チェック | チェックごとの名前と結論 | 足す（GitHub の `statusCheckRollup`） |
| merge | `mergedAt`・`mergedBy`・merge の commit・自動か人か | 足す（GitHub の PR） |
| 人の手 | `human_inputs`・隔離から戻した回数 | `runs.jsonl`（#106） |
| 費用 | `minutes`・`usd_estimate` | `runs.jsonl`・`roles.jsonl` |
- 束は、**機械が測った値と GitHub の値だけ**で作る。AI の `said`（言ったこと）は、束の判断には使わない。
### 2. `report` の出力
- Issue ごとの束の一覧（欠けた段階つき）、NSM（週ごと）、分解 ①ループが拾った Issue の件数 ②人の介入0の率 ③1件あたりの費用（Vision の分解）。K3（週5件以上）は、数を並べて見せるだけで、判定はしない。

## Data / API Contract
- 入力：`loop/state/{runs,roles,trace,failures}.jsonl`・`state.json`、GitHub の PR・チェックの事実（`gh`）。出力：束（JSON）、`report` の文字列。
- **NSM の数え方（Vision §4 のとおり。案）**：ある週に、束の全段階がそろい、`mergedAt` がその週に入る Issue を1件と数える。週の切り方・タイムゾーンは未決。
- 数えない物：`runner_error`（#105）・`gate` で merge されていない物・`isolated`・`retry`・束に欠けがある物。同じ Issue を2回数えない（1 Issue = 1 件。再試行は数えない）。
- `human_inputs` は NSM の条件にしない。分解②の率として別に出す（食い違い1）。
- 古い行：`human_inputs` の無い行は 0（#106 AC3 のまま）。束が無い古い Issue は「束なし」と出し、推測で埋めない。
- 追記だけ。既存の行の意味は変えない（`v` の版つき）。`report` は読むだけで、状態を書き換えない。

## Integration Conditions
- `runner.py` が書く記録を足すとき、既存の PROMISES の NG 行（`tests/test_promises.py` が見る）と、#84・#105・#106 のテストを壊さない。
- 003（取り返せない操作の柵）が保護する `loop/**` の書き込みは、ランナーのコードだけが行う。束を書くのもランナー。役（アナリー・アキト）は書けない。
- 北極星の変更は、`PROMISES.md` の NG 行と `tests/test_report_north_star.py`（いまの「人の介入0」を固定）の書き換えを伴う。変更の理由は Vision の §4 を根拠に Issue に書く。
- 007（V字の文書）と 009（SaaS）は、この束の JSON の項目名を読む。項目名を変えるときは両 spec と合わせる。

## Out of Scope
- V字の文書への書き出し（007。束を読んで V字の各段に当てる所）。
- SaaS へ渡すメタ情報の形・送り方・個人情報の除き方（009。束はその元の物で、送らない）。
- Moat Metric（導入から30日後も週1件以上のチーム割合）と Proof Metric（PM が社内承認を通した件数）の計算。チーム・導入日・承認の事実は、プラグインの外（SaaS・人）にある（009 と BML#1 の計測）。
- 監査から学ぶ（`failures.jsonl` から柵の案を作ること）。#120 と 008 が持つ。
- 数字の決め：K3（週5件）・K1・K2 の判定、BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）。未決のまま。
- 柵（001・003）・ループ本体の動き（002）・Issue を書く（005）・版や配布（010）。
- 承認の事実（人が「承認した」こと）の記録。束は merge までを扱う。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
既存で足りている物：記録の砂場（#84）・`runner_error` の分離（#105）・`human_inputs` の実数と理由の全文（#106）。新規は次のとおり。0 は調べる作業。
0. 実機の確認：人が merge した PR を、あとから `gh pr view --json mergedAt,mergedBy,mergeCommit,statusCheckRollup,headRefOid` で束にできるか。必須チェックの名前がリポジトリごとに違っても読めるか。実物の `runs.jsonl`（loop-engineering-test のドッグフーディング）が手元に無ければ、台本の1周（#25）の出力で代用する。
1. 束の形（スキーマ）を決める：段階・項目名・版（`v`）・欠けの表し方。007・009 と合わせる。→ 他の全部の前提。
2. ランナーが、必須チェックの結果と merge の事実（自動の merge）を束に書く。
3. `gate`（人が押す）で止まった Issue の merge を、あとから GitHub で確かめて束に足す（食い違い2）。
4. 束を Issue ごとに組み立てる関数（`report` が使う）。欠けた段階の名前を返す。
5. NSM の数え方を Vision に合わせる（食い違い1・3）。`report.py` と `PROMISES.md` の NG 行とテストを書き換える。依存：2・3・4。
6. `report` に分解 ①②③ と、数えなかった理由を出す。
7. `skills/report` と README（EN/日本語）の説明を、新しい数え方に合わせる。
依存の順：0 → 1 → 2・3 → 4 → 5 → 6 → 7。

## 未決（要HJ）
- 060：NSM の「人の介入0」を外してよいか。Vision §4 は「merge が自動でも人が押しても数える」。いまの実装・PROMISES・テストは「人の介入0」。確かめ方：ぴいすけに、どちらを正にするか聞く（Vision が上位なので、Vision どおりに直す案）。
- 061：「すでにできていた（物差しだけ足した）」Issue を NSM に数えるか。Vision の括弧は「先に書いたテストの RED」を含む。数えない案（RED が無い）と、数える案（物差しの追加は証拠）がある。確かめ方：実物の記録で、この種の Issue が何件あるかを数える。
- 062：週の切り方（直近7日か、暦の週か）とタイムゾーン。いまは「いまから7日前まで」。Vision は「/ 週」だけ。
- 063：束の置き場所（`loop/state/evidence/` のファイルか、`runs.jsonl` の拡張か）。置き場所が `loop/**`（保護される場所）なので、003 の保護の範囲と合わせる。
- 064：必須チェックの「そろった」の定義。必須チェックは顧客のリポジトリの ruleset で決まる（004 のテンプレート `ruleset.json`）。チェックの名前を束に写すだけにし、足りているかの判断は ruleset に任せる案。確かめ方：004 の `ruleset.json` と合わせる。
- 065：人が押した merge を、いつ・誰が確かめるか（次の `run` の最初か、`report` を呼んだときか）。`report` は読むだけの方針と、GitHub への問い合わせが衝突しないか。
- 066：古い記録（束なし）を NSM に入れるか。入れない案（推測で埋めない）。
- 067：束に入れる値と、顧客のコード・秘密が混ざらない確認（`redact` の再利用）。

## Internal Design
- 束の組み立ては `scripts/` の小さな関数群にする（標準ライブラリだけ・`python3 -I`）。`report.py` と `runner.py` の両方が使い、数え方を1か所にする（二重実装しない）。
- ランナーが書く足し分は、`log()` の既存の形（`ts`・`v`・名前つきの追記）をそのまま使う。
- GitHub への問い合わせは `gh` を使い、失敗したら「不明」と書く（数えない側に倒す。過大に数えない）。
- 数え方は辞書でなく関数に1つ：入力＝束の一覧、出力＝（週ごとの件数、数えなかった理由）。純関数にして、テストで固める。
- 北極星の定義は README の1か所に書き、`report` の出力・`skills/report`・PROMISES の NG 行が同じ言葉を使う。

## Error Handling
- 記録ファイルが無い・壊れた行：その行を飛ばし、飛ばした数を出す。全体は止めない（`report` は読む側）。
- GitHub に問い合わせできない：その Issue の merge は「不明」とし、NSM に数えず、理由に「GitHub に問い合わせできなかった」と出す。
- 束の欠け：欠けた段階の名前を出す。推測で埋めない。
- ランナーが束を書けない：ループは止めず、`failures.jsonl` に `cause` を書く（記録の失敗でループを止めない）。ただし NSM には数えない。

## Unit Test Conditions
- NSM：全段階がそろい `mergedAt` が当週の Issue 1件 → 1。`mergedBy` が人でも自動でも 1。
- NSM：`human_inputs=2` で全段階がそろった Issue → 1（人の介入は条件にしない。未決060で決まった向きに合わせる）。
- NSM：`outcome` が `runner_error`・`isolated`・`retry`・`gate`（merge 前）の Issue → 0。
- NSM：RED の記録の無い束 → 0 で、理由に「RED の記録なし」が出る。必須チェックの結論が `FAILURE` の束 → 0。
- NSM：同じ Issue の2回目の試行が `achieved` → 合計 1（二重に数えない）。
- NSM：`mergedAt` が8日前 → 当週は 0。週をまたぐ境界の1秒前・後で別の週に入る（週の定義は未決062の決定に従う）。
- 束：`runs.jsonl`・`trace.jsonl`・`state.json` の入った作業ディレクトリから、Issue ごとに、段階（仕様・RED・実装・機械判定・必須チェック・merge）のキーがすべて出る。欠けは null でなく「欠け」の印と段階名。
- 束：`said`（AI の発言）に「全部通りました」と書いてあっても、束の判断が変わらない。
- 束：`sk-…` 形の秘密を含む `why` が、束では伏せられる（`redact`）。コードの差分の本文が束に入らない。
- 古い行：`human_inputs` の無い行は 0 として読める（#106 AC3 のテストが緑のまま）。
- GitHub の問い合わせ失敗（`gh` が非0）：数えない・理由に出る・`report` は exit 0。
- 追記の保証：`report` を2回呼んでも、`loop/state/` のファイルが変わらない。
- 既存：`test_report_north_star.py`・`test_record_truth.py`・`test_sandbox_records.py`・`test_promises.py` が、書き換えた分を除いて緑。

## Issue Readiness Check
- [x] 既存の記録（#84・#105・#106）・`report.py`・テスト3本・PROMISES の NG 行を実物で確認した
- [x] 食い違い（NSM の定義・人が押した merge・「すでにできていた」・束の欠け）を実物で特定した
- [x] 止める権限を持たない・読むだけ・AI の自己評価を数えない、を設計に入れた
- [ ] 未決060：NSM から「人の介入0」を外す向き（ぴいすけの決定が要る）
- [ ] 未決061〜067（週の切り方・置き場所・必須チェックの定義・merge の確認の時機）
- [ ] Function 0：人が押した merge を GitHub から束にできることの確認
- [ ] 007・009 との束の項目名のすり合わせ（Function 1）
