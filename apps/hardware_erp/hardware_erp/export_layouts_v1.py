"""Column keys, positions and labels for the three v1 compatibility worksheets."""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str = "text"
    width: int = 12


@dataclass(frozen=True)
class Snapshot:
    key: str
    label: str
    label_cell: str
    value_range: str
    kind: str = "text"


@dataclass(frozen=True)
class Layout:
    sheet: str
    title: str
    physical_columns: int
    header_row: int  # Excel's one-based row containing the first header level.
    columns: tuple[Column, ...]
    snapshot: tuple[Snapshot, ...]
    groups: tuple[tuple[int, int, str], ...] = ()  # Zero-based inclusive column ranges.
    total_keys: tuple[str, ...] = ()
    total_gap: int = 0


SALES = Layout(
    sheet="sheet1",
    title="销售订单管理",
    physical_columns=16,
    header_row=7,
    columns=(
        Column("customer", "购买单位"),
        Column("warehouse", "仓库"),
        Column("order_id", "订单编号"),
        Column("ordered_at", "订单时间", "date", 20),
        Column("order_status", "订单状态"),
        Column("generation_status", "生单状态"),
        Column("completion_status", "完成状态"),
        Column("receivable_amount", "待收款金额", "money", 15),
        Column("collection_status", "收款状态"),
        Column("advance_amount", "预收款金额", "money", 15),
        Column("ordered_qty", "订货数量", "quantity", 15),
        Column("ordered_amount", "订货金额", "money", 15),
        Column("completed_qty", "完成数量", "quantity", 15),
        Column("completed_amount", "完成金额", "money", 15),
        Column("difference_qty", "差异数量", "quantity", 15),
        Column("difference_amount", "差异金额", "money", 15),
    ),
    snapshot=(
        Snapshot("period", "时间范围", "A2", "B2:E2"),
        Snapshot("order_status", "订单状态", "F2", "G2:H2"),
        Snapshot("generation_status", "生单状态", "I2", "J2:K2"),
        Snapshot("party", "往来单位", "L2", "M2:P2"),
        Snapshot("handler", "经手人", "A3", "B3:C3"),
        Snapshot("item", "商品", "D3", "E3:F3"),
        Snapshot("source_order", "来源单号", "G3", "H3:I3"),
        Snapshot("business_type", "业务类型", "J3", "K3:L3"),
        Snapshot("created_by", "制单人", "M3", "N3:P3"),
        Snapshot("warehouse", "仓库", "A4", "B4:C4"),
        Snapshot("order_id", "单号", "D4", "E4:F4"),
        Snapshot("party_tag", "往来单位标签", "G4", "H4:I4"),
        Snapshot("mark", "标记", "J4", "K4:L4"),
        Snapshot("replenishment_batch", "补货批次", "M4", "N4:P4"),
        Snapshot("completion_status", "完成状态", "A5", "B5:D5"),
        Snapshot("time_type", "时间类型", "E5", "F5:H5"),
        Snapshot("delivery_method", "交货方式", "I5", "J5:L5"),
        Snapshot("collection_status", "收款状态", "M5", "N5:P5"),
    ),
    total_keys=(
        "receivable_amount", "advance_amount", "ordered_qty",
        "ordered_amount", "completed_qty", "completed_amount",
    ),
)

PURCHASE = Layout(
    sheet="Sheet0",
    title="采购订单统计－商品汇总",
    physical_columns=14,
    header_row=5,
    columns=(
        Column("row_number", "行号", "integer"),
        Column("image", "图片", width=26),
        Column("item_name", "商品名称"),
        Column("uom", "单位"),
        Column("specification", "规格"),
        Column("model", "型号"),
        Column("brand", "品牌"),
        Column("ordered_qty", "数量", "quantity", 15),
        Column("ordered_amount", "金额", "money", 15),
        Column("received_qty", "数量", "quantity", 15),
        Column("received_amount", "金额", "money", 15),
        Column("difference_qty", "数量", "quantity", 15),
        Column("difference_amount", "金额", "money", 15),
    ),
    snapshot=(
        Snapshot("period", "时间范围", "A2", "B2:D2"),
        Snapshot("statistics_mode", "统计方式", "E2", "F2:G2"),
        Snapshot("order_status", "订单状态", "H2", "I2:J2"),
        Snapshot("completion_status", "完成状态", "K2", "L2:M2"),
        Snapshot("item_count", "订单商品数", "A3", "B3:D3", "integer"),
        Snapshot("order_count", "订单笔数", "E3", "F3:G3", "integer"),
        Snapshot("order_amount", "订单总金额", "H3", "I3:J3", "money"),
    ),
    groups=((7, 8, "订货"), (9, 10, "入库"), (11, 12, "差异")),
    total_keys=(
        "ordered_qty", "ordered_amount", "received_qty",
        "received_amount", "difference_qty", "difference_amount",
    ),
    total_gap=1,
)

STOCK = Layout(
    sheet="Sheet0",
    title="库存变动单据查询",
    physical_columns=10,
    header_row=5,
    columns=(
        Column("row_number", "行号", "integer"),
        Column("document_id", "单据编号"),
        Column("created_at", "录单时间", "datetime", 20),
        Column("document_status", "单据状态"),
        Column("document_type", "单据类型"),
        Column("business_type", "业务类型"),
        Column("warehouse", "仓库"),
        Column("party", "往来单位"),
        Column("quantity", "数量", "quantity", 15),
    ),
    snapshot=(
        Snapshot("period", "时间范围", "A2", "B2:D2"),
        Snapshot("document_type", "单据类型", "E2", "F2:G2"),
        Snapshot("document_status", "单据状态", "H2", "I2"),
        Snapshot("business_type", "业务类型", "A3", "B3:D3"),
        Snapshot("reversal_filter", "红冲过滤", "E3", "F3:G3"),
    ),
    groups=((1, 8, "主表信息"),),
)

LAYOUTS_V1 = MappingProxyType({
    "sales_order_management": SALES,
    "purchase_item_summary": PURCHASE,
    "stock_movement_documents": STOCK,
})
