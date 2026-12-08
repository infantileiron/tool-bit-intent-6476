"""工位加位报表：按课列出确认人数、未确认人数与加位建议。

报表只读去重后的 enrollment_receipts，并把旧观测的污染显式留痕，
确保"重复搜同课不抬需求"可被复核。
"""
from app import allocation, enrollment, journal
from app.jsoncodec import integer


def build_report(db, seats):
    seats = integer(seats, "seats", 1, 100_000)
    demand = enrollment.demand_by_course(db)
    legacy = enrollment.legacy_table(db)
    if not demand:
        return {"seats_available": seats, "courses": [], "steps": [],
                "note": "尚无去重后的报名回执"}
    result = allocation.plan(demand, seats, legacy)
    result["distinct_learners"] = enrollment.distinct_learners(db)
    result["counting_rule"] = "按不同学员计数；同一学员重复搜索、晚到回执和重试均只计一次"
    result["courses"] = [
        {**line,
         "confirmed_learners": demand[line["course_id"]].get("confirmed", 0),
         "pending_learners": demand[line["course_id"]].get("pending", 0)}
        for line in result["courses"]
    ]
    return result


def save_allocation(db, actor, report):
    """把一次分配落库留痕，返回分配单号，供事后复核。"""
    rows = [(line["course_id"], line["seats_added"], line["rank_basis"], line["rationale"])
            for line in report["courses"] if line["seats_added"]]
    number = db.execute("SELECT COALESCE(MAX(allocation_no),0)+1 FROM seat_allocations").fetchone()[0]
    db.executemany(
        "INSERT INTO seat_allocations(allocation_no,course_id,seats,rank_basis,rationale) "
        "VALUES (?,?,?,?,?)",
        [(number, *row) for row in rows],
    )
    journal.append(db, actor, "seat-allocation", None,
                   {"allocation_no": number, "report": report})
    return number


def saved_allocations(db):
    return [{"allocation_no": row["allocation_no"], "course_id": row["course_id"],
             "seats": row["seats"], "rank_basis": row["rank_basis"], "rationale": row["rationale"]}
            for row in db.execute("SELECT * FROM seat_allocations ORDER BY allocation_no, course_id")]
