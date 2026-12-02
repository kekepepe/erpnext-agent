CREATE TABLE fulfillment_snapshot (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES order_transition (event_id),
    order_id TEXT NOT NULL REFERENCES channel_order (id),
    version INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    UNIQUE (order_id, version)
);
CREATE TABLE fulfillment_command (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES order_transition (event_id),
    operation TEXT NOT NULL CHECK (operation IN ('refresh', 'aftersales')),
    request_digest TEXT NOT NULL,
    reason_code TEXT
);
CREATE TABLE fulfillment_read_failure (
    audit_id TEXT PRIMARY KEY NOT NULL,
    order_id TEXT NOT NULL REFERENCES channel_order (id),
    actor TEXT NOT NULL,
    request_key TEXT NOT NULL,
    code TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);
CREATE INDEX fulfillment_failure_order ON fulfillment_read_failure (order_id, occurred_at, audit_id);
