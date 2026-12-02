# ERP 扩展报告查询 API

目前在独立合成服务和 Batch 1 隔离站提供 `POST /api/business/v1/reports/query`。接口按 [指标注册表](../phase0/expansion/metrics.registry.json) 运行，时间、权限与计算口径见 [指标与权限契约](EXPANSION_METRICS.md)。

## 初次请求和快照回读

初次请求默认执行 `summary`。可提交两个含首尾的业务日期和来源支持的维度筛选。日期必须成对提供。省略日期时，合成服务采用固定样例窗口，原生库存流水采用上海业务日的最近七天。窗口用于期间类指标，截止类指标依据快照元数据中的截止时点。

```json
{
  "metric": "warehouse.movements",
  "from_date": "2026-10-02",
  "to_date": "2026-10-03",
  "filters": { "company": "C1", "warehouse": "WH-A", "item": "S-BOLT" },
  "limit": 1
}
```

筛选键来自该来源的权限维度。订单、出入库、库存和流水另支持 `item`，渠道可售支持 `sku`。响应置于 `data`。标量指标的 `value` 为十进制字符串，分组指标以 `[{ "dimensions": { ... }, "value": "..." }]` 返回。汇总型总览使用 `value`，列表型总览使用 `rows`。明细行稳定排序，每行有 `id` 和该指标可读字段。响应的 `snapshot` 含 `snapshot_id`、指标及口径版本、来源、计量类型、原筛选、日期区间、业务时区、数据时点和生成时间。在原生数据上，`source_updated_at` 为本次读取确认时点。

回读时传入同一个 `metric`、`snapshot_id` 及所需操作。

| 操作 | 返回内容 |
|---|---|
| `summary` | 复用快照的总览 |
| `drill` | 同一快照的授权贡献行及汇总值 |
| `export` | 可下载保存的 JSON，包含原汇总、全量授权行与快照元数据 |

总览和钻取每页默认 50 行，上限 200 行。后续请求用返回的 `next_cursor` 和原分页大小，末页的游标为 `null`。回读沿用原筛选与日期。导出无分页参数，须有独立导出权限。原生适配超过 5,000 行时返回来源不可用，可缩小日期或筛选范围重新查询。

## 状态

| HTTP | 状态 | 客户端行为 |
|---|---|---|
| 200 | `ok` | 用精确字符串显示数值，零库存为有效值。 |
| 200 | `empty` | 表示已授权的范围内无匹配行。 |
| 200 | `delayed` | 可使用已有快照，展示 `SOURCE_REFRESH_UNCONFIRMED`。 |
| 200 | `pending_confirmation` | 值为空，展示口径或数据待确认原因。 |
| 403 | `no_permission` | 值、行和快照均为空。收到 `SNAPSHOT_REFRESH_REQUIRED` 时重新请求总览。 |
| 503 | `source_unavailable` | 展示 `SOURCE_UNCONFIRMED` 并提供重试。 |
| 400 | `INVALID_REPORT_QUERY` | 校正指标、日期、筛选或分页参数。 |
| 401 / 404 | `UNAUTHORIZED` / `REPORTS_DISABLED` | 建立会话或核对环境内的报告开关。 |

每次请求使用当时的身份及授权。聚合前检查角色、操作、字段及其依赖、行范围和筛选。缓存区分站点、身份、完整授权指纹和注册表口径，快照有效期 15 分钟。缺失、过期、权限收窄或口径变动后的快照均要求刷新。金额依据规范化事实的精确十进制字符串计算，分币种保留原精度。数量分单位展示。

## 合成入口

```sh
python3.11 scripts/phase0-pilot-api.py --reports-actor warehouse
```

服务监听 `http://127.0.0.1:8093`，同一进程继续提供 W6 合成入口。新增报告查询使用启动时生成的临时 `Authorization: Bearer <token>`，由服务端为该运行选择固定岗位。可重启选择 `management`、`sales`、`purchase`、`warehouse`、`finance` 或 `channel_operator`。合成读取端口消费现成的规范化事实。渠道修订、可售换算、同步与真实源数据投影由对应后续批次接入。

## 原生入口

门禁为 Batch 1 的既有 Compose 项目加载 [Batch 3 覆盖配置](../phase0/expansion/compose.batch-3.yaml)。使用该站点的原生系统登录会话与 `X-Frappe-CSRF-Token`，地址以 [Batch 3 证据](../phase0/evidence/erp-expansion/batch-3.json) 中的 `environment.base_url` 为准。

原生接入指标为 `warehouse.movements`。适配器先检查原生 Stock Ledger 报表、Stock Ledger Entry 的读取与字段权限，并取站点合成仓库配置和当前原生 User Permission 的交集。事实由当前用户上下文的 Frappe `get_list` 读取，仓库、日期和取消状态在来源查询时施加。单据引用字段遵循库存流水读取权限，打开原生源单时沿用该单据的读取权限。读取结果以原生合成报表和固定调拨夹具交叉验证。

原生查询读取当前可见的未取消库存流水，可按过账业务日期回看。缓存回读前重查贡献行的原生可见性，无法重新确认时按权限拒绝或来源不可用处理。历史权限、撤销前交易状态和长期历史快照需另有可重建来源。Q4 岗位映射和 Q6 财务指标继续等待业务确认。本批原生入口使用单独的合成仓库范围配置。

```sh
python3 scripts/validate-expansion-batch.py --batch 3
```
