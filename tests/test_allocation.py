import unittest

from app.allocation import plan


class AllocationRuleTests(unittest.TestCase):
    def scenario_demand(self):
        # 木件 15 名确认、入门 6 名确认、夹具 1 名确认；另有 8 人只选夹具（待确认）。
        return {
            "wood": {"confirmed": 15, "pending": 0},
            "intro": {"confirmed": 6, "pending": 0},
            "fixture": {"confirmed": 1, "pending": 8},
        }

    def legacy(self):
        # 旧观测把夹具按 20 次重复搜索排第一。
        return {"fixture": {"raw_hits": 20, "note": "同一确认学员反复搜索 20 次"}}

    def test_confirmed_students_get_seats_before_pending_interest(self):
        report = plan(self.scenario_demand(), 4, self.legacy())
        awarded = {row["course_id"]: row["seats_added"] for row in report["courses"]}
        # 确认层逐轮广度优先：木件(15)、入门(6)、夹具(1) 各先拿 1 席，第 4 席回到缺口最大的木件。
        self.assertEqual(awarded, {"wood": 2, "intro": 1, "fixture": 1})
        self.assertEqual(report["seats_allocated"], 4)
        self.assertEqual(report["seats_unused"], 0)
        # 全部 4 席都投在确认层，待确认意向一轮都未开始。
        self.assertTrue(all(step["layer"] == "confirmed" for step in report["steps"]))
        # 夹具的 8 条待确认意向没有被丢弃，而是进入未覆盖缺口。
        fixture_unmet = next(row for row in report["unmet"] if row["course_id"] == "fixture")
        self.assertEqual(fixture_unmet, {"course_id": "fixture", "confirmed_gap": 0, "pending_gap": 8})
        # 木件、入门仍有确认缺口，报表如实保留。
        self.assertEqual(next(r for r in report["unmet"] if r["course_id"] == "wood")
                         ["confirmed_gap"], 13)

    def test_legacy_observation_rank_is_recorded_but_never_drives_allocation(self):
        report = plan(self.scenario_demand(), 4, self.legacy())
        self.assertEqual(report["legacy_rank_ignored"][0]["course_id"], "fixture")
        # 旧观测里夹具排第一，但正式排序按去重确认人数，木件才是第一。
        self.assertEqual(report["courses"][0]["course_id"], "wood")
        # 夹具拿到的 1 席对应它真实的 1 名确认学员，而非 20 次重复搜索。
        fixture_line = next(row for row in report["courses"] if row["course_id"] == "fixture")
        self.assertEqual(fixture_line["seats_added"], 1)
        self.assertIn("被否决", fixture_line["rank_basis"])

    def test_pending_interest_is_covered_only_after_all_confirmed_seated(self):
        # 确认缺口合计 22；给 23 席时，前 22 席接住全部确认，第 23 席才覆盖夹具待确认。
        report = plan(self.scenario_demand(), 23, self.legacy())
        awarded = {row["course_id"]: row["seats_added"] for row in report["courses"]}
        self.assertEqual(awarded["wood"], 15)
        self.assertEqual(awarded["intro"], 6)
        self.assertEqual(awarded["fixture"], 2)  # 1 确认 + 1 待确认
        self.assertTrue(all(step["layer"] == "confirmed" for step in report["steps"][:22]))
        self.assertEqual(report["steps"][22]["layer"], "pending")

    def test_ties_break_deterministically_by_course_id(self):
        demand = {"b": {"confirmed": 2, "pending": 0}, "a": {"confirmed": 2, "pending": 0}}
        report = plan(demand, 1)
        self.assertEqual(report["courses"][0]["course_id"], "a")
        self.assertEqual(report["courses"][0]["seats_added"], 1)
        # 重跑结果逐字节一致。
        self.assertEqual(plan(demand, 1), report)

    def test_allocation_is_replayable_and_auditable(self):
        report = plan(self.scenario_demand(), 4, self.legacy())
        self.assertEqual([step["seat_no"] for step in report["steps"]], [1, 2, 3, 4])
        self.assertEqual([step["course_id"] for step in report["steps"]],
                         ["wood", "intro", "fixture", "wood"])

    def test_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            plan({}, 4)
        with self.assertRaises(ValueError):
            plan({"x": {"confirmed": -1, "pending": 0}}, 4)
