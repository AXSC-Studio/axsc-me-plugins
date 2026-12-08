#!/usr/bin/env python3
"""BML Gate：今周（docs/bml/current.json）のリストに無い作業を止める（axsc-me-plugins 版）。

使い方:
  python3 scripts/bml_gate.py pr    --body-file BODY [--number N] [--changed-files FILE] [--list LIST]
  python3 scripts/bml_gate.py issue --body-file BODY --number N [--list LIST]
  python3 scripts/bml_gate.py hook  < PreToolUse の JSON（Claude Code のフック）
  python3 scripts/bml_gate.py validate --list LIST（一覧そのものの決まりを確かめる）

本文には「BML: <作業 id>」の行を書く。id は current.json の items、または TOP・緊急。
items の issues・prs に載っている番号は、本文に BML 行が無くてもその id として通す。
終了コード: 0 = 通す / 1 = 止める（pr・issue） / 2 = 止める（hook。Claude Code が実行を止める）。
結果は 1 行の JSON で標準出力に出す（hook のときは止める理由を標準エラーに出す）。
標準ライブラリだけで動く。

フックが動くのは docs/bml/current.json を持つリポジトリだけ（cwd、または cd の行き先）。
リポジトリ名は origin の URL から、最上位チャットの名前は一覧の owner から読む。止めるもの:
  - gh issue/pr create（new）：本文の BML 行がリストに無い
  - gh pr merge：その PR がリストに無い
  - BML: TOP：最上位チャット（top_sessions）以外が使った
  - Vision #1 の書き換え：Vision Install のチャット（vision.editor_sessions）以外、
    または最上位チャットの指示（vision.orders の status が open）が無い
  - gh api での Issue・PR の作成・マージ、GraphQL の書き換え（gh issue/pr のコマンドを使う）
  - 読み取れない書き方（eval・xargs・変数で呼ぶ gh など）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

# 判定しているリポジトリ。configure() で差し替える（このプラグインの場所ではない）
REPO_ROOT = Path.cwd()
REPO_SLUG = ""
REPO_NAME = ""
LIST_REL = "docs/bml/current.json"
DEFAULT_LIST = Path(LIST_REL)
BML_LINE = re.compile(r"^[ \t>*-]*BML[ \t]*[:：][ \t]*(.+?)[ \t]*$", re.MULTILINE)
ID_TOKEN = re.compile(r"[A-Za-z0-9_\-]+")
TOP = "TOP"
EMERGENCY = "緊急"
MIN_REASON = 5  # 緊急の理由の最低文字数
PROTECTED = ("docs/bml/", "scripts/bml/", ".github/workflows/")
UNKNOWN_MARK = "リストにありません"


def top_chat(bml: dict) -> str:
    """最上位チャットの名前。一覧の owner に書く。"""
    return bml.get("owner") or "最上位チャット"


def configure(root: Path, slug: str) -> None:
    """判定するリポジトリを決める。"""
    global REPO_ROOT, REPO_SLUG, REPO_NAME, DEFAULT_LIST
    REPO_ROOT = Path(root)
    REPO_SLUG = slug
    REPO_NAME = slug.split("/")[-1]
    DEFAULT_LIST = REPO_ROOT / LIST_REL


def slug_from_url(url: str) -> str:
    """origin の URL（https・ssh）から owner/name を取る。"""
    m = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/*$", url.strip())
    return m.group(1) if m else ""


def validate_list(bml: dict) -> list[str]:
    """一覧そのものの決まりを確かめる。問題があれば理由の並びを返す（空なら OK）。

    require_money_or_evidence が true の一覧では、作業に money か evidence が要る。
    """
    errors, seen = [], set()
    for it in bml.get("items", []):
        iid = str(it.get("id", "")).strip()
        if not iid:
            errors.append("id の無い作業があります。")
            continue
        if iid in seen:
            errors.append(f"{iid}：id が重なっています。")
        seen.add(iid)
        if iid in (TOP, EMERGENCY):
            errors.append(f"{iid}：この id は使えません。")
        if bml.get("require_money_or_evidence") and not (
                str(it.get("money") or "").strip() or str(it.get("evidence") or "").strip()):
            errors.append(f"{iid}：money か evidence のどちらかを書いてください。")
    if not bml.get("items"):
        errors.append("items が空です。")
    return errors


def load_list(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def item_ids(bml: dict) -> set[str]:
    return {it["id"] for it in bml.get("items", [])}


def item_for_number(bml: dict, number: int | None, key: str) -> str | None:
    """items[].issues / items[].prs に載っている番号なら、その id を返す。"""
    if not number:
        return None
    for it in bml.get("items", []):
        if number in (it.get(key) or []):
            return it["id"]
    return None


def parse_bml(body: str) -> list[tuple[str, str]]:
    """本文の「BML: ...」行を (id, 残り) の並びで返す。"""
    found = []
    for m in BML_LINE.finditer(body or ""):
        value = m.group(1).strip().strip("`").strip()
        if not value:
            continue
        if value.startswith(EMERGENCY):
            found.append((EMERGENCY, value[len(EMERGENCY):].strip(" :：　")))
            continue
        t = ID_TOKEN.match(value)
        if t:
            found.append((t.group(0), value[t.end():].strip()))
        else:
            found.append((value.split()[0], value))
    return found


def _result(ok: bool, reason: str, ids=None, emergency=False) -> dict:
    return {"ok": ok, "emergency": emergency, "ids": ids or [], "reason": reason}


def judge(body: str, bml: dict, changed_files: list[str] | None = None,
          session_id: str | None = None, listed_id: str | None = None) -> dict:
    """本文（と変えたファイル）を今周のリストと照らす。

    listed_id：番号がリストの items に載っているときの id。本文に BML 行が無くても通す。
    session_id が渡されたとき（フック）は、BML: TOP を最上位チャットだけに許す。
    CI（session_id なし）ではチャットを見分けられないので、TOP の持ち主は確かめない。
    """
    entries = parse_bml(body)
    cycle = bml.get("cycle", "今周")
    if not entries and listed_id:
        entries = [(listed_id, "")]
    if not entries:
        return _result(False, f"本文に「BML: <作業 id>」がありません。{cycle} のリスト（docs/bml/current.json）にある作業だけ進められます。")
    ids = [i for i, _ in entries]
    valid = item_ids(bml) | {TOP, EMERGENCY}
    unknown = [i for i in ids if i not in valid]
    if unknown:
        return _result(False, f"{'・'.join(unknown)} は {cycle} の{UNKNOWN_MARK}。{cycle} の仮説リストに無い作業はできません。", ids)
    emergency = EMERGENCY in ids
    if emergency:
        reason = next(r for i, r in entries if i == EMERGENCY)
        if len(reason) < MIN_REASON:
            return _result(False, "「BML: 緊急」には理由を書いてください（例：BML: 緊急 corp.axsc.me が表示されない）。", ids, True)
    if TOP in ids and session_id is not None and session_id not in set(bml.get("top_sessions", [])):
        return _result(False, f"BML: TOP を使えるのは最上位チャット（{top_chat(bml)}）だけです。", ids, emergency)
    touched = [f for f in (changed_files or []) if f.startswith(PROTECTED)]
    if touched and TOP not in ids:
        return _result(False, "docs/bml/・scripts/bml/・.github/workflows/ を変えられるのは最上位チャット（BML: TOP）だけです。", ids, emergency)
    return _result(True, "OK", ids, emergency)


def judge_issue(body: str, number: int, bml: dict) -> dict:
    if number in set(bml.get("exempt_issues", [])):
        return _result(True, "対象外の Issue（Vision Install）")
    return judge(body, bml, listed_id=item_for_number(bml, number, "issues"))


def judge_pr(body: str, number: int, bml: dict, changed_files: list[str] | None = None,
             session_id: str | None = None) -> dict:
    return judge(body, bml, changed_files, session_id, listed_id=item_for_number(bml, number, "prs"))


def judge_vision(bml: dict, session_id: str | None) -> dict:
    """Vision #1 の書き換えを許すか。"""
    v = bml.get("vision") or {}
    editors = set(v.get("editor_sessions", []))
    chat = v.get("editor_chat", "Vision Install のチャット")
    if not session_id or session_id not in editors:
        return _result(False, f"Vision #{v.get('issue', 1)} を書き換えられるのは「{chat}」だけです。"
                              f"変えたいことは最上位チャット（{top_chat(bml)}）に伝えてください。")
    open_orders = [o for o in v.get("orders", []) if o.get("status") == "open"]
    if not open_orders:
        return _result(False, f"最上位チャット（{top_chat(bml)}）からの指示（vision.orders）がありません。"
                              "指示が来るまで Vision #1 は書き換えられません。")
    return _result(True, "OK", [o.get("id", "") for o in open_orders])


# --- Claude Code のフック ------------------------------------------------------

SEPARATORS = {";", "&&", "||", "|", "&", ";;", "|&"}
PREFIX_WORDS = {"(", "{", "!", "if", "then", "do", "else", "elif", "while", "until", "time",
                "command", "exec", "sudo", "nohup", "env", "builtin", "noglob"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INDIRECT = {"eval", "xargs", "parallel", "watch", "nice", "timeout", "script"}
VISION_VERBS = {"edit", "close", "reopen", "delete", "transfer", "lock", "unlock", "pin", "unpin"}
# gh issue/pr のコマンドで、値を 1 つ取るフラグ（位置引数を取るときに値ごと飛ばす）
VALUE_FLAGS = {
    "-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--title", "--subject",
    "--add-label", "--remove-label", "--add-assignee", "--remove-assignee", "--add-project",
    "--remove-project", "--milestone", "-m", "--add-reviewer", "--remove-reviewer", "-B", "--base",
    "-H", "--head", "-A", "--author-email", "--match-head-commit", "-c", "--comment", "-r",
    "--reason", "--duplicate-of", "-l", "--label", "-a", "--assignee", "-p", "--project",
    "-T", "--template", "--recover", "-q", "--jq", "--json", "--template",
}
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n(.*?)\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


class Ctx:
    def __init__(self, cwd: str, session_id: str | None, bml: dict, heredocs: list[str]):
        self.cwd = cwd
        self.session_id = session_id
        self.bml = bml
        self.heredocs = heredocs


def _git(cwd: str, *args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_this_repo(cwd: str) -> bool:
    """cwd が判定中のリポジトリ（worktree を含む）かどうか。"""
    if not os.path.isdir(cwd):
        return False
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return False
    try:
        return Path(common).resolve() == (REPO_ROOT / ".git").resolve()
    except OSError:
        return False


def _mentions_repo(text: str) -> bool:
    t = text.lower()
    return REPO_SLUG.lower() in t or str(REPO_ROOT).lower() in t or f"/{REPO_NAME}".lower() in t


def _split_lines(command: str) -> tuple[str, list[str]]:
    """heredoc の中身を取り出し、引用符の外の改行を ; に変える。"""
    heredocs = [m.group(3) for m in HEREDOC.finditer(command)]
    command = HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], command)
    out, quote, i = [], None, 0
    while i < len(command):
        c = command[i]
        if quote:
            if c == "\\" and quote == '"' and i + 1 < len(command):
                out.append(command[i:i + 2]); i += 2; continue
            if c == quote:
                quote = None
            out.append(c)
        else:
            if c == "\\" and i + 1 < len(command):
                if command[i + 1] == "\n":
                    i += 2; continue
                out.append(command[i:i + 2]); i += 2; continue
            if c in ("'", '"'):
                quote = c
            out.append(";" if c == "\n" else c)
        i += 1
    return "".join(out), heredocs


def _segments(command: str) -> list[list[str]] | None:
    """コマンドを ; && || | で区切り、それぞれをトークンの並びにする。"""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
        lex.whitespace_split = True
        lex.commenters = ""
        tokens = list(lex)
    except ValueError:
        return None
    segs, cur = [], []
    for t in tokens:
        if t in SEPARATORS or t in (")",):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def _strip_prefix(seg: list[str]) -> list[str]:
    i = 0
    while i < len(seg):
        t = seg[i]
        if t in PREFIX_WORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
            continue
        if t == "timeout" and i + 1 < len(seg):  # timeout 10 gh …
            i += 2
            continue
        break
    return seg[i:]


def _positionals(args: list[str]) -> list[str]:
    out, skip = [], False
    for t in args:
        if skip:
            skip = False
            continue
        if t in VALUE_FLAGS:
            skip = True
            continue
        if t.startswith("-"):
            continue
        out.append(t)
    return out


def _flag(args: list[str], names: tuple[str, ...]) -> str | None:
    for i, tok in enumerate(args):
        for n in names:
            if tok == n and i + 1 < len(args):
                return args[i + 1]
            if n.startswith("--") and tok.startswith(n + "="):
                return tok.split("=", 1)[1]
    return None


def _resolve(path: str, cwd: str) -> Path:
    path = os.path.expandvars(os.path.expanduser(path))
    return Path(path) if os.path.isabs(path) else Path(cwd) / path


def _read_body_text(value: str, ctx: Ctx) -> str:
    """--body の値。$(cat FILE) なら FILE を読む。heredoc の $(cat <<EOF …) は中身を足す。"""
    m = re.fullmatch(r"\s*\$\(\s*cat\s+([^\s<>()]+)\s*\)\s*", value)
    if m:
        try:
            return _resolve(m.group(1).strip("'\""), ctx.cwd).read_text(encoding="utf-8")
        except OSError:
            return ""
    if "<<" in value and ctx.heredocs:
        return value + "\n" + "\n".join(ctx.heredocs)
    return value


def _body_from_args(args: list[str], ctx: Ctx) -> str | None:
    body = _flag(args, ("--body", "-b"))
    if body is not None:
        return _read_body_text(body, ctx)
    path = _flag(args, ("--body-file", "-F"))
    if path:
        if path == "-":
            return "\n".join(ctx.heredocs) if ctx.heredocs else None
        try:
            return _resolve(path, ctx.cwd).read_text(encoding="utf-8")
        except OSError:
            return None
    return None


def _repo_of_flag(args: list[str]) -> str | None:
    repo = _flag(args, ("--repo", "-R"))
    if not repo:
        return None
    repo = re.sub(r"^(https?://)?(www\.)?github\.com/", "", repo.strip(), flags=re.I)
    return re.sub(r"(\.git)?/*$", "", repo)


def load_current(fetch: bool = False) -> dict | None:
    """main のリストを読む。worktree や古い作業ツリーからでも origin/main を優先する。"""
    if fetch:
        _git(str(REPO_ROOT), "fetch", "-q", "origin", "main")
    text = _git(str(REPO_ROOT), "show", f"origin/main:{LIST_REL}")
    if text:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    if DEFAULT_LIST.exists():
        return load_list(DEFAULT_LIST)
    return None


def _pr_from_gh(ref: str, cwd: str) -> tuple[int, str, list[str]] | None:
    try:
        out = subprocess.run(["gh", "pr", "view", ref, "--repo", REPO_SLUG, "--json", "number,body,files"],
                             cwd=cwd if os.path.isdir(cwd) else None, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError:
        return None
    return int(data.get("number") or 0), data.get("body") or "", [f.get("path", "") for f in data.get("files") or []]


def _api_path(args: list[str], ctx_is_repo: bool) -> str:
    path = ""
    skip = False
    for t in args[1:]:
        if skip:
            skip = False
            continue
        if t in ("-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "--input",
                 "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"):
            skip = True
            continue
        if t.startswith("-"):
            continue
        path = t
        break
    path = re.sub(r"^https?://api\.github\.com/", "", path, flags=re.I).lstrip("/")
    if ctx_is_repo:
        path = path.replace("{owner}/{repo}", REPO_SLUG).replace(":owner/:repo", REPO_SLUG)
        path = path.replace("{owner}", REPO_SLUG.split("/")[0]).replace("{repo}", REPO_NAME)
    return path.split("?", 1)[0].rstrip("/")


def _api_writes(args: list[str]) -> bool:
    method = (_flag(args, ("--method", "-X")) or "").upper()
    for t in args:
        m = re.fullmatch(r"-X([A-Za-z]+)", t)
        if m:
            method = m.group(1).upper()
    has_fields = any(t in ("-f", "-F", "--field", "--raw-field", "--input") or
                     t.startswith(("--field=", "--raw-field=", "--input=", "-f", "-F")) and len(t) > 2
                     for t in args)
    if method:
        return method in ("PATCH", "POST", "PUT", "DELETE")
    return has_fields


def _check_api(args: list[str], ctx: Ctx, is_repo: bool) -> dict | None:
    path = _api_path(args, is_repo)
    if path.lower() == "graphql":
        q = _flag(args, ("-f", "-F", "--field", "--raw-field")) or ""
        for i, t in enumerate(args):
            if t in ("-f", "-F", "--field", "--raw-field") and i + 1 < len(args) and args[i + 1].startswith("query="):
                q = args[i + 1][6:]
            elif t.startswith(("-fquery=", "-Fquery=")):
                q = t[8:]
        if q.startswith("@") or q == "-" or "--input" in args or re.search(r"\bmutation\b", q, re.I) or not q:
            return _result(False, "gh api graphql での書き換え（mutation）はできません。gh issue・gh pr のコマンドを使ってください。")
        return None
    m = re.fullmatch(r"repos/([^/]+/[^/]+)/(issues|pulls)(?:/(\d+))?(/.*)?", path, re.I)
    if not m or m.group(1).lower() != REPO_SLUG.lower() or not _api_writes(args):
        return None
    kind, num, rest = m.group(2).lower(), m.group(3), (m.group(4) or "")
    vision_issue = str((ctx.bml.get("vision") or {}).get("issue", 1))
    if kind == "issues" and num == vision_issue and not rest.startswith("/comments"):
        return judge_vision(load_current(fetch=True) or ctx.bml, ctx.session_id)
    if num is None:
        return _result(False, "gh api で Issue・PR は作れません。gh issue create・gh pr create を使ってください（BML Gate が本文を確かめます）。")
    if kind == "pulls" and rest.startswith("/merge"):
        return _result(False, "gh api で PR はマージできません。gh pr merge を使ってください（BML Gate が確かめます）。")
    return None


def _check_gh(args: list[str], ctx: Ctx, is_repo: bool) -> dict | None:
    if not args:
        return None
    sub, verb = args[0], (args[1] if len(args) > 1 else "")
    if sub == "api":
        return _check_api(args, ctx, is_repo)
    vision_issue = str((ctx.bml.get("vision") or {}).get("issue", 1))
    if sub == "issue" and verb in VISION_VERBS:
        for ref in _positionals(args[2:]):
            r = ref.lstrip("#").rstrip("/")
            if r == vision_issue or re.search(rf"{re.escape(REPO_SLUG)}/issues/{vision_issue}$", r, re.I):
                return judge_vision(load_current(fetch=True) or ctx.bml, ctx.session_id)
        return None
    if sub in ("issue", "pr") and verb in ("create", "new"):
        return judge(_body_from_args(args, ctx) or "", ctx.bml, session_id=ctx.session_id)
    if sub == "pr" and verb == "merge":
        refs = _positionals(args[2:])
        if not refs:
            return _result(False, "gh pr merge には PR の番号を付けてください（BML Gate が本文を確かめます）。")
        pr = _pr_from_gh(refs[0].lstrip("#"), ctx.cwd)
        if pr is None:
            return _result(False, f"PR {refs[0]} を読めませんでした。番号を確かめてください。")
        number, body, files = pr
        return judge_pr(body, number, ctx.bml, files, session_id=ctx.session_id)
    return None


def _check_segment(seg: list[str], ctx: Ctx, depth: int) -> dict | None:
    seg = _strip_prefix(seg)
    if not seg:
        return None
    head = os.path.basename(seg[0])
    if head == "cd":
        target = seg[1] if len(seg) > 1 else "~"
        if "$" in target or "`" in target:
            ctx.cwd = "<unknown>"
        else:
            ctx.cwd = str(_resolve(target, ctx.cwd).resolve())
        return None
    is_repo = ctx.cwd != "<unknown>" and _is_this_repo(ctx.cwd)
    relevant = is_repo or _mentions_repo(" ".join(seg)) or (ctx.cwd == "<unknown>")
    if head in SHELLS:
        if "-c" in seg:
            i = seg.index("-c")
            if i + 1 < len(seg):
                return _check_text(seg[i + 1], ctx, depth + 1)
        return None
    if head in INDIRECT or head.startswith("$") or head.startswith("`"):
        looks_gh = any(re.search(r"(^|/)gh$|\bgh\b", t) for t in seg) or \
            (head.startswith(("$", "`")) and len(seg) > 1 and seg[1] in ("issue", "pr", "api"))
        if relevant and looks_gh:
            return _result(False, "eval・xargs・変数などで gh を包むと、BML Gate が確かめられません。gh を直接書いてください。")
        return None
    if head != "gh":
        return None
    if not relevant:
        repo = _repo_of_flag(seg[1:])
        if not repo or repo.lower() != REPO_SLUG.lower():
            return None
    else:
        repo = _repo_of_flag(seg[1:])
        if repo and repo.lower() != REPO_SLUG.lower():
            return None
    return _check_gh(seg[1:], ctx, is_repo or relevant)


def _check_text(text: str, ctx: Ctx, depth: int = 0) -> dict:
    if depth > 4:
        return _result(False, "入れ子が深すぎて読み取れませんでした。")
    flat, heredocs = _split_lines(text)
    ctx.heredocs = ctx.heredocs + heredocs
    segs = _segments(flat)
    if segs is None:
        if re.search(r"\bgh\b", text) and (_is_this_repo(ctx.cwd) or _mentions_repo(text)):
            return _result(False, "コマンドを読み取れませんでした（引用符の閉じ忘れなど）。")
        return _result(True, "OK")
    for seg in segs:
        r = _check_segment(seg, ctx, depth)
        if r is not None and not r["ok"]:
            return r
    return _result(True, "OK")


def check_command(command: str, cwd: str, session_id: str | None, bml: dict | None) -> dict:
    """フックの判定。止めるべきでなければ ok=True。"""
    if bml is None:
        return _result(True, "OK")
    r = _check_text(command, Ctx(cwd, session_id, bml, []))
    if not r["ok"] and UNKNOWN_MARK in r["reason"]:
        fresh = load_current(fetch=True)  # リストが更新されたばかりかもしれない
        if fresh and fresh != bml:
            r = _check_text(command, Ctx(cwd, session_id, fresh, []))
    return r


def repo_of(directory: str) -> tuple[Path, str] | None:
    """directory が一覧を持つ GitHub のリポジトリなら (本体の場所, owner/name)。"""
    if not os.path.isdir(directory):
        return None
    common = _git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    root = Path(common).parent
    slug = slug_from_url(_git(str(root), "remote", "get-url", "origin"))
    if not slug:
        return None
    if not (root / LIST_REL).exists() and not _git(str(root), "show", f"origin/main:{LIST_REL}"):
        return None
    return root, slug


def find_repos(command: str, cwd: str) -> list[tuple[Path, str]]:
    """cwd と、コマンドの中の cd の行き先にあるリポジトリ。"""
    dirs = [cwd]
    for target in re.findall(r"(?:^|[;&|(]\s*)cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|()]+)", command):
        dirs.append(str(_resolve(target.strip("'\""), cwd)))
    found = []
    for d in dirs:
        repo = repo_of(d)
        if repo and repo not in found:
            found.append(repo)
    return found


def run_hook(stdin_text: str) -> int:
    try:
        event = json.loads(stdin_text or "{}")
    except json.JSONDecodeError:
        return 0
    if event.get("tool_name") != "Bash":
        return 0
    command = (event.get("tool_input") or {}).get("command", "")
    if not re.search(r"\bgh\b", command):
        return 0
    cwd = event.get("cwd") or os.getcwd()
    session_id = event.get("session_id")
    for root, slug in find_repos(command, cwd):
        configure(root, slug)
        bml = load_current()
        result = check_command(command, cwd, session_id, bml)
        if result["ok"]:
            continue
        print(json.dumps(result, ensure_ascii=False))
        print(f"BML Gate：止めました。{result['reason']}\n"
              f"本文に「BML: <作業 id>」を書いてください。id は {slug} の {LIST_REL} の items にあるもの、"
              f"または 緊急 <理由> です。リストに無い作業は、最上位チャット（{top_chat(bml or {})}）に相談してください。",
              file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["pr", "issue", "hook", "validate"])
    ap.add_argument("--body-file")
    ap.add_argument("--changed-files")
    ap.add_argument("--number", type=int, default=0)
    ap.add_argument("--list", default=str(DEFAULT_LIST))
    args = ap.parse_args(argv)

    if args.mode == "hook":
        return run_hook(sys.stdin.read())

    try:
        bml = load_list(Path(args.list))
    except (OSError, json.JSONDecodeError) as e:
        print(json.dumps(_result(False, f"一覧（{args.list}）を読めません：{e}"), ensure_ascii=False))
        return 1
    if args.mode == "validate":
        errors = validate_list(bml)
        print(json.dumps(_result(not errors, " / ".join(errors) or "OK"), ensure_ascii=False))
        return 1 if errors else 0
    body = Path(args.body_file).read_text(encoding="utf-8") if args.body_file else ""
    if args.mode == "pr":
        changed = []
        if args.changed_files:
            changed = [l.strip() for l in Path(args.changed_files).read_text(encoding="utf-8").splitlines() if l.strip()]
        result = judge_pr(body, args.number, bml, changed)
    else:
        result = judge_issue(body, args.number, bml)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
