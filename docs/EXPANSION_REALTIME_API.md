# ERP 扩展实时刷新 API

Batch 7 提供同源刷新订阅和断点恢复。读取总览、钻取和导出仍走 [Batch 3 报告契约](EXPANSION_REPORTS_API.md)。事件只通知客户端重新读取授权快照。库存、审批、账务和财务截止日沿用各自原生流程。

## 订阅与回读

向 `POST /api/business/v1/realtime/subscriptions` 发送 JSON。原生入口使用 ERPNext 登录会话与 `X-Frappe-CSRF-Token`，合成入口使用当次运行的 `Authorization: Bearer <token>`。前端请求使用当前站点的 Origin。服务在每次请求及等待结束后检查权限。

```json
{
  "metric": "warehouse.movements",
  "scope": { "company": "C1", "warehouse": "WH-A" }
}
```

范围必须为来源的完整权限维度。库存流水要求公司和仓库。合成销售订单另要求客户。如需刷新多个授权范围，分别持有游标。初次请求立即返回 `ready`。随后按原指标和范围传回响应中的游标，附上 `after`。续读默认等待最多 1,000 毫秒，可用整数 `wait_ms` 指定 0–1,000 毫秒。等待返回后可继续续读，同一面板每个范围保持最多一个在途请求，页面隐藏时暂停续读。

```json
{
  "data": {
    "state": "refresh",
    "cursor": "<opaque>",
    "poll_after_seconds": 30,
    "stale_after_seconds": 60
  }
}
```

| 状态 | 客户端动作 |
|---|---|
| `ready` | 保存新基线游标，再向 `POST /api/business/v1/reports/query` 请求新总览。 |
| `refresh` | 合并已收到的刷新信号，按原筛选重新请求总览。 |
| `idle` | 保存游标并继续等待，不发起即时快照查询。 |
| `resync` | 保留返回的新游标，重新取完整快照。事件保留窗口可能已跨过旧位置。 |

重新取总览沿用面板选中的指标、筛选和日期，省略旧 `snapshot_id`。钻取及导出改用新总览返回的 ID。恢复网络时先恢复或重新建立订阅，再主动读取新快照，避免游标与快照之间的空窗。快照请求成功后才把游标记为已处理。即使连接健康，也每 30 秒受控确认一次数据，以发现漏通知。请求失败时按相同节奏重试快照，持续 60 秒未连续确认数据时展示延迟状态。最近成功响应的确认时间、源更新时间和快照生成时间分别显示。财务面板按原报表生成时间更新。

- `400` 表示指标、范围、等待参数或游标格式无效。
- `401` 表示会话未授权，清除受权快照及游标。
- `403` 表示来源、权限或游标绑定校验失败。立即清除该范围的快照。仅当收到 `REALTIME_CURSOR_SCOPE_CHANGED` 且仍需该范围时，无游标重新订阅，再回读获准快照。
- `404` 表示扩展开关或该指标的事件来源未启用。报告本身的可用性见 Batch 3 契约。
- `503` 表示队列或相关数据不可用，按 30 秒间隔受控取样。回读报告返回拒绝时清除旧数据。

## 隔离站与合成入口

| 环境 | 事件来源 | 订阅与恢复 |
|---|---|---|
| 独立合成服务 | `sales_order` 和 `stock_ledger` 夹具。内部生产器在同一 SQLite 事务保存事实、事件身份及 Outbox。 | 从提交后的队列读取同范围信号，重复事件 ID 和重复版本不追加，旧版本不覆盖当前状态。事务回滚不会产生事实或信号。保留最近 128 条信号，游标过旧时回读全量快照。 |
| Batch 1 隔离站 | ERPNext `Stock Ledger Entry` 原生插入钩子。提交后确认流水仍存在，再写站点和范围隔离的 Redis 流。 | 根据原生角色、报表权限、公司、仓库、流水行权限和登录会话控制长轮询。Redis 保留每个范围 128 条信号，遗漏以新报告快照补齐。 |

扩展订阅采用最长一秒的 HTTP 长轮询。原生 Socket.IO 连接继续走 ERPNext 原有认证与来源检查，门禁独立验证其正常登录、匿名拒绝和异源拒绝。原生的销售、渠道和财务实时投影仍待各自数据源接入。

```sh
python3.11 scripts/phase0-pilot-api.py --reports-actor sales --realtime-db /tmp/erp-b7-sales.sqlite3
python3.11 scripts/validate-expansion-realtime.py synthetic
python3 scripts/validate-expansion-batch.py --batch 7
```

合成库只用于本地夹具，服务启动生成临时会话凭据。手工启动后可订阅和取快照，事件生产由验证入口在隔离文件中执行。门禁复用 Batch 1 Compose 站点，加载 Batch 3、4 和 7 覆盖配置，将实际环回 Origin 写入后端配置。实时开关只在覆盖配置启用。客户端入口和实测延迟见 [Batch 7 证据](../phase0/evidence/erp-expansion/batch-7.json)。性能采样覆盖合成订单与库存的事务提交、订阅通知、授权快照和钻取响应。面板接线及浏览器可见时延由 Batch 8 验证。
