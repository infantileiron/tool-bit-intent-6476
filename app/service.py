from app import deltas, enrollment, feedback, inventory, journal, observability, policies
from app import release_checks, releases, seat_report, switchover
from app.access import Actor
from app.db import Store
from app.domain.contracts import COMMANDS, DEMOS, OTHER_POLICY, POLICY, PROFILE, RECORDS
from app.errors import BusinessError
from app.jsoncodec import integer, object_value
import platform
from app.mutations import operate
from app.search import live_search


class CatalogService:
    def __init__(self, database):
        self.store = Store(database)
        self.store.initialize()

    def seed(self):
        with self.store.transaction(write=True) as db:
            current = releases.active(db)
            if current is not None:
                return {"created": False, **current}
            inventory.ingest(db, [{"id": row["id"], "sequence": 1, "record": row} for row in RECORDS])
            revision = policies.stage(db, POLICY, "seed")["revision"]
            alternate = policies.stage(db, OTHER_POLICY, "seed")["revision"]
            release = releases.publish(db, revision, 0, "seed", "seed")
            journal.append(db, "seed", "seed", release["generation"], {"alternate_revision": alternate})
            return {"created": True, **release}

    def profile(self):
        return {**PROFILE, "operations": COMMANDS, "sample_queries": [item[0] for item in DEMOS]}

    def status(self):
        mode = self.store.check()
        with self.store.transaction() as db:
            release = releases.active(db)
        return {"status": "ok", "python": platform.python_version(), "journal_mode": mode, "generation": release["generation"] if release else 0}

    def info(self, actor):
        actor.require("preview")
        with self.store.transaction() as db:
            return {"current": releases.active(db), "policies": policies.inventory(db),
                    "releases": releases.all_releases(db), "input_high_water": inventory.change_number(db)}

    def search(self, actor, query, observe=False):
        actor.require("search")
        if type(observe) is not bool:
            raise BusinessError("observe must be boolean")
        with self.store.transaction(write=observe) as db:
            result = live_search(db, query, actor)
            if observe:
                result["impression_id"] = feedback.expose(db, actor.name, result["generation"], result)
            return result

    def preview(self, actor, payload):
        actor.require("preview")
        with self.store.transaction() as db:
            return release_checks.preview(db, actor, payload)

    def deltas(self, actor, after=0, ceiling=None, limit=25):
        actor.require("preview")
        with self.store.transaction() as db:
            return deltas.changes_page(db, after, ceiling, limit)

    def events(self, actor, after=0):
        actor.require("audit")
        with self.store.transaction() as db:
            return journal.recent(db, after)

    def measurements(self, actor, generation):
        actor.require("audit")
        with self.store.transaction() as db:
            return observability.measurements(db, generation)

    def add_feedback(self, actor, payload):
        actor.require("feedback")
        with self.store.transaction(write=True) as db:
            return feedback.record(db, actor.name, payload)

    def ingest_enrollment(self, actor, body, key):
        """幂等摄入一批报名回执；同键重试读回原结果，重复回执不重复计数。"""
        actor.require("edit")
        body = object_value(body)
        with self.store.transaction(write=True) as db:
            def apply():
                receipts = body.get("receipts")
                if not isinstance(receipts, list):
                    raise BusinessError("receipts must be an array")
                event = journal.append(db, actor.name, "enrollment-receipts", None,
                                       {"batch_size": len(receipts)})
                result = enrollment.ingest_receipts(db, receipts, event)
                journal.append(db, actor.name, "enrollment-receipts-summary", None,
                               {"request_event": event, **result})
                return result
            return journal.once(db, actor.name, key, "enrollment-receipts", body, apply)

    def record_legacy(self, actor, body):
        actor.require("edit")
        body = object_value(body)
        with self.store.transaction(write=True) as db:
            result = enrollment.record_legacy(db, body.get("course_id"), body.get("raw_hits"),
                                              body.get("note", ""))
            journal.append(db, actor.name, "legacy-observation", None, result)
            return result

    def seat_report(self, actor, seats):
        actor.require("preview")
        with self.store.transaction() as db:
            return seat_report.build_report(db, seats)

    def commit_seats(self, actor, body, key):
        actor.require("publish")
        body = object_value(body)
        with self.store.transaction(write=True) as db:
            def apply():
                report = seat_report.build_report(db, integer(body.get("seats"), "seats", 1, 100_000))
                number = seat_report.save_allocation(db, actor.name, report)
                return {"allocation_no": number, **report}
            return journal.once(db, actor.name, key, "seat-allocation", body, apply)

    def allocation_history(self, actor):
        actor.require("audit")
        with self.store.transaction() as db:
            return {"allocations": seat_report.saved_allocations(db)}

    def switch_version(self, actor, body, key, inject_failure=False):
        actor.require("publish")
        body = object_value(body)
        # 失败审计需要在回滚后仍可查，因此先在只读事务里确认旧版，再在写事务里
        # 走 journal.once 的幂等闸门；真正故障时外层写事务回滚，旧版课册原样保留。
        with self.store.transaction() as db:
            before = releases.active(db)
            if before is None:
                raise BusinessError("Publish a catalog before switching versions")
            retained_generation = before["generation"]
        try:
            with self.store.transaction(write=True) as db:
                def apply():
                    return switchover.rehearse(db, actor, body, inject_failure=inject_failure)
                return journal.once(db, actor.name, key, "switchover", body, apply)
        except BaseException:
            # 换版失败：用独立事务留证，确保"旧版保留"这件事本身可复核。
            with self.store.transaction(write=True) as db:
                still = releases.active(db)
                journal.append(db, actor.name, "switchover-failed",
                               retained_generation,
                               {"retained_generation": still["generation"] if still else None,
                                "inject_failure": bool(inject_failure or body.get("inject_failure"))})
            raise

    def edit(self, actor, action, body, key):
        actor.require("publish" if action in {"publish", "rollback"} else
                      "workflow" if action == "operate" else "edit")
        body = object_value(body)
        with self.store.transaction(write=True) as db:
            def apply():
                if action == "ingest":
                    output = inventory.ingest(db, body.get("events"))
                elif action == "stage":
                    output = policies.stage(db, body.get("policy"), actor.name)
                elif action == "publish":
                    output = release_checks.publish(db, actor, body)
                elif action == "rollback":
                    current = releases.require_generation(db, body.get("expected_generation"))
                    if current is None:
                        raise BusinessError("No publication to roll back")
                    output = releases.publish(db, current["revision"], current["generation"], actor.name,
                                              "rollback", integer(body.get("target_generation"), "target_generation", 1))
                elif action == "operate":
                    output = operate(db, actor, body.get("command"), body.get("payload", {}),
                                     body.get("expected_generation"))
                else:
                    raise BusinessError("Unknown change operation")
                current = releases.active(db)
                journal.append(db, actor.name, action, current["generation"] if current else None,
                               {"result": {name: item for name, item in output.items() if name != "response"}})
                return output
            return journal.once(db, actor.name, key, action, body, apply)

    def demo(self):
        self.seed()
        actor = Actor("demo-viewer", "viewer")
        examples = []
        for query, expected in DEMOS:
            result = self.search(actor, query)
            actual = result["items"][0]["id"] if result["items"] else None
            examples.append({"query": query, "expected": expected, "actual": actual,
                             "pass": actual == expected, "generation": result["generation"]})
        return {"project": PROFILE["title"], "examples": examples,
                "passed": sum(example["pass"] for example in examples)}
