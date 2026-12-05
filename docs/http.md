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
| GET | /v1/audit | after |
| GET | /v1/measurements | generation |

## 换规则回放

`/v1/operate` 的业务命令里有一组换手套推荐规则前的对比命令，全部用同一批客人的当时手寸、查询时间和同一版库存回放：

- `record_trial`：payload 为 `customer`、`glove`、`fit`（`true`/`false`/`null`，`null` 表示试过但无结论）。追加写入，晚到的补记也计入。
- `compare_rules`：payload 为 `base_revision`、`candidate_revision`、`members`（每项含 `customer` 和带 `minute` 的 `query`），以及可选的 `generation`（缺省为当前发布）。返回 `counts`（win/loss/tie/unknown）和逐客 `cases`。
- `sign_comparison`：与 `compare_rules` 相同入参，可选 `expected_counts`，签下时试戴高位被固定。`expected_counts` 与当前计数不符时返回 409。
- `verify_comparison`：payload 为 `comparison_id`，按签下时试戴高位原样重现；另附含补记的最新计数与 `invalidated_at`。

判定口径：首选相同算平；换款时两款都试过才比较；新款合脚而旧款不合脚记为赢，反之记负；缺手寸、缺首选或未试戴/缺结论记为未知。补记若改变赢/负/未知计数，已签结论标记 `invalidated`，重算并重新签署前发布该规则返回 409。

变更请求需指定 Idempotency-Key。同账号使用相同键重放内容会读回原结果。换内容须换键。
输入错误、未授权、版本冲突分别返回 400、401/403、409。错误响应带 error 和 message。
