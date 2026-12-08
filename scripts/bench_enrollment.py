#!/usr/bin/env python3
"""20 万报名回执重跑基准。

验证三件事：
1. 20 万条回执（含重复搜索、晚到回执、重试）去重摄入的吞吐与峰值内存；
2. 报表接口的 p95 耗时不超过 800 毫秒；
3. 峰值内存不超过 256 MiB。

数据在独立临时目录生成，脚本本身不放在数据目录，避免解释器从数据目录加载代码。
用 python3 -I 运行以隔离站点包与当前目录。
"""
import argparse
import json
import os
import resource
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.access import Actor  # noqa: E402
from app.service import CatalogService  # noqa: E402

EDITOR = Actor("bench-editor", "editor")
PUBLISHER = Actor("bench-publisher", "publisher")
COURSES = ("cnc-wood", "cnc-demo", "cnc-fixture")
BATCH = 2000


def percentile(samples, pct):
    ordered = sorted(samples)
    index = min(len(ordered) - 1, int(round((pct / 100) * len(ordered))) - 1)
    return ordered[max(index, 0)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--receipts", type=int, default=200_000)
    parser.add_argument("--report-calls", type=int, default=300)
    args = parser.parse_args()

    workdir = tempfile.mkdtemp(prefix="enroll-bench-")
    database = Path(workdir) / "catalog.sqlite3"
    service = CatalogService(database)
    service.seed()

    # 构造 20 万回执：前 80% 为分散的不同学员，后 20% 制造重复搜索/晚到/重试，
    # 因此真实不同 (学员,课程,意向) 数显著小于回执总数。
    total = args.receipts
    distinct = int(total * 0.8)
    receipts = []
    for i in range(distinct):
        course = COURSES[i % len(COURSES)]
        intent = "pending" if course == "cnc-fixture" and i % 7 == 0 else "confirmed"
        receipts.append({"learner_id": f"learner-{i}", "course_id": course,
                         "intent": intent, "observed_at": "2026-12-08T09:00:00"})
    # 重复：同一批学员的回执反复出现（模拟反复搜索与晚到重发）。
    for i in range(total - distinct):
        source = i % distinct
        receipts.append({"learner_id": f"learner-{source}",
                         "course_id": COURSES[source % len(COURSES)],
                         "intent": "confirmed", "observed_at": "2026-12-08T10:00:00"})

    started = time.perf_counter()
    sent = duplicated = 0
    key_counter = 0
    for offset in range(0, total, BATCH):
        key_counter += 1
        chunk = receipts[offset:offset + BATCH]
        result = service.ingest_enrollment(EDITOR, {"receipts": chunk}, f"bench-{key_counter}")
        sent += result["inserted"]
        duplicated += result["duplicated"]
    ingest_seconds = time.perf_counter() - started

    # 报表延迟采样：p95 必须 <= 800ms。
    samples = []
    for _ in range(args.report_calls):
        begin = time.perf_counter()
        report = service.seat_report(EDITOR, 4)
        samples.append((time.perf_counter() - begin) * 1000)
    p95 = percentile(samples, 95)
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # Linux 下单位 KiB
    peak_mib = peak_kb / 1024

    summary = {
        "receipts_total": total,
        "distinct_inserted": sent,
        "duplicates_skipped": duplicated,
        "ingest_seconds": round(ingest_seconds, 3),
        "throughput_receipts_per_second": round(total / ingest_seconds),
        "report_p95_ms": round(p95, 2),
        "report_p95_limit_ms": 800,
        "report_p95_ok": p95 <= 800,
        "peak_memory_mib": round(peak_mib, 1),
        "peak_memory_limit_mib": 256,
        "peak_memory_ok": peak_mib <= 256,
        "courses": [(c["course_id"], c["confirmed_learners"], c["pending_learners"],
                     c["seats_added"]) for c in report["courses"]],
        "database_bytes": os.path.getsize(database),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["report_p95_ok"] and summary["peak_memory_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
