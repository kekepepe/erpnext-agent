"""Batch 17 gate for the isolated B2B rehearsal, restore and feature cutback."""

import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from uuid import uuid4

scenario = import_module("expansion-batch17-scenario")
ROOT = scenario.ROOT
BASE = "55fc1dda50e525c14b3274b2fbaceaf84485868d"
EVIDENCE = ROOT / "phase0/evidence/erp-expansion"
FILES = [
    "scripts/validate-expansion-batch.py", "scripts/validate-expansion-batch17.py",
    "scripts/expansion-batch17-scenario.py", "scripts/validate-expansion-batch8-browser.js",
    "scripts/validate-expansion-batch15-browser.js",
    "phase0/evidence/erp-expansion/batch-17.json",
    "BATCH_STATUS.json",
]
COMPOSE_FILES = ["phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                 *(f"phase0/expansion/compose.batch-{batch}.yaml" for batch in (1, 3, 4, 7, 8, 9, 15))]
WRITERS = ["scheduler", "queue-long", "queue-short", "websocket"]
SWITCHES = ("ERP_EXPANSION_WORKBENCH_HOME", "ERP_EXPANSION_COMMERCE", "ERP_EXPANSION_REALTIME",
            "ERP_EXPANSION_REPORTS_DATA", "ERP_EXPANSION_REPORTS_COMPANY", "ERP_EXPANSION_REPORTS_WAREHOUSES")

# This touches only the extension-owned SQLite and Redis state and fixture file manifests.
# Native database backup and import are delegated to Bench.
SNAPSHOT_PROBE = r"""
import hashlib, json, os, sqlite3, sys
from pathlib import Path
from redis import Redis
site = Path('sites/frontend')
db = site / 'private/commerce/commerce-v1.sqlite3'
mode, package = sys.argv[1:]
backup = Path(package) / 'commerce-v1.sqlite3'
if mode == 'backup':
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True) as src:
        with sqlite3.connect(backup) as dst:
            src.backup(dst)
    os.chmod(backup, 0o600)
if mode == 'restore':
    db.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ('-wal', '-shm', '-journal'):
        db.with_name(db.name + suffix).unlink(missing_ok=True)
    tmp = db.with_suffix('.restore')
    with sqlite3.connect(backup.resolve().as_uri()+'?mode=ro', uri=True) as src:
        with sqlite3.connect(tmp) as dst:
            src.backup(dst)
    os.chmod(tmp, 0o600)
    tmp.replace(db)
with sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True) as conn:
    assert conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
    digest = hashlib.sha256()
    for row in conn.iterdump():
        digest.update((row+'\n').encode())
files = {}
for visibility in ('public', 'private'):
    path = site / visibility / 'files'
    rows = [(str(f.relative_to(path)), hashlib.sha256(f.read_bytes()).hexdigest())
            for f in sorted(path.rglob('*')) if f.is_file()]
    files[visibility] = {'count': len(rows), 'digest': hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
redis = Redis(host='redis-queue', decode_responses=True)
key = 'hardware-erp:expansion-todo-state:v1:frontend'
todo_backup = Path(package) / 'expansion-todo-state.json'
if mode == 'backup':
    records = redis.hgetall(key)
    assert records, 'The synthetic site should already have a native workbench action fixture'
    with todo_backup.open('x') as out:
        os.chmod(todo_backup, 0o600)
        json.dump(records, out, sort_keys=True)
else:
    assert not redis.exists(key), 'Restore target action namespace must be empty'
    records = json.loads(todo_backup.read_text())
    redis.hset(key, mapping=records)
    assert redis.hgetall(key) == records
print(json.dumps({'extension_logical_sha256': digest.hexdigest(), 'site_files': files,
                  'redis_todo_states': len(records), 'redis_todo_sha256':
                  hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()}))
"""

RESTORE = r"""
package=$1
public=$(find "$package" -name "*-files.tar" ! -name "*-private-files.tar")
set -- "$package"/*-database.sql.gz "$public" "$package"/*-private-files.tar "$package"/*site_config_backup.json
test "$#" -eq 4
test -s "$1" && test -s "$2" && test -s "$3" && test -s "$4"
bench --site frontend restore "$1" --db-root-password "$MARIADB_ROOT_PASSWORD" --with-public-files "$2" --with-private-files "$3"
env/bin/python - "$4" <<'CONFIG'
import json, os, sys
from pathlib import Path
config = Path("sites/frontend/site_config.json")
target = json.loads(config.read_text())
source = json.loads(Path(sys.argv[1]).read_text())
for key in ("encryption_key", "backup_encryption_key"):
    if key in source:
        target[key] = source[key]
temp = config.with_suffix(".restore-tmp")
with temp.open("x") as handle:
    os.chmod(temp, 0o600)
    json.dump(target, handle)
temp.replace(config)
CONFIG
bench --site frontend set-config host_name http://frontend:8080
bench --site frontend clear-cache
"""


def utc():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.chmod(handle.name, 0o644)
    os.replace(handle.name, path)


def heartbeat():
    path = ROOT / "BATCH_STATUS.json"
    ledger = json.loads(path.read_text())
    batch = ledger["batches"][16]
    assert batch["batch"] == 17 and batch["status"] == "RUNNING" and ledger["workspace"] == str(ROOT)
    batch["updated_at"] = utc()
    atomic_json(path, ledger)


class Gate:
    def __init__(self):
        self.private = Path(tempfile.mkdtemp(prefix="erp-expansion-b17-"))
        self.env = os.environ.copy()
        for key in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "PHASE0_PASSWORD", "PHASE0_ROLE_PASSWORD"):
            self.env.pop(key, None)
        self.env["PYTHONPATH"] = "apps/hardware_erp:apps/erpnext_zh"
        self.evidence = {
            "batch": 17, "started_at": utc(), "gate": {
                "command": "python3 scripts/validate-expansion-batch.py --batch 17", "exit_code": 1,
            }, "baseline": {"expected_sha": BASE}, "checks": [], "cases": {}, "differences": {},
            "environment": {"platform": f"{platform.system()} {platform.machine()}",
                            "gate_python": platform.python_version()},
            "entrypoints": {"scenario": "scripts/expansion-batch17-scenario.py",
                            "recovery": "scripts/validate-expansion-batch17.py",
                            "b2b": "/b2b-order", "commerce": "/api/business/v1/commerce",
                            "native_desk": "/desk/hardware-workbench", "existing_w6": "/w6-entry",
                            "report": scenario.realtime.REPORT, "refresh": scenario.realtime.FEED},
            "files": FILES,
            "uncovered": ["Production stock reservation, external logistics and real payments",
                          "Real business and finance acceptance", "Restore recovery-point objective in production"],
            "cleanup": {},
        }

    def run(self, name, command, *, stdin=None, env=None, timeout=180):
        check = {"name": name, "command": shlex.join(command)}
        self.evidence["checks"].append(check)
        started = time.monotonic()
        try:
            sub = subprocess.run(command, cwd=ROOT, env=env or self.env, input=stdin, capture_output=True,
                                 text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            check["exit_code"] = 124
            raise RuntimeError(f"{name} timed out after {timeout}s")
        except OSError:
            check["exit_code"] = 127
            raise
        finally:
            check["duration_seconds"] = round(time.monotonic() - started, 3)
        check["exit_code"] = sub.returncode
        log = self.private / f"{len(self.evidence['checks']):02d}-{name}.log"
        if name != "source-mock-fixture-configured":
            log.write_text(sub.stdout + sub.stderr)
        if sub.returncode:
            raise RuntimeError(f"{name} exited {sub.returncode}, diagnostics {log}")
        return sub.stdout.strip()

    def action(self, name, command, callback):
        check = {"name": name, "command": command, "kind": "in-process", "exit_code": 1}
        self.evidence["checks"].append(check)
        started = time.monotonic()
        try:
            result = callback()
            check["exit_code"] = 0
            return result
        finally:
            check["duration_seconds"] = round(time.monotonic() - started, 3)

    def compose(self, project, extra=None):
        paths = COMPOSE_FILES + ([str(extra)] if extra else [])
        return ["docker", "compose", "-p", project, *(value for path in paths for value in ("-f", path))]

    def volumes(self, name, project):
        return sorted(self.run(name, ["docker", "volume", "ls", "--filter",
                                     f"label=com.docker.compose.project={project}",
                                     "--format", "{{.Name}}"]).splitlines())

    def base_url(self, name, compose):
        binding = self.run(name, [*compose, "port", "frontend", "8080"])
        assert re.fullmatch(r"127\.0\.0\.1:[0-9]+", binding) and not binding.endswith(":8080"), binding
        return f"http://{binding}"

    def ping(self, name, base):
        self.run(name, ["curl", "-fsS", "--retry", "12", "--retry-all-errors", "--retry-delay", "1",
                        "--max-time", "4", f"{base}/api/method/ping"])

    def probe(self, name, backend, mode, package):
        result = self.run(name, ["docker", "exec", "-i", backend, "./env/bin/python", "-", mode, package],
                          stdin=SNAPSHOT_PROBE)
        return json.loads(result)

    def run_json(self, name, command, timeout=180):
        result = json.loads(self.run(name, command, timeout=timeout).splitlines()[-1])
        self.evidence["cases"][name] = result

    def inputs(self):
        actual = self.run("git-head", ["git", "rev-parse", "HEAD"])
        self.evidence["baseline"]["actual_sha"] = actual
        assert actual == BASE
        ledger = json.loads((ROOT / "BATCH_STATUS.json").read_text())
        assert ROOT == Path.cwd() == Path(ledger["workspace"])
        prior = []
        for number in range(1, 17):
            path = EVIDENCE / f"batch-{number}.json"
            result = json.loads(path.read_text())
            assert result["batch"] == number and result["gate"]["exit_code"] == 0
            assert ledger["batches"][number - 1]["status"] == "DONE"
            prior.append(result)
        previous = prior[0]["environment"]
        project = previous["compose_project"]
        assert re.fullmatch(r"erp_expansion_b1_[a-f0-9]{12}", project) and previous["site"] == "frontend"
        assert prior[-1]["environment"]["compose_project"] == project
        assert previous["image"] == f"erpnext-phase0-zh:{project.replace('_', '-')}"
        self.evidence["baseline"]["passed_input_gates"] = list(range(1, 17))
        self.evidence["environment"].update(compose_project=project, site="frontend", image=previous["image"])
        self.env["ERP_EXPANSION_IMAGE_TAG"] = project.replace("_", "-")
        self.source = self.compose(project)
        self.source_backend = f"{project}-backend-1"
        docker = self.run("docker", ["docker", "info", "--format", "{{.ServerVersion}}"])
        self.evidence["environment"]["docker_engine"] = docker
        self.evidence["environment"]["compose"] = self.run("compose", ["docker", "compose", "version"])
        self.source_volumes = self.volumes("source-volumes", project)
        assert self.source_volumes == sorted(previous["volumes"])
        assert self.run("source-project-root", ["docker", "inspect", "-f",
                        '{{index .Config.Labels "com.docker.compose.project.working_dir"}}', self.source_backend]
                        ) == str(ROOT / "phase0")
        self.base = self.base_url("source-port", self.source)
        self.evidence["environment"].update(base_url=self.base, reused_volumes=self.source_volumes)
        self.env["PHASE0_BASE_URL"] = self.base
        self.env["PHASE0_CHECK_PORT"] = self.base.rsplit(":", 1)[-1]
        self.env["ERP_EXPANSION_BATCH7_CONTAINER"] = self.source_backend
        self.env["ERP_EXPANSION_MOCK_ORDER_SECRET"] = self.run("source-mock-fixture-configured",
            ["docker", "exec", self.source_backend, "printenv", "ERP_EXPANSION_MOCK_ORDER_SECRET"])
        for feature in ("REALTIME", "COMMERCE"):
            current = self.run(f"source-{feature.lower()}-origin", ["docker", "exec", self.source_backend,
                               "printenv", f"ERP_EXPANSION_{feature}_ORIGIN"])
            self.env[f"ERP_EXPANSION_{feature}_ORIGIN"] = self.base
            if current != self.base:
                self.evidence["environment"]["source_origin_rebound"] = True
        if self.evidence["environment"].get("source_origin_rebound"):
            self.run("rebind-existing-source-backend", [*self.source, "up", "-d", "--no-deps",
                                                        "--no-build", "--force-recreate", "backend"])
            self.run("reload-source-upstream", [*self.source, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        self.run("clear-source-site-cache", [*self.source, "exec", "-T", "backend", "bench", "--site",
                                             "frontend", "clear-cache"])
        self.ping("source-ping", self.base)
        self.run("source-health", ["./scripts/phase0-check.sh"])

    def regressions(self):
        interpreters = [sys.executable] if sys.version_info >= (3, 11) else []
        interpreters.extend(filter(None, (shutil.which(f"python3.{minor}") for minor in (13, 12, 11, 14))))
        assert interpreters, "Python 3.11+ is required"
        self.run("venv", [interpreters[0], "-m", "venv", str(self.private / "venv")])
        self.python = str(self.private / "venv/bin/python")
        self.evidence["environment"]["validation_python"] = self.run("python-version", [self.python, "--version"])
        self.evidence["environment"]["node"] = self.run("node-version", ["node", "--version"])
        self.run("requirements", [self.python, "-m", "pip", "install", "-r", "phase0/localization/requirements.txt"])
        self.run("python-tests", [self.python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])
        unit_log = self.private / f"{len(self.evidence['checks']):02d}-python-tests.log"
        self.evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", unit_log.read_text())[1])
        tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "scripts").glob("test_*.js"))
        node = self.run("node-tests", ["node", "--test", *tests])
        self.evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node)[1])
        for name in ("reports", "realtime"):
            self.run_json(f"native-{name}", [self.python, f"scripts/validate-expansion-{name}.py", "native"])
        w6 = self.run("w6-regression", [self.python, "scripts/phase0-validate-w6-adapter.py"])
        assert "ALL W6 ADAPTER CHECKS PASSED" in w6
        self.evidence["checks"][-1]["cases"] = 10

    def backup_restore(self, rehearsal):
        suffix = uuid4().hex[:12]
        project = f"erp_expansion_b17_restore_{suffix}"
        target = self.compose(project)
        backend = f"{project}-backend-1"
        package = f"/tmp/erp-expansion-b17-{suffix}"
        self.evidence["environment"]["restore_project"] = project
        data = self.evidence["backup_restore"] = {}
        cleanup = self.evidence["cleanup"]
        assert self.volumes("fresh-target-volumes", project) == []
        assert self.run("fresh-target-containers", [*target, "ps", "-aq"]) == ""
        source_facts = self.action("read-source-business-state", "HTTP readback(source)", lambda:
                                    scenario.readback(self.base, *rehearsal.coordinates(), rehearsal.query))
        source_cursor = rehearsal.feed(rehearsal.sub)["cursor"]
        data["native_ledger_counts_by_document"] = {
            ledger: {name: sum(row["voucher_no"] == name for row in rows) for _, name in rehearsal.docs}
            for ledger, rows in source_facts["native_ledgers"].items()
        }
        data["sole_accounting_authority"] = "ERPNext stock ledger and any native general ledger postings"
        try:
            self.run("source-package-dir", ["docker", "exec", self.source_backend, "mkdir", "-m", "700", package])
            frontend = self.source_backend.replace("-backend-1", "-frontend-1")
            self.run("pause-source-ingress", ["docker", "pause", frontend])
            try:
                self.run("quiesce-source", [*self.source, "stop", *WRITERS])
                start = time.monotonic()
                source_store = self.probe("backup-extension-sqlite", self.source_backend, "backup", package)
                self.run("backup-native-bench", ["docker", "exec", self.source_backend, "bench", "--site", "frontend",
                                                "backup", "--with-files", "--ignore-backup-conf",
                                                "--backup-path", package])
                self.run("copy-source-package", ["docker", "cp", f"{self.source_backend}:{package}",
                                                  str(self.private / "backup")])
                data["backup_seconds"] = round(time.monotonic() - start, 3)
            finally:
                try:
                    self.run("resume-source-writers", [*self.source, "start", *WRITERS])
                finally:
                    self.run("resume-source-ingress", ["docker", "unpause", frontend])
                assert self.base_url("source-port-after-resume", self.source) == self.base
                self.run("reload-source-after-resume", [*self.source, "exec", "-T", "frontend", "nginx", "-s", "reload"])
                self.ping("source-resumed", self.base)
                self.run_json("source-socketio-after-resume", [self.python, "scripts/phase0-validate-realtime.py"])
                cleanup["source_resumed"] = True

            artifacts = self.private / "backup"
            data["artifacts"] = {file.name: {"bytes": file.stat().st_size,
                                            "sha256": hashlib.file_digest(file.open("rb"), "sha256").hexdigest()}
                                 for file in sorted(artifacts.iterdir()) if file.is_file()}
            assert len(data["artifacts"]) == 6
            heartbeat()
            restore_start = time.monotonic()
            try:
                self.run("start-restore-services", [*target, "up", "-d", "--no-build", "backend", "db",
                                                   "redis-cache", "redis-queue"])
                actual = self.volumes("independent-target-volumes", project)
                assert {f"{project}_{volume}" for volume in ("sites", "db-data", "logs", "redis-queue-data")} == set(actual)
                assert not set(actual) & set(self.source_volumes)
                self.evidence["environment"]["restore_volumes"] = actual
                for service, destination in (("backend", "/home/frappe/frappe-bench/sites"), ("db", "/var/lib/mysql")):
                    inspected = json.loads(self.run(f"inspect-restore-{service}-mounts", ["docker", "inspect",
                            "--format", "{{json .Mounts}}", f"{project}-{service}-1"]))
                    volume, = (mount["Name"] for mount in inspected if mount["Destination"] == destination)
                    assert volume == f"{project}_{'sites' if service == 'backend' else 'db-data'}"
                self.run("bootstrap-empty-target", [*target, "run", "--rm", "--no-deps", "create-site"], timeout=300)
                self.run("copy-to-restore-stack", ["docker", "cp", str(artifacts), f"{backend}:{package}"])
                self.run("restrict-target-package", ["docker", "exec", "-u", "root", backend,
                                                      "chown", "-R", "frappe:frappe", package])
                self.run("restore-native-bench", ["docker", "exec", backend, "sh", "-eu", "-c", RESTORE,
                                                  "restore", package], timeout=300)
                restored_store = self.probe("restore-extension-sqlite", backend, "restore", package)
                assert restored_store == source_store, (restored_store, source_store)
                data["source_and_restored_store"] = restored_store
                self.run("start-restore-ingress", [*target, "up", "-d", "--no-build", "frontend"])
                restored_base = self.base_url("restored-port", target)
                assert restored_base != self.base
                self.evidence["environment"]["restored_base_url"] = restored_base
                target_env = {**self.env, "ERP_EXPANSION_REALTIME_ORIGIN": restored_base,
                              "ERP_EXPANSION_COMMERCE_ORIGIN": restored_base}
                self.run("bind-restored-origin", [*target, "up", "-d", "--no-deps", "--no-build",
                                                 "--force-recreate", "backend"], env=target_env)
                self.run("reload-restored-upstream", [*target, "exec", "-T", "frontend", "nginx", "-s", "reload"],
                         env=target_env)
                self.ping("restored-ping", restored_base)
                self.evidence["cases"]["restored_refresh"] = self.action(
                    "rebuild-restored-report-session", "HTTP refresh and origin checks(restored)", lambda:
                    self.restored_refresh(restored_base, rehearsal, source_cursor))
                target_facts = self.action("read-restored-business-state", "HTTP readback(restored)", lambda:
                                           scenario.readback(restored_base, *rehearsal.coordinates(), rehearsal.query))
                diff = [key for key in source_facts if source_facts[key] != target_facts[key]]
                self.evidence["differences"]["restore_business_fields"] = diff
                data["compared_fields"] = list(source_facts)
                assert not diff, diff
                data["restore_and_verify_seconds"] = round(time.monotonic() - restore_start, 3)
                heartbeat()
                self.cutback(project, restored_base, rehearsal.order)
            finally:
                self.run("remove-independent-target", [*target, "down", "-v", "--remove-orphans"])
                cleanup["restore_containers_removed"] = self.run("target-containers-after-cleanup",
                                                                   [*target, "ps", "-aq"]) == ""
                cleanup["restore_volumes_removed"] = self.volumes("target-volumes-after-cleanup", project) == []
                cleanup["restore_networks_removed"] = self.run("target-networks-after-cleanup", [
                    "docker", "network", "ls", "--filter", f"label=com.docker.compose.project={project}",
                    "--format", "{{.Name}}",
                ]) == ""
                assert all(cleanup[key] for key in ("restore_containers_removed", "restore_volumes_removed",
                                                    "restore_networks_removed"))
        finally:
            self.run("remove-source-container-package", ["docker", "exec", self.source_backend, "rm", "-rf", package])
            if (self.private / "backup").exists():
                shutil.rmtree(self.private / "backup")
            cleanup["raw_backup_removed"] = not (self.private / "backup").exists()

    def restored_refresh(self, base, rehearsal, source_cursor):
        stock = scenario.operator(base, "p0.stock@example.invalid")
        same_origin = {"Origin": base}
        ready = scenario.realtime.request(stock, scenario.realtime.FEED, rehearsal.sub, headers=same_origin)
        assert ready["state"] == "ready"
        denied = scenario.realtime.request(stock, scenario.realtime.FEED,
            {**rehearsal.sub, "after": source_cursor, "wait_ms": 0}, headers=same_origin, status=403)
        assert denied["error"]["code"] == "REALTIME_CURSOR_SCOPE_CHANGED"
        admin = scenario.operator(base)
        scenario.commerce.expect(admin, "GET", rehearsal.order, 200, origin=base)
        result = stock.request("GET", "/api/business/v1/realtime/actions")["data"]
        assert result["states"]
        return {"new_cursor": "ready", "source_cursor_http": 403, "target_origin_commerce_http": 200,
                "restored_operator_todo_count": len(result["states"])}

    def cutback(self, project, base, order):
        override = self.private / "disable-expansion.json"
        override.write_text(json.dumps({"services": {
            service: {"environment": {key: "[]" if key.endswith("WAREHOUSES") else "0" if key in SWITCHES[:3]
                                      else "" for key in SWITCHES}}
            for service in ("backend", "queue-long", "queue-short")
        }}))
        compose = self.compose(project, override)
        started = time.monotonic()
        self.run("disable-expansion-on-restored-stack", [*compose, "up", "-d", "--no-deps", "--no-build",
                                                         "--force-recreate", "backend"])
        self.run("reload-disabled-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        self.ping("disabled-stack-ping", base)

        def check():
            operator = scenario.operator(base)
            context = operator.call("erpnext_zh.workbench.get_context", {})
            assert context["groups"] and "expansion" not in context and "commerce" not in context
            for route in ("/desk/hardware-workbench", "/w6-entry"):
                with operator.opener.open(base + route, timeout=30) as page:
                    assert page.status == 200
            try:
                operator.opener.open(base + "/b2b-order", timeout=30)
            except HTTPError as error:
                assert error.code == 404
                assert b"COMMERCE_DISABLED" in error.read()
            else:
                raise AssertionError("Disabled B2B page was reachable")
            scenario.commerce.expect(operator, "GET", order, 404, "COMMERCE_DISABLED")
            scope = {"company": scenario.commerce.FIXTURE["company_id"], "warehouse": scenario.bridge.MAIN}
            report = scenario.realtime.request(operator, scenario.realtime.REPORT,
                {"metric": "warehouse.movements", "filters": scope}, status=404)
            assert report["error"]["code"] == "REPORTS_DISABLED"
            refresh = scenario.realtime.request(operator, scenario.realtime.FEED,
                {"metric": "warehouse.movements", "scope": scope}, status=404)
            assert refresh["error"]["code"] == "REALTIME_DISABLED"
            options = operator.request("GET", "/api/business/v1/entry-options?kind=sales_delivery")
            assert options["data"]
            rows = operator.run_report("Stock Ledger", {"company": scenario.commerce.FIXTURE["company_id"],
                                                        "from_date": "2026-10-03",
                                                        "to_date": datetime.now(timezone.utc).date().isoformat()})
            assert rows["result"]
            return {"known_workbench_groups": len(context["groups"]), "native_stock_report": "Stock Ledger",
                    "native_report_rows": len(rows["result"]), "disabled_b2b_http": 404,
                    "disabled_commerce_api_http": 404, "disabled_report_http": 404, "disabled_realtime_http": 404,
                    "existing_routes_http": {"/desk/hardware-workbench": 200,
                                                                               "/w6-entry": 200,
                                                                               "/api/business/v1/entry-options": 200}}

        self.evidence["cases"]["cutback"] = self.action("disabled-expansion-smoke", "HTTP cutback check(restored)", check)
        self.evidence["cutback_seconds"] = round(time.monotonic() - started, 3)

    def run_browser(self, batch, voucher=None):
        command = ["node", f"scripts/validate-expansion-batch{batch}-browser.js", "--native-url", self.base,
                   "--python", self.python, "--screenshots-dir", str(self.private / "screenshots")]
        if batch == 8:
            command.extend(["--backend-container", self.source_backend, "--native-voucher", voucher])
        self.run_json(f"batch-{batch}-browser", command, timeout=360)

    def execute(self):
        self.inputs()
        heartbeat()
        self.regressions()
        heartbeat()
        rehearsal = scenario.Rehearsal(self.base)
        try:
            self.action("one-order-full-chain", "batch17 scenario.rehearse() over HTTP", rehearsal.rehearse)
            first_delivery = rehearsal.cases["resume from disconnected cursor and refresh chart data"]["delivery"]
            self.run_browser(8, first_delivery)
            self.backup_restore(rehearsal)
        finally:
            self.evidence["cases"]["full_chain"] = rehearsal.cases
            self.evidence["cleanup"]["source_fixture"] = self.action(
                "reverse-native-fixtures", "batch17 scenario.cleanup() via workflow and HTTP", rehearsal.cleanup)
        heartbeat()
        # The existing portal validator provisions both buyers and must run after fixture cleanup.
        self.run_browser(15)
        self.run("diff-check", ["git", "diff", "--check"])
        self.run("git-status", ["git", "status", "--short"])
        evidence = self.evidence
        assert evidence["cleanup"]["source_resumed"] and evidence["cleanup"]["raw_backup_removed"]


def main():
    started = time.monotonic()
    gate = Gate()
    try:
        gate.execute()
    except Exception as error:
        # Keep exception tracebacks and native responses in the private run directory only.
        import traceback
        (gate.private / "failure.log").write_text(traceback.format_exc())
        failing = [check["name"] for check in gate.evidence["checks"] if check.get("exit_code") != 0]
        last = failing[-1] if failing else "gate setup or postcondition"
        gate.evidence["error"] = {
            "step": last, "type": type(error).__name__,
            "command_failure": str(error) if isinstance(error, RuntimeError) and
            re.match(r"^[a-z0-9-]+ (exited |timed out )", str(error)) else None,
        }
        print(f"Batch 17 failed at {last}. Private diagnostics: {gate.private}", file=sys.stderr)
        return 1
    else:
        gate.evidence["gate"]["exit_code"] = 0
        print(f"Batch 17 passed. Private diagnostics: {gate.private}")
        return 0
    finally:
        gate.evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 3)
        gate.evidence["finished_at"] = utc()
        atomic_json(EVIDENCE / "batch-17.json", gate.evidence)


if __name__ == "__main__":
    sys.exit(main())
