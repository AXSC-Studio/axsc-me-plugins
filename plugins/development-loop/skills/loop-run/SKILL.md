---
name: loop-run
description: Start, watch, stop, and resume the development-loop runner for a repository. Use when someone says "run the loop", "start tonight's loop", "is the loop running", or "stop the loop". 日本語：ランナーを走らせる・見る・止める・再開する。
---

# ランナーを回す

- 走らせる（眠らないように caffeinate で包む）：
  `caffeinate -i python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/runner.py --repo . --live`（`--live` を付けないとドライランで、何も変えない）
- 何件か選んで：`--only 3 5`。順番だけ見る：何も付けない（`--dry-run` も同じ。`--live` と一緒には付けられない）。自動 merge は `loop/config.json` の `"merge": {"auto": true}` のときだけ
- 止める：`touch loop/state/STOP`（Issue ごと・役を起こす前・push と merge の前に札を見て、次の確かめで止まる。途中の Issue は ready に戻し、main は変えない）。再開は STOP を消して同じ命令
- 落ちても状態は `loop/state/state.json` に残る。同じ命令で続きから回る

## 終わり方は3つだけ
- 達成：自動 merge が入っているときだけ、判定（機械）を通った PR の必須チェックを待ち、緑なら merge → `loop:done`。自動 merge が入るのは、main の ruleset が PR 必須・必須チェックあり・承認の数が0で、かつ `loop/config.json` の `merge.auto` が `true` のとき（初期設定は `false`）。切ってあるときは、判定を通った PR を作るところまでで、必須チェックは待たずに `loop:human` で人に渡す。必須チェックが緑になったら、人が merge する
- 人に上げる：削除を含む・ごまかしの疑い・自動 merge が切ってある → `loop:human` か `loop:isolated`（理由は Issue のコメント）
- 全体を止める：隔離が続く／認証などの故障／STOP の札。使用量の上限では止まらず、待って続ける

## 起こす仕組み（夜に毎晩・macOS の launchd）
登録は人が行う（人間ゲート）。AI は手順を示すだけで、launchctl は打たない。

1. プラグインを project に入れておく（`claude plugin install development-loop@develonica-io-plugins --scope project`）
2. 起動口をリポジトリの `loop/` へ写し、PR で main に入れる（ホーム直下にフォルダを作らない）：
   `cp ${CLAUDE_PLUGIN_ROOT}/templates/nightly.sh loop/nightly.sh && chmod +x loop/nightly.sh`
3. plist を作る（`<名前>` と リポジトリの絶対パスを入れる）：
   `sed -e "s|__NAME__|<名前>|" -e "s|__NIGHTLY__|<リポジトリの絶対パス>/loop/nightly.sh|" -e "s|__REPO__|<リポジトリの絶対パス>|g" ${CLAUDE_PLUGIN_ROOT}/templates/launchd.plist > ~/Library/LaunchAgents/io.develonica.loop.<名前>.plist`
4. 登録：`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.develonica.loop.<名前>.plist`
5. 今すぐ1回試す：`launchctl kickstart gui/$(id -u)/io.develonica.loop.<名前>` → `loop/state/nightly-日付.log` を見る
6. やめる：`launchctl bootout gui/$(id -u)/io.develonica.loop.<名前>`（一晩だけ休むなら `touch loop/state/STOP`）

注意：Mac が眠っていると起きない。`sudo pmset repeat wakeorpoweron MTWRFSU 00:55:00` で起こすか、電源につないでおく。起動口は `caffeinate -i` で回している間は眠らせない。

## Must not┊ダメ
- NG: 削除を含む変更を、人の承認なしに merge する — enforced: runner scripts/runner.py
- NG: ごまかしの疑い（許された場所の外の変更・物差しの変更）を merge する — enforced: runner scripts/runner.py
- NG: 止める札（`loop/state/STOP`）があるのに、次の Issue を始める — enforced: runner scripts/runner.py
- NG: 使用量の上限に当たったことを理由に、全体を止める — enforced: runner scripts/runner.py
- NG: `loop/config.json` の `merge.auto` が真偽値の `true` でないのに、自動で merge する — enforced: runner scripts/runner.py

## Declared, not enforced yet┊宣言だけ（まだ強制していない）
- AI が `launchctl` を打つ（登録は人が行う）。hook は `launchctl` を止める決まりを持たず、ランナーが起こした役（`LOOP_ROLE` がある）にしか効かない
