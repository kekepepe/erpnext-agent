CREATE TABLE catalog_policy (
    channel_id TEXT PRIMARY KEY REFERENCES channel (id),
    price_list TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    buffer_stock_qty TEXT NOT NULL
);
CREATE TABLE catalog_customer_warehouse (
    channel_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    PRIMARY KEY (channel_id, company_id, customer_id, warehouse_id),
    FOREIGN KEY (channel_id, company_id, warehouse_id)
        REFERENCES channel_warehouse (channel_id, company_id, warehouse_id)
);
CREATE TABLE catalog_operation (
    actor TEXT NOT NULL,
    channel_id TEXT NOT NULL REFERENCES channel (id),
    request_key TEXT NOT NULL,
    request_body TEXT NOT NULL,
    response TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (actor, channel_id, request_key)
);
