"""4 个新工位的确定性分配。

规则（可复核、可重放）：
1. 先接住确认学员，再考虑待确认意向，两层绝不混排：确认学员全部落座前，不投待确认。
2. 同一层级内按去重后的学员需求人数降序确定课程优先级；人数相同按课程 ID 升序，
   因此任何重跑都得到完全一致的结果。
3. 层级内逐轮广度优先：每一轮按优先级给仍有该层缺口的课程各 1 席，再进入下一轮。
   这保证人数少的真实确认学员（如夹具仅 1 名确认）在某门课拿第 2 席之前先被接住，
   也避免单门课独占全部新工位；待确认意向不会被丢弃，而是进入未覆盖缺口列表。
4. 旧观测（如夹具被重复搜索 20 次而排第一）只作留痕，不参与排序，报表写明否决理由。
"""
from app.jsoncodec import integer

CONFIRMED = "confirmed"
PENDING = "pending"


def _ordered_courses(demand):
    """确认人数降序、待确认降序、课程 ID 升序的确定性顺序。"""
    return sorted(demand, key=lambda course: (
        -demand[course].get(CONFIRMED, 0),
        -demand[course].get(PENDING, 0),
        course,
    ))


def plan(demand, seats, legacy=None):
    """返回每课加位建议与完整的可复核分配过程。

    demand: {course_id: {"confirmed": int, "pending": int}}
    seats: 可用新工位总数
    legacy: {course_id: {"raw_hits": int, "note": str}} 旧观测，仅留痕
    """
    seats = integer(seats, "seats", 1, 100_000)
    if not isinstance(demand, dict) or not demand:
        raise ValueError("demand 须为至少一门课程的需求映射")
    remaining = {course: {CONFIRMED: int(numbers.get(CONFIRMED, 0)),
                          PENDING: int(numbers.get(PENDING, 0))}
                 for course, numbers in demand.items()}
    if any(n < 0 for numbers in remaining.values() for n in numbers.values()):
        raise ValueError("需求人数不能为负")

    order = _ordered_courses(remaining)
    legacy = legacy or {}
    legacy_rank = sorted(legacy, key=lambda c: (-legacy[c]["raw_hits"], c))
    steps = []
    awarded = {course: 0 for course in remaining}
    pool = seats

    # 第一轮：只满足确认学员缺口（逐轮广度优先）。
    pool = _fill(remaining, awarded, steps, pool, order, CONFIRMED, legacy_rank)
    # 第二轮：确认学员已全部接住后，余下席位才覆盖待确认意向。
    pool = _fill(remaining, awarded, steps, pool, order, PENDING, legacy_rank)

    lines = []
    for course in order:
        confirmed = demand[course].get(CONFIRMED, 0)
        pending = demand[course].get(PENDING, 0)
        basis = ("confirmed-first: 确认 %d 人、待确认 %d 人，按去重学员数排序"
                 % (confirmed, pending))
        if course in legacy_rank:
            basis += ("；旧观测按搜索次数排第 %d 位（%d 次）被否决，重复搜索不计需求"
                      % (legacy_rank.index(course) + 1, legacy[course]["raw_hits"]))
        lines.append({"course_id": course, "seats_added": awarded[course],
                      "rank_basis": basis,
                      "rationale": _rationale(remaining[course], awarded[course])})
    return {
        "seats_available": seats,
        "seats_allocated": sum(awarded.values()),
        "seats_unused": pool,
        "order_rule": "先确认后待确认；同层按去重学员人数降序、课程 ID 升序，逐轮每课至多一席",
        "legacy_rank_ignored": [
            {"course_id": course, "raw_hits": legacy[course]["raw_hits"],
             "note": legacy[course]["note"],
             "ignored_reason": "按搜索次数而非不同学员计数，重复搜索抬高了表面需求"}
            for course in legacy_rank
        ],
        "courses": lines,
        "steps": steps,
        "unmet": [
            {"course_id": course, "confirmed_gap": remaining[course][CONFIRMED],
             "pending_gap": remaining[course][PENDING]}
            for course in order
            if remaining[course][CONFIRMED] or remaining[course][PENDING]
        ],
    }


def _fill(remaining, awarded, steps, pool, order, layer, legacy_rank):
    # 逐轮扫描：每轮给仍有该层缺口的课程各 1 席，直到席位用完或缺口清零。
    progressed = True
    while pool > 0 and progressed:
        progressed = False
        for course in order:
            if pool <= 0:
                break
            if remaining[course][layer] <= 0:
                continue
            remaining[course][layer] -= 1
            awarded[course] += 1
            pool -= 1
            progressed = True
            steps.append({
                "seat_no": sum(awarded.values()), "course_id": course, "layer": layer,
                "reason": ("确认学员优先" if layer == CONFIRMED else "确认已接住，覆盖待确认意向"),
                "legacy_rank_at_then": (legacy_rank.index(course) + 1 if course in legacy_rank else None),
            })
    return pool


def _rationale(remaining, awarded):
    parts = [f"加位 {awarded} 席"]
    if remaining[CONFIRMED] == 0 and remaining[PENDING] == 0:
        parts.append("现有确认与待确认意向均已接住")
    if remaining[CONFIRMED]:
        parts.append(f"仍缺确认席位 {remaining[CONFIRMED]}")
    if remaining[PENDING]:
        parts.append(f"待确认意向尚余 {remaining[PENDING]} 人未覆盖")
    return "；".join(parts)
