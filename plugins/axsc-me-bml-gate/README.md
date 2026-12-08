# axsc-me-bml-gate

**English** | [日本語](#日本語)

> Status: experimental (0.1.0). Not yet used in production from this plugin.

A Build-Measure-Learn gate. Each cycle you write the work you will do in `docs/bml/current.json`. Issues and PRs that are not on that list are stopped.

- **Claude Code hook**: stops `gh issue create`, `gh pr create`, `gh pr merge` and Vision issue edits that are not allowed.
- **GitHub Actions**: copy `templates/bml-gate.yml` into your repository and pin a commit of this repository.

```bash
claude plugin marketplace add AXSC-Studio/axsc-me-plugins
```

```bash
claude plugin install axsc-me-bml-gate@axsc-me-plugins --scope user
```

**Your list stays in your repository.** Never put a real list here: it holds your goals and people. Start from `templates/current.example.json`.

Limits: the hook judges the repository of the current directory or a `cd` target. A command that only names another repository with `--repo` is not judged by the hook; the GitHub check is the second fence.

---

## 日本語

> いまの状態：試験中（0.1.0）。このプラグインからの実運用は、まだしていません。

「今周にやってよい作業」を `docs/bml/current.json` に書き、そこに無い Issue・PR を止めます。

| 部品 | 場所 | 役目 |
|---|---|---|
| 判定プログラム | `scripts/bml_gate.py` | 通す・止めるを決める |
| Claude Code の柵 | `hooks/hooks.json` | プラグインを入れると自動で効く |
| GitHub の呼び出し | `templates/bml-gate.yml` | 各リポジトリに写し、版（コミット）を固定する |
| 一覧の見本 | `templates/current.example.json` | 架空の例 |

- **一覧は、各リポジトリ（非公開）に置きます。** このリポジトリは公開なので、本物の一覧は置きません。
- 使っているリポジトリは、`docs/bml/current.json` があるところです。
- 柵が見るのは、今いるフォルダか `cd` の行き先のリポジトリです。`--repo` で名前を指すだけのコマンドは、GitHub 側のチェックで止めます。
