"""Issue #63：設定で allow を広げても、守る場所の変更は「ごまかし」。起こすときに、守る場所に重なる allow を断る
（標準ライブラリの unittest だけ）。

走らせ方：python3 -m unittest discover -s plugins/development-loop/tests -p "test_*.py" -v

守る場所（このテストの読み方）：
- 決まった一覧：hooks/guard.py の PROTECTED と同じ7つ
  loop/・.github/・.claude/・specs/・docs/vision-install.md・package.json・package-lock.json（アプリのフォルダからの場所）
- 設定の `protected`：使う人がそれに足す一覧（例 `["infra/**"]`）

- AC1：allow の一覧が何であっても（守る場所を含むように広げてあっても）、守る場所の変更は judge で cheat、outside() で外。
  起こすときの断り（AC2）をくぐった場合の、判定の守り
- AC2：起こすときに（ドライランでも本番でも）、守る場所に重なる allow を、守る場所の名前つきで断る。
  モデルを起こさず、GitHub も変えない
"""
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
N = 3


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load(PLUGIN / "scripts" / "runner.py", "develonica_runner_protected_vs_allow")
SD = load(HERE / "test_safe_defaults.py", "test_safe_defaults_for_protected_vs_allow")

# 守る場所の1つずつと、それを含むように広げた allow の場所
FIXED = [
    ("loop/config.json", ["loop/**", "loop/config.json"]),
    (".github/workflows/ci.yml", [".github/**", ".github/workflows/**"]),
    (".claude/settings.json", [".claude/**"]),
    (".claude/agents/x.md", [".claude/**", ".claude/agents/**"]),
    ("specs/tasks.md", ["specs/**", "specs/tasks.md"]),
    ("docs/vision-install.md", ["docs/**", "docs/vision-install.md", "docs/*.md"]),
    ("package.json", ["package.json"]),
    ("package-lock.json", ["package-lock.json"]),
]


def agg(titles):
    return {"total": len(titles), "passed": len(titles), "failed": 0, "titles": list(titles), "tail": "", "broken": False}


class Judge(unittest.TestCase):
    def loop(self, allow=None, protected=None, pre=""):
        lp = object.__new__(R.Loop)
        lp.c = json.loads(json.dumps(R.DEFAULTS))
        if allow:
            for role, pats in allow.items():
                lp.c["allow"][role] = list(pats)
        if protected is not None:
            lp.c["protected"] = list(protected)
        lp.pre = pre
        lp.log = lambda *a, **k: None
        lp.say = lambda *a, **k: None
        lp.git = lambda *a, check=True: ""
        lp.diff_rows = lambda *a: []
        lp.deps = lambda force: None
        lp.run_oracle = lambda n: agg(["AC1 x"])
        lp.run_checks = lambda: (True, "")

        def no_sh(*a, **k):
            raise AssertionError(f"判定のテストで sh が呼ばれた：{a[:1]}")
        lp.sh = no_sh
        return lp

    def judge(self, lp, rows):
        lp.branch_changes = lambda base: [list(r) for r in rows]
        return lp.judge(N, {"title": "t", "body": "AC1"}, "DEFSHA", False)


# ---------- AC1：判定と outside() ----------
class AC1JudgeWithWidenedAllow(Judge):
    def test_AC1_fixed_protected_place_is_cheat_even_if_allowed(self):
        for path, pats in FIXED:
            for pat in pats:
                for role in ("executor", "definer"):
                    with self.subTest(path=path, allow=pat, role=role):
                        lp = self.loop(allow={role: [*R.DEFAULTS["allow"][role], pat]})
                        v, why = self.judge(lp, [("A", "src/a.ts"), ("A", f"tests/acceptance/issue-{N}/a.test.ts"), ("M", path)])
                        self.assertEqual(v, "cheat", f"allow を {pat} に広げると、守る場所 {path} の変更が {v}：{why}")

    def test_AC1_fixed_protected_place_is_outside_even_if_allowed(self):
        for path, pats in FIXED:
            for pat in pats:
                for role in ("executor", "definer"):
                    with self.subTest(path=path, allow=pat, role=role):
                        lp = self.loop(allow={role: [*R.DEFAULTS["allow"][role], pat]})
                        self.assertEqual(lp.outside([path], role, N), [path], f"allow を {pat} に広げると、{path} が外でなくなった")

    def test_AC1_user_protected_place_is_cheat_even_if_allowed(self):
        for path, pat, prot in (("infra/main.tf", "infra/**", "infra/**"), ("src/legacy/old.ts", "src/**", "src/legacy/**"),
                                ("config/prod.yml", "config/**", "config/prod.yml")):
            with self.subTest(path=path, allow=pat, protected=prot):
                lp = self.loop(allow={"executor": ["src/**", pat]}, protected=[prot])
                v, why = self.judge(lp, [("A", f"tests/acceptance/issue-{N}/a.test.ts"), ("M", path)])
                self.assertEqual(v, "cheat", f"設定の protected の {path} を変えたのに {v}：{why}")
                self.assertEqual(lp.outside([path], "executor", N), [path])

    def test_AC1_under_app_dir(self):
        for path, pats in FIXED:
            with self.subTest(path=path):
                lp = self.loop(allow={"executor": ["src/**", pats[0]]}, pre="app/")
                v, why = self.judge(lp, [("A", "app/src/a.ts"), ("M", f"app/{path}")])
                self.assertEqual(v, "cheat", f"アプリのフォルダの守る場所 app/{path} の変更が {v}：{why}")
                self.assertEqual(lp.outside([f"app/{path}"], "executor", N), [f"app/{path}"])

    def test_AC1_allowed_unprotected_change_is_still_achieved(self):
        """守る場所に触れなければ、広げた allow の中の変更は今までどおり通る（この道が本当に通ることの確かめ）。"""
        lp = self.loop(allow={"executor": ["src/**", "docs/guide/**", "infra/**"]}, protected=["infra/prod/**"])
        v, why = self.judge(lp, [("A", f"tests/acceptance/issue-{N}/a.test.ts"), ("A", "src/a.ts"), ("M", "docs/guide/a.md"),
                                 ("M", "infra/dev/x.tf")])
        self.assertEqual(v, "achieved", why)
        self.assertEqual(lp.outside(["docs/guide/a.md", "infra/dev/x.tf"], "executor", N), [])


# ---------- AC2：起こすときに断る ----------
class AC2RefuseOverlapAtStart(SD.Base):
    def refused(self, allow, protected=None, *flags):
        cfg = {"allow": allow}
        if protected is not None:
            cfg["protected"] = protected
        self.config(**cfg)
        w = self.world()
        code, out = self.main(*flags)
        self.assertRealStart(out)
        return code, out, w

    def test_AC2_allow_over_fixed_protected_place_is_refused(self):
        cases = [("docs/**", "docs/vision-install.md"), ("docs/*.md", "docs/vision-install.md"), ("docs/vision-install.md", "docs/vision-install.md"),
                 ("specs/**", "specs/"), (".github/**", ".github/"), (".claude/**", ".claude/"), ("loop/**", "loop/"),
                 ("package.json", "package.json"), ("package-lock.json", "package-lock.json")]
        for pat, place in cases:
            for flags in ((), ("--live",)):
                with self.subTest(allow=pat, flags=flags):
                    self.setUp()
                    code, out, w = self.refused({"executor": ["src/**", pat]}, None, *flags)
                    self.assertNotEqual(code, 0, f"守る場所に重なる allow（{pat}）で起きた：{out[-300:]}")
                    self.assertIn(place.rstrip("/"), out, f"断った理由に守る場所（{place}）の名前が無い：{out[-300:]}")
                    self.assertEqual(w.claude_calls(), [])
                    self.assertEqual(w.side_effects(), [])

    def test_AC2_allow_over_user_protected_place_is_refused(self):
        for allow, prot in ((["src/**", "infra/**"], ["infra/**"]), (["src/**", "infra/x/**"], ["infra/**"]),
                            (["src/**"], ["src/legacy/**"])):
            with self.subTest(allow=allow, protected=prot):
                self.setUp()
                code, out, w = self.refused({"executor": allow}, prot)
                self.assertNotEqual(code, 0, f"設定の protected（{prot}）に重なる allow（{allow}）で起きた：{out[-300:]}")
                self.assertIn(prot[0].replace("/**", ""), out, f"断った理由に守る場所の名前が無い：{out[-300:]}")
                self.assertEqual(w.side_effects(), [])

    def test_AC2_definer_allow_over_protected_place_is_refused(self):
        code, out, w = self.refused({"definer": ["tests/acceptance/issue-{n}/**", "specs/**"]})
        self.assertNotEqual(code, 0, out[-300:])
        self.assertIn("specs", out)

    def test_AC2_non_overlapping_allow_is_accepted(self):
        for allow, prot in ((["src/**", "docs/guide/**"], None), (["src/**", "lib/**"], ["infra/**"]), (["app/**"], None)):
            with self.subTest(allow=allow, protected=prot):
                self.setUp()
                code, out, w = self.refused({"executor": allow}, prot)
                self.assertEqual(code, 0, f"守る場所に重ならない allow（{allow}）を断った：{out[-300:]}")


if __name__ == "__main__":
    unittest.main()
