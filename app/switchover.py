"""课册换版演练：在同一事务里先预检，失败则整体回滚，旧版课册保持在线。

复用 releases 的原子发布与 CAS：
- 预检通过才提交发布，live 指针在单条语句内切到新 generation；
- 预检失败（或调用方注入故障）时事务回滚，release_documents/live 均不变，
  旧版课册继续可用，事后可凭 generation 与 checksum 复核。
"""
from app import policies, release_checks, releases
from app.errors import BusinessError
from app.jsoncodec import integer, object_value


def rehearse(db, actor, body, inject_failure=False):
    body = object_value(body)
    before = releases.active(db)
    if before is None:
        raise BusinessError("Publish a catalog before switching versions")
    revision = integer(body.get("revision"), "revision", 1)
    expected = integer(body.get("expected_generation"), "expected_generation")
    # 先走与正式发布相同的严格预检；任何冲突都会在这里抛出，事务由上层回滚。
    staged = release_checks._draft(
        actor, before["generation"], revision, policies.get(db, revision),
        release_checks._snapshot(db), body.get("examples"))
    if inject_failure or body.get("inject_failure"):
        # 模拟换版写入阶段故障：抛出后事务回滚，旧版原样保留。
        raise BusinessError("Injected switchover failure; old catalog retained")
    new = releases.publish(db, revision, expected, actor.name, reason="switchover")
    return {"before_generation": before["generation"], "after_generation": new["generation"],
            "switched": new["generation"] != before["generation"],
            "preview_checksum": staged["preview_checksum"], "old_checksum": before["checksum"]}
