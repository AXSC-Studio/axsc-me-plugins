#!/bin/zsh
# axsc-me-bml-loop の夜の起動口。launchd から呼ぶ。
# 使い方：nightly.sh <リポジトリの絶対パス>
# プラグインは「入れた版の一番新しいもの」を使う（--plugin-dir は使わない）。
set -eu
REPO="${1:?リポジトリの絶対パスを渡す}"

# launchd の PATH は最小なので、道具の場所を足す（自分の環境に合わせて直す）
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
if [ -s "$HOME/.nvm/nvm.sh" ]; then . "$HOME/.nvm/nvm.sh" >/dev/null; nvm use --silent default >/dev/null || true; fi

ROOT="${AXSC_ME_BML_LOOP_ROOT:-${DEVELONICA_LOOP_ROOT:-}}"   # 古い DEVELONICA_LOOP_ROOT も効く
if [ -z "$ROOT" ]; then
  dirs=("$HOME"/.claude/plugins/cache/axsc-me-plugins/axsc-me-bml-loop/[0-9]*(N/n))  # N=無ければ空 n=数の順
  ROOT="${dirs[-1]:-}"
fi
[ -f "$ROOT/scripts/runner.py" ] || { echo "axsc-me-bml-loop が入っていない：claude plugin install axsc-me-bml-loop@axsc-me-plugins --scope project"; exit 2; }

cd "$REPO"
mkdir -p loop/state
[ -f loop/state/STOP ] && { echo "STOP の札があるので回さない"; exit 0; }
exec caffeinate -i python3 -I "$ROOT/scripts/runner.py" --repo . --live >>"loop/state/nightly-$(date +%Y%m%d).log" 2>&1
