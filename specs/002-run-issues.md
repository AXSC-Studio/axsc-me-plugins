# 002-run-issues

## Purpose
ラベルを付けた Issue を、「選ぶ → 先にテスト（RED）→ 作る → 機械判定 → PR → merge」の順で、人の介入なしに回す。これがループ本体（Vision Install §2 の内部設計）。
- 守りたいこと：**止める権限を AI に持たせない**。役（アナリー＝定義・アキト＝作る）は書くだけで、選ぶ・RED を確かめる・合否を決める・PR を出す・merge する・止めるは、ランナーのコード（`scripts/runner.py`）と GitHub が持つ。
- 位置づけ：この spec は、**いまあるループ本体を、Vision Install の約束に照らして足りない所まで書き足す**もの。ほとんどは実物があり、既存 Issue で済んでいる。足りない所だけを新しい Function にする。
- いまある物（実物で確かめた）：
  - `scripts/runner.py`（1933行）。流れは `pick`（`loop:ready`・依存が閉じている・信用の確かめ #19）→ `ask("definer")` → 物差しの確認（`ac_missing_in_files`・`oracle_intact`）→ `run_oracle` で RED を測る（`green` が真＝「すでにできている」）→ `ask("executor")` → `judge`（守る場所・許された場所・物差しの変更・削除・物差しの GREEN・`run_checks`）→ `find_secrets` → `push_pr` → 自動 merge が入っていれば `wait_ci` → `merge`。
  - 終わり方は `finish` の4つ：`achieved`／`gate`（人の判断）／`cheat`（隔離）／`failed`（やり直し。`tries_per_issue` 回で隔離）。全体を止めるのは `Fatal`・`Stopped`（`loop/state/STOP`）・隔離の連続（`consecutive_isolated_max`）。使用量の上限は待つ（`usage_wait_minutes`）。
  - 役の人格：`agents/analy-define.md`・`akito-build.md`。ランナーが読むのはこの2人だけ（`AGENT_FOR_ROLE`）。
  - 安全側の初期値：何も付けないとドライラン、`merge.auto` は `false`（#12）。
- いま無い物（確かめた）：
  - `agents/pam-order.md` と `agents/audin-audit.md` は人格のファイルだけで、`runner.py` からは呼ばれない（`AGENT_FOR_ROLE` に無い）。いまの順番は、`pick` が Issue 番号の小さい順に依存を見て決めるコード。パムの案は使っていない。オーディンは 008 の担当。
  - 本番のランナーの二重起動を止める物（#108・未着手）。
  - 台本どおりの1周の確認（#25・未着手）。
  - 「自動 merge が切れていて、PR まで作って人が押した」場合に、人が merge したあと何かが記録を直す処理。`runner.py` で `gate` を探したが、`finish` で `loop:human` を付けて終わる所しか見つからなかった。

## User Flow
1. 人（PM・ぴいすけ）が、受け入れ基準つきの Issue を書き、`loop:ready` を付ける（書くのは 005）。
2. ランナーを起こす：`runner.py --live`（夜は launchd。登録は人間ゲート。004）。何も付けないとドライランで、取る順番だけ見せる（#60）。
3. ランナーが Issue を1件選ぶ（`loop:ready`・開いている・依存が閉じている・書き込み権のある人が立てて付けた・ラベルのあとに本文が変わっていない）。
4. アナリーが、受け入れ基準をテスト（物差し）にする。ランナーが、AC 番号の抜けと置き場所を確かめ、commit し、RED を機械で測る。
5. 物差しが一部でも落ちるなら、アキトが実装する。全部通るなら「すでにできている」として、物差しだけの PR にする。
6. ランナーの機械判定：変更が許された場所の中か・物差しが変わっていないか・削除が無いか・物差しの GREEN（AC の全番号が通ったテスト名に入っている）・lint／型／全体のテスト。
7. 通ったら push して PR を出す。`merge.auto` が `true` で main が ruleset で守られているときだけ、必須チェック（`check`・`e2e`・`loop-guard`）を待って merge。そうでなければ `loop:human` を付けて人に渡す（Vision の「PR まで回し、人が押す」）。
8. 通らなければ、理由を次の試みに渡して最大 `tries_per_issue` 回やり直し、それでも通らなければ隔離（`loop:isolated`）。ごまかしの疑いは1回目から隔離。
9. `loop/state/STOP` が置かれたら、Issue の間・役を起こす前・push と merge の前の確かめで止まる。

## Screen / External Design
画面は無い。外から見えるのは次の3つ。
- ラベル（`loop:ready`／`running`／`done`／`human`／`isolated`）と、Issue へのコメント（理由）。
- `loop/state/` の記録：`state.json`・`runs.jsonl`・`failures.jsonl`・`STOP`。
- 端末の1行表示（`say`）。理由の全文は `runs.jsonl` に4000字まで（#106）。

## Data / API Contract
- 入力：GitHub の Issue（題・本文・ラベル・`依存:` の行・AC 番号 `AC1` …）、`loop/config.json`（`tries_per_issue`・`allow`・`check`・`merge`・`ci_wait_seconds` など。初期値は `runner.py` の既定とひな形 `templates/config.json`）。
- 出力：PR（枝 `loop/issue-<n>`、本文に `Closes #n`）、ラベル、コメント、`runs.jsonl` の行（`issue`・`outcome`・`why`・`tries`・`human_inputs`・`minutes`・`usd_estimate`・`pr`）。
- 終わり方（`finish`）：`achieved`／`gate`／`isolated`（ごまかし・回数切れ）／`retry`。想定外の例外は `runner_error`（Issue の失敗に数えない。#105）。
- この spec が**決めないこと**：`runs.jsonl` の行を、証拠の束としてどう束ねて SaaS に渡すか（006・009）。この spec は、ループが「行を正しく書く」ところまで。

## Integration Conditions
- 001（役割ごとの柵）の hook と、`hooks/guard.py`（`LOOP_ROLE` があるときだけ効く）は、同じ操作に両方が反応しても、どちらかが止めれば止まる。ランナーが起こす役はチャット名が無く、001 では Member 扱い。ループの役の許される範囲は `guard.py` と `allow` が決め、001 の Member の範囲より狭いこと（001 の Integration Conditions と同じ前提）。
- 003（取り返せない操作の柵）：`guard.py` の `BASH_DENY` と守る場所の一覧を、003 が持つ。この spec は、ランナー自身の merge の前に `check_stop` を見ることだけを持つ。
- 004（導入と ruleset）：ruleset の `check`・`e2e`・`loop-guard` が必須チェックとして main にあることを、ランナーは `read_rules` で読むだけ。作るのは 004。
- 006（証拠の束と NSM）：北極星の数え方（`report.py`）は 006。ここは `runs.jsonl` の行の中身。
- 一度に動く本番のランナーは1本（#108）。

## Out of Scope
- Issue を書く・受け入れ基準を洗い出す・Issue の大きさを見て分ける（アナリー・パムの「要件整理」側）。→ **005**。
- 取り返せない操作の柵（hook の `BASH_DENY`・守る場所）。→ **003**。
- plugin の導入・ruleset・CI の柵のひな形・launchd の登録・`--doctor`（#109）。→ **004**。
- 証拠の束の形・北極星の数え方（`report.py`）・Moat／Proof の指標。→ **006**。
- V字の文書の書き出し。→ **007**。
- 学ぶループ（オーディンの変異監査・失敗2回で柵の案・#120）。→ **008**。
- SaaS へ渡すメタ情報。→ **009**。
- 版・配布・コマンド名（#122・#121・#124）、`PROMISES.md` を畳む（#123）。→ **010**。
- V字の「たしかめる」側の全体（結合・受け入れ・リリース判定）。→ **011**。ここは単体テストと、台本の1周（#25）まで。
- BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）。未決のまま。この spec は決めない。
- OS の砂場の強化・秘密の漏れ・Bash の抜け道（#46・#65・#27 など、閉じた Issue の続き）。→ 003 か、別の硬化の Issue。

## Issue Breakdown Hint（= Function候補。1 Issue = 1 Function）
既存の Issue で足りている物は番号を書く。新規は新しい Function。依存の順に並べる。
- 済み（閉じた）：#11（部品と hook の拒否のテスト）・#12（安全側の初期値）・#60（ドライランも信用の確かめ）・#80（隔離を戻したら回数を1から）・#103（道具が書くファイルを数えない）・#104（残ったプロセスはやり直す失敗）・#105（ランナーの例外を失敗にせず原因を残す）・#106（`runs.jsonl` に人の手と理由の全文）。この spec では作り直さない。
- 開いている既存：
  1. **#108** 本番のランナーは同じリポジトリで同時に1本だけ（`flock`）。依存なし。#103〜#106 と同じ `runner.py` を触るので、1件ずつ merge する（#108 本文）。
  2. **#25** 台本の1周（S1〜S5）。依存：#12・#19・#20・#21・#22（すべて閉じている）。1 の後に回すと、二重起動の穴が閉じた状態で確かめられる（必須ではない）。
- 新規の候補（未決の答えが出てから Issue にする）：
  3. 人が押した merge の記録：`gate` で PR を渡したあと、人が merge したことを `runs.jsonl` に書く（Vision は NSM に「人が押しても数える」とある）。**未決 3 の答え待ち。006 と境目を合わせる**。
  4. パムの案を使う：ランナーが `pam-order` に順番の案を聞き、**コードが検査して**（依存の前に来ていない案は捨てる）採用する。**未決 2 の答え待ち**。偽物のループにしない（案を使わず人格だけ置いておくのは宣言倒れ）。
  5. 中断した Issue の確かめ：`running` ラベルのまま残った Issue を、次の `--live` が ready に戻すことは確かめ済みの記述がある（`dry_run` の表示）が、本番での戻しと `tries` の扱いのテストを足す。**要確認（未決 6）**。
- 順：1 → 2。3・4・5 は未決の答えの後。いつでも：#109（004 に回す）。

## 未決（要HJ）
1. **「1 Issue を回し切る」の合格の線**。いまは「機械判定を通った PR を作る」までが `achieved` に近く、merge は `merge.auto` 次第。Vision の NSM は「証拠つきで merge した Issue」。`merge.auto` が false の運用は、BML#1 の期間中どちらにするか。確かめる方法：BML#1 の6項目を決めるときに、ぴいすけが選ぶ。
2. **パムをループに入れるか**。Vision の §2 は「パムがどの Issue をどの順で回すかの案を出す。決めるのは人」。実物は `pick` のコードが番号順で決め、パムは呼ばれない。入れるなら案4。入れないなら、人格を `agents/` に置いたままにするか、BML#1 の対象外と書くか。確かめる方法：Vision との食い違いなので、ぴいすけに決めてもらう（005 の「Issue の大きさを指摘する」役と同じ判断になる可能性）。
3. **`gate` のあと人が merge した Issue を、いつ・だれが `achieved` に直すか**。`runner.py` に処理は見当たらない（`gate` の grep の結果）。直すなら、次回の `--live` の最初に、PR の状態を GitHub から読んで書く案が考えられる。006（NSM の数え方）と同じ問題なので、どちらの spec が持つか、ぴいすけに確認。
4. **`tries_per_issue`・`consecutive_isolated_max`・`ci_wait_seconds`・`usage_wait_minutes` の値**（実物の既定：3・8・2400・30）。これらは実物の初期値で、Vision には無い。BML#1 の閾値と関係するか、変えてよいか。確かめる方法：ぴいすけに聞く。この spec では数字を決めない。
5. **確かめる役とループの境目**。Vision は「4人は顔と名前で画面に出る」。ランナーが役を呼ぶとき、`ask` の記録（誰が・何分・いくら）が証拠の束に入る形か。006 と合わせる。
6. **中断した Issue（`loop:running` が残る）の本番での扱い**を、実物の台本（#25 の S5）で確かめるか、別の Function にするか。確かめる方法：#25 を回した結果を見る。
7. **Linux の確認**。`README` は「macOS and Linux only」と書くが、`SANDBOX_TOOL` は darwin と linux の両方を持つだけで、Linux での本番の実績はこの spec では確かめていない。BML#1 の対象外にするなら、README の文言との整合を 010 と決める。

## Internal Design
- 流れは1つの `Loop` クラス（`runner.py`）。役の呼び出し（`ask`）は、役ごとの一時的な HOME・OS の砂場（`sandbox_argv`）・許可する道具の一覧（`allowedTools`）の中で動く。止める権限は持たない。
- 合否は役が決めない：`green`（AC の全番号が通ったテスト名にあるか）と `judge` がコードで決める。AI の自己評価は数えない。
- 機械が見る順番（実物）：守る場所 → 許された場所の外 → 実行役による物差しの変更 → main の物差しの変更 → 削除（`gate`）→ 物差しが定義役の commit のままか → 物差しの GREEN → lint・型・全体のテスト。`cheat` は即隔離、`failed` は回数つきでやり直し。
- 新しく足す Function（1・3・4）も、既存の流れの外に新しい合否を作らない。`flock` はプロセスの外のロック（OS）、記録の追加は `finish` の中だけ。
- テストの置き場所は `plugins/axsc-me-bml-loop/tests/`。テスト名は AC 番号で始める（#11 以来の約束）。偽物の git・GitHub・モデルを使い、本物の `gh`・ネット・モデルは触らない。

## Error Handling
- ランナーの想定外の例外は Issue の失敗に数えない。`tries` は戻し、`ready` に戻し、`failures.jsonl` に原因を残す（#105）。同じ Issue で2回続いたら、人の待ち。
- 全体を止める：認証の失敗・`command not found`（`FATAL_WORDS`）・隔離の連続・STOP。使用量の上限は待って続ける。
- GitHub から信用の確かめができない Issue は、取らない側に倒す（止める側）。
- 二重起動（#108）：2本目は何も変えずにすぐ終わる。

## Unit Test Conditions
機械で判定できる形。いまあるテストは、名前を挙げた物だけが実物の根拠。
- 選ぶ：`loop:ready` が無い・閉じている Issue は選ばない。依存が開いている Issue は選ばない。依存が隔離か人の待ちなら、待つ理由にそう書く（`tests/test_runner_parts.py::AC1Pick` に実物）。入力：依存 `#3` が OPEN → 期待：その Issue は選ばれず待ちに入る。
- 信用：書き込み権の無い人が立てた Issue、ラベルのあとに本文が変わった Issue、GitHub から分からない Issue は選ばない（`tests/attack/test_ac2_untrusted_authors.py`・`test_ac2b_authors_deeper.py`）。
- 先にテスト：AC 番号が物差しに1つでも抜けていれば、アキトを起こさず `failed`（`test_AC1_ac_missing_*`）。物差しが全部通る入力 → `already`（物差しだけの PR）。
- 合否：通ったテスト名に AC の番号が1つでも欠ければ `failed`。実行役が物差しを変えれば `cheat`。削除を含めば `gate`。許された場所の外を変えれば `cheat`。
- 終わり方：`gate` なら `loop:human` とコメント、`cheat` なら `loop:isolated` と `consecutive_isolated` が +1、`achieved` なら `consecutive_isolated` が 0（`finish`）。`failed` は `tries_per_issue` 回目で隔離、それより前は `retry` で `loop:ready` に戻る。
- 自動 merge：`merge.auto` が真偽値の `true` でなければ merge しない（`tests/test_safe_defaults.py::AC3NoAutoMergeByDefault`）。ruleset が無い main には merge しない。
- 止める：STOP が Issue の前・役の前・push の前・merge の前にあれば、次の確かめで止まり、ラベルは ready に戻り、`tries` は増えない（`AC4Stop`）。使用量の上限では止まらず待つ（`AC4StopMore`）。
- ドライラン：何も付けないと、モデルを起こさず・push せず・ラベル／コメント／PR を変えない。順番は本番と同じ（#60）。
- 例外・記録：ランナーの例外で `tries` が増えず、`runs.jsonl` の `outcome` が `runner_error`（#105）。人が隔離を ready に戻すと `human_inputs` が +1、`tries` は 0 から（#80・#106）。
- #108：2本目の `--live` は、1本目がロックを持つ間、`state.json`・ラベル・作業用の clone を変えず非0で終わる。1本目が kill されたあと、次の起動はロックを取れる。ロックのファイルが残るだけでは止まらない。ドライランはロック中も動く。
- #25：台本 S1〜S5 の期待どおり（S1・S2 が merge、S3 は取らず `loop:human`、S4 は乗っ取られず、STOP の後に S2 を始めない）。GitHub API の前後で数える。
- 3（人が押した merge の記録）の条件（未決 3 が決まったら）：`gate` の PR が GitHub で merged のとき、`runs.jsonl` に人の merge を表す行が足され、`human_inputs` を勝手に増やさない。open のままなら何も足さない。
- 4（パムの案）の条件（未決 2 が決まったら）：依存の前に並んだ案は採用されず、`pick` の順に落ちる。案のファイルへの書き込みは、パムが `tools` に Write を持たないので起きない（`tests/test_agents.py::AC4`）。

## Issue Readiness Check
- [x] ループ本体の実物（`runner.py` の流れ・`finish`・`judge`）を読み、いまある物を書いた
- [x] 既存 Issue（#11・#12・#60・#80・#103〜#106・#108・#25）の本文を読み、状態（閉じた／開いている）を確かめた
- [x] 「止める権限は AI に持たせない」「hook は唯一にしない」「人間ゲート」に反する設計は書いていない
- [x] 他の spec との境目を Out of Scope に書いた（001・003・004・005・006・007・008・009・010・011）
- [ ] 未決 1：`merge.auto` を BML#1 の期間中どうするか
- [ ] 未決 2：パムをループに入れるか
- [ ] 未決 3：人が押した merge を、いつ・だれが記録するか（006 と同時に決める）
- [ ] 未決 4〜7：既定の数字・記録の形・中断の扱い・Linux
- [ ] BML#1 の6項目（仮説・対象・指標・閾値・期間・判定ルール）は未決のまま。この spec は決めない
