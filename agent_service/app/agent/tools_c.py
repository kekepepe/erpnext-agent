"""Prepare trade documents from server-owned session data. No ERP writes here."""
import hashlib
import json
import re
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING

from ..erp.port import ErpAdapterError
from ..erp.synthetic import normalize_uom_label
from ..ingestion import screenshot_parser
from ..ingestion.order_parser import parse_customer_order_file
from . import tools_b
from .audit import sanitized
from .permissions import evaluate_effective_permissions, require_tool
from .sessions import forbidden, invalid, now_iso, uid
from .tools_a import PRICE_FIELDS, adjustments_from, match_row, message_rows, money, number, parse_file

LABELS = {"quotation": "报价单", "sales_order": "销售订单", "purchase_order": "采购订单"}
IMAGES = ("png", "jpg", "jpeg", "webp")


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def trade_request(text, session, body):
    prior = session.get("workingDraft") or {}
    active = body.get("pageContext") or session.get("activeDocRef") or {}
    files = session["attachments"]
    file = next((a for a in files if a["fileRef"] == body.get("fileRef")), None)
    if not file and files and files[-1]["fileRef"] != session.get("lastFileRef"):
        file = files[-1]
    image = bool(file and file["format"] in IMAGES or re.search("截图|采购图|平账|OCR", text, re.I))
    english = bool(re.search("英文[来原订]?单|客户来单|英文来|英文原|中英|双语|解析.*订单", text))
    restock = bool(re.search("补货建议|建议补货|建议采购量", text))
    negative = re.search("不[要得许]?保存|禁止|只查|只读|先别|不写|不要|别开|不建|先看|仅查|先不|模拟|不要开|暂不|不创建|不落单", text)
    save = bool(not negative and not re.search("能否|可以吗|是否|会不会|如何|怎么|[？?]", text) and re.search("保存|建单|开单|落单|创建|新建|生成.*草稿|更新.*草稿|写入|发起确认|申请确认", text))
    edit = bool(re.search("改为|改成|修改|更新|调整为|改数量|改客户", text))
    if not (restock or image or english or (prior and edit) or (save and (
            prior or session.get("workingQuote") or re.search("报价|订单|草稿|开单|建单", text)))
            or (not negative and re.search("拟制|拟定|准备.*草稿|起草|修改.*草稿", text))):
        return
    kind = ("purchase_order" if image or "采购" in text else "sales_order" if english or "销售" in text
            else "quotation" if "报价" in text else prior.get("docType") or
            str(active.get("docType", "quotation")).lower().replace(" ", "_"))
    target = ""
    if (edit or prior.get("action") == "update" or prior.get("savedToErp")) and "新建" not in text and not file:
        found = re.search(r"(?:SAL-ORD|PUR-ORD|SAL-QTN)-[\w-]+", text, re.ASCII)
        target = found[0] if found else active.get("docId") or prior.get("targetDocId") or ""
    return {"docType": kind, "save": save, "targetDocId": target, "action": "update" if target else "create",
            "image": image, "english": english, "restock": restock}


def options(repo, kind):
    if repo.actor["authMode"] == "erpnext_session" and repo.erp.mode_name != "erpnext":
        forbidden()
    if kind == "quotation":
        data = repo.erp.get_quotation_options(**repo.kw)
        return {**data, "partners": data["customers"]}
    return repo.erp.get_order_options(**repo.kw, order_type=kind)


def read(repo, kind, target):
    if kind == "quotation":
        doc = repo.erp.get_quotation(**repo.kw, quotation_id=target)
        if isinstance(doc, dict):
            raw_status = str(doc.get("status") or "").strip()
            lower_status = raw_status.lower()
            raw_erp = str(doc.get("erpStatus") or "").strip()
            ds = int(doc["docstatus"]) if doc.get("docstatus") is not None else (
                2 if lower_status == "cancelled" or raw_erp == "Cancelled" or doc.get("isCancelled") else (
                    1 if lower_status in ("submitted", "open", "ordered") else 0
                )
            )
            is_cancelled = bool(doc.get("isCancelled")) or ds == 2 or lower_status == "cancelled" or raw_erp == "Cancelled"
            valid_till = str(doc.get("validTill") or "").strip()
            is_expired = bool(doc.get("isExpired")) or raw_erp == "Expired" or lower_status == "expired"
            if not is_expired and valid_till:
                try:
                    is_expired = date.fromisoformat(valid_till[:10]) < date.today()
                except ValueError:
                    pass
            is_lost = raw_erp == "Lost" or lower_status == "lost"
            doc["docstatus"] = 2 if is_cancelled else ds
            doc["isCancelled"] = is_cancelled
            doc["isExpired"] = is_expired
            if is_cancelled:
                doc["status"] = "cancelled"
                doc["isEffective"] = False
                doc["warning"] = doc.get("warning") or "该报价单已撤销，不可作为有效报价引用"
            elif is_expired:
                doc["isEffective"] = False
                doc["warning"] = doc.get("warning") or "该报价单已过期，请重新核价"
            elif is_lost:
                doc["isEffective"] = False
                doc["warning"] = doc.get("warning") or "该报价单已失单失效，不可作为有效报价引用"
            else:
                doc["isEffective"] = bool(ds == 1 and raw_erp not in ("Lost", "Expired", "Cancelled"))
        return doc
    doc = repo.erp.get_order(**repo.kw, order_id=target)
    if doc.get("orderType") != kind:
        forbidden()
    return doc


def partner(opts, text, default=""):
    clean = re.sub(r"\s+", "", text).lower()
    matches = [p for p in opts["partners"] if any(str(v).lower() in clean
               for v in [p["label"], p["id"], *p.get("aliases", [])] if v)]
    if matches:
        return matches[0] if len(matches) == 1 else {}
    return next((p for p in opts["partners"] if p["id"] == default), {})


def external_key(repo, draft):
    shot = draft.get("screenshotCheck")
    if shot and shot["externalOrderNo"]:
        return digest([repo.site, draft["companyId"], shot["platform"], shot["externalOrderNo"]])


def check_math(repo, draft, exclude=""):
    shot = draft["screenshotCheck"]
    calc = screenshot_parser.verify_screenshot_math(lines=draft["lines"], freight_amount=shot["freightAmount"],
                    discount_amount=shot["discountAmount"], paid_amount=shot["paidAmount"])
    shot.update(calc)
    shot["mathBalanced"] = calc["mathBalanced"] and Decimal(calc["mathDiff"]) == 0
    key = external_key(repo, draft)
    with repo.store._connect() as conn:
        duplicate = key and (repo.store.find_screenshot_by_external_order(shot["platform"], shot["externalOrderNo"])
            or conn.execute("SELECT 1 FROM agent_confirmations WHERE external_ref=? AND confirmation_id<>? AND status IN "
                            "('executing','executed','pending_verification')", (key, exclude)).fetchone())
    shot["duplicateBlocked"] = bool(duplicate)
    shot["warning"] = "平台单号重复，禁止落单。" if duplicate else "平台单号缺失。" if not key else (
        "" if shot["mathBalanced"] else "截图平账失败，货款加运费减优惠与实付不一致。")


def parse_source(box, name, p):
    repo = box.repo
    image = name == "check_purchase_image"
    ref = p.get("fileRef") or p.get("imageRef") or p.get("ocrRef")
    if not ref:
        invalid("请提供会话中的附件。")
    meta, blob = repo.file(box.sid, ref)
    opts = options(repo, "purchase_order" if image else "sales_order")
    party = partner(opts, box.message)
    if image:
        if meta["format"] not in (*IMAGES, "txt"):
            invalid("请提供采购截图或 OCR 文本。")
        text = screenshot_parser.run_local_ocr(blob) if meta["format"] in IMAGES else blob.decode("utf-8-sig")
        parsed = screenshot_parser._extract_deterministic_ecommerce(text)
        party = party or partner(opts, parsed["shopName"])
        locations = []
    else:
        profile = repo.store.get_order_profile(p["templateRef"]) if p["templateRef"] else None
        if p["templateRef"] and (not profile or not party or profile.get("customerId") != party["id"]):
            forbidden()
        parsed = parse_customer_order_file(filename=meta["filename"], content=blob, profiles=[profile] if profile else [])
        locations, warnings = parse_file(meta, blob)
        if len(parsed["items"]) > 100 or warnings:
            invalid("请提供可核对的原单，单次最多 100 行。")
    rows = []
    for i, item in enumerate(parsed["items"], 1):
        raw = item.get("rawText") or item.get("rawTitle") or ""
        loc = locations[i-1]["sourceLocation"] if i <= len(locations) else f"原件第{i}项"
        row = match_row({"rawText": raw, "rowId": f"row_{i}", "quantity": item.get("quantity"),
                         "uom": normalize_uom_label(item.get("uom")), "rate": item.get("rate") or item.get("unitPrice"),
                         "sourceLocation": loc}, opts["products"], party.get("id", ""), repo.store)
        rows.append(row)
    source = {"fileRef": ref, "partnerId": party.get("id"), "lines": rows, "companyId": box.session["companyId"],
              "currency": parsed.get("currency") or "CNY", "deliveryDate": parsed.get("deliveryDate"),
              "externalPoNo": parsed.get("externalPoNo") or parsed.get("externalOrderNo") or ""}
    if image:
        source["screenshotCheck"] = {k: parsed[k] for k in
            ("platform", "externalOrderNo", "shopName", "freightAmount", "discountAmount", "paidAmount")}
        check_math(repo, source)
    else:
        source["bilingualReview"] = {"required": True, "verified": False, "rows": rows}
    return source


def differences(old, new):
    changes = []
    for key, label in (("partnerId", "往来单位"), ("grandTotal", "合计"), ("currency", "币种")):
        if old.get(key) != new[key]:
            changes.append({"field": key, "label": label, "before": old.get(key), "after": new[key]})
    before = old.get("lines", [])
    for i in range(max(len(before), len(new["lines"]))):
        a, b = before[i] if i < len(before) else {}, new["lines"][i] if i < len(new["lines"]) else {}
        for k in ("productId", "quantity", "uom", "rate", "amount"):
            if a.get(k) != b.get(k):
                changes.append({"rowId": f"row_{i+1}", "lineNo": i+1, "field": k,
                                "before": a.get(k), "after": b.get(k)})
    return changes


def prepare(box, p):
    repo, kind = box.repo, p["docType"]
    prev = box.session.get("workingDraft") or {}
    opts = options(repo, kind)
    target = p["targetDocId"]
    if (p["action"] == "update") != bool(target):
        invalid("更新必须提供原单号。")
    base = read(repo, kind, target) if target else {}
    if base and (base["companyId"] != box.session["companyId"] or box.session.get("activeDocRef", {}) and
                 box.session["activeDocRef"].get("isDirty")):
        invalid("请核对公司并先处理未保存的页面修改。")
    prior = prev if prev.get("docType") == kind and prev.get("targetDocId") == target else {}
    source = box.order_input or prior or base or (box.previous if kind != "purchase_order" else {}) or {}
    # A new edit after a stale-revision rejection starts from the latest native lines.
    if base and prior and str(prior.get("targetVersion")) != str(base.get("revision") or base.get("version")):
        source = base
    if prev.get("bilingualReview") and not box.order_input and not source.get("bilingualReview"):
        invalid("请先核对英文原单，或新建会话处理其他资料。")
    if prev.get("screenshotCheck") and not box.order_input and not source.get("screenshotCheck"):
        invalid("采购截图不可改作其他单据。")
    if re.search("改客户|改供应商|(?:客户|供应商|往来单位).{0,3}改[为成]", box.message) and not partner(opts, box.message):
        invalid("请明确新的授权往来单位。")
    party = partner(opts, box.message, p.get("partnerId") or source.get("partnerId") or source.get("customerId"))
    rows = deepcopy(source.get("lines", []))
    if not rows and not box.order_input:
        rows = [match_row({**row, "rowId": f"row_{i}"}, opts["products"], party.get("id"), repo.store)
                for i, row in enumerate(message_rows(box.message), 1)]
    for i, row in enumerate(rows, 1):
        row.setdefault("rowId", f"row_{i}")
        row.setdefault("candidates", [])
    updates = adjustments_from(box.message, {}, rows, box.session["selectedRowIds"]) if source and not box.order_input else []
    products = {v["id"]: v for v in opts["products"]}
    warehouse = re.search(r"一号仓|二号仓", box.message)
    warehouse = warehouse[0] if warehouse else None
    if not warehouse:
        warehouse = next((w["id"] for w in opts.get("warehouses", []) if w["id"] in box.message), None)
    lines = []
    price = re.search(r"单价\s*(?:改为|改成|为|[:：])?\s*[¥￥]?\s*(\d+(?:\.\d+)?)", box.message)
    for i, row in enumerate(rows, 1):
        change = next((r for r in updates if r["rowId"] == row["rowId"]), {})
        if source and not box.order_input and re.search("改成|改为|换成|更换", box.message) and re.search(
                r"螺栓|螺母|钻头|扳手|HW-|[Mm]\d+|\d+mm", box.message):
            line_no = re.search(r"第\s*([一二三四五六七八九十]|\d+)\s*行", box.message)
            if not line_no and len(rows) > 1:
                invalid("请指明需要更换的商品行。")
            if not line_no or i == (int(line_no[1]) if line_no[1].isdigit() else "一二三四五六七八九十".index(line_no[1])+1):
                replacement = match_row({"rawText": box.message}, opts["products"], party.get("id"), repo.store)
                if not replacement.get("productId"):
                    invalid("新商品无法唯一匹配，请补充型号。")
                change.update(productId=replacement["productId"], uom=replacement["selected"]["uom"])
                row.update(rate=None, unitPrice=None)
        row.update(change)
        prod = products.get(row.get("productId"), {})
        uom = row.get("uom") or prod.get("uom")
        rate = row.get("rate") or row.get("unitPrice")
        qty = row.get("quantity")
        if price and len(rows) == 1:
            rate = price[1]
        elif kind != "purchase_order" and prod and qty and party and (not rate or (change and not source.get("bilingualReview"))
                or party["id"] != (source.get("partnerId") or source.get("customerId"))):
            require_tool(repo.permissions(), "resolve_price")
            quote = repo.erp.resolve_price_quote(**repo.kw, company_id=box.session["companyId"],
                customer_id=party["id"], product_id=prod["id"], quantity=str(number(qty)),
                posting_date=date.today().isoformat(), uom=uom)
            rate = (quote.get("selected") or {}).get("rate") if not quote.get("uomWarning") else None
        amount = money(number(qty) * number(rate)) if qty and rate and str(rate) != "0.00" else None
        lines.append({"rowId": row["rowId"], "lineNo": i, "productId": prod.get("id"), "productName": prod.get("label"),
                      "englishName": prod.get("englishName") or "", "quantity": qty, "uom": uom, "rate": rate,
                      "amount": amount, "lineId": row.get("lineId"), "warehouseId": warehouse or row.get("warehouseId"),
                      "shippedQty": row.get("shippedQty", "0")})
    total = money(sum(Decimal(r["amount"]) for r in lines)) if lines and all(r["amount"] for r in lines) else None
    draft = {"draftRef": uid("draft"), "version": prev.get("version", 0)+1, "docType": kind, "docTypeLabel": LABELS[kind],
             "targetDocId": target, "targetVersion": base.get("revision") or base.get("version"),
             "action": p["action"], "companyId": box.session["companyId"], "isTemporary": True, "savedToErp": False,
             "currency": source.get("currency") or party.get("currency") or "CNY", "lines": lines, "grandTotal": total,
             "partnerId": party.get("id"), "partnerName": party.get("label"),
             "transactionDate": source.get("transactionDate") or date.today().isoformat(),
             "deliveryDate": source.get("deliveryDate") or opts["defaults"].get("deliveryDate") or
                             (date.today()+timedelta(days=7)).isoformat(),
             "impactSummary": "仅保存 ERP 草稿，不会提交、过账或扣库。"}
    for key in ("screenshotCheck", "bilingualReview", "fileRef", "externalPoNo", "validTill"):
        if source.get(key):
            draft[key] = deepcopy(source[key])
    review = draft.get("bilingualReview")
    if review and review.get("verified") and review["binding"] != binding(draft):
        review.update(verified=False, verifiedRef=None, verifiedRowIds=[])
        for row, line in zip(review["rows"], lines):
            row.update({k: line[k] for k in ("productId", "productName", "quantity", "uom", "rate")})
    if prev.get("differences") and prior and not base and prior.get("lines") == lines and prior.get("partnerId") == draft["partnerId"]:
        draft["differences"] = prior["differences"]
    else:
        draft["differences"] = differences(base or prior, draft)
    return draft


def binding(draft):
    return digest([draft["fileRef"], draft["partnerId"], [[r.get(k) for k in ("rowId", "productId", "quantity", "uom", "rate")]
                                                       for r in draft["lines"]]])


def authorize_write(repo, draft):
    scope = {"docType": draft["docType"], "companyId": draft["companyId"], "requiredFields": PRICE_FIELDS |
             {"rows", "quantity", "uom", "productId", "partnerId", "lines"}}
    perms = evaluate_effective_permissions(repo.actor, repo.store, {"readOnly": False}, scope)
    for tool in ("prepare_draft", "validate_draft", "read_document", draft["action"]+"_draft"):
        require_tool(perms, tool)
    warehouses = perms["scopes"]["warehouses"]
    if warehouses is not None and any(r.get("warehouseId") not in warehouses for r in draft["lines"]):
        forbidden()


def validate(repo, draft, exclude=""):
    issues = []
    kind, lines = draft["docType"], draft["lines"]
    opts = options(repo, kind)
    if draft["partnerId"] not in {p["id"] for p in opts["partners"]}:
        issues.append("请明确授权的供应商。" if kind == "purchase_order" else "请明确授权客户。")
    if not 1 <= len(lines) <= 100:
        issues.append("需要 1 至 100 行商品。")
    allowed = repo.permissions()["scopes"]["warehouses"]
    for r in lines:
        warehouse = r.get("warehouseId")
        if allowed is not None and not warehouse:
            issues.append("请明确授权仓库。")
        if warehouse and (allowed is not None and warehouse not in allowed or
                "warehouses" in opts and warehouse not in {w["id"] for w in opts["warehouses"]
                                                           if w["companyId"] == draft["companyId"]}):
            forbidden()
    if draft["companyId"] not in {c["id"] for c in opts["companies"]}:
        forbidden()
    try:
        due = draft.get("validTill") if kind == "quotation" else draft["deliveryDate"]
        if due and date.fromisoformat(due) < date.fromisoformat(draft["transactionDate"]):
            issues.append("交期或有效期早于单据日期。")
    except (TypeError, ValueError):
        issues.append("请核对单据日期和交期。")
    products = {p["id"]: p for p in opts["products"]}
    for r in lines:
        prod = products.get(r["productId"])
        if not prod or not r["amount"] or not r["uom"] or (
                r["uom"] != prod["uom"] and not prod.get("uomConversions", {}).get(r["uom"])):
            issues.append(f'请核对第{r["lineNo"]}行的商品、数量、单位换算与单价。')
    if draft.get("screenshotCheck"):
        check_math(repo, draft, exclude)
        if draft["screenshotCheck"]["warning"]:
            issues.append(draft["screenshotCheck"]["warning"])
    review = draft.get("bilingualReview")
    if review and not (review.get("verified") and review.get("verifiedRef") and review.get("binding") == binding(draft)):
        issues.append("请先人工核对英文原单与商品匹配。")
    if draft["action"] == "update":
        old = read(repo, kind, draft["targetDocId"])
        if old.get("docstatus") == 2 or old.get("status") == "cancelled" or old.get("isCancelled"):
            msg = "该报价单已撤销，不可作为有效报价修改或引用。" if kind == "quotation" else "原单已撤销，不可修改。"
            raise ErpAdapterError(409, "DRAFT_NOT_EDITABLE", msg)
        if kind == "quotation" and (old.get("isExpired") or str(old.get("erpStatus") or "") in ("Expired", "Lost")):
            raise ErpAdapterError(409, "DRAFT_NOT_EDITABLE", "该报价单已过期或失效，请重新核价并新建报价单。")
        if old.get("docstatus") != 0 or old.get("status") != "draft":
            raise ErpAdapterError(409, "DRAFT_NOT_EDITABLE", "原单已锁定。")
        if str(old.get("revision") or old.get("version")) != str(draft.get("targetVersion")):
            raise ErpAdapterError(409, "STALE_REVISION", "原单版本已变化。")
        for i, r in enumerate(old["lines"]):
            shipped = max(Decimal(str(r.get(k) or 0)) for k in ("shippedQty", "deliveredQty"))
            if shipped and (i >= len(lines) or lines[i]["productId"] != r["productId"] or
                            lines[i]["uom"] != r["uom"] or Decimal(str(lines[i]["quantity"])) < shipped):
                raise ErpAdapterError(422, "AMENDMENT_SHIPPED_LOCKED", "不可删除已发货商品或低于已发数量。")
    return {"valid": not issues, "issues": issues, "warnings": [], "canRequestConfirm": not issues}


def verify_rows(repo, sid, body):
    repo.get(sid, fresh=True)
    require_tool(repo.permissions(), "build_bilingual_order")
    if not (body.get("rowIds") or body.get("selections") or body.get("bilingualConfirmed")):
        invalid("请选择要人工核对的行。")
    if set(body) - {"rowIds", "selections", "bilingualConfirmed"} or not isinstance(body.get("bilingualConfirmed", True), bool):
        invalid("仅接受人工核对记录。")
    with repo.store._connect() as conn:
        detail = repo.editable(conn, sid)
        draft = detail.get("workingDraft") or {}
        review = draft.get("bilingualReview")
        if not review or not review["rows"] or draft.get("savedToErp"):
            invalid("会话内没有待核对的原单。")
        rows = {r["rowId"]: r for r in review["rows"]}
        ids, selections = body.get("rowIds", list(rows)), body.get("selections", {})
        if not isinstance(ids, list) or not ids or not isinstance(selections, dict) or not all(
                isinstance(k, str) and k in rows for k in [*ids, *selections]) or not set(selections).issubset(ids):
            invalid("待核行不属于本次原单。")
        for line in draft["lines"]:
            key = line["rowId"]
            row = rows[key]
            if key in selections:
                chosen = next((c for c in row["candidates"] if c["productId"] == selections[key]), None)
                if not chosen:
                    invalid("请选择授权候选商品。")
                row.update(selected=chosen, productId=chosen["productId"], productName=chosen["productName"],
                           englishName=chosen.get("englishName"), status="matched", matchStatus="matched")
                line.update(productId=row["productId"], productName=row["productName"], englishName=row["englishName"])
            if key in ids and not row.get("productId"):
                invalid("请先选择匹配的商品。")
        verified = set(ids) | set(review.get("verifiedRowIds", []))
        complete = verified == set(rows) and body.get("bilingualConfirmed", True)
        review.update(verified=complete, verifiedRef=uid("verified"), binding=binding(draft), verifiedRowIds=sorted(verified),
                      verifiedBy=repo.owner, verifiedAt=now_iso())
        draft["version"] += 1
        draft.pop("contentDigest", None)
        draft.pop("validation", None)
        draft["contentDigest"] = digest(draft)
        repo.save(conn, detail)
        return {"sessionId": sid, "verifiedRef": review["verifiedRef"], "verifiedRowIds": sorted(verified),
                "bilingualConfirmed": complete, "workingDraft": draft, "session": detail}


def invoke_c(box, name, p, hidden):
    if hidden & (PRICE_FIELDS | {"productId", "partnerId", "rawText", "rows", "quantity", "uom", "lines"}):
        forbidden()
    status, ref = "ok", uid("res")
    if name in ("parse_order", "check_purchase_image"):
        box.order_input = sanitized(parse_source(box, name, p), hidden)
        data = {**box.order_input, "rows": box.order_input["lines"]}
        issues = [r["rowId"] for r in data["rows"] if not r["productId"]]
        warning = data.get("screenshotCheck", {}).get("warning")
        data["issues"] = issues + ([warning] if warning else [])
        if data["issues"] or not data["rows"]:
            status = "needs_clarification"
        summary = warning or f'已提取 {len(data["rows"])} 行，待核对。'
    elif name == "build_bilingual_order":
        draft = box.draft or box.session.get("workingDraft") or {}
        review = draft.get("bilingualReview") or {}
        if not (review.get("verified") and review.get("verifiedRef") == p["verifiedRef"] and
                review.get("verifiedBy") == box.repo.owner and review.get("binding") == binding(draft)):
            status, summary = "needs_clarification", "请先人工核对英文原单与匹配商品，未生成双语单。"
            data = {"rows": review.get("rows", [])}
        else:
            rows = [{**line, "rawText": row["rawText"], "sourceLocation": row["sourceLocation"]}
                    for line, row in zip(draft["lines"], review["rows"], strict=True)]
            data = tools_b.table("documents", "中英对照工作单", rows, "assistant_ledger", "人工核对原单全部行",
                                 resultRef=ref, verifiedRef=review["verifiedRef"])
            summary = "已生成中英对照工作单，可预览。"
            box.working_result = data
    elif name == "suggest_restock":
        if bool(p["shortageRef"]) == bool(p["alertRef"]):
            invalid("请指定一份授权缺口或预警。")
        params = p.get("parameters", {})
        pack, minimum = number(params.get("packSize", "1")), number(params.get("minimumOrderQty", "1"))
        source = box.repo.structured_result(box.sid, p["shortageRef"] or p["alertRef"])
        if source["kind"] != ("shortage" if p["shortageRef"] else "alerts"):
            invalid("请指定授权缺口或预警。")
        items = []
        for row in source["rows"]:
            qty = row.get("shortageQty")
            threshold = row.get("minStockQty", row.get("threshold"))
            available = row.get("actualAvailableQty", row.get("availableQty"))
            if qty is None and threshold is not None and available is not None:
                qty = Decimal(str(threshold)) - Decimal(str(available))
            if qty is not None:
                qty = Decimal(str(qty))
                qty = (max(minimum, qty)/pack).to_integral_value(rounding=ROUND_CEILING)*pack if qty > 0 else 0
            items.append({"rowId": row["rowId"], "productId": row.get("productId") or row.get("sku") or row.get("entityId"),
                          "suggestedQty": str(qty) if qty is not None else None})
        data = {"rows": items, "questions": ["供应商", "交期"]}
        summary = "建议数量按授权缺口计算，供应商和交期请另行确认。"
    elif name == "prepare_draft":
        box.draft = sanitized(prepare(box, p), hidden)
        box.draft["contentDigest"] = digest(box.draft)
        data, summary = deepcopy(box.draft), "已拟制临时草稿，未写入 ERP。"
    elif name == "validate_draft":
        if not box.draft or p["draftRef"] != box.draft["draftRef"]:
            invalid("临时稿已变化。")
        try:
            data = validate(box.repo, box.draft)
        except ErpAdapterError as exc:
            if exc.code not in ("AMENDMENT_SHIPPED_LOCKED", "DRAFT_NOT_EDITABLE", "STALE_REVISION"):
                raise
            data = {"valid": False, "issues": [exc.message], "code": exc.code, "warnings": [], "canRequestConfirm": False}
        box.draft["validation"] = data
        if not data["valid"]:
            status = "needs_clarification"
        summary = "；".join(data["issues"]) or "临时稿校验通过，尚未保存。"
    else:
        forbidden()  # Only confirmations.decide can dispatch an L3 tool.
    result = {"resultRef": ref, "status": status, "source": data.get("source", "assistant_ledger"),
              "scope": {"sessionId": box.sid}, "asOf": now_iso(), "complete": status == "ok",
              "warnings": [], "nextActions": [], "data": data, "summary": summary}
    box.repo.result(box.sid, box.rid, name, result)
    if name == "build_bilingual_order" and status == "ok":
        if box.repo.permissions()["summary"]["canExport"]:
            box.authorize("export_file", {"resultRef": ref})
            data["exports"] = [tools_b.export_file(box, data, {"fields": [], "format": "xlsx"})]
            box.exports = data["exports"]
    return result


def deliver(runner):
    box = runner.box
    request = box.trade
    if request["restock"]:
        result = box.session.get("workingResult") or {}
        if result.get("kind") not in ("alerts", "shortage"):
            return runner.finish("请先选择已授权的缺口或预警。", "awaiting_clarification")
        key = "alertRef" if result["kind"] == "alerts" else "shortageRef"
        params = {}
        for pattern, field in (("每箱|整包|包装量", "packSize"), ("起订量|最少采购", "minimumOrderQty")):
            match = re.search(r"(?:" + pattern + r")\s*(\d+)", box.message)
            if match:
                params[field] = match[1]
        out = runner.tool("suggest_restock", {key: result["resultRef"], "parameters": params})
        return runner.finish(out["summary"] + " ".join(f'{r["productId"]} {r["suggestedQty"] or "待核"}'
                                                        for r in out["data"]["rows"]))
    if request["save"]:
        with box.repo.store._connect() as conn:
            if conn.execute("SELECT 1 FROM agent_confirmations WHERE session_id=? AND status='pending_verification'",
                            (box.sid,)).fetchone():
                return runner.finish("原请求结果待核实，请先核对 ERP 原单，未再次发送。", "partial")
    if not box.file_ref and not box.session.get("workingDraft") and box.previous:
        for row in box.previous.get("rows", []):
            if row.get("fileRef") and re.search(r"[a-zA-Z]{3,}", row.get("rawText", "")):
                box.file_ref = row["fileRef"]
                break
    if box.file_ref:
        if request["image"]:
            runner.tool("check_purchase_image", {"imageRef": box.file_ref})
        else:
            runner.tool("parse_order", {"fileRef": box.file_ref})
    runner.tool("prepare_draft", {k: request[k] for k in ("docType", "action", "targetDocId")})
    draft = box.draft
    checked = runner.tool("validate_draft", {"draftRef": draft["draftRef"]})
    review = draft.get("bilingualReview")
    if review:
        bilingual = runner.tool("build_bilingual_order", {"verifiedRef": review.get("verifiedRef") or ""})
        if not review["verified"]:
            return runner.finish(bilingual["summary"], "awaiting_clarification", questions=review["rows"])
    if not checked["data"]["valid"]:
        return runner.finish(checked["summary"], "awaiting_clarification")
    if not request["save"]:
        return runner.finish(("中英对照工作单可预览。" if review else "") + "临时草稿已核对，未写入 ERP。")
    authorize_write(box.repo, draft)
    runner.finish("请核对草稿内容并点击确认或取消，尚未写入 ERP。", "awaiting_confirmation")
