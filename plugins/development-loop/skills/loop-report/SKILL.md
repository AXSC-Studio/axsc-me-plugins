---
name: loop-report
description: Summarize what the development-loop runner did (achieved, isolated, waiting for a human, retries, minutes) and the north-star metric. Use when someone asks "how did last night's loop go" or wants the loop report. 日本語：ランナーの結果と北極星をまとめる。
---

# ループの結果を見る

`python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/report.py --repo .`

北極星は「人の介入 0 で達成に着いたループの数／週」。`loop/state/runs.jsonl` の `outcome=achieved` かつ `human_inputs=0` を数えます。
隔離と人の待ちは、理由ごとに数え、同じ理由が2回あれば柵（hook か回帰テスト）を足す候補として挙げます。

## Must not┊ダメ
- NG: 達成していない回（人の待ち・隔離・やり直し）を北極星に数える — enforced: runner scripts/report.py
