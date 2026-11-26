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
    why = collections.Counter(f["cause"] for f in fails)
    if why:
        print("止まった理由：")
        for k, v in why.most_common():
            print(f"  {v} 回　{k}{'　← 2回以上：柵の候補' if v >= 2 else ''}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
