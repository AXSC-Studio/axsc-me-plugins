# develonica-io-plugins

Claude Code plugins by Develonica (Axla Inc.) for **loop engineering**: GitHub Issues that run to a merged PR without a human typing a prompt.

> **Status: experimental (0.x).** We dogfood this on our own repositories first. Names and behavior may change.

## Install

```bash
claude plugin marketplace add AXSC-Studio/develonica-io-plugins
claude plugin install develonica-loop@develonica-io-plugins --scope project
```

## Plugins

| Plugin | What it does |
|---|---|
| [develonica-loop](plugins/develonica-loop) | A runner takes `loop:ready` Issues one by one. A **definer** writes failing tests first (RED is checked by machine), an **executor** builds, a **machine judge** and **GitHub required checks** decide, and the runner merges only into a ruleset-protected `main`. Hooks block irreversible actions. |

## Design in one line

Skills tell the model what to do. **Stopping is not left to the model**: the runner's code and GitHub (ruleset, required checks) hold the power to stop and to merge. The plugin's hook is the first fence, and it can be turned off — so it is never the only one.

## 日本語

ループエンジニアリング（人がプロンプトを打たずに、Issue が終わりまで回ること）のためのプラグイン集です。手順はスキル、止める権限はランナーのコードと GitHub が持ちます。プラグインの hook は1枚目の柵です。

License: MIT
