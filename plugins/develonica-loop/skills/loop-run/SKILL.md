---
name: loop-run
description: Start, watch, stop, and resume the develonica-loop runner for a repository. Use when someone says "run the loop", "start tonight's loop", "is the loop running", or "stop the loop". 日本語：ランナーを走らせる・見る・止める・再開する。
---

# ランナーを回す

- 走らせる（眠らないように caffeinate で包む）：
  `caffeinate -i python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/runner.py --repo .`
- 何件か選んで：`--only 3 5`。順番だけ見る：`--dry-run`
- 止める：`touch loop/state/STOP`（今の1件が終わったところで止まる）。再開は STOP を消して同じ命令
- 落ちても状態は `loop/state/state.json` に残る。同じ命令で続きから回る

## 終わり方は3つだけ
- 達成：判定（機械）と必須チェックが緑で merge → `loop:done`
- 人に上げる：削除を含む・ごまかしの疑い・ruleset が無い → `loop:human` か `loop:isolated`（理由は Issue のコメント）
- 全体を止める：隔離が続く／認証などの故障／STOP の札。使用量の上限では止まらず、待って続ける

## 起こす仕組み（夜に毎晩）
launchd か GitHub Actions の schedule に、上の命令を登録する。登録は人が行う（人間ゲート）。
