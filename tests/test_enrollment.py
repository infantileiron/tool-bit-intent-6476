from app.errors import BusinessError, Conflict, Forbidden
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER

WOOD, INTRO, FIXTURE = "cnc-wood", "cnc-demo", "cnc-fixture"


def receipt(learner, course, intent="confirmed", observed="2026-12-08T09:00:00"):
    return {"learner_id": learner, "course_id": course, "intent": intent, "observed_at": observed}


class EnrollmentTests(CatalogCase):
    def test_duplicate_search_and_late_retry_count_once(self):
        self.seed()
        # 同一名夹具确认学员反复搜索 20 次。
        batch = [receipt("learner-fixture-1", FIXTURE) for _ in range(20)]
        first = self.catalog.ingest_enrollment(EDITOR, {"receipts": batch}, "fixture-search")
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(first["duplicated"], 19)
        # 晚到回执（同业务主键）不重复计数。
        late = self.catalog.ingest_enrollment(
            EDITOR, {"receipts": [receipt("learner-fixture-1", FIXTURE)]}, "late")
        self.assertEqual(late["inserted"], 0)
        report = self.catalog.seat_report(EDITOR, 4)
        fixture = next(row for row in report["courses"] if row["course_id"] == FIXTURE)
        self.assertEqual(fixture["confirmed_learners"], 1)

    def test_idempotency_key_replays_same_result_and_does_not_double_count(self):
        self.seed()
        payload = {"receipts": [receipt("l1", WOOD), receipt("l2", WOOD)]}
        first = self.catalog.ingest_enrollment(EDITOR, payload, "same-key")
        replay = self.catalog.ingest_enrollment(EDITOR, payload, "same-key")
        self.assertEqual(first, replay)
        report = self.catalog.seat_report(EDITOR, 4)
        self.assertEqual(next(r for r in report["courses"] if r["course_id"] == WOOD)
                         ["confirmed_learners"], 2)
        # 同键换内容被拒。
        with self.assertRaises(Conflict):
            self.catalog.ingest_enrollment(EDITOR, {"receipts": [receipt("other", WOOD)]}, "same-key")

    def test_report_matches_the_brief_and_persists_audit_trail(self):
        self.seed()
        wood = [receipt(f"wood-{i}", WOOD) for i in range(15)]
        intro = [receipt(f"intro-{i}", INTRO) for i in range(6)]
        fixture_confirmed = [receipt("fixture-1", FIXTURE)]
        fixture_pending = [receipt(f"pend-{i}", FIXTURE, "pending") for i in range(8)]
        self.catalog.ingest_enrollment(EDITOR, {"receipts": wood + intro + fixture_confirmed
                                                + fixture_pending}, "all")
        self.catalog.record_legacy(EDITOR, {"course_id": FIXTURE, "raw_hits": 20,
                                            "note": "同一确认学员反复搜索 20 次"})
        report = self.catalog.seat_report(EDITOR, 4)
        by_course = {row["course_id"]: row for row in report["courses"]}
        self.assertEqual(by_course[WOOD]["confirmed_learners"], 15)
        self.assertEqual(by_course[WOOD]["pending_learners"], 0)
        self.assertEqual(by_course[INTRO]["confirmed_learners"], 6)
        self.assertEqual(by_course[FIXTURE]["confirmed_learners"], 1)
        self.assertEqual(by_course[FIXTURE]["pending_learners"], 8)
        awarded = {course: row["seats_added"] for course, row in by_course.items()}
        self.assertEqual(awarded, {WOOD: 2, INTRO: 1, FIXTURE: 1})
        # 留痕落库可复核。
        saved = self.catalog.commit_seats(PUBLISHER, {"seats": 4}, "commit-4")
        self.assertEqual(saved["allocation_no"], 1)
        history = self.catalog.allocation_history(PUBLISHER)["allocations"]
        self.assertEqual({row["course_id"] for row in history}, {WOOD, INTRO, FIXTURE})
        self.assertEqual(sum(row["seats"] for row in history), 4)

    def test_viewer_cannot_ingest_or_commit(self):
        self.seed()
        with self.assertRaises(Forbidden):
            self.catalog.ingest_enrollment(VIEWER, {"receipts": [receipt("x", WOOD)]}, "k")
        with self.assertRaises(Forbidden):
            self.catalog.commit_seats(VIEWER, {"seats": 4}, "k")

    def test_bad_receipt_is_rejected_structurally(self):
        self.seed()
        with self.assertRaises(BusinessError):
            self.catalog.ingest_enrollment(EDITOR, {"receipts": [{"learner_id": "x"}]}, "bad")
        with self.assertRaises(BusinessError):
            self.catalog.ingest_enrollment(
                EDITOR, {"receipts": [receipt("x", WOOD, "maybe")]}, "bad-intent")


class SwitchoverTests(CatalogCase):
    def test_failed_switch_keeps_old_catalog_live(self):
        generation = self.seed()
        payload = {"revision": 1, "expected_generation": generation, "inject_failure": True}
        with self.assertRaisesRegex(BusinessError, "old catalog retained"):
            self.catalog.switch_version(PUBLISHER, payload, "fail-switch")
        self.assertEqual(self.catalog.status()["generation"], generation)
        events = self.catalog.events(PUBLISHER)
        self.assertIn("switchover-failed", [event["action"] for event in events])

    def test_successful_switch_advances_generation_and_is_replayable(self):
        generation = self.seed()
        staged = self.catalog.edit(PUBLISHER, "stage",
                                   {"policy": {"aliases": {"数控": "cnc"}, "maximum_edits": 1}}, "stage")
        payload = {"revision": staged["revision"], "expected_generation": generation}
        switched = self.catalog.switch_version(PUBLISHER, payload, "switch")
        self.assertGreater(switched["after_generation"], generation)
        self.assertTrue(switched["switched"])
        # 同键重放读回原结果，不产生第二个新版本。
        again = self.catalog.switch_version(PUBLISHER, payload, "switch")
        self.assertEqual(again, switched)
        self.assertEqual(self.catalog.status()["generation"], switched["after_generation"])

    def test_switch_rejects_stale_generation(self):
        generation = self.seed()
        with self.assertRaises(Conflict):
            self.catalog.switch_version(PUBLISHER,
                                        {"revision": 1, "expected_generation": generation + 99},
                                        "stale")
        self.assertEqual(self.catalog.status()["generation"], generation)
