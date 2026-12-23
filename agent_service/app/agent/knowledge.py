"""Versioned local operating guidance and built-in workflow procedures. No filesystem search or model-defined policies."""

import re
from datetime import date

from .registry import ALL, PURCHASE, SALES

DOCUMENTS = (
    {"docId": "SOP-QUOTE", "title": "客户询价与档位报价", "domain": "quotation", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(SALES),
     "toolSequence": ["read_file", "find_partner", "match_items", "resolve_price", "calculate_quote"],
     "fileTypes": ["xlsx", "csv", "pdf", "docx", "txt"],
     "keywords": ["报价", "询价", "查价", "价格", "价目表", "单价", "试算"],
     "sections": {"1": "先核对客户、商品规格和单位。存在多个候选时，请经办人确认后再取价。",
                  "2": "报价以客户、销售价目表、数量、单位和业务日期查询。往来专价或档位价以业务接口回执为准。",
                  "3": "试算只更新会话工作稿，不生成单号。价格缺失须人工核对。"}},
    {"docId": "SOP-BILINGUAL-ORDER", "title": "客户中英文来单转采销单草稿", "domain": "order", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(SALES | PURCHASE),
     "toolSequence": ["read_file", "parse_order", "match_items", "build_bilingual_order", "prepare_draft", "validate_draft"],
     "fileTypes": ["xlsx", "csv", "pdf", "docx", "txt"],
     "keywords": ["英文来单", "中英对照", "销售单", "采购单", "客户采购单", "PO", "下单"],
     "sections": {"1": "解析上传的多格式或纯英文采购单原件，优先命中已授权客户模板并定位原文行号。",
                  "2": "英文原单必须先匹配标准中文品名并经人工核对确认，再生成中英对照新单，禁止跳过人工核对。",
                  "3": "仅在人工确认草稿差异后才调用草稿写入接口并回读核验，绝不直接正式提交。"}},
    {"docId": "SOP-BACKORDER-SHORTAGE", "title": "欠货补发、分仓库存与多快递核对", "domain": "fulfillment", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(ALL),
     "toolSequence": ["get_backorders", "get_shipments", "get_stock", "calculate_shortage", "lookup_tracking", "export_file"],
     "fileTypes": ["xlsx", "pdf"],
     "keywords": ["欠货", "补发", "缺口", "分仓", "库存", "发货", "快递", "运单"],
     "sections": {"1": "核对欠货与缺口时先查欠货，再并行查已发批次与分仓库存，按商品与授权仓库去重避免重复扣减。",
                  "2": "缺失仓库或接口不可用时返回未知而非 0，清晰标示数据来源与覆盖范围。",
                  "3": "一单多快递仅查询已有运单关联，绝不把快递单号印入正式销售单。"}},
    {"docId": "SOP-PURCHASE-SCREENSHOT", "title": "零星采购截图核对平账与草稿准备", "domain": "purchase", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(PURCHASE),
     "toolSequence": ["read_file", "check_purchase_image", "prepare_draft", "validate_draft"],
     "fileTypes": ["png", "jpg", "jpeg", "webp"],
     "keywords": ["淘宝", "截图", "采购截图", "平账", "零星采购", "入库"],
     "sections": {"1": "本地 OCR 解析采购截图提取平台订单号、商品明细、运费、优惠与实付金额。",
                  "2": "严格校验货款小计加运费减优惠等于实付金额，且按平台与单号查重，平账失败或重复必须拦截。"}},
    {"docId": "SOP-LOW-STOCK-ALERT", "title": "主动预警巡检与低库存补货建议", "domain": "alert", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(ALL),
     "toolSequence": ["list_alerts", "get_stock", "suggest_restock"],
     "fileTypes": [],
     "keywords": ["预警", "低库存", "补货", "超时", "加急", "巡检"],
     "sections": {"1": "先读取已授权的主动预警与分仓库存快照，仅对缺口明确且有授权参数的商品生成补货建议。",
                  "2": "补货建议不自动创建采购订单，如需起草采购单草稿须经人工确认。"}},
    {"docId": "SOP-APPROVAL", "title": "草稿核对与审批流程", "domain": "approval", "version": "1.0",
     "effectiveFrom": "2026-01-01", "effectiveTo": None, "status": "published", "allowedRoles": sorted(ALL),
     "toolSequence": ["read_document", "open_erp_view"],
     "fileTypes": [],
     "keywords": ["审批", "制度", "规则", "过账", "提交", "流程"],
     "sections": {"1": "经办人核对单据，按生效的审批策略提交。需经理审批时，创建人和提交人不得自审。",
                  "2": "正式提交、收发货过账和付款由有权人员在原业务流程办理。聊天确认不能代替审批。"}},
)


def parse_knowledge_ref(raw_doc_id: str, section: str = "") -> tuple[str, str, str]:
    """Accept bare docId ('SOP-QUOTE') or reference form ('SOP-QUOTE@1.0#1', 'SOP-QUOTE#2', 'SOP-QUOTE@1.0')."""
    text = str(raw_doc_id or "").strip()
    sec = str(section or "").strip()
    version = ""
    if "#" in text:
        text, parsed_sec = text.split("#", 1)
        if not sec:
            sec = parsed_sec.strip()
    if "@" in text:
        text, parsed_ver = text.split("@", 1)
        version = parsed_ver.strip()
    return text.strip(), version, sec


def builtin_procedures_for(roles) -> list[dict]:
    role_set = set(roles or [])
    items = []
    for doc in DOCUMENTS:
        if doc["status"] != "published" or not role_set.intersection(doc["allowedRoles"]):
            continue
        items.append({
            "docId": doc["docId"],
            "title": doc["title"],
            "domain": doc["domain"],
            "version": doc["version"],
            "toolSequence": list(doc.get("toolSequence") or []),
            "fileTypes": list(doc.get("fileTypes") or []),
            "keywords": list(doc.get("keywords") or []),
            "guidance": " ".join(doc["sections"].values()),
        })
    return items


def lookup(roles, *, query="", domain="", docId="", section="", today=None):
    day = today or date.today().isoformat()
    parsed_doc_id, parsed_ver, parsed_sec = parse_knowledge_ref(docId, section)
    eligible = [d for d in DOCUMENTS if d["status"] == "published" and set(roles).intersection(d["allowedRoles"])
                and (not domain or domain == d["domain"])
                and (not parsed_doc_id or d["docId"] == parsed_doc_id)
                and (not parsed_ver or d["version"] == parsed_ver)]
    valid = [d for d in eligible if d["effectiveFrom"] <= day <= (d["effectiveTo"] or "9999-12-31")]
    out, warnings = [], []
    if parsed_doc_id and eligible and not valid:
        warnings.append("规则已过期或尚未生效。")
    tokens = re.findall(r"[a-z0-9]+|(?=([一-鿿]{2}))", query.lower())
    for doc in valid:
        if sum(x["docId"] == doc["docId"] for x in valid) > 1:
            warnings.append("规则存在版本冲突，请先核对。")
            continue
        for key, text in doc["sections"].items():
            if parsed_sec and parsed_sec != key:
                continue
            haystack = (doc["title"] + doc["domain"] + " ".join(doc.get("keywords") or []) + text).lower()
            if query and query.lower() not in haystack and not any(t and t in haystack for t in tokens):
                continue
            entry = {k: doc[k] for k in ("docId", "title", "domain", "version", "effectiveFrom", "effectiveTo", "status")}
            entry.update(section=key, reference=f"{doc['docId']}@{doc['version']}#{key}",
                         toolSequence=list(doc.get("toolSequence") or []))
            if parsed_doc_id:
                entry["text"] = text
            out.append(entry)
    return out, warnings
