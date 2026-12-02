#!/usr/bin/env python3
"""End-to-end Batch 7 refresh, recovery and authorization checks on disposable data."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
from urllib.error import HTTPError
from urllib.request import Request

from phase0_api import ERPNextAPI, validate_disposable_url

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
from hardware_erp.expansion_realtime import POLL_SECONDS, STALE_SECONDS
from hardware_erp.expansion_realtime_synthetic import SyntheticOutbox


FEED = "/api/business/v1/realtime/subscriptions"
REPORT = "/api/business/v1/reports/query"
SECONDS_TARGET = 5


def load(relative):
    return json.loads((ROOT / "phase0" / relative).read_text(encoding="utf-8"))


def equal(actual, expected, label):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def request(api, route, body, *, status=200, headers=None):
    outbound = {"Content-Type": "application/json", "Accept": "application/json"}
    if api.csrf_token:
        outbound["X-Frappe-CSRF-Token"] = api.csrf_token
    outbound.update(headers or {})
    req = Request(api.base_url + route, json.dumps(body).encode(), outbound, method="POST")
    try:
        with api.opener.open(req, timeout=8) as response:
            equal(response.status, status, route)
            return json.load(response)["data"]
    except HTTPError as error:
        equal(error.code, status, route)
        return json.load(error)


def p95(values):
    return round(sorted(values)[math.ceil(len(values) * .95) - 1], 3)


@contextmanager
def pilot_server(pilot, actor, path, token=None):
    with pilot.PilotServer(("127.0.0.1", 0), actor, token, realtime_db=path) as server:
        server.outbox.retained = load("expansion/realtime.fixtures.json")["retained_events_for_test"]
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def synthetic():
    spec = importlib.util.spec_from_file_location("pilot", ROOT / "scripts/phase0-pilot-api.py")
    pilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pilot)
    fixtures = load("expansion/realtime.fixtures.json")
    registry = load("expansion/metrics.registry.json")
    cases, measurements = [], {}
    with tempfile.TemporaryDirectory(prefix="expansion-refresh-fixtures-") as folder:
        for name in ("sales", "stock"):
            fixture = fixtures[name]
            metric, source, fact = (fixture[key] for key in ("metric", "source", "fact"))
            scope = {dim: fact[dim] for dim in registry["sources"][source]["dimensions"]}
            query = {"metric": metric, "scope": scope}
            report = {"metric": metric, "filters": scope, "limit": 200}
            path = Path(folder) / f"{name}.sqlite3"
            times = []
            with pilot_server(pilot, fixture["actor"], path) as server, ThreadPoolExecutor(1) as pool:
                api = ERPNextAPI(f"http://127.0.0.1:{server.server_port}")
                token = server.report_token
                headers = {"Authorization": f"Bearer {token}", "Origin": api.base_url}

                def feed(body, status=200, options=headers):
                    return request(api, FEED, body, status=status, headers=options)

                def visible_value():
                    summary = request(api, REPORT, report, headers=headers)
                    if summary["status"] not in {"ok", "empty"}:
                        raise AssertionError(f"Unexpected snapshot status {summary['status']}")
                    if not summary["snapshot"]:
                        return None
                    drill_query = {"metric": metric, "operation": "drill", "limit": 200,
                                   "snapshot_id": summary["snapshot"]["snapshot_id"]}
                    drill = request(api, REPORT, drill_query, headers=headers)
                    return next((row.get("qty") for row in drill["rows"] if row["id"] == fact["id"]), None)

                def change(version, *, notify=True, event_id=None, data=None):
                    with server.outbox.transaction() as db:
                        return server.outbox.apply(db, event_id or str(version), source, version,
                                                   data or {**fact, "qty": str(version + 30)}, notify=notify)

                request(api, FEED, query, status=401)
                feed(query, 403, {**headers, "Origin": "http://foreign.invalid"})
                feed(query, 403, {**headers, "Sec-Fetch-Site": "same-site"})
                feed({**query, "scope": {**scope, "warehouse": "WH-B"}}, 403)
                feed({**query, "scope": {**scope, "company": "C2"}}, 403)
                feed({**query, "scope": {**scope, "site": "other"}}, 400)
                if name == "sales":
                    feed({**query, "scope": {**scope, "customer": "CU-B"}}, 403)
                cases.extend(f"{name}-{case}" for case in ("anonymous", "foreign-origin", "cross-site-metadata",
                                                           "cross-warehouse", "cross-company", "spoofed-site"))

                ready = feed(query)
                cursor = ready["cursor"]
                equal((ready["state"], ready["poll_after_seconds"], ready["stale_after_seconds"]),
                      ("ready", 30, 60), "client timing contract")
                equal(visible_value(), None, f"{name}-baseline")
                try:
                    with server.outbox.transaction() as db:
                        server.outbox.apply(db, "roll-back", source, 1, fact)
                        equal(feed({**query, "after": cursor, "wait_ms": 0})["state"], "idle", "no precommit signal")
                        equal(visible_value(), None, "no precommit fact")
                        raise InterruptedError
                except InterruptedError:
                    pass
                equal(feed({**query, "after": cursor, "wait_ms": 0})["state"], "idle", "rollback signal")
                equal(visible_value(), None, "rollback fact")
                cases.extend((f"{name}-precommit-invisibility", f"{name}-rollback"))

                entered = Event()
                queue_wait = server.outbox.wait

                def mark_wait(*args):
                    entered.set()
                    return queue_wait(*args)

                server.outbox.wait = mark_wait
                for version in range(1, fixtures["samples_per_source"] + 1):
                    entered.clear()
                    pending = pool.submit(feed, {**query, "after": cursor})
                    if not entered.wait(timeout=4):
                        raise AssertionError("Refresh request never reached the wait")
                    start = time.monotonic()
                    equal(change(version), True, "new event")
                    signal = pending.result(timeout=5)
                    equal(signal["state"], "refresh", "postcommit signal")
                    equal(set(signal), {"state", "cursor", "poll_after_seconds", "stale_after_seconds"},
                          "signal contains only refresh metadata")
                    equal(visible_value(), str(version + 30), "snapshot visible value")
                    times.append((time.monotonic() - start) * 1000)
                    cursor = signal["cursor"]
                cases.append(f"{name}-commit-notify-snapshot")

                last = fixtures["samples_per_source"]
                equal(change(last), False, "duplicate event")
                equal(change(last, event_id="duplicate-version"), False, "equivalent entity version")
                equal(change(1, event_id="out-of-order"), False, "obsolete entity version")
                equal(feed({**query, "after": cursor, "wait_ms": 0})["state"], "idle", "deduplicated queue")
                equal(visible_value(), str(last + 30), "no backward projection")
                cases.extend(f"{name}-{case}" for case in ("duplicate-id", "duplicate-version", "out-of-order"))

                # A change in another permission partition must be silent and absent from this snapshot.
                change(1, event_id="outside-scope", data={**fact, "id": "B7-HIDDEN", "warehouse": "WH-B"})
                equal(feed({**query, "after": cursor, "wait_ms": 0})["state"], "idle", "unauthorized event")
                retained = server.report_access
                revoked = {**retained, "scope": {**retained["scope"], "warehouse": []}}
                server.report_access = revoked
                feed({**query, "after": cursor, "wait_ms": 0}, 403)
                request(api, REPORT, report, status=403, headers=headers)

                server.report_access = retained
                entered.clear()
                pending = pool.submit(feed, {**query, "after": cursor}, 403)
                if not entered.wait(timeout=4):
                    raise AssertionError("Revocation request never reached the wait")
                server.report_access = {**retained, "role": "guest"}
                change(last + 1)
                pending.result(timeout=5)
                request(api, REPORT, report, status=403, headers=headers)
                server.report_access = retained
                cases.extend(f"{name}-{case}" for case in ("other-scope-signal", "warehouse-revoked", "role-revoked-during-wait"))

                cursor = feed({**query, "after": cursor, "wait_ms": 0})["cursor"]
                change(last + 2, notify=False)
                idle = feed({**query, "after": cursor, "wait_ms": 0})
                equal(idle["state"], "idle", "notification loss")
                # Advance the test consumer clock while making real fallback HTTP requests.
                period, stale_after = idle["poll_after_seconds"], idle["stale_after_seconds"]
                server.reports.source.health = "source_unavailable"
                attempts = []
                for elapsed in (29, 30, 59, 60):
                    if elapsed >= stale_after:
                        equal(attempts, [30], "stale after one unsuccessful confirmation")
                        server.reports.source.health = "ok"
                    if elapsed % period:
                        continue
                    attempts.append(elapsed)
                    if server.reports.source.health == "source_unavailable":
                        request(api, REPORT, report, status=503, headers=headers)
                    else:
                        equal(visible_value(), str(last + 32), "fallback snapshot recovers missed signal")
                equal(attempts, [30, 60], "fallback clock cadence")
                cases.append(f"{name}-missed-notification-poll-snapshot")
                change(last + 3)

            # Restart the service and reconnect using the stable synthetic test identity.
            with pilot_server(pilot, fixture["actor"], path, token) as restarted:
                api = ERPNextAPI(f"http://127.0.0.1:{restarted.server_port}")
                headers = {**headers, "Origin": api.base_url}
                resume = feed({**query, "after": cursor, "wait_ms": 0}, options=headers)
                equal(resume["state"], "refresh", "persistent cursor after restart")
                equal(visible_value(), str(last + 33), "reconnect fresh snapshot")
                cases.append(f"{name}-restart-resume-snapshot")
                old = resume["cursor"]
                for version in range(last + 4, last + 10):
                    change_id = f"trim-{version}"
                    with restarted.outbox.transaction() as db:
                        restarted.outbox.apply(db, change_id, source, version, {**fact, "qty": str(version + 30)})
                gap = feed({**query, "after": old, "wait_ms": 0}, options=headers)
                equal(gap["state"], "resync", "retention gap")
                equal(visible_value(), str(last + 39), "gap recovers latest fact")
                equal(feed({**query, "after": gap["cursor"], "wait_ms": 0}, options=headers)["state"],
                      "idle", "new cursor after gap")
                cases.append(f"{name}-retention-gap")
                # A second server/site with another store cannot replay the token.
                other_queue = SyntheticOutbox(Path(folder) / f"{name}-other-site.sqlite3", registry)
                other_feed = type(restarted.refresh)(restarted.reports, other_queue, other_queue.secret, {source})
                try:
                    other_feed.subscribe({**query, "after": old}, [fixture["actor"], token],
                                         lambda _: restarted.report_access)
                except ValueError as error:
                    equal(str(error), "REALTIME_CURSOR_SCOPE_CHANGED", "cross-site cursor")
                else:
                    raise AssertionError("Cross-site cursor replay was accepted")
                cases.append(f"{name}-cross-site-cursor")

            measurements[name] = times
    all_times = [latency for group in measurements.values() for latency in group]
    result = {
        "cases": cases, "differences": [], "latency": {
            "boundary": "synthetic transaction commit invocation to authorized report drill result in headless HTTP consumer",
            "sample_count": len(all_times), "p95_ms": p95(all_times), "error_count": 0,
            "target_p95_ms": SECONDS_TARGET * 1000,
            "by_source": {name: {"sample_count": len(values), "p95_ms": p95(values), "error_count": 0}
                          for name, values in measurements.items()},
        },
        "fallback": {"poll_seconds": POLL_SECONDS, "stale_seconds": STALE_SECONDS, "clock": "30s and 60s simulated clock ticks with actual HTTP reads"},
    }
    if any(p95(values) > SECONDS_TARGET * 1000 for values in measurements.values()):
        raise AssertionError("Synthetic commit-to-snapshot latency missed the 5s p95 target")
    return result


def native():
    base = validate_disposable_url(os.environ["PHASE0_BASE_URL"])
    if not base.startswith("http://127.0.0.1:") or base.endswith(":8080"):
        raise ValueError("Use the isolated Batch 1 localhost port")
    config = load("stock-validation.json")
    users = load("access-validation.json")["users"]
    query = {"metric": "warehouse.movements",
             "scope": {"company": config["company"], "warehouse": config["secondary_warehouse"]}}
    report = {"metric": query["metric"], "filters": {**query["scope"], "item": config["transfer"]["item_code"]},
              "limit": 200}
    admin, stock, sales = (ERPNextAPI(base) for _ in range(3))
    admin.login("Administrator", "admin")
    stock.login(users["stock"]["email"], "p0-local-only")
    sales.login(users["sales"]["email"], "p0-local-only")
    same_origin = {"Origin": base}

    def feed(body, status=200, api=stock, headers=same_origin):
        return request(api, FEED, body, status=status, headers=headers)

    feed(query, 401, ERPNextAPI(base))
    feed(query, 403, sales)
    feed(query, 403, headers={"Origin": "http://foreign.invalid"})
    wrong_port = "http://127.0.0.1:65534" if not base.endswith(":65534") else "http://127.0.0.1:65533"
    feed(query, 403, headers={"Origin": wrong_port})
    feed(query, 403, headers={**same_origin, "Sec-Fetch-Site": "same-site"})
    feed({**query, "scope": {**query["scope"], "company": "C2"}}, 403)
    cases = ["native-anonymous", "native-role", "native-foreign-origin", "native-other-loopback-origin",
             "native-cross-site-metadata", "native-cross-company"]

    cursor = feed(query)["cursor"]
    different_session = ERPNextAPI(base)
    different_session.login(users["stock"]["email"], "p0-local-only")
    feed({**query, "after": cursor, "wait_ms": 0}, 403, different_session)
    cases.append("native-cursor-session-bound")
    equal(feed({**query, "after": cursor})["state"], "idle", "native bounded held subscription")
    before = request(stock, REPORT, report)
    stock_fixture = config["transfer"]["item_code"]
    probe = os.environ["ERP_EXPANSION_BATCH7_CONTAINER"]

    transaction_checks = []

    def post_transaction(action, *args):
        cmd = ["docker", "exec", "-i", probe, "./env/bin/python", "-", action, *args]
        script = (ROOT / "scripts/expansion-realtime-native-probe.py").read_text(encoding="utf-8")
        sub = subprocess.run(cmd, input=script, capture_output=True, text=True, timeout=25)
        transaction_checks.append({"action": action, "command": cmd, "exit_code": sub.returncode})
        if sub.returncode != 0:
            # Never copy tracebacks with infrastructure or credential values into evidence.
            raise RuntimeError(f"Native transaction probe {action} exited {sub.returncode}")
        return json.loads(sub.stdout.splitlines()[-1])

    for action in ("rollback", "savepoint"):
        equal(post_transaction(action, stock_fixture)["rolled_back"], True, action)
        equal(feed({**query, "after": cursor, "wait_ms": 0})["state"], "idle", f"native {action} emits nothing")
        equal(request(stock, REPORT, report)["rows"], before["rows"], f"native {action} unchanged")
        cases.append(f"native-{action}-no-event-or-data")

    committed = post_transaction("commit", stock_fixture)
    voucher = committed["voucher"]
    try:
        signal = feed({**query, "after": cursor})
        equal(signal["state"], "refresh", "native committed SLE event")
        snapshot = request(stock, REPORT, report)
        rows = [row for row in snapshot["rows"] if row.get("voucher_no") == voucher]
        equal([Decimal(row["qty"]) for row in rows], [Decimal(1)], "native committed movement")
        cases.append("native-commit-notify-fresh-snapshot")
        cursor = signal["cursor"]
        grant = admin.insert("User Permission", {
            "user": users["stock"]["email"], "allow": "Warehouse", "for_value": config["main_warehouse"],
            "apply_to_all_doctypes": 1,
        })["name"]
        try:
            feed({**query, "after": cursor, "wait_ms": 0}, 403)
            request(stock, REPORT, report, status=403)
            cases.append("native-live-warehouse-revocation")
        finally:
            admin.request("DELETE", admin.resource_path("User Permission", grant))
    finally:
        post_transaction("cancel", voucher)
    equal(feed({**query, "after": cursor})["state"], "refresh", "native cancellation invalidates")
    remaining = request(stock, REPORT, report)["rows"]
    equal(remaining, before["rows"], "cancelled native report restored")
    cases.append("native-cancel-notify-zero-net-movement")
    return {"cases": cases, "differences": [], "source": "native Stock Ledger Entry",
            "probe": "native P0 Material Transfer through document service",
            "transaction_checks": transaction_checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("synthetic", "native"))
    result = {"synthetic": synthetic, "native": native}[parser.parse_args().mode]()
    print(json.dumps(result, ensure_ascii=False))
