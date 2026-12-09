#!/bin/bash
# axsc-me-bml-loop の CI の柵（必須チェック「loop-guard」）。ループが作った PR（loop/ で始まるブランチ）だけを見る。
# CI では、PR の中のこのファイルではなく、main にある版を走らせること（PR が柵そのものを書き換えられないように）。
#   許可リスト：ループの PR が変えてよいのは、アプリの src/・tests/unit/・public/ と、その Issue の物差し
#     （tests/acceptance/issue-N/・tests/e2e/issue-N-*.spec.ts）の「追加」だけ。それ以外は赤
#   main にある物差し（tests/acceptance/・tests/e2e/）を変えた・消したら赤
set -euo pipefail
BASE="${1:-origin/main}"
A="${APP_DIR:+$APP_DIR/}"   # アプリが下のフォルダにあるとき（例 APP_DIR=v1）
HEAD_REF="${GITHUB_HEAD_REF:-$(git rev-parse --abbrev-ref HEAD)}"
case "$HEAD_REF" in loop/issue-*) N="${HEAD_REF#loop/issue-}";; loop/*) N="";; *) echo "ループの PR ではない（$HEAD_REF）。見ない"; exit 0;; esac
bad=0
while IFS=$'\t' read -r st path; do
  ok=0
  case "$path" in
    "${A}"src/*|"${A}"tests/unit/*|"${A}"public/*) ok=1;;
  esac
  if [ -n "$N" ]; then
    case "$path" in
      "${A}tests/acceptance/issue-${N}/"*) [ "${st:0:1}" = "A" ] && ok=1;;
      "${A}tests/e2e/issue-${N}-"*.spec.ts) [ "${st:0:1}" = "A" ] && ok=1;;
    esac
  fi
  case "${st:0:1}" in
    M|D) case "$path" in "${A}"tests/acceptance/*|"${A}"tests/e2e/*) echo "main にある物差しを変えた：$st $path"; bad=1; continue;; esac;;
  esac
  [ "$ok" = 1 ] || { echo "許された場所の外：$st $path"; bad=1; }
done < <(git diff --name-status --no-renames "$BASE"...HEAD)
[ "$bad" = 0 ] && echo "loop-guard：問題なし"
exit $bad
