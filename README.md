# 青榫学坊·数控课节找课与误词分派

学校创客教室将学员口语和拼写变体转成可预约的数控课程意图，保留待教务复核的未知词。

## 本地运行

运行环境为 Python 3.11.2。只使用标准库，SQLite 以 WAL 模式保存状态。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app deltas --limit 4
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m unittest
```

正常样例首条结果为 `cnc-demo`。异常样例命令报告结构化输入错误。

## 报名回执与工位加位

回执按 `(学员, 课程, 意向)` 去重，重复搜索、晚到回执和同键重试都不重复计数；旧观测的搜索次数只留痕、不参与排序。
4 个新工位先接住确认学员，再覆盖待确认意向，每一席都带可复核依据。

```sh
python3 -m app --role editor --actor desk enroll examples/enrollment.json --key enroll-1
python3 -m app --role editor --actor desk legacy examples/legacy-observation.json
python3 -m app --role editor --actor desk seat-report --seats 4
python3 -m app --role publisher --actor pub commit-seats examples/commit-seats.json --key seats-1
python3 -m app --role publisher --actor pub allocations
# 演练换版失败保留旧版课册（generation 不变，审计留 switchover-failed）
python3 -m app --role publisher --actor pub switch-version examples/switch-fail.json --key sw-1 --inject-failure
# 20 万回执重跑基准：p95 ≤ 800ms、峰值内存 ≤ 256MiB
python3 -I scripts/bench_enrollment.py
```


## 业务流程

- 09:00 教务导入数控基础与演示课节
- 09:10 搜索拼错的 cncc 并提取年龄和日期
- 09:15 禁止低龄或前置课未达标的学生进入实操课节
- 09:20 对未知设备叫法建一条待审词
- 09:35 审核员将待审词重定向到标准词，查询重新命中课程

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。
