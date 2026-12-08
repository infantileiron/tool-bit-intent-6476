import argparse
import os

from app.domain.contracts import PROFILE


def parser():
    root = argparse.ArgumentParser(prog="python3 -m app", description=PROFILE["summary"])
    root.add_argument("--db", default=os.environ.get("CATALOG_DB", "data/catalog.sqlite3"),
                      help="SQLite state file")
    root.add_argument("--actor", default="local-operator")
    root.add_argument("--role", choices=("editor", "publisher", "viewer"), default="publisher")
    commands = root.add_subparsers(dest="command", required=True)
    for name, help_text in {
        "seed": "Load the local sample data", "profile": "Print fields and operation names",
        "demo": "Run the sample catalog and query cases", "status": "Check database and active generation",
        "releases": "Inspect release and policy history",
    }.items():
        commands.add_parser(name, help=help_text)
    search = commands.add_parser("search", help="Run a query from JSON")
    search.add_argument("input")
    search.add_argument("--observe", action="store_true")
    preview = commands.add_parser("preview", help="Preview a staged policy on a draft snapshot")
    preview.add_argument("input")
    for name in ("ingest", "stage", "publish", "rollback", "operate"):
        edit = commands.add_parser(name, help="Apply a versioned JSON change")
        edit.add_argument("input")
        edit.add_argument("--key", required=True, help="Retry key, unique per actor")
    responses = commands.add_parser("feedback", help="Record feedback on a visible result")
    responses.add_argument("input")
    enroll = commands.add_parser("enroll", help="Ingest a batch of deduplicated enrollment receipts")
    enroll.add_argument("input")
    enroll.add_argument("--key", required=True, help="Retry key, unique per actor")
    legacy = commands.add_parser("legacy", help="Record a polluted legacy observation for audit only")
    legacy.add_argument("input")
    report = commands.add_parser("seat-report", help="Per-course confirmed/pending counts and seat advice")
    report.add_argument("--seats", type=int, default=4)
    commit = commands.add_parser("commit-seats", help="Persist an auditable seat allocation")
    commit.add_argument("input")
    commit.add_argument("--key", required=True, help="Retry key, unique per actor")
    commands.add_parser("allocations", help="List persisted seat allocations")
    switch = commands.add_parser("switch-version", help="Rehearse an atomic catalog version switch")
    switch.add_argument("input")
    switch.add_argument("--key", required=True, help="Retry key, unique per actor")
    switch.add_argument("--inject-failure", action="store_true", help="Force a failed switch to prove rollback")
    metrics = commands.add_parser("measurements", help="Read indicators for a released version")
    metrics.add_argument("generation", type=int)
    changes = commands.add_parser("deltas", help="Page through staged change metadata")
    changes.add_argument("--after", type=int, default=0)
    changes.add_argument("--ceiling", type=int)
    changes.add_argument("--limit", type=int, default=25)
    events = commands.add_parser("audit", help="Read the mutation trail")
    events.add_argument("--after", type=int, default=0)
    serve = commands.add_parser("serve", help="Start the standard-library HTTP service")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=8000, type=int)
    serve.add_argument("--seed", action="store_true")
    return root
