CREATE TABLE channel (
    id TEXT PRIMARY KEY NOT NULL,
    company_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('internal_b2b', 'mock_external')),
    label TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    UNIQUE (id, company_id)
);
CREATE TABLE channel_warehouse (
    channel_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    PRIMARY KEY (channel_id, company_id, warehouse_id),
    FOREIGN KEY (channel_id, company_id) REFERENCES channel (id, company_id)
);
CREATE TABLE sku_mapping (
    channel_id TEXT NOT NULL REFERENCES channel (id),
    sku TEXT NOT NULL,
    item_id TEXT NOT NULL,
    variant_id TEXT,
    sales_uom TEXT NOT NULL,
    stock_uom TEXT NOT NULL,
    units_per_pack TEXT NOT NULL,
    minimum_quantity TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    PRIMARY KEY (channel_id, sku)
);
CREATE TABLE channel_order (
    id TEXT PRIMARY KEY NOT NULL,
    channel_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    external_order_no TEXT NOT NULL CHECK (length(trim(external_order_no)) > 0),
    source_revision INTEGER NOT NULL CHECK (source_revision > 0),
    version INTEGER NOT NULL CHECK (version > 0),
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    total_amount TEXT NOT NULL,
    order_state TEXT NOT NULL CHECK (order_state IN
        ('pending_review', 'confirmed', 'rejected', 'cancelled')),
    payment_state TEXT NOT NULL CHECK (payment_state IN
        ('unpaid', 'authorized', 'paid', 'failed', 'partially_refunded', 'refunded', 'voided')),
    fulfillment_state TEXT NOT NULL CHECK (fulfillment_state IN
        ('unfulfilled', 'partially_shipped', 'shipped', 'cancelled')),
    aftersales_state TEXT NOT NULL CHECK (aftersales_state IN
        ('none', 'requested', 'approved', 'rejected', 'closed')),
    source_updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    UNIQUE (channel_id, external_order_no, source_revision),
    FOREIGN KEY (channel_id, company_id, warehouse_id)
        REFERENCES channel_warehouse (channel_id, company_id, warehouse_id)
);
CREATE INDEX channel_order_scope ON channel_order (company_id, warehouse_id, customer_id, id);
CREATE TABLE order_line (
    order_id TEXT NOT NULL REFERENCES channel_order (id),
    line_number INTEGER NOT NULL CHECK (line_number > 0),
    sku TEXT NOT NULL,
    item_id TEXT,
    variant_id TEXT,
    label TEXT NOT NULL,
    quantity TEXT NOT NULL,
    sales_uom TEXT NOT NULL,
    stock_uom TEXT,
    units_per_pack TEXT,
    unit_price TEXT NOT NULL,
    line_amount TEXT NOT NULL,
    PRIMARY KEY (order_id, line_number)
);
CREATE TABLE sync_cursor (
    channel_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    stream TEXT NOT NULL,
    position TEXT,
    status TEXT NOT NULL CHECK (status IN ('idle', 'running', 'failed')),
    failure_count INTEGER NOT NULL CHECK (failure_count >= 0),
    last_success_at TEXT,
    source_updated_at TEXT,
    error_code TEXT,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    PRIMARY KEY (channel_id, company_id, warehouse_id, stream),
    FOREIGN KEY (channel_id, company_id, warehouse_id)
        REFERENCES channel_warehouse (channel_id, company_id, warehouse_id)
);
CREATE TABLE order_transition (
    event_id TEXT PRIMARY KEY NOT NULL,
    order_id TEXT NOT NULL REFERENCES channel_order (id),
    version INTEGER NOT NULL,
    actor TEXT NOT NULL,
    request_key TEXT NOT NULL,
    axis TEXT NOT NULL,
    previous_state TEXT NOT NULL,
    next_state TEXT NOT NULL,
    expected_version INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    UNIQUE (order_id, version),
    UNIQUE (actor, order_id, request_key)
);
CREATE TABLE outbox (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES order_transition (event_id),
    published_at TEXT
);
