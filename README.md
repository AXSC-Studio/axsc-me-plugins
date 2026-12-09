# axsc-me-plugins

**English** | [日本語](#日本語)

Claude Code plugins by axsc.me (Axla Inc.) for **loop engineering**: GitHub Issues that run to a merged PR without a human typing a prompt.

> **Status: experimental (0.x).** We dogfood this on our own repositories first. Names and behavior may change.

> **Renamed to `axsc-me-bml-loop`** in 0.2.9 (earlier names: development-loop, develonica-loop). Today it covers Build only; Measure and Learn are not built yet. If you installed it under the old name, the marketplace moves you to the new one.

## Install

```bash
claude plugin marketplace add AXSC-Studio/axsc-me-plugins
claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project
```

## Plugins

| Plugin | What it does |
|---|---|
| [axsc-me-bml-loop](plugins/axsc-me-bml-loop) | The runner takes `loop:ready` Issues one by one. A `definer` writes failing tests first (RED is checked by machine), an `executor` builds, a **machine judge** and **GitHub required checks** decide, and the runner merges only into a ruleset-protected `main`, and only when `merge.auto` is `true` (the default is `false`). Hooks block irreversible actions. |

## Design in one line

Skills tell the model what to do. **Stopping is not left to the model**: the runner's code and GitHub (ruleset, required checks) hold the power to stop and to merge. The plugin's hook is the first fence, and it can be turned off — so it is never the only one.

## License

MIT

---

## 日本語

axsc.me（Axla Inc.）が作る、Claude Code のプラグイン集です。ねらいは **ループエンジニアリング**。人がプロンプトを打たなくても、GitHub の Issue がマージされた PR まで回ることです。

> **いまの状態：試験中（0.x）。** まず自分たちのリポジトリで使って確かめます。名前や動きは変わることがあります。

> 0.2.9 で、`development-loop` から `axsc-me-bml-loop` に名前を変えた。いまの中身は Build だけで、Measure と Learn はまだ無い。前の名前で入れた人は、マーケットプレイスが新しい名前に移す。

### 入れ方

```bash
claude plugin marketplace add AXSC-Studio/axsc-me-plugins
claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project
```

### プラグイン

| プラグイン | 何をするか |
|---|---|
| [axsc-me-bml-loop](plugins/axsc-me-bml-loop) | ランナーが `loop:ready` の Issue を1つずつ取る。まず `definer` が、落ちるテストを書く（RED かどうかは機械が確かめる）。次に `executor` が作る。**機械の判定**と **GitHub の必須チェック**が合否を決める。ランナーは、ruleset で守られた `main` にだけ、しかも `merge.auto` が `true` のときだけマージする（初期設定は `false`）。取り消せない操作は Hook が止める。 |

### 設計をひとことで

何をするかは、スキルがモデルに伝えます。**止めることは、モデルにまかせません。** 止める力とマージする力は、ランナーのコードと GitHub（ruleset・必須チェック）が持ちます。プラグインの Hook は1枚目の柵です。Hook は切ることもできます。だから、Hook だけに頼ることはしません。

### ライセンス

MIT
