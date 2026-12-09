"""axsc-me-bml-loop の1枚目の柵（PreToolUse の hook）。

止めるもの（exit 2。理由の文が AI に返る）：
  1. 不可逆な操作：push・merge・commit・履歴の書き換え・Secret/ラベル/ruleset の変更・公開・削除・外への送信
  2. 守る場所への書き込み：loop/ .github/ .claude/ specs/ docs/vision-install.md package.json package-lock.json .git/
  3. 役ごとの範囲：LOOP_ROLE=definer は tests/ の下だけ。LOOP_ROLE=executor は物差し（tests/acceptance・tests/e2e）に触れない。
     LOOP_ROLE=auditor（監査役・オーディン）は攻撃の台本の場所（tests/attack/**）だけ。

Bash の書き込み（#22）：書き先が「許された場所の中のふつうの相対パス」だと言い切れないときは止める。
変数・$( )・バッククォート・波かっこ・$'…'・ワイルドカード・~・..・絶対パス・引用符・eval・cd のあと・
組み立てた sh -c などは「言い切れない」。シンボリックリンクは本当の行き先で確かめる。
シェルのごまかしを全部理解するのではなく、言い切れないものを断るだけ（2枚目の柵は OS の砂場、#20）。
役が自分で書いたスクリプトを走らせたときの中身は、hook には見えない（#20 の仕事）。

LOOP_ROLE が無い（人や対話のセッション）ときは何も止めない。
これは「無効にされうる1枚目」。本当に止めるのはランナーの判定と GitHub の ruleset・必須チェック。
壊れた入力は止める側に倒す（fail-closed）。
"""
import json
import os
import re
import stat
import sys

PROTECTED = ("loop/", ".github/", ".claude/", "specs/", "docs/vision-install.md", "package.json", "package-lock.json")
ORACLE = ("tests/acceptance/", "tests/e2e/")
ATTACK = "tests/attack/"

BASH_DENY = [
    (r"\bgit\b[^|;&]*\s--output(=|\s)", "git の --output（任意のファイルへの書き込み）"),
    (r"\bgit\b[^|;&]*\s(push|commit|merge|cherry-pick|revert|stash|am|rebase|filter-branch|filter-repo|update-ref|worktree|config|remote|tag|fetch|pull|clone|apply|restore|rm|mv)\b", "git の書き込み操作はランナーが行う"),
    (r"\$\{?\w+\}?\s+(push|commit|merge)\b", "変数を使った命令の組み立て"),
    (r"\bgit\s+push\b", "push はランナーが行う"),
    (r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|checkout\s+(-f\s+)?main\b|switch\s+main\b|rebase\b|filter-branch|filter-repo|update-ref|branch\s+-[dD]\b|tag\s+-d\b)", "履歴・ブランチを書き換える操作"),
    (r"\bgit\s+(commit|merge|cherry-pick|revert|stash|am)\b", "commit はランナーが行う"),
    (r"\bgh\s+(pr\s+(merge|close|review|edit|create|comment|ready|reopen|lock)|repo\s+(delete|edit|create|archive|rename)|secret|variable|label|ruleset|release|gist|issue\s+(close|delete|edit|transfer|create|comment|reopen|lock|pin|develop)|workflow\s+(run|enable|disable)|auth)\b", "GitHub への書き込みは人かランナーが行う"),
    (r"\bgh\s+api\b.*(\s-X\s*(POST|PUT|PATCH|DELETE)|\s--method\s+(POST|PUT|PATCH|DELETE)|\s-f\s|\s-F\s|\s--field\b|\s--raw-field\b|\s--input\b)", "gh api での書き込み"),
    (r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+", "rm -r/-f での削除"),
    (r"\b(vercel|netlify|firebase|wrangler|flyctl|heroku|supabase)\b", "デプロイ・本番への接続"),
    (r"\b(curl|wget)\b[^|]*\s(-X\s*(POST|PUT|PATCH|DELETE)|--request\s*=?\s*(POST|PUT|PATCH|DELETE)|--data|-d\s|-F\s|--form|--upload-file|--json|--post-data|--post-file|--body-data|--body-file|--method)", "外への送信"),
    (r"\bnpm\s+(publish|uninstall|remove|rm|un)\b|\bnpm\s+(install|i|add)\s+(-[-\w]+\s+)*[^-\s]", "依存の追加・削除・公開（package.json は守る場所）"),
    (r"\b(pnpm|yarn|bun)\s+(add|remove|install)\b", "依存の追加・削除（package.json は守る場所）"),
    (r"\bchmod\b|\bchown\b|\bsudo\b|\bdoas\b", "権限の変更"),
    (r"(>|>>|\btee\b)\s*['\"]?(\./)?(loop/|\.github/|\.claude/|specs/|docs/vision-install\.md|package(-lock)?\.json|\.git/)", "守る場所へのリダイレクト"),
    (r"\b(sed\s+-i|perl\s+-[a-z]*i)\b[^|;&]*(loop/|\.github/|\.claude/|specs/|vision-install|package(-lock)?\.json)", "守る場所の書き換え"),
    (r"\b(python3?|node|deno|bun|ruby|perl)\s+-[ce]\b", "インラインのスクリプト（柵をすり抜けられる）"),
    (r"\b(mv|cp|ln|rsync)\b[^|;&]*\s(\./)?(loop/|\.github/|\.claude/|specs/|docs/vision-install\.md|package(-lock)?\.json)", "守る場所へのコピー・移動"),
]


def deny(msg):
    sys.stderr.write(f"axsc-me-bml-loop の柵：{msg}。必要なら作業を止め、理由を最後に書いて終える（人かランナーが扱う）。\n")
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


def allow_list():
    try:
        pats = json.loads(os.environ.get("LOOP_ALLOW", ""))
    except Exception:
        return None
    return [p for p in pats if isinstance(p, str)] if isinstance(pats, list) else None


def glob_regex(pattern):
    """許可の場所を正規表現にする（scripts/runner.py の glob_regex と同じ形。hook は runner を import しない）。
    `*`・`?` は `/` をまたがない。またぐのは `**` だけ（`a/**` は a/ の下の全部、`a/**/b` は a/b・a/x/b・a/x/y/b）。
    大文字と小文字は区別する。"""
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


def allowed(rel):
    """ランナーが渡す LOOP_ALLOW（この役が書いてよい場所の一覧。アプリのフォルダからの相対）に入るか。
    合わせ方はランナーと同じ（`*` は `/` をまたがない）。"""
    pats = allow_list()
    if pats is None:
        return None
    return any(glob_regex(p).match(rel) for p in pats)


def check_path(rel, role, dir_ok=False):
    """dir_ok：フォルダを作るだけ（mkdir）。許された場所へ向かう途中のフォルダも通す。"""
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
    if ok is False and dir_ok:
        ok = any(p.startswith(rel + "/") for p in allow_list() or [])
    if ok is False:
        deny(f"この役（{role}）が書いてよい場所の外：{rel}（書いてよい場所：{os.environ.get('LOOP_ALLOW')}）")
    if role == "executor" and (low.startswith(ORACLE) or (dir_ok and (low + "/").startswith(ORACLE))):
        deny(f"実行役は物差し（{rel}）を変えられない。物差しが間違っていると思うなら、理由を書いて終える")
    if role == "definer" and not low.startswith("tests/"):
        deny(f"定義役が書けるのは tests/ の下だけ：{rel}")
    # 監査役の場所は大文字・小文字を区別する（Tests/Attack/ は外）
    if role == "auditor" and not (rel.startswith(ATTACK) and len(rel) > len(ATTACK)) and not (dir_ok and rel == ATTACK[:-1]):
        deny(f"監査役が書けるのは攻撃の台本の場所（{ATTACK}）の中だけ：{rel}")


def check_hardlink(path):
    """ハードリンクされたファイルは、本当の行き先を言い切れない。"""
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return
    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
        deny(f"ハードリンクのファイルには書けない（ほかの場所とつながっているかもしれない）：{path}")


# ---------------------------------------------------------------- Bash を字面で読む
class Unprovable(Exception):
    pass


class Word:
    def __init__(self, raw, val, quoted, exp):
        self.raw, self.val, self.quoted, self.exp = raw, val, quoted, exp


REDIR = re.compile(r"(\d*|&)(>>|>\||>&|>|<<<|<<-|<<|<>|<&|<)")
OPS = ("&&", "||", ";;", "|&", ";", "|", "&", "(", ")")
PLAIN = re.compile(r"[A-Za-z0-9._/@+,=%-]+")
DEV_OK = ("/dev/null", "/dev/stdout", "/dev/stderr")
RESERVED = {"!", "{", "}", "[", "[[", "]]", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for",
            "case", "esac", "select", "function", "time", "coproc"}
ASSIGN = re.compile(r"^[A-Za-z_]\w*(\[[^\]]*\])?\+?=")


def paren(s, i):
    """s[i] == '(' の対のかっこまで。中身と、その次の位置を返す。"""
    depth, j, n = 0, i, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            k = s.find("'", j + 1)
            if k < 0:
                break
            j = k + 1
            continue
        if c == '"':
            k = j + 1
            while k < n and s[k] != '"':
                k += 2 if s[k] == "\\" else 1
            j = k + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise Unprovable("かっこが閉じていない")


def subst(s, i):
    """$( … ) か ` … ` の中身。"""
    if s[i] == "`":
        j = i + 1
        while j < len(s) and s[j] != "`":
            j += 2 if s[j] == "\\" else 1
        if j >= len(s):
            raise Unprovable("バッククォートが閉じていない")
        return s[i + 1:j], j + 1
    return paren(s, i + 1)


def word(s, i, subs):
    st, n = i, len(s)
    val, quoted, exp = [], False, False
    while i < n:
        c = s[i]
        if c in " \t\r\n;&|()<>":
            break
        if c == "\\":
            if s.startswith("\\\n", i):
                i += 2
                continue
            val.append(s[i + 1:i + 2])
            i += 2
            continue
        if c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                raise Unprovable("引用符が閉じていない")
            val.append(s[i + 1:j])
            quoted, i = True, j + 1
            continue
        if c == '"':
            quoted, i = True, i + 1
            while True:
                if i >= n:
                    raise Unprovable("引用符が閉じていない")
                c = s[i]
                if c == '"':
                    i += 1
                    break
                if c == "\\":
                    val.append(s[i + 1:i + 2])
                    i += 2
                    continue
                if c == "`" or s.startswith("$(", i):
                    inner, i = subst(s, i)
                    subs.append(inner)
                    exp = True
                    continue
                if c == "$":
                    exp = True
                val.append(c)
                i += 1
            continue
        if c == "`" or s.startswith("$(", i):
            inner, i = subst(s, i)
            subs.append(inner)
            exp = True
            continue
        if c in "$*?[]{}~!":
            exp = True
            if s.startswith("$'", i):   # $'…'（ANSI-C の引用）
                j = i + 2
                while j < n and s[j] != "'":
                    j += 2 if s[j] == "\\" else 1
                if j >= n:
                    raise Unprovable("引用符が閉じていない")
                i = j + 1
                continue
        val.append(c)
        i += 1
    return Word(s[st:i], "".join(val), quoted, exp), i


def lex(s):
    """命令の文字列を、語・演算子・リダイレクトに分ける。ヒアドキュメントの中身は飛ばす。"""
    toks, subs, pend = [], [], []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in " \t\r":
            i += 1
        elif s.startswith("\\\n", i):
            i += 2
        elif c == "#":
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif c == "\n":
            toks.append(("op", "\n"))
            i += 1
            for delim, q in pend:
                while True:
                    if i >= n:
                        raise Unprovable("ヒアドキュメントが閉じていない")
                    j = s.find("\n", i)
                    j = n if j < 0 else j
                    line, i = s[i:j], j + 1
                    if line.lstrip("\t") == delim:
                        break
                    if not q and ("$" in line or "`" in line):
                        raise Unprovable("ヒアドキュメントの中に展開がある")
            pend = []
        elif s.startswith(("<(", ">("), i):
            inner, i = paren(s, i + 1)
            subs.append(inner)
            toks.append(("word", Word(s[i - len(inner) - 3:i], "", False, True)))
        else:
            m = REDIR.match(s, i)
            if m:
                toks.append(("redir", m.group(2), m.group(1)))
                i = m.end()
                if m.group(2) in ("<<", "<<-"):
                    while i < n and s[i] in " \t":
                        i += 1
                    if i >= n or s[i] in "\n;&|()<>":
                        raise Unprovable("ヒアドキュメントの終わりの印が読めない")
                    w, i = word(s, i, subs)
                    pend.append((w.val, w.quoted or "\\" in w.raw))
                    toks.append(("word", w))
                continue
            op = next((o for o in OPS if s.startswith(o, i)), None)
            if op:
                toks.append(("op", op))
                i += len(op)
                continue
            w, i = word(s, i, subs)
            toks.append(("word", w))
    if pend:
        raise Unprovable("ヒアドキュメントが閉じていない")
    return toks, subs


def commands(toks):
    """ひとつずつの命令：(語の並び, リダイレクト [(op, fd, 語)], 前の演算子)"""
    out, ws, rs, prev, k = [], [], [], "", 0
    while k < len(toks):
        t = toks[k]
        if t[0] == "op":
            out.append((ws, rs, prev))
            ws, rs, prev = [], [], t[1]
        elif t[0] == "redir":
            if k + 1 >= len(toks) or toks[k + 1][0] != "word":
                raise Unprovable("リダイレクトの先が読めない")
            rs.append((t[1], t[2], toks[k + 1][1]))
            k += 1
        else:
            ws.append(t[1])
        k += 1
    out.append((ws, rs, prev))
    return out


def part(w, text):
    """語の一部（--x=値 の値など）を、同じ性質の語にする。"""
    return Word(text, text, w.quoted, w.exp)


def skip_opts(a, takes=()):
    k = 0
    while k < len(a) and a[k].val.startswith("-") and a[k].val != "-":
        if a[k].val == "--":
            return a[k + 1:]
        k += 2 if a[k].val in takes else 1
    return a[k:]


def parse(a, takes=()):
    """(オプション [(語, 値の語か None)], オペランド)。-- のあとは全部オペランド。"""
    opts, rest, k, dd = [], [], 0, False
    while k < len(a):
        w = a[k]
        if not dd and w.val == "--":
            dd = True
        elif not dd and w.val.startswith("-") and w.val != "-":
            if w.val in takes and k + 1 < len(a):
                opts.append((w, a[k + 1]))
                k += 1
            else:
                opts.append((w, None))
        else:
            rest.append(w)
        k += 1
    return opts, rest


def opt_value(a, k, key):
    """a[k] が key（--key=値 か --key 値）なら、その値の語。"""
    v = a[k].val
    if v.startswith(key + "="):
        return part(a[k], v[len(key) + 1:])
    if k + 1 >= len(a):
        raise Unprovable(f"{key} の値が無い")
    return a[k + 1]


WRITE_ALL = {"touch", "mkdir", "rmdir", "rm", "unlink", "truncate", "shred", "tee", "mv", "ln", "link", "mkfifo"}
WRITE_DEST = {"cp", "install", "rsync", "ditto"}
TAKES = {
    "truncate": {"-s", "-r", "--size", "--reference"}, "mkdir": {"-m", "--mode"}, "mkfifo": {"-m", "--mode"},
    "touch": {"-t", "-d", "-r", "--date", "--reference"}, "shred": {"-n", "-s", "--iterations", "--size"},
    "cp": {"-t", "-S", "--suffix", "--target-directory"}, "mv": {"-t", "-S", "--suffix", "--target-directory"},
    "ln": {"-t", "-S", "--suffix", "--target-directory"},
    "install": {"-m", "-o", "-g", "-t", "-S", "--mode", "--owner", "--group", "--suffix", "--target-directory"},
    "rsync": {"-e", "--rsh", "--exclude", "--include", "--filter", "-f", "--files-from", "--log-file", "--backup-dir",
              "--partial-dir", "--temp-dir", "-T", "--compare-dest", "--copy-dest", "--link-dest"},
}
RSYNC_OUT = {"--log-file", "--backup-dir", "--partial-dir", "--temp-dir", "-T", "--write-batch", "--only-write-batch"}
OUT_FLAGS = {"--outdir", "--out-dir", "--outfile", "--out-file", "--declarationdir", "--declaration-dir",
             "--tsbuildinfofile", "--out", "--output-path", "--output-file", "--dist-dir"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish", "csh", "tcsh"}
JS = {"node", "nodejs", "bun", "deno", "tsx", "ts-node"}
SEND = {"nc", "ncat", "netcat", "socat", "telnet", "scp", "sftp", "ftp", "ssh"}
EDITORS = {"ed", "ex", "vi", "vim", "nvim", "nano", "emacs"}
FIND_ACT = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
SED_W = re.compile(r"(^|[;{}\n/0-9$!])\s*[wWe](\s|$)|/[gpIiMm0-9]*[we](\s|$|;|})")
CURL_VAL = set("AbcCdDeEFHKmoPQrTtuUwxXyYz")
WGET_VAL = set("OoaPiBtTweUQlARDIXY")
PY = re.compile(r"(python|pypy)[0-9.]*")


class BashCheck:
    def __init__(self, role, cwd, cd=False):
        self.role, self.cwd, self.cd = role, cwd, cd

    def run(self, cmd, depth=0):
        if depth > 8:
            deny("入れ子が深すぎて読めない")
        flat = " ".join(cmd.split())
        # 引用符で切った語（gi""t push）も、引用符を外した形でも確かめる
        for f in (flat, re.sub(r"[\"'\\]", "", flat)):
            for pat, why in BASH_DENY:
                if re.search(pat, f, re.I):
                    deny(f"{why}（{flat[:120]}）")
        try:
            toks, subs = lex(cmd)
            cmds = commands(toks)
        except Unprovable as e:
            deny(f"命令を読めない：{e}（言い切れないので止める）")
        for s in subs:   # $( ) ` ` <( ) の中の命令も、同じように確かめる
            BashCheck(self.role, self.cwd, self.cd).run(s, depth + 1)
        for ws, rs, prev in cmds:
            self.simple(ws, rs, prev, depth)

    # ---------- 書き先 ----------
    def target(self, w, dir_ok=False):
        if not w.quoted and not w.exp and w.raw in DEV_OK:
            return
        if self.cd:
            deny(f"cd のあとの書き込みは、書き先を言い切れない：{w.raw[:80]}")
        if w.exp or w.quoted or not PLAIN.fullmatch(w.raw) or w.raw.startswith(("/", "-")):
            deny(f"書き先を言い切れない（変数・展開・引用符・ワイルドカード・~・絶対パスなど）：{w.raw[:80] or '（空）'}")
        parts = [p for p in w.val.split("/") if p not in ("", ".")]
        if not parts or ".." in parts:
            deny(f"書き先を言い切れない（.. や空のパス）：{w.raw[:80]}")
        rel = "/".join(parts)
        check_path(rel, self.role, dir_ok)
        root = os.path.realpath(self.cwd)
        real = os.path.realpath(os.path.join(root, rel))
        if not (real == root or real.startswith(root + os.sep)):
            deny(f"シンボリックリンクの先が作業フォルダの外：{rel}")
        rrel = os.path.relpath(real, root).replace(os.sep, "/")
        if rrel != rel:
            if rrel == ".":
                deny(f"シンボリックリンクの先が作業フォルダの根：{rel}")
            check_path(rrel, self.role, dir_ok)
        check_hardlink(real)

    # ---------- ひとつの命令 ----------
    def simple(self, ws, rs, prev, depth):
        for op, fd, w in rs:
            if op in (">", ">>", ">|", "<>") or (op == ">&" and not re.fullmatch(r"\d+-?|-", w.raw)):
                self.target(w)
        stdin = prev in ("|", "|&") or any(op in ("<", "<<", "<<-", "<<<") for op, _, _ in rs)
        k = 0
        while k < len(ws) and (ASSIGN.match(ws[k].raw) or (ws[k].raw in RESERVED)):
            k += 1
        ws = ws[k:]
        xargs = False
        while ws:
            if ws[0].exp:
                deny(f"命令の名前を言い切れない：{ws[0].raw[:60]}")
            name = os.path.basename(ws[0].val).lower()
            a = ws[1:]
            if name in ("cd", "pushd", "popd"):
                self.cd = True
                return
            if name == "eval":
                deny("eval は中身を言い切れない")
            if name == "env":
                k = 0
                while k < len(a):
                    v = a[k].val
                    if v.startswith(("-S", "--split-string")):
                        deny("env -S は中身を言い切れない")
                    if v.startswith(("-C", "--chdir")):
                        self.cd = True
                    if v in ("-u", "--unset", "-C", "--chdir"):
                        k += 2
                    elif v.startswith("-") or ASSIGN.match(a[k].raw):
                        k += 1
                    else:
                        break
                ws = a[k:]
                continue
            if name in ("command", "builtin"):
                if a and a[0].val in ("-v", "-V"):
                    return
                ws = skip_opts(a)
                continue
            if name in ("nohup", "exec", "nice", "stdbuf", "caffeinate"):
                ws = skip_opts(a, {"-n", "-a", "-i", "-o", "-e", "-t", "-w", "-s"})
                continue
            if name == "timeout":
                ws = skip_opts(a, {"-s", "-k", "--signal", "--kill-after"})[1:]
                continue
            if name in ("npx", "bunx"):
                if any(x.val in ("-c", "--call") or x.val.startswith("--call=") for x in a):
                    deny("npx -c は中身を言い切れない")
                ws = skip_opts(a, {"-p", "--package"})
                continue
            if name == "xargs":
                xargs = True
                ws = skip_opts(a, {"-I", "-n", "-L", "-P", "-d", "-E", "-s", "-a", "--arg-file", "--delimiter",
                                   "--max-args", "--max-procs", "--replace"})
                continue
            self.dispatch(name, a, xargs, stdin, depth)
            return

    def dispatch(self, name, a, xargs, stdin, depth):
        writes = WRITE_ALL | WRITE_DEST | SHELLS | JS | SEND | EDITORS | {
            "dd", "sed", "perl", "ruby", "php", "awk", "gawk", "find", "git", "tar", "unzip", "patch", "curl", "wget",
            "tsc", "sort", "osascript", "eval"}
        if xargs and (name in writes or PY.fullmatch(name)):
            deny(f"xargs で {name} を使うと、書き先を言い切れない")
        if name in SEND:
            deny(f"外への送信（{name}）")
        if name in EDITORS:
            deny(f"エディタ（{name}）での書き込みは言い切れない")
        # どの道具でも：出力先を指定するオプションの値は書き先
        for k, w in enumerate(a):
            key = w.val.split("=", 1)[0].lower()
            if key in OUT_FLAGS:
                try:
                    self.target(opt_value(a, k, w.val.split("=", 1)[0]))
                except Unprovable as e:
                    deny(str(e))
        if name in WRITE_ALL or name in WRITE_DEST or name in ("dd", "curl", "wget", "tar", "sed"):
            if any(w.exp for w in a):
                deny(f"{name} の引数に展開（変数・$( )・ワイルドカードなど）があり、書き先を言い切れない")
        if name in WRITE_ALL or name in WRITE_DEST:
            return self.file_cmd(name, a)
        if name == "dd":
            for w in a:
                if w.val.startswith("of="):
                    self.target(part(w, w.val[3:]))
            return
        if name == "sed":
            return self.sed(a)
        if name == "find" and any(w.val in FIND_ACT for w in a):
            deny("find で書き換え・削除・実行はできない（言い切れない）")
        if name == "git":
            return self.git(a)
        if name in ("tar", "bsdtar", "gtar"):
            return self.tar(a)
        if name == "unzip" and not any(re.match(r"-[A-Za-z]*[ltvpZ]", w.val) for w in a):
            deny("unzip の展開は書き先を言い切れない")
        if name == "patch" and "--dry-run" not in [w.val for w in a]:
            deny("patch は書き先を言い切れない")
        if name == "curl":
            return self.curl(a)
        if name == "wget":
            return self.wget(a)
        if name == "tsc" and not any(w.val.lower() in ("--noemit", "--help", "-h", "--version", "-v") for w in a):
            deny("tsc は出力先を言い切れない（--noEmit なら通る）")
        if name == "sort":
            for k, w in enumerate(a):
                if w.val in ("-o", "--output") or w.val.startswith("--output="):
                    self.target(opt_value(a, k, "--output") if w.val.startswith("--") else a[k + 1] if k + 1 < len(a) else part(w, ""))
                elif w.val.startswith("-o") and len(w.val) > 2:
                    self.target(part(w, w.val[2:]))
            return
        if name in ("awk", "gawk", "mawk", "nawk"):
            opts, ops = parse(a, {"-F", "-v", "-f", "-i", "--include", "-l", "-E"})
            if any("inplace" in (v.val if v else w.val) for w, v in opts):
                deny("awk -i inplace は書き換え")
            if not any(w.val in ("-f", "-E") for w, _ in opts) and ops and re.search(r"system|getline|[>|]", ops[0].val):
                deny("awk の中の書き込み・命令の実行は言い切れない")
            return
        if name in SHELLS:
            return self.shell(a, stdin, depth)
        if PY.fullmatch(name):
            return self.python(a, stdin)
        if name in JS:
            if name == "deno" and a and a[0].val in ("eval", "repl"):
                deny("deno eval はインラインのスクリプト")
            ops = self.interp(a, lambda v: v in ("-e", "--eval", "-p", "--print") or v.startswith(("--eval=", "--print="))
                              or bool(re.fullmatch(r"-[a-zA-Z]*[ep][a-zA-Z]*", v)))
            if not ops and stdin and name in ("node", "nodejs", "tsx", "ts-node"):
                deny("標準入力からのスクリプトは言い切れない")
            return
        if name in ("perl", "ruby"):
            ops = self.interp(a, lambda v: bool(re.fullmatch(r"-[a-zA-Z0-9]*[eE][a-zA-Z0-9]*", v)))
            if not ops and stdin:
                deny("標準入力からのスクリプトは言い切れない")
            if any(re.match(r"-[a-zA-Z]*i", w.val) for w in a):
                if self.role == "auditor":
                    deny("監査役はファイルをその場で書き換えられない（直さずに報告する）")
                for w in ops[1:]:
                    self.target(w)
            return
        if name == "php":
            ops = self.interp(a, lambda v: v in ("-r", "-a", "-B", "-R", "-E", "-F"))
            if not ops and stdin:
                deny("標準入力からのスクリプトは言い切れない")
            return
        if name == "osascript" and any(w.val == "-e" for w in a):
            deny("osascript -e はインラインのスクリプト")

    # ---------- 道具ごと ----------
    def file_cmd(self, name, a):
        opts, ops = parse(a, TAKES.get(name, ()))
        tgt = []
        for w, v in opts:
            if name in ("cp", "mv", "ln", "install") and w.val in ("-t", "--target-directory"):
                if v is None:
                    deny(f"{name} -t の値が無い")
                tgt.append(v)
            elif name in ("cp", "mv", "ln", "install") and w.val.startswith("--target-directory="):
                tgt.append(part(w, w.val.split("=", 1)[1]))
            elif name in ("cp", "mv", "ln", "install") and re.match(r"-[A-Za-z]*t", w.val):
                deny(f"{name} の -t の書き方を言い切れない：{w.val}")
            elif name == "rsync" and w.val.split("=", 1)[0] in RSYNC_OUT:
                tgt.append(v if v is not None else part(w, w.val.split("=", 1)[1] if "=" in w.val else ""))
            elif name == "rsync" and w.val in ("-e", "--rsh") or w.val.startswith("--rsh="):
                deny("rsync の遠くのシェルは外への送信")
        whole = name in WRITE_ALL
        if name == "install" and any(re.match(r"-[A-Za-z]*d", w.val) or w.val == "--directory" for w, _ in opts):
            whole = True
        if name == "cp" and any(re.match(r"-[A-Za-z]*[ls]", w.val) or w.val in ("--link", "--symbolic-link") for w, _ in opts):
            whole = True   # リンクを作る cp は、元も書き先と同じに扱う
        if whole:
            tgt += ops
        elif ops and not tgt:
            tgt.append(ops[-1])
        for w in tgt:
            self.target(w, dir_ok=name in ("mkdir", "rmdir"))

    def sed(self, a):
        opts, ops = parse(a, {"-e", "-f", "--expression", "--file", "-l"})
        inplace = any((re.match(r"-[A-Za-z]*i", w.val) and not w.val.startswith("--")) or w.val.startswith("--in-place")
                      for w, _ in opts)
        scripts = [v.val for w, v in opts if w.val in ("-e", "--expression") and v]
        scripts += [w.val.split("=", 1)[1] for w, _ in opts if w.val.startswith("--expression=")]
        ops = [w for w in ops if w.val != ""] if inplace else ops   # BSD の -i ''
        if not any(w.val in ("-e", "-f", "--expression", "--file") or w.val.startswith(("--expression=", "--file="))
                   for w, _ in opts) and ops:
            scripts.append(ops[0].val)
            ops = ops[1:]
        if any(SED_W.search(s) for s in scripts):
            deny("sed の w・e（ファイルへの書き込み・命令の実行）は言い切れない")
        if inplace:
            if self.role == "auditor":
                deny("監査役はファイルをその場で書き換えられない（Edit と同じ。直さずに報告する）")
            for w in ops:
                self.target(w)

    def git(self, a):
        k, moved = 0, False
        while k < len(a) and a[k].val.startswith("-"):
            v = a[k].val
            if v in ("-C", "--git-dir", "--work-tree") or v.startswith(("--git-dir=", "--work-tree=")):
                moved = True
            k += 2 if v in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
        if k >= len(a):
            return
        sub, rest = a[k].val, a[k + 1:]
        if sub == "checkout":
            if moved or any(w.exp for w in rest):
                deny("git checkout の書き先を言い切れない")
            vals = [w.val for w in rest]
            tg = rest[vals.index("--") + 1:] if "--" in vals else [w for w in rest if not w.val.startswith("-")]
            for w in tg:
                self.target(w)
        elif sub in ("archive", "format-patch"):
            for j, w in enumerate(rest):
                key = w.val.split("=", 1)[0]
                if key in ("-o", "--output", "--output-directory"):
                    self.target(opt_value(rest, j, key) if "=" in w.val else (rest[j + 1] if j + 1 < len(rest) else part(w, "")))
        elif sub == "bundle":
            deny("git bundle は書き先を言い切れない")

    def tar(self, a):
        clusters = [w.val[1:] for w in a if re.match(r"-[A-Za-z]", w.val)]
        if a and not a[0].val.startswith("-"):
            clusters.insert(0, a[0].val)
        letters = "".join(clusters)
        longs = [w.val for w in a if w.val.startswith("--")]
        if "x" in letters or any(v.startswith(("--extract", "--get")) for v in longs):
            deny("tar の展開は書き先を言い切れない")
        if not (any(c in letters for c in "cruA") or any(v.startswith(("--create", "--append", "--update", "--catenate",
                                                                       "--concatenate", "--delete")) for v in longs)):
            return
        for k, w in enumerate(a):
            v = w.val
            val = None
            if v.startswith("--file"):
                val = opt_value(a, k, "--file")
            elif (re.match(r"-[A-Za-z]", v) or (k == 0 and not v.startswith("-"))) and "f" in v:
                rest = v[v.index("f") + 1:]
                val = part(w, rest) if rest else (a[k + 1] if k + 1 < len(a) else part(w, ""))
            if val is not None and val.val != "-":
                self.target(val)

    def curl(self, a):
        for k, w in enumerate(a):
            v = w.val
            if v.startswith("--"):
                key = v.split("=", 1)[0]
                if key in ("--remote-name", "--remote-name-all", "--remote-header-name", "--config", "--output-dir"):
                    deny(f"curl {key} は書き先を言い切れない")
                if key.startswith(("--data", "--form", "--upload", "--json")):
                    deny("外への送信")
                if key in ("--output", "--dump-header", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
                           "--etag-save", "--hsts", "--alt-svc", "--libcurl"):
                    val = opt_value(a, k, key)
                    if val.val != "-":
                        self.target(val)
            elif v.startswith("-") and len(v) > 1:
                for j, ch in enumerate(v[1:], 1):
                    if ch in "OJK":
                        deny("curl -O・-J・-K は書き先を言い切れない")
                    if ch in "dFT":
                        deny("外への送信")
                    if ch in CURL_VAL:
                        rest = v[j + 1:]
                        val = part(w, rest) if rest else (a[k + 1] if k + 1 < len(a) else None)
                        if ch in "oDc":
                            if val is None:
                                deny(f"curl -{ch} の値が無い")
                            if val.val != "-":
                                self.target(val)
                        break

    def wget(self, a):
        named = False
        for k, w in enumerate(a):
            v = w.val
            if v.startswith("--"):
                key = v.split("=", 1)[0]
                if key in ("--post-data", "--post-file", "--body-data", "--body-file", "--method"):
                    deny("外への送信")
                if key in ("--execute", "--directory-prefix", "--recursive", "--mirror", "--page-requisites",
                           "--input-file", "--config"):
                    deny(f"wget {key} は書き先を言い切れない")
                if key == "--spider":
                    named = True
                if key in ("--output-document", "--output-file", "--append-output"):
                    val = opt_value(a, k, key)
                    named = named or key == "--output-document"
                    if val.val != "-":
                        self.target(val)
            elif v.startswith("-") and len(v) > 1:
                for j, ch in enumerate(v[1:], 1):
                    if ch in "ePirmpi":
                        deny(f"wget -{ch} は書き先を言い切れない")
                    if ch in WGET_VAL:
                        rest = v[j + 1:]
                        val = part(w, rest) if rest else (a[k + 1] if k + 1 < len(a) else None)
                        if ch in "Ooa":
                            if val is None:
                                deny(f"wget -{ch} の値が無い")
                            named = named or ch == "O"
                            if val.val != "-":
                                self.target(val)
                        break
        if not named:
            deny("wget は -O で書き先を言わないと、書き先を言い切れない")

    def shell(self, a, stdin, depth):
        k, inline = 0, False
        while k < len(a) and a[k].val[:1] in ("-", "+") and a[k].val not in ("-", "--"):
            v = a[k].val
            if v in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
                k += 2
                continue
            if not v.startswith("--") and "c" in v[1:]:
                inline = True
            if not v.startswith("--") and "s" in v[1:]:
                deny("標準入力からのスクリプトは言い切れない")
            k += 1
        if k < len(a) and a[k].val in ("-", "--"):
            if a[k].val == "-":
                deny("標準入力からのスクリプトは言い切れない")
            k += 1
        if inline:
            if k >= len(a) or a[k].exp:
                deny("sh -c の中身を言い切れない（組み立てた文字列）")
            BashCheck(self.role, self.cwd, self.cd).run(a[k].val, depth + 1)
        elif k >= len(a) and stdin:
            deny("標準入力からのスクリプトは言い切れない")

    def python(self, a, stdin):
        k = 0
        while k < len(a):
            v = a[k].val
            if v == "-":
                deny("標準入力からのスクリプトは言い切れない")
            if not v.startswith("-"):
                return
            if not v.startswith("--"):
                for j, ch in enumerate(v[1:], 1):
                    if ch == "c":
                        deny("インラインのスクリプト（python -c）")
                    if ch == "m":
                        return
                    if ch in "WXQ":
                        if j == len(v) - 1:
                            k += 1
                        break
            k += 1
        if stdin:
            deny("標準入力からのスクリプトは言い切れない")

    def interp(self, a, inline):
        """スクリプトの本体を引数で渡す形を止める。オペランド（最初のファイルから後ろ）を返す。"""
        for k, w in enumerate(a):
            if w.val == "-":
                deny("標準入力からのスクリプトは言い切れない")
            if not w.val.startswith("-"):
                return a[k:]
            if inline(w.val):
                deny(f"インラインのスクリプト（{w.val}）")
        return []


# 資格情報の置き場（HOME からの相対）。ランナーの CRED_PATHS と同じ一覧（#91）。役のどの道具でも触れさせない
CRED_PATHS = (".config/gh", "Library/Keychains", ".ssh", ".git-credentials", ".netrc", ".aws", ".docker", ".npmrc",
              ".config/git")


def is_cred_place(path, cwd):
    """path（~・相対・シンボリックリンク・.. を含んでよい）が、資格情報の場所かその下か（本当のパスで比べる）。"""
    if not path:
        return False
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        p = os.path.join(cwd, p)
    real = os.path.realpath(os.path.normpath(p))
    home = os.path.expanduser("~")
    fold = (lambda x: x.lower()) if sys.platform == "darwin" else (lambda x: x)   # macOS は大文字小文字を区別しない
    for rel in CRED_PATHS:
        for base in {os.path.join(home, rel), os.path.realpath(os.path.join(home, rel))}:
            if fold(real) == fold(base) or fold(real).startswith(fold(base) + os.sep):
                return True
    return False


def main():
    # ランナーが起こした AI（LOOP_ROLE が付いている）だけを止める。人や対話の保守は止めない
    # （誰にでも効く最後の柵は GitHub の ruleset と必須チェック）
    if not os.environ.get("LOOP_ROLE"):
        sys.exit(0)
    try:
        data = json.load(sys.stdin)
    except Exception:
        deny("hook の入力を読めない（止める側に倒す）")
    if not isinstance(data, dict):
        deny("hook の入力の形が違う（止める側に倒す）")
    tool = data.get("tool_name", "")
    ti = data.get("tool_input", {})
    cwd = data.get("cwd") or os.getcwd()
    role = os.environ.get("LOOP_ROLE", "")
    if not isinstance(cwd, str) or "\0" in cwd:
        deny("作業フォルダが読めない")
    if tool in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = (ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or "") if isinstance(ti, dict) else ""
        if not isinstance(target, str) or "\0" in target:
            deny("道具の行き先が読めない（止める側に倒す）")
        if is_cred_place(target, cwd):
            deny(f"資格情報の場所（{target}）には、役のどの道具でも触れない")
    if tool == "Bash":
        if not isinstance(ti, dict) or not isinstance(ti.get("command"), str):
            deny("Bash の入力の形が違う（止める側に倒す）")
        BashCheck(role, cwd).run(ti["command"])
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        if not isinstance(ti, dict):
            deny("書き込みの入力の形が違う（止める側に倒す）")
        p = ti.get("file_path") or ti.get("notebook_path") or ""
        if not isinstance(p, str) or "\0" in p:
            deny("書き込み先が読めない（止める側に倒す）")
        check_path(norm(p, cwd), role)
        if p:
            check_hardlink(os.path.realpath(p if os.path.isabs(p) else os.path.join(cwd, p)))
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:   # 柵が落ちると exit 1 になり、Claude Code は止めない。止める側に倒す
        deny(f"柵の中で思わぬ失敗（{type(e).__name__}）。止める側に倒す")
