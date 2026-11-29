"""ループの結果をまとめる：python3 -I report.py --repo <対象リポジトリ>"""
import argparse, collections, datetime as dt, json, sys
from pathlib import Path

def rows(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--repo", default="."); a = ap.parse_args()
    s = Path(a.repo).resolve() / "loop/state"
    runs, fails, roles = rows(s / "runs.jsonl"), rows(s / "failures.jsonl"), rows(s / "roles.jsonl")
    last = {}
    for r in runs: last[r["issue"]] = r
    c = collections.Counter(r["outcome"] for r in last.values())
    week = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)
    ns = sum(1 for r in runs if r["outcome"] == "achieved" and r.get("human_inputs", 0) == 0 and dt.datetime.fromisoformat(r["ts"]) > week)
    print(f"Issue：{len(last)} 件　達成 {c['achieved']}・人の待ち {c['gate']}・隔離 {c['isolated']}・やり直し中 {c['retry']}")
    print(f"試行：{len(runs)} 回　役の呼び出し：{len(roles)} 回　AI の時間：{sum(r.get('minutes',0) for r in roles):.0f} 分　API 換算の目安：${sum(r.get('usd',0) for r in roles):.2f}（サブスクなら追加の支払いは無い）")
    print(f"北極星（この7日、人の介入0で達成）：{ns}")
    # 砂場（#84）：役の呼び出しは roles.jsonl の sandbox、包んだ命令は trace.jsonl の kind=sandboxed で数える
    trace = rows(s / "trace.jsonl")
    role_in = sum(1 for r in roles if r.get("sandbox") == "claude-code" and r.get("failIfUnavailable") is True)
    role_out = len(roles) - role_in
    wrapped = sum(1 for t in trace if t.get("kind") == "sandboxed" and t.get("tool") in ("sandbox-exec", "bwrap"))
    print(f"砂場：役の呼び出し {role_in} 回・包んだ命令 {wrapped} 回が砂場の中で動いた。砂場の外で動いたもの {role_out} 回")
    why = collections.Counter(f["cause"] for f in fails)
    if why:
        print("止まった理由：")
        for k, v in why.most_common():
            print(f"  {v} 回　{k}{'　← 2回以上：柵の候補' if v >= 2 else ''}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
