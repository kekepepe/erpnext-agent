CREATE TABLE sales_draft_link (
    order_id TEXT PRIMARY KEY NOT NULL REFERENCES order_receipt (order_id),
    native_name TEXT NOT NULL UNIQUE,
    confirmation_id TEXT NOT NULL REFERENCES order_transition (event_id),
    receipt_digest TEXT NOT NULL,
    linked_at TEXT NOT NULL,
    linked_by TEXT NOT NULL
);
