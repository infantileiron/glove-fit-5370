# 冻岭借具点·冬攀租赁手套尺寸建议

冻岭 11 人借具点在试戴前按掌围和手长推荐候选。库存源陈旧时柜员还会收到旧型号，新版手寸字段与老称量台并行，需要验证兼容和默认口径后再启用。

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

正常样例首条结果为 `GF-101`。异常样例结果为空或需澄清。

## 业务流程

- 07:40 柜台接收新一批 glove_fit_feed.json 实测掌围和全长。
- 07:50 老量台按 palm_cm 和 hand_cm 查询推荐次序。
- 08:00 试启新版毫米字段，检查别名换算和默认内衬厚度。
- 08:10 把 08:00 前已过时段的供货快照移出线上候选。
- 08:20 新称量台采同一只手的掌围 198 毫米与手长 185 毫米，复核交给柜员。
- 08:30 现场试戴记录版型和偏差；操作员据此决定租借手套尺寸。

## 换规则前的对比

启用新首选规则前，用同一批客人的当时手寸、查询时间和同一发布库存回放 `base_revision` 与 `candidate_revision`。判定口径与 `record_trial`、`compare_rules`、`sign_comparison`、`verify_comparison` 四个业务命令见 [HTTP 字段](docs/http.md)。签下的结论可按试戴高位原样重现；晚到的补记若改变赢/负/未知计数会让旧结论失效，重新签署前暂缓启用新规则。

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。
