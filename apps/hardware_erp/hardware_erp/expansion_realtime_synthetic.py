"""Synthetic store with transactional facts, delivery deduplication and an outbox."""

from contextlib import closing, contextmanager
import json
import sqlite3
from threading import Condition

from hardware_erp.expansion_realtime import START, now, partition, position
from hardware_erp.expansion_reports import SyntheticReports


SOURCES = {"sales_order", "stock_ledger"}


class SyntheticOutbox:
    def __init__(self, path, registry, retained=128):
        if type(retained) is not int or retained < 2:
            raise ValueError("At least two events must be retained")
        self.path, self.retained = path, retained
        self.dimensions = {source: registry["sources"][source]["dimensions"] for source in SOURCES}
        self.changed = Condition()
        with closing(self.connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS signing_key (id INTEGER PRIMARY KEY, secret BLOB NOT NULL);
                INSERT OR IGNORE INTO signing_key VALUES (1, randomblob(32));
                CREATE TABLE IF NOT EXISTS deliveries (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS facts (
                    stream TEXT NOT NULL, source TEXT NOT NULL, entity TEXT NOT NULL, version INTEGER NOT NULL,
                    payload TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (source, entity)
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    stream TEXT NOT NULL, offset INTEGER NOT NULL, PRIMARY KEY (stream, offset)
                );
            """)
            self.secret = db.execute("SELECT secret FROM signing_key").fetchone()[0]

    def connect(self):
        return sqlite3.connect(self.path, isolation_level=None)

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        with self.changed:
            self.changed.notify_all()

    def apply(self, db, event_id, source, version, fact, *, notify=True):
        """Internal fixture producer. Scope is immutable for an entity."""
        if source not in SOURCES or type(version) is not int or version < 1:
            raise ValueError("Invalid synthetic source or version")
        scope = {dim: fact[dim] for dim in self.dimensions[source]}
        stream = partition(source, scope)
        payload = json.dumps(fact, ensure_ascii=False, sort_keys=True)
        delivery = json.dumps([source, version, payload])
        if prior := db.execute("SELECT payload FROM deliveries WHERE id=?", (event_id,)).fetchone():
            if prior[0] != delivery:
                raise ValueError("Synthetic event ID was reused with different data")
            return False
        db.execute("INSERT INTO deliveries VALUES (?, ?)", (event_id, delivery))
        if prior := db.execute("SELECT stream, version, payload FROM facts WHERE source=? AND entity=?",
                               (source, fact["id"])).fetchone():
            if prior[0] != stream or (prior[1] == version and prior[2] != payload):
                raise ValueError("Synthetic entity scope or version conflicts")
            if prior[1] >= version:
                return False
        db.execute("""
            INSERT INTO facts VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, entity) DO UPDATE SET version=excluded.version,
                payload=excluded.payload, updated_at=excluded.updated_at
        """, (stream, source, fact["id"], version, payload, now()))
        if notify:
            offset = self._latest(db, stream) + 1
            db.execute("INSERT INTO outbox VALUES (?, ?)", (stream, offset))
            db.execute("DELETE FROM outbox WHERE stream=? AND offset<=?", (stream, offset - self.retained))
        return True

    @staticmethod
    def _latest(db, stream):
        return db.execute("SELECT coalesce(max(offset), 0) FROM outbox WHERE stream=?", (stream,)).fetchone()[0]

    def latest(self, stream):
        with closing(self.connect()) as db:
            return f"{self._latest(db, stream)}-0"

    def wait(self, stream, after, wait_ms):
        with self.changed:
            # Wake on local commit; recheck periodically in case the producer is another process.
            self.changed.wait_for(lambda: self.latest(stream) != after, timeout=wait_ms / 1000)

    def read(self, stream, after):
        with closing(self.connect()) as db:
            rows = db.execute("SELECT offset FROM outbox WHERE stream=? ORDER BY offset", (stream,)).fetchall()
        if not rows:
            return START, START, []
        offsets = [row[0] for row in rows]
        first = f"{offsets[0] - 1}-0"
        return first, f"{offsets[-1]}-0", [(f"{offset}-0", None) for offset in offsets if offset > position(after)[0]]

    def snapshot(self, source):
        with closing(self.connect()) as db:
            rows = db.execute("SELECT payload, updated_at FROM facts WHERE source=?", (source,)).fetchall()
        return [(json.loads(payload), updated) for payload, updated in rows]


class LiveSyntheticReports(SyntheticReports):
    def __init__(self, fixture, queue, health):
        super().__init__(fixture, health)
        self.queue = queue

    def read(self, metric, query, access):
        snapshot = super().read(metric, query, access)
        if metric["source"] in SOURCES:
            source = metric["source"]
            rows = {row["id"]: row for row in snapshot["facts"]}
            filters = query.get("filters", {})
            scopes = access["scope"]
            updates = []
            for row, updated in self.queue.snapshot(source):
                rows[row["id"]] = row
                if all(scopes[dim] == "native_all" or row[dim] in scopes[dim]
                       for dim in self.queue.dimensions[source]) and all(
                    row.get(key) == value for key, value in filters.items()
                ):
                    updates.append(updated)
            snapshot.update(facts=list(rows.values()),
                            captured_at=now(),
                            source_updated_at=max(updates, default=snapshot["source_updated_at"]))
        return snapshot
