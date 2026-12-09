"""Issue #1 の受け入れ基準 AC1〜AC6 を数えるテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/axsc-me-bml-loop/tests -p "test_*.py" -v
AC4b と AC7 は tests/guard_selftest.py が数える。

- test_ACn_* （本物）：plugin の中の本物のファイルを数える
- test_ACn_checker_* （物差しの自己テスト）：わざと壊した見本を、同じ数え方が不合格にできるかを確かめる
"""
import importlib.util
import json
import os
import re
import shutil
import tempfile
import types
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
AGENTS = PLUGIN / "agents"
RUNNER = PLUGIN / "scripts" / "runner.py"

AGENT_FILES = ("analy-define.md", "akito-build.md", "pam-order.md", "audin-audit.md")
HEADINGS = (
    "## Job┊役目",
    "## May / Must not┊やってよい／ダメ",
    "## Receives / Hands over┊受け取る／渡す",
    "## Pass looks like┊合格の形",
    "## Enforced at┊強制している場所",
)
MAY_MUST_NOT = HEADINGS[1]
NG_PREFIX = "- NG:"
NG_TAIL = re.compile(r"— enforced: (hook|runner|tools) (\S+)$")


# ---------- 数え方（本物にも見本にも同じものを使う） ----------
def split_frontmatter(text):
    """先頭が '---' の行で始まり、次の '---' の行で閉じる部分を frontmatter とする。(dict, 本文) か (None, text)。"""
    lines = text.split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None, text
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") == "---":
            return parse_yaml_subset(lines[1:i]), "\n".join(lines[i + 1:])
    return None, text


def parse_yaml_subset(lines):
    """frontmatter の `key: value` と、`key:` の下の `- item` の並びだけを読む。"""
    fm, last = {}, None
    for raw in lines:
        line = raw.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            last = m.group(1)
            fm[last] = m.group(2).strip()
            continue
        m = re.match(r"^\s+-\s*(.+)$", line)
        if m and last is not None:
            cur = fm[last]
            fm[last] = (cur if isinstance(cur, list) else ([] if cur == "" else [cur])) + [m.group(1).strip()]
    return fm


def tool_names(value):
    """frontmatter の tools を道具の名前の集合にする（`Bash(ls *)` は Bash と数える）。"""
    if value is None:
        return None
    items = value if isinstance(value, list) else [value]
    out = set()
    for it in items:
        s = str(it).strip()
        if s.startswith("[") and s.endswith("]"):
            s = s[1:-1]
        for part in re.split(r",(?![^()]*\))", s):
            name = part.strip().strip("'\"").strip()
            if name:
                out.add(re.split(r"[\s(]", name, maxsplit=1)[0])
    return out


def problems_ac1(agents_dir):
    p = Path(agents_dir)
    if not p.is_dir():
        return [f"{p} が無い"]
    out = []
    names = sorted(os.listdir(p))
    if names != sorted(AGENT_FILES):
        out.append(f"agents/ の中身が4つの決まったファイルでない：{names}")
    for f in AGENT_FILES:
        fp = p / f
        if not fp.is_file():
            continue
        fm, _ = split_frontmatter(fp.read_text(encoding="utf-8"))
        if fm is None:
            out.append(f"{f}：frontmatter が無い")
            continue
        for key in ("name", "description"):
            v = fm.get(key)
            if not v or (isinstance(v, str) and not v.strip().strip("'\"")):
                out.append(f"{f}：frontmatter に {key} が無い")
    return out


def h2_lines(text):
    return [ln.rstrip("\r") for ln in text.split("\n") if ln.startswith("## ")]


def problems_ac2(text):
    seen = [h for h in h2_lines(text) if h in HEADINGS]
    missing = [h for h in HEADINGS if h not in seen]
    out = [f"見出しが無い：{h}" for h in missing]
    if not missing and tuple(seen) != HEADINGS:
        out.append(f"見出しの順か数が違う：{seen}")
    return out


def may_must_not_section(text):
    lines = text.split("\n")
    idx = [i for i, ln in enumerate(lines) if ln.rstrip("\r") == MAY_MUST_NOT]
    if len(idx) != 1:
        return None
    sec = []
    for ln in lines[idx[0] + 1:]:
        if re.match(r"^#{1,2} ", ln):
            break
        sec.append(ln.rstrip("\r"))
    return sec


def problems_ac3(text, root):
    sec = may_must_not_section(text)
    if sec is None:
        return [f"{MAY_MUST_NOT} の節が1つでない"]
    ng = [ln for ln in sec if ln.startswith(NG_PREFIX)]
    if not ng:
        return ["- NG: の行が1つも無い"]
    out = []
    for ln in ng:
        m = NG_TAIL.search(ln)
        if not m:
            out.append(f"末尾に — enforced: <hook|runner|tools> <file> が無い：{ln}")
        elif not (Path(root) / m.group(2)).is_file():
            out.append(f"強制している場所のファイルが無い：{m.group(2)}（{ln}）")
    return out


def problems_ac4_pam(text):
    fm, _ = split_frontmatter(text)
    if fm is None or "tools" not in fm:
        return ["パムの frontmatter に tools が無い（書かないと全部の道具を持つ）"]
    bad = tool_names(fm["tools"]) & {"Write", "Edit", "Bash"}
    return [f"パムの tools に入っていてはいけない道具：{sorted(bad)}"] if bad else []


def problems_ac4_audin(text):
    fm, _ = split_frontmatter(text)
    if fm is None or "tools" not in fm:
        return ["オーディンの frontmatter に tools が無い（書かないと全部の道具を持つ）"]
    return ["オーディンの tools に Edit が入っている"] if "Edit" in tool_names(fm["tools"]) else []


# ---------- 見本（物差しの自己テスト用） ----------
GOOD_FM = "---\nname: x\ndescription: y\ntools: Read, Grep\n---\n"
GOOD_BODY = (
    "## Job┊役目\nやること\n"
    "## May / Must not┊やってよい／ダメ\n- OK: 読む\n- NG: 書く — enforced: hook hooks/guard.py\n"
    "## Receives / Hands over┊受け取る／渡す\nx\n"
    "## Pass looks like┊合格の形\nx\n"
    "## Enforced at┊強制している場所\nx\n"
)


def make_agents(root, files):
    d = Path(root) / "agents"
    d.mkdir(parents=True)
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    return d


def read_agent(name):
    fp = AGENTS / name
    if not fp.is_file():
        raise AssertionError(f"agents/{name} がまだ無い")
    return fp.read_text(encoding="utf-8")


# ---------- AC1 ----------
class AC1(unittest.TestCase):
    def test_AC1_exactly_four_agent_files_with_name_and_description(self):
        self.assertEqual(problems_ac1(AGENTS), [])

    def test_AC1_checker_accepts_good_four(self):
        with tempfile.TemporaryDirectory() as t:
            d = make_agents(t, {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES})
            self.assertEqual(problems_ac1(d), [])

    def test_AC1_checker_rejects_five_files(self):
        with tempfile.TemporaryDirectory() as t:
            files = {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES}
            files["extra.md"] = GOOD_FM + GOOD_BODY
            self.assertNotEqual(problems_ac1(make_agents(t, files)), [])

    def test_AC1_checker_rejects_three_files(self):
        with tempfile.TemporaryDirectory() as t:
            files = {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES[:3]}
            self.assertNotEqual(problems_ac1(make_agents(t, files)), [])

    def test_AC1_checker_rejects_wrong_name_four_files(self):
        with tempfile.TemporaryDirectory() as t:
            files = {f: GOOD_FM + GOOD_BODY for f in ("analy-define.md", "akito-build.md", "pam-order.md", "odin.md")}
            self.assertNotEqual(problems_ac1(make_agents(t, files)), [])

    def test_AC1_checker_rejects_missing_frontmatter(self):
        with tempfile.TemporaryDirectory() as t:
            files = {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES}
            files["pam-order.md"] = GOOD_BODY
            self.assertNotEqual(problems_ac1(make_agents(t, files)), [])

    def test_AC1_checker_rejects_unclosed_frontmatter(self):
        with tempfile.TemporaryDirectory() as t:
            files = {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES}
            files["akito-build.md"] = "---\nname: x\ndescription: y\n" + GOOD_BODY
            self.assertNotEqual(problems_ac1(make_agents(t, files)), [])

    def test_AC1_checker_rejects_missing_name_or_description(self):
        for fm in ("---\ndescription: y\n---\n", "---\nname: x\n---\n", "---\nname:\ndescription: y\n---\n",
                   "---\nname: x\ndescription: \"\"\n---\n"):
            with self.subTest(fm=fm), tempfile.TemporaryDirectory() as t:
                files = {f: GOOD_FM + GOOD_BODY for f in AGENT_FILES}
                files["audin-audit.md"] = fm + GOOD_BODY
                self.assertNotEqual(problems_ac1(make_agents(t, files)), [])


# ---------- AC2 ----------
class AC2(unittest.TestCase):
    def test_AC2_all_four_have_five_headings_in_order(self):
        for f in AGENT_FILES:
            with self.subTest(file=f):
                self.assertEqual(problems_ac2(read_agent(f)), [])

    def test_AC2_checker_accepts_good(self):
        self.assertEqual(problems_ac2(GOOD_FM + GOOD_BODY), [])

    def test_AC2_checker_rejects_each_missing_heading(self):
        for h in HEADINGS:
            with self.subTest(missing=h):
                self.assertNotEqual(problems_ac2(GOOD_BODY.replace(h + "\n", "")), [])

    def test_AC2_checker_rejects_wrong_order(self):
        swapped = GOOD_BODY.replace(HEADINGS[2], "\0").replace(HEADINGS[3], HEADINGS[2]).replace("\0", HEADINGS[3])
        self.assertNotEqual(problems_ac2(swapped), [])

    def test_AC2_checker_rejects_duplicate_heading(self):
        self.assertNotEqual(problems_ac2(GOOD_BODY + HEADINGS[0] + "\n"), [])

    def test_AC2_checker_rejects_near_miss_text(self):
        for bad in ("## Job | 役目", "## Job┊ 役目", "### Job┊役目", "## job┊役目", "## Job┊役目 ", "## May / Must not┊やってよい/ダメ"):
            with self.subTest(bad=bad):
                good = HEADINGS[0] if "Job" in bad or "job" in bad else HEADINGS[1]
                self.assertNotEqual(problems_ac2(GOOD_BODY.replace(good + "\n", bad + "\n")), [])


# ---------- AC3 ----------
class AC3(unittest.TestCase):
    def test_AC3_every_NG_line_ends_with_enforced_place(self):
        for f in AGENT_FILES:
            with self.subTest(file=f):
                self.assertEqual(problems_ac3(read_agent(f), PLUGIN), [])

    def _root(self, t):
        (Path(t) / "hooks").mkdir()
        (Path(t) / "hooks" / "guard.py").write_text("")
        (Path(t) / "scripts").mkdir()
        (Path(t) / "scripts" / "runner.py").write_text("")
        return t

    def test_AC3_checker_accepts_hook_runner_tools(self):
        with tempfile.TemporaryDirectory() as t:
            root = self._root(t)
            body = GOOD_BODY.replace(
                "- NG: 書く — enforced: hook hooks/guard.py\n",
                "- NG: 書く — enforced: hook hooks/guard.py\n- NG: 押す — enforced: runner scripts/runner.py\n"
                "- NG: 消す — enforced: tools hooks/guard.py\n")
            self.assertEqual(problems_ac3(body, root), [])

    def test_AC3_checker_rejects_NG_without_tail(self):
        with tempfile.TemporaryDirectory() as t:
            body = GOOD_BODY.replace("- OK: 読む\n", "- OK: 読む\n- NG: main に push する\n")
            self.assertNotEqual(problems_ac3(body, self._root(t)), [])

    def test_AC3_checker_rejects_bad_tails(self):
        tails = [
            " — enforced: human hooks/guard.py",       # 種類が hook|runner|tools でない
            " — enforced: hook",                         # ファイルが無い
            " - enforced: hook hooks/guard.py",          # ダッシュが違う
            " — enforced: hook hooks/guard.py。",        # 末尾で終わっていない
            " — enforced: hook hooks/guard.py 他",       # 末尾で終わっていない
            " — enforced: hook hooks/missing.py",        # 指したファイルが無い
            " （— enforced: hook hooks/guard.py）",
        ]
        for tail in tails:
            with self.subTest(tail=tail), tempfile.TemporaryDirectory() as t:
                body = GOOD_BODY.replace("- NG: 書く — enforced: hook hooks/guard.py\n", f"- NG: 書く{tail}\n")
                self.assertNotEqual(problems_ac3(body, self._root(t)), [])

    def test_AC3_checker_rejects_one_bad_among_good(self):
        with tempfile.TemporaryDirectory() as t:
            body = GOOD_BODY.replace("- OK: 読む\n", "- OK: 読む\n- NG: 1 — enforced: hook hooks/guard.py\n- NG: 2\n")
            self.assertNotEqual(problems_ac3(body, self._root(t)), [])

    def test_AC3_checker_rejects_no_NG_lines(self):
        with tempfile.TemporaryDirectory() as t:
            body = GOOD_BODY.replace("- NG: 書く — enforced: hook hooks/guard.py\n", "")
            self.assertNotEqual(problems_ac3(body, self._root(t)), [])

    def test_AC3_checker_only_counts_lines_under_may_must_not(self):
        with tempfile.TemporaryDirectory() as t:
            body = GOOD_BODY + "- NG: 別の節の行は数えない\n"  # 最後の節（Enforced at）の下
            self.assertEqual(problems_ac3(body, self._root(t)), [])


# ---------- AC4 ----------
class AC4(unittest.TestCase):
    def test_AC4_pam_tools_have_no_write_edit_bash(self):
        self.assertEqual(problems_ac4_pam(read_agent("pam-order.md")), [])

    def test_AC4_audin_tools_have_no_edit(self):
        self.assertEqual(problems_ac4_audin(read_agent("audin-audit.md")), [])

    def test_AC4_checker_accepts_read_only_pam(self):
        for tools in ("Read, Grep, Glob", "[Read, Grep]", "\n  - Read\n  - Grep"):
            with self.subTest(tools=tools):
                self.assertEqual(problems_ac4_pam(f"---\nname: pam\ndescription: d\ntools: {tools}\n---\n"), [])

    def test_AC4_checker_rejects_pam_with_write_edit_bash(self):
        for tools in ("Read, Write", "Read, Edit", "Bash", "Read, Bash(ls *)", "[Read, Write]", "\n  - Read\n  - Edit",
                      "Read,Grep,Write", "'Write'"):
            with self.subTest(tools=tools):
                self.assertNotEqual(problems_ac4_pam(f"---\nname: pam\ndescription: d\ntools: {tools}\n---\n"), [])

    def test_AC4_checker_rejects_pam_without_tools(self):
        self.assertNotEqual(problems_ac4_pam("---\nname: pam\ndescription: d\n---\n"), [])
        self.assertNotEqual(problems_ac4_pam("name: pam\ntools: Read\n"), [])

    def test_AC4_checker_audin(self):
        ok = "---\nname: audin\ndescription: d\ntools: Read, Grep, Write, Bash\n---\n"
        self.assertEqual(problems_ac4_audin(ok), [])
        for tools in ("Read, Edit", "[Edit]", "\n  - Read\n  - Edit"):
            with self.subTest(tools=tools):
                self.assertNotEqual(problems_ac4_audin(f"---\nname: audin\ndescription: d\ntools: {tools}\n---\n"), [])
        self.assertNotEqual(problems_ac4_audin("---\nname: audin\ndescription: d\n---\n"), [])


# ---------- AC5 ----------
class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, args, cwd=None, check=True, timeout=None, env=None, shell=False):
        self.calls.append({"args": list(args), "env": env, "cwd": cwd})
        return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": "ok", "is_error": False}), stderr="")


class AC5(unittest.TestCase):
    """runner の Loop.ask(role, n, issue, note) が組み上げる指示の文を、claude を起こさずに取り出して数える。

    plugin をまるごと一時フォルダに写し、写した agents/*.md の本文に目印の行を足してから、
    写した scripts/runner.py を読み込む。目印が指示の文に入れば、その場でそのファイルを読んだと分かる。
    """
    N = 4271

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.copy = Path(self.tmp) / "plugin"
        shutil.copytree(PLUGIN, self.copy, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        self.marks = {}
        for f in ("analy-define.md", "akito-build.md"):
            fp = self.copy / "agents" / f
            self.assertTrue(fp.is_file(), f"agents/{f} がまだ無い")
            mark = f"目印-{f}-{{n}}-e6b1"
            fp.write_text(fp.read_text(encoding="utf-8").rstrip("\n") + f"\n{mark}\n", encoding="utf-8")
            self.marks[f] = mark

    def _ask(self, role):
        spec = importlib.util.spec_from_file_location(f"runner_copy_{role}", self.copy / "scripts" / "runner.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        loop = object.__new__(mod.Loop)
        loop.c = json.loads(json.dumps(mod.DEFAULTS))
        loop.jail = Path(self.tmp) / "jail"
        loop.app = Path(self.tmp)
        loop.work = Path(self.tmp)
        loop.cur = self.N
        fake = FakeRun()
        loop.sh = fake
        loop.log = lambda *a, **k: None
        loop.say = lambda *a, **k: None
        issue = {"number": self.N, "title": "題のテスト", "body": "本文のテスト"}
        loop.ask(role, self.N, issue, None)
        claude = [c for c in fake.calls if c["args"] and c["args"][0] == "claude"]
        self.assertEqual(len(claude), 1, f"claude の呼び出しが1回でない：{fake.calls}")
        args = claude[0]["args"]
        self.assertIn("-p", args)
        return args[args.index("-p") + 1], claude[0]["env"] or {}

    def _check(self, role, mine, other):
        prompt, env = self._ask(role)
        body = (self.copy / "agents" / mine).read_text(encoding="utf-8")
        _, text = split_frontmatter(body)
        self.assertIn("{n}", text.replace(self.marks[mine], ""), f"agents/{mine} の本文に {{n}} が無い")
        self.assertIn(self.marks[mine].replace("{n}", str(self.N)), prompt, f"agents/{mine} の本文が指示に入っていない")
        self.assertNotIn(self.marks[other].replace("{n}", str(self.N)), prompt, f"{role} の指示に agents/{other} が混ざった")
        self.assertNotIn("{n}", prompt)
        for line in text.split("\n"):
            if "{n}" in line and "{" not in line.replace("{n}", ""):
                self.assertIn(line.replace("{n}", str(self.N)), prompt)
            elif line.strip() and "{" not in line:
                self.assertIn(line, prompt)
        self.assertEqual(env.get("LOOP_ROLE"), role)

    def test_AC5_definer_prompt_comes_from_agents_analy(self):
        self._check("definer", "analy-define.md", "akito-build.md")

    def test_AC5_executor_prompt_comes_from_agents_akito(self):
        self._check("executor", "akito-build.md", "analy-define.md")


# ---------- AC6 ----------
class AC6(unittest.TestCase):
    def test_AC6_prompts_dir_is_gone(self):
        self.assertFalse((PLUGIN / "prompts").exists(), "prompts/ がまだある")

    def test_AC6_runner_does_not_point_to_prompts(self):
        src = RUNNER.read_text(encoding="utf-8")
        hits = [ln.strip() for ln in src.split("\n") if re.search(r"""(['"/]prompts\b|\bprompts/)""", ln)]
        self.assertEqual(hits, [], f"runner.py に prompts/ を指す所が残っている：{hits}")

    def test_AC6_checker_catches_path_forms(self):
        pat = re.compile(r"""(['"/]prompts\b|\bprompts/)""")
        for s in ('PLUGIN / f"prompts/{role}.md"', 'PLUGIN / "prompts" / f"{role}.md"', "os.path.join(p, 'prompts', r)",
                  'x = PLUGIN/"prompts"'):
            with self.subTest(s=s):
                self.assertTrue(pat.search(s))
        self.assertFalse(pat.search('prompt = tpl.replace("{n}", str(n))'))


if __name__ == "__main__":
    unittest.main()
