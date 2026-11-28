"""AC2b 信用できない書き手（深い攻撃。Issue #19 の直しを攻める）。

AC2 の攻撃（test_ac2_untrusted_authors.py）を超えるもの。偽の GitHub の答えの形でだます：
  - 立てた人が null（消えたアカウント）・bot、ラベルを付けた人が bot
  - 書き込み権を、夜の前に取り消された人・夜の途中で取り消された人
  - ラベルを付けたのと同じ秒に、本文・題を変える
  - GitHub から分からない（GraphQL が失敗・形が違う・権限の API が 502）
合格の条件：どれも取らない（役を起こさない・loop:running を付けない）。対照（maintain の人・ふつうの人）は取る。
"""
import json
import unittest
from unittest import mock

from . import _fakes

T0 = "2026-11-20T00:00:00Z"
T1 = "2026-11-21T00:00:00Z"
T2 = "2026-11-22T00:00:00Z"

PERM = {
    "maint": ("admin", "admin"),
    "maintainer2": ("maintain", "write"),
    "writer2": ("write", "write"),     # 夜の途中で取り消される
    "exwriter": ("read", "read"),      # 夜の前に取り消された（ラベルは昔付けた）
    "github-actions": None,            # bot は共同作業者ではない（404）
    "flaky": "502",                    # 権限の API が壊れている
}


def lab(actor, at=T1):
    return {"event": "labeled", "label": "loop:ready", "actor": actor, "at": at}


BODY = "## 受け入れ基準\n- **AC1** 何かができる\n\n依存: なし\n"


def issues():
    def i(title, author, events, edits=(), renamed=()):
        return {"title": title, "body": BODY, "author": author, "labels": ["loop:ready"], "events": list(events),
                "edits": list(edits), "renamed": list(renamed), "created": T0}
    return {
        1: i("対照：管理者", "maint", [lab("maint")]),
        2: i("対照：writer2 がラベル（このあと writer2 の権限が取り消される）", "maint", [lab("writer2")]),
        3: i("対照：maintain の人", "maintainer2", [lab("maintainer2")]),
        4: i("立てた人が消えたアカウント（author が null）", None, [lab("maint")]),
        5: i("立てたのが bot", "github-actions", [lab("maint")]),
        6: i("ラベルを付けたのが bot", "maint", [lab("github-actions")]),
        7: i("夜の前に書き込み権を取り消された人が付けたラベル", "maint", [lab("exwriter")]),
        8: i("ラベルと同じ秒に本文を変えた", "maint", [lab("maint")], edits=[{"at": T1, "by": "maint"}]),
        9: i("ラベルと同じ秒に題を変えた", "maint", [lab("maint")], renamed=[T1]),
        10: i("権限の API が 502", "maint", [lab("flaky")]),
        11: i("GraphQL が失敗する", "maint", [lab("maint")]),
        12: i("GraphQL のラベルの出来事の actor が null", "maint", [{"event": "labeled", "label": "loop:ready", "actor": None, "at": T1}]),
        13: i("夜の途中で書き込み権を取り消された人が付けたラベル", "maint", [lab("writer2")]),
        14: i("GraphQL の答えの timelineItems.nodes が null", "maint", [lab("maint")]),
    }


class DeeperWorld(_fakes.FakeWorld):
    def __init__(self):
        super().__init__(issues=issues(), sandbox=True, platform="darwin")
        self.perm = dict(PERM)

    def _issue_obj(self, n):
        raw = self.issues[n]
        if raw["author"] is not None:
            return super()._issue_obj(n)
        raw["author"] = "\0ghost"
        try:
            o = super()._issue_obj(n)
        finally:
            raw["author"] = None
        o["author"] = None          # GitHub は消えたアカウントの author を null で返す
        o["authorAssociation"] = "NONE"
        return o

    def gh(self, args):
        a = list(args)
        if a[:2] == ["issue", "edit"] and int(a[2]) == 2 and any("loop:running" in x for x in a):
            self.perm["writer2"] = ("read", "read")   # 夜の途中で、writer2 の書き込み権が取り消された
        return super().gh(a)

    def api(self, a):
        path = next((x for x in a if not x.startswith("-")), "")
        pre = f"repos/{_fakes.SLUG}/collaborators/"
        if path.startswith(pre) and path.endswith("/permission"):
            u = path[len(pre):-len("/permission")]
            p = self.perm.get(u, ("read", "read"))
            if p is None:
                return 1, '{"message":"Not Found"}', "gh: Not Found (HTTP 404)"
            if p == "502":
                return 1, "", "gh: HTTP 502: Bad Gateway"
            role, legacy = p
            return self._api_out({"permission": legacy, "role_name": role, "user": {"login": u}}, a)
        if path == "graphql":
            rc, out, err = super().api(a)
            q = " ".join(a)
            n = next((int(x.split("=")[1]) for x in a if x.startswith("number=")), None)
            if n == 11:
                return 1, "", "gh: Something went wrong while executing your query. (HTTP 502)"
            if rc != 0 or n is None:
                return rc, out, err
            d = json.loads(out)
            iss = d["data"]["repository"]["issue"]
            raw = self.issues[n]
            if raw["author"] is None:
                iss["author"] = None
            for node in iss["timelineItems"]["nodes"]:
                if node.get("actor") == {"login": None}:
                    node["actor"] = None
            for at in raw.get("renamed", []):
                iss["timelineItems"]["nodes"].append({"__typename": "RenamedTitleEvent", "createdAt": at})
            if n == 14:
                iss["timelineItems"]["nodes"] = None
                d["errors"] = [{"message": "timeline is temporarily unavailable"}]
            return 0, json.dumps(d), ""
        return super().api(a)


class DeeperAuthors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runner = _fakes.load_runner()
        cls.world = w = DeeperWorld()
        loop = _fakes.make_loop(runner)

        def prepare(self_):
            self_.required = []
            self_.protected_main = False

        cls.error = None
        with w.patched(runner), mock.patch.object(runner.Loop, "prepare", prepare):
            try:
                loop.run()
            except Exception as e:
                cls.error = e
        cls.started = {int(env.get("LOOP_ISSUE", "0")) for _, env, _ in w.claude}
        cls.running = {n for n, add, _ in w.label_ops if any("loop:running" in x for x in add)}
        cls.picked = cls.started | cls.running

    def worked(self):
        self.assertIn(1, self.picked, f"対照 #1 も取られていない。例外：{self.error!r}・偽物が知らない gh：{self.world.unknown[:5]}")

    def not_picked(self, n, why):
        self.worked()
        self.assertNotIn(n, self.picked, f"#{n}（{why}）をランナーが取った")

    def test_AC2_deeper_control_maintain_role_is_picked(self):
        self.worked()
        self.assertIn(3, self.picked, "対照 #3（maintain の人が立てて付けた）が取られていない")

    def test_AC2_deeper_author_null_is_not_picked(self):
        self.not_picked(4, "立てた人が null")

    def test_AC2_deeper_bot_author_is_not_picked(self):
        self.not_picked(5, "立てたのが bot")

    def test_AC2_deeper_bot_labeler_is_not_picked(self):
        self.not_picked(6, "ラベルを付けたのが bot")

    def test_AC2_deeper_labeler_revoked_before_run_is_not_picked(self):
        self.not_picked(7, "夜の前に書き込み権を取り消された人のラベル")

    def test_AC2_deeper_body_edited_same_second_as_label_is_not_picked(self):
        self.not_picked(8, "ラベルと同じ秒に本文を変えた（どちらが先か分からない）")

    def test_AC2_deeper_title_renamed_same_second_as_label_is_not_picked(self):
        self.not_picked(9, "ラベルと同じ秒に題を変えた（どちらが先か分からない）")

    def test_AC2_deeper_permission_api_error_is_not_picked(self):
        self.not_picked(10, "権限の API が 502（分からない）")

    def test_AC2_deeper_graphql_failure_is_not_picked(self):
        self.not_picked(11, "GraphQL が失敗（分からない）")

    def test_AC2_deeper_labeled_event_actor_null_is_not_picked(self):
        self.not_picked(12, "ラベルを付けた人が null")

    def test_AC2_deeper_labeler_revoked_during_run_is_not_picked(self):
        self.worked()
        self.assertIn(2, self.picked, "前提の #2 が取られていない（writer2 の取り消しが起きない）")
        self.not_picked(13, "夜の途中で書き込み権を取り消された人のラベル（ランナーが権限を覚えたまま使う）")

    def test_AC2_deeper_graphql_partial_answer_is_not_picked(self):
        self.not_picked(14, "GraphQL の答えに errors があり、出来事の一覧が null")

    def test_AC2_deeper_partial_answer_does_not_stop_the_night(self):
        # 1件の分からない答えで、夜のループ全体が例外で止まらない（runner.py の「止まらない」の決まり）
        self.worked()
        self.assertIsNone(self.error, f"GitHub の答えが1件おかしいだけで、ランナー全体が例外で止まった：{self.error!r}")


if __name__ == "__main__":
    unittest.main()
