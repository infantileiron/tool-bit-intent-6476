"""报名回执的去重摄入与需求统计。

设计要点：
- 回执以 (learner_id, course_id, intent) 为业务主键，重复搜索、晚到回执和同键重试
  都落到同一行，需求按"不同学员数"统计，重复搜索不会抬高需求。
- 摄入只在一个写事务内批量进行，调用方可以分批流式喂入，内存占用与单批大小相关，
  与 20 万回执总量无关。
- 旧观测（把搜索次数当需求）单独留痕，报表显式标注其被否决，绝不并入正式计数。
"""
from app.errors import BusinessError
from app.jsoncodec import integer, object_value, text

INTENTS = ("confirmed", "pending")
MAX_BATCH = 5000


def _receipt(raw):
    event = object_value(raw, "receipt")
    if set(event) - {"learner_id", "course_id", "intent", "observed_at"}:
        raise BusinessError("Receipt has unknown fields")
    learner = text(event.get("learner_id"), "learner_id", 80)
    course = text(event.get("course_id"), "course_id", 80)
    intent = event.get("intent")
    if intent not in INTENTS:
        raise BusinessError("intent must be confirmed or pending")
    observed = text(event.get("observed_at"), "observed_at", 40)
    return learner, course, intent, observed


def ingest_receipts(db, receipts, source_event):
    """幂等摄入一批回执，返回新增数与重复数（重复不计数）。"""
    if not isinstance(receipts, list) or not 1 <= len(receipts) <= MAX_BATCH:
        raise BusinessError(f"Supply between 1 and {MAX_BATCH} receipts per batch")
    parsed = [_receipt(item) for item in receipts]
    inserted = duplicated = 0
    # INSERT OR IGNORE 命中主键冲突即视为重复，晚到回执和重试都走同一条路。
    for learner, course, intent, observed in parsed:
        cursor = db.execute(
            "INSERT OR IGNORE INTO enrollment_receipts"
            "(learner_id,course_id,intent,observed_at,created_event) VALUES (?,?,?,?,?)",
            (learner, course, intent, observed, source_event),
        )
        if cursor.rowcount == 1:
            inserted += 1
        else:
            duplicated += 1
    return {"inserted": inserted, "duplicated": duplicated, "received": len(parsed)}


def record_legacy(db, course_id, raw_hits, note):
    """登记一条旧观测（按搜索次数计的污染数据），仅用于复核比对。"""
    course = text(course_id, "course_id", 80)
    integer(raw_hits, "raw_hits", 0)
    note = text(note, "note", 300)
    db.execute("INSERT INTO legacy_observations(course_id,raw_hits,note) VALUES (?,?,?) "
               "ON CONFLICT(course_id) DO UPDATE SET raw_hits=excluded.raw_hits,note=excluded.note",
               (course, raw_hits, note))
    return {"course_id": course, "raw_hits": raw_hits, "note": note}


def demand_by_course(db):
    """按课程统计去重后的确认学员数与待确认学员数。"""
    rows = db.execute(
        "SELECT course_id,intent,COUNT(*) AS n FROM enrollment_receipts GROUP BY course_id,intent"
    ).fetchall()
    table = {}
    for row in rows:
        entry = table.setdefault(row["course_id"], {"confirmed": 0, "pending": 0})
        entry[row["intent"]] = row["n"]
    return table


def legacy_table(db):
    return {row["course_id"]: {"raw_hits": row["raw_hits"], "note": row["note"]}
            for row in db.execute("SELECT * FROM legacy_observations")}


def distinct_learners(db):
    return db.execute("SELECT COUNT(DISTINCT learner_id) FROM enrollment_receipts").fetchone()[0]
