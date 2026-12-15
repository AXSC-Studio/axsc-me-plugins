"""Issue #107：skill の名前を短く：run・setup・issue・report（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/axsc-me-bml-loop/tests -p "test_*.py" -v

場所はこのファイルから数える（tests → plugin → plugins → リポジトリ）。

古い名前（loop- で始まる4つ）は、受け入れ基準2で数えるので、このファイルの中でも組み立てて書く。
このファイル自身は、受け入れ基準2の数える側から外す（古い名前を指すのが仕事なので）。

README の「名前を変えた」の注記の決まり（受け入れ基準2）：
- plugins/axsc-me-bml-loop/README.md を、行がちょうど「## 日本語」の所で英語の半分と日本語の半分に分ける。
- 古い名前のどれかを含む行は、英語の半分にちょうど1行、日本語の半分にちょうど1行（README 全体で2行だけ）。
- その行は、古い4つの名前をすべて含み、名前を変えたことを言う（英語：renam、日本語：名前を変え）。
- 英語の半分の行には日本語の文字（ひらがな・カタカナ・漢字・全角の記号）を1つも入れない。日本語の半分の行には日本語の文字がある。
- リポジトリのほかのファイル（ルートの README.md も含む）には、古い名前は1つも無い。
"""
import ast
import re
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
REPO = PLUGIN.parent.parent
SKILLS = PLUGIN / "skills"
README = PLUGIN / "README.md"
PROMISES = PLUGIN / "PROMISES.md"

NEW = ["run", "setup", "issue", "report"]
EXTRA = ["chat-role-guard"]   # spec 001：チャットの役割の柵のチュートリアル（名前の変更とは関係ない skill）
OLD = ["loop" + "-" + n for n in NEW]
THIS = Path(__file__).resolve().relative_to(REPO).as_posix()
JA_HEADING = "## 日本語"
JAPANESE = re.compile(r"[　-〿぀-ゟ゠-ヿ㐀-䶿一-鿿＀-￯]")


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


def tracked():
    r = git("ls-files", "-z")
    if r.returncode != 0:
        raise unittest.SkipTest(f"git ls-files が使えない：{r.stderr.strip()}")
    return [p for p in r.stdout.split("\0") if p]


def frontmatter_name(path):
    lines = path.read_text(encoding="utf-8-sig").split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None
    for ln in lines[1:]:
        if ln.rstrip("\r") == "---":
            return None
        m = re.match(r"name:\s*(.+?)\s*$", ln)
        if m:
            return m.group(1).strip("\"'")
    return None


def has_old(text):
    return any(o in text for o in OLD)


def readme_halves():
    lines = README.read_text(encoding="utf-8").splitlines()
    idx = [i for i, ln in enumerate(lines) if ln.rstrip() == JA_HEADING]
    if len(idx) != 1:
        raise AssertionError(f"README に「{JA_HEADING}」の行がちょうど1つでない：{len(idx)} 個")
    return lines[:idx[0]], lines[idx[0]:]


def split_row(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s[1:-1])]


def table(text, header):
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        if split_row(lines[i]) == list(header):
            rows, j = [], i + 2
            while j < len(lines) and split_row(lines[j]) is not None:
                rows.append(split_row(lines[j]))
                j += 1
            return rows
    raise AssertionError(f"PROMISES.md に列が {header} の表が無い")


class AC1SkillFolders(unittest.TestCase):
    def test_AC1_skills_holds_exactly_run_setup_issue_report(self):
        self.assertTrue(SKILLS.is_dir(), f"{SKILLS.relative_to(REPO)} が無い")
        self.assertEqual(sorted(p.name for p in SKILLS.iterdir()), sorted(NEW + EXTRA))
        self.assertTrue(all((SKILLS / n).is_dir() for n in NEW), "run・setup・issue・report がフォルダでない")

    def test_AC1_tracked_skill_files_live_only_in_the_four_new_folders(self):
        prefix = SKILLS.relative_to(REPO).as_posix() + "/"
        folders = sorted({p[len(prefix):].split("/", 1)[0] for p in tracked() if p.startswith(prefix)})
        self.assertEqual(folders, sorted(NEW + EXTRA), "git が持つ skills/ の下のフォルダが、4つの新しい名前と chat-role-guard だけでない")

    def test_AC1_each_skill_md_frontmatter_name_equals_folder_name(self):
        for n in NEW:
            with self.subTest(skill=n):
                path = SKILLS / n / "SKILL.md"
                self.assertTrue(path.is_file(), f"skills/{n}/SKILL.md が無い")
                self.assertEqual(frontmatter_name(path), n)

    def test_AC1_old_folders_do_not_exist(self):
        for o in OLD:
            with self.subTest(folder=o):
                self.assertFalse((SKILLS / o).exists(), f"古い skills/{o}/ が残っている")
                self.assertEqual([p for p in tracked() if f"/skills/{o}/" in p], [], f"skills/{o}/ の下のファイルが git に残っている")

    def test_AC1_skill_files_are_moved_with_history(self):
        if git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
            self.skipTest("履歴の浅い checkout（CI）では、移したときの履歴を確かめられない")
        for n, o in zip(NEW, OLD):
            with self.subTest(skill=n):
                path = (SKILLS / n / "SKILL.md").relative_to(REPO).as_posix()
                names = git("log", "--follow", "--name-only", "--format=", "--", path).stdout.split()
                # plugin のフォルダ名はあとで変わるので、skills/ より後ろだけを比べる
                self.assertTrue(any(p.endswith(f"/skills/{o}/SKILL.md") for p in names),
                                f"{path} の履歴が古い skills/{o}/SKILL.md までたどれない（git mv で移していない）")


class AC2NoOldNames(unittest.TestCase):
    def counts(self):
        out = {}
        for rel in tracked():
            if rel == THIS:
                continue
            p = REPO / rel
            if not p.is_file() or p.is_symlink():
                continue
            data = p.read_bytes()
            n = sum(data.count(o.encode()) for o in OLD)
            if n:
                out[rel] = n
        return out

    def test_AC2_no_tracked_file_has_old_names_except_the_plugin_readme(self):
        readme = README.relative_to(REPO).as_posix()
        extra = {k: v for k, v in self.counts().items() if k != readme}
        self.assertEqual(extra, {}, f"古い skill の名前が残っている（ファイル：回数）：{extra}")

    def test_AC2_no_tracked_path_has_old_names(self):
        self.assertEqual([p for p in tracked() if p != THIS and has_old(p)], [])

    def test_AC2_readme_english_half_has_exactly_one_old_name_line(self):
        en, _ = readme_halves()
        hits = [ln for ln in en if has_old(ln)]
        self.assertEqual(len(hits), 1, f"英語の半分で古い名前を含む行が1つでない：{hits}")

    def test_AC2_readme_japanese_half_has_exactly_one_old_name_line(self):
        _, ja = readme_halves()
        hits = [ln for ln in ja if has_old(ln)]
        self.assertEqual(len(hits), 1, f"日本語の半分で古い名前を含む行が1つでない：{hits}")

    def test_AC2_english_note_names_all_four_old_names_says_renamed_and_has_no_japanese(self):
        en, _ = readme_halves()
        hits = [ln for ln in en if has_old(ln)]
        self.assertEqual(len(hits), 1, hits)
        line = hits[0]
        for o in OLD:
            self.assertIn(o, line, f"英語の注記に {o} が無い：{line}")
        self.assertRegex(line, r"(?i)renam", f"英語の注記が名前を変えたことを言っていない：{line}")
        self.assertEqual(JAPANESE.findall(line), [], f"英語の注記に日本語の文字がある：{line}")

    def test_AC2_japanese_note_names_all_four_old_names_says_renamed_in_japanese(self):
        _, ja = readme_halves()
        hits = [ln for ln in ja if has_old(ln)]
        self.assertEqual(len(hits), 1, hits)
        line = hits[0]
        for o in OLD:
            self.assertIn(o, line, f"日本語の注記に {o} が無い：{line}")
        self.assertIn("名前を変え", line, f"日本語の注記が名前を変えたことを言っていない：{line}")
        self.assertTrue(JAPANESE.search(line), f"日本語の注記に日本語の文字が無い：{line}")

    def test_AC2_readme_skill_lists_use_the_new_names(self):
        en, ja = readme_halves()
        for half, lines in (("英語", en), ("日本語", ja)):
            for n in NEW:
                with self.subTest(half=half, skill=n):
                    self.assertTrue(any(re.match(r"^- `(/axsc-me-bml-loop:)?" + n + r"`", ln) for ln in lines),
                                    f"{half}の半分の skill の一覧に `{n}` の行が無い")


class AC3Promises(unittest.TestCase):
    def source_rows(self):
        return table(PROMISES.read_text(encoding="utf-8"), ("Row", "Source file"))

    def skill_sources(self):
        out = []
        for row in self.source_rows():
            for cell in row[1].split(","):
                path = cell.replace("`", "").strip()
                if path.startswith("skills/"):
                    out.append((row[0], path))
        return out

    def test_AC3_every_skill_source_points_at_an_existing_new_path(self):
        allowed = {f"skills/{n}/SKILL.md" for n in NEW + EXTRA}
        srcs = self.skill_sources()
        self.assertTrue(srcs, "PROMISES.md に skill のファイルを指す行が無い")
        bad = [(r, p) for r, p in srcs if p not in allowed or not (PLUGIN / p).is_file()]
        self.assertEqual(bad, [], f"新しい場所を指していない、または無いファイルを指す行：{bad}")

    def test_AC3_skill_rows_keep_their_counts_per_skill(self):
        got = Counter(p for _, p in self.skill_sources())
        want = {"skills/issue/SKILL.md": 5, "skills/report/SKILL.md": 1,
                "skills/run/SKILL.md": 5, "skills/setup/SKILL.md": 2,
                "skills/chat-role-guard/SKILL.md": 2}
        self.assertEqual(dict(got), want)

    def test_AC3_each_skill_row_points_at_the_file_that_holds_its_promise(self):
        main = table(PROMISES.read_text(encoding="utf-8"), ("Promise", "Enforced at", "Test"))
        for row_no, path in self.skill_sources():
            with self.subTest(row=row_no, file=path):
                promise = main[int(row_no) - 1][0]
                f = PLUGIN / path
                self.assertTrue(f.is_file(), f"{path} が無い")
                self.assertIn(f"- NG: {promise}", f.read_text(encoding="utf-8"),
                              f"行 {row_no} の約束が {path} に無い")

    def test_AC3_test_promises_passes(self):
        r = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_promises"],
                           cwd=str(HERE), capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])


class AC4TestNames(unittest.TestCase):
    def test_AC4_every_test_in_this_file_starts_with_its_ac_number(self):
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        names = [f.name for c in ast.walk(tree) if isinstance(c, ast.ClassDef)
                 for f in c.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test")]
        self.assertTrue(names)
        self.assertEqual([n for n in names if not re.match(r"test_AC[1-4]_", n)], [])


if __name__ == "__main__":
    unittest.main()
