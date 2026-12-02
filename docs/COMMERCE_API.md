# 电商管理 Business API v1

Batch 9 提供合成电商订单的回读、人工复核及版本化存储。Batch 10 增加渠道目录发布、SKU 映射及授权客户的报价和可售快照。Batch 11 开放合成订单接收和待复核异常。在 DEC-018 的单客户部署中，公司继续表示业务账套，仓库表示操作范围。依照 DEC-022，渠道配置、订单快照和状态由电商模块持有，库存、审批、税务、款项及原生单据由 ERPNext 管理。W6 采购入库和销售出库草稿使用原有接口。 [DEC-018、DEC-022](DECISIONS.md) · [W6 契约](BUSINESS_API_W6.md)

## 启用与迁移

在已验收的 Batch 1 隔离 Compose 项目上叠加 `phase0/expansion/compose.batch-9.yaml`，沿用此前的扩展配置。将 `ERP_EXPANSION_COMMERCE_ORIGIN` 设为隔离站实际 loopback 地址。门禁从 Batch 1 和 Batch 8 的证据读取项目、镜像与站点，核对现有卷，并运行以下管理命令。

```text
bench --site frontend execute hardware_erp.commerce.native.migrate
bench --site frontend execute hardware_erp.commerce.native.seed_synthetic
python3 scripts/validate-expansion-batch.py --batch 13
```

前两条在隔离项目的 backend 容器中执行，第三条在仓库根目录执行。数据库位于站点卷 `sites/frontend/private/commerce/commerce-v1.sqlite3`。迁移在独占写事务中处理 `PRAGMA user_version`，重复执行返回空应用列表。迁移 `002.ddl` 在原站点卷上增加目录策略、客户与仓库授权以及发布操作回执。迁移 `003.ddl` 增加接单凭据、行快照、重试关联与冲突审计，保留历史订单。夹具按各自键增量插入，保留已存在记录、发布设置和复核结果。未迁移的请求返回 503。默认关闭预览，停用时移除 Batch 9 overlay 并重建隔离 backend。存储随站点卷保留。确认备份恢复与保留周期属于 Batch 17。

夹具使用原生启用的 CNY 销售价目表 `Standard Selling`，并为两个 B2B 客户分别绑定主仓和副仓。夹具含一个内部 B2B 渠道 `synthetic-b2b`、一个模拟外部渠道 `synthetic-external`、两个仓库和两个合成客户。客户会话关联源于服务端夹具中的账户绑定，验收脚本临时创建并清除对应网站测试账户。

## 版本接口

所有路径以 `/api/business/v1/commerce` 开头，响应为 `{"data": ...}` 或 `{"error":{"code":"...","message":"...","issues":[]}}`。请求使用同源 ERPNext 会话。写请求须含 `X-Frappe-CSRF-Token`、`Content-Type: application/json` 和 `Idempotency-Key`。所有响应禁止缓存。

| 方法与相对路径 | 返回与范围 |
|---|---|
| GET `/channels` | `{channels}`。授权销售或管理岗位的渠道 ID、种类、名称、启停、公司及其授权仓库列表 |
| GET `/orders?after=…&limit=50` | `{orders,next_after}`。按不透明 ID 排序，`limit` 取 1–100。每页按当前授权查询，`next_after=null` 表示到达末页 |
| GET `/orders/{id}` | 同一授权范围内的订单摘要和 `lines`。摘要含当前状态、记录版本及来源和记录时间。行保留接单时的 SKU、描述、数量、单位及依权限展示的价格和商品映射快照 |
| POST `/orders/{id}/review` | 授权经理复核最新来源修订，请求为 `{"state":"confirmed","expected_version":1}` 或 `rejected`。返回事件 ID、订单 ID、状态类别、前后状态、发生时间、结果版本 |

除来源编号和来源修订外，订单有独立的内部 ID 和状态 `version`。每次合法转移将状态版本加一。同一身份和订单在权限有效时，以同一键重试同一状态、版本，返回相同事件。新请求使用新键。已失效的访问范围优先于重试回读。越权或不存在的订单使用同一 404。权限不足和越源访问返回 403，Frappe 的 CSRF 拒绝返回 400、适配层的 CSRF 拒绝返回 403。匿名回读返回 401。修订被替代、非法状态转移、过期版本和同键异内容返回 409。请求结构无效返回 400 或 422。

| 岗位 | 服务端范围 |
|---|---|
| 销售和管理 | 原生销售订单读权限，且岗位属于 Sales User、Sales Manager、System Manager 或 Administrator。复核仅允许后三类。应用当前公司、仓库和客户授权 |
| 仓储 | 具有原生出库单读权限的 Stock User 或 Stock Manager。可读取授权仓内的订单及履约字段。价格、金额、付款和客户 ID 不出现在仓储 DTO 中 |
| B2B 客户 | 仅已绑定客户的网站账号可访问自身内部 B2B 订单和当时的价格。返回客户可见的 SKU 和商品描述、数量及单位。客户接口不接受客户端提交客户或仓库范围 |
| 其他岗位 | 403 |

每次请求以会话、岗位和 Frappe User Permission 计算授权。公司、仓库和客户范围在读查询前生效，按订单 ID 回读采用同一规则。网站身份不能进入 W6 系统用户入口。该矩阵供合成验收，实际岗位与客户启用规则由 Q4 和真实渠道准入共同确认。

## 持久化与状态

| 模型 | 键与字段 |
|---|---|
| 渠道与仓库关系 | 渠道 ID 唯一，保存业务公司、渠道类别、启停和经办信息。订单和同步游标对渠道、公司、仓库组合使用外键 |
| SKU 映射 | `(channel_id, sku)` 唯一，记录商品、可空变体、销售及库存单位、换算、起订量、启停与最后修改人/时间 |
| 渠道订单 | `(channel_id, external_order_no, source_revision)` 唯一。保存客户、范围、币种、金额、四类状态和来源时间。订单行按行号保存当时的商品、价格和换算，映射缺失时商品和换算字段可空 |
| 同步游标 | 按渠道、公司、仓库、流唯一。保存不透明位置、状态、累计失败数、最近成功时间、来源时间、错误代码与更新时间/经办人 |
| 状态审计与待发事件 | 保存事件 ID、订单、结果版本、操作者、时间、轴、前后状态及重试键。与状态更新在同一事务写入待发事件。允许消费方未来按事件 ID 去重与按版本追踪。Batch 9 的待发事件尚未接入实时发布 |

金额及数量以十进制字符串保存，数量须按各自单位解释。UTC 时间使用 ISO 8601，页面业务时区按指标契约采用 Asia/Shanghai。来源时间与存储更新时间含义各自独立。 [指标契约](EXPANSION_METRICS.md)

| 类别 | 合法转移 |
|---|---|
| 订单 | `pending_review → confirmed / rejected / cancelled`，`confirmed → cancelled`。有履约动作后暂停订单取消，交给后续协调流程 |
| 支付 | `unpaid → authorized / paid / failed`，`authorized → paid / voided / failed`，`failed → unpaid`，`paid → partially_refunded / refunded`，`partially_refunded → refunded` |
| 履约 | `unfulfilled → partially_shipped / shipped / cancelled`，`partially_shipped → shipped / cancelled`。发货须有订单确认 |
| 售后 | `none → requested`，`requested → approved / rejected`，`approved → closed` |

四个状态独立保存。发货不会触发收款，售后批准也不会触发退款。已出货后的退货实物及金额记录留给后续售后流程。订单初审会记录已确认或已拒绝。Batch 12 提供独立的草稿桥接操作，Batch 13 提供履约快照和售后复核。

## Batch 10 渠道目录

| 方法与相对路径 | 返回与范围 |
|---|---|
| GET `/channels/{channel_id}/mappings?after=…&limit=25` | 授权销售或管理岗位读取映射及渠道启停，返回 `{enabled,mappings,policy,next_after}` |
| POST `/channels/{channel_id}/mappings/{sku}` | 有渠道全部仓库授权的经理新建或更新映射。请求字段为 `create`、`item_id`、`variant_id`（可为 null）、`sales_uom`、`stock_uom`、`units_per_pack`、`minimum_quantity`、`enabled` |
| POST `/channels/{channel_id}/publication` | 同一管理权限更新渠道启停，请求为 `{"enabled":true}` 或 false |
| GET `/channels/{channel_id}/catalog?after=…&limit=25` | 已绑定客户读取自己的 B2B 目录，返回 `{enabled,items,next_after}`。每个 SKU 默认按起订量计算可售 |
| GET `/channels/{channel_id}/catalog/{sku}?quantity=2` | 已绑定客户按请求包装数核对单 SKU。省略数量时使用起订量，返回 `orderable`、原因、价格和库存状态 |

分页以 SKU 排序，`limit` 取 1–25。写操作需要原会话 CSRF 和 `Idempotency-Key`。`create=true` 只可新增，已存在返回 409。`create=false` 只可更新，缺少 SKU 返回 404。同一 SKU 可在不同渠道各自维护。相同身份、渠道和重试键以相同内容重试返回原回执。复用键提交不同内容返回 409，撤销授权后使用该键重新请求仍拒绝。映射只能使用合成 P0 原生商品，变体验证原生模板关联。上架校验销售属性、库存单位和换算，下架立即从列表移除，访问已知 SKU 得到 `not_for_sale` 和空价格。

客户身份、公司、仓库和价目表均由服务端确定。客户仓库范围是渠道仓库、客户显式授权、当前原生公司与仓库授权的交集。目录服务额外核对原生商品、仓库及价目表的适用权限。合成网站用户通过这个受限服务读取 SKU 和报价。客户 DTO 包含 SKU、商品名称、单位、包装、起订量、请求数量和公开报价字段。内部物料、仓库、客户编号，采购/成本、最低价提示和报价候选不进入客户 DTO。

报价采用 1A 的 `party_price → tier_price` 发布策略，限定当前日期有效的渠道销售价目表和币种。先匹配本客户专价，再匹配无往来方的通用销售价。各来源内优先同销售单位，只有库存单位报价时乘包装换算。有效价重叠、价目表禁用、币种不符或缺价时价格为空并关闭下单。返回单价、币种、销售单位、来源和有效日期。站点业务日期用于价目表有效期。价格和库存数量按十进制字符串返回，数量和起订量为正整数包装数。

| 可售状态 | 判断 |
|---|---|
| `available` | 所有授权仓都得到有效观测，至少一个仓能满足请求数量和起订量 |
| `out_of_stock` | 有完整有效的库存观测，但没有单仓能满足请求数量和起订量。库存为零时 `max_quantity` 为 `"0"` |
| `unknown` | 授权、库存行、单位或源读缺少有效确认，返回空 `max_quantity` |
| `stale` | 观测已达 60 秒且无法取得有效新观测，返回空 `max_quantity` |
| `not_for_sale` | 渠道或映射已停用、目录策略缺失，或原生商品失去销售资格 |

每次读取从授权的 ERPNext `Bin` 取得账面 `actual_qty`，按仓减去销售、原生库存预留、生产、分包及生产计划的非负承诺，再减合成缓冲 1 个库存单位。承诺存在交叉时采用保守扣减。待入库量不进入可售。各仓独立向下取整为整包装，单行按最大可供仓判断，交付按单仓处理。原生 `Bin` 可能包含未来过账。如果授权范围内出现尚未到过账时间的有效库存流水，当前快照返回未知。批次和序列号商品需另行确认，目录暂不开放。 [ERPNext 库存口径](https://docs.frappe.io/erpnext/projected-quantity) · [ERPNext Bin 来源](https://docs.frappe.io/erpnext/item-dashboard-stock-does-not-match-the-stock-ledger-or-stock-balance-report)

快照返回 UTC `observed_at`、`expires_at` 和 `source_updated_at`（最晚原生库存行修改时间）。过期按观测时间判断。读取失败时仅用上次成功观测时间区分未知和过期，库存数量不回退。客户仅在当次新鲜库存足够、数量达到起订量且有合法价格时得到 `orderable=true`。该值供订单申请阶段使用，后续仍须人工确认和原生库存承诺。库存读数、发布和报价操作不创建任何原生交易、预留或计账记录。

## Batch 11 合成订单接收

`POST /channels/{channel_id}/orders` 使用同一版本化接单服务。内部 B2B 由已绑定客户的网站会话和原生 CSRF 令牌接单。获授权的网站会话可同源调用 `GET /channels/{channel_id}/order-session` 取得当前会话令牌，响应禁止缓存。模拟外部渠道由有复核权限的系统会话接单，必须带原生 CSRF 和模拟签名。收件客户及授权仓由服务端决定。首次接单在排序后的授权仓中使用第一个仓，同一来源的更正修订沿用原仓。批次按选定仓计算每行可售，多个 SKU 共用同一物料时转人工复核。

请求版本 `version` 为整数 1，`source_revision` 为正整数，`external_order_no` 和 `source_reference` 为不含地址信息的来源标识，`source_updated_at` 为 UTC ISO 8601 时间，`currency` 须匹配渠道币种。允许的其余字段是 `total_amount`、`shipping_address` 和 `lines`。`shipping_address` 含 `recipient`、两位大写 `country_code`、`city` 和 `address_line`。本批校验地址结构及长度。每个请求包含 1–25 个不同 SKU 行。各行必须含 `sku`、`sales_uom`、`units_per_pack`、`quantity`、`unit_price` 和 `line_amount`。数量以正整数包装数字符串表示，包装换算、价及金额使用十进制字符串。两渠道样例见 `phase0/expansion/commerce.intake.fixtures.json`。

模拟签名使用 `X-Commerce-Timestamp` 的 Unix 秒数和 `X-Commerce-Signature` 的小写十六进制 HMAC-SHA256。签名输入依次是 UTF-8 编码的 `commerce-order-v1`、渠道 ID、`Idempotency-Key`、时间戳及原始请求体，各段以一个 LF 连接。过往或未来偏差超过 300 秒返回 401。仅在合成站点配置 `ERP_EXPANSION_MOCK_ORDER_SECRET`，门禁运行时生成临时值。签名和请求时效在重试回读之前校验。

接单成功及重投返回 200 和相同接单凭据 `{order_id,source_revision,initial_state,issues}`。同一身份、渠道和请求键下相同 JSON 值重投复用原凭据。相同来源修订以新键重投也复用原凭据，无需重新取价。JSON 对象字段顺序和空白不参与内容比较，字符串和行顺序参与比较。重复 JSON 字段拒绝。相同键或来源修订的新内容返回 409 并记录待复核冲突。更高修订以新的订单 ID 和当时快照保存，旧修订保留并拒绝复核。已完成复核的最新修订和较低的新修订拒绝自动接受。客户及仓库授权撤销后，同键重试也拒绝。

所有接收订单初始为 `pending_review`。缺映射、部分匹配、包装或起订量差异、报价不符或缺失、行及总金额差异、可售未知、过期、下架或不足均通过 `issues` 进入复核；存在接单异常时拒绝确认，可驳回或提交更正修订。缺映射的行保存提交内容，已映射的行同时保存仓内库存观测、匹配信息和报价快照。库存时效按接收时的服务端观测判断。管理详情包括来源引用、收货地址和冲突审计。客户详情只返回自身接单结果和客户可见快照。仓储详情继续隐藏商业与个人字段。记录、重试键和初始待发事件在同一事务提交。原生审批、草稿桥接、库存承诺、履约和计账继续由后续批次或原生流程负责。

## Batch 12 原生销售草稿

经理先使用 `POST /orders/{id}/review` 人工确认最新渠道修订，再以复核返回的版本调用 `POST /orders/{id}/sales-draft`。请求为 `{"expected_version":2}`，沿用同源会话、原生 CSRF 和 `Idempotency-Key`。成功响应的 `data` 包含 `order_id`、`source_revision`、`version`、`sales_order_id`、`docstatus`，其中草稿状态为 0。回读入口为原生 `GET /api/resource/Sales%20Order/{sales_order_id}`，继续使用操作者的 ERPNext 会话及原生权限。

桥接每次校验当前复核岗位及公司、仓库、客户范围。原生新增和回读按当前会话检查权限。确认事件、无异常的接单收据和商品行快照是生成草稿的前提。只有最新版且状态仍为确认的订单可以调用。过期版本、尚未确认、关联缺失或原生草稿已变化时返回 409，越界订单返回 404，缺少复核或原生权限时返回 403。接口字段仅允许状态版本，改价、改数量或改包装由复核前的来源更正修订处理。

公司、客户、币种、仓库、商品或变体、销售及库存单位、包装换算、数量和单价使用确认快照。原生订单 `po_no` 保存外部单号。渠道、外部编号和修订的完整引用以及合成收货地址继续从订单详情读取。原生必填的交易及交货日使用确认时的上海业务日期作为合成草稿占位，实际交货与地址由后续原生操作确认。ERPNext 校验后逐行核对数量、换算、单价及金额，并核对整单金额。差异会拒绝关联或回滚本次新增。

`004.ddl` 增加 `sales_draft_link`，关联渠道订单、确认事件、接单摘要与唯一原生单号，保留关联时间和人员。批次以公司、渠道和外部单号计算稳定的 `COM-SO-…` 编号。并发请求经过同一站点的电商存储事务，原生单据主键也约束唯一性。原生提交成功后再写渠道关联。若响应或关联写入中断，后续授权经理可按同一来源、同一确认版本和相同或新的请求键重试，桥接核对并关联已存在的草稿。已关联原生草稿被删除时返回 409 并保留引用，人工核对后再处理。草稿保存沿用 ERPNext 原生校验。后续提交、审批、库存承诺与计账使用现有原生入口。

隔离验收通过 `python3 scripts/validate-expansion-batch.py --batch 12` 运行。脚本从原生 REST 核对草稿和来源，比较库存行、原生库存流水、库存预留及总账，并运行 W6 原生采购入库和销售出库双草稿回归。

## Batch 13 履约、售后与差异

| 方法与相对路径 | 请求及响应 |
|---|---|
| GET `/orders/{id}/fulfillment` | 销售或管理岗位回读 `{order_id,version,aftersales_state,snapshot,audit,read_failures}`。无观测时 `snapshot=null`。两类审计各返回近 50 条，最新在前 |
| POST `/orders/{id}/fulfillment` | 授权复核岗位以 `{"expected_version":3}` 读取原生履约并保存快照，可附 `mock` 更新模拟对账依据。返回版本、事件 ID、状态前后值及操作名 |
| POST `/orders/{id}/aftersales` | 授权复核岗位记录人工售后决定，如 `{"expected_version":4,"state":"requested","reason_code":"PARTIAL_RETURN_CHECK"}`。状态沿用售后状态表。返回版本、事件 ID、状态前后值及原因代码 |
| GET `/reconciliation?after=…&limit=20` | 销售或管理岗位取得有快照的对账订单，返回 `{orders,next_after}`。每行含渠道、外部单号及修订、快照版本、观测与来源时间、关联状态、结算摘要及 `differences`。`limit` 取 1–50，游标取上一响应的 `next_after`，空页仍可能有下一页 |

公司、客户和仓库继承订单授权。原生读取同时核对当前 Frappe 销售订单及相关交付单的读权限和仓库授权。权限不足的订单详情返回 403 或范围外 404。专用对账页省略无法授权回读或原生单据已消失的快照，需重新刷新。仓储和 B2B 客户在原有订单接口回读各自范围内的履约状态，价格和身份字段仍按原来的角色约束。已刷新数据可以用订单 `version` 判断命令是否过期。人工售后操作以一轮申请、批准或驳回、结案为单位，并保留原因代码。

快照使用 Batch 12 的销售草稿关联及其确认事件、接单摘要和来源编号。观测从原生销售订单与当前账号授权的 Delivery Note 读取。出库行通过 `against_sales_order`、`so_detail` 关联销售行。退货行另外核对 `return_against` 及原交付行 `dn_detail`。`documents` 保留已提交、已取消单据及其过账和修改时间。草稿交付单排除在观测之外。按订单行与库存单位汇总 `ordered`、`shipped`、`returned`、`remaining`。发货累计量独立于退货，`remaining` 等于原单数量减有效发货量并以零为下限。取消单据和未来过账不计入数量。原生订单取消时更新渠道订单与履约状态为 `cancelled`，关闭时停止未完成部分。原生交付单撤销可使已发货恢复成部分发货或待发货。在可读来源存在关联缺口时，`quantities_complete=false`，保留上次确认的履约状态，由经办人处理差异。

`snapshot.observed_at` 是本次服务端观测时间，`native_updated_at` 是可读原生来源最新修改时间，两者都用 UTC。订单刷新同时保存当时的原生证据，列表与详情使用同一份已保存观测。每单最多读取 100 张关联单据，超过上限返回 503。完全没有订单行引用的交付单无法根据销售订单推断归属。此时有模拟运单引用的记录会在对账中给出漏关联。没有可授权观测时请结合原生检索和审计核对。

`mock` 只在此隔离合成预览使用。它是同一订单的一份完整模拟快照，包含 `channel_id`、`external_order_no`、`source_revision`、`observed_at`（UTC）和下列两组明细，每组至多 50 条。缺省时沿用上一次接受的模拟快照。更正快照需有更新的观测时间。两组记录内容只保存于扩展侧，供差异与状态观测使用。

- `payments` 收款行含 `id,kind,currency,amount`，`kind=capture`。退款行的 `kind=refund`，还须有原模拟收款 `payment_id` 和原生退货单 `return_id`。
- `shipments` 每条含 `id,delivery_id,lines`。明细逐行提供 `line_number,stock_uom,quantity`，数量为正的库存单位十进制字符串。可用多个模拟运单累计核对同一张原生交付单。
- 销售快照金额与模拟成功收款按币种分列核对。全单属于当前渠道订单的原生退货单使用原生整单金额作为模拟退款核对基准，混合或残缺的退货单标记 `RETURN_AMOUNT_UNALLOCATED`。出口 DTO 的金额和数量为精确十进制字符串，无容差和自动换汇。
- `reconciliation_state` 为 `not_observed`、`pending`、`settled` 或 `difference`。差异条目含稳定的 `code`，并按情况提供可见的单号、来源引用、订单行、币种或单位及 `expected/actual`。含原单漏链、超发超退、物流漏链、数量、金额、币种或退款引用错误。模拟付款状态只由可核对的模拟结算快照更新。

同源、CSRF、版本及重试键规则与已有写命令相同。当前权限优先于重试回读。相同请求和键返回原结果，同键异内容或过期版本返回 409。快照、状态、回执和待发事件随同一事务提交。原生读取出现可重试 503 时额外保存失败审计，保留上次快照和版本，同键可重试。单据取消、退货实物处理、收退款和计账仍由原生权限与流程管理。扩展调用的写入范围限电商状态、模拟观测和审计。Batch 14 可用订单列表与履约详情展示状态，用对账列表展示异常，并以本接口发起刷新和售后复核。

迁移 `005.ddl` 在原站点卷上增加履约快照、命令回执和失败审计，保留前四次迁移的数据。合成对账样例位于 `phase0/expansion/commerce.fulfillment.fixtures.json`，其中 `@first`、`@second`、`@return` 由验收原生单号替换。原生分批发货、退货、取消与撤销在隔离夹具中经 ERPNext 原生入口执行。门禁按操作前后对比库存、库存和总账凭证、收款记录、发票、运单及邮件队列。

## Batch 14 内部电商管理

在 `ERP_EXPANSION_COMMERCE=1` 时，`erpnext_zh.workbench.get_context` 依据服务端 `resolve_access` 为已授权系统岗位（销售/管理与仓储）暴露独立主导航入口「电商管理」（`/desk/hardware-workbench?view=commerce`）；未授权岗位（如采购、财务）及关闭开关时不显示入口，直接访问也会由服务端返回 403 并清空数据。

| 方法与相对路径 | 返回与范围 |
|---|---|
| GET `/context` | 已授权系统岗位读取服务端能力矩阵 `{user,role,can_review,company_id,warehouse_ids,manageable_channel_ids,capabilities,realtime,synthetic_preview}`。访客 401，未授权岗位及网站用户 403 |
| GET `/orders?...` | 沿用分页 `after`、`limit`，为非客户岗位增加服务端筛选：`channel_id`、`order_state`、`fulfillment_state`、`warehouse_id`、`search`；销售/管理岗位额外支持 `aftersales_state` 与 `has_issues`（`1`/`0`），并返回已关联的 `sales_order_id` 及 `issue_count`。客户接口仍拒绝任何额外查询参数（400） |
| GET `/exceptions` | 销售/管理岗位读取授权范围内的 `{summary,exceptions,sync_cursors}`，汇总同步游标失败、接单异常/冲突、履约读取 503 失败与对账差异。仓储及未授权岗位返回 403 |
| POST `/exceptions/retry` | 授权复核岗位带 CSRF 与 `Idempotency-Key` 发起重试：`{"kind":"sync_cursor","channel_id":...,"warehouse_id":...,"stream":...}` 重置同步游标并幂等记入审计；`{"kind":"fulfillment_refresh","order_id":...,"expected_version":N}` 复用 Batch 13 原生履约读取并更新快照 |
| GET `/audit?category=all&order_id=…&channel_id=…&limit=50` | 销售/管理岗位读取授权范围内的统一审计流 `{events,total}`，覆盖订单复核、原生草稿关联、履约刷新、售后决定、渠道/映射发布、异常重试及读取/接单失败。仓储及未授权岗位返回 403 |

前端复用 `hardware_expansion_realtime` 的受控刷新与撤权数据收回机制，以及 `hardware_expansion_i18n` 的中文默认与英文切换。原生销售订单草稿链接打开 `/desk/sales-order/{sales_order_id}`，继续沿用原生权限与审批流程；真实支付、退款、发运和外部平台连接不属于合成预览范围。

## Batch 15 合成 B2B 下单入口

在 `ERP_EXPANSION_COMMERCE=1` 且叠加 `phase0/expansion/compose.batch-15.yaml` 时，独立网站路由 `/b2b-order`（`apps/erpnext_zh/erpnext_zh/www/b2b_order.py` 与 `b2b-order.html`）为已绑定合成客户的 `Website User` 会话提供 B2B 客户下单入口；关闭开关时返回 404，访客重定向至 `/login?redirect-to=/b2b-order`，系统用户及未绑定网站账号返回 403 且不暴露目录、订单或内部编号。

前端复用 `commerce_client.js` 与 `hardware_expansion_i18n`（默认中文、支持中英切换，保留 SKU、单号、商品原名及用户输入内容），全部业务数据经同源接口读取：

- 会话安全令牌：`GET /api/business/v1/commerce/channels/synthetic-b2b/order-session`（动态获取 CSRF 令牌，禁止缓存）。
- 授权目录与数量/起订量/库存校验：`GET /api/business/v1/commerce/channels/synthetic-b2b/catalog` 及 `GET /api/business/v1/commerce/channels/synthetic-b2b/catalog/{sku}?quantity=N`。服务端按当前客户会话独立计算专属价（`party_price → tier_price`）与授权仓可售快照，客户 DTO 不包含内部客户编号、仓库编号、商品编码或成本字段。
- 购物车、收货核对与下单：`POST /api/business/v1/commerce/channels/synthetic-b2b/orders`。使用精确十进制整数算术计算行金额与整单金额；包装非正整数或低于起订量在界面阻断；请求数量超出当前可售（`out_of_stock`）或库存状态待核实（`unknown`/`stale`）时显式提示并以 `pending_review` 与异常标记进入后台人工待确认队列；同一请求重发通过 `Idempotency-Key` 与内容摘要幂等返回原订单回执，不产生重复单据。
- 我的订单与进度查询：`GET /api/business/v1/commerce/orders` 与 `GET /api/business/v1/commerce/orders/{id}`，仅返回当前客户自身 `internal_b2b` 订单及当时报价/可售快照，并实时反映内部管理区复核后的状态变化；会话授权撤销后立即清空前端缓存数据。仅在隔离合成站运行，不接入真实支付或外部物流。
