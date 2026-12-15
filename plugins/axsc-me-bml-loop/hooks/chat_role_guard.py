#!/usr/bin/env python3
"""chat-role-guard（spec 001）：チャット名の役割タグ（【Top】【Middle】【Member】）で、使えない道具を PreToolUse の hook で止める。

- 役割の決め方：スイッチの `sessions[session_id]` の固定指定 → 会話記録の最後の `custom-title`（先頭の印を飛ばして最初の【…】）→ 決められない・タグなし＝Member。
- 何を止めるかの決まりは hooks/chat_role_rules/*.json（規則ごとのデータファイル）。コードに if を並べず、表を変えると権限が変わる。
- スイッチは手元の ~/.claude/chat-role-guard.json（{"mode": "off|warn|block", "sessions": {}, "top_sessions": [], "special": {...}}）。
  このプラグインは ~/.claude に書かない（読むだけ）。無い・壊れている・mode が不正 → off（何も言わず通す）。出荷時は off。
- block：exit 2 で止め、理由と渡し先を標準エラーに出す。warn：止めずに additionalContext で注意を添える（permissionDecision は付けない）。
- 判定に失敗したときは通す（柵の不具合で全チャットを止めない）。事故防止の柵であって、防御ではない（hook は切れる。第二の柵は GitHub の ruleset と必須チェック）。
- bml-loop の hooks/guard.py（LOOP_ROLE のときだけ働く）とは別のファイル。同じ操作に両方が反応しても、どちらかが止めれば止まる。
"""
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROLES = ("Top", "Middle", "Member")
MARKS = set(" \t　├└│─↻⚒✓[]︎️")
TAG = re.compile(r"^【(Top|Middle|Member)】")
RULE_FILES = ("places", "outside_writes", "chat_ops", "bash", "titles")


# ---------------------------------------------------------------- 設定の読み込み
def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_switch():
    path = os.environ.get("CHAT_ROLE_GUARD_CONFIG") or os.path.expanduser("~/.claude/chat-role-guard.json")
    data = load_json(path)
    if not isinstance(data, dict) or data.get("mode") not in ("warn", "block"):
        return None          # 無い・壊れている・不正 → off
    return data


def load_rules():
    base = os.environ.get("CHAT_ROLE_GUARD_RULES") or os.path.join(HERE, "chat_role_rules")
    rules = {}
    for name in RULE_FILES:
        data = load_json(os.path.join(base, name + ".json"))
        if not isinstance(data, dict):
            raise ValueError(f"決まりのファイルを読めない：{name}.json")
        rules[name] = data
    return rules


# ---------------------------------------------------------------- 役割の判定
def role_from_title(title):
    if not isinstance(title, str):
        return None
    i = 0
    while i < len(title) and title[i] in MARKS:
        i += 1
    m = TAG.match(title[i:])
    return m.group(1) if m else None


def _scan(lines):
    last = None
    for line in lines:
        if b'"custom-title"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "custom-title" and isinstance(row.get("customTitle"), str):
            last = row["customTitle"]
    return last


def last_title(path):
    """会話記録の最後の custom-title。末尾から読み、見つからなければ全体を読む。"""
    if not isinstance(path, str) or not path:
        return None
    if "/subagents/" in path:                       # サブエージェント自身の記録には題名が無い。親の記録を読む
        path = path.split("/subagents/")[0] + ".jsonl"
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            for chunk in (1 << 16, 1 << 20):
                start = max(0, size - chunk)
                f.seek(start)
                lines = f.read().split(b"\n")
                if start > 0:
                    lines = lines[1:]               # 途中から読んだ最初の行は欠けている
                t = _scan(lines)
                if t is not None:
                    return t
                if start == 0:
                    return None
            f.seek(0)
            return _scan(f)
    except OSError:
        return None


def role_of(event, switch):
    fixed = (switch.get("sessions") or {}).get(event.get("session_id"))
    if fixed in ROLES:
        return fixed
    return role_from_title(last_title(event.get("transcript_path"))) or "Member"


# ---------------------------------------------------------------- 共通
def verdict(level, role, what, handoff):
    return level, f"【{role}】には{what}は許されていません。{handoff}（chat-role-guard）"


def as_dict(x):
    return x if isinstance(x, dict) else {}


def glob_regex(pattern):
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def strip_ref(value):
    return re.sub(r"\s*\[[^\]]*\]$", "", value).strip()


# ---------------------------------------------------------------- タグ（titles.json）
def titles_rule(tool, ti, role, T):
    rank = T["rank"]
    if tool in T["rename_tools"]:
        spec = T["rename_tools"][tool]
        title = ti.get(spec["title"])
        target = ti.get(spec["target"])
        mine = target == spec["self_value"]
    elif tool in T["new_chat_tools"]:
        title = ti.get(T["new_chat_tools"][tool])
        mine = False
    else:
        return None
    if role == "Top" or not isinstance(title, str):
        return None
    new = role_from_title(title)
    if mine:
        if (new or "Member") == role:
            return None
        return verdict(T["level"], role, T["what"], T["handoff"])
    if new and rank[new] > rank[role]:
        return verdict(T["level"], role, f"【{new}】のタグを付けること",
                       f"自分より上の役割のタグは付けられません（Top は全部、Middle は【Middle】【Member】まで、Member は【Member】だけ）。")
    return None


# ---------------------------------------------------------------- チャット間・サブエージェント・定期タスク（chat_ops.json）
def chat_ops_rule(tool, ti, role, switch, C):
    """→ (その道具をこの規則が扱ったか, 止める判定)"""
    for c in C["classes"].values():
        if tool not in c.get("tools", []) and not any(re.search(p, tool) for p in c.get("patterns", [])):
            continue
        so = c.get("self_ok")
        if so and tool in so["tools"] and ti.get(so["field"]) == so["value"]:
            return True, None
        if c["allow"][role]:
            return True, None
        return True, verdict(c["level"], role, c["what"], c["handoff"])
    m = C["messages"]
    if tool in m["tools"]:
        dest = ti.get(m["tools"][tool])
        if not isinstance(dest, str) or role not in m["forbidden"]:
            return True, None
        dest = strip_ref(dest)
        if dest in m["pass_values"]:
            return True, None
        tops = [x for x in (switch.get("top_sessions") or []) if isinstance(x, str)]
        if role_from_title(dest) == m["forbidden"][role] or dest in tops:
            return True, verdict(m["level"], role, m["what"], m["handoff"])
        return True, None
    return False, None


# ---------------------------------------------------------------- 外への書き込み（outside_writes.json）
def is_outside_write(tool, ti, O, depth=0):
    if any(re.search(p, tool) for p in O["skip"]) or any(re.search(p, tool) for p in O["visible"]):
        return False
    inp = O["inputs"]
    if tool in inp["exact"]:
        return True
    spec = inp["by_action"].get(tool)
    if spec:
        return ti.get(spec["field"]) in spec["values"]
    prefix = inp["batch"].get(tool)
    if prefix is not None:
        if depth >= 2:
            return False
        acts = ti.get("actions")
        return any(isinstance(a, dict) and isinstance(a.get("name"), str)
                   and is_outside_write(prefix + a["name"], as_dict(a.get("input")), O, depth + 1)
                   for a in (acts if isinstance(acts, list) else []))
    parts = tool.split("__", 2)
    if parts[0] != "mcp" or len(parts) < 3:
        return False
    tokens = [t for t in re.split(r"[_\-]", parts[2].lower()) if t]
    while len(tokens) > 1 and tokens[0] in O["strip_tokens"]:
        tokens = tokens[1:]
    if not tokens:
        return False
    if tokens[0] in O["read_first"]:
        return False
    if tokens[0] in O["write_first"]:
        return True
    return any(t in O["write_any"] for t in tokens)


def artifact_create_rule(tool, ti, role, O):
    A = O["artifact_create"]
    if A["allow"][role] or not re.search(A["server"], tool):
        return None
    name = tool.split("__", 2)[-1]
    wf = A["without_field"]
    if name in A["always"] or (name in wf["tools"] and not ti.get(wf["field"])):
        return verdict(A["level"], role, A["what"], A["handoff"])
    return None


def outside_rule(tool, ti, role, O):
    v = artifact_create_rule(tool, ti, role, O)
    if v:
        return v
    if O["allow"][role]:
        return None
    if is_outside_write(tool, ti, O):
        return verdict(O["level"], role, O["what"], O["handoff"])
    return None


# ---------------------------------------------------------------- ファイル編集（places.json）
def git_root(cwd):
    d = os.path.realpath(cwd)
    cur = d
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return d
        cur = parent


def under(real, prefix_real):
    return real == prefix_real or real.startswith(prefix_real.rstrip(os.sep) + os.sep)


def everywhere_ok(real, event, P):
    ev = P["everywhere"]
    scratch = event.get("scratchpad_dir")
    if isinstance(scratch, str) and scratch and under(real, os.path.realpath(scratch)):
        return True
    for key in ("plans", "side_session_notes"):
        if under(real, os.path.realpath(os.path.expanduser(ev[key]))):
            return True
    mem = os.path.realpath(os.path.expanduser(ev["memory"].split("*")[0]))     # …/projects
    parts = real[len(mem):].split(os.sep) if under(real, mem) else []
    return len(parts) > 3 and parts[1] != "" and parts[2] == "memory"


def edit_rule(event, tool, ti, role, switch, P):
    path = ti.get(P["tools"][tool]) or ti.get("file_path") or ti.get("notebook_path")
    if not isinstance(path, str) or not path or "\0" in path:
        return None
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
    p = os.path.expanduser(path)
    real = os.path.realpath(p if os.path.isabs(p) else os.path.join(cwd, p))
    if everywhere_ok(real, event, P):
        return None
    if under(real, os.path.realpath(os.path.expanduser(P["claude_home"]))):
        return verdict(P["level"], role, P["what"], P["claude_home_handoff"])
    root = git_root(cwd)
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    handoff = P["handoff"][role]
    if rel == ".." or rel.startswith("../"):
        if P["outside_root"][role] == "warn":
            return "warn", f"【{role}】の注意：{P['outside_root_note']}（{real}）（chat-role-guard）"
        return verdict(P["level"], role, P["what"], handoff)
    parts = rel.split("/")
    if "/docs/bml/" in "/" + "/".join(parts[:-1]) + "/":
        return None                                  # bml_gate が守る。この柵は触らない
    for kind, pats in P["special"].items():
        if any(glob_regex(g).match(rel) for g in pats):
            allow = P["allow"]["special"][role]
            ids = (switch.get("special") or {}).get(kind) or []
            ok = (event.get("session_id") in ids) if allow == "special_only" else bool(allow)
            if ok:
                return None
            return verdict(P["level"], role, P["what"], handoff + "（この場所は専用のチャットだけが書けます）")
    if any(d in P["protected_dirs"] for d in parts[:-1]):
        ok = P["allow"]["protected"][role]
    else:
        ok = P["allow"]["other"][role]
    return None if ok else verdict(P["level"], role, P["what"], handoff)


# ---------------------------------------------------------------- Bash（bash.json）
def current_branch(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd, "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True, text=True,
                           timeout=3, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except Exception:
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def tokenize(cmd):
    try:
        lex = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        return list(lex)
    except ValueError:
        return cmd.replace("\n", " ; ").split()


SEPARATORS = {";", "&&", "||", "|", "&", "|&", "(", ")", ";;", "&;"}


def segments(tokens):
    segs, cur, skip = [], [], False
    for i, t in enumerate(tokens):
        if skip:
            skip = False
            continue
        if t in SEPARATORS:
            if cur:
                segs.append(cur)
            cur = []
        elif re.fullmatch(r"[<>&|]+", t) and ("<" in t or ">" in t):
            skip = True                              # リダイレクト（> file・2>&1 など）とその行き先は数えない
            if cur and re.fullmatch(r"\d+", cur[-1]):
                cur.pop()
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def push_kind(args, cwd, B):
    valued = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
    mains = B["mainline_branches"]
    pos, tags, k = [], False, 0
    while k < len(args):
        a = args[k]
        if a in valued:
            k += 2
            continue
        if a in ("--all", "--mirror"):
            return "mainline"
        if a == "--tags":
            tags = True
        if a.startswith("-"):
            k += 1
            continue
        pos.append(a)
        k += 1
    refs = pos[1:]
    if not refs:
        if tags:
            return "other"
        return "mainline" if current_branch(cwd) in mains else "other"
    for r in refs:
        dst = r.lstrip("+")
        dst = dst.split(":", 1)[1] if ":" in dst else dst
        dst = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
        if dst == "HEAD":
            if current_branch(cwd) in mains:
                return "mainline"
        elif dst in mains:
            return "mainline"
    return "other"


def git_kind(args, cwd, B):
    j = 0
    while j < len(args):
        a = args[j]
        if a == "-C" and j + 1 < len(args):
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(args[j + 1])))
            j += 2
        elif a in ("-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"):
            j += 2
        elif a.startswith("-"):
            j += 1
        else:
            break
    if j >= len(args):
        return "other"
    sub, rest = args[j], args[j + 1:]
    if sub == "push":
        return push_kind(rest, cwd, B)
    if sub == "merge":
        if any(x in ("--abort", "--quit", "--continue") for x in rest):
            return "other"
        return "mainline" if current_branch(cwd) in B["mainline_branches"] else "other"
    return "other"


def gh_kind(args, B):
    pos, k = [], 0
    while k < len(args):
        a = args[k]
        if a in ("-R", "--repo"):
            k += 2
            continue
        if not a.startswith("-"):
            pos.append(a)
        k += 1
    if len(pos) >= 2 and pos[0] == "pr" and pos[1] == "merge":
        return "mainline"
    if len(pos) >= 2 and pos[0] == "release" and pos[1] in B["gh_release_write"]:
        return "mainline"
    if pos and pos[0] == "api":
        joined = " ".join(args)
        if re.search(r"/merges?(?:$|[/?\s])", joined) or "mergePullRequest" in joined:
            return "mainline"
    return "other"


def segment_kinds(seg, state, B, depth):
    i = 0
    while i < len(seg):
        t = seg[i]
        if re.match(r"^[A-Za-z_]\w*=", t) or os.path.basename(t) in B["wrappers"]:
            i += 1
        else:
            break
    if i >= len(seg):
        return ["neutral"]
    cmd = os.path.basename(seg[i])
    args = seg[i + 1:]
    if cmd in B["neutral"]:
        target = next((a for a in args if not a.startswith("-")), None)
        if target:
            state["cwd"] = os.path.normpath(os.path.join(state["cwd"], os.path.expanduser(target)))
        return ["neutral"]
    if cmd in B["shells"]:
        for k, a in enumerate(args):
            if re.fullmatch(r"-[a-z]*c[a-z]*", a) and k + 1 < len(args):
                return analyze(args[k + 1], state["cwd"], B, depth + 1)
        return ["other"]
    if cmd in B["runners"] or (cmd in ("pnpm", "yarn") and args[:1] == ["dlx"]):
        rest = args[1:] if cmd not in B["runners"] else args
        rest = [a for a in rest if not a.startswith("-")]
        if rest:
            return segment_kinds(rest, state, B, depth + 1)
        return ["other"]
    if cmd == "git":
        return [git_kind(args, state["cwd"], B)]
    if cmd == "gh":
        return [gh_kind(args, B)]
    if cmd in B["deploy_clis"]:
        return ["mainline"]
    if cmd in B["publish_clis"]:
        pos = [a for a in args if not a.startswith("-")]
        subs = B["publish_clis"][cmd]
        if pos and (pos[0] in subs and pos[0] != "npm" or (cmd == "yarn" and pos[:2] == ["npm", "publish"])):
            return ["mainline"]
    return ["other"]


def analyze(cmd, cwd, B, depth=0):
    if depth > 3:
        return ["other"]
    state = {"cwd": cwd}
    kinds = []
    for seg in segments(tokenize(cmd)):
        kinds += segment_kinds(seg, state, B, depth)
    return kinds


def bash_rule(event, ti, role, B):
    cmd = ti.get("command")
    if not isinstance(cmd, str):
        return None
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
    kinds = analyze(cmd, cwd, B)
    allow = B["allow"]
    if role == "Top":
        if "mainline" in kinds and all(k in ("mainline", "neutral") for k in kinds):
            return None
        return verdict(B["level"], role, B["what"]["other"], B["handoff"]["other"])
    if "mainline" in kinds and not allow["mainline"][role]:
        return verdict(B["level"], role, B["what"]["mainline"], B["handoff"]["mainline"])
    return None


# ---------------------------------------------------------------- 全体
def evaluate(event, role, switch, R):
    tool = event.get("tool_name")
    if not isinstance(tool, str):
        return None
    ti = as_dict(event.get("tool_input"))
    if tool == "Bash":
        return bash_rule(event, ti, role, R["bash"])
    if tool in R["places"]["tools"]:
        return edit_rule(event, tool, ti, role, switch, R["places"])
    v = titles_rule(tool, ti, role, R["titles"])
    if v:
        return v
    claimed, v = chat_ops_rule(tool, ti, role, switch, R["chat_ops"])
    if claimed:
        return v
    return outside_rule(tool, ti, role, R["outside_writes"])


def main():
    try:
        switch = load_switch()
        if switch is None:                           # off：何も言わず通す
            return 0
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            return 0
        rules = load_rules()
        role = role_of(event, switch)
        v = evaluate(event, role, switch, rules)
    except Exception as e:                           # 柵の不具合で全チャットを止めない
        print(f"chat-role-guard: 判定できないので通します: {e}", file=sys.stderr)
        return 0
    if not v:
        return 0
    level, text = v
    if level == "block" and switch["mode"] == "block":
        print(text, file=sys.stderr)
        return 2
    # permissionDecision は付けない（付けると承認の確認を飛ばしてしまう）
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "注意：" + text}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
