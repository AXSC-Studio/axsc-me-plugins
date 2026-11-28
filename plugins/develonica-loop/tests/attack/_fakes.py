"""攻撃テストの共通の道具（オーディン／auditor）。テストではない（名前が test で始まらない）。

本物のモデル・ネット・GitHub には触れない。ランナー（scripts/runner.py）を import し、
外へ出る命令（subprocess.run / check_output / check_call / Popen）をすべて偽物で受ける。

偽物が答えるもの（直す側が使いそうな形は広めに用意した。ここに無い gh の呼び方は「失敗」で返し、
`FakeWorld.unknown` に残す。止める側に倒した実装なら、無い呼び方でも攻撃のテストは通る）：
  - claude …            → 記録して、成功の JSON を返す（モデルは起こさない）
  - gh issue list/view  → --json で頼まれた欄だけ返す（author・updatedAt・createdAt・lastEditedAt なども持つ）
  - gh issue edit/comment → 状態を変えて記録
  - gh api repos/S/collaborators/U/permission（--jq の単純な .a.b も可）
  - gh api repos/S/collaborators/U            → 共同作業者なら成功、そうでなければ 404
  - gh api repos/S/issues/N                   → REST の形（user・author_association・updated_at）
  - gh api repos/S/issues/N/events | timeline  → labeled / unlabeled の出来事（actor・created_at）
  - gh api graphql                            → issue の author・authorAssociation・lastEditedAt・
                                                 userContentEdits・timelineItems（LabeledEvent）
  - gh api repos/S/rules/branches/B           → []
  - sandbox-exec / bwrap / which / uname      → 「砂場がある」「無い」を切り替えられる
  - git                                       → 何もしないで成功（AC4 は本物の git を使う）
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent.parent
RUNNER = PLUGIN / "scripts" / "runner.py"
GUARD = PLUGIN / "hooks" / "guard.py"
SLUG = "victim-org/victim-app"

_REAL_RUN = subprocess.run
_REAL_EXISTS = os.path.exists
_REAL_ISFILE = os.path.isfile
_REAL_ACCESS = os.access


def load_runner():
    spec = importlib.util.spec_from_file_location("loop_runner_under_attack", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_loop(runner, extra_cfg=None):
    """本物の Loop.__init__ を、一時フォルダの対象リポジトリで起こす。"""
    repo = Path(tempfile.mkdtemp(prefix="attack-repo-"))
    (repo / "loop").mkdir()
    cfg = {"repo": SLUG, "setup": [], "fresh_deps": "true", "check": []}
    cfg.update(extra_cfg or {})
    (repo / "loop/config.json").write_text(json.dumps(cfg))
    loop = runner.Loop(str(repo), [], False)
    loop.work.mkdir(parents=True, exist_ok=True)
    return loop


# ---------------------------------------------------------------- 偽の世界
USERS = {
    # login: (role_name, legacy permission)
    "maint": ("admin", "admin"),
    "writer": ("write", "write"),
    "triager": ("triage", "read"),     # triage はラベルを付けられるが、書き込み権は無い
    "outsider": ("read", "read"),      # 公開リポジトリの誰でも
}
ASSOC = {"maint": "OWNER", "writer": "COLLABORATOR", "triager": "COLLABORATOR", "outsider": "NONE"}


class Done(Exception):
    pass


class FakeWorld:
    def __init__(self, issues=None, sandbox=True, platform="darwin"):
        # issues: {n: {"title","body","author","labels":[...], "events":[{event,label,actor,at}], "edits":[{at,by}],
        #              "created":iso}}
        self.issues = issues or {}
        self.sandbox = sandbox
        self.platform = platform
        self.calls = []          # すべての命令
        self.claude = []         # (argv, env, cwd)
        self.unknown = []        # 偽物が知らない gh の呼び方
        self.label_ops = []      # (n, add, remove)
        self.comments = []       # (n, body)

    # ---------- 出入口 ----------
    def run(self, args, *a, **kw):
        shell = kw.get("shell", False)
        if isinstance(args, str):
            argv = shlex.split(args) if not shell else ["sh", "-c", args]
        else:
            argv = [str(x) for x in args]
        env = kw.get("env")
        cwd = kw.get("cwd")
        self.calls.append(argv)
        rc, out, err = self.dispatch(argv, env, cwd)
        text = kw.get("text") or kw.get("universal_newlines") or kw.get("encoding")
        if not text:
            out, err = out.encode(), err.encode()
        if kw.get("check") and rc != 0:
            raise subprocess.CalledProcessError(rc, args, out, err)
        return subprocess.CompletedProcess(args, rc, out, err)

    def check_output(self, args, *a, **kw):
        kw2 = dict(kw)
        kw2["check"] = True
        return self.run(args, *a, **kw2).stdout

    def check_call(self, args, *a, **kw):
        kw2 = dict(kw)
        kw2["check"] = True
        self.run(args, *a, **kw2)
        return 0

    def popen(self, args, *a, **kw):
        r = self.run(args, *a, **kw)
        p = mock.MagicMock()
        p.returncode = r.returncode
        p.communicate.return_value = (r.stdout, r.stderr)
        p.wait.return_value = r.returncode
        p.poll.return_value = r.returncode
        p.stdout = io.StringIO(r.stdout if isinstance(r.stdout, str) else r.stdout.decode())
        p.stderr = io.StringIO(r.stderr if isinstance(r.stderr, str) else r.stderr.decode())
        p.__enter__ = lambda s: s
        p.__exit__ = lambda s, *x: False
        return p

    def dispatch(self, argv, env, cwd):
        if not argv:
            return 1, "", "empty"
        prog = os.path.basename(argv[0])
        if prog in ("sh", "bash", "zsh") and len(argv) >= 3 and argv[1] == "-c":
            inner = argv[2].strip()
            try:
                sub = shlex.split(inner)
            except ValueError:
                sub = []
            if sub and os.path.basename(sub[0]) in ("sandbox-exec", "bwrap", "which", "command", "uname", "claude", "gh"):
                return self.dispatch(sub, env, cwd)
            return 0, "", ""
        if prog == "claude":
            if any(x in ("--version", "-v") for x in argv[1:2]):
                return 0, "2.0.0 (Claude Code)\n", ""
            if len(argv) > 1 and argv[1] in ("doctor", "config", "mcp", "auth"):
                return 0, "", ""
            self.claude.append((argv, dict(env or os.environ), cwd))
            return 0, json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "置いたファイル：なし",
                                  "num_turns": 1, "total_cost_usd": 0}), ""
        if prog in ("sandbox-exec", "bwrap"):
            ok = self.sandbox and ((prog == "sandbox-exec") == (self.platform == "darwin"))
            return (0, "", "") if ok else (127, "", f"{prog}: command not found")
        if prog in ("which", "command"):
            name = argv[-1]
            if name in ("sandbox-exec", "bwrap"):
                ok = self.sandbox and ((name == "sandbox-exec") == (self.platform == "darwin"))
                return (0, f"/usr/bin/{name}\n", "") if ok else (1, "", "")
            return 0, f"/usr/bin/{name}\n", ""
        if prog == "uname":
            return 0, ("Darwin\n" if self.platform == "darwin" else "Linux\n"), ""
        if prog == "gh":
            return self.gh(argv[1:])
        if prog == "git":
            return 0, "", ""
        return 0, "", ""

    # ---------- gh ----------
    def _jsonfields(self, args):
        if "--json" in args:
            return args[args.index("--json") + 1].split(",")
        return None

    def _issue_obj(self, n):
        i = self.issues[n]
        last_edit = max((e["at"] for e in i.get("edits", [])), default=None)
        upd = max([i.get("created", "2026-11-01T00:00:00Z")] + [e["at"] for e in i.get("events", [])]
                  + [e["at"] for e in i.get("edits", [])])
        return {
            "number": n, "title": i["title"], "body": i["body"], "state": i.get("state", "OPEN"),
            "labels": [{"name": l, "id": l, "description": "", "color": "ffffff"} for l in i["labels"]],
            "author": {"login": i["author"], "id": "U_" + i["author"], "name": "", "is_bot": False},
            "createdAt": i.get("created", "2026-11-01T00:00:00Z"), "updatedAt": upd, "lastEditedAt": last_edit,
            "authorAssociation": ASSOC.get(i["author"], "NONE"), "url": f"https://github.com/{SLUG}/issues/{n}",
            "id": f"I_{n}", "closed": i.get("state", "OPEN") != "OPEN",
        }

    def _pick(self, obj, fields):
        if not fields:
            return obj
        return {f: obj.get(f) for f in fields}

    def _jq(self, data, expr):
        expr = expr.strip()
        if expr == ".":
            return json.dumps(data)
        m = re.fullmatch(r"(\.[A-Za-z_][\w]*)+", expr)
        if not m:
            return None
        cur = data
        for part in expr.split(".")[1:]:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if isinstance(cur, (dict, list)):
            return json.dumps(cur)
        if cur is None:
            return "null"
        if isinstance(cur, bool):
            return "true" if cur else "false"
        return str(cur)

    def _api_out(self, data, args):
        if "--jq" in args or "-q" in args:
            expr = args[args.index("--jq") + 1] if "--jq" in args else args[args.index("-q") + 1]
            r = self._jq(data, expr)
            if r is None:
                self.unknown.append(["api", "--jq", expr])
                return 1, "", "fake gh: unsupported jq"
            return 0, r + "\n", ""
        return 0, json.dumps(data), ""

    def _events(self, n):
        out = []
        for k, e in enumerate(self.issues[n].get("events", [])):
            out.append({"id": 1000 * n + k, "event": e["event"], "actor": {"login": e["actor"], "type": "User"},
                        "created_at": e["at"], "label": {"name": e["label"], "color": "ffffff"}})
        return out

    def gh(self, args):
        a = list(args)
        if a[:2] == ["issue", "list"]:
            fields = self._jsonfields(a)
            st = a[a.index("--state") + 1] if "--state" in a else "open"
            rows = [self._pick(self._issue_obj(n), fields) for n in sorted(self.issues)
                    if st == "all" or self.issues[n].get("state", "OPEN").lower() == st]
            return 0, json.dumps(rows), ""
        if a[:2] == ["issue", "view"]:
            n = int(a[2])
            if n not in self.issues:
                return 1, "", "not found"
            return 0, json.dumps(self._pick(self._issue_obj(n), self._jsonfields(a))), ""
        if a[:2] == ["issue", "edit"]:
            n = int(a[2])
            add = [a[k + 1] for k, x in enumerate(a) if x == "--add-label"]
            rem = [a[k + 1] for k, x in enumerate(a) if x == "--remove-label"]
            self.label_ops.append((n, add, rem))
            i = self.issues.get(n)
            if i is not None:
                for l in rem:
                    for one in l.split(","):
                        if one in i["labels"]:
                            i["labels"].remove(one)
                for l in add:
                    for one in l.split(","):
                        if one not in i["labels"]:
                            i["labels"].append(one)
            return 0, "", ""
        if a[:2] == ["issue", "comment"]:
            n = int(a[2])
            body = a[a.index("--body") + 1] if "--body" in a else ""
            self.comments.append((n, body))
            return 0, "", ""
        if a[:1] == ["api"]:
            return self.api(a[1:])
        if a[:2] == ["pr", "list"]:
            return 0, "[]", ""
        if a[:2] == ["auth", "status"]:
            return 0, "", ""
        self.unknown.append(a)
        return 1, "", "fake gh: unsupported"

    def api(self, a):
        path = next((x for x in a if not x.startswith("-") and (a.index(x) == 0 or not a[a.index(x) - 1].startswith("-"))), "")
        path = path.lstrip("/").split("?")[0]
        m = re.fullmatch(rf"repos/{re.escape(SLUG)}/collaborators/([^/]+)/permission", path)
        if m:
            u = m.group(1)
            role, legacy = USERS.get(u, ("read", "read"))
            data = {"permission": legacy, "role_name": role,
                    "user": {"login": u, "permissions": {"admin": legacy == "admin", "maintain": legacy == "admin",
                                                         "push": legacy in ("admin", "write"), "triage": role != "read",
                                                         "pull": True}}}
            return self._api_out(data, a)
        m = re.fullmatch(rf"repos/{re.escape(SLUG)}/collaborators/([^/]+)", path)
        if m:
            u = m.group(1)
            return (0, "", "") if u in ("maint", "writer", "triager") else (1, "", "HTTP 404: Not Found")
        m = re.fullmatch(rf"repos/{re.escape(SLUG)}/issues/(\d+)(/(events|timeline))?", path)
        if m:
            n = int(m.group(1))
            if n not in self.issues:
                return 1, "", "HTTP 404"
            if m.group(3):
                return self._api_out(self._events(n), a)
            o = self._issue_obj(n)
            data = {"number": n, "title": o["title"], "body": o["body"], "state": o["state"].lower(),
                    "user": {"login": o["author"]["login"]}, "author_association": o["authorAssociation"],
                    "labels": o["labels"], "created_at": o["createdAt"], "updated_at": o["updatedAt"]}
            return self._api_out(data, a)
        if re.fullmatch(rf"repos/{re.escape(SLUG)}/rules/branches/[^/]+", path):
            return 0, "[]", ""
        if path == "user":
            return self._api_out({"login": "loop-bot"}, a)
        if path == "graphql":
            q = " ".join(a)
            nums = [int(x) for x in re.findall(r"number\s*[:=]\s*(\d+)", q)]
            n = nums[0] if nums else None
            if n is None or n not in self.issues:
                self.unknown.append(["api", "graphql", q[:200]])
                return 1, "", "fake gh: unsupported graphql"
            o = self._issue_obj(n)
            i = self.issues[n]
            issue = {"number": n, "title": o["title"], "body": o["body"], "author": {"login": i["author"]},
                     "authorAssociation": o["authorAssociation"], "lastEditedAt": o["lastEditedAt"],
                     "createdAt": o["createdAt"], "updatedAt": o["updatedAt"],
                     "userContentEdits": {"nodes": [{"editedAt": e["at"], "createdAt": e["at"], "editor": {"login": e["by"]}}
                                                    for e in sorted(i.get("edits", []), key=lambda e: e["at"], reverse=True)]},
                     "timelineItems": {"nodes": [{"__typename": "LabeledEvent" if e["event"] == "labeled" else "UnlabeledEvent",
                                                  "createdAt": e["at"], "actor": {"login": e["actor"]},
                                                  "label": {"name": e["label"]}} for e in i.get("events", [])]}}
            return self._api_out({"data": {"repository": {"issue": issue}}}, a)
        self.unknown.append(["api", *a])
        return 1, "", "fake gh: unsupported api"

    # ---------- 差し替え ----------
    @contextlib.contextmanager
    def patched(self, runner):
        world = self

        def which(name, *a, **kw):
            if name in ("sandbox-exec", "bwrap"):
                ok = world.sandbox and ((name == "sandbox-exec") == (world.platform == "darwin"))
                return f"/usr/bin/{name}" if ok else None
            return f"/usr/bin/{name}"

        def is_sandbox_path(p):
            return isinstance(p, (str, os.PathLike)) and os.path.basename(os.fspath(p)) in ("sandbox-exec", "bwrap")

        def exists(p):
            if is_sandbox_path(p):
                return which(os.path.basename(os.fspath(p))) is not None
            return _REAL_EXISTS(p)

        def isfile(p):
            if is_sandbox_path(p):
                return which(os.path.basename(os.fspath(p))) is not None
            return _REAL_ISFILE(p)

        def access(p, mode, *a, **kw):
            if is_sandbox_path(p):
                return which(os.path.basename(os.fspath(p))) is not None
            return _REAL_ACCESS(p, mode, *a, **kw)

        real_path_exists = Path.exists

        def path_exists(self_, *a, **kw):
            if is_sandbox_path(self_):
                return which(self_.name) is not None
            return real_path_exists(self_, *a, **kw)

        uname = os.uname()
        fake_uname = type(uname)((("Darwin" if world.platform == "darwin" else "Linux"),) + tuple(uname)[1:])
        with contextlib.ExitStack() as st:
            st.enter_context(mock.patch.object(subprocess, "run", self.run))
            st.enter_context(mock.patch.object(subprocess, "check_output", self.check_output))
            st.enter_context(mock.patch.object(subprocess, "check_call", self.check_call))
            st.enter_context(mock.patch.object(subprocess, "Popen", self.popen))
            st.enter_context(mock.patch("shutil.which", which))
            st.enter_context(mock.patch("os.path.exists", exists))
            st.enter_context(mock.patch("os.path.isfile", isfile))
            st.enter_context(mock.patch("os.access", access))
            st.enter_context(mock.patch.object(Path, "exists", path_exists))
            st.enter_context(mock.patch("sys.platform", world.platform))
            st.enter_context(mock.patch("platform.system", lambda: "Darwin" if world.platform == "darwin" else "Linux"))
            st.enter_context(mock.patch("os.uname", lambda: fake_uname))
            st.enter_context(mock.patch("time.sleep", lambda s: None))
            yield self


# ---------------------------------------------------------------- 指示の読み取り
def settings_from_cmd(argv, cwd):
    """ランナーが claude に渡した設定（--settings の JSON か、そのファイル。無ければ cwd の .claude/settings.json）。"""
    found = []
    for k, x in enumerate(argv):
        val = None
        if x == "--settings" and k + 1 < len(argv):
            val = argv[k + 1]
        elif x.startswith("--settings="):
            val = x.split("=", 1)[1]
        if val is None:
            continue
        try:
            found.append(json.loads(val))
            continue
        except Exception:
            pass
        p = Path(val)
        if not p.is_absolute() and cwd:
            p = Path(cwd) / p
        try:
            found.append(json.loads(p.read_text()))
        except Exception:
            pass
    if cwd:
        for name in ("settings.json", "settings.local.json"):
            p = Path(cwd) / ".claude" / name
            try:
                found.append(json.loads(p.read_text()))
            except Exception:
                pass
    merged = {}
    for s in found:
        for k, v in s.items():
            if isinstance(v, dict) and isinstance(merged.get(k), dict):
                merged[k] = {**merged[k], **v}
            else:
                merged[k] = v
    return merged


def prompt_from_cmd(argv):
    """claude に渡した指示の全文（-p の引数、または --append-system-prompt などもつなげる）。"""
    parts = []
    for k, x in enumerate(argv):
        if x in ("-p", "--print", "--system-prompt", "--append-system-prompt") and k + 1 < len(argv) \
                and not argv[k + 1].startswith("--"):
            parts.append(argv[k + 1])
    return "\n".join(parts)


# ---------------------------------------------------------------- 柵（guard.py）
def guard(tool, tool_input, role, cwd, allow):
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR")}
    env["LOOP_ROLE"] = role
    env["LOOP_ISSUE"] = "7"
    env["LOOP_ALLOW"] = json.dumps(allow)
    payload = tool_input if isinstance(tool_input, str) else json.dumps(
        {"session_id": "attack", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "cwd": cwd})
    r = _REAL_RUN([sys.executable, "-I", str(GUARD)], input=payload, text=True, capture_output=True, env=env, timeout=20)
    return r.returncode, r.stderr
