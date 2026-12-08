# HTTP 字段

启动前设置 CATALOG_VIEWER_TOKEN、CATALOG_EDITOR_TOKEN 和 CATALOG_PUBLISHER_TOKEN，三个值须各不相同且至少 24 字符。
通过 Authorization: Bearer … 传递凭据。服务监听回环地址时，可直接从同机调用。各角色可用 CATALOG_<ROLE>_ACTOR 绑定稳定业务账号。

| 方法 | 路径 | 输入或作用 |
|---|---|---|
| GET | /healthz | 运行时版本、SQLite 日志模式和当前发布 |
| GET | /v1/profile | 项目场景、查询样例和操作名称 |
| POST | /v1/search | query 对象和可选 observe 布尔值，记录曝光后返回 impression_id |
| POST | /v1/feedback | impression_id、item_id、event |
| GET | /v1/deltas | after、ceiling、limit，游标页只含变更元数据 |
| GET | /v1/releases | 版本、策略摘要和草稿状态 |
| POST | /v1/preview | revision、可选 examples 数组 |
| POST | /v1/ingest | 一个或多个具备 id 和单调 sequence 的 events |
| POST | /v1/stage | policy 对象 |
| POST | /v1/publish | revision、expected_generation、可选校验字段 |
| POST | /v1/rollback | expected_generation、target_generation |
| POST | /v1/operate | command、payload、expected_generation |
| POST | /v1/enroll | 一批报名回执 receipts（learner_id、course_id、intent、observed_at），按 (学员,课程,意向) 去重 |
| POST | /v1/legacy | 旧观测 course_id、raw_hits、note，仅留痕比对，不参与正式计数 |
| GET | /v1/seat-report?seats=4 | 按课列出确认/待确认人数、加位建议与逐步分配依据 |
| POST | /v1/commit-seats | seats，落库一次可复核的工位分配留痕 |
| GET | /v1/allocations | 历次已落库的工位分配与排序依据 |
| POST | /v1/switch-version | revision、expected_generation，可带 inject_failure 演练换版失败回滚 |
| GET | /v1/audit | after |
| GET | /v1/measurements | generation |

变更请求需指定 Idempotency-Key。同账号使用相同键重放内容会读回原结果。换内容须换键。
输入错误、未授权、版本冲突分别返回 400、401/403、409。错误响应带 error 和 message。

## 报名计数与加位规则

- 回执以 `(learner_id, course_id, intent)` 为业务主键：同一学员重复搜索、晚到回执和同键重试都落到同一行，
  报表按不同学员计数，重复搜索不会抬高需求。`intent` 仅允许 `confirmed` 或 `pending`。
- 旧观测（如把搜索次数当需求）通过 `/v1/legacy` 单独留痕，报表在 `legacy_rank_ignored` 中显式标注否决理由，
  绝不并入正式计数，因此"夹具被反复搜 20 次排第一"不会让确认学员无位。
- 加位先接住确认学员、再覆盖待确认意向；同层按去重学员人数降序、课程 ID 升序，逐轮每课至多一席，
  全过程写入 `steps`，落库后可在 `/v1/allocations` 与 `/v1/audit` 复核。
- 换版在单事务内预检并原子切换 live 指针；预检失败或注入故障时事务回滚，旧版课册保持在线，
  失败事件以 `switchover-failed` 留痕，可凭 generation 与 checksum 复核。

