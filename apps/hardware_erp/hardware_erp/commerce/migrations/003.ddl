CREATE TABLE order_receipt (
    order_id TEXT PRIMARY KEY NOT NULL REFERENCES channel_order (id),
    request_digest TEXT NOT NULL,
    source_reference TEXT NOT NULL,
    shipping_address TEXT NOT NULL,
    issues TEXT NOT NULL
);
CREATE TABLE order_receipt_line (
    order_id TEXT NOT NULL,
    line_number INTEGER NOT NULL,
    quote TEXT NOT NULL,
    availability TEXT NOT NULL,
    submitted_units_per_pack TEXT NOT NULL,
    PRIMARY KEY (order_id, line_number),
    FOREIGN KEY (order_id, line_number) REFERENCES order_line (order_id, line_number)
);
CREATE TABLE order_intake_attempt (
    actor TEXT NOT NULL,
    channel_id TEXT NOT NULL REFERENCES channel (id),
    request_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    order_id TEXT NOT NULL REFERENCES order_receipt (order_id),
    PRIMARY KEY (actor, channel_id, request_key)
);
CREATE TABLE order_intake_conflict (
    order_id TEXT NOT NULL REFERENCES channel_order (id),
    actor TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    source_revision INTEGER NOT NULL,
    code TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    PRIMARY KEY (order_id, actor, request_digest, code)
);
