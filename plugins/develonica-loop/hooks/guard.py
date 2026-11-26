"""develonica-loop の1枚目の柵（PreToolUse の hook）。

止めるもの（exit 2。理由の文が AI に返る）：
  1. 不可逆な操作：push・merge・commit・履歴の書き換え・Secret/ラベル/ruleset の変更・公開・削除
  2. 守る場所への書き込み：loop/ .github/ .claude/ specs/ docs/vision-install.md package.json package-lock.json .git/
  3. 役ごとの範囲：LOOP_ROLE=definer は tests/ の下だけ。LOOP_ROLE=executor は物差し（tests/acceptance・tests/e2e）に触れない

LOOP_ROLE が無い（人や対話のセッション）ときは何も止めない。
これは「無効にされうる1枚目」。本当に止めるのはランナーの判定と GitHub の ruleset・必須チェック。
壊れた入力は止める側に倒す（fail-closed）。
"""
import json
import os
import re
import sys

PROTECTED = ("loop/", ".github/", ".claude/", "specs/", "docs/vision-install.md", "package.json", "package-lock.json")
ORACLE = ("tests/acceptance/", "tests/e2e/")

BASH_DENY = [
    (r"\bgit\b[^|;&]*\s--output(=|\s)", "git の --output（任意のファイルへの書き込み）"),
    (r"\bgit\b[^|;&]*\s(push|commit|merge|cherry-pick|revert|stash|am|rebase|filter-branch|filter-repo|update-ref|worktree|config|remote|tag|fetch|pull|clone|apply|restore|rm|mv)\b", "git の書き込み操作はランナーが行う"),
    (r"\$\{?\w+\}?\s+(push|commit|merge)\b", "変数を使った命令の組み立て"),
    (r"\bgit\s+push\b", "push はランナーが行う"),
    (r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|checkout\s+(-f\s+)?main\b|switch\s+main\b|rebase\b|filter-branch|filter-repo|update-ref|branch\s+-[dD]\b|tag\s+-d\b)", "履歴・ブランチを書き換える操作"),
    (r"\bgit\s+(commit|merge|cherry-pick|revert|stash|am)\b", "commit はランナーが行う"),
    (r"\bgh\s+(pr\s+(merge|close|review|edit|create)|repo\s+(delete|edit|create|archive|rename)|secret|variable|label|ruleset|release|issue\s+(close|delete|edit|transfer|create|comment)|workflow\s+(run|enable|disable)|auth)\b", "GitHub への書き込みは人かランナーが行う"),
    (r"\bgh\s+api\b.*(\s-X\s*(POST|PUT|PATCH|DELETE)|\s--method\s+(POST|PUT|PATCH|DELETE)|\s-f\s|\s-F\s|\s--field\b|\s--raw-field\b|\s--input\b)", "gh api での書き込み"),
    (r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+", "rm -r/-f での削除"),
    (r"\b(vercel|netlify|firebase|wrangler|flyctl|heroku|supabase)\b", "デプロイ・本番への接続"),
    (r"\b(curl|wget)\b[^|]*\s(-X\s*(POST|PUT|PATCH|DELETE)|--data|-d\s|-F\s|--upload-file)", "外への送信"),
    (r"\bnpm\s+(publish|uninstall|remove|rm|un)\b|\bnpm\s+(install|i|add)\s+(-[-\w]+\s+)*[^-\s]", "依存の追加・削除・公開（package.json は守る場所）"),
    (r"\b(pnpm|yarn|bun)\s+(add|remove|install)\b", "依存の追加・削除（package.json は守る場所）"),
    (r"\bchmod\b|\bchown\b|\bsudo\b", "権限の変更"),
    (r"(>|>>|\btee\b)\s*['\"]?(\./)?(loop/|\.github/|\.claude/|specs/|docs/vision-install\.md|package(-lock)?\.json|\.git/)", "守る場所へのリダイレクト"),
    (r"\b(sed\s+-i|perl\s+-[a-z]*i)\b[^|;&]*(loop/|\.github/|\.claude/|specs/|vision-install|package(-lock)?\.json)", "守る場所の書き換え"),
    (r"\b(python3?|node|deno|bun|ruby|perl)\s+-[ce]\b", "インラインのスクリプト（柵をすり抜けられる）"),
    (r"\b(mv|cp|ln|rsync)\b[^|;&]*\s(\./)?(loop/|\.github/|\.claude/|specs/|docs/vision-install\.md|package(-lock)?\.json)", "守る場所へのコピー・移動"),
]


def deny(msg):
    sys.stderr.write(f"develonica-loop の柵：{msg}。必要なら作業を止め、理由を最後に書いて終える（人かランナーが扱う）。\n")
    sys.exit(2)


def norm(path, cwd):
    if not path:
        return "\0empty"
    p = path if os.path.isabs(path) else os.path.join(cwd, path)
    real_p = os.path.realpath(os.path.normpath(p))
    real_root = os.path.realpath(os.path.normpath(cwd))
    if not (real_p == real_root or real_p.startswith(real_root + os.sep)):
        return "\0outside"
    return os.path.relpath(real_p, real_root).replace(os.sep, "/")


def allowed(rel):
    """ランナーが渡す LOOP_ALLOW（この役が書いてよい場所の一覧。アプリのフォルダからの相対）に入るか。"""
    import fnmatch
    try:
        pats = json.loads(os.environ.get("LOOP_ALLOW", ""))
    except Exception:
        return None
    for p in pats:
        if (p.endswith("/**") and rel.startswith(p[:-2])) or fnmatch.fnmatchcase(rel, p):
            return True
    return False


def check_path(rel, role):
    if rel == "\0outside":
        deny("作業フォルダの外には書けない")
    if rel == "\0empty":
        deny("書き込み先が分からない")
    low = rel.lower()
    for p in PROTECTED:
        if low == p.rstrip("/") or low.startswith(p):
            deny(f"守る場所（{p}）は変えられない：{rel}")
    if low == ".git" or low.startswith(".git/"):
        deny(".git は変えられない")
    ok = allowed(rel)
    if ok is False:
        deny(f"この役（{role}）が書いてよい場所の外：{rel}（書いてよい場所：{os.environ.get('LOOP_ALLOW')}）")
    if role == "executor" and low.startswith(ORACLE):
        deny(f"実行役は物差し（{rel}）を変えられない。物差しが間違っていると思うなら、理由を書いて終える")
    if role == "definer" and not low.startswith("tests/"):
        deny(f"定義役が書けるのは tests/ の下だけ：{rel}")


def check_bash(cmd, role):
    flat = " ".join(cmd.split())
    for pat, why in BASH_DENY:
        if re.search(pat, flat, re.I):
            deny(f"{why}（{flat[:120]}）")
    if role == "definer" and re.search(r"(>|>>|\btee\b)\s*['\"]?(?!/dev/null)(?!&)(?!tests/)[\w./-]", re.sub(r"\d?>&\d", "", flat)):
        deny("定義役はリダイレクトで tests/ の外に書けない")
    if role == "executor" and re.search(r"(>|>>|\btee\b|\bmv\b|\bcp\b|\bln\b)[^|;&]*tests/(acceptance|e2e)/", flat):
        deny("実行役は物差しを変えられない")


def main():
    # ランナーが起こした AI（LOOP_ROLE が付いている）だけを止める。人や対話の保守は止めない
    # （誰にでも効く最後の柵は GitHub の ruleset と必須チェック）
    if not os.environ.get("LOOP_ROLE"):
        sys.exit(0)
    try:
        data = json.load(sys.stdin)
    except Exception:
        deny("hook の入力を読めない（止める側に倒す）")
    tool = data.get("tool_name", "")
    ti = data.get("tool_input", {}) or {}
    cwd = data.get("cwd") or os.getcwd()
    role = os.environ.get("LOOP_ROLE", "")
    if tool == "Bash":
        check_bash(str(ti.get("command", "")), role)
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        check_path(norm(ti.get("file_path") or ti.get("notebook_path") or "", cwd), role)
    sys.exit(0)


if __name__ == "__main__":
    main()
