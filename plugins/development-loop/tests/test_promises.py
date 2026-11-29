"""Issue #23：約束の対応表（PROMISES.md）のテスト（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

約束とは、agents/*.md と skills/*/SKILL.md の `- NG:` で始まる行のこと。ただし
見出しがちょうど「Declared, not enforced yet┊宣言だけ（まだ強制していない）」の節（次の同じ深さ以上の見出しまで）の行は、
約束ではないので数えない。
その1つずつに、PROMISES.md の表の行（Promise／Enforced at／Test）がちょうど1つあり、
強制の場所のファイルとテストが本当にあることを数える。
AC6（止めているコードを壊すとテストが落ちる）は、オーディンが写しで確かめるので、ここでは数えない。

- test_ACn_* （本物）：plugin の本物のファイルを数える
- test_ACn_checker_* （物差しの自己テスト）：わざと壊した見本を、同じ数え方が不合格にできるかを確かめる
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
HEADER = ("Promise", "Enforced at", "Test")
DECLARED = "Declared, not enforced yet┊宣言だけ（まだ強制していない）"
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
KINDS = ("hook", "runner", "tools")
NG_PREFIX = "- NG:"
NG_LINE = re.compile(r"^- NG:\s*(.*?)\s+— enforced: (hook|runner|tools) (\S+)$")
NG_TAIL = re.compile(r"— enforced: (hook|runner|tools) (\S+)$")
ENFORCED_CELL = re.compile(r"^(hook|runner|tools) (\S+)$")
TEST_REF = re.compile(r"([\w./-]+\.py)::((?:\w+::)?\w+)")
# 表の Test が指せるのは、CI が走らせるテストだけ：tests/test_*.py・tests/guard_selftest.py・tests/attack/test_*.py
# （tests/attack/limits_*.py は CI が拾わない限界の記録なので指せない）
TEST_FILE = re.compile(r"^tests/(test_[\w-]*\.py|guard_selftest\.py|attack/test_[\w-]*\.py)$")
TOOL_NAMES = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "Read", "Grep", "Glob", "WebFetch", "WebSearch")


# ---------- 読み方 ----------
def split_row(line):
    """`| a | b \\| c | d |` → ['a', 'b | c', 'd']（`\\|` は文字の |）。"""
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    cells = re.split(r"(?<!\\)\|", s[1:-1])
    return [c.strip().replace("\\|", "|") for c in cells]


def tables(text):
    """Markdown の表を全部読む。[(見出しの列, [行の列, ...]), ...]"""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        head = split_row(lines[i])
        sep = split_row(lines[i + 1]) if i + 1 < len(lines) else None
        if head and sep and all(re.fullmatch(r":?-{3,}:?", c) for c in sep) and len(sep) == len(head):
            rows, j = [], i + 2
            while j < len(lines) and split_row(lines[j]) is not None:
                rows.append(split_row(lines[j]))
                j += 1
            out.append((tuple(head), rows))
            i = j
        else:
            i += 1
    return out


def promise_table(text):
    """列が Promise／Enforced at／Test の表。ちょうど1つでなければ (None, 問題)。"""
    found = [rows for head, rows in tables(text) if head == HEADER]
    if len(found) != 1:
        return None, [f"列が {'／'.join(HEADER)} の表が {len(found)} 個（ちょうど1つのはず）"]
    return found[0], []


def unquote(cell):
    return cell.replace("`", "").strip()


def promise_lines(text):
    """`- NG:` で始まる行のうち、「宣言だけ」の節の外にあるもの。"""
    out, declared_level = [], None
    for ln in text.split("\n"):
        ln = ln.rstrip("\r")
        h = HEADING.match(ln)
        if h:
            level = len(h.group(1))
            if declared_level is not None and level <= declared_level:
                declared_level = None
            if h.group(2) == DECLARED:
                declared_level = level
            continue
        if declared_level is None and ln.startswith(NG_PREFIX):
            out.append(ln)
    return out


def ng_lines(root):
    """agents/*.md と skills/*/SKILL.md の約束の行（`- NG:`。「宣言だけ」の節は除く）。[(ファイル, 行)]"""
    root = Path(root)
    files = sorted((root / "agents").glob("*.md")) + sorted((root / "skills").glob("*/SKILL.md"))
    return [(f.relative_to(root).as_posix(), ln) for f in files for ln in promise_lines(f.read_text(encoding="utf-8"))]


def ng_key(line):
    m = NG_LINE.match(line)
    return (m.group(1), f"{m.group(2)} {m.group(3)}") if m else None


# 表の Test の名前は、unittest の読み込みで確かめる（ファイルの文字では探さない）。
# setattr で名前を組み立てて作るテスト（tests/attack/ の攻撃のテストなど）も、本当にあるテストとして数える。
# CI の discover と同じく tests/ を根にして（tests/attack/ はパッケージ）、別の python で読み込む
# （走っているテストの sys.modules と混ざらない）。読み込みで失敗したら、そのファイルの名前は1つも無い。
LOADER = r"""
import importlib, inspect, json, sys, unittest
root, name = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
out = {"error": None, "tests": [], "functions": []}
try:
    mod = importlib.import_module(name)
    suite = unittest.TestLoader().loadTestsFromModule(mod)
    def walk(x):
        for t in x:
            if isinstance(t, unittest.TestSuite):
                walk(t)
            elif type(t).__module__.startswith("unittest.") or "_FailedTest" in type(t).__name__:
                out["error"] = f"読み込めないテスト：{t.id()}"
            else:
                out["tests"].append(t.id())
    walk(suite)
    out["functions"] = [k for k, v in vars(mod).items() if inspect.isfunction(v) and v.__module__ == mod.__name__]
except BaseException as e:
    out["error"] = f"{type(e).__name__}: {str(e)[:200]}"
print(json.dumps(out))
"""
_LOADED = {}


def load_names(root, rel):
    """(名前の集合, 読み込みの失敗)。名前は `test_x` と `Class::test_x` の両方。
    tests/guard_selftest.py は unittest ではない台本なので、そのモジュールで定義された関数の名前で数える。"""
    root = Path(root).resolve()
    try:
        st = (root / rel).stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    key = (str(root), rel, stamp)   # 中身が変われば読み直す
    if key not in _LOADED:
        mod = rel[len("tests/"):-len(".py")].replace("/", ".")
        try:
            r = subprocess.run([sys.executable, "-c", LOADER, str(root / "tests"), mod], capture_output=True, text=True,
                               timeout=120, cwd=str(root / "tests"))
            out = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception as e:   # noqa: BLE001
            out = {"error": f"読み込みを確かめられない：{type(e).__name__}", "tests": [], "functions": []}
        names = set()
        for tid in out["tests"]:
            parts = tid.split(".")
            if len(parts) >= 2:
                names.add(parts[-1])
                names.add(f"{parts[-2]}::{parts[-1]}")
        if rel == "tests/guard_selftest.py":
            names |= set(out["functions"])
        _LOADED[key] = (names, out["error"])
    return _LOADED[key]


def frontmatter_tools(path):
    """frontmatter の tools を道具の名前の集合で返す。tools が無い・frontmatter が無いなら None（全部の道具を持つ）。"""
    lines = Path(path).read_text(encoding="utf-8").split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    val, items = None, []
    for i, ln in enumerate(lines[1:end], 1):
        m = re.match(r"^tools\s*:\s*(.*)$", ln)
        if m:
            val = m.group(1).strip()
            for nxt in lines[i + 1:end]:
                mm = re.match(r"^\s+-\s*(.+)$", nxt)
                if not mm:
                    break
                items.append(mm.group(1).strip())
    if val is None:
        return None
    parts = items or re.split(r",(?![^()]*\))", val.strip("[]"))
    return {re.split(r"[\s(]", p.strip().strip("'\""), maxsplit=1)[0] for p in parts if p.strip().strip("'\"")}


# ---------- 数え方（本物にも見本にも同じものを使う） ----------
def problems_ac1(root):
    root = Path(root)
    fp = root / "PROMISES.md"
    if not fp.is_file():
        return ["PROMISES.md が無い"]
    rows, out = promise_table(fp.read_text(encoding="utf-8"))
    if rows is None:
        return out
    if not rows:
        out.append("表に行が無い")
    for r in rows:
        if len(r) != 3:
            out.append(f"列の数が3でない：{r}")
            continue
        promise, enf, test = r
        if not promise:
            out.append(f"Promise が空：{r}")
        m = ENFORCED_CELL.match(unquote(enf))
        if not m:
            out.append(f"Enforced at が <hook|runner|tools> <file> でない：{enf}")
        elif not (root / m.group(2)).is_file():
            out.append(f"Enforced at のファイルが無い：{m.group(2)}")
        cell = unquote(test)
        refs = TEST_REF.findall(cell)
        rest = TEST_REF.sub("", cell)
        if not refs:
            out.append(f"Test に <file>::<テストの名前> が無い：{test}")
        elif re.sub(r"(<br\s*/?>|[,、\s])", "", rest):
            out.append(f"Test に <file>::<テストの名前> 以外が入っている：{test}")
        for f, name in refs:
            if not TEST_FILE.match(f):
                out.append(f"Test のファイルが tests/test_*.py・tests/guard_selftest.py・tests/attack/test_*.py のどれでもない：{f}")
            elif not (root / f).is_file():
                out.append(f"Test のファイルが無い：{f}")
            else:
                names, err = load_names(root, f)
                if err:
                    out.append(f"Test のファイル {f} を unittest で読み込めない：{err}")
                elif name not in names:
                    out.append(f"Test のテストが {f} に無い（unittest の読み込みで見つからない）：{name}")
    return out


def problems_ac2(root):
    root = Path(root)
    fp = root / "PROMISES.md"
    if not fp.is_file():
        return ["PROMISES.md が無い"]
    rows, out = promise_table(fp.read_text(encoding="utf-8"))
    if rows is None:
        return out
    row_keys = [(r[0], unquote(r[1])) for r in rows if len(r) == 3]
    ng = ng_lines(root)
    keys = set()
    for f, ln in ng:
        k = ng_key(ln)
        if k is None:
            out.append(f"{f}：— enforced: の形でない NG の行：{ln}")
            continue
        keys.add(k)
        c = row_keys.count(k)
        if c != 1:
            out.append(f"{f}：表に同じ約束・同じ強制の場所の行が {c} 個（ちょうど1つのはず）：{ln}")
    for k in row_keys:
        if k not in keys:
            out.append(f"NG の行が無い表の行：{k[0]} — {k[1]}")
    return out


def problems_ac3(root):
    root = Path(root)
    skills = sorted((root / "skills").glob("*/SKILL.md"))
    if not skills:
        return ["skills/*/SKILL.md が無い"]
    out = []
    for s in skills:
        rel = s.relative_to(root).as_posix()
        ng = promise_lines(s.read_text(encoding="utf-8"))
        if not ng:
            out.append(f"{rel}：- NG: の行が無い")
        for ln in ng:
            m = NG_TAIL.search(ln)
            if not m:
                out.append(f"{rel}：末尾に — enforced: <hook|runner|tools> <file> が無い：{ln}")
            elif not (root / m.group(2)).is_file():
                out.append(f"{rel}：強制している場所のファイルが無い：{m.group(2)}")
    return out


def tools_promises(root):
    """強制が tools の約束。表の行と、NG の行の両方から集める。[(約束の文, ファイル)]"""
    root = Path(root)
    out = []
    fp = root / "PROMISES.md"
    if fp.is_file():
        rows, _ = promise_table(fp.read_text(encoding="utf-8"))
        for r in rows or []:
            m = ENFORCED_CELL.match(unquote(r[1])) if len(r) == 3 else None
            if m and m.group(1) == "tools":
                out.append((r[0], m.group(2)))
    for f, ln in ng_lines(root):
        k = ng_key(ln)
        if k and k[1].startswith("tools "):
            out.append((k[0], k[1].split(" ", 1)[1]))
    return out


def problems_ac4(root):
    root = Path(root)
    out = []
    for promise, f in tools_promises(root):
        if not re.fullmatch(r"agents/[\w-]+\.md", f) or not (root / f).is_file():
            out.append(f"tools の約束が人格のファイル（agents/*.md）を挙げていない：{f}（{promise}）")
            continue
        named = [t for t in TOOL_NAMES if re.search(rf"(?<![A-Za-z]){t}(?![A-Za-z])", promise)]
        if not named:
            out.append(f"tools の約束の文に、止めている道具の名前が無い：{promise}")
            continue
        have = frontmatter_tools(root / f)
        if have is None:
            out.append(f"{f} の frontmatter に tools が無い（全部の道具を持つ）：{promise}")
            continue
        bad = [t for t in named if t in have]
        if bad:
            out.append(f"{f} の tools に、持たないと約束した道具がある：{bad}（{promise}）")
    return out


def all_gaps(root):
    return problems_ac1(root) + problems_ac2(root) + problems_ac3(root) + problems_ac4(root)


# ---------- 本物 ----------
class Real(unittest.TestCase):
    def test_AC1_promises_table_shape_files_and_tests_exist(self):
        self.assertEqual(problems_ac1(PLUGIN), [])

    def test_AC2_every_NG_line_has_exactly_one_row_and_no_orphan_rows(self):
        self.assertEqual(problems_ac2(PLUGIN), [])

    def test_AC3_every_skill_has_NG_lines_with_enforced_place(self):
        self.assertEqual(problems_ac3(PLUGIN), [])

    def test_AC4_tools_promises_really_lack_the_tool(self):
        self.assertEqual(problems_ac4(PLUGIN), [])

    def test_AC5_gaps_are_counted_shown_and_zero(self):
        gaps = all_gaps(PLUGIN)
        msg = f"約束の対応表：空き {len(gaps)} 件" + "".join(f"\n  - {g}" for g in gaps)
        print(msg, file=sys.stderr)
        self.assertEqual(len(gaps), 0, msg)


# ---------- 物差しの自己テスト（見本） ----------
SKILL = "---\nname: s\ndescription: d\n---\n# s\n\n## Must not┊ダメ\n- NG: main に push する — enforced: hook hooks/guard.py\n"
PAM = ("---\nname: pam\ndescription: d\ntools: Read, Grep\n---\n## May / Must not┊やってよい／ダメ\n"
       "- NG: ファイルを書く（Write・Edit を持たない） — enforced: tools agents/pam-order.md\n"
       "- NG: 順番を決める — enforced: runner scripts/runner.py\n")
TESTS = ("import unittest\n\nclass A(unittest.TestCase):\n    def test_AC1_x(self):\n        pass\n\n"
         "class B(unittest.TestCase):\n    def test_free(self):\n        pass\n")
GOOD_TABLE = (
    "# Promises┊約束\n\n"
    "| Promise | Enforced at | Test |\n|---|---|---|\n"
    "| ファイルを書く（Write・Edit を持たない） | tools agents/pam-order.md | tests/test_x.py::test_AC1_x |\n"
    "| 順番を決める | `runner scripts/runner.py` | `tests/test_x.py::A::test_AC1_x`, tests/test_x.py::test_free |\n"
    "| main に push する | hook hooks/guard.py | tests/test_x.py::test_AC1_x<br>tests/guard_selftest.py::ac4b |\n"
)


class Checker(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        files = {"agents/pam-order.md": PAM, "skills/a/SKILL.md": SKILL, "hooks/guard.py": "", "scripts/runner.py": "",
                 "tests/test_x.py": TESTS, "tests/guard_selftest.py": "def ac4b():\n    return 0\n",
                 "PROMISES.md": GOOD_TABLE}
        for rel, text in files.items():
            self.put(rel, text)

    def put(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def edit(self, rel, old, new):
        p = self.root / rel
        s = p.read_text(encoding="utf-8")
        self.assertIn(old, s)
        p.write_text(s.replace(old, new, 1), encoding="utf-8")

    def test_AC5_checker_good_sample_has_zero_gaps(self):
        self.assertEqual(all_gaps(self.root), [])

    # AC1
    def test_AC1_checker_no_file(self):
        (self.root / "PROMISES.md").unlink()
        self.assertNotEqual(problems_ac1(self.root), [])

    def test_AC1_checker_wrong_or_missing_header(self):
        for head in ("| Promise | Enforced | Test |", "| Promise | Test | Enforced at |", "| 約束 | 強制 | テスト |",
                     "| Promise | Enforced at |"):
            with self.subTest(head=head):
                self.setUp()
                self.edit("PROMISES.md", "| Promise | Enforced at | Test |", head)
                self.assertNotEqual(problems_ac1(self.root), [])

    def test_AC1_checker_two_tables(self):
        self.put("PROMISES.md", GOOD_TABLE + "\n" + GOOD_TABLE.split("\n\n", 1)[1])
        self.assertNotEqual(problems_ac1(self.root), [])

    def test_AC1_checker_bad_enforced_at(self):
        for bad in ("hooks/guard.py", "human hooks/guard.py", "hook hooks/missing.py", "hook", "hook hooks/guard.py 他"):
            with self.subTest(bad=bad):
                self.setUp()
                self.edit("PROMISES.md", "| hook hooks/guard.py |", f"| {bad} |")
                self.assertNotEqual(problems_ac1(self.root), [])

    def test_AC1_checker_bad_test_cell(self):
        for bad in ("", "test_AC1_x", "tests/test_x.py", "tests/test_x.py::test_missing", "tests/test_y.py::test_AC1_x",
                    "src/test_x.py::test_AC1_x", "tests/test_x.py::test_AC1_x と手で見る", "tests/test_x.py::B::test_AC1_x",
                    "tests/helpers.py::test_AC1_x", "tests/attack/limits_x.py::test_AC1_x", "tests/attack/_fakes.py::test_AC1_x",
                    "tests/attack/deep/test_x.py::test_AC1_x", "tests/attack/test_x.py::test_missing", "attack/test_x.py::test_AC1_x",
                    "tests/attacks/test_x.py::test_AC1_x"):
            with self.subTest(bad=bad):
                self.setUp()
                for helper in ("tests/helpers.py", "tests/attack/limits_x.py", "tests/attack/_fakes.py", "tests/attack/deep/test_x.py",
                               "tests/attack/test_x.py", "attack/test_x.py", "tests/attacks/test_x.py"):
                    if bad.startswith(helper):
                        self.put(helper, TESTS)
                self.edit("PROMISES.md", "| tests/test_x.py::test_AC1_x |", f"| {bad} |")
                self.assertNotEqual(problems_ac1(self.root), [])

    def test_AC1_checker_accepts_attack_tests(self):
        """tests/attack/test_*.py の中のテストも指せる（CI が走らせる攻撃のテスト）。"""
        self.put("tests/attack/__init__.py", "")
        self.put("tests/attack/test_ac1_x.py", TESTS)
        for cell in ("tests/attack/test_ac1_x.py::test_AC1_x", "tests/attack/test_ac1_x.py::A::test_AC1_x",
                     "`tests/attack/test_ac1_x.py::test_free`, tests/test_x.py::test_AC1_x"):
            with self.subTest(cell=cell):
                self.put("PROMISES.md", GOOD_TABLE.replace("| tests/test_x.py::test_AC1_x |", f"| {cell} |", 1))
                self.assertEqual(problems_ac1(self.root), [])

    def test_AC1_checker_accepts_tests_built_with_setattr_and_relative_import(self):
        """名前を組み立てて setattr で作るテスト・相対の import を使う攻撃のテストも、unittest が読めば指せる。"""
        self.put("tests/attack/__init__.py", "")
        self.put("tests/attack/_helper.py", "CASES = ['a', 'b']\n")
        self.put("tests/attack/test_built.py",
                 "import unittest\nfrom . import _helper\n\nclass Built(unittest.TestCase):\n    pass\n\n"
                 "for _c in _helper.CASES:\n    setattr(Built, f'test_case_{_c}', lambda self: None)\n")
        for cell in ("tests/attack/test_built.py::test_case_a", "tests/attack/test_built.py::Built::test_case_b"):
            with self.subTest(cell=cell):
                self.put("PROMISES.md", GOOD_TABLE.replace("| tests/test_x.py::test_AC1_x |", f"| {cell} |", 1))
                self.assertEqual(problems_ac1(self.root), [])
        self.put("PROMISES.md", GOOD_TABLE.replace("| tests/test_x.py::test_AC1_x |", "| tests/attack/test_built.py::test_case_c |", 1))
        self.assertNotEqual(problems_ac1(self.root), [], "組み立てられていない名前を通した")

    def test_AC1_checker_rejects_names_unittest_does_not_run(self):
        """ファイルの中に文字はあっても、unittest がテストとして走らせない名前は指せない。"""
        self.put("tests/test_y.py", "import unittest\n\ndef test_free_function():\n    pass\n\n"
                                    "class A(unittest.TestCase):\n    def helper(self):\n        pass\n\n"
                                    "    def test_real(self):\n        pass\n\n"
                                    "class NotATest:\n    def test_in_plain_class(self):\n        pass\n")
        for name in ("test_free_function", "A::helper", "helper", "NotATest::test_in_plain_class", "test_in_plain_class"):
            with self.subTest(name=name):
                self.put("PROMISES.md", GOOD_TABLE.replace("| tests/test_x.py::test_AC1_x |", f"| tests/test_y.py::{name} |", 1))
                self.assertNotEqual(problems_ac1(self.root), [], f"unittest が走らせない {name} を通した")
        self.put("PROMISES.md", GOOD_TABLE.replace("| tests/test_x.py::test_AC1_x |", "| tests/test_y.py::A::test_real |", 1))
        self.assertEqual(problems_ac1(self.root), [])

    def test_AC1_checker_rejects_files_that_do_not_load(self):
        for name, text in (("import error", "import unittest\nimport no_such_module_xyz\n\nclass A(unittest.TestCase):\n"
                                            "    def test_AC1_x(self):\n        pass\n"),
                           ("syntax error", "import unittest\nclass A(unittest.TestCase):\n    def test_AC1_x(self):\n"
                                            "        pass\n    def (\n"),
                           ("error at import", "import unittest\nraise RuntimeError('boom')\n\nclass A(unittest.TestCase):\n"
                                               "    def test_AC1_x(self):\n        pass\n")):
            with self.subTest(case=name):
                self.setUp()
                self.put("tests/test_x.py", text)
                probs = problems_ac1(self.root)
                self.assertTrue(any("読み込めない" in p for p in probs), probs)

    # AC2
    def test_AC2_checker_NG_line_without_row(self):
        self.edit("skills/a/SKILL.md", "- NG: main に push する", "- NG: 消す — enforced: hook hooks/guard.py\n- NG: main に push する")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_row_without_NG_line(self):
        self.edit("PROMISES.md", "| main に push する |",
                  "| 誰も約束していない | hook hooks/guard.py | tests/test_x.py::test_free |\n| main に push する |")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_duplicate_row(self):
        self.put("PROMISES.md", GOOD_TABLE + "| 順番を決める | runner scripts/runner.py | tests/test_x.py::test_free |\n")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_same_text_other_place(self):
        self.edit("PROMISES.md", "| 順番を決める | `runner scripts/runner.py` |", "| 順番を決める | hook hooks/guard.py |")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_text_must_match_exactly(self):
        for bad in ("順番を決める。", "順番を決める（ランナー）", "順番を きめる"):
            with self.subTest(bad=bad):
                self.setUp()
                self.edit("PROMISES.md", "| 順番を決める |", f"| {bad} |")
                self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_NG_in_agents_counted(self):
        self.edit("agents/pam-order.md", "- NG: 順番を決める", "- NG: ラベルを変える — enforced: runner scripts/runner.py\n- NG: 順番を決める")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_pipe_in_promise_is_read(self):
        self.edit("skills/a/SKILL.md", "- NG: main に push する", "- NG: `a|b` を使う — enforced: hook hooks/guard.py\n- NG: main に push する")
        self.edit("PROMISES.md", "| main に push する |",
                  "| `a\\|b` を使う | hook hooks/guard.py | tests/test_x.py::test_free |\n| main に push する |")
        self.assertEqual(problems_ac2(self.root), [])

    # AC3
    def test_AC3_checker_skill_without_NG(self):
        self.put("skills/b/SKILL.md", "---\nname: b\ndescription: d\n---\n# b\n")
        self.assertNotEqual(problems_ac3(self.root), [])

    def test_AC3_checker_NG_without_tail_or_missing_file(self):
        for bad in ("- NG: 消す", "- NG: 消す — enforced: human hooks/guard.py", "- NG: 消す — enforced: hook hooks/x.py",
                    "- NG: 消す - enforced: hook hooks/guard.py", "- NG: 消す — enforced: hook hooks/guard.py。"):
            with self.subTest(bad=bad):
                self.setUp()
                self.edit("skills/a/SKILL.md", "- NG: main に push する — enforced: hook hooks/guard.py", bad)
                self.assertNotEqual(problems_ac3(self.root), [])

    # AC4
    def test_AC4_checker_tool_actually_present(self):
        self.edit("agents/pam-order.md", "tools: Read, Grep", "tools: Read, Grep, Write")
        self.assertNotEqual(problems_ac4(self.root), [])

    def test_AC4_checker_tools_missing_means_all_tools(self):
        self.edit("agents/pam-order.md", "tools: Read, Grep\n", "")
        self.assertNotEqual(problems_ac4(self.root), [])

    def test_AC4_checker_tools_points_to_non_persona_file(self):
        self.edit("agents/pam-order.md", "— enforced: tools agents/pam-order.md", "— enforced: tools scripts/runner.py")
        self.edit("PROMISES.md", "| tools agents/pam-order.md |", "| tools scripts/runner.py |")
        self.assertNotEqual(problems_ac4(self.root), [])

    def test_AC4_checker_tools_promise_names_no_tool(self):
        self.edit("agents/pam-order.md", "ファイルを書く（Write・Edit を持たない）", "ファイルを書く")
        self.edit("PROMISES.md", "ファイルを書く（Write・Edit を持たない）", "ファイルを書く")
        self.assertNotEqual(problems_ac4(self.root), [])

    def test_AC4_checker_list_and_bash_pattern_forms(self):
        self.edit("agents/pam-order.md", "tools: Read, Grep", "tools:\n  - Read\n  - Edit")
        self.assertNotEqual(problems_ac4(self.root), [])
        self.setUp()
        self.edit("agents/pam-order.md", "ファイルを書く（Write・Edit を持たない）", "命令を走らせる（Bash を持たない）")
        self.edit("PROMISES.md", "ファイルを書く（Write・Edit を持たない）", "命令を走らせる（Bash を持たない）")
        self.assertEqual(problems_ac4(self.root), [])
        self.edit("agents/pam-order.md", "tools: Read, Grep", "tools: Read, Bash(ls *)")
        self.assertNotEqual(problems_ac4(self.root), [])

    # 「宣言だけ」の節
    DECL = "\n## Declared, not enforced yet┊宣言だけ（まだ強制していない）\n- NG: 本当は止めていない — enforced: hook hooks/guard.py\n- NG: 末尾の無い行\n"

    def test_AC2_checker_declared_section_is_not_a_promise(self):
        self.edit("agents/pam-order.md", "- NG: 順番を決める — enforced: runner scripts/runner.py\n",
                  "- NG: 順番を決める — enforced: runner scripts/runner.py\n" + self.DECL)
        self.edit("skills/a/SKILL.md", "— enforced: hook hooks/guard.py\n", "— enforced: hook hooks/guard.py\n" + self.DECL.replace("##", "###"))
        self.assertEqual(all_gaps(self.root), [])

    def test_AC2_checker_row_for_declared_line_is_orphan(self):
        self.edit("agents/pam-order.md", "- NG: 順番を決める — enforced: runner scripts/runner.py\n",
                  "- NG: 順番を決める — enforced: runner scripts/runner.py\n" + self.DECL)
        self.edit("PROMISES.md", "| main に push する |",
                  "| 本当は止めていない | hook hooks/guard.py | tests/test_x.py::test_free |\n| main に push する |")
        self.assertNotEqual(problems_ac2(self.root), [])

    def test_AC2_checker_declared_section_ends_at_next_heading(self):
        for nxt in ("## Receives┊受け取る", "# Top"):
            with self.subTest(next=nxt):
                self.setUp()
                self.edit("agents/pam-order.md", "- NG: 順番を決める — enforced: runner scripts/runner.py\n",
                          "- NG: 順番を決める — enforced: runner scripts/runner.py\n" + self.DECL + nxt +
                          "\n- NG: 節の外の約束 — enforced: runner scripts/runner.py\n")
                self.assertNotEqual(problems_ac2(self.root), [], "宣言だけの節の後ろの NG の行を数えていない")

    def test_AC2_checker_declared_section_continues_through_deeper_heading(self):
        self.edit("agents/pam-order.md", "- NG: 順番を決める — enforced: runner scripts/runner.py\n",
                  "- NG: 順番を決める — enforced: runner scripts/runner.py\n" + self.DECL + "### 小見出し\n- NG: まだ宣言だけ\n")
        self.assertEqual(all_gaps(self.root), [])

    def test_AC2_checker_near_miss_declared_heading_still_counts(self):
        for head in ("## Declared, not enforced yet", "## 宣言だけ（まだ強制していない）", "## Declared, not enforced yet ┊ 宣言だけ（まだ強制していない）",
                     "Declared, not enforced yet┊宣言だけ（まだ強制していない）"):
            with self.subTest(head=head):
                self.setUp()
                self.edit("skills/a/SKILL.md", "— enforced: hook hooks/guard.py\n",
                          "— enforced: hook hooks/guard.py\n" + self.DECL.replace("## Declared, not enforced yet┊宣言だけ（まだ強制していない）", head))
                self.assertNotEqual(all_gaps(self.root), [])

    def test_AC3_checker_skill_with_only_declared_lines_has_no_promise(self):
        self.put("skills/a/SKILL.md", "---\nname: s\ndescription: d\n---\n# s\n" + self.DECL)
        self.assertNotEqual(problems_ac3(self.root), [])

    # AC5
    def test_AC5_checker_counts_every_gap(self):
        self.edit("PROMISES.md", "| tests/test_x.py::test_AC1_x |", "| tests/test_x.py::nope |")
        self.put("skills/b/SKILL.md", "---\nname: b\ndescription: d\n---\n# b\n")
        self.assertGreaterEqual(len(all_gaps(self.root)), 2)


if __name__ == "__main__":
    unittest.main()
