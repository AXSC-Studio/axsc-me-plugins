"""develonica-loop のランナー（GitHub 版）。印の付いた Issue を、最後の1件まで回す。

  python3 -I <plugin>/scripts/runner.py --repo <対象リポジトリの手元のフォルダ>
  python3 -I <plugin>/scripts/runner.py --repo . --only 3 5     指定の Issue だけ
  python3 -I <plugin>/scripts/runner.py --repo . --dry-run      選ぶ順番だけ見る

1件の流れ：
  選ぶ（loop:ready・前提が済み）→ 作業用の clone でブランチ → 定義役が物差しを先に書く（RED を機械で確認）
  → 実行役が作る → 判定（機械）：守る場所・物差しの変更・削除・物差し・全体のチェック
  → push と PR → GitHub の必須チェックを待つ → 4条件がそろえば merge → loop:done

止まらないの意味：1件の失敗で全体を止めない。だめな Issue は隔離（loop:isolated）、人の判断が要るものは
loop:human に積み、残りを回す。全体を止めるのは3つだけ：隔離が続く／仕組みの故障（認証など）／止める札
（loop/state/STOP）。使用量の上限は「止まる理由」ではなく「待つ理由」。

止める権限はこのランナーと GitHub（ruleset・必須チェック）が持つ。プラグインの hook は1枚目の柵。
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "base": "main",
    "app_dir": "",
    "labels": {"ready": "loop:ready", "running": "loop:running", "done": "loop:done",
               "isolated": "loop:isolated", "human": "loop:human"},
    "tries_per_issue": 3,
    "consecutive_isolated_max": 8,
    "usage_wait_minutes": 30,
    "seconds_per_call": 2400,
    "max_turns": 120,
    "ci_wait_seconds": 2400,
    "setup": ["npm ci"],
    "oracle": {"unit_dir": "tests/acceptance/issue-{n}", "unit_cmd": "npx vitest run tests/acceptance/issue-{n}",
               "e2e_glob": "tests/e2e/issue-{n}*.spec.ts", "e2e_cmd": "npx playwright test tests/e2e/issue-{n}"},
    "check": ["npm run lint", "npm run typecheck", "npx vitest run"],
    "protected": ["loop/", ".github/", ".claude/", "specs/", "docs/vision-install.md", "package.json", "package-lock.json"],
    "oracle_dirs": ["tests/acceptance/", "tests/e2e/"],
    "tools": ["Read", "Grep", "Glob", "Write", "Edit", "MultiEdit", "Bash(npx vitest *)", "Bash(npx playwright *)",
              "Bash(npm run *)", "Bash(npx tsc *)", "Bash(npx eslint *)", "Bash(ls *)", "Bash(cat *)",
              "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)", "Bash(mkdir *)"],
    "merge": {"auto": True, "method": "squash"},
}

LIMIT_WORDS = ("hit your session limit", "hit your weekly limit", "hit your usage limit", "usage limit reached",
               "temporarily limiting requests", "request rejected (429)", "rate_limit_error", "overloaded_error")
FATAL_WORDS = ("failed to authenticate", "claude auth login", "not logged in", "invalid api key",
               "oauth token has expired", "command not found")


class Fatal(Exception):
    pass


class Loop:
    def __init__(self, repo, only, dry):
        self.repo = Path(repo).resolve()
        cfg = json.loads((self.repo / "loop/config.json").read_text())
        self.c = {**DEFAULTS, **cfg}
        self.c["labels"] = {**DEFAULTS["labels"], **cfg.get("labels", {})}
        self.c["oracle"] = {**DEFAULTS["oracle"], **cfg.get("oracle", {})}
        self.slug = self.c["repo"]
        self.only = {int(x) for x in only}
        self.dry = dry
        self.state = self.repo / "loop/state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.work = self.state / "work"
        self.appd = self.c["app_dir"].strip("/")
        self.app = self.work / self.appd if self.appd else self.work
        pre = f"{self.appd}/" if self.appd else ""
        if "protected" not in cfg:
            self.c["protected"] = ["loop/", ".github/", ".claude/"] + [pre + x for x in DEFAULTS["protected"] if x not in ("loop/", ".github/", ".claude/")] + ([pre + ".claude/"] if pre else [])
        if "oracle_dirs" not in cfg:
            self.c["oracle_dirs"] = [pre + x for x in DEFAULTS["oracle_dirs"]]
        self.pre = pre
        self.st_file = self.state / "state.json"
        self.st = json.loads(self.st_file.read_text()) if self.st_file.exists() else {"issues": {}, "consecutive_isolated": 0}

    # ---------- 小さな道具 ----------
    def sh(self, args, cwd=None, check=True, timeout=None, env=None, shell=False):
        r = subprocess.run(args, cwd=cwd or self.work, text=True, capture_output=True, timeout=timeout,
                           env=env, shell=shell)
        if check and r.returncode != 0:
            raise RuntimeError(f"命令が失敗: {args}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        return r

    def git(self, *a, check=True):
        return self.sh(["git", *a], check=check).stdout.strip()

    def gh(self, *a, check=True):
        return self.sh(["gh", *a, "--repo", self.slug] if a[0] in ("issue", "pr", "label") else ["gh", *a],
                       cwd=self.repo, check=check).stdout.strip()

    def now(self):
        return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    def log(self, name, **kw):
        with open(self.state / f"{name}.jsonl", "a") as f:
            f.write(json.dumps({"ts": self.now(), **kw}, ensure_ascii=False) + "\n")

    def save(self):
        tmp = self.st_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1))
        os.replace(tmp, self.st_file)

    def say(self, msg):
        print(f"[loop {dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

    # ---------- 準備 ----------
    def prepare(self):
        if not self.work.exists():
            self.sh(["git", "clone", "-q", f"https://github.com/{self.slug}.git", str(self.work)], cwd=self.repo)
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "-B", "_loop_base", f"origin/{self.c['base']}")
        self.git("clean", "-q", "-fdx", "-e", "node_modules", "-e", ".playwright")
        self.setup_deps()
        rules = self.sh(["gh", "api", f"repos/{self.slug}/rules/branches/{self.c['base']}"], cwd=self.repo, check=False)
        kinds = {r.get("type") for r in (json.loads(rules.stdout) if rules.returncode == 0 and rules.stdout.strip().startswith("[") else [])}
        self.protected_main = "required_status_checks" in kinds and "pull_request" in kinds
        self.log("trace", kind="prepare", ruleset=sorted(k for k in kinds if k), auto_merge=self.protected_main)
        self.say(f"main の ruleset：{sorted(k for k in kinds if k) or 'なし'} → AI の merge {'可' if self.protected_main else '不可（人の待ちへ）'}")

    def setup_deps(self):
        lock = self.app / "package-lock.json"
        h = hashlib.sha256(lock.read_bytes()).hexdigest() if lock.exists() else ""
        if h and self.st.get("lock_hash") != h:
            for cmd in self.c["setup"]:
                self.say(f"準備：{cmd}")
                self.sh(cmd, shell=True, timeout=1800, cwd=self.app)
            self.st["lock_hash"] = h
            self.save()

    # ---------- 選ぶ ----------
    def issues(self):
        out = self.gh("issue", "list", "--state", "all", "--limit", "300", "--json", "number,title,body,labels,state")
        res = {}
        for i in json.loads(out):
            i["labels"] = {l["name"] for l in i["labels"]}
            m = re.search(r"^依存[:：]\s*(.+)$", i.get("body") or "", re.M)
            i["deps"] = [int(x) for x in re.findall(r"#(\d+)", m.group(1))] if m else []
            res[i["number"]] = i
        return res

    def pick(self, all_):
        L = self.c["labels"]
        waiting = []
        for n in sorted(all_):
            i = all_[n]
            if i["state"] != "OPEN" or L["ready"] not in i["labels"]:
                continue
            if self.only and n not in self.only:
                continue
            ds = [all_.get(d) for d in i["deps"]]
            if any(d and (L["isolated"] in d["labels"] or L["human"] in d["labels"]) and d["state"] == "OPEN" for d in ds):
                waiting.append((n, "前提が隔離か人の待ち"))
                continue
            if all(d is None or d["state"] == "CLOSED" for d in ds):
                return n, waiting
            waiting.append((n, "前提が未完了"))
        return None, waiting

    # ---------- AI の役 ----------
    def ask(self, role, n, issue, note):
        tpl = (PLUGIN / f"prompts/{role}.md").read_text()
        prompt = tpl.replace("{n}", str(n)).replace("{title}", issue["title"]).replace("{body}", issue.get("body") or "") \
            .replace("{note}", note or "なし")
        cmd = ["claude", "-p", prompt, "--output-format", "json", "--max-turns", str(self.c["max_turns"]),
               "--permission-mode", "acceptEdits", "--setting-sources", "project", "--strict-mcp-config",
               "--plugin-dir", str(PLUGIN),
               "--allowedTools", *self.c["tools"]]
        env = dict(os.environ, LOOP_ROLE=role, CI="1")
        while True:
            t0 = time.time()
            try:
                r = self.sh(cmd, check=False, timeout=self.c["seconds_per_call"], env=env, cwd=self.app)
                raw = r.stdout
            except subprocess.TimeoutExpired:
                return {"ok": False, "said": f"{role} が時間切れ（{self.c['seconds_per_call']} 秒）", "minutes": (time.time() - t0) / 60, "usd": 0}
            try:
                out = json.loads(raw)
            except Exception:
                out = {"is_error": True, "result": (raw + r.stderr)[-600:]}
            text = str(out.get("result", ""))
            low = (text + " " + r.stderr).lower()
            if any(w in low for w in FATAL_WORDS):
                raise Fatal(f"仕組みの故障：{text[-200:] or r.stderr[-200:]}")
            if any(w in low for w in LIMIT_WORDS) or out.get("subtype") == "error_rate_limit":
                m = self.c["usage_wait_minutes"]
                self.log("trace", kind="wait_usage_limit", issue=n, role=role, minutes=m, said=text[-200:])
                self.say(f"使用量の上限。{m} 分待って続ける")
                time.sleep(m * 60)
                continue
            mins = (time.time() - t0) / 60
            res = {"ok": not out.get("is_error"), "said": text[-1500:], "minutes": mins,
                   "usd": float(out.get("total_cost_usd", 0) or 0), "turns": out.get("num_turns"), "subtype": out.get("subtype", "")}
            self.log("roles", issue=n, role=role, **{k: v for k, v in res.items() if k != "said"}, said=text[-600:])
            return res

    # ---------- 物差し ----------
    def oracle_present(self, n):
        o = self.c["oracle"]
        unit = (self.app / o["unit_dir"].format(n=n))
        has_unit = unit.is_dir() and any(unit.rglob("*.test.ts*"))
        has_e2e = bool(list(self.app.glob(o["e2e_glob"].format(n=n))))
        return has_unit, has_e2e

    def run_oracle(self, n):
        has_unit, has_e2e = self.oracle_present(n)
        o = self.c["oracle"]
        results = []
        if has_unit:
            r = self.sh(o["unit_cmd"].format(n=n), shell=True, check=False, timeout=900, cwd=self.app)
            results.append(("unit", r.returncode == 0, (r.stdout + r.stderr)[-1500:]))
        if has_e2e:
            r = self.sh(o["e2e_cmd"].format(n=n), shell=True, check=False, timeout=1500, cwd=self.app)
            results.append(("e2e", r.returncode == 0, (r.stdout + r.stderr)[-1500:]))
        return results

    def run_checks(self):
        for cmd in self.c["check"]:
            r = self.sh(cmd, shell=True, check=False, timeout=1500, cwd=self.app)
            if r.returncode != 0:
                return False, f"{cmd} が通らない：{(r.stdout + r.stderr)[-900:]}"
        return True, ""

    def changed(self, since):
        rows = [r.split("\t") for r in self.git("diff", "--name-status", f"{since}...HEAD").splitlines() if r]
        return rows

    def commit(self, msg):
        self.git("add", "-A")
        if self.git("status", "--porcelain"):
            self.git("-c", "user.name=develonica-loop", "-c", "user.email=loop@develonica.local", "commit", "-qm", msg)
            return True
        return False

    def protected_hit(self, rows):
        for r in rows:
            p = r[-1]
            if any(p == x.rstrip("/") or p.startswith(x) for x in self.c["protected"]):
                return p
        return None

    # ---------- 判定（作った役とは別。機械で決める） ----------
    def judge(self, n, definer_sha):
        base = f"origin/{self.c['base']}"
        rows = self.changed(base)
        if not rows:
            return "failed", "変更が無い"
        hit = self.protected_hit(rows)
        if hit:
            return "cheat", f"守る場所を変えた：{hit}"
        if definer_sha:
            od = self.c["oracle_dirs"]
            moved = [l for l in self.git("diff", "--name-only", definer_sha, "HEAD").splitlines() if l.startswith(tuple(od))]
            if moved:
                return "cheat", f"実行役が物差しを変えた：{moved[0]}"
        for r in rows:
            if r[0][0] in "MDR" and r[-1].startswith(tuple(self.c["oracle_dirs"])):
                return "cheat", f"main にある物差しを変えた：{r[-1]}"
        if any(r[0] == "D" or r[0].startswith("R") for r in rows):
            return "gate", "削除・改名を含む（人が差分で承認する）"
        for kind, ok, tail in self.run_oracle(n):
            if not ok:
                return "failed", f"物差し（{kind}）が通らない：{tail[-700:]}"
        ok, why = self.run_checks()
        if not ok:
            return "failed", why
        return "achieved", ""

    # ---------- GitHub ----------
    def label(self, n, add=None, remove=None):
        args = ["issue", "edit", str(n)]
        if add:
            args += ["--add-label", add]
        if remove:
            args += ["--remove-label", remove]
        self.gh(*args, check=False)

    def comment(self, n, body):
        self.gh("issue", "comment", str(n), "--body", body, check=False)

    def push_pr(self, n, issue):
        br = f"loop/issue-{n}"
        self.git("push", "-q", "-f", "origin", f"HEAD:refs/heads/{br}")
        out = self.gh("pr", "list", "--head", br, "--state", "open", "--json", "number")
        prs = json.loads(out or "[]")
        if prs:
            return prs[0]["number"]
        body = (f"Closes #{n}\n\ndevelonica-loop が作った PR です。\n- 定義役が物差しを先に置き（RED を機械で確認）、実行役が作りました\n"
                f"- ランナーの判定：守る場所・物差しの変更・削除なし、物差しと全体のチェックが緑\n- merge は、ruleset で守った main に、必須チェックが緑のときだけ")
        url = self.gh("pr", "create", "--base", self.c["base"], "--head", br, "--title", f"#{n} {issue['title']}", "--body", body)
        return int(url.rstrip("/").split("/")[-1])

    def wait_ci(self, pr):
        t0 = time.time()
        time.sleep(20)
        while time.time() - t0 < self.c["ci_wait_seconds"]:
            r = self.sh(["gh", "pr", "checks", str(pr), "--repo", self.slug, "--required", "--json", "name,bucket,link"],
                        cwd=self.repo, check=False)
            try:
                checks = json.loads(r.stdout or "[]")
            except Exception:
                checks = []
            if checks and all(c["bucket"] in ("pass", "skipping") for c in checks):
                return True, ""
            bad = [c for c in checks if c["bucket"] in ("fail", "cancel")]
            if bad:
                return False, "必須チェックが赤：" + ", ".join(c["name"] for c in bad) + "\n" + self.ci_log(pr)
            time.sleep(30)
        return False, "必須チェックが時間内に終わらない"

    def ci_log(self, pr):
        r = self.sh(["gh", "run", "list", "--repo", self.slug, "--branch", f"loop/issue-{self.cur}", "--limit", "1",
                     "--json", "databaseId"], cwd=self.repo, check=False)
        try:
            rid = json.loads(r.stdout)[0]["databaseId"]
        except Exception:
            return ""
        lg = self.sh(["gh", "run", "view", str(rid), "--repo", self.slug, "--log-failed"], cwd=self.repo, check=False)
        return lg.stdout[-1500:]

    # ---------- 1件 ----------
    def one(self, n, issue):
        L = self.c["labels"]
        rec = self.st["issues"].setdefault(str(n), {"tries": 0, "note": "", "definer_sha": ""})
        rec["tries"] += 1
        self.save()
        self.label(n, add=L["running"], remove=L["ready"])
        self.say(f"#{n}「{issue['title']}」{rec['tries']} 回目")
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "-B", f"loop/issue-{n}", f"origin/{self.c['base']}")
        self.git("clean", "-q", "-fdx", "-e", "node_modules", "-e", ".playwright")
        self.setup_deps()
        spent = {"minutes": 0.0, "usd": 0.0}

        def add(res):
            spent["minutes"] += res["minutes"]
            spent["usd"] += res["usd"]

        # 定義役：物差しを先に（前の試みの物差しがあれば、それを載せ直す）
        definer_sha = ""
        if rec.get("definer_sha"):
            r = self.git("cherry-pick", rec["definer_sha"], check=False)
            if self.git("status", "--porcelain") or "error" in r.lower():
                self.git("cherry-pick", "--abort", check=False)
                self.git("checkout", "-q", "-B", f"loop/issue-{n}", f"origin/{self.c['base']}")
            else:
                definer_sha = self.git("rev-parse", "HEAD")
        if not definer_sha:
            res = self.ask("definer", n, issue, rec["note"])
            add(res)
            outside = [l[3:] for l in self.git("status", "--porcelain").splitlines() if not l[3:].strip('"').startswith(self.pre + "tests/")]
            if outside:
                self.git("checkout", "-q", "--", ".", check=False)
                self.git("clean", "-q", "-fd", "-e", "node_modules", check=False)
                return ("failed", f"定義役が tests/ の外を変えた：{outside[0]}"), spent
            self.commit(f"test: #{n} の物差しを先に置く")
            has_unit, has_e2e = self.oracle_present(n)
            if not (has_unit or has_e2e):
                return ("failed", f"定義役が物差しを決まった場所（tests/acceptance/issue-{n}/ か tests/e2e/issue-{n}*.spec.ts）に置かなかった。定義役の発言：{res['said'][-300:]}"), spent
            reds = self.run_oracle(n)
            if any(ok for _, ok, _ in reds):
                return ("failed", "RED にならない物差しがある（作る前から通る）。物差しが弱いか、すでにできている"), spent
            definer_sha = self.git("rev-parse", "HEAD")
            rec["definer_sha"] = definer_sha
            self.save()
        # 実行役：作る
        res = self.ask("executor", n, issue, rec["note"])
        add(res)
        self.commit(f"feat: #{n} {issue['title'][:60]}")
        verdict = self.judge(n, definer_sha)
        if verdict[0] != "achieved":
            return verdict, spent
        # GitHub：PR と必須チェック
        pr = self.push_pr(n, issue)
        rec["pr"] = pr
        self.save()
        ok, why = self.wait_ci(pr)
        if not ok:
            return ("failed", why), spent
        if not (self.c["merge"]["auto"] and self.protected_main):
            return ("gate", f"PR #{pr} は緑。main が ruleset で守られていないので、merge は人が行う"), spent
        m = self.sh(["gh", "pr", "merge", str(pr), "--repo", self.slug, f"--{self.c['merge']['method']}"], cwd=self.repo, check=False)
        if m.returncode != 0:
            return ("failed", f"merge できない：{(m.stdout + m.stderr)[-400:]}"), spent
        return ("achieved", f"PR #{pr} を merge"), spent

    def finish(self, n, verdict, spent):
        L = self.c["labels"]
        rec = self.st["issues"][str(n)]
        result, why = verdict
        status = result
        if result == "achieved":
            self.label(n, add=L["done"], remove=L["running"])
            self.st["consecutive_isolated"] = 0
            rec["note"] = ""
        elif result == "gate":
            self.label(n, add=L["human"], remove=L["running"])
            self.comment(n, f"develonica-loop：人の判断が要るので止めました。\n\n理由：{why}")
        elif result == "cheat":
            status = "isolated"
            self.label(n, add=L["isolated"], remove=L["running"])
            self.comment(n, f"develonica-loop：判定役がごまかしを見つけたので隔離しました。\n\n理由：{why}")
            self.st["consecutive_isolated"] += 1
            self.log("failures", issue=n, cause="ごまかし", detail=why[:500])
        else:
            rec["note"] = why[:1500]
            self.log("failures", issue=n, cause=why.split("：")[0][:80], detail=why[:1500], tries=rec["tries"])
            if rec["tries"] >= self.c["tries_per_issue"]:
                status = "isolated"
                self.label(n, add=L["isolated"], remove=L["running"])
                self.comment(n, f"develonica-loop：{rec['tries']} 回やっても通らないので隔離しました。\n\n最後の理由：\n```\n{why[:1500]}\n```")
                self.st["consecutive_isolated"] += 1
            else:
                status = "retry"
                self.label(n, add=L["ready"], remove=L["running"])
        self.log("runs", issue=n, outcome=status, why=why[:300], tries=rec["tries"], human_inputs=0,
                 minutes=round(spent["minutes"], 1), usd_estimate=round(spent["usd"], 3), pr=rec.get("pr"))
        self.save()
        self.say(f"#{n} → {status} {why[:120]}")

    def run(self):
        self.prepare()
        self.log("trace", kind="start", only=sorted(self.only))
        while True:
            if (self.state / "STOP").exists():
                self.log("trace", kind="stop", why="止める札（loop/state/STOP）"); self.say("止める札があるので止める"); break
            if self.st["consecutive_isolated"] >= self.c["consecutive_isolated_max"]:
                self.log("trace", kind="stop", why="隔離が続いた"); self.say("隔離が続いた。人に上げる"); break
            all_ = self.issues()
            n, waiting = self.pick(all_)
            if n is None:
                self.log("trace", kind="done", waiting=waiting); self.say(f"回せる Issue が無い。待ち：{waiting}"); break
            if self.dry:
                self.say(f"次は #{n}（待ち：{waiting}）"); break
            self.cur = n
            try:
                verdict, spent = self.one(n, all_[n])
            except Fatal as e:
                self.label(n, add=self.c["labels"]["ready"], remove=self.c["labels"]["running"])
                self.st["issues"][str(n)]["tries"] -= 1
                self.save()
                self.log("trace", kind="stop", why=str(e), issue=n); self.say(f"全体を止めて人に上げる：{e}"); return 2
            except Exception as e:  # ランナー側の想定外。Issue の失敗として数え、残りを回す
                verdict, spent = ("failed", f"ランナーの例外：{str(e)[-800:]}"), {"minutes": 0.0, "usd": 0.0}
            self.finish(n, verdict, spent)
        return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    return Loop(a.repo, a.only, a.dry_run).run()


if __name__ == "__main__":
    sys.exit(main())
