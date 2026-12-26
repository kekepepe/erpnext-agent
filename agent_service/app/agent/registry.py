"""v2.1 tool catalog. All 36 candidate tools across Batches A–D are enabled. L3 dispatch remains server-only."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

from ..auth import ADMIN_ROLES, ROLE_NAMES

ALL = set(ROLE_NAMES.values())
SALES = {"业务员", "R1销售经办", "R1销售经理"} | ADMIN_ROLES
PURCHASE = {"业务员", "R1采购经办", "R1采购经理"} | ADMIN_ROLES
FULFILLMENT = SALES | {"仓库负责人", "R1库存经办"}
TRADING = SALES | PURCHASE
MAKERS = TRADING - {"R1业务负责人"}
DOC_ROLES = {
    "quotation": SALES, "sales_order": FULFILLMENT,
    "purchase_order": PURCHASE | {"仓库负责人", "R1库存经办"},
    "screenshot_purchase": PURCHASE | {"仓库负责人", "R1库存经办"}, "shipment": FULFILLMENT,
    "computer_use_artifact": ALL,
}
L4_NATIVE_ONLY_ACTIONS = tuple(
    {"action": action, "zhName": name, "note": "仅可由授权人在 ERP 原流程办理。"}
    for action, name in (
        ("approve", "审批"), ("submit", "正式提交"), ("post_stock", "收发货过账"),
        ("pay", "付款"), ("delete", "删除"), ("send_external", "外发"), ("change_permissions", "权限变更"),
    )
)
LEGACY_TOOL_MAP = {
    "erp.query_orders": "search_documents", "erp.query_inventory": "get_stock",
    "erp.query_backorders": "get_backorders", "erp.export_table_xlsx": "export_file",
    "erp.navigate_page": "open_erp_view", "erp.draft_restock_po": "create_draft",
}


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_max_length=4000)


class Adjustment(ToolInput):
    rowId: str
    quantity: str | int | float | None = None
    uom: str | None = None
    productId: str | None = None


class InquiryRow(ToolInput):
    rawText: str
    quantity: str | int | float = "1"
    uom: str = ""


def _inputs(name, strings="", **fields):
    return create_model(name, __base__=ToolInput, **{k: (str, "") for k in strings.split()}, **fields)


A_INPUTS = {
    "get_context": _inputs("Context"),
    "search_knowledge": _inputs("Search", "domain date", query=(str, ...)),
    "read_knowledge": _inputs("Knowledge", "section", docId=(str, ...)),
    "list_attachments": _inputs("Attachments", "docId"),
    "read_file": _inputs("ReadFile", "sheetName", fileRef=(str, ...), page=(int | None, Field(None, ge=1))),
    "find_partner": _inputs("Partner", "name code kind"),
    "match_items": _inputs("MatchItems", "resultRef", rows=(list[InquiryRow | str], Field(default_factory=list, max_length=200))),
    "get_item": _inputs("GetItem", skus=(list[str], Field(min_length=1, max_length=200))),
    "read_document": _inputs("ReadDocument", "docType docId"),
    "resolve_price": _inputs("Price", "resultRef", rowIds=(list[str], Field(default_factory=list, max_length=200))),
    "calculate_quote": _inputs("Quote", "priceRef", adjustments=(list[Adjustment], Field(default_factory=list, max_length=200))),
    "preview_document": _inputs("Preview", "docId fileRef"),
}


Operator = Literal["gt", "gte", "lt", "lte", "eq", "ne", "in", "contains"]
Cell = int | float | str | bool


class Condition(ToolInput):
    field: str
    op: Operator
    value: Cell | list[Cell]


def _strings():
    return (list[str], Field(default_factory=list, max_length=500))


B_INPUTS = {
    "query_erp_report": _inputs("Analytics", "doctype reportName partnerId dateFrom dateTo status warehouse",
        mode=(Literal["doctype", "report"], "doctype"), docstatus=(Literal["submitted", "draft", "all"], "submitted"),
        includeReturns=(bool, True), limit=(int, Field(100, ge=1, le=500))),
    "run_analysis_sandbox": _inputs("Analysis", resultRefs=(list[str], Field(min_length=1, max_length=5)),
        code=(str, Field(min_length=1, max_length=4000)), title=(str, "内存数据分析")),
    "search_documents": _inputs("Documents", "partnerId dateFrom dateTo status",
        docType=(Literal["quotation", "sales_order", "purchase_order"], ...), page=(int, Field(1, ge=1)),
        pageSize=(int, Field(20, ge=1, le=100)), includeCancelled=(bool, False)),
    "get_stock": _inputs("Stock", skus=_strings(), warehouses=_strings()),
    "get_backorders": _inputs("Backorders", "customerId salesOrderId dateFrom dateTo", warehouses=_strings()),
    "get_shipments": _inputs("Shipments", "customerId salesOrderId", warehouses=_strings()),
    "lookup_tracking": _inputs("Tracking", "trackingNo salesOrderId"),
    "list_alerts": _inputs("Alerts", "category status"),
    "calculate_shortage": _inputs("Shortage", "warehouse", demandRef=(str, ...), stockRef=(str, ...)),
    "filter_rows": _inputs("Filter", "field sortBy", resultRef=(str, ...), op=(Operator, "eq"),
        value=(Cell | list[Cell] | None, None), filters=(list[Condition], Field(default_factory=list, max_length=20)),
        sortDir=(Literal["asc", "desc"], "asc")),
    "summarize_rows": _inputs("Summary", resultRef=(str, ...), groupBy=_strings(), metrics=_strings()),
    "compare_rows": _inputs("Compare", leftRef=(str, ...), rightRef=(str, ...), keys=_strings()),
    "export_file": _inputs("Export", resultRef=(str, ...), fields=_strings(), format=(Literal["xlsx", "pdf"], "xlsx")),
}
DraftType = Literal["quotation", "sales_order", "purchase_order"]


class RestockParameters(ToolInput):
    packSize: str | int = "1"
    minimumOrderQty: str | int = "1"


C_INPUTS = {
    "parse_order": _inputs("ParseOrder", "templateRef", fileRef=(str, ...)),
    "check_purchase_image": _inputs("PurchaseImage", "imageRef ocrRef"),
    "build_bilingual_order": _inputs("Bilingual", "verifiedRef"),
    "suggest_restock": _inputs("Restock", "shortageRef alertRef", parameters=(RestockParameters, Field(default_factory=RestockParameters))),
    "prepare_draft": _inputs("PrepareDraft", "partnerId targetDocId", docType=(DraftType, ...),
                             action=(Literal["create", "update"], "create")),
    "validate_draft": _inputs("ValidateDraft", draftRef=(str, ...)),
    "create_draft": _inputs("CreateDraft", draftRef=(str, ...), version=(int, ...)),
    "update_draft": _inputs("UpdateDraft", draftRef=(str, ...), version=(int, ...), docId=(str, ...)),
}
D_INPUTS = {
    "read_shortcut": _inputs("ReadShortcut", "shortcutRef query"),
    "read_procedure": _inputs("ReadProcedure", "goal templateRef"),
    "open_erp_view": _inputs("OpenErpView", "documentRef listRef docType"),
}
INPUTS = {**A_INPUTS, **B_INPUTS, **C_INPUTS, **D_INPUTS}


def _schema(fields):
    return {"type": "object", "additionalProperties": False, "properties": {
        key: {"type": "array", "items": {"type": "string"}} if key.endswith("s") and key not in {"basis", "status"}
        else {"type": "string"} for key in fields.split()
    }}


def _tool(key, name, batch, risk, purpose, restriction, roles, source, inputs, outputs, sensitive=""):
    return {
        "toolId": key, "zhName": name, "batch": batch, "riskLevel": risk, "enabledInBatch": batch in ("A", "B", "C", "D"),
        "description": purpose, "forbiddenConditions": restriction, "version": "1.0",
        "dataSource": source, "erpAllowedRoles": sorted(roles), "requiresExportPerm": key == "export_file",
        "availableFields": outputs.split(), "sensitiveFields": sensitive.split(),
        "retryable": risk in {"L0", "L1"} and key != "open_erp_view", "timeoutSeconds": 3 if key == "run_analysis_sandbox" else 30,
        "inputSchema": INPUTS[key].model_json_schema() if key in INPUTS else _schema(inputs), "outputSchema": _schema(outputs),
    }


TOOL_CATALOG = (
    _tool("get_context", "当前工作对象", "A", "L0",
          "当前会话、选中行或页面引用 → 已保存单据引用、版本、未保存提示",
          "只提供本人当前上下文，切页冲突先澄清",
          ALL, "会话", "sessionRef rowRefs pageRef", "documentRef version warning"),
    _tool("search_knowledge", "搜索业务资料", "A", "L0",
          "问题、适用业务、日期 → 已发布 SOP、制度或模板的标题、版本、命中段落引用",
          "先按岗位和生效期过滤，再检索",
          ALL, "制度库", "query domain date", "titles versions references"),
    _tool("read_knowledge", "读取资料原文", "A", "L0",
          "资料引用、章节 → 带位置和版本的授权片段",
          "过期或相互冲突的依据标明状态",
          ALL, "制度库", "reference section", "text location version"),
    _tool("list_attachments", "列出附件", "A", "L1",
          "会话或单据引用 → 可用文件引用、格式、归属",
          "单据和附件分别验权，不接受本地路径",
          ALL, "会话或单据", "parentRef", "fileRefs formats owners"),
    _tool("read_file", "读取文件", "A", "L1",
          "文件引用、页码或工作表范围 → 文本、表格、图片 OCR 及行号",
          "本地解析，上传文件按本人授权，低置信内容标记待核",
          ALL, "附件", "fileRef range", "text rows locations", "text rows"),
    _tool("find_partner", "查客户或供应商", "A", "L1",
          "名称、编号、类型 → 可见候选、业务编号、允许读取的档位",
          "重名先确认，隐藏无权联系人和价格信息",
          TRADING, "ERP", "name code kind", "partners priceList", "priceList"),
    _tool("match_items", "匹配商品", "A", "L1",
          "原文行、规格、来源 → 标准 SKU 候选、理由及未匹配行",
          "型号尺寸先校验，禁止自动建品或写别名",
          ALL, "ERP", "rows specification source", "candidates reasons unmatchedRows"),
    _tool("get_item", "读取商品资料", "A", "L1",
          "SKU 集合 → 标准中英文名、规格、单位换算、有效状态",
          "按字段授权，缺换算率禁止猜算",
          ALL, "ERP", "skus", "names specifications conversions state"),
    _tool("read_document", "读取单据", "A", "L1",
          "类型和单号 → 授权表头、明细行、状态、版本与关联引用",
          "A 限已接通的单据，B/C 扩展采销单和回读",
          ALL, "ERP", "docType docId", "header rows state version references", "header rows"),
    _tool("resolve_price", "按条件取价", "A", "L1",
          "客户、SKU、数量、单位、日期 → 有效单价、币种、价目表和取价依据",
          "A 仅销售价，采购价需独立授权，不能从差额反推成本",
          SALES, "ERP", "customer sku quantity unit date", "salesPrice currency priceList evidence", "salesPrice priceList"),
    _tool("calculate_quote", "试算报价", "A", "L2",
          "取价和行项目引用、调整项 → 明细、合计与版本差异",
          "按业务规则和 Decimal 计算，试算不占单号",
          SALES, "报价试算", "priceRef rowRefs adjustments", "rows grandTotal differences", "grandTotal rows"),
    _tool("preview_document", "预览资料或单据", "A", "L2",
          "单据或文件引用、格式、定位点 → 离线预览引用",
          "按页、表、行定位，打开时复验权限",
          ALL, "授权文件", "documentRef fileRef format location", "previewRef"),
    _tool("search_documents", "筛选单据", "B", "L1",
          "单据类型、客户或供应商、日期、条件 → 分页结果、覆盖范围、来源和截止时间",
          "报价、采销订单按类型分别鉴权，禁止默认取最近 100 条当全量",
          ALL, "ERP", "docType partner date filters", "rows coverage source asOf", "rows"),
    _tool("get_stock", "查分仓库存", "B", "L1",
          "SKU 集合、授权仓库、时点 → 现存、占用、在途、可用量和口径",
          "实际可发与预计可用分列，缺字段返回未知",
          ALL, "ERP", "skus warehouses asOf", "stockQty reservedQty inTransitQty availableQty basis", "stockQty"),
    _tool("get_backorders", "查欠货", "B", "L1",
          "订单、客户或日期 → 原单行、欠量、原因、预计补发日",
          "标注 ERP 或助手台账，缺数据源不报零",
          FULFILLMENT, "ERP或助手台账", "order customer date", "rows backorderQty reason expectedReshipDate", "rows"),
    _tool("get_shipments", "查发货批次", "B", "L1",
          "订单或批次 → 已发明细、装箱单、关联运单引用",
          "按仓库和单据范围过滤，不触发发货",
          FULFILLMENT, "ERP或助手台账", "order batch", "rows packingLists trackingRefs", "rows trackingRefs"),
    _tool("lookup_tracking", "反查快递", "B", "L1",
          "快递号或订单号 → 已登记的订单、批次和运单关联",
          "仅查已有记录，不绑定快递、不承诺实时轨迹",
          FULFILLMENT, "助手台账", "trackingNo order", "orders batches trackingRefs", "trackingRefs"),
    _tool("list_alerts", "读取预警", "B", "L1",
          "类型、状态、日期 → 已授权预警、依据和关联对象",
          "不触发写入式巡检、暂缓或关闭",
          ALL, "助手台账", "kind state date", "alerts references"),
    _tool("calculate_shortage", "核对缺口", "B", "L2",
          "需求行、库存快照及分配规则 → 可发、缺口、待核行和明细依据",
          "去重同一库存，避免重复扣占用，分配顺序不明确时仅汇总",
          ALL, "库存快照", "rowRefs stockRef allocation", "availableQty shortageQty pendingRows references"),
    _tool("filter_rows", "筛选排序", "B", "L2",
          "结果引用、类型化条件与排序 → 新结果引用、行数",
          "严格区分大于和大于等于，只能在原授权集合内操作",
          ALL, "授权结果", "resultRef filters sort", "resultRef count"),
    _tool("summarize_rows", "分组汇总", "B", "L2",
          "结果引用、分组字段、指标 → 合计及可追溯明细",
          "币种及单位分组，禁用未授权指标和任意表达式",
          ALL, "授权结果", "resultRef groups metrics", "totals references", "totals"),
    _tool("compare_rows", "对比明细", "B", "L2",
          "两份结果、匹配键 → 增删改、未匹配项和差异表",
          "保留源行引用，重复键不擅自合并",
          ALL, "授权结果", "leftRef rightRef keys", "changes unmatchedRows differences"),
    _tool("export_file", "导出文件", "B", "L2",
          "结果引用、允许的字段、模板和格式 → 受限下载引用及覆盖范围",
          "独立导出权限，按模板支持 Excel、PDF。去除无权列，禁止外发",
          ALL, "授权结果", "resultRef fields template format", "downloadRef coverage", "downloadRef"),
    _tool("parse_order", "解析客户来单", "C", "L2",
          "原件引用和已授权客户模板 → 标准候选行、原文定位和异常",
          "模板只读，不修改客户资料",
          SALES, "附件", "fileRef templateRef", "rows locations issues", "rows"),
    _tool("check_purchase_image", "核对采购截图", "C", "L2",
          "图片引用或 OCR 结果 → 平台单号、金额分解、平账和重复检查结果",
          "只核对，重复或不平阻止落单，保存前再查重",
          PURCHASE, "附件", "imageRef ocrRef", "orderNo amounts checks", "amounts"),
    _tool("build_bilingual_order", "生成中英对照单", "C", "L2",
          "已人工核对的匹配版本 → 双语新单及原文对照",
          "缺少人工核对记录时仅返回待核行，不生成正式对照单",
          SALES, "核对记录", "verifiedRef", "documentRef references"),
    _tool("suggest_restock", "建议补货", "C", "L2",
          "缺口或预警引用、授权采购参数 → 建议数量和待确认事项",
          "不生成采购订单，不擅选供应商",
          PURCHASE, "授权结果", "shortageRef alertRef parameters", "quantities questions"),
    _tool("prepare_draft", "拟制草稿", "C", "L2",
          "单据类型、业务行、往来单位、可选原单版本 → 会话内临时稿和变更差异",
          "限报价、销售订单、采购订单，草稿未保存须显著标注",
          TRADING, "会话", "docType rowRefs partner version", "draftRef differences", "differences"),
    _tool("validate_draft", "校验草稿", "C", "L2",
          "临时稿引用 → 必填、单位、价格、已发量、重复项和阻断原因",
          "校验通过后才允许请求确认，不代表已保存",
          TRADING, "会话", "draftRef", "issues warnings"),
    _tool("create_draft", "新建业务草稿", "C", "L3",
          "已核对的临时稿版本 → 实站草稿号、版本和回读状态",
          "仅已授权单据类型，服务端取得本次确认后才执行",
          MAKERS, "ERP", "draftRef version", "docId version state"),
    _tool("update_draft", "更新业务草稿", "C", "L3",
          "草稿号、原版本、已核对变更 → 新版本、实际差异和回读状态",
          "仅可编辑草稿，版本冲突、已锁定或已提交时中止",
          MAKERS, "ERP", "docId version draftRef", "version differences state", "differences"),
    _tool("read_shortcut", "读取个人快捷指令", "D", "L0",
          "本人指令引用或检索词 → 请求模板及参数",
          "不得读取他人指令，复用时重新授权",
          ALL, "个人指令", "shortcutRef query", "template parameters"),
    _tool("read_procedure", "读取企业操作模板", "D", "L0",
          "任务目标或模板引用 → 已批准步骤、版本及适用条件",
          "仅推荐步骤，禁用或回滚后不得继续沿用旧版本",
          ALL, "批准模板", "goal templateRef", "steps version conditions"),
    _tool("open_erp_view", "定位 ERP 页面", "D", "L1",
          "已授权单据或列表引用 → 打开目标和页面反馈",
          "仅定位或高亮，保护未保存表单，禁止任意网址、点击提交和模拟成功",
          ALL, "ERP", "documentRef listRef", "target feedback"),
    _tool("query_erp_report", "查询受控业务报表", "B", "L1",
          "按 ERP 英文 DocType 或原生报表名查询授权数据，默认仅已提交，含退货。单据合计字段 grandTotal。",
          "仅业务白名单，最多 500 行", ALL, "ERP", "", "resultRef rows coverage docstatusBasis"),
    _tool("run_analysis_sandbox", "受控内存数据分析", "B", "L2",
          "用受限 Python 分析只读 rows 或 datasets['ds1'] 等，支持 Decimal，赋值 result 为字典列表或含 rows、summary 的字典。",
          "只读当前会话结果，不允许导入或文件操作，限 3 秒 500 行", ALL, "会话", "", "resultRef rows summary"),
)
TOOL_REGISTRY = {tool["toolId"]: tool for tool in TOOL_CATALOG}
