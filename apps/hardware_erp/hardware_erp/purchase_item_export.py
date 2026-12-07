"""Read-only, session-scoped Purchase Order item summary."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import re
from stat import S_ISREG
from typing import NamedTuple
from urllib.parse import quote

import frappe
from frappe.permissions import can_export
from frappe.utils import getdate, today
from PIL import Image, ImageOps
from werkzeug.wrappers import Response

from .business_api import ApiError
from .export_access import AuthorizedExport, _number, _sum, format_selected_label, parse_csv_ids
from .export_xlsx import render_xlsx

ORDER, LINE = "Purchase Order", "Purchase Order Item"
RECEIPT, RECEIPT_LINE = "Purchase Receipt", "Purchase Receipt Item"
LAYOUT = "purchase_item_summary"
MAX_ORDERS, MAX_RECEIPTS, MAX_LINES = 500, 2000, 10000
MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_IMAGES = 512 * 1024, 4_000_000, 200
EPSILON = Decimal("0.000001")
ZERO = Decimal(0)
TEXT = {
    "item_name": "item_name", "specification": "custom_trade_specification",
    "model": "custom_trade_model", "brand": "brand",
}
MEASURES = ("ordered_qty", "ordered_amount", "received_qty", "received_amount",
            "difference_qty", "difference_amount")
STATUSES = {"active": "未撤销", "draft": "草稿", "submitted": "已提交",
            "cancelled": "已撤销", "all": "全部"}
DOCSTATUSES = {"active": [0, 1], "draft": [0], "submitted": [1], "cancelled": [2], "all": [0, 1, 2]}
COMPLETION = {"complete": "已完成", "partial": "部分完成", "open": "未完成", "unknown": "待核对"}
FILTER_FIELDS = {"supplier": "supplier", "order_id": "name", "currency": "currency"}
PENDING = {
    "received_amount": "待确认入库计价、税费、汇率及退货规则。",
    "difference_amount": "待确认入库金额后计算。",
}


class OrderLine(NamedTuple):
    order: object
    row: object
    unit: str | None
    ordered_qty: Decimal | None
    ordered_amount: Decimal | None
    received_qty: Decimal | None
    received_amount: Decimal | None
    sources: list


def invalid(message):
    return ApiError(400, "INVALID_PURCHASE_EXPORT_QUERY", message)


def forbidden(message):
    return ApiError(403, "PURCHASE_EXPORT_FORBIDDEN", message)


def parse_query(args):
    if set(args) - {*FILTER_FIELDS, "company", "warehouse", "item", "items", "order_ids",
                    "from_date", "to_date", "receipt_cutoff", "order_status", "completion_status", "preview"}:
        raise invalid("包含不可用筛选项。")
    query = {}
    for key, value in args.items():
        if len(args.getlist(key)) != 1 or not value.strip():
            raise invalid("筛选项必须为单个有效值。")
        if key in ("items", "order_ids"):
            query[key] = parse_csv_ids(value, MAX_ORDERS, invalid)
            continue
        if len(value) > 140:
            raise invalid("筛选项必须为单个有效值。")
        query[key] = value.strip()
    if "company" not in query:
        raise invalid("请选择公司。")
    for key in ("from_date", "to_date", "receipt_cutoff"):
        if key in query:
            try:
                parsed = date.fromisoformat(query[key])
                if parsed.isoformat() != query[key] or parsed.year < 1900:
                    raise ValueError
                query[key] = parsed
            except ValueError:
                raise invalid("请使用 YYYY-MM-DD 格式的日期。") from None
    if "from_date" in query and "to_date" in query and query["from_date"] > query["to_date"]:
        raise invalid("起始日期不得晚于结束日期。")
    query.setdefault("receipt_cutoff", getdate(today()))
    query.setdefault("order_status", "active")
    if query["order_status"] not in STATUSES or (
        "completion_status" in query and query["completion_status"] not in COMPLETION
    ):
        raise invalid("请选择有效的订单状态或完成状态。")
    if "preview" in query and (
        query["preview"] != "synthetic" or os.environ.get("ERP_EXPORT_SYNTHETIC_SITE") != frappe.local.site
    ):
        raise invalid("合成预览仅在专用验收站启用。")
    return query


def difference(ordered, received):
    return ordered - received if ordered is not None and received is not None else None


def thumbnail(url, private):
    prefix = "/private/files/" if private else "/files/"
    if not url.startswith(prefix):
        return None
    filename = url[len(prefix):]
    if not re.fullmatch(r"[^/\\%?#\x00-\x1f]+\.(?:png|jpe?g)", filename, re.IGNORECASE):
        return None
    expected = "PNG" if filename.lower().endswith(".png") else "JPEG"
    root = Path(frappe.get_site_path()).resolve()
    directory = root / ("private" if private else "public") / "files"
    try:
        if directory.resolve(strict=True) != directory:
            return None
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(source.fileno())
                if not S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_IMAGE_BYTES:
                    return None
                data = source.read(MAX_IMAGE_BYTES + 1)
        finally:
            os.close(dir_fd)
        if len(data) > MAX_IMAGE_BYTES:
            return None
        with Image.open(BytesIO(data), formats=[expected]) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS or getattr(image, "n_frames", 1) != 1:
                return None
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.thumbnail((144, 54), Image.Resampling.LANCZOS)
            # Fresh pixels strip source metadata and resolution before embedding.
            result = Image.new("RGBA", image.size)
            result.paste(image)
            output = BytesIO()
            result.save(output, format="PNG")
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


class PurchaseItemSummary(AuthorizedExport):
    def __init__(self, query, download):
        super().__init__(query, download)
        self.preview = query.get("preview") == "synthetic"
        self.products = {}
        self.images = {}
        self.image_count = 0

    @staticmethod
    def limit_error():
        return ApiError(422, "PURCHASE_EXPORT_LIMIT", "结果超过查询上限，请缩小时间范围或指定单号。")

    def orders(self):
        q = self.query
        fields = self.readable_fields(ORDER)
        line_fields = self.readable_fields(LINE, ORDER)
        required = {"company", "items", "transaction_date", "docstatus", "supplier"}
        required.update(field for key, field in FILTER_FIELDS.items() if key in q)
        if "order_ids" in q:
            required.add("name")
        if not required <= fields or not {"item_code", "warehouse"} <= line_fields:
            raise forbidden("无权读取采购订单范围字段或使用所选筛选项。")
        if not self.in_scope("Company", self.company, ORDER, LINE) or not frappe.get_list(
            "Company", filters={"name": self.company}, pluck="name", limit=1,
        ):
            raise forbidden("无权访问所选公司。")
        if "warehouse" in q and (
            not self.in_scope("Warehouse", q["warehouse"], ORDER, LINE, RECEIPT, RECEIPT_LINE)
            or not frappe.get_list("Warehouse", filters={"name": q["warehouse"], "company": self.company},
                                   pluck="name", limit=1)
        ):
            raise forbidden("无权访问所选仓库。")
        filters = [[ORDER, "company", "=", self.company],
                   [ORDER, "docstatus", "in", DOCSTATUSES[q["order_status"]]]]
        filters.extend([ORDER, field, "=", q[key]] for key, field in FILTER_FIELDS.items() if key in q)
        if "order_ids" in q:
            filters.append([ORDER, "name", "in", q["order_ids"]])
        for key, op in (("from_date", ">="), ("to_date", "<=")):
            if key in q:
                filters.append([ORDER, "transaction_date", op, q[key].isoformat()])
        count = 0
        for doc in self.documents(ORDER, filters, MAX_ORDERS):
            if self.download and not doc.has_permission("export"):
                continue
            if not self.in_scope("Supplier", doc.supplier, ORDER, LINE):
                continue
            count += len(doc.items)
            if count > MAX_LINES:
                raise self.limit_error()
            lines = [
                row for row in doc.items
                if row.item_code and self.in_scope("Item", row.item_code, ORDER, LINE)
                and self.in_scope("Warehouse", self.warehouse(doc, row), ORDER, LINE)
                and ("warehouse" not in q or self.warehouse(doc, row) == q["warehouse"])
            ]
            if lines and ("item" not in q or any(row.item_code == q["item"] for row in lines)) and (
                "items" not in q or any(row.item_code in q["items"] for row in lines)
            ):
                yield doc, lines

    def warehouse(self, doc, line):
        if line.warehouse:
            return line.warehouse
        return doc.set_warehouse if "set_warehouse" in self.readable_fields(ORDER) else None

    def receipt_rows(self, order_lines):
        required_parent = {"company", "items", "docstatus", "posting_date", "is_return",
                           "return_against", "supplier"}
        required_line = {"purchase_order", "purchase_order_item", "purchase_receipt_item",
                         "item_code", "warehouse", "qty", "received_qty", "stock_qty", "stock_uom",
                         "rejected_qty", "return_qty_from_rejected_warehouse"}
        if not order_lines:
            return {}
        if (not frappe.has_permission(RECEIPT, "read")
                or not self.in_scope("Company", self.company, RECEIPT, RECEIPT_LINE)
                or not required_parent <= self.readable_fields(RECEIPT)
                or not required_line <= self.readable_fields(RECEIPT_LINE, RECEIPT)):
            return None
        filters = [[RECEIPT, "company", "=", self.company], [RECEIPT, "docstatus", "=", 1],
                   [RECEIPT_LINE, "purchase_order_item", "in", sorted(order_lines)]]
        records = defaultdict(list)
        count = 0
        for receipt in self.documents(RECEIPT, filters, MAX_RECEIPTS, child=RECEIPT_LINE):
            count += len(receipt.items)
            if count > MAX_LINES:
                raise self.limit_error()
            for line in receipt.items:
                if line.purchase_order_item not in order_lines:
                    continue
                if (not self.in_scope("Warehouse", line.warehouse, ORDER, LINE, RECEIPT, RECEIPT_LINE)
                        or not self.in_scope("Supplier", receipt.supplier, RECEIPT, RECEIPT_LINE)
                        or not self.in_scope("Item", line.item_code, RECEIPT, RECEIPT_LINE)):
                    # The authorized candidates cannot establish the line's complete history.
                    records[line.purchase_order_item].append(None)
                    continue
                records[line.purchase_order_item].append((receipt, line))
        return records

    def received(self, order, row, unit, currency, records):
        if not unit:
            return None, None, []
        if order.docstatus == 0:
            return ZERO, ZERO if self.preview and currency else None, []
        if order.docstatus != 1 or records is None:
            return None, None, []
        line_fields = self.readable_fields(LINE, ORDER)
        if not {"received_qty", "returned_qty"} <= line_fields:
            return None, None, []
        native_net, native_returns = _number(row.received_qty), _number(row.returned_qty)
        if native_net is None or native_returns is None:
            return None, None, []
        matches = records.get(row.name, [])
        if None in matches:
            return None, None, []
        originals = {line.name: (receipt, line) for receipt, line in matches if not receipt.is_return}
        raw_net = raw_returns = stock_qty = ZERO
        amounts, sources = [], []
        for receipt, line in matches:
            qty, gross, stock = (_number(line.get(field)) for field in ("qty", "received_qty", "stock_qty"))
            if (not line.warehouse or receipt.supplier != order.supplier or line.purchase_order != order.name
                    or line.item_code != row.item_code or line.stock_uom != unit
                    or line.rejected_qty or line.return_qty_from_rejected_warehouse
                    or None in (qty, gross, stock) or qty != gross):
                return None, None, []
            if receipt.is_return:
                original = originals.get(line.purchase_receipt_item)
                if not original:
                    return None, None, []
                source, source_line = original
                if (source.name != receipt.return_against or source_line.warehouse != line.warehouse
                        or getdate(source.posting_date) > getdate(receipt.posting_date)
                        or qty > 0 or stock > 0):
                    return None, None, []
                raw_returns -= qty
            elif qty < 0 or stock < 0:
                return None, None, []
            raw_net += gross
            if getdate(receipt.posting_date) > self.query["receipt_cutoff"] or (
                "warehouse" in self.query and self.query["warehouse"] != line.warehouse
            ):
                continue
            stock_qty += stock
            if self.preview:
                amounts.append(self.receipt_amount(receipt, line, currency))
                sources.append({"receipt_id": receipt.name, "receipt_line_id": line.name,
                                "original_receipt_line_id": line.purchase_receipt_item or None,
                                "order_id": order.name, "order_line_id": row.name})
        # The native pair includes stock-updating invoices and inaccessible
        # receipts. Both checks must agree with the authorized receipt history.
        if abs(native_net - raw_net) > EPSILON or abs(native_returns - raw_returns) > EPSILON:
            return None, None, []
        amount = _sum(amounts) if amounts else ZERO
        return stock_qty, amount if self.preview and currency else None, sources

    def receipt_amount(self, receipt, line, currency):
        if (not currency or "currency" not in self.readable_fields(RECEIPT)
                or receipt.currency != currency
                or "net_amount" not in self.readable_fields(RECEIPT_LINE, RECEIPT)):
            return None
        return _number(line.net_amount)

    def product(self, item):
        if item not in self.products:
            product = None
            if self.in_scope("Item", item, "Item") and frappe.get_list(
                "Item", filters={"name": item}, pluck="name", limit=1,
            ):
                try:
                    candidate = frappe.get_doc("Item", item)
                    if candidate.has_permission("read"):
                        product = candidate
                except frappe.DoesNotExistError:
                    pass
            self.products[item] = product
        return self.products[item]

    def image(self, url, doctype, name, field):
        if not url or not url.startswith(("/files/", "/private/files/")):
            return None
        key = (url, doctype, name, field)
        if key not in self.images:
            self.images[key] = None
            if len(self.images) > MAX_IMAGES:
                return None
            matches = frappe.get_list("File", filters={
                "file_url": url, "attached_to_doctype": doctype, "attached_to_name": name,
                "is_folder": 0,
            }, pluck="name", limit=10)
            for file_id in matches:
                try:
                    file = frappe.get_doc("File", file_id)
                except frappe.DoesNotExistError:
                    continue
                if (file.file_url != url or file.attached_to_doctype != doctype or file.attached_to_name != name
                        or file.attached_to_field not in (None, "", field)
                        or file.file_size and file.file_size > MAX_IMAGE_BYTES or not file.is_downloadable()):
                    continue
                image = thumbnail(url, file.is_private)
                if image:
                    self.images[key] = image
                    break
        return self.images[key]

    def describe(self, entries, item):
        line_fields = self.readable_fields(LINE, ORDER)
        item_fields = self.readable_fields("Item")
        product = self.product(item) if set(TEXT.values()) & item_fields or "image" in item_fields else None
        result = {}
        for key, field in TEXT.items():
            result[key] = None
            if field in line_fields:
                result[key] = next((entry.row.get(field) for entry in entries if entry.row.get(field)), None)
            if not result[key] and product and field in item_fields:
                result[key] = product.get(field)
        result["item_name"] = result["item_name"] or item
        if self.download and self.image_count < MAX_IMAGES:
            if "image" in line_fields:
                for entry in entries:
                    image = self.image(entry.row.image, ORDER, entry.order.name, "image")
                    if image:
                        result["image"] = image
                        break
            if "image" not in result and product and "image" in item_fields:
                result["image"] = self.image(product.image, "Item", product.name, "image")
            self.image_count += bool(result.get("image"))
        return result

    def read(self):
        if not frappe.has_permission(ORDER, "read"):
            raise forbidden("无权读取采购订单。")
        if self.download and not (can_export(ORDER) or can_export(ORDER, is_owner=True)):
            raise forbidden("无权导出采购订单。")
        orders = list(self.orders())
        records = self.receipt_rows({row.name for doc, lines in orders if doc.docstatus == 1 for row in lines})
        fields = self.readable_fields(ORDER)
        line_fields = self.readable_fields(LINE, ORDER)
        groups = defaultdict(list)
        order_ids = set()
        for doc, lines in orders:
            currency = doc.currency if "currency" in fields else None
            entries = []
            for row in lines:
                unit = row.stock_uom if "stock_uom" in line_fields else None
                qty = _number(row.stock_qty) if unit and "stock_qty" in line_fields else None
                ordered = _number(row.net_amount) if currency and "net_amount" in line_fields else None
                received, amount, sources = self.received(doc, row, unit, currency, records)
                entries.append(OrderLine(doc, row, unit, qty, ordered, received, amount, sources))
            comparable = [(entry.ordered_qty, entry.received_qty) for entry in entries]
            if any(None in pair for pair in comparable):
                completion = "unknown"
            elif all(received >= qty for qty, received in comparable):
                completion = "complete"
            else:
                completion = "partial" if any(received > 0 for _, received in comparable) else "open"
            if self.query.get("completion_status", completion) != completion:
                continue
            for entry in entries:
                item = entry.row.item_code
                if self.query.get("item", item) == item and (
                    "items" not in self.query or item in self.query["items"]
                ):
                    groups[item, entry.unit or "", currency or ""].append(entry)
                    order_ids.add(doc.name)
        rows, bases, trace = [], [], []
        for index, ((item, unit, currency), entries) in enumerate(sorted(groups.items()), 1):
            ordered_qty, ordered_amt, received_qty, received_amt = (
                _sum([getattr(entry, field) for entry in entries]) for field in MEASURES[:4]
            )
            rows.append(dict(
                self.describe(entries, item), row_number=index, uom=unit or None,
                ordered_qty=ordered_qty, ordered_amount=ordered_amt, received_qty=received_qty,
                received_amount=received_amt, difference_qty=difference(ordered_qty, received_qty),
                difference_amount=difference(ordered_amt, received_amt),
            ))
            bases.append({"item_code": item, "quantity_unit": unit or None, "currency": currency or None})
            if self.preview:
                trace.append([source for entry in entries for source in entry.sources])
        totals = {}
        for key in MEASURES:
            basis = "currency" if key.endswith("_amount") else "quantity_unit"
            distinct = {row[basis] for row in bases}
            totals[key] = _sum([row[key] for row in rows]) if len(distinct) == 1 and None not in distinct else None
        q = self.query
        snapshot = {
            "period": f"{q.get('from_date', '不限')} 至 {q.get('to_date', '不限')}",
            "statistics_mode": "商品／库存单位／交易币种",
            "order_status": STATUSES[q["order_status"]],
            "completion_status": COMPLETION[q["completion_status"]] if "completion_status" in q else "全部",
            "item_count": len(rows), "order_count": len(order_ids), "order_amount": totals["ordered_amount"],
        }
        notes = [
            "订货按订单日期筛选，数量为采购订单行 stock_qty，金额为交易币种的折后未税 net_amount。",
            f"入库截止日（过账日期，含当日） {q['receipt_cutoff']}。按已提交入库和原单行退货的 stock_qty 净额。",
            "完成状态按范围内订单行判断。撤销收货排除，权限、仓库或原生数量核对不足时，关联结果留空。",
            "商品按编号、库存单位和交易币种分组。跨币种金额和跨单位数量的总计留空。",
            *PENDING.values(),
        ]
        labels = {"company": "公司", "supplier": "供应商", "order_id": "订单", "item": "商品",
                  "warehouse": "仓库", "currency": "币种"}
        extra_notes = [f"{label} {q[key]}" for key, label in labels.items() if key in q]
        if "order_ids" in q:
            extra_notes.append(f"已勾选订单 {format_selected_label(q['order_ids'], '单')}")
        if "items" in q:
            extra_notes.append(f"已勾选商品 {format_selected_label(q['items'], '项')}")
        notes.append("；".join(extra_notes))
        if self.preview:
            notes.append("合成预览仅按同交易币种的已提交入库行 net_amount 求和，折后未税，退货按负值冲减，无汇率换算。")
        return {"rows": rows, "units": bases, "snapshot": snapshot, "totals": totals, "notes": notes,
                "pending_fields": PENDING, "synthetic_evidence": trace if self.preview else None}


def purchase_item_export(args, download=False):
    data = PurchaseItemSummary(parse_query(args), download).read()
    if not download:
        for row in [*data["rows"], data["snapshot"], data["totals"]]:
            for key, value in row.items():
                if isinstance(value, Decimal):
                    row[key] = str(value)
        return data
    content = render_xlsx(LAYOUT, data["rows"], snapshot=data["snapshot"], totals=data["totals"],
                          notes="\n".join(data["notes"]), units=data["units"])
    filename = quote("采购订单统计－商品汇总-v1.xlsx")
    return Response(content, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f"attachment; filename=purchase-item-summary-v1.xlsx; filename*=UTF-8''{filename}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
