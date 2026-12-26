"""Batch A reads. Only server-resolved products and prices enter a calculation."""

import csv
import io
import mimetypes
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import openpyxl
import pdfplumber
from pydantic import ValidationError

from ..erp.port import ErpAdapterError
from ..ingestion.inquiry_parser import _detect_columns
from ..matching.sku_matcher import _extract_spec_tokens, match_inquiry_item
from ..workflows.doc_preview import _parse_docx_bytes_preview, _parse_xlsx_bytes_preview
from . import knowledge, tools_b
from .audit import model_request, sanitized
from .permissions import evaluate_effective_permissions, require_tool
from .registry import B_INPUTS, C_INPUTS, D_INPUTS, INPUTS, PURCHASE, SALES, TOOL_REGISTRY
from .sessions import forbidden, invalid, now_iso, uid

PRIVATE = {"costPrice", "minimumSale", "minimumSaleRate", "purchasePrice", "contact", "contacts",
           "email", "phone", "mobile", "minimumSaleCheck", "cost", "bottomPrice"}
PRICE_FIELDS = {"salesPrice", "priceList", "rate", "unitPrice", "amount", "subtotal", "grandTotal", "priceSource", "priceEvidence", "priceBasis"}
QUANTITY = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(件|个|把|支|盒|箱|套|包|块|根|台|只|条|副|组|米|卷|袋|瓶|桶|盘|pieces?|nos|pcs?)(?![A-Za-z])", re.I)


def money(value):
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def number(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n <= 0 or n > Decimal("1e10") or n.as_tuple().exponent < -8:
            invalid("数量或单价无效，请核对。")
        return n
    except InvalidOperation:
        invalid("数量或单价无效，请核对。")


def text_row(text):
    m = QUANTITY.search(text)
    return {"rawText": text.strip()[:500], "quantity": m[1] if m else "", "uom": m[2] if m else ""}


def message_rows(message):
    parts = re.split(r"[\n；;，,、]|和(?=\s*\d)", message)
    rows = [text_row(p) for p in parts if p.strip() and
            (QUANTITY.search(p) or _extract_spec_tokens(p) or re.search("螺栓|螺母|扳手|钻头", p))]
    return rows or [text_row(message)]


def preview(meta, blob):
    kind = meta["format"]
    try:
        if kind in ("xlsx", "csv"):
            data = _parse_xlsx_bytes_preview(blob, meta["filename"])
        elif kind == "docx":
            data = _parse_docx_bytes_preview(blob)
        elif kind in ("png", "jpg", "jpeg", "webp"):
            data = {"kind": "image", "streamUrl": meta["streamUrl"]}
        elif kind == "txt":
            data = {"kind": "text", "content": blob.decode("utf-8-sig", errors="replace")[:50000]}
        else:
            data = {"kind": "pdf", "streamUrl": meta["streamUrl"]}
        return {"filename": meta["filename"], "fileKey": meta["fileRef"], "label": meta["filename"],
                "mimeType": mimetypes.guess_type(meta["filename"])[0] or "application/octet-stream",
                "sizeBytes": meta["sizeBytes"], "streamUrl": meta["streamUrl"],
                "downloadUrl": meta.get("downloadUrl", meta["streamUrl"] + "?download=1"),
                "previewDataUrl": meta["previewUrl"], **data}
    except Exception:
        invalid("无法预览该文件，请核对格式。")


def _table_rows(table, location):
    mapping = {}
    for pos, row in enumerate(table, start=1):
        cells = [str(x if x is not None else "").strip() for x in row]
        if not any(cells):
            continue
        if not mapping and pos <= 5:
            detected = _detect_columns(cells)
            if "rawText" in detected and len(detected) > 1:
                mapping = detected
                continue
        if not mapping and len(cells) == 1:
            item = text_row(cells[0])
        else:
            fields = mapping or {"rawText": 0, "quantity": 1, "uom": 2}
            item = {k: cells[i][:500] for k, i in fields.items()
                    if i < len(cells) and k in {"rawText", "quantity", "uom", "spec"}}
            if not item.get("rawText") or item["rawText"] in ("合计", "总计"):
                continue
            item["rawText"] = (item["rawText"] + " " + item.pop("spec", "")).strip()
            item.setdefault("quantity", "")
            item.setdefault("uom", "")
        yield {**item, "location": {**location, "line": pos, "rowNumber": pos}}


def _file_rows(meta, blob):
    kind = meta["format"]
    if kind == "xlsx":
        book = openpyxl.load_workbook(io.BytesIO(blob), read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book:
                if sheet.sheet_state == "visible":
                    yield from _table_rows(sheet.iter_rows(values_only=True), {"sheetName": sheet.title})
        finally:
            book.close()
    elif kind == "pdf":
        with pdfplumber.open(io.BytesIO(blob)) as pdf:
            for page in pdf.pages:
                lines = (page.extract_text() or "").splitlines()
                yield from _table_rows(([line] for line in lines), {"page": page.page_number})
    elif kind == "docx":
        for idx, block in enumerate(_parse_docx_bytes_preview(blob)["blocks"], 1):
            yield from _table_rows(block.get("rows") or [[block.get("text")]], {"block": idx})
    else:
        text = blob.decode("utf-8-sig", errors="replace")
        table = csv.reader(io.StringIO(text)) if kind == "csv" else (re.split(r"[\t|]", ln) for ln in text.splitlines())
        yield from _table_rows(table, {"sheetName": "CSV" if kind == "csv" else "正文"})


def parse_file(meta, blob):
    rows = []
    try:
        for idx, row in enumerate(_file_rows(meta, blob), 1):
            if idx > 200:
                return rows, ["仅处理前 200 行，请拆分文件后继续。"]
            loc = row["location"]
            source = loc.get("sheetName") or (f'第{loc["page"]}页' if "page" in loc else f'第{loc["block"]}段')
            rows.append({**row, "rowId": f"row_{idx}", "lineNo": idx, "fileRef": meta["fileRef"],
                         "sourceLocation": f'{source} 第{loc["line"]}行'})
    except Exception:
        invalid("无法解析文件，请检查文件格式。")
    return rows, [] if rows else ["没有可提取的文字或表格，请提供可复制的文本。"]


class _ScopedAliases:
    """The legacy matcher can fall back to a different customer. Only use authorized aliases here."""

    def __init__(self, store):
        self.store = store

    def find_sku_alias(self, text, customer_id):
        alias = self.store.find_sku_alias(text, customer_id)
        if alias and alias.get("customerId") in ("", customer_id):
            return alias
        return None


def match_row(row, products, customer, store):
    raw = row["rawText"]
    specs = _extract_spec_tokens(raw)
    kind = next((word for word in ("螺栓", "螺母", "扳手", "钻头") if word in raw), "")
    eligible, exact, partial = [], [], []
    for product in products:
        if kind and kind not in product["label"] and not any(kind in k for k in product.get("keywords", [])):
            continue
        identifiers = (product["id"], product.get("model") or "")
        known = _extract_spec_tokens((product.get("specification") or "") + " " + product["label"])
        identity = any(k and re.search(r"(?<![A-Za-z0-9-])" + re.escape(k) + r"(?![A-Za-z0-9-])", raw, re.I)
                       for k in identifiers)
        if identity or (specs and specs.issubset(known)):
            exact.append(product)
        elif specs and any(tok.startswith(q + "x") for tok in known for q in specs):
            partial.append(product)
        eligible.append(product)
    match = match_inquiry_item(raw_text=raw, customer_id=customer, products=eligible, store=_ScopedAliases(store))
    candidates = match["candidates"]
    if exact or partial:
        candidates = [{"productId": p["id"], "productName": p["label"], "specification": p.get("specification"),
                       "englishName": p.get("englishName"), "uom": p.get("uom"), "model": p.get("model"),
                       "confidence": 0.98 if exact else 0.6, "reason": "型号或规格命中" if exact else "缺少完整规格"}
                      for p in (exact or partial)[:5]]
    elif specs or not match["matched"]:
        candidates = []
    if not candidates:
        state = "unmatched"
    elif len(exact) > 1 or (not exact and (
            candidates[0]["confidence"] < .75 or
            (len(candidates) > 1 and candidates[0]["confidence"] - candidates[1]["confidence"] < .15)
            or candidates[0].get("source") == "fuzzy_semantic" and bool(kind))):
        state = "ambiguous"
    else:
        state = "matched"
    chosen = candidates[0] if state == "matched" else None
    return {**row, "rawText": model_request(raw)[:120], "status": state, "matchStatus": state, "selected": chosen, "candidates": candidates,
            "productId": chosen["productId"] if chosen else None,
            "productName": chosen["productName"] if chosen else None}


def adjustments_from(message, selections, rows, selected_ids):
    result = {key: {"rowId": key, "productId": val} for key, val in selections.items()}
    for part in re.split("[，,；;。\n]", message):
        found = re.search(r"第\s*([一二三四五六七八九十]|\d+)\s*行", part)
        ids = selected_ids
        if found:
            n = found[1]
            ids = ["row_" + str(int(n) if n.isdigit() else "一二三四五六七八九十".index(n) + 1)]
        if not ids and len(rows) == 1:
            ids = [rows[0]["rowId"]]
        qty = QUANTITY.search(part) or re.search(r"(?:调整为|改成|改为|数量)\s*(\d+(?:\.\d+)?)()", part)
        for key in ids:
            row = next((r for r in rows if r["rowId"] == key), None)
            if not row:
                invalid("当前工作稿没有指定行。")
            unit = re.search(r"单位(?:改成|改为|调整为|为)?\s*(件|个|把|支|盒|箱|套|包|块|根|台|只|条|副|组|米|卷|袋|瓶|桶|盘|pieces?|nos|pcs?)(?![A-Za-z])", part, re.I)
            if unit:
                result.setdefault(key, {"rowId": key}).update(uom=unit[1])
            if qty:
                result.setdefault(key, {"rowId": key}).update(quantity=qty[1], uom=qty[2] or row.get("uom"))
            if "选" in part:
                term = part.split("选")[-1].lstrip("择").strip()
                options = [c for c in row["candidates"] if term and
                           (term in c["productName"] or term in c["productId"] or term in (c.get("specification") or ""))]
                if len(options) == 1:
                    result.setdefault(key, {"rowId": key})["productId"] = options[0]["productId"]
    return list(result.values())


def adjust(rows, updates):
    changed = {u["rowId"]: u for u in updates}
    if set(changed) - {row["rowId"] for row in rows}:
        invalid("行引用不存在。")
    output = []
    for row in rows:
        update = changed.get(row["rowId"])
        if not update:
            output.append(row)
            continue
        item = {**row}
        if update.get("productId"):
            selected = next((c for c in row["candidates"] if c["productId"] == update["productId"]), None)
            if not selected:
                invalid("商品必须来自该行的授权候选。")
            item.update(productId=selected["productId"], productName=selected["productName"],
                        selected=selected, status="matched", matchStatus="matched")
        if update.get("quantity") is not None:
            item["quantity"] = str(number(update["quantity"]))
        if update.get("uom"):
            item["uom"] = update["uom"]
        for key in ("amount", "subtotal", "rate", "unitPrice", "priceSource", "priceList", "priceBasis", "priceEvidence"):
            item.pop(key, None)
        output.append(item)
    return output


def calculate_quote(rows, previous, customer):
    old = {r["rowId"]: r for r in (previous or {}).get("rows", [])}
    total, changes, output = Decimal(0), [], []
    for row in rows:
        before = old.get(row["rowId"])
        if row == before and row.get("subtotal") is not None:
            total += Decimal(row["subtotal"])
        elif row.get("unitPrice") is not None:
            amount = money(number(row["quantity"]) * number(row["unitPrice"]))
            row = {**row, "amount": amount, "subtotal": amount}
            total += Decimal(amount)
        output.append(row)
        if before and before != row:
            changes.append({"rowId": row["rowId"], **{
                k: {"before": before.get(k), "after": row.get(k)}
                for k in ("quantity", "unitPrice", "subtotal", "uom", "productId")}})
    complete = bool(rows) and all(r.get("subtotal") is not None for r in output)
    delta = money(total - Decimal(previous["grandTotal"])) if previous and previous.get("grandTotal") and complete else None
    diffs = [{"rowId": change["rowId"], "lineNo": int(change["rowId"].split("_")[1]), "field": key, **pair}
             for change in changes for key, pair in change.items()
             if key != "rowId" and pair["before"] != pair["after"]]
    return {"version": (previous or {}).get("version", 0) + 1, "rows": output, "lines": output,
            "diffs": diffs, "previousGrandTotal": (previous or {}).get("grandTotal"), "deltaGrandTotal": delta,
            "isTemporary": True, "savedToErp": False, "unmatchedLines": [r for r in output if r.get("matchStatus") == "unmatched"],
            "customerId": customer, "currency": "CNY", "grandTotal": money(total) if complete else None,
            "complete": complete, "saved": False, "differences": {"rows": changes, "grandTotalDelta": delta}}


class Toolbox:
    def __init__(self, sessions, detail, rid, message, file_ref=None, updates=None):
        self.repo, self.session, self.rid = sessions, detail, rid
        self.sid, self.message, self.file_ref = detail["id"], message, file_ref
        self.previous = detail.get("workingQuote")
        self.updates = updates or []
        self.rows, self.customer = [], ""
        self.quote = self.options = None
        self.refs, self.warnings = {}, []
        self.working_result, self.exports = None, []
        self.draft, self.order_input, self.trade = None, None, None
        self.migration, self.page_action = None, None
        if self.updates and self.previous:
            self.rows = adjust(self.previous["rows"], self.updates)
            self.customer = self.previous["customerId"]

    def authorize(self, name, args):
        try:
            if name not in INPUTS or not TOOL_REGISTRY[name]["enabledInBatch"]:
                forbidden()
            self.repo.get(self.sid, fresh=True)
            scope = {"ownerOperator": self.repo.owner, "companyId": self.session["companyId"]}
            if name == "read_document" or (name in ("preview_document", "list_attachments")
                                            and isinstance(args, dict) and not args.get("fileRef")
                                            and (name == "preview_document" or args.get("docId"))):
                scope["docType"] = "quotation"
            if name in ("prepare_draft", "search_documents") and isinstance(args, dict) and isinstance(args.get("docType"), str):
                scope["docType"] = args["docType"]
            perm = evaluate_effective_permissions(self.repo.actor, self.repo.store, {"readOnly": True}, scope)
            require_tool(perm, name)
            spec = next(t for t in perm["tools"] if t["toolId"] == name)
            if spec["requireExtraConfirm"]:
                raise ErpAdapterError(403, "CONFIRMATION_REQUIRED", "岗位策略要求额外确认。")
            blocked = set(perm["blockedFields"])
            if name in ("prepare_draft", "validate_draft", "resolve_price", "calculate_quote", "read_document") and PRICE_FIELDS & blocked:
                forbidden()
            if (name in ("calculate_quote", "resolve_price") and {"quantity", "rows", "lines", "uom", "productId"} & blocked
                    or name == "read_file" and {"rows", "text", "rawText"} & blocked):
                forbidden()
            try:
                params = INPUTS[name].model_validate(args).model_dump(exclude_none=True)
            except ValidationError:
                invalid("工具参数格式不符或存在未定义字段。")
            if params.get("fileRef") and not re.fullmatch(r"file_[0-9a-f]{32}", params["fileRef"]):
                invalid("文件必须使用授权附件引用。")
            if params.get("docId"):
                if name == "read_knowledge":
                    base_doc_id, parsed_ver, parsed_sec = knowledge.parse_knowledge_ref(
                        params["docId"], params.get("section", "")
                    )
                    if (not base_doc_id or not re.fullmatch(r"[\w.-]+", base_doc_id) or ".." in base_doc_id
                            or (parsed_ver and not re.fullmatch(r"[\w.-]{1,32}", parsed_ver))
                            or (parsed_sec and not re.fullmatch(r"[\w.-]{1,32}", parsed_sec))):
                        invalid("资料编号无效。")
                    params["docId"] = f"{base_doc_id}@{parsed_ver}" if parsed_ver else base_doc_id
                    if parsed_sec and not params.get("section"):
                        params["section"] = parsed_sec
                elif not re.fullmatch(r"[\w.-]+", params["docId"]) or ".." in params["docId"]:
                    invalid("资料编号无效。")
            if any(not re.fullmatch(r"row_\d+", row) for row in params.get("rowIds", [])):
                invalid("行号无效。")
            if name in B_INPUTS:
                for key in ("resultRef", "demandRef", "stockRef", "leftRef", "rightRef"):
                    if key in params and not re.fullmatch(r"res_[0-9a-f]{32}", params[key]):
                        invalid("只能使用当前会话生成的结果引用。")
                if any(not re.fullmatch(r"res_[0-9a-f]{32}", ref) for ref in params.get("resultRefs", [])):
                    invalid("只能使用当前会话生成的结果引用。")
                if name == "get_stock" and params["warehouses"] and perm["scopes"]["warehouses"] is not None:
                    if not set(params["warehouses"]).intersection(perm["scopes"]["warehouses"]):
                        forbidden()
                return params, blocked | PRIVATE
            for k in ("resultRef", "priceRef"):
                if params.get(k) and params[k] not in self.refs:
                    invalid("结果引用不属于本轮。")
            return params, blocked | PRIVATE
        except ErpAdapterError as exc:
            self.repo.store.record_audit(self.repo.owner, self.repo.actor["role"], "agent_tool_denied",
                                         "AgentRun", self.rid, exc.code, {"toolId": name if name in INPUTS else "unknown"})
            raise

    def invoke(self, name, args):
        params, hidden = self.authorize(name, args)
        try:
            if name in C_INPUTS:
                from .tools_c import invoke_c
                return invoke_c(self, name, params, hidden)
            if name in D_INPUTS:
                from .tools_d import invoke_d
                return invoke_d(self, name, params, hidden)
            if name in B_INPUTS:
                return tools_b.invoke_b(self, name, params)
            data, summary, status, warnings = self.execute(name, params)
        except ErpAdapterError as exc:
            if exc.status_code in (401, 403):
                self.repo.store.record_audit(self.repo.owner, self.repo.actor["role"], "agent_tool_denied",
                                             "AgentRun", self.rid, exc.code, {"toolId": name})
            raise
        ref = uid("result")
        result = {"status": status, "resultRef": ref, "source": TOOL_REGISTRY[name]["dataSource"],
                  "scope": {"companyId": self.session["companyId"], "sessionId": self.sid},
                  "asOf": now_iso(), "complete": status in ("ok", "empty"), "warnings": warnings,
                  "nextActions": ["补充资料"] if status == "needs_clarification" else [],
                  "data": sanitized(data, hidden), "summary": summary}
        self.refs[ref] = result
        self.repo.result(self.sid, self.rid, name, result)
        return result

    def catalog(self):
        if self.repo.actor["authMode"] == "erpnext_session" and self.repo.erp.mode_name != "erpnext":
            raise ErpAdapterError(501, "LIVE_UNAVAILABLE", "实站商品接口未连接。")
        if self.options is None:
            self.options = sanitized(self.repo.erp.agent_catalog(**self.repo.kw), PRIVATE)
        return self.options

    def price(self, ids):
        if not self.customer or not self.rows:
            invalid("请先匹配客户和商品。")
        products = {p["id"]: p for p in self.catalog()["products"]}
        updated, warnings = [], []
        for row in self.rows:
            if row.get("unitPrice") or row.get("matchStatus") != "matched" or (ids and row["rowId"] not in ids):
                updated.append(row)
                continue
            prod = products[row["productId"]]
            uom = row.get("uom") or prod["uom"]
            if not row.get("quantity") or (uom != prod["uom"] and uom not in prod.get("uomConversions", {})):
                warnings.append(f'{row["rowId"]} 数量或单位待核对。')
                updated.append(row)
                continue
            q = self.repo.erp.resolve_price_quote(**self.repo.kw, company_id=self.session["companyId"],
                customer_id=self.customer, product_id=prod["id"], quantity=str(number(row["quantity"])),
                posting_date=date.today().isoformat(), uom=uom)
            selected = q.get("selected") or {}
            if not selected.get("rate") or selected.get("source") == "none" or q.get("uomWarning"):
                warnings.append(f'{row["rowId"]} 缺少可靠的取价依据。')
                updated.append(row)
                continue
            rate = str(number(selected["rate"]))
            updated.append({**row, "unitPrice": rate, "rate": rate, "uom": uom,
                            "priceSource": selected.get("sourceLabel") or "来源未提供",
                            "priceBasis": f'{selected.get("sourceLabel") or "来源未提供"} · {q.get("priceList", "")}',
                            "priceList": q.get("priceList", ""), "priceEvidence": {
                                "source": selected.get("source"), "priceList": q.get("priceList", ""),
                                "customerId": self.customer, "date": date.today().isoformat(), "uom": uom}})
        self.rows = updated
        return {"rows": updated}, "已核对客户销售价与计量单位", "partial" if warnings else "ok", warnings

    def document(self, p):
        doc = self.session.get("activeDocRef") or {}
        doc_id = p["docId"] or doc.get("docId")
        kind = p["docType"] or doc.get("docType") or "Quotation"
        if (kind.lower() not in ("quotation", "报价单") or not doc_id
                or (self.repo.actor["authMode"] == "erpnext_session" and self.repo.erp.mode_name != "erpnext")):
            return {}, "当前数据源尚未接通该单据读取接口", "unavailable", []
        if not re.fullmatch(r"[\w.-]+", doc_id) or ".." in doc_id:
            invalid("无效单号。")
        try:
            raw = self.repo.erp.get_quotation(**self.repo.kw, quotation_id=doc_id)
        except ErpAdapterError as exc:
            if self.repo.erp.mode_name == "erpnext" and exc.status_code in (404, 405, 501, 502, 503):
                return {}, "实站报价单读取接口不可用或未找到指定单据，无法核实原单。", "unavailable", []
            if exc.status_code != 404 or self.repo.erp.mode_name != "synthetic":
                raise
            raw = (self.repo.store.get_quotation_record(doc_id) or {}).get("payload")
            if not raw:
                return {}, "未找到报价单", "empty", []
        scopes = self.repo.permissions()["scopes"]
        if scopes["warehouses"] is not None and any(
                (line.get("warehouse") or line.get("warehouseId")) not in scopes["warehouses"]
                for line in raw.get("lines", [])):
            forbidden()
        if raw.get("companyId") != self.session["companyId"]:
            forbidden()
        raw_status = str(raw.get("status") or "").strip()
        lower_status = raw_status.lower()
        raw_erp = str(raw.get("erpStatus") or "").strip()
        if raw.get("docstatus") is not None:
            ds = int(raw["docstatus"])
        elif lower_status == "cancelled" or raw_erp == "Cancelled" or raw.get("isCancelled"):
            ds = 2
        elif lower_status in ("submitted", "open", "ordered"):
            ds = 1
        else:
            ds = 0
        is_cancelled = bool(raw.get("isCancelled")) or ds == 2 or lower_status == "cancelled" or raw_erp == "Cancelled"
        valid_till = str(raw.get("validTill") or "").strip()
        is_expired = bool(raw.get("isExpired")) or raw_erp == "Expired" or lower_status == "expired"
        if not is_expired and valid_till:
            try:
                is_expired = date.fromisoformat(valid_till[:10]) < date.today()
            except ValueError:
                pass
        is_lost = raw_erp == "Lost" or lower_status == "lost"
        is_effective = bool(
            not is_cancelled and not is_expired and not is_lost and ds == 1 and raw_erp not in ("Lost", "Expired", "Cancelled")
        )
        warnings = []
        warning = raw.get("warning") or ""
        if is_cancelled:
            effective_status = "cancelled"
            warning = warning or "该报价单已撤销，不可作为有效报价引用"
            warnings.append(warning)
        elif is_expired:
            effective_status = raw_status or ("submitted" if ds == 1 else "draft")
            warning = warning or "该报价单已过期，请重新核价"
            warnings.append(warning)
        elif is_lost:
            effective_status = raw_status or ("submitted" if ds == 1 else "draft")
            warning = warning or "该报价单已失单失效，不可作为有效报价引用"
            warnings.append(warning)
        else:
            effective_status = raw_status or ("submitted" if ds == 1 else "draft")

        data = {
            k: raw.get(k)
            for k in ("id", "revision", "customerId", "grandTotal", "currency", "priceList")
        }
        data.update(
            status=effective_status,
            docstatus=2 if is_cancelled else ds,
            erpStatus=raw_erp,
            validTill=valid_till,
            isCancelled=is_cancelled,
            isExpired=is_expired,
            isEffective=is_effective,
        )
        if warning:
            data["warning"] = warning
        data["lines"] = [{k: line.get(k) for k in ("productId", "productName", "quantity", "rate", "amount", "uom")}
                         for line in raw.get("lines", [])]
        summary = "已读取授权报价单" + ("，页面未保存内容未纳入" if doc.get("isDirty") else "")
        if warning:
            summary += f"（{warning}）"
        return data, summary, "ok", warnings

    def execute(self, name, p):
        status, warnings = "ok", []
        if name == "get_context":
            data = {k: self.session[k] for k in ("activeDocRef", "contextConflict", "constraints", "selectedRowIds")}
            data["workingQuote"] = self.previous
            summary = "已读取本会话的工作对象"
        elif name in ("search_knowledge", "read_knowledge"):
            if p.get("date"):
                try:
                    p["today"] = date.fromisoformat(p.pop("date")).isoformat()
                except ValueError:
                    invalid("资料日期无效。")
            else:
                p.pop("date", None)
            items, warnings = knowledge.lookup(self.repo.actor["canonicalRoles"], **p)
            data, summary = {"sections": items}, f"找到 {len(items)} 条有效依据"
            status = "conflict" if warnings else ("ok" if items else "empty")
            if warnings:
                summary = warnings[0]
        elif name == "list_attachments":
            files = (self.repo.document_attachments(self.sid, p["docId"]) if p["docId"]
                     else self.session["attachments"])
            data, summary = {"attachments": files}, f"找到 {len(files)} 份会话附件"
            status = "ok" if files else "empty"
        elif name == "read_file":
            rows, warnings = parse_file(*self.repo.file(self.sid, p["fileRef"]))
            if p["sheetName"]:
                rows = [row for row in rows if row["location"].get("sheetName") == p["sheetName"]]
            if p.get("page"):
                rows = [row for row in rows if row["location"].get("page") == p["page"]]
            if not rows and not warnings:
                warnings = ["该页或工作表没有可提取的行。"]
            self.rows, self.warnings = rows, warnings
            data, summary = {"rows": rows}, f"解析到 {len(rows)} 行资料"
            status = "partial" if warnings else "ok"
        elif name == "find_partner":
            kind = "suppliers" if p["kind"] in ("supplier", "供应商") else "customers"
            if not set(self.repo.actor["canonicalRoles"]).intersection(PURCHASE if kind == "suppliers" else SALES):
                forbidden()
            text = re.sub(r"\s", "", p["code"] or p["name"] or self.message).lower()
            if kind == "suppliers" and self.repo.erp.mode_name == "erpnext":
                candidates = self.repo.erp.get_order_options(**self.repo.kw, order_type="purchase_order")["partners"]
            else:
                candidates = self.catalog().get(kind, [])
            def matches_text(candidate):
                if p["code"]:
                    return candidate["id"].lower() == text
                for key in (candidate["id"], candidate["label"], *candidate.get("aliases", [])):
                    if key:
                        token = re.sub(r"\s", "", key).lower()
                        if token and re.search(re.escape(token) + r"(?![a-z0-9_-])", text):
                            return True
                return False

            matches = [c for c in candidates if matches_text(c)]
            if kind == "customers":
                if self.customer and (len(matches) != 1 or matches[0]["id"] != self.customer):
                    invalid("已有询价客户，请另行确认客户后再取价。")
                self.customer = matches[0]["id"] if len(matches) == 1 else ""
            data = {"partners": [{k: c[k] for k in ("id", "label", "priceList") if k in c} for c in matches]}
            if not matches:
                data["availablePartners"] = [{k: c[k] for k in ("id", "label")}
                                             for c in candidates[:10]]
            summary = f"找到 {len(matches)} 个往来单位"
            status = "ok" if len(matches) == 1 else "needs_clarification"
        elif name == "match_items":
            if self.updates:
                invalid("续聊时只允许调整用户指定的行。")
            raw = self.rows or [text_row(x) if isinstance(x, str) else x for x in p["rows"]] or message_rows(self.message)
            self.rows = [match_row({"rowId": f"row_{i}", "lineNo": i, **r}, self.catalog()["products"], self.customer,
                                   self.repo.store) for i, r in enumerate(raw, 1)]
            data = {"rows": self.rows}
            counts = [r["matchStatus"] for r in self.rows]
            summary = f"匹配 {counts.count('matched')} 行，待核 {counts.count('ambiguous')} 行，未匹配 {counts.count('unmatched')} 行"
            if "ambiguous" in counts:
                status = "needs_clarification"
            elif "unmatched" in counts:
                status = "partial" if "matched" in counts else "empty"
        elif name == "get_item":
            items = [{k: prod.get(k) for k in ("id", "label", "model", "specification", "englishName", "uom", "uomConversions")}
                     for prod in self.catalog()["products"] if prod["id"] in p["skus"]]
            data, summary = {"items": items}, f"已核对 {len(items)} 件商品"
            status = "ok" if items else "empty"
        elif name == "resolve_price":
            return self.price(p["rowIds"])
        elif name == "calculate_quote":
            if p["adjustments"] and p["adjustments"] != self.updates:
                invalid("调整必须与本人本轮提出的行和数量一致。")
            if not self.rows or any(not r.get("matchStatus") or
                                    (r["matchStatus"] == "matched" and not r.get("unitPrice")) for r in self.rows):
                invalid("请先完成商品匹配和授权取价。")
            self.quote = calculate_quote(self.rows, self.previous, self.customer)
            data, summary = self.quote, "已完成会话内试算，未保存业务单据"
            if not self.quote["complete"]:
                status, summary = "partial", "仅试算已核对行，未计算整单合计"
        elif name == "preview_document":
            if p["fileRef"]:
                meta, _ = self.repo.file(self.sid, p["fileRef"])
                data = {"previewRef": meta["previewUrl"]}
            else:
                require_tool(self.repo.permissions(), "read_document")
                doc, summary, status, warnings = self.document({"docId": p["docId"], "docType": "Quotation"})
                if not doc:
                    return doc, summary, status, warnings
                doc_id = doc["id"]
                live = self.repo.erp.mode_name == "erpnext"
                path = f"erp-doc/Quotation/{doc_id}/bundle" if live else f"quotation/{doc_id}/files"
                data = {"previewRef": f"/api/v2/documents/{path}"}
            summary = "打开预览时将重新校验权限"
        else:
            return self.document(p)
        return data, summary, status, warnings
