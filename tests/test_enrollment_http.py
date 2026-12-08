import http.client
import json
from threading import Thread

from app.access import Actor
from app.http_api import create_server
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER

VIEW_TOKEN = "enroll-viewer-is-local-only-001"
EDIT_TOKEN = "enroll-editor-is-local-only-002"
PUBLISH_TOKEN = "enroll-publisher-is-local-only-003"


def receipt(learner, course, intent="confirmed"):
    return {"learner_id": learner, "course_id": course, "intent": intent,
            "observed_at": "2026-12-08T09:00:00"}


class EnrollmentHttpTests(CatalogCase):
    def setUp(self):
        super().setUp()
        tokens = {VIEW_TOKEN: VIEWER, EDIT_TOKEN: EDITOR, PUBLISH_TOKEN: PUBLISHER}
        self.server = create_server(("127.0.0.1", 0), self.catalog, tokens)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02},
                             daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.seed()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, verb, path, token=None, body=None, key=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if key:
            headers["Idempotency-Key"] = key
        client = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            client.request(verb, path, json.dumps(body) if body is not None else None, headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())
        finally:
            client.close()

    def test_enroll_dedupes_and_report_ranks_correctly(self):
        payload = {"receipts": [receipt("w1", "cnc-wood")] * 5
                   + [receipt("p1", "cnc-fixture", "pending")]}
        status, body = self.request("POST", "/v1/enroll", EDIT_TOKEN, payload, "k1")
        self.assertEqual(status, 200)
        self.assertEqual((body["inserted"], body["duplicated"]), (2, 4))
        # 同键重放读回同一结果。
        self.assertEqual(self.request("POST", "/v1/enroll", EDIT_TOKEN, payload, "k1")[1], body)
        status, report = self.request("GET", "/v1/seat-report?seats=4", EDIT_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(report["seats_allocated"], 2)
        self.assertEqual(report["counting_rule"].startswith("按不同学员计数"), True)

    def test_role_gates_and_missing_idempotency_key(self):
        body = {"receipts": [receipt("x", "cnc-wood")]}
        # viewer 不能摄入。
        self.assertEqual(self.request("POST", "/v1/enroll", VIEW_TOKEN, body, "k")[0], 403)
        # 变更类请求必须带 Idempotency-Key。
        status, payload = self.request("POST", "/v1/enroll", EDIT_TOKEN, body)
        self.assertEqual(status, 400)
        # commit-seats 需要 publisher。
        self.assertEqual(self.request("POST", "/v1/commit-seats", EDIT_TOKEN,
                                      {"seats": 4}, "k")[0], 403)
        status, saved = self.request("POST", "/v1/commit-seats", PUBLISH_TOKEN,
                                     {"seats": 4}, "k")
        self.assertEqual(status, 200)
        self.assertEqual(self.request("GET", "/v1/allocations", PUBLISH_TOKEN)[0], 200)

    def test_failed_switch_keeps_old_generation(self):
        generation = self.catalog.status()["generation"]
        status, body = self.request("POST", "/v1/switch-version", PUBLISH_TOKEN,
                                    {"revision": 1, "expected_generation": generation,
                                     "inject_failure": True}, "fail")
        self.assertEqual(status, 400)
        self.assertIn("old catalog retained", body["message"])
        self.assertEqual(self.catalog.status()["generation"], generation)
