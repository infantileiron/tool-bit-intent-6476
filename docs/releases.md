# 变更发布

导入采用按记录单调递增的序列号。同序列重放只允许内容完全相同。撤回使用 withdrawn=true。
把一页的 ceiling 和返回的 after 带到下一页，可以稳定遍历一次相同的草稿输入区间。

线上返回 generation、revision 和 snapshot，可复核实际使用的发布、策略和文档快照。
预览在同一事务上读取草稿输入和策略。发布可以比较 expected_high_water、expected_checksum 或 expected_preview_checksum。
同时指定 examples 和 require_match=true 时，发布要求每条业务样例命中预期首条结果。
发生写竞争时，先读当前发布，再由操作人决定是否重新提交。

回滚使用目标历史版本的成员范围，在里面使用现行记录和现行策略。已撤回的数据继续保持撤回。

可观察查询把命中结果挂到当时的 generation。回执只接受实际曝光的条目及同一身份，重复事件计一次。

如果导入草稿或回滚后的在线成员范围与输入不一致，业务操作返回版本冲突。发布员明确发布后，业务操作才会继续。

## 换版与报名加位

换版（`switch-version`）复用同一套 CAS 与原子发布：在一个写事务内完成策略/快照预检并把 live 指针切到新 generation。
预检不通过或显式 `inject_failure` 时，事务整体回滚，release_documents 与 live 均不变，旧版课册继续在线；
失败由独立事务写入 `switchover-failed` 审计，避免回滚把审计也带走。同 Idempotency-Key 重放读回原结果，不产生重复版本。

报名回执按 `(learner_id, course_id, intent)` 唯一去重，晚到回执与重试命中 `INSERT OR IGNORE` 不会重复计数。
工位加位报表只读去重后的数据：确认层优先于待确认层，同层按去重人数降序、课程 ID 升序逐轮分配，
每一席都在 `steps` 留痕；旧观测的搜索次数排名只作对照，不参与分配。提交后写入 `seat_allocations` 与审计，可事后复核。

20 万回执重跑基准见 `scripts/bench_enrollment.py`（用 `python3 -I` 运行）：报表 p95 与峰值内存阈值分别为
800 毫秒与 256 MiB，基准输出同时给出实测值与是否达标。

