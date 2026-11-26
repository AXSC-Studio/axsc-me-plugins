#!/bin/bash
# develonica-loop の CI の柵（必須チェック「loop-guard」）。ループが作った PR（loop/ で始まるブランチ）だけを見る。
#   - 守る場所（loop/ .github/ .claude/ specs/ docs/vision-install.md package.json package-lock.json）を変えたら赤
#   - main にある物差し（tests/acceptance/ tests/e2e/）を変えた・消したら赤
set -euo pipefail
BASE="${1:-origin/main}"
A="${APP_DIR:+$APP_DIR/}"   # アプリが下のフォルダにあるとき（例 APP_DIR=v1）
HEAD_REF="${GITHUB_HEAD_REF:-$(git rev-parse --abbrev-ref HEAD)}"
case "$HEAD_REF" in loop/*) ;; *) echo "ループの PR ではない（$HEAD_REF）。見ない"; exit 0;; esac
bad=0
while IFS=$'\t' read -r st path rest; do
  p="${rest:-$path}"
  case "$p" in
    loop/*|.github/*|.claude/*|"${A}"specs/*|"${A}"docs/vision-install.md|"${A}"package.json|"${A}"package-lock.json|"${A}".claude/*)
      echo "守る場所を変えた：$st $p"; bad=1;;
  esac
  case "$st" in
    M*|D*|R*) case "$path" in "${A}"tests/acceptance/*|"${A}"tests/e2e/*) echo "main にある物差しを変えた：$st $path"; bad=1;; esac;;
  esac
done < <(git diff --name-status "$BASE"...HEAD)
[ "$bad" = 0 ] && echo "loop-guard：問題なし"
exit $bad
