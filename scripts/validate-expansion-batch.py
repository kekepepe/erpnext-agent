#!/usr/bin/env python3
"""Run the ERP expansion acceptance gate and record synthetic evidence."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
BASE_SHA = "55fc1dda50e525c14b3274b2fbaceaf84485868d"
EVIDENCE_DIR = ROOT / "phase0/evidence/erp-expansion"
REPORTS = ("stock_balance", "stock_ledger", "purchase_analytics", "sales_analytics",
           "accounts_receivable", "accounts_payable", "general_ledger")


def write_evidence(evidence):
    path = EVIDENCE_DIR / f"batch-{evidence['batch']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as handle:
        handle.write(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
    os.chmod(handle.name, 0o644)
    os.replace(handle.name, path)


def batch_one():
    project = f"erp_expansion_b1_{uuid4().hex[:12]}"
    tag = project.replace("_", "-")
    logs = Path(tempfile.mkdtemp(prefix="erp-expansion-b1-"))
    evidence = {
        "batch": 1,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 1",
                 "exit_code": None},
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
            "compose_project": project,
            "image": f"erpnext-phase0-zh:{tag}",
            "site": "frontend",
            "base_url": None,
            "volumes": [],
        },
        "baseline": {
            "expected_sha": BASE_SHA,
            "features": [
                "W6 native purchase receipt and delivery note drafts",
                "Native roles, warehouse scope and approvals, plus W6 job-view presets",
                "1A pricing advisory and 2A source linkage",
                "Native stock, trade and accounting reports",
            ],
            "excluded_worktree_changes": [
                "Main worktree reconciliation statement conversion and language switch changes",
                "Existing sites, including port 8080, existing volumes and business data",
            ],
            "external_dependencies": {
                "Q4": "Role matrix and headcount for W4 UAT",
                "Q6": "Finance calculation definitions and approval for 2B",
                "Q7": "English source-order samples for N-3/N-5",
                "M1": "Real migration inputs and reconciliation",
                "A1": "Release readiness and real UAT",
            },
        },
        "coverage_limits": [
            "Batch 1 has no new dashboard, metric, ecommerce or external integration flows",
            "Desktop and mobile visual checks are outside this baseline gate",
        ],
        "checks": [],
    }
    started = time.monotonic()
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_"))}
    env.update(COMPOSE_PROJECT_NAME=project, COMPOSE_DISABLE_ENV_FILE="1",
               ERP_EXPANSION_IMAGE_TAG=tag, PHASE0_APPROVAL_MANIFEST=str(logs / "approval.json"))
    compose = ["docker", "compose", "-p", project]
    for file in ("phase0/compose.yaml", "phase0/compose.zh.yaml",
                 "phase0/compose.workbench.yaml", "phase0/expansion/compose.batch-1.yaml"):
        compose.extend(["-f", file])
    bench = [*compose, "exec", "-T", "backend", "bench", "--site", "frontend"]
    python = str(logs / "venv/bin/python")

    def run(name, command, summary=None, timeout=600):
        check = {"name": name, "command": shlex.join(command).replace(str(logs), "<private-run-dir>")}
        evidence["checks"].append(check)
        check_started = time.monotonic()
        print(f"Running {name}", flush=True)
        log = logs / f"{name}.log"
        try:
            with log.open("w", encoding="utf-8") as output:
                result = subprocess.run(command, cwd=ROOT, env=env, stdout=output,
                                        stderr=subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = result.returncode
            if result.returncode:
                raise RuntimeError(f"{name} exited {result.returncode}")
            if summary:
                check["cases"] = summary
            return log.read_text(encoding="utf-8", errors="replace").strip()
        except subprocess.TimeoutExpired as error:
            check["exit_code"] = None
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        except OSError as error:
            check["exit_code"] = None
            raise RuntimeError(f"{name} could not start ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - check_started, 2)
            write_evidence(evidence)

    def validate(name, script, cases, *args):
        return run(name, [python, f"scripts/phase0-{script}.py", *args], cases)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        if sha != BASE_SHA:
            raise RuntimeError("Worktree HEAD differs from the fixed Batch 1 SHA")
        # Test the actual checked-out baseline, while allowing Batch 1's own files.
        changed = set(run("baseline-diff", ["git", "diff", "--name-only", BASE_SHA, "--"]).splitlines())
        if changed - {".gitignore", "scripts/phase0-check.sh", "scripts/phase0-validate-output.py",
                      "scripts/phase0-validate-source-linkage.py",
                      "scripts/phase0-validate-pricing-advisory.py"}:
            raise RuntimeError("Tracked changes outside the Batch 1 gate are present")
        if run("baseline-untracked-apps", ["git", "ls-files", "--others", "--exclude-standard", "--", "apps"]):
            raise RuntimeError("Untracked app files would enter the baseline image")
        evidence["environment"]["docker_engine"] = run(
            "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30)
        evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        run("compose-config", [*compose, "config", "--quiet"])
        if run("new-project", [*compose, "ps", "-aq"]):
            raise RuntimeError("Isolated project already contains containers")
        if run("new-volumes", ["docker", "volume", "ls", "--filter",
                               f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]):
            raise RuntimeError("Isolated project already contains volumes")
        run("build", [*compose, "build", "backend"], timeout=900)
        # Several services populate the same empty sites volume from the image.
        # Serialize initial creation to avoid a daemon race copying its assets.
        run("compose-up", [*compose, "--parallel", "1", "up", "-d", "--no-build", "--pull", "missing"])
        evidence["environment"]["volumes"] = sorted(run(
            "compose-volumes", ["docker", "volume", "ls", "--filter",
                                f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]
        ).splitlines())
        expected_volumes = {f"{project}_{suffix}" for suffix in ("sites", "db-data", "logs", "redis-queue-data")}
        if set(evidence["environment"]["volumes"]) != expected_volumes:
            raise RuntimeError("Compose volumes do not match the four isolated Phase 0 volumes")
        binding = run("compose-port", [*compose, "port", "frontend", "8080"])
        address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not address or address[1] == "8080":
            raise RuntimeError("Frontend did not receive a dedicated loopback port")
        env["PHASE0_BASE_URL"] = f"http://{binding}"
        env["PHASE0_CHECK_PORT"] = address[1]
        evidence["environment"]["base_url"] = env["PHASE0_BASE_URL"]
        evidence["environment"]["shutdown_command"] = shlex.join([*compose, "stop"])
        evidence["environment"]["shutdown_env"] = {"ERP_EXPANSION_IMAGE_TAG": tag}

        run("create-site", [*compose, "wait", "create-site"], "Fresh native site exited successfully", timeout=240)
        apps = json.loads(run("native-site", [*bench, "list-apps", "--format", "json"]))
        if set(apps["frontend"]) != {"frappe", "erpnext"}:
            raise RuntimeError("Fresh site must contain only Frappe and ERPNext before extension installation")
        run("install-localization", [*bench, "install-app", "erpnext_zh"])
        run("install-approval", [*bench, "install-app", "hardware_erp"])
        run("migrate", [*bench, "migrate"])
        run("native-fixtures", [*bench, "execute", "erpnext.setup.setup_wizard.operations.install_fixtures.install",
                                "--kwargs", '{"country":"China"}'])
        run("clear-cache", [*bench, "clear-cache"])
        healthy = run("phase0-health", ["./scripts/phase0-check.sh"],
                      "All nine long-running services, completed create-site, v16 apps and HTTP ping")
        evidence["environment"]["apps"] = healthy.splitlines()[:-1]

        interpreter = sys.executable
        if sys.version_info < (3, 10):
            interpreter = next((path for version in range(11, 15)
                                if (path := shutil.which(f"python3.{version}"))), None)
            if not interpreter:
                raise RuntimeError("Python 3.11+ is required for the existing validators")
        run("validation-venv", [interpreter, "-m", "venv", str(logs / "venv")])
        evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
        run("python-requirements", [python, "-m", "pip", "install", "-r", "phase0/localization/requirements.txt"])
        run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"])
        unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])
        evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", unit)[1])
        node = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js"])
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node)[1])

        validate("release-config", "configure-release", "R1 company and release fixtures", "--apply")
        validate("localization", "localize", "Chinese Phase 0 presentation fixtures", "--apply")
        validate("seed", "seed", "P0 synthetic masters and opening stock")
        validate("purchase", "validate-purchase", "Purchase, partial receipt, payable, payments and return")
        validate("stock", "validate-stock", "Opening stock, issue, transfer, adjustment and negative-stock rejection")
        validate("sales", "validate-sales", "Quotation, sales, partial delivery, receivable, payments and return")
        validate("phase0-access", "validate-access", "Native roles, approval, cancellation and audit fixtures")
        validate("release-access-config", "configure-access", "R1 minimum roles, permissions and workflows", "--apply")
        validate("release-report-config", "configure-reports", "Native report roles and entries", "--apply")
        validate("native-reporting", "validate-reporting", {
            "reports": REPORTS,
            "endpoint": "/api/method/frappe.desk.query_report.run",
            "checks": "Native row, balance, return, cancellation and bilingual print assertions",
        })
        report_access = validate("native-report-access", "validate-output",
                                 "Authorized R1 roles and cross-company denial or empty results", "--reports-only")
        evidence["checks"][-1]["results"] = json.loads(report_access.splitlines()[-1])
        validate("release-drafts", "validate-release", "R1 native draft fixtures", "--create-drafts")
        access = validate("release-access", "validate-release-access",
                          "Native R1 workflow, permissions and audit matrix", "--exercise")
        access_counts = next(json.loads(line) for line in access.splitlines() if line.startswith('{"cases":'))
        evidence["checks"][-1]["counts"] = {key: access_counts[key] for key in ("cases", "checks")}
        validate("w6", "validate-w6-adapter", {
            "count": 10,
            "entry": "/w6-entry",
            "api_prefix": "/api/business/v1",
            "checks": ["Guest and CSRF rejection", "Native role and warehouse scope",
                       "Purchase Receipt and Delivery Note draft roundtrip", "Concurrent replay and revisions",
                       "Zero stock and GL postings", "Record isolation and server-side job-view presets"],
        })
        validate("source-linkage", "validate-source-linkage", "2A source and remaining quantity regression")
        validate("pricing-advisory", "validate-pricing-advisory", "1A pricing advisory regression")
        run("git-diff", ["git", "diff", "--check"])
    except (RuntimeError, ValueError, KeyError, TypeError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 1 failed. {error}. Private diagnostics: {logs}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 1 passed at {env['PHASE0_BASE_URL']}. Private diagnostics: {logs}")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_TWO_FILES = [
    "docs/EXPANSION_METRICS.md",
    "phase0/expansion/metrics.registry.json",
    "phase0/expansion/metrics.fixtures.json",
    "scripts/validate-expansion-metrics.py",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-2.json",
    "BATCH_STATUS.json",
]


def batch_two():
    started = time.monotonic()
    evidence = {
        "batch": 2,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 2",
                 "exit_code": None},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version()},
        "baseline": {"expected_sha": BASE_SHA,
                     "evidence": "phase0/evidence/erp-expansion/batch-1.json"},
        "files": BATCH_TWO_FILES,
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "Batch 2 fixture assertions exercise the contract without Frappe or a production read engine.",
            "Native report and native role checks run separately on the existing Batch 1 site.",
            "Extension adapter comparison, live authorization/revocation, real exports and browser checks are later batches.",
            "Q4 role mapping and Q6 financial definitions require business confirmation.",
        ],
    }
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"

    def run(name, command, *, cases=None):
        check = {"name": name, "command": shlex.join(command), "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        check_started = time.monotonic()
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=120)
            check["exit_code"] = result.returncode
            if result.returncode:
                # Synthetic fixture diagnostics are safe. ERP responses may contain session details.
                if name == "metric-contract":
                    check["diagnostic"] = result.stdout.strip().splitlines()[-1:]
                raise RuntimeError(f"{name} exited {result.returncode}")
            if cases is not None:
                check["cases"] = cases
            return result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{name} could not finish ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - check_started, 2)
            write_evidence(evidence)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        baseline_path = EVIDENCE_DIR / "batch-1.json"
        required_inputs = [baseline_path, ROOT / "docs/BUSINESS_API_W6.md",
                           ROOT / "phase0/reporting-validation.json",
                           ROOT / "docs/EXPANSION_METRICS.md"]
        missing = [str(path.relative_to(ROOT)) for path in required_inputs if not path.is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        baseline_checks = {check["name"]: check["exit_code"] for check in baseline["checks"]}
        if (sha != BASE_SHA or baseline["baseline"]["actual_sha"] != sha or
                baseline["batch"] != 1 or baseline["gate"]["exit_code"] != 0 or
                any(baseline_checks.get(name) != 0
                    for name in ("native-reporting", "native-report-access", "w6"))):
            raise RuntimeError("Missing passing Batch 1 native report, access or W6 evidence for the current HEAD")

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required for Batch 2")
        evidence["environment"]["validation_python"] = run("python-version", [interpreter, "--version"])
        results = json.loads(run("metric-contract", [interpreter, "scripts/validate-expansion-metrics.py"]))
        evidence["checks"][-1]["results"] = results
        evidence["differences"] = results["differences"]

        for test in ("test_pilot_api.py", "test_business_api.py"):
            output = run(test, [interpreter, "-m", "unittest", "discover", "-s", "scripts", "-p", test])
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", output)[1])

        previous_env = baseline["environment"]
        project = previous_env["compose_project"]
        tag = previous_env["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
        if not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project) or tag != project.replace("_", "-"):
            raise RuntimeError("Batch 1 evidence does not identify an isolated Compose project")
        env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
        evidence["environment"]["docker_engine"] = run(
            "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"])
        evidence["environment"]["docker_compose"] = run(
            "compose-version", ["docker", "compose", "version"])
        volumes = sorted(run("existing-site-volumes", [
            "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
            "--format", "{{.Name}}",
        ]).splitlines())
        if not volumes or volumes != sorted(previous_env["volumes"]):
            raise RuntimeError("The existing Compose volumes differ from Batch 1 evidence")
        compose = ["docker", "compose", "-p", project]
        for path in ("phase0/compose.yaml", "phase0/compose.zh.yaml",
                     "phase0/compose.workbench.yaml", "phase0/expansion/compose.batch-1.yaml"):
            compose.extend(["-f", path])
        binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
        address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not address or address[1] == "8080":
            raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
        env.update(PHASE0_BASE_URL=f"http://{binding}", PHASE0_CHECK_PORT=address[1])
        evidence["environment"].update(
            compose_project=project, image=previous_env["image"], site=previous_env["site"],
            base_url=env["PHASE0_BASE_URL"], reused_volumes=volumes,
            batch_1_base_url=previous_env["base_url"],
        )
        output = run("existing-site-health", ["./scripts/phase0-check.sh"])
        evidence["environment"]["apps"] = output.splitlines()[:-1]
        report_output = run("native-reporting", [interpreter, "scripts/phase0-validate-reporting.py"], cases={
            "reports": REPORTS, "source": "/api/method/frappe.desk.query_report.run",
            "checks": "Fixed native balances, signed movements, returns, cancellation, ageing and HTML print previews",
        })
        native_results = next(line[len("EVIDENCE "):] for line in report_output.splitlines()
                              if line.startswith("EVIDENCE "))
        evidence["checks"][-1]["results"] = json.loads(native_results)
        outcomes = json.loads(run("native-report-access",
                                  [interpreter, "scripts/phase0-validate-output.py", "--reports-only"])
                              .splitlines()[-1])
        if len(outcomes) != len(REPORTS) or any(row["cross_company"] not in {"DENIED", "EMPTY"}
                                               for row in outcomes):
            raise RuntimeError("Native report access did not verify all seven reports")
        evidence["checks"][-1]["results"] = outcomes
        run("git-diff", ["git", "diff", "--check"])
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 2 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 2 passed. {results['metric_count']} metrics and {results['fixture_count']} fixtures.")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_THREE_FILES = [
    "apps/hardware_erp/hardware_erp/business_api.py",
    "apps/hardware_erp/hardware_erp/expansion_reports.py",
    "apps/hardware_erp/hardware_erp/expansion_reports_native.py",
    "docs/EXPANSION_METRICS.md",
    "docs/EXPANSION_REPORTS_API.md",
    "phase0/expansion/compose.batch-3.yaml",
    "phase0/expansion/metrics.fixtures.json",
    "phase0/expansion/metrics.registry.json",
    "scripts/phase0-pilot-api.py",
    "scripts/validate-expansion-batch.py",
    "scripts/validate-expansion-reports.py",
    "phase0/evidence/erp-expansion/batch-3.json",
    "BATCH_STATUS.json",
]


def batch_three():
    started = time.monotonic()
    evidence = {
        "batch": 3, "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 3", "exit_code": None},
        "baseline": {"expected_sha": BASE_SHA, "prerequisites": [
            "phase0/evidence/erp-expansion/batch-1.json", "phase0/evidence/erp-expansion/batch-2.json"]},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version()},
        "entrypoints": {
            "query": "POST /api/business/v1/reports/query",
            "synthetic_launch": "python3.11 scripts/phase0-pilot-api.py --reports-actor warehouse",
            "native_reference": "POST /api/method/frappe.desk.query_report.run",
        },
        "files": BATCH_THREE_FILES, "checks": [], "differences": [],
        "coverage_limits": [
            "Native parity covers the two signed Stock Entry transfer rows for the fixed P0 fixture.",
            "Other metric sources run against normalized synthetic snapshots. Q4 and Q6 remain open.",
            "Native posting history is queried using current ERP state. Prior captured slices expire after 15 minutes.",
            "Real-time refresh SLO, browser rendering, production data and finance reconciliation are outside Batch 3.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"

    def run(name, command, *, safe_diagnostic=False):
        step_started = time.monotonic()
        check = {"name": name, "command": shlex.join(command), "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=120)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode != 0:
                if safe_diagnostic:
                    check["diagnostic"] = output.splitlines()[-8:]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{name} could not finish ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 2)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        inputs = [*evidence["baseline"]["prerequisites"], "docs/EXPANSION_METRICS.md",
                  "phase0/expansion/metrics.registry.json", "phase0/expansion/metrics.fixtures.json"]
        missing = [name for name in inputs if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        batch1, batch2 = (json.loads((ROOT / name).read_text(encoding="utf-8")) for name in inputs[:2])
        if sha != BASE_SHA or any(record["batch"] != batch or record["gate"]["exit_code"] != 0
                                  or record["baseline"]["actual_sha"] != sha
                                  for batch, record in enumerate((batch1, batch2), start=1)):
            raise RuntimeError("Missing passing Batch 1 and 2 evidence for the current HEAD")

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")
        with tempfile.TemporaryDirectory(prefix="erp-expansion-b3-") as private_dir:
            private = Path(private_dir)
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"], safe_diagnostic=True)
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], safe_diagnostic=True)
            output = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", output)[1])
            contract = json.loads(run("metric-contract", [python, "scripts/validate-expansion-metrics.py"],
                                      safe_diagnostic=True))
            evidence["checks"][-1]["summary"] = {
                key: contract[key] for key in ("metric_count", "fixture_count", "permission_denials")
            }
            synthetic_output = run("synthetic-report-runtime", [python, "scripts/validate-expansion-reports.py",
                                                               "synthetic"], safe_diagnostic=True)
            synthetic = json.loads(synthetic_output.splitlines()[-1])
            evidence["checks"][-1]["results"] = synthetic
            evidence["differences"].extend(synthetic["differences"])

            prior = batch1["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-") or batch2["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 1 and 2 evidence does not identify the same isolated Compose project")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"])
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}",
            ]).splitlines())
            if not volumes or volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")
            compose = ["docker", "compose", "-p", project]
            for path in ("phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                         "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml"):
                compose.extend(["-f", path])
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            env.update(PHASE0_BASE_URL=f"http://{binding}", PHASE0_CHECK_PORT=address[1])
            evidence["environment"].update(compose_project=project, image=prior["image"], site=prior["site"],
                                           base_url=env["PHASE0_BASE_URL"], reused_volumes=volumes)
            run("load-report-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                        "--force-recreate", "backend"], safe_diagnostic=True)
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "10",
                                "--retry-delay", "1", "--retry-connrefused", "--max-time", "5",
                                f"http://{binding}/api/method/ping"])
            output = run("existing-site-health", ["./scripts/phase0-check.sh"])
            evidence["environment"]["apps"] = output.splitlines()[:-1]
            native = json.loads(run("native-report-runtime", [python, "scripts/validate-expansion-reports.py",
                                                             "native"], safe_diagnostic=True))
            evidence["checks"][-1]["results"] = native
            evidence["differences"].extend(native["differences"])
            output = run("native-stock-and-finance-regression", [python, "scripts/phase0-validate-reporting.py"])
            evidence["checks"][-1]["results"] = json.loads(next(
                line.removeprefix("EVIDENCE ") for line in output.splitlines() if line.startswith("EVIDENCE ")))
            output = run("native-report-access", [python, "scripts/phase0-validate-output.py", "--reports-only"])
            outcomes = json.loads(output.splitlines()[-1])
            if len(outcomes) != len(REPORTS) or any(row["cross_company"] not in {"DENIED", "EMPTY"}
                                                   for row in outcomes):
                raise RuntimeError("Native report access did not verify all seven reports")
            evidence["checks"][-1]["results"] = outcomes
            output = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"])
            evidence["checks"][-1]["results"] = output.splitlines()[-20:]

            run("worktree-diff-check", ["git", "diff", "--check"])
            env["GIT_INDEX_FILE"] = str(private / "batch-3-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_THREE_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
            del env["GIT_INDEX_FILE"]
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 3 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 3 passed. {synthetic['fixture_count']} fixed values and {len(native['cases'])} native checks.")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_FOUR_FILES = [
    "apps/erpnext_zh/erpnext_zh/hooks.py",
    "apps/erpnext_zh/erpnext_zh/workbench.py",
    "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.css",
    "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/report_client.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/synthetic_home.html",
    "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts/LICENSE",
    "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts/MANIFEST.json",
    "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts/frappe-charts.min.css",
    "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts/frappe-charts.umd.js",
    "phase0/expansion/compose.batch-4.yaml",
    "scripts/phase0-pilot-api.py",
    "scripts/test_expansion_dashboard.js",
    "scripts/test_expansion_workbench.py",
    "scripts/validate-expansion-batch4-browser.js",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-4.json",
    "BATCH_STATUS.json",
]


def batch_four():
    started = time.monotonic()
    evidence = {
        "batch": 4,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 4", "exit_code": None},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [
                "phase0/evidence/erp-expansion/batch-1.json",
                "phase0/evidence/erp-expansion/batch-2.json",
                "phase0/evidence/erp-expansion/batch-3.json",
            ],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "desk_workbench_home": "/desk/hardware-workbench",
            "synthetic_home": "/expansion-home",
            "synthetic_launch": "python3.11 scripts/phase0-pilot-api.py --reports-actor management",
            "report_query_api": "POST /api/business/v1/reports/query",
            "synthetic_context_api": "GET /api/business/v1/reports/context",
            "panel_registry_api": "window.hardware_expansion_panels.registerPanel(config)",
        },
        "chart_component": {},
        "files": BATCH_FOUR_FILES,
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "On the live isolated ERPNext site, only warehouse.movements is connected to native ERPNext data; management KPIs/trends/exceptions are verified in Synthetic Preview Mode and never presented as real business data in native Desk.",
            "Sales, purchase, full inventory and finance dashboard panels are deferred to Batches 5 and 6 via the declarative panel_registry API.",
            "Real-time push refresh SLO (p95 <= 5s) and reconnect recovery belong to Batches 7 and 8.",
            "Q4 role matrix and Q6 financial calculation definitions remain open external inputs.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    redactions = []

    def sanitize(text):
        for old, new in redactions:
            text = text.replace(old, new)
        return text

    def run(name, command, *, safe_diagnostic=False, timeout=180):
        step_started = time.monotonic()
        check = {"name": name, "command": sanitize(shlex.join(command)), "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=timeout)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode != 0:
                if safe_diagnostic:
                    check["diagnostic"] = [sanitize(line) for line in output.splitlines()[-10:]]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{name} could not finish ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 2)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        inputs = [
            *evidence["baseline"]["prerequisites"],
            "docs/EXPANSION_REPORTS_API.md",
            "phase0/expansion/metrics.registry.json",
            "phase0/expansion/metrics.fixtures.json",
            "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts/MANIFEST.json",
        ]
        missing = [name for name in inputs if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        batch1, batch2, batch3 = (json.loads((ROOT / name).read_text(encoding="utf-8")) for name in inputs[:3])
        if sha != BASE_SHA or any(record["batch"] != batch or record["gate"]["exit_code"] != 0
                                  or record["baseline"]["actual_sha"] != sha
                                  for batch, record in enumerate((batch1, batch2, batch3), start=1)):
            raise RuntimeError("Missing passing Batch 1, 2 and 3 evidence for the current HEAD")

        # Verify locally vendored pinned chart library integrity and license
        vendor_dir = ROOT / "apps/erpnext_zh/erpnext_zh/public/expansion/vendor/frappe-charts"
        manifest = json.loads((vendor_dir / "MANIFEST.json").read_text(encoding="utf-8"))
        if manifest.get("package") != "frappe-charts" or manifest.get("license") != "MIT":
            raise RuntimeError("Unexpected vendored chart library manifest")
        for fname, meta in manifest["files"].items():
            raw = (vendor_dir / fname).read_bytes()
            actual_sha = hashlib.sha256(raw).hexdigest()
            if len(raw) != meta["bytes"] or actual_sha != meta["sha256"]:
                raise RuntimeError(f"Vendored chart asset checksum mismatch: {fname}")
        evidence["chart_component"] = {
            "package": manifest["package"],
            "version": manifest["version"],
            "license": manifest["license"],
            "source": manifest["source"],
            "verified_files": sorted(manifest["files"].keys()),
        }

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/report_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
            "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
            "scripts/validate-expansion-batch4-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file], safe_diagnostic=True)

        node_out = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                     "scripts/test_expansion_dashboard.js"], safe_diagnostic=True)
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node_out)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")

        with tempfile.TemporaryDirectory(prefix="erp-expansion-b4-") as private_dir:
            private = Path(private_dir)
            shots_dir = private / "screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            redactions.append((str(private), "<private-run-dir>"))
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"], safe_diagnostic=True)
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], safe_diagnostic=True)
            py_unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                          safe_diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py_unit)[1])
            contract = json.loads(run("metric-contract", [python, "scripts/validate-expansion-metrics.py"],
                                      safe_diagnostic=True))
            evidence["checks"][-1]["summary"] = {
                key: contract[key] for key in ("metric_count", "fixture_count", "permission_denials")
            }
            syn_out = run("synthetic-report-runtime", [python, "scripts/validate-expansion-reports.py", "synthetic"],
                          safe_diagnostic=True)
            syn_res = json.loads(syn_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "fixture_count": syn_res["fixture_count"],
                "extra_cases": len(syn_res["extra_cases"]),
            }
            evidence["differences"].extend(syn_res["differences"])

            # Reuse Batch 1 isolated Compose project and volumes without rebuilding
            prior = batch1["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-")
                    or batch2["environment"]["compose_project"] != project
                    or batch3["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 1-3 evidence does not identify the same isolated Compose project")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"])
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}",
            ]).splitlines())
            if not volumes or volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

            compose = ["docker", "compose", "-p", project]
            for path in (
                "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml",
                "phase0/expansion/compose.batch-4.yaml",
            ):
                compose.extend(["-f", path])
            run("load-workbench-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                           "--force-recreate", "backend", "frontend"], safe_diagnostic=True)
            run("clear-cache", [*compose, "exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"],
                safe_diagnostic=True)
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            env.update(PHASE0_BASE_URL=f"http://{binding}", PHASE0_CHECK_PORT=address[1])
            evidence["environment"].update(
                compose_project=project, image=prior["image"], site=prior["site"],
                base_url=env["PHASE0_BASE_URL"], reused_volumes=volumes,
            )
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "15",
                                  "--retry-delay", "1", "--retry-connrefused", "--max-time", "5",
                                  f"http://{binding}/api/method/ping"])
            # Ensure Desk setup_complete flag is enabled idempotently on the isolated site
            run("ensure-desk-setup-complete", [python, "-c", (
                "import os, sys; sys.path.insert(0, 'scripts'); from phase0_api import ERPNextAPI; "
                "api = ERPNextAPI(os.environ['PHASE0_BASE_URL']); api.login('Administrator', 'admin'); "
                "api.update('System Settings', 'System Settings', {'setup_complete': 1}); "
                "ia = api.get_doc('Installed Applications', 'Installed Applications'); "
                "rows = [dict(r, is_setup_complete=1) for r in ia.get('installed_applications', [])]; "
                "api.update('Installed Applications', 'Installed Applications', {'installed_applications': rows})"
            )], safe_diagnostic=True)
            health_out = run("existing-site-health", ["./scripts/phase0-check.sh"])
            evidence["environment"]["apps"] = health_out.splitlines()[:-1]

            wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = wb_out.splitlines()

            w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = w6_out.splitlines()[-20:]

            native_out = run("native-report-runtime", [python, "scripts/validate-expansion-reports.py", "native"],
                             safe_diagnostic=True)
            native_res = json.loads(native_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "cases": native_res["cases"],
                "row_count": native_res["row_count"],
            }
            evidence["differences"].extend(native_res["differences"])

            browser_out = run("browser-e2e", [
                "node", "scripts/validate-expansion-batch4-browser.js",
                "--native-url", env["PHASE0_BASE_URL"],
                "--python", python,
                "--screenshots-dir", str(shots_dir),
            ], safe_diagnostic=True, timeout=180)
            browser_res = json.loads(browser_out.splitlines()[-1])
            browser_res["screenshots_dir"] = "<private-run-dir>/screenshots"
            browser_res["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                          for p in browser_res.get("screenshots", [])]
            evidence["environment"]["browser"] = browser_res.get("browser")
            evidence["checks"][-1]["results"] = browser_res

            run("worktree-diff-check", ["git", "diff", "--check"])
            env["GIT_INDEX_FILE"] = str(private / "batch-4-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_FOUR_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
            del env["GIT_INDEX_FILE"]
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 4 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 4 passed. {len(browser_res['cases'])} browser checks and {evidence['environment']['base_url']} Desk verified.")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_FIVE_FILES = [
    "phase0/expansion/metrics.registry.json",
    "apps/erpnext_zh/erpnext_zh/workbench.py",
    "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.css",
    "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/synthetic_home.html",
    "scripts/phase0-pilot-api.py",
    "scripts/test_expansion_dashboard.js",
    "scripts/test_expansion_workbench.py",
    "scripts/validate-expansion-batch5-browser.js",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-5.json",
    "BATCH_STATUS.json",
]


def batch_five():
    started = time.monotonic()
    evidence = {
        "batch": 5,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 5", "exit_code": None},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [
                "phase0/evidence/erp-expansion/batch-1.json",
                "phase0/evidence/erp-expansion/batch-2.json",
                "phase0/evidence/erp-expansion/batch-3.json",
                "phase0/evidence/erp-expansion/batch-4.json",
            ],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "desk_sales_view": "/desk/hardware-workbench?panel=sales_analytics",
            "desk_purchase_view": "/desk/hardware-workbench?panel=purchase_analytics",
            "synthetic_sales_view": "/expansion-sales",
            "synthetic_purchase_view": "/expansion-purchase",
            "synthetic_launch_sales": "python3.11 scripts/phase0-pilot-api.py --reports-actor sales",
            "synthetic_launch_purchase": "python3.11 scripts/phase0-pilot-api.py --reports-actor purchase",
            "report_query_api": "POST /api/business/v1/reports/query",
            "panel_ids": ["sales_analytics", "purchase_analytics"],
        },
        "files": BATCH_FIVE_FILES,
        "checks": [],
        "differences": [],
        "equality_summary": {},
        "coverage_limits": [
            "On the live isolated ERPNext site, only warehouse.movements is connected to live ERPNext data; sales.* and purchase.* metrics keep explicit synthetic-only markers in native Desk and are verified end-to-end in Synthetic Preview Mode.",
            "Inventory and Finance dashboard panels belong to Batch 6 via the declarative panel_registry API.",
            "Real-time push refresh SLO (p95 <= 5s) and reconnect recovery belong to Batches 7 and 8.",
            "Q4 role matrix and Q6 financial calculation definitions remain open external inputs.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    redactions = []

    def sanitize(text):
        for old, new in redactions:
            text = text.replace(old, new)
        return text

    def run(name, command, *, safe_diagnostic=False, timeout=180):
        step_started = time.monotonic()
        check = {"name": name, "command": sanitize(shlex.join(command)), "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=timeout)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode != 0:
                if safe_diagnostic:
                    check["diagnostic"] = [sanitize(line) for line in output.splitlines()[-10:]]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{name} could not finish ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 2)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        inputs = [
            *evidence["baseline"]["prerequisites"],
            "docs/EXPANSION_METRICS.md",
            "docs/EXPANSION_REPORTS_API.md",
            "phase0/expansion/metrics.registry.json",
            "phase0/expansion/metrics.fixtures.json",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
        ]
        missing = [name for name in inputs if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        batch1, batch2, batch3, batch4 = (
            json.loads((ROOT / name).read_text(encoding="utf-8")) for name in inputs[:4]
        )
        if sha != BASE_SHA or any(
            record["batch"] != batch or record["gate"]["exit_code"] != 0
            or record["baseline"]["actual_sha"] != sha
            for batch, record in enumerate((batch1, batch2, batch3, batch4), start=1)
        ):
            raise RuntimeError("Missing passing Batch 1-4 evidence for the current HEAD")

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/report_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
            "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
            "scripts/validate-expansion-batch5-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file], safe_diagnostic=True)

        node_out = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                     "scripts/test_expansion_dashboard.js"], safe_diagnostic=True)
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node_out)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")

        with tempfile.TemporaryDirectory(prefix="erp-expansion-b5-") as private_dir:
            private = Path(private_dir)
            shots_dir = private / "screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            redactions.append((str(private), "<private-run-dir>"))
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"], safe_diagnostic=True)
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], safe_diagnostic=True)
            py_unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                          safe_diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py_unit)[1])
            contract = json.loads(run("metric-contract", [python, "scripts/validate-expansion-metrics.py"],
                                      safe_diagnostic=True))
            evidence["checks"][-1]["summary"] = {
                key: contract[key] for key in ("metric_count", "fixture_count", "permission_denials")
            }
            syn_out = run("synthetic-report-runtime", [python, "scripts/validate-expansion-reports.py", "synthetic"],
                          safe_diagnostic=True)
            syn_res = json.loads(syn_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "fixture_count": syn_res["fixture_count"],
                "extra_cases": len(syn_res["extra_cases"]),
            }
            evidence["differences"].extend(syn_res["differences"])

            # Reuse Batch 1 isolated Compose project and volumes without rebuilding
            prior = batch1["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-")
                    or batch4["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 1-4 evidence does not identify the same isolated Compose project")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"])
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}",
            ]).splitlines())
            if not volumes or volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

            compose = ["docker", "compose", "-p", project]
            for path in (
                "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml",
                "phase0/expansion/compose.batch-4.yaml",
            ):
                compose.extend(["-f", path])
            run("load-workbench-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                           "--force-recreate", "backend", "frontend"], safe_diagnostic=True)
            run("clear-cache", [*compose, "exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"],
                safe_diagnostic=True)
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            env.update(PHASE0_BASE_URL=f"http://{binding}", PHASE0_CHECK_PORT=address[1])
            evidence["environment"].update(
                compose_project=project, image=prior["image"], site=prior["site"],
                base_url=env["PHASE0_BASE_URL"], reused_volumes=volumes,
            )
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "15",
                                  "--retry-delay", "1", "--retry-connrefused", "--max-time", "5",
                                  f"http://{binding}/api/method/ping"])
            health_out = run("existing-site-health", ["./scripts/phase0-check.sh"])
            evidence["environment"]["apps"] = health_out.splitlines()[:-1]

            wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = wb_out.splitlines()

            w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = w6_out.splitlines()[-20:]

            native_out = run("native-report-runtime", [python, "scripts/validate-expansion-reports.py", "native"],
                             safe_diagnostic=True)
            native_res = json.loads(native_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "cases": native_res["cases"],
                "row_count": native_res["row_count"],
            }
            evidence["differences"].extend(native_res["differences"])

            browser_out = run("browser-e2e", [
                "node", "scripts/validate-expansion-batch5-browser.js",
                "--native-url", env["PHASE0_BASE_URL"],
                "--python", python,
                "--screenshots-dir", str(shots_dir),
            ], safe_diagnostic=True, timeout=180)
            browser_res = json.loads(browser_out.splitlines()[-1])
            browser_res["screenshots_dir"] = "<private-run-dir>/screenshots"
            browser_res["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                          for p in browser_res.get("screenshots", [])]
            evidence["environment"]["browser"] = browser_res.get("browser")
            evidence["checks"][-1]["results"] = browser_res
            eq_checks = browser_res.get("equality_checks", [])
            evidence["equality_summary"] = {
                "checked_metrics": len(eq_checks),
                "all_equal": all(item.get("equal") for item in eq_checks) and len(eq_checks) == 14,
                "sales_metrics": [i["metric"] for i in eq_checks if i["metric"].startswith("sales.")],
                "purchase_metrics": [i["metric"] for i in eq_checks if i["metric"].startswith("purchase.")],
            }
            if not evidence["equality_summary"]["all_equal"]:
                raise RuntimeError("Chart/drill/export synthetic data equality check incomplete")

            run("worktree-diff-check", ["git", "diff", "--check"])
            env["GIT_INDEX_FILE"] = str(private / "batch-5-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_FIVE_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
            del env["GIT_INDEX_FILE"]
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 5 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 5 passed. {len(browser_res['cases'])} browser checks and {len(eq_checks)} chart/drill/export equality checks verified.")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_SIX_FILES = [
    "phase0/expansion/metrics.registry.json",
    "phase0/expansion/metrics.fixtures.json",
    "apps/erpnext_zh/erpnext_zh/workbench.py",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.css",
    "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/synthetic_home.html",
    "scripts/phase0-pilot-api.py",
    "scripts/test_expansion_dashboard.js",
    "scripts/test_expansion_workbench.py",
    "scripts/validate-expansion-batch6-browser.js",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-6.json",
    "BATCH_STATUS.json",
]


def batch_six():
    started = time.monotonic()
    evidence = {
        "batch": 6,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 6", "exit_code": None},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [
                "phase0/evidence/erp-expansion/batch-1.json",
                "phase0/evidence/erp-expansion/batch-2.json",
                "phase0/evidence/erp-expansion/batch-3.json",
                "phase0/evidence/erp-expansion/batch-4.json",
                "phase0/evidence/erp-expansion/batch-5.json",
            ],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "desk_inventory_view": "/desk/hardware-workbench?panel=inventory_analytics",
            "desk_finance_view": "/desk/hardware-workbench?panel=finance_analytics",
            "synthetic_inventory_view": "/expansion-inventory",
            "synthetic_finance_view": "/expansion-finance",
            "synthetic_launch_inventory": "python3.11 scripts/phase0-pilot-api.py --reports-actor warehouse",
            "synthetic_launch_finance": "python3.11 scripts/phase0-pilot-api.py --reports-actor finance",
            "report_query_api": "POST /api/business/v1/reports/query",
            "panel_ids": ["inventory_analytics", "finance_analytics"],
        },
        "files": BATCH_SIX_FILES,
        "checks": [],
        "differences": [],
        "equality_summary": {},
        "warehouse_isolation_summary": {},
        "finance_source_summary": {},
        "coverage_limits": [
            "On the live isolated ERPNext site, only warehouse.movements is connected to live ERPNext Stock Ledger Entry data; stock_snapshot (on_hand/inbound/committed/low_stock/age) and finance AR/AP/discrepancy panels keep explicit synthetic-only markers in native Desk while verified against native Stock Balance / Accounts Receivable / Accounts Payable / General Ledger reports.",
            "Q6-blocked financial metrics (finance.gross_margin, finance.freight_cost, finance.budget, finance.tax) explicitly return pending_confirmation with Q6_FINANCE_APPROVAL_REQUIRED and null values until client finance sign-off.",
            "Authorized cost fields (valuation_rate, stock_value) are demonstrated via server-side permissioned projection and redaction in synthetic fixtures; formal cost valuation methodology remains under Q6.",
            "Real-time push refresh SLO (p95 <= 5s) and reconnect recovery belong to Batches 7 and 8; Q4 role matrix remains an open external input.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    redactions = []

    def sanitize(text):
        for old, new in redactions:
            text = text.replace(old, new)
        return text

    def run(name, command, *, safe_diagnostic=False, timeout=180):
        step_started = time.monotonic()
        check = {"name": name, "command": sanitize(shlex.join(command)), "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=timeout)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode != 0:
                if safe_diagnostic:
                    check["diagnostic"] = [sanitize(line) for line in output.splitlines()[-10:]]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"{name} could not finish ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 2)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        inputs = [
            *evidence["baseline"]["prerequisites"],
            "docs/EXPANSION_METRICS.md",
            "docs/EXPANSION_REPORTS_API.md",
            "phase0/expansion/metrics.registry.json",
            "phase0/expansion/metrics.fixtures.json",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
        ]
        missing = [name for name in inputs if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        priors = [json.loads((ROOT / name).read_text(encoding="utf-8")) for name in inputs[:5]]
        batch1 = priors[0]
        if sha != BASE_SHA or any(
            record["batch"] != batch or record["gate"]["exit_code"] != 0
            or record["baseline"]["actual_sha"] != sha
            for batch, record in enumerate(priors, start=1)
        ):
            raise RuntimeError("Missing passing Batch 1-5 evidence for the current HEAD")

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/report_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
            "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
            "scripts/validate-expansion-batch6-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file], safe_diagnostic=True)

        node_out = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                     "scripts/test_expansion_dashboard.js"], safe_diagnostic=True)
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node_out)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")

        with tempfile.TemporaryDirectory(prefix="erp-expansion-b6-") as private_dir:
            private = Path(private_dir)
            shots_dir = private / "screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            redactions.append((str(private), "<private-run-dir>"))
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"], safe_diagnostic=True)
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], safe_diagnostic=True)
            py_unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                          safe_diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py_unit)[1])
            contract = json.loads(run("metric-contract", [python, "scripts/validate-expansion-metrics.py"],
                                      safe_diagnostic=True))
            evidence["checks"][-1]["summary"] = {
                key: contract[key] for key in ("metric_count", "fixture_count", "permission_denials")
            }
            syn_out = run("synthetic-report-runtime", [python, "scripts/validate-expansion-reports.py", "synthetic"],
                          safe_diagnostic=True)
            syn_res = json.loads(syn_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "fixture_count": syn_res["fixture_count"],
                "extra_cases": len(syn_res["extra_cases"]),
            }
            evidence["differences"].extend(syn_res["differences"])

            # Reuse Batch 1 isolated Compose project and volumes without rebuilding
            prior = batch1["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-")
                    or priors[4]["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 1-5 evidence does not identify the same isolated Compose project")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"])
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}",
            ]).splitlines())
            if not volumes or volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

            compose = ["docker", "compose", "-p", project]
            for path in (
                "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml",
                "phase0/expansion/compose.batch-4.yaml",
            ):
                compose.extend(["-f", path])
            run("load-workbench-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                           "--force-recreate", "backend", "frontend"], safe_diagnostic=True)
            run("clear-cache", [*compose, "exec", "-T", "backend", "bench", "--site", "frontend", "clear-cache"],
                safe_diagnostic=True)
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            env.update(PHASE0_BASE_URL=f"http://{binding}", PHASE0_CHECK_PORT=address[1])
            evidence["environment"].update(
                compose_project=project, image=prior["image"], site=prior["site"],
                base_url=env["PHASE0_BASE_URL"], reused_volumes=volumes,
            )
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "15",
                                  "--retry-delay", "1", "--retry-connrefused", "--max-time", "5",
                                  f"http://{binding}/api/method/ping"])
            health_out = run("existing-site-health", ["./scripts/phase0-check.sh"])
            evidence["environment"]["apps"] = health_out.splitlines()[:-1]

            wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = wb_out.splitlines()

            w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"],
                         safe_diagnostic=True)
            evidence["checks"][-1]["results"] = w6_out.splitlines()[-20:]

            native_out = run("native-report-runtime", [python, "scripts/validate-expansion-reports.py", "native"],
                             safe_diagnostic=True)
            native_res = json.loads(native_out.splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "cases": native_res["cases"],
                "row_count": native_res["row_count"],
            }
            evidence["differences"].extend(native_res["differences"])

            rep_out = run("native-stock-and-finance-reports", [python, "scripts/phase0-validate-reporting.py"],
                          safe_diagnostic=True)
            rep_ev = json.loads(next(
                line.removeprefix("EVIDENCE ") for line in rep_out.splitlines() if line.startswith("EVIDENCE ")
            ))
            evidence["checks"][-1]["results"] = rep_ev

            out_access = run("native-report-access", [python, "scripts/phase0-validate-output.py", "--reports-only"],
                             safe_diagnostic=True)
            outcomes = json.loads(out_access.splitlines()[-1])
            if len(outcomes) != len(REPORTS) or any(row["cross_company"] not in {"DENIED", "EMPTY"}
                                                   for row in outcomes):
                raise RuntimeError("Native report access did not verify all seven reports")
            evidence["checks"][-1]["results"] = outcomes

            browser_out = run("browser-e2e", [
                "node", "scripts/validate-expansion-batch6-browser.js",
                "--native-url", env["PHASE0_BASE_URL"],
                "--python", python,
                "--screenshots-dir", str(shots_dir),
            ], safe_diagnostic=True, timeout=180)
            browser_res = json.loads(browser_out.splitlines()[-1])
            browser_res["screenshots_dir"] = "<private-run-dir>/screenshots"
            browser_res["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                          for p in browser_res.get("screenshots", [])]
            evidence["environment"]["browser"] = browser_res.get("browser")
            evidence["checks"][-1]["results"] = browser_res

            eq_checks = browser_res.get("equality_checks", [])
            evidence["equality_summary"] = {
                "checked_metrics": len(eq_checks),
                "all_equal": all(item.get("equal") for item in eq_checks) and len(eq_checks) == 11,
                "warehouse_metrics": [i["metric"] for i in eq_checks if i["metric"].startswith("warehouse.")],
                "finance_metrics": [i["metric"] for i in eq_checks if i["metric"].startswith("finance.")],
            }
            if not evidence["equality_summary"]["all_equal"]:
                raise RuntimeError("Inventory/Finance chart/drill/export synthetic data equality check incomplete")

            evidence["warehouse_isolation_summary"] = {
                "synthetic": browser_res.get("warehouse_isolation", {}),
                "native_user_permission_cases": [
                    c for c in native_res["cases"]
                    if c in {"native-revoked-summary", "native-revoked-drill", "native-revoked-export",
                             "native-cross-warehouse", "native-filter-before-page", "native-restored-permissions"}
                ],
            }
            evidence["finance_source_summary"] = {
                "browser": browser_res.get("finance_source_checks", {}),
                "native_reports_verified": sorted({row["report"] for row in outcomes}),
                "native_ar_ap_gl_reconciled": bool(rep_ev),
            }

            run("worktree-diff-check", ["git", "diff", "--check"])
            env["GIT_INDEX_FILE"] = str(private / "batch-6-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_SIX_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
            del env["GIT_INDEX_FILE"]
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error)
        print(f"Batch 6 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 6 passed. {len(browser_res['cases'])} browser checks and {len(eq_checks)} chart/drill/export equality checks verified.")
        return 0
    finally:
        if evidence["gate"]["exit_code"] is None:
            evidence["gate"]["exit_code"] = 1
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 2)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_SEVEN_FILES = [
    "apps/hardware_erp/hardware_erp/business_api.py",
    "apps/hardware_erp/hardware_erp/hooks.py",
    "apps/hardware_erp/hardware_erp/expansion_reports_native.py",
    "apps/hardware_erp/hardware_erp/expansion_realtime.py",
    "apps/hardware_erp/hardware_erp/expansion_realtime_native.py",
    "apps/hardware_erp/hardware_erp/expansion_realtime_synthetic.py",
    "docs/EXPANSION_REALTIME_API.md",
    "phase0/runtime/frappe.conf.template",
    "phase0/expansion/compose.batch-7.yaml",
    "phase0/expansion/realtime.fixtures.json",
    "scripts/phase0-pilot-api.py",
    "scripts/expansion-realtime-native-probe.py",
    "scripts/validate-expansion-realtime.py",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-7.json",
    "BATCH_STATUS.json",
]


def batch_seven():
    started = time.monotonic()
    evidence = {
        "batch": 7, "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 7", "exit_code": 1},
        "baseline": {"expected_sha": BASE_SHA,
                     "prerequisites": [f"phase0/evidence/erp-expansion/batch-{i}.json" for i in range(1, 7)]},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version()},
        "entrypoints": {
            "subscription": "POST /api/business/v1/realtime/subscriptions",
            "snapshot": "POST /api/business/v1/reports/query",
            "synthetic_launch": "python3.11 scripts/phase0-pilot-api.py --reports-actor sales --realtime-db /tmp/erp-b7-sales.sqlite3",
            "contract": "docs/EXPANSION_REALTIME_API.md",
            "synthetic_fixtures": "phase0/expansion/realtime.fixtures.json",
        },
        "files": BATCH_SEVEN_FILES, "checks": [], "differences": [],
        "coverage_limits": [
            "Latency is measured in the synthetic headless HTTP consumer; browser paint and Batch 8 UI are pending.",
            "Native source is Stock Ledger Entry on the isolated P0 site; order latency is synthetic.",
            "The native Socket.IO namespace is exercised independently; scoped notifications use bounded HTTP long polling.",
            "30/60-second timing uses a simulated clock, with actual outage and recovery HTTP requests.",
            "Native transfer is reverted using cancellation and leaves the native cancellation audit trail.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    private = None

    def run(name, command, *, timeout=120, diagnostic=False):
        command_text = shlex.join(command)
        if private:
            command_text = command_text.replace(str(private), "<private-run-dir>")
        check = {"name": name, "command": command_text, "exit_code": None}
        evidence["checks"].append(check)
        step_started = time.monotonic()
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=timeout)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode:
                if diagnostic:
                    check["diagnostic"] = output.splitlines()[-5:]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 3)

    def results(name, command, **kwargs):
        result = json.loads(run(name, command, **kwargs).splitlines()[-1])
        evidence["checks"][-1]["results"] = result
        return result

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        prereqs = evidence["baseline"]["prerequisites"]
        needed = [*prereqs, *BATCH_SEVEN_FILES[:-2], "docs/EXPANSION_REPORTS_API.md",
                  "scripts/phase0-validate-realtime.py", "phase0/expansion/metrics.fixtures.json"]
        absent = [name for name in needed if not (ROOT / name).is_file()]
        if absent:
            raise RuntimeError(f"Missing required inputs: {', '.join(absent)}")
        previous = [json.loads((ROOT / name).read_text(encoding="utf-8")) for name in prereqs]
        if sha != BASE_SHA or any(item["batch"] != index or item["gate"]["exit_code"] != 0
                                  or item["baseline"]["actual_sha"] != sha
                                  for index, item in enumerate(previous, 1)):
            raise RuntimeError("Missing passing Batch 1–6 evidence for the current HEAD")

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")
        with tempfile.TemporaryDirectory(prefix="erp-expansion-b7-") as folder:
            private = Path(folder)
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"])
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], diagnostic=True)
            py_unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                          diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py_unit)[1])
            evidence["environment"]["node"] = run("node-version", ["node", "--version"])
            node_unit = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                         "scripts/test_expansion_dashboard.js"], diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node_unit)[1])
            results("metric-contract", [python, "scripts/validate-expansion-metrics.py"])
            synthetic_reports = json.loads(run(
                "synthetic-report-regression", [python, "scripts/validate-expansion-reports.py", "synthetic"],
                diagnostic=True).splitlines()[-1])
            evidence["checks"][-1]["results"] = {
                "fixture_count": synthetic_reports["fixture_count"],
                "extra_cases": synthetic_reports["extra_cases"],
            }
            synthetic = results("synthetic-realtime-e2e",
                                [python, "scripts/validate-expansion-realtime.py", "synthetic"], diagnostic=True)
            evidence["latency"] = synthetic["latency"]
            evidence["fallback"] = synthetic["fallback"]
            if (evidence["latency"]["sample_count"] < 30 or evidence["latency"]["error_count"]
                    or evidence["latency"]["p95_ms"] > evidence["latency"]["target_p95_ms"]):
                raise RuntimeError("Synthetic latency evidence did not meet the Batch 7 target")
            for result in (synthetic_reports, synthetic):
                evidence["differences"].extend(result["differences"])

            prior = previous[0]["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-")
                    or previous[5]["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 6 and Batch 1 evidence disagree about the isolated site")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"], diagnostic=True)
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}"]).splitlines())
            if volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")
            compose = ["docker", "compose", "-p", project]
            for path in ("phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                         "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml",
                         "phase0/expansion/compose.batch-4.yaml", "phase0/expansion/compose.batch-7.yaml"):
                compose.extend(["-f", path])
            run("load-frontend-overlay", [*compose, "up", "-d", "--no-deps", "--no-build", "frontend"],
                diagnostic=True)
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            base_url = f"http://{binding}"
            env.update(PHASE0_BASE_URL=base_url, PHASE0_CHECK_PORT=address[1], ERP_EXPANSION_REALTIME_ORIGIN=base_url)
            evidence["environment"].update(compose_project=project, image=prior["image"], site=prior["site"],
                                           base_url=base_url, reused_volumes=volumes)
            run("load-realtime-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                          "--force-recreate", "backend", "queue-long", "queue-short"], diagnostic=True)
            run("clear-cache", [*compose, "exec", "-T", "backend", "bench", "--site",
                                prior["site"], "clear-cache"], diagnostic=True)
            run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"],
                diagnostic=True)
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "12",
                                 "--retry-delay", "1", "--retry-all-errors", "--max-time", "5",
                                 f"{base_url}/api/method/ping"])
            evidence["environment"]["apps"] = run("existing-site-health", ["./scripts/phase0-check.sh"]).splitlines()[:-1]
            results("native-socketio-auth-and-origin", [python, "scripts/phase0-validate-realtime.py"], diagnostic=True)
            env["ERP_EXPANSION_BATCH7_CONTAINER"] = run("native-backend-container", [
                *compose, "ps", "--format", "{{.Name}}", "backend"])
            evidence["environment"]["backend_container"] = env["ERP_EXPANSION_BATCH7_CONTAINER"]
            native = results("native-realtime-e2e", [python, "scripts/validate-expansion-realtime.py", "native"],
                             diagnostic=True)
            evidence["differences"].extend(native["differences"])
            report_results = results("native-report-regression", [python, "scripts/validate-expansion-reports.py", "native"],
                                     diagnostic=True)
            evidence["differences"].extend(report_results["differences"])
            evidence["checks"][-1]["results"] = {"cases": report_results["cases"],
                                                  "row_count": report_results["row_count"]}
            w6 = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"], diagnostic=True)
            evidence["checks"][-1]["results"] = w6.splitlines()
            run("worktree-diff-check", ["git", "diff", "--check"], diagnostic=True)
            env["GIT_INDEX_FILE"] = str(private / "batch-7-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_SEVEN_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"], diagnostic=True)
            evidence["scoped_diff_stat"] = run(
                "inspect-source-diff-stat", ["git", "diff", "--cached", "--stat"]).splitlines()
    except (RuntimeError, ValueError, OSError, KeyError, IndexError, TypeError) as error:
        evidence["error"] = str(error)
        print(f"Batch 7 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 7 passed. {len(synthetic['cases'])} synthetic cases, {len(native['cases'])} native cases, "
              f"p95={evidence['latency']['p95_ms']} ms.")
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_EIGHT_FILES = [
    "apps/hardware_erp/hardware_erp/business_api.py",
    "apps/hardware_erp/hardware_erp/expansion_realtime_actions.py",
    "apps/erpnext_zh/erpnext_zh/hooks.py",
    "apps/erpnext_zh/erpnext_zh/workbench.py",
    "apps/erpnext_zh/erpnext_zh/public/expansion/realtime_client.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.css",
    "apps/erpnext_zh/erpnext_zh/public/expansion/synthetic_home.html",
    "phase0/expansion/compose.batch-8.yaml",
    "scripts/phase0-pilot-api.py",
    "scripts/test_expansion_dashboard.js",
    "scripts/test_expansion_workbench.py",
    "scripts/validate-expansion-batch8-browser.js",
    "scripts/validate-expansion-batch.py",
    "phase0/evidence/erp-expansion/batch-8.json",
    "BATCH_STATUS.json",
]


def batch_eight():
    started = time.monotonic()
    evidence = {
        "batch": 8,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 8", "exit_code": 1},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [f"phase0/evidence/erp-expansion/batch-{i}.json" for i in range(1, 8)],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "desk_realtime_workbench": "/desk/hardware-workbench?panel=realtime_workbench",
            "synthetic_realtime_workbench": "/expansion-realtime",
            "subscription_api": "POST /api/business/v1/realtime/subscriptions",
            "todo_actions_api": "GET|POST /api/business/v1/realtime/actions",
            "snapshot_api": "POST /api/business/v1/reports/query",
            "synthetic_launch": "python3.11 scripts/phase0-pilot-api.py --reports-actor management --realtime-db /tmp/erp-b8-mgmt.sqlite3",
            "panel_id": "realtime_workbench",
            "contract": "docs/EXPANSION_REALTIME_API.md",
        },
        "files": BATCH_EIGHT_FILES,
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "Native live push source on the isolated ERPNext site is Stock Ledger Entry (warehouse.movements); pending approvals read native Workflow Action while orders, low-stock snapshot, and channel sync failures remain explicitly labeled as synthetic sources until respective integrations are enabled.",
            "Browser 30-sample commit-to-DOM-paint latency is measured on synthetic SQLite Outbox commits; native ERPNext Stock Entry Material Transfer push-to-DOM-paint is verified separately with zero-net-movement cancellation cleanup.",
            "The 60-second delay threshold is exercised in the browser using deterministic clock evaluation alongside real HTTP 503 outage and reconnect snapshot recovery requests.",
            "Native approval execution stays inside ERPNext native Workflow forms and approval guards; operational triage actions (acknowledge/assign/retry) never mutate ERPNext accounting or inventory ledgers.",
        ],
    }
    excluded = ("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE")
    env = {key: value for key, value in os.environ.items() if not key.startswith(excluded)}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    private = None

    def run(name, command, *, timeout=180, diagnostic=False):
        command_text = shlex.join(command)
        if private:
            command_text = command_text.replace(str(private), "<private-run-dir>")
        check = {"name": name, "command": command_text, "exit_code": None}
        evidence["checks"].append(check)
        step_started = time.monotonic()
        print(f"Running {name}", flush=True)
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, timeout=timeout)
            check["exit_code"] = result.returncode
            output = result.stdout.strip()
            if result.returncode:
                if diagnostic:
                    check["diagnostic"] = output.splitlines()[-10:]
                raise RuntimeError(f"{name} exited {result.returncode}")
            return output
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - step_started, 3)

    def results(name, command, **kwargs):
        result = json.loads(run(name, command, **kwargs).splitlines()[-1])
        evidence["checks"][-1]["results"] = result
        return result

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        prereqs = evidence["baseline"]["prerequisites"]
        needed = [
            *prereqs,
            *BATCH_EIGHT_FILES[:-2],
            "docs/EXPANSION_REALTIME_API.md",
            "docs/EXPANSION_REPORTS_API.md",
            "phase0/expansion/metrics.registry.json",
            "phase0/expansion/metrics.fixtures.json",
            "phase0/expansion/realtime.fixtures.json",
            "scripts/expansion-realtime-native-probe.py",
        ]
        absent = [name for name in needed if not (ROOT / name).is_file()]
        if absent:
            raise RuntimeError(f"Missing required inputs: {', '.join(absent)}")
        previous = [json.loads((ROOT / name).read_text(encoding="utf-8")) for name in prereqs]
        if sha != BASE_SHA or any(
            item["batch"] != index or item["gate"]["exit_code"] != 0 or item["baseline"]["actual_sha"] != sha
            for index, item in enumerate(previous, 1)
        ):
            raise RuntimeError("Missing passing Batch 1–7 evidence for the current HEAD")

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/i18n.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/report_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/realtime_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/charts.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/panel_registry.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/dashboard.js",
            "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
            "scripts/validate-expansion-batch8-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file], diagnostic=True)

        node_unit = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                      "scripts/test_expansion_dashboard.js"], diagnostic=True)
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node_unit)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in range(11, 15) if (path := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")

        with tempfile.TemporaryDirectory(prefix="erp-expansion-b8-") as folder:
            private = Path(folder)
            shots_dir = private / "screenshots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            python = str(private / "venv/bin/python")
            run("venv", [interpreter, "-m", "venv", str(private / "venv")])
            evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
            run("python-requirements", [python, "-m", "pip", "install", "-r",
                                        "phase0/localization/requirements.txt"], diagnostic=True)
            run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"], diagnostic=True)
            py_unit = run("python-unit", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"],
                          diagnostic=True)
            evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py_unit)[1])

            contract = json.loads(run("metric-contract", [python, "scripts/validate-expansion-metrics.py"],
                                      diagnostic=True))
            evidence["checks"][-1]["summary"] = {
                key: contract[key] for key in ("metric_count", "fixture_count", "permission_denials")
            }
            syn_reports = json.loads(run(
                "synthetic-report-regression", [python, "scripts/validate-expansion-reports.py", "synthetic"],
                diagnostic=True).splitlines()[-1])
            evidence["checks"][-1]["summary"] = {
                "fixture_count": syn_reports["fixture_count"],
                "extra_cases": len(syn_reports["extra_cases"]),
            }
            evidence["differences"].extend(syn_reports["differences"])

            syn_rt = results("synthetic-realtime-regression",
                             [python, "scripts/validate-expansion-realtime.py", "synthetic"], diagnostic=True)
            evidence["differences"].extend(syn_rt["differences"])

            # Reuse Batch 1 isolated Compose project and volumes without rebuilding
            prior = previous[0]["environment"]
            project = prior["compose_project"]
            tag = prior["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
            if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project)
                    or tag != project.replace("_", "-")
                    or previous[6]["environment"]["compose_project"] != project):
                raise RuntimeError("Batch 7 and Batch 1 evidence disagree about the isolated site")
            env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
            evidence["environment"]["docker_engine"] = run(
                "docker-daemon", ["docker", "info", "--format", "{{.ServerVersion}}"], diagnostic=True)
            evidence["environment"]["docker_compose"] = run("compose-version", ["docker", "compose", "version"])
            volumes = sorted(run("existing-site-volumes", [
                "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
                "--format", "{{.Name}}"]).splitlines())
            if volumes != sorted(prior["volumes"]):
                raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

            compose = ["docker", "compose", "-p", project]
            for path in (
                "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                "phase0/expansion/compose.batch-1.yaml", "phase0/expansion/compose.batch-3.yaml",
                "phase0/expansion/compose.batch-4.yaml", "phase0/expansion/compose.batch-7.yaml",
                "phase0/expansion/compose.batch-8.yaml",
            ):
                compose.extend(["-f", path])

            run("load-frontend-overlay", [*compose, "up", "-d", "--no-deps", "--no-build", "frontend"],
                diagnostic=True)
            binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
            address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
            if not address or address[1] == "8080":
                raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
            base_url = f"http://{binding}"
            env.update(PHASE0_BASE_URL=base_url, PHASE0_CHECK_PORT=address[1], ERP_EXPANSION_REALTIME_ORIGIN=base_url)
            evidence["environment"].update(
                compose_project=project, image=prior["image"], site=prior["site"],
                base_url=base_url, reused_volumes=volumes,
            )
            run("load-realtime-workbench-overlay", [
                *compose, "up", "-d", "--no-deps", "--no-build", "--force-recreate",
                "backend", "queue-long", "queue-short",
            ], diagnostic=True)
            run("clear-cache", [*compose, "exec", "-T", "backend", "bench", "--site",
                                prior["site"], "clear-cache"], diagnostic=True)
            run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"],
                diagnostic=True)
            run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "15",
                                  "--retry-delay", "1", "--retry-all-errors", "--max-time", "5",
                                  f"{base_url}/api/method/ping"])
            run("ensure-desk-setup-complete", [
                python, "-c",
                "import os, sys; sys.path.insert(0, 'scripts'); from phase0_api import ERPNextAPI; "
                "api = ERPNextAPI(os.environ['PHASE0_BASE_URL']); api.login('Administrator', 'admin'); "
                "api.update('System Settings', 'System Settings', {'setup_complete': 1}); "
                "ia = api.get_doc('Installed Applications', 'Installed Applications'); "
                "rows = [dict(r, is_setup_complete=1) for r in ia.get('installed_applications', [])]; "
                "api.update('Installed Applications', 'Installed Applications', {'installed_applications': rows})",
            ], diagnostic=True)
            evidence["environment"]["apps"] = run("existing-site-health", ["./scripts/phase0-check.sh"]).splitlines()[:-1]

            results("native-socketio-auth-and-origin", [python, "scripts/phase0-validate-realtime.py"], diagnostic=True)
            wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"],
                         diagnostic=True)
            evidence["checks"][-1]["results"] = wb_out.splitlines()
            w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"], diagnostic=True)
            evidence["checks"][-1]["results"] = w6_out.splitlines()

            env["ERP_EXPANSION_BATCH7_CONTAINER"] = run("native-backend-container", [
                *compose, "ps", "--format", "{{.Name}}", "backend"])
            evidence["environment"]["backend_container"] = env["ERP_EXPANSION_BATCH7_CONTAINER"]

            native_reports = results("native-report-regression",
                                     [python, "scripts/validate-expansion-reports.py", "native"], diagnostic=True)
            evidence["differences"].extend(native_reports["differences"])
            evidence["checks"][-1]["results"] = {"cases": native_reports["cases"], "row_count": native_reports["row_count"]}

            native_rt = results("native-realtime-regression",
                                [python, "scripts/validate-expansion-realtime.py", "native"], diagnostic=True)
            evidence["differences"].extend(native_rt["differences"])

            browser_out = run("browser-e2e", [
                "node", "scripts/validate-expansion-batch8-browser.js",
                "--native-url", base_url,
                "--python", python,
                "--backend-container", env["ERP_EXPANSION_BATCH7_CONTAINER"],
                "--screenshots-dir", str(shots_dir),
            ], diagnostic=True, timeout=240)
            browser_res = json.loads(browser_out.splitlines()[-1])
            browser_res["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                          for p in browser_res.get("screenshots", [])]
            evidence["environment"]["browser"] = browser_res.get("browser")
            evidence["checks"][-1]["results"] = browser_res
            evidence["latency"] = browser_res.get("latency")
            evidence["disconnect_recovery"] = browser_res.get("disconnect_recovery")
            evidence["revocation_reclamation"] = browser_res.get("revocation_reclamation")
            evidence["action_permissions"] = browser_res.get("action_permissions")
            evidence["native_realtime_browser"] = browser_res.get("native_realtime_browser")

            lat = evidence["latency"] or {}
            if (lat.get("sample_count", 0) < 30 or lat.get("error_count", 1) != 0
                    or lat.get("p95_ms", 999999) > lat.get("target_p95_ms", 5000)):
                raise RuntimeError("Browser commit-to-paint latency did not meet Batch 8 target")

            run("worktree-diff-check", ["git", "diff", "--check"], diagnostic=True)
            env["GIT_INDEX_FILE"] = str(private / "batch-8-index")
            run("temporary-source-index", ["git", "read-tree", "HEAD"])
            run("temporary-index-scope", ["git", "add", "--", *BATCH_EIGHT_FILES[:-2]])
            run("source-whitespace-check", ["git", "diff", "--cached", "--check"], diagnostic=True)
            evidence["scoped_diff_stat"] = run(
                "inspect-source-diff-stat", ["git", "diff", "--cached", "--stat"]).splitlines()
            del env["GIT_INDEX_FILE"]
    except (RuntimeError, ValueError, OSError, KeyError, IndexError, TypeError) as error:
        evidence["error"] = str(error)
        print(f"Batch 8 failed. {error}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(
            f"Batch 8 passed. {len(browser_res['cases'])} browser E2E cases, "
            f"browser latency n={evidence['latency']['sample_count']} p95={evidence['latency']['p95_ms']} ms, "
            f"errors={evidence['latency']['error_count']}."
        )
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


COMMERCE_APP = "apps/hardware_erp/hardware_erp/commerce"
BATCH_NINE_SOURCE = [
    f"{COMMERCE_APP}/__init__.py",
    f"{COMMERCE_APP}/model.py",
    f"{COMMERCE_APP}/store.py",
    f"{COMMERCE_APP}/native.py",
    f"{COMMERCE_APP}/migrations/001.ddl",
    "apps/hardware_erp/hardware_erp/business_api.py",
    "docs/COMMERCE_API.md",
    "phase0/expansion/compose.batch-9.yaml",
    "phase0/expansion/commerce.fixtures.json",
    "scripts/test_expansion_commerce.py",
    "scripts/validate-expansion-commerce.py",
    "scripts/validate-expansion-batch.py",
]


BATCH_TEN_SOURCE = [
    f"{COMMERCE_APP}/catalog.py",
    f"{COMMERCE_APP}/catalog_native.py",
    f"{COMMERCE_APP}/native.py",
    f"{COMMERCE_APP}/store.py",
    f"{COMMERCE_APP}/migrations/002.ddl",
    "docs/COMMERCE_API.md",
    "phase0/expansion/commerce.fixtures.json",
    "scripts/test_expansion_commerce.py",
    "scripts/test_expansion_catalog.py",
    "scripts/validate-expansion-catalog.py",
    "scripts/validate-expansion-batch.py",
]

BATCH_ELEVEN_SOURCE = [
    f"{COMMERCE_APP}/intake.py",
    f"{COMMERCE_APP}/intake_native.py",
    f"{COMMERCE_APP}/migrations/003.ddl",
    f"{COMMERCE_APP}/store.py",
    f"{COMMERCE_APP}/native.py",
    "docs/COMMERCE_API.md",
    "phase0/expansion/commerce.fixtures.json",
    "phase0/expansion/commerce.intake.fixtures.json",
    "phase0/expansion/compose.batch-9.yaml",
    "scripts/test_expansion_catalog.py",
    "scripts/test_expansion_commerce.py",
    "scripts/test_expansion_intake.py",
    "scripts/validate-expansion-commerce.py",
    "scripts/validate-expansion-intake.py",
    "scripts/validate-expansion-batch.py",
]


BATCH_TWELVE_SOURCE = [
    f"{COMMERCE_APP}/sales_draft_native.py",
    f"{COMMERCE_APP}/migrations/004.ddl",
    f"{COMMERCE_APP}/store.py",
    f"{COMMERCE_APP}/native.py",
    "docs/COMMERCE_API.md",
    "scripts/test_expansion_commerce.py",
    "scripts/test_expansion_catalog.py",
    "scripts/expansion-sales-draft-native-probe.py",
    "scripts/validate-expansion-sales-draft.py",
    "scripts/validate-expansion-batch.py",
]


BATCH_THIRTEEN_SOURCE = [
    f"{COMMERCE_APP}/fulfillment.py",
    f"{COMMERCE_APP}/fulfillment_native.py",
    f"{COMMERCE_APP}/migrations/005.ddl",
    f"{COMMERCE_APP}/native.py",
    f"{COMMERCE_APP}/sales_draft_native.py",
    f"{COMMERCE_APP}/store.py",
    "docs/COMMERCE_API.md",
    "phase0/expansion/commerce.fulfillment.fixtures.json",
    "scripts/test_expansion_commerce.py",
    "scripts/test_expansion_catalog.py",
    "scripts/test_expansion_fulfillment.py",
    "scripts/expansion-fulfillment-native-probe.py",
    "scripts/validate-expansion-fulfillment.py",
    "scripts/validate-expansion-batch.py",
]


def batch_nine():
    return commerce_batch(9)


def batch_ten():
    return commerce_batch(10)


def batch_eleven():
    return commerce_batch(11)


def batch_twelve():
    return commerce_batch(12)


def batch_thirteen():
    return commerce_batch(13)


def commerce_batch(batch):
    catalog, intake, bridge, fulfillment = batch >= 10, batch >= 11, batch >= 12, batch >= 13
    source = {9: BATCH_NINE_SOURCE, 10: BATCH_TEN_SOURCE, 11: BATCH_ELEVEN_SOURCE,
              12: BATCH_TWELVE_SOURCE, 13: BATCH_THIRTEEN_SOURCE}[batch]
    start = time.monotonic()
    private = Path(tempfile.mkdtemp(prefix=f"erp-expansion-b{batch}-"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    evidence = {
        "batch": batch,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": f"python3 scripts/validate-expansion-batch.py --batch {batch}", "exit_code": 1},
        "baseline": {"expected_sha": BASE_SHA, "prerequisites": [
            "phase0/evidence/erp-expansion/batch-1.json", "phase0/evidence/erp-expansion/batch-8.json",
            "IMPLEMENTATION_PLAN.md", "docs/DECISIONS.md", "docs/BUSINESS_API_W6.md",
        ]},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version()},
        "entrypoints": {
            "contract": "docs/COMMERCE_API.md",
            "api": ["GET /api/business/v1/commerce/channels",
                    "GET /api/business/v1/commerce/orders",
                    "GET /api/business/v1/commerce/orders/{id}",
                    "POST /api/business/v1/commerce/orders/{id}/review"],
            "store": "sites/frontend/private/commerce/commerce-v1.sqlite3",
            "migration": f"{COMMERCE_APP}/migrations/001.ddl",
            "fixture": "phase0/expansion/commerce.fixtures.json",
        },
        "files": [*source, f"phase0/evidence/erp-expansion/batch-{batch}.json", "BATCH_STATUS.json"],
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "Batch 9 validates synthetic actors and channels on the existing disposable site.",
            "Pricing/publication, availability, receiving orders, native draft bridge, fulfillment projections "
            "and outbox publication remain later batches.",
            "Existing realtime browser checks cover desktop/mobile; commerce has only HTTP endpoints.",
        ],
    }

    if catalog:
        evidence["baseline"]["prerequisites"].extend([
            "phase0/evidence/erp-expansion/batch-9.json", "docs/COMMERCE_API.md",
            "apps/hardware_erp/hardware_erp/pricing_advisory.py",
        ])
        root = "/api/business/v1/commerce/channels/{channel_id}"
        evidence["entrypoints"].update(
            api=[f"GET {root}/catalog", f"GET {root}/catalog/{{sku}}",
                 f"GET {root}/mappings", f"POST {root}/mappings/{{sku}}", f"POST {root}/publication"],
            migration=f"{COMMERCE_APP}/migrations/002.ddl",
            native_stock="ERPNext Bin",
        )
        evidence["coverage_limits"] = [
            "Catalog tested via HTTP on the isolated synthetic site. Existing realtime UI retested at both viewports.",
            "Expired and timed-out observations use fixed-clock tests. Native acceptance reads current Bin records.",
            "Sellability is an observation with a 60-second validity window. Inventory reservation and order receipt are later batches.",
        ]

    if intake:
        evidence["baseline"]["prerequisites"].extend([
            "phase0/evidence/erp-expansion/batch-10.json", *BATCH_TEN_SOURCE[:2],
        ])
        evidence["entrypoints"]["api"].extend([f"GET {root}/order-session", f"POST {root}/orders"])
        evidence["entrypoints"].update(migration=f"{COMMERCE_APP}/migrations/003.ddl",
                                       order_fixture="phase0/expansion/commerce.intake.fixtures.json")
        evidence["coverage_limits"] = [
            "Main and mock channel intake use synthetic identities, items and addresses on the existing isolated site.",
            "Stale inventory and concurrent receipt retries are tested with a fixed clock/local commerce store. HTTP reads current Bin.",
            "The receipt holds observations for manual review. Reservation, ERP drafts, fulfillment and live channels are later work.",
        ]
        env["ERP_EXPANSION_MOCK_ORDER_SECRET"] = secrets.token_hex(32)

    if bridge:
        evidence["baseline"]["prerequisites"].extend([
            "phase0/evidence/erp-expansion/batch-11.json", *BATCH_ELEVEN_SOURCE[:2],
            "phase0/expansion/commerce.intake.fixtures.json", "scripts/phase0-validate-w6-adapter.py",
        ])
        evidence["entrypoints"]["api"].extend([
            "POST /api/business/v1/commerce/orders/{id}/review",
            "POST /api/business/v1/commerce/orders/{id}/sales-draft",
            "GET /api/resource/Sales%20Order/{sales_order_id}",
        ])
        evidence["entrypoints"].update(migration=f"{COMMERCE_APP}/migrations/004.ddl",
                                       native_probe="scripts/expansion-sales-draft-native-probe.py")
        evidence["coverage_limits"] = [
            "Native drafts use synthetic orders and the existing isolated site. No approval submission or posting.",
            "Response loss is injected after native commit and before channel linkage, through a local bench probe.",
            "The original delivery address is retained in the channel receipt. Native fulfillment and tax handling "
            "beyond this site's exact-amount draft fixture remain outside this bridge.",
        ]

    if fulfillment:
        evidence["baseline"]["prerequisites"].append("phase0/evidence/erp-expansion/batch-12.json")
        order_root = "/api/business/v1/commerce/orders/{id}"
        evidence["entrypoints"]["api"].extend([
            f"GET {order_root}/fulfillment", f"POST {order_root}/fulfillment", f"POST {order_root}/aftersales",
            "GET /api/business/v1/commerce/reconciliation",
        ])
        evidence["entrypoints"].update(
            migration=f"{COMMERCE_APP}/migrations/005.ddl",
            fulfillment_fixture="phase0/expansion/commerce.fulfillment.fixtures.json",
            fulfillment_probe="scripts/expansion-fulfillment-native-probe.py",
            native_read=["Sales Order", "Delivery Note", "Delivery Note (return)"],
        )
        evidence["coverage_limits"] = [
            "Native submissions and cancellations belong to the ERPNext synthetic test fixture. Commerce endpoints only read native documents.",
            "Impossible over-shipment and over-return source states are modeled in a focused fixture because native ERPNext guards can reject them.",
            "Settlement and logistics evidence uses local mock observations only. No real integrations or commerce UI are exercised.",
        ]

    def run(name, command, timeout=180):
        check = {"name": name, "command": shlex.join(command).replace(str(private), "<private-run-dir>"),
                 "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        before = time.monotonic()
        log = private / f"{name}.log"
        try:
            with log.open("w", encoding="utf-8") as output:
                proc = subprocess.run(command, cwd=ROOT, env=env, stdout=output,
                                      stderr=subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = proc.returncode
            if proc.returncode:
                raise RuntimeError(f"{name} exited {proc.returncode}; private log {name}.log")
            return log.read_text(encoding="utf-8", errors="replace").strip()
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - before, 3)

    def results(name, command, *, diff=False, timeout=180):
        result = json.loads(run(name, command, timeout).splitlines()[-1])
        check_result = dict(result)
        if "screenshots" in check_result:
            check_result["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                           for p in check_result["screenshots"]]
        evidence["checks"][-1]["results"] = check_result
        if diff:
            evidence["differences"].extend(result["differences"])
        return result

    try:
        evidence["baseline"]["actual_sha"] = sha = run("git-head", ["git", "rev-parse", "HEAD"])
        prerequisites = evidence["baseline"]["prerequisites"]
        missing = [name for name in [*prerequisites, *source] if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        decisions = (ROOT / "docs/DECISIONS.md").read_text(encoding="utf-8")
        if not all(f"## {decision} " in decisions for decision in ("DEC-018", "DEC-022")):
            raise RuntimeError("Missing DEC-018 or DEC-022")
        prior, previous = [json.loads((ROOT / f).read_text(encoding="utf-8")) for f in prerequisites[:2]]
        if sha != BASE_SHA or any(
            item["gate"]["exit_code"] != 0 or item["baseline"]["actual_sha"] != sha or item["batch"] != batch
            for batch, item in ((1, prior), (8, previous))
        ):
            raise RuntimeError("Missing passing Batch 1 or Batch 8 evidence for the current HEAD")

        if catalog:
            ninth = json.loads((EVIDENCE_DIR / "batch-9.json").read_text(encoding="utf-8"))
            if (ninth["batch"] != 9 or ninth["gate"]["exit_code"] != 0
                    or ninth["baseline"]["actual_sha"] != sha
                    or ninth["environment"]["compose_project"] != prior["environment"]["compose_project"]):
                raise RuntimeError("Missing passing Batch 9 evidence for the current HEAD and isolated site")
        if intake:
            tenth = json.loads((EVIDENCE_DIR / "batch-10.json").read_text(encoding="utf-8"))
            if (tenth["batch"] != 10 or tenth["gate"]["exit_code"] != 0
                    or tenth["baseline"]["actual_sha"] != sha
                    or tenth["environment"]["compose_project"] != prior["environment"]["compose_project"]):
                raise RuntimeError("Missing passing Batch 10 evidence for the current HEAD and isolated site")
        if bridge:
            eleventh = json.loads((EVIDENCE_DIR / "batch-11.json").read_text(encoding="utf-8"))
            if (eleventh["batch"] != 11 or eleventh["gate"]["exit_code"] != 0
                    or eleventh["baseline"]["actual_sha"] != sha
                    or eleventh["environment"]["compose_project"] != prior["environment"]["compose_project"]):
                raise RuntimeError("Missing passing Batch 11 evidence for the current HEAD and isolated site")

        if fulfillment:
            twelfth = json.loads((EVIDENCE_DIR / "batch-12.json").read_text(encoding="utf-8"))
            if (twelfth["batch"] != 12 or twelfth["gate"]["exit_code"] != 0
                    or twelfth["baseline"]["actual_sha"] != sha
                    or twelfth["environment"]["compose_project"] != prior["environment"]["compose_project"]
                    or twelfth["environment"]["site"] != prior["environment"]["site"]):
                raise RuntimeError("Missing passing Batch 12 evidence for the current HEAD and isolated site")

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (exe for minor in range(11, 15) if (exe := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required by the existing regression scripts")
        python = str(private / "venv/bin/python")
        run("venv", [interpreter, "-m", "venv", str(private / "venv")])
        evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
        evidence["environment"]["sqlite"] = run("sqlite-version", [python, "-c",
                                                                  "import sqlite3; print(sqlite3.sqlite_version)"])
        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        run("python-requirements", [python, "-m", "pip", "install", "-r", "phase0/localization/requirements.txt"])
        run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"])
        unit_checks = [("commerce-unit", "test_expansion_commerce.py")]
        if catalog:
            unit_checks.append(("catalog-unit", "test_expansion_catalog.py"))
        if intake:
            unit_checks.append(("intake-unit", "test_expansion_intake.py"))
        if fulfillment:
            unit_checks.append(("fulfillment-unit", "test_expansion_fulfillment.py"))
        for name, pattern in [*unit_checks, ("python-unit", "test_*.py")]:
            output = run(name, [python, "-m", "unittest", "discover", "-s", "scripts", "-p", pattern, "-v"])
            check = evidence["checks"][-1]
            check["case_count"] = int(re.search(r"Ran (\d+) tests?", output)[1])
            if name != "python-unit":
                check["cases"] = re.findall(r"^(test_\w+) .* \.\.\. ok$", output, flags=re.M)
            if name == "fulfillment-unit":
                marker = re.search(r"^FULFILLMENT_SOURCE_DIFFERENCES (.+)$", output, flags=re.M)
                if marker is None:
                    raise RuntimeError("Missing checked source discrepancy data")
                check["observed_differences"] = json.loads(marker[1])
                evidence["differences"].extend({"fixture": "synthetic native overage", **item}
                                               for item in check["observed_differences"])
        node = run("node-unit", ["node", "--test", "scripts/test_phase0_form_display.js",
                                 "scripts/test_expansion_dashboard.js"])
        evidence["checks"][-1]["case_count"] = int(re.search(r"# tests (\d+)", node)[1])
        results("metric-contract", [python, "scripts/validate-expansion-metrics.py"])
        results("synthetic-realtime-regression", [python, "scripts/validate-expansion-realtime.py", "synthetic"],
                diff=True)

        setup = prior["environment"]
        project, site = setup["compose_project"], setup["site"]
        tag = setup["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
        if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project) or tag != project.replace("_", "-")
                or site != "frontend" or site != previous["environment"]["site"]
                or project != previous["environment"]["compose_project"]):
            raise RuntimeError("Prior evidence disagrees about the isolated site")
        env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
        evidence["environment"]["docker_engine"] = run("docker-engine", ["docker", "info", "--format",
                                                                          "{{.ServerVersion}}"])
        evidence["environment"]["docker_compose"] = run("docker-compose", ["docker", "compose", "version"])
        volumes = sorted(run("existing-site-volumes", ["docker", "volume", "ls", "--filter",
                             f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]).splitlines())
        if volumes != sorted(setup["volumes"]):
            raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")
        compose = ["docker", "compose", "-p", project]
        for path in (
            "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
            *(f"phase0/expansion/compose.batch-{batch}.yaml" for batch in (1, 3, 4, 7, 8, 9)),
        ):
            compose.extend(["-f", path])
        run("ensure-frontend-running", [*compose, "up", "-d", "--no-deps", "--no-build", "frontend"])
        binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
        address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not address or address[1] == "8080":
            raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
        base_url = f"http://{binding}"
        env.update(PHASE0_BASE_URL=base_url, PHASE0_CHECK_PORT=address[1],
                   ERP_EXPANSION_REALTIME_ORIGIN=base_url, ERP_EXPANSION_COMMERCE_ORIGIN=base_url)
        evidence["environment"].update(compose_project=project, image=setup["image"], site=site,
                                       base_url=base_url, reused_volumes=volumes)
        run("load-commerce-overlay", [*compose, "up", "-d", "--no-deps", "--no-build",
                                      "backend", "queue-long", "queue-short"])
        if catalog:
            run("reload-catalog-code", [*compose, "restart", "backend"])
        bench = [*compose, "exec", "-T", "backend", "bench", "--site", site]
        run("clear-cache", [*bench, "clear-cache"])
        run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        run("wait-for-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "15",
                              "--retry-delay", "1", "--retry-all-errors", "--max-time", "5",
                              f"{base_url}/api/method/ping"])
        evidence["environment"]["apps"] = run("existing-site-health", ["./scripts/phase0-check.sh"]).splitlines()[:-1]
        for attempt in (1, 2):
            migrated = results(f"commerce-migration-{attempt}", [*bench, "execute", "hardware_erp.commerce.native.migrate"])
            if migrated["schema_version"] != 5 or (attempt == 2 and migrated["applied"] != []):
                raise RuntimeError("Unexpected commerce migration result")
            seeded = results(f"commerce-seed-{attempt}", [*bench, "execute", "hardware_erp.commerce.native.seed_synthetic"])
            if attempt == 2 and any(seeded.values()):
                raise RuntimeError("Repeated commerce seed inserted duplicate items")
        results("commerce-native-http", [python, "scripts/validate-expansion-commerce.py"], diff=True)
        if catalog:
            results("catalog-native-http", [python, "scripts/validate-expansion-catalog.py"], diff=True)
            pricing = run("native-1a-regression", [python, "scripts/phase0-validate-pricing-advisory.py"])
            evidence["checks"][-1]["cases"] = pricing.splitlines()
        if intake:
            results("intake-native-http", [python, "scripts/validate-expansion-intake.py"], diff=True)
        backend = run("native-backend-container", [*compose, "ps", "--format", "{{.Name}}", "backend"])
        env["ERP_EXPANSION_BATCH7_CONTAINER"] = backend
        evidence["environment"]["backend_container"] = backend
        w6 = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"])
        evidence["checks"][-1]["cases"] = w6.splitlines()
        if bridge:
            results("sales-draft-native-http", [python, "scripts/validate-expansion-sales-draft.py"], diff=True)
        if fulfillment:
            results("fulfillment-native-http", [python, "scripts/validate-expansion-fulfillment.py"], diff=True, timeout=240)
        results("native-socketio-auth-and-origin", [python, "scripts/phase0-validate-realtime.py"])
        results("native-report-regression", [python, "scripts/validate-expansion-reports.py", "native"], diff=True)
        results("native-realtime-regression", [python, "scripts/validate-expansion-realtime.py", "native"], diff=True)
        screenshots = private / "screenshots"
        screenshots.mkdir()
        browser = results("realtime-workbench-browser-regression", [
            "node", "scripts/validate-expansion-batch8-browser.js", "--native-url", base_url,
            "--python", python, "--backend-container", backend, "--screenshots-dir", str(screenshots),
        ], timeout=240)
        latency = browser["latency"]
        if latency["sample_count"] < 30 or latency["error_count"] or latency["p95_ms"] > latency["target_p95_ms"]:
            raise RuntimeError("Realtime workbench browser regression exceeded the latency target")
        run("worktree-diff-check", ["git", "diff", "--check"])
        env["GIT_INDEX_FILE"] = str(private / "index")
        run("temporary-source-index", ["git", "read-tree", "HEAD"])
        run("temporary-index-scope", ["git", "add", "--", *source])
        run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
        evidence["scoped_diff_stat_from_head"] = run(
            "inspect-source-diff", ["git", "diff", "--cached", "--stat"]).splitlines()
    except (RuntimeError, ValueError, OSError, KeyError, IndexError, TypeError) as error:
        evidence["error"] = str(error)
        print(f"Batch {batch} failed. {error}. Private diagnostics: {private}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch {batch} passed at {base_url}. Private diagnostics: {private}")
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - start, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_FOURTEEN_SOURCE = [
    f"{COMMERCE_APP}/ops.py",
    f"{COMMERCE_APP}/ops_native.py",
    f"{COMMERCE_APP}/store.py",
    f"{COMMERCE_APP}/native.py",
    "apps/erpnext_zh/erpnext_zh/hooks.py",
    "apps/erpnext_zh/erpnext_zh/workbench.py",
    "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_client.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_admin.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/commerce.css",
    "docs/COMMERCE_API.md",
    "scripts/test_expansion_commerce_ops.py",
    "scripts/test_expansion_commerce_ui.js",
    "scripts/test_expansion_workbench.py",
    "scripts/validate-expansion-batch14-browser.js",
    "scripts/validate-expansion-batch.py",
]


def batch_fourteen():
    start = time.monotonic()
    private = Path(tempfile.mkdtemp(prefix="erp-expansion-b14-"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    env["ERP_EXPANSION_MOCK_ORDER_SECRET"] = secrets.token_hex(32)
    evidence = {
        "batch": 14,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 14", "exit_code": 1},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [
                "phase0/evidence/erp-expansion/batch-1.json",
                "phase0/evidence/erp-expansion/batch-8.json",
                "phase0/evidence/erp-expansion/batch-13.json",
                "IMPLEMENTATION_PLAN.md",
                "docs/DECISIONS.md",
                "docs/COMMERCE_API.md",
            ],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "desk_nav_entry": "电商管理 (/desk/hardware-workbench?view=commerce)",
            "desk_url": "/desk/hardware-workbench?view=commerce",
            "contract": "docs/COMMERCE_API.md",
            "api": [
                "GET /api/business/v1/commerce/context",
                "GET /api/business/v1/commerce/channels",
                "POST /api/business/v1/commerce/channels/{channel_id}/publication",
                "GET /api/business/v1/commerce/channels/{channel_id}/mappings",
                "POST /api/business/v1/commerce/channels/{channel_id}/mappings/{sku}",
                "GET /api/business/v1/commerce/orders",
                "GET /api/business/v1/commerce/orders/{id}",
                "POST /api/business/v1/commerce/orders/{id}/review",
                "POST /api/business/v1/commerce/orders/{id}/sales-draft",
                "GET /api/business/v1/commerce/orders/{id}/fulfillment",
                "POST /api/business/v1/commerce/orders/{id}/fulfillment",
                "POST /api/business/v1/commerce/orders/{id}/aftersales",
                "GET /api/business/v1/commerce/reconciliation",
                "GET /api/business/v1/commerce/exceptions",
                "POST /api/business/v1/commerce/exceptions/retry",
                "GET /api/business/v1/commerce/audit",
            ],
            "native_draft_route": "/desk/sales-order/{sales_order_id}",
            "realtime_subscription_api": "POST /api/business/v1/realtime/subscriptions",
        },
        "files": [*BATCH_FOURTEEN_SOURCE, "phase0/evidence/erp-expansion/batch-14.json", "BATCH_STATUS.json"],
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "Real payment gateways, refunds, carrier shipments, and live external marketplace connectors are outside this synthetic preview.",
            "External order intake, payment capture discrepancies, and sync cursor failure fixtures are synthetic on the isolated ERPNext site.",
            "Native Sales Order approval, delivery submission, invoicing, and accounting remain exclusively in ERPNext native forms and workflows.",
            "Synthetic B2B customer-facing storefront ordering belongs to Batch 15.",
        ],
    }

    def run(name, command, timeout=180):
        check = {"name": name, "command": shlex.join(command).replace(str(private), "<private-run-dir>"),
                 "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        before = time.monotonic()
        log = private / f"{name}.log"
        try:
            with log.open("w", encoding="utf-8") as output:
                proc = subprocess.run(command, cwd=ROOT, env=env, stdout=output,
                                      stderr=subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = proc.returncode
            if proc.returncode:
                tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
                check["diagnostic"] = [line.replace(str(private), "<private-run-dir>") for line in tail]
                raise RuntimeError(f"{name} exited {proc.returncode}; private log {name}.log")
            return log.read_text(encoding="utf-8", errors="replace").strip()
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - before, 3)

    def results(name, command, *, diff=False, timeout=240):
        result = json.loads(run(name, command, timeout).splitlines()[-1])
        check_result = dict(result)
        if "screenshots" in check_result:
            check_result["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                           for p in check_result["screenshots"]]
        evidence["checks"][-1]["results"] = check_result
        if diff:
            evidence["differences"].extend(result.get("differences", []))
        return result

    try:
        evidence["baseline"]["actual_sha"] = sha = run("git-head", ["git", "rev-parse", "HEAD"])
        prerequisites = evidence["baseline"]["prerequisites"]
        missing = [name for name in [*prerequisites, *BATCH_FOURTEEN_SOURCE] if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        prior, b8, b13 = [json.loads((ROOT / f).read_text(encoding="utf-8")) for f in prerequisites[:3]]
        if sha != BASE_SHA or any(
            item["gate"]["exit_code"] != 0 or item["baseline"]["actual_sha"] != sha or item["batch"] != batch
            for batch, item in ((1, prior), (8, b8), (13, b13))
        ):
            raise RuntimeError("Missing passing Batch 1, Batch 8, or Batch 13 evidence for the current HEAD")

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_admin.js",
            "apps/erpnext_zh/erpnext_zh/public/js/workbench.js",
            "scripts/validate-expansion-batch14-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file])

        node_out = run("node-unit", [
            "node", "--test",
            "scripts/test_phase0_form_display.js",
            "scripts/test_expansion_dashboard.js",
            "scripts/test_expansion_commerce_ui.js",
        ])
        evidence["checks"][-1]["case_count"] = int(re.search(r"# tests (\d+)", node_out)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (exe for minor in range(11, 15) if (exe := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")
        python = str(private / "venv/bin/python")
        run("venv", [interpreter, "-m", "venv", str(private / "venv")])
        evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
        evidence["environment"]["sqlite"] = run("sqlite-version", [python, "-c",
                                                                  "import sqlite3; print(sqlite3.sqlite_version)"])
        run("python-requirements", [python, "-m", "pip", "install", "-r", "phase0/localization/requirements.txt"])
        run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"])

        for name, pattern in (
            ("commerce-ops-unit", "test_expansion_commerce_ops.py"),
            ("workbench-unit", "test_expansion_workbench.py"),
            ("python-unit", "test_*.py"),
        ):
            out = run(name, [python, "-m", "unittest", "discover", "-s", "scripts", "-p", pattern, "-v"])
            check = evidence["checks"][-1]
            check["case_count"] = int(re.search(r"Ran (\d+) tests?", out)[1])
            if name != "python-unit":
                check["cases"] = re.findall(r"^(test_\w+) .* \.\.\. ok$", out, flags=re.M)

        setup = prior["environment"]
        project, site = setup["compose_project"], setup["site"]
        tag = setup["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
        if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project) or tag != project.replace("_", "-")
                or site != "frontend" or b13["environment"]["compose_project"] != project):
            raise RuntimeError("Prior evidence disagrees about the isolated site")
        env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
        evidence["environment"]["docker_engine"] = run("docker-engine", ["docker", "info", "--format", "{{.ServerVersion}}"])
        evidence["environment"]["docker_compose"] = run("docker-compose", ["docker", "compose", "version"])
        volumes = sorted(run("existing-site-volumes", [
            "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
            "--format", "{{.Name}}",
        ]).splitlines())
        if volumes != sorted(setup["volumes"]):
            raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

        compose = ["docker", "compose", "-p", project]
        for path in (
            "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
            *(f"phase0/expansion/compose.batch-{batch}.yaml" for batch in (1, 3, 4, 7, 8, 9)),
        ):
            compose.extend(["-f", path])

        run("ensure-frontend-running", [*compose, "up", "-d", "--no-deps", "--no-build", "frontend"])
        binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
        address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not address or address[1] == "8080":
            raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
        base_url = f"http://{binding}"
        env.update(
            PHASE0_BASE_URL=base_url,
            PHASE0_CHECK_PORT=address[1],
            ERP_EXPANSION_REALTIME_ORIGIN=base_url,
            ERP_EXPANSION_COMMERCE_ORIGIN=base_url,
        )
        evidence["environment"].update(
            compose_project=project, image=setup["image"], site=site,
            base_url=base_url, reused_volumes=volumes,
        )
        run("load-commerce-ui-overlay", [
            *compose, "up", "-d", "--no-deps", "--no-build", "--force-recreate",
            "backend", "queue-long", "queue-short",
        ])
        bench = [*compose, "exec", "-T", "backend", "bench", "--site", site]
        run("clear-cache", [*bench, "clear-cache"])
        run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        run("wait-for-ping", [
            "curl", "--fail", "--silent", "--show-error", "--retry", "15",
            "--retry-delay", "1", "--retry-all-errors", "--max-time", "5",
            f"{base_url}/api/method/ping",
        ])
        run("ensure-desk-setup-complete", [
            python, "-c",
            "import os, sys; sys.path.insert(0, 'scripts'); from phase0_api import ERPNextAPI; "
            "api = ERPNextAPI(os.environ['PHASE0_BASE_URL']); api.login('Administrator', 'admin'); "
            "api.update('System Settings', 'System Settings', {'setup_complete': 1}); "
            "ia = api.get_doc('Installed Applications', 'Installed Applications'); "
            "rows = [dict(r, is_setup_complete=1) for r in ia.get('installed_applications', [])]; "
            "api.update('Installed Applications', 'Installed Applications', {'installed_applications': rows})",
        ])
        evidence["environment"]["apps"] = run("existing-site-health", ["./scripts/phase0-check.sh"]).splitlines()[:-1]

        migrated = results("commerce-migration", [*bench, "execute", "hardware_erp.commerce.native.migrate"])
        if migrated["schema_version"] != 5:
            raise RuntimeError("Unexpected commerce schema version")
        results("commerce-seed", [*bench, "execute", "hardware_erp.commerce.native.seed_synthetic"])

        backend = run("native-backend-container", [*compose, "ps", "--format", "{{.Name}}", "backend"])
        env["ERP_EXPANSION_BATCH7_CONTAINER"] = backend
        evidence["environment"]["backend_container"] = backend

        wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"])
        evidence["checks"][-1]["results"] = wb_out.splitlines()
        w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"])
        evidence["checks"][-1]["results"] = w6_out.splitlines()
        results("commerce-native-http-regression", [python, "scripts/validate-expansion-commerce.py"], diff=True)
        results("catalog-native-http-regression", [python, "scripts/validate-expansion-catalog.py"], diff=True)
        results("intake-native-http-regression", [python, "scripts/validate-expansion-intake.py"], diff=True)
        results("sales-draft-native-http-regression", [python, "scripts/validate-expansion-sales-draft.py"], diff=True)
        results("fulfillment-native-http-regression", [python, "scripts/validate-expansion-fulfillment.py"], diff=True)

        screenshots = private / "screenshots"
        screenshots.mkdir()
        b14_browser = results("commerce-ui-browser-e2e", [
            "node", "scripts/validate-expansion-batch14-browser.js",
            "--native-url", base_url,
            "--python", python,
            "--backend-container", backend,
            "--screenshots-dir", str(screenshots),
        ], timeout=300)
        evidence["environment"]["browser"] = b14_browser.get("browser")
        evidence["browser_e2e"] = {
            **b14_browser,
            "screenshots": [f"<private-run-dir>/screenshots/{Path(p).name}" for p in b14_browser.get("screenshots", [])],
        }

        b8_browser = results("realtime-workbench-browser-regression", [
            "node", "scripts/validate-expansion-batch8-browser.js",
            "--native-url", base_url,
            "--python", python,
            "--backend-container", backend,
            "--screenshots-dir", str(screenshots),
        ], timeout=240)
        latency = b8_browser["latency"]
        if latency["sample_count"] < 30 or latency["error_count"] or latency["p95_ms"] > latency["target_p95_ms"]:
            raise RuntimeError("Realtime workbench browser regression exceeded the latency target")

        run("worktree-diff-check", ["git", "diff", "--check"])
        env["GIT_INDEX_FILE"] = str(private / "index")
        run("temporary-source-index", ["git", "read-tree", "HEAD"])
        run("temporary-index-scope", ["git", "add", "--", *BATCH_FOURTEEN_SOURCE])
        run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
        evidence["scoped_diff_stat_from_head"] = run(
            "inspect-source-diff", ["git", "diff", "--cached", "--stat"]).splitlines()
    except (RuntimeError, ValueError, OSError, KeyError, IndexError, TypeError) as error:
        evidence["error"] = str(error)
        print(f"Batch 14 failed. {error}. Private diagnostics: {private}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 14 passed at {base_url}. {len(b14_browser['cases'])} commerce browser E2E cases. Private diagnostics: {private}")
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - start, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_FIFTEEN_SOURCE = [
    "apps/erpnext_zh/erpnext_zh/www/b2b_order.py",
    "apps/erpnext_zh/erpnext_zh/www/b2b-order.html",
    "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_client.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/b2b_portal.js",
    "apps/erpnext_zh/erpnext_zh/public/expansion/b2b_portal.css",
    "phase0/expansion/compose.batch-15.yaml",
    "docs/COMMERCE_API.md",
    "scripts/test_expansion_b2b_portal.js",
    "scripts/test_expansion_b2b_route.py",
    "scripts/validate-expansion-batch15-browser.js",
    "scripts/validate-expansion-batch.py",
]


def batch_fifteen():
    start = time.monotonic()
    private = Path(tempfile.mkdtemp(prefix="erp-expansion-b15-"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "GIT_INDEX_FILE"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    env["ERP_EXPANSION_MOCK_ORDER_SECRET"] = secrets.token_hex(32)
    evidence = {
        "batch": 15,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 15", "exit_code": 1},
        "baseline": {
            "expected_sha": BASE_SHA,
            "prerequisites": [
                "phase0/evidence/erp-expansion/batch-1.json",
                "phase0/evidence/erp-expansion/batch-14.json",
                "IMPLEMENTATION_PLAN.md",
                "docs/DECISIONS.md",
                "docs/COMMERCE_API.md",
            ],
        },
        "environment": {
            "platform": f"{platform.system()} {platform.machine()}",
            "gate_python": platform.python_version(),
        },
        "entrypoints": {
            "b2b_route": "/b2b-order",
            "backoffice_route": "/desk/hardware-workbench?view=commerce",
            "contract": "docs/COMMERCE_API.md",
            "api": [
                "GET /api/business/v1/commerce/channels/synthetic-b2b/order-session",
                "GET /api/business/v1/commerce/channels/synthetic-b2b/catalog",
                "GET /api/business/v1/commerce/channels/synthetic-b2b/catalog/{sku}?quantity=N",
                "POST /api/business/v1/commerce/channels/synthetic-b2b/orders",
                "GET /api/business/v1/commerce/orders",
                "GET /api/business/v1/commerce/orders/{id}",
            ],
        },
        "files": [*BATCH_FIFTEEN_SOURCE, "phase0/evidence/erp-expansion/batch-15.json", "BATCH_STATUS.json"],
        "checks": [],
        "differences": [],
        "coverage_limits": [
            "Real payment gateways, external shipping carriers, and production B2B storefronts are excluded from this synthetic preview.",
            "Synthetic B2B customer accounts, party prices, and shipping addresses are created temporarily on the isolated site and removed during cleanup.",
            "Native Sales Order draft creation, approval, fulfillment posting, and accounting remain exclusively under ERPNext staff workflows.",
        ],
    }

    def run(name, command, timeout=180):
        check = {"name": name, "command": shlex.join(command).replace(str(private), "<private-run-dir>"),
                 "exit_code": None}
        evidence["checks"].append(check)
        print(f"Running {name}", flush=True)
        before = time.monotonic()
        log = private / f"{name}.log"
        try:
            with log.open("w", encoding="utf-8") as output:
                proc = subprocess.run(command, cwd=ROOT, env=env, stdout=output,
                                      stderr=subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = proc.returncode
            if proc.returncode:
                tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
                check["diagnostic"] = [line.replace(str(private), "<private-run-dir>") for line in tail]
                raise RuntimeError(f"{name} exited {proc.returncode}; private log {name}.log")
            return log.read_text(encoding="utf-8", errors="replace").strip()
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"{name} timed out after {timeout} seconds") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - before, 3)

    def results(name, command, *, diff=False, timeout=240):
        result = json.loads(run(name, command, timeout).splitlines()[-1])
        check_result = dict(result)
        if "screenshots" in check_result:
            check_result["screenshots"] = [f"<private-run-dir>/screenshots/{Path(p).name}"
                                           for p in check_result["screenshots"]]
        evidence["checks"][-1]["results"] = check_result
        if diff:
            evidence["differences"].extend(result.get("differences", []))
        return result

    try:
        evidence["baseline"]["actual_sha"] = sha = run("git-head", ["git", "rev-parse", "HEAD"])
        prerequisites = evidence["baseline"]["prerequisites"]
        missing = [name for name in [*prerequisites, *BATCH_FIFTEEN_SOURCE] if not (ROOT / name).is_file()]
        if missing:
            raise RuntimeError(f"Missing required inputs: {', '.join(missing)}")
        prior, b14 = [json.loads((ROOT / f).read_text(encoding="utf-8")) for f in prerequisites[:2]]
        if sha != BASE_SHA or any(
            item["gate"]["exit_code"] != 0 or item["baseline"]["actual_sha"] != sha or item["batch"] != batch
            for batch, item in ((1, prior), (14, b14))
        ):
            raise RuntimeError("Missing passing Batch 1 or Batch 14 evidence for the current HEAD")

        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        for js_file in (
            "apps/erpnext_zh/erpnext_zh/public/expansion/commerce_client.js",
            "apps/erpnext_zh/erpnext_zh/public/expansion/b2b_portal.js",
            "scripts/validate-expansion-batch15-browser.js",
        ):
            run(f"js-syntax-{Path(js_file).stem}", ["node", "--check", js_file])

        node_out = run("node-unit", [
            "node", "--test",
            "scripts/test_phase0_form_display.js",
            "scripts/test_expansion_dashboard.js",
            "scripts/test_expansion_commerce_ui.js",
            "scripts/test_expansion_b2b_portal.js",
        ])
        evidence["checks"][-1]["case_count"] = int(re.search(r"# tests (\d+)", node_out)[1])

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (exe for minor in range(11, 15) if (exe := shutil.which(f"python3.{minor}"))), None)
        if not interpreter:
            raise RuntimeError("Python 3.11+ is required")
        python = str(private / "venv/bin/python")
        run("venv", [interpreter, "-m", "venv", str(private / "venv")])
        evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
        evidence["environment"]["sqlite"] = run("sqlite-version", [python, "-c",
                                                                  "import sqlite3; print(sqlite3.sqlite_version)"])
        run("python-requirements", [python, "-m", "pip", "install", "-r", "phase0/localization/requirements.txt"])
        run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"])

        for name, pattern in (
            ("b2b-route-unit", "test_expansion_b2b_route.py"),
            ("python-unit", "test_*.py"),
        ):
            out = run(name, [python, "-m", "unittest", "discover", "-s", "scripts", "-p", pattern, "-v"])
            check = evidence["checks"][-1]
            check["case_count"] = int(re.search(r"Ran (\d+) tests?", out)[1])
            if name != "python-unit":
                check["cases"] = re.findall(r"^(test_\w+) .* \.\.\. ok$", out, flags=re.M)

        setup = prior["environment"]
        project, site = setup["compose_project"], setup["site"]
        tag = setup["shutdown_env"]["ERP_EXPANSION_IMAGE_TAG"]
        if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project) or tag != project.replace("_", "-")
                or site != "frontend" or b14["environment"]["compose_project"] != project):
            raise RuntimeError("Prior evidence disagrees about the isolated site")
        env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_IMAGE_TAG=tag)
        evidence["environment"]["docker_engine"] = run("docker-engine", ["docker", "info", "--format", "{{.ServerVersion}}"])
        evidence["environment"]["docker_compose"] = run("docker-compose", ["docker", "compose", "version"])
        volumes = sorted(run("existing-site-volumes", [
            "docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={project}",
            "--format", "{{.Name}}",
        ]).splitlines())
        if volumes != sorted(setup["volumes"]):
            raise RuntimeError("Existing Compose volumes differ from Batch 1 evidence")

        compose = ["docker", "compose", "-p", project]
        for path in (
            "phase0/compose.yaml", "phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
            *(f"phase0/expansion/compose.batch-{batch}.yaml" for batch in (1, 3, 4, 7, 8, 9, 15)),
        ):
            compose.extend(["-f", path])

        run("ensure-frontend-running", [*compose, "up", "-d", "--no-deps", "--no-build", "frontend"])
        binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
        address = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not address or address[1] == "8080":
            raise RuntimeError("Batch 1 site must publish a dedicated loopback port")
        base_url = f"http://{binding}"
        env.update(
            PHASE0_BASE_URL=base_url,
            PHASE0_CHECK_PORT=address[1],
            ERP_EXPANSION_REALTIME_ORIGIN=base_url,
            ERP_EXPANSION_COMMERCE_ORIGIN=base_url,
        )
        evidence["environment"].update(
            compose_project=project, image=setup["image"], site=site,
            base_url=base_url, reused_volumes=volumes,
        )
        run("load-b2b-portal-overlay", [
            *compose, "up", "-d", "--no-deps", "--no-build", "--force-recreate",
            "backend", "queue-long", "queue-short",
        ])
        bench = [*compose, "exec", "-T", "backend", "bench", "--site", site]
        run("clear-cache", [*bench, "clear-cache"])
        run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        run("wait-for-ping", [
            "curl", "--fail", "--silent", "--show-error", "--retry", "15",
            "--retry-delay", "1", "--retry-all-errors", "--max-time", "5",
            f"{base_url}/api/method/ping",
        ])
        run("ensure-desk-setup-complete", [
            python, "-c",
            "import os, sys; sys.path.insert(0, 'scripts'); from phase0_api import ERPNextAPI; "
            "api = ERPNextAPI(os.environ['PHASE0_BASE_URL']); api.login('Administrator', 'admin'); "
            "api.update('System Settings', 'System Settings', {'setup_complete': 1}); "
            "ia = api.get_doc('Installed Applications', 'Installed Applications'); "
            "rows = [dict(r, is_setup_complete=1) for r in ia.get('installed_applications', [])]; "
            "api.update('Installed Applications', 'Installed Applications', {'installed_applications': rows})",
        ])
        evidence["environment"]["apps"] = run("existing-site-health", ["./scripts/phase0-check.sh"]).splitlines()[:-1]

        migrated = results("commerce-migration", [*bench, "execute", "hardware_erp.commerce.native.migrate"])
        if migrated["schema_version"] != 5:
            raise RuntimeError("Unexpected commerce schema version")
        results("commerce-seed", [*bench, "execute", "hardware_erp.commerce.native.seed_synthetic"])

        backend = run("native-backend-container", [*compose, "ps", "--format", "{{.Name}}", "backend"])
        env["ERP_EXPANSION_BATCH7_CONTAINER"] = backend
        evidence["environment"]["backend_container"] = backend

        wb_out = run("native-workbench-regression", [python, "scripts/phase0-validate-workbench.py"])
        evidence["checks"][-1]["results"] = wb_out.splitlines()
        w6_out = run("w6-native-regression", [python, "scripts/phase0-validate-w6-adapter.py"])
        evidence["checks"][-1]["results"] = w6_out.splitlines()
        results("commerce-native-http-regression", [python, "scripts/validate-expansion-commerce.py"], diff=True)
        results("catalog-native-http-regression", [python, "scripts/validate-expansion-catalog.py"], diff=True)
        results("intake-native-http-regression", [python, "scripts/validate-expansion-intake.py"], diff=True)

        screenshots = private / "screenshots"
        screenshots.mkdir()
        b15_browser = results("b2b-portal-browser-e2e", [
            "node", "scripts/validate-expansion-batch15-browser.js",
            "--native-url", base_url,
            "--python", python,
            "--screenshots-dir", str(screenshots),
        ], timeout=300)
        evidence["environment"]["browser"] = b15_browser.get("browser")
        evidence["browser_e2e"] = {
            **b15_browser,
            "screenshots": [f"<private-run-dir>/screenshots/{Path(p).name}" for p in b15_browser.get("screenshots", [])],
        }

        results("commerce-admin-browser-regression", [
            "node", "scripts/validate-expansion-batch14-browser.js",
            "--native-url", base_url,
            "--python", python,
            "--backend-container", backend,
            "--screenshots-dir", str(screenshots),
        ], timeout=300)

        run("worktree-diff-check", ["git", "diff", "--check"])
        env["GIT_INDEX_FILE"] = str(private / "index")
        run("temporary-source-index", ["git", "read-tree", "HEAD"])
        run("temporary-index-scope", ["git", "add", "--", *BATCH_FIFTEEN_SOURCE])
        run("source-whitespace-check", ["git", "diff", "--cached", "--check"])
        evidence["scoped_diff_stat_from_head"] = run(
            "inspect-source-diff", ["git", "diff", "--cached", "--stat"]).splitlines()
    except (RuntimeError, ValueError, OSError, KeyError, IndexError, TypeError) as error:
        evidence["error"] = str(error)
        print(f"Batch 15 failed. {error}. Private diagnostics: {private}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 15 passed at {base_url}. {len(b15_browser['cases'])} B2B portal browser E2E cases. Private diagnostics: {private}")
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - start, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


BATCH_SIXTEEN_SOURCE = (
    "apps/hardware_erp/hardware_erp/commerce/rule_experiment.py",
    "phase0/expansion/rule-experiment.fixtures.json",
    "scripts/compare-expansion-rules.py",
    "scripts/validate-expansion-batch.py",
)
BATCH_SIXTEEN_REPORT = "phase0/evidence/erp-expansion/batch-16-rule-differences.json"


def batch_sixteen():
    batch = 16
    start = time.monotonic()
    private = Path(tempfile.mkdtemp(prefix="erp-expansion-b16-"))
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "PYTHON", "GIT_INDEX_FILE"))}
    env.update(PYTHONPATH="apps/hardware_erp:apps/erpnext_zh", PYTHONDONTWRITEBYTECODE="1")
    evidence = {
        "batch": batch,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 16", "exit_code": 1},
        "baseline": {"expected_sha": BASE_SHA, "previous_evidence": "phase0/evidence/erp-expansion/batch-15.json"},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version(), "pythonpath": env["PYTHONPATH"]},
        "entrypoints": {"comparison": "python3 scripts/compare-expansion-rules.py",
                        "rule_module": BATCH_SIXTEEN_SOURCE[0], "fixture": BATCH_SIXTEEN_SOURCE[1],
                        "differences": BATCH_SIXTEEN_REPORT},
        "files": [*BATCH_SIXTEEN_SOURCE, BATCH_SIXTEEN_REPORT,
                  "phase0/evidence/erp-expansion/batch-16.json", "BATCH_STATUS.json"],
        "checks": [],
        "coverage_limits": [
            "The comparison runs the checked-out paths against read-only fixture adapters. It does not run "
            "Frappe permissions, upstream pricing-rule internals, native history, or ERP persistence.",
            "The existing isolated site is checked read-only. No rebuild, migration or reseed is required.",
            "Inventory, taxes, procurement, English order matching, approvals and posting are outside the experiment.",
        ],
    }

    def run(name, command, cases=None, *, timeout=60, extra_env=None):
        check = {"name": name, "command": shlex.join(command), "exit_code": None}
        if cases is not None:
            check["cases"] = cases
        if extra_env:
            check["command_environment"] = extra_env
        evidence["checks"].append(check)
        started = time.monotonic()
        print(f"Running {name}", flush=True)
        log = private / f"{name}.log"
        try:
            with log.open("w", encoding="utf-8") as output:
                result = subprocess.run(command, cwd=ROOT, env={**env, **(extra_env or {})},
                                        stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = result.returncode
            if result.returncode:
                check["private_log"] = str(log)
                raise RuntimeError(f"{name} exited {result.returncode}")
            return log.read_text(encoding="utf-8", errors="replace").strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            check["private_log"] = str(log)
            raise RuntimeError(f"{name} could not complete ({type(error).__name__})") from error
        finally:
            check["duration_seconds"] = round(time.monotonic() - started, 3)

    try:
        sha = run("git-head", ["git", "rev-parse", "HEAD"])
        evidence["baseline"]["actual_sha"] = sha
        if sha != BASE_SHA:
            raise ValueError("Worktree HEAD differs from the Batch 16 baseline")

        prior = json.loads((EVIDENCE_DIR / "batch-15.json").read_text(encoding="utf-8"))
        first = json.loads((EVIDENCE_DIR / "batch-1.json").read_text(encoding="utf-8"))
        if prior["gate"]["exit_code"] != 0 or first["gate"]["exit_code"] != 0:
            raise ValueError("Passing Batch 1 and Batch 15 evidence is required")
        project, site = (prior["environment"][key] for key in ("compose_project", "site"))
        if (not re.fullmatch(r"erp_expansion_b1_[0-9a-f]{12}", project) or site != "frontend"
                or project != first["environment"]["compose_project"]):
            raise ValueError("Batch 15 does not identify the existing Batch 1 isolation project")
        evidence["environment"].update(compose_project=project, site=site)
        evidence["environment"]["docker_engine"] = run(
            "docker-engine", ["docker", "info", "--format", "{{.ServerVersion}}"])
        compose = ["docker", "compose", "-p", project, "-f", "phase0/compose.yaml"]
        binding = run("existing-site-port", [*compose, "port", "frontend", "8080"])
        port = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        if not port or port[1] == "8080":
            raise ValueError("Expected the existing synthetic site on a dedicated loopback port")
        evidence["environment"]["base_url"] = f"http://{binding}"
        evidence["environment"]["prior_base_url"] = prior["environment"]["base_url"]
        volumes = sorted(run("existing-isolated-volumes", ["docker", "volume", "ls", "--filter",
                             f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]).splitlines())
        if volumes != sorted(prior["environment"]["reused_volumes"]):
            raise ValueError("Existing site volumes differ from Batch 15 evidence")
        evidence["environment"]["reused_volumes"] = volumes
        health = run("existing-site-health", ["./scripts/phase0-check.sh"],
                     "Completed site creation, existing services and native v16 ping",
                     extra_env={"COMPOSE_PROJECT_NAME": project, "COMPOSE_DISABLE_ENV_FILE": "1",
                                "PHASE0_CHECK_PORT": port[1]})
        evidence["environment"]["apps"] = health.splitlines()[:-1]

        comparison = ["scripts/compare-expansion-rules.py", "--output"]
        run("offline-rule-comparison", ["python3", *comparison, BATCH_SIXTEEN_REPORT],
            "Current intake SKU, published quote and 1A advisory versus the offline engine")
        report = json.loads((ROOT / BATCH_SIXTEEN_REPORT).read_text(encoding="utf-8"))
        evidence["checks"][-1]["results"] = report["summary"]
        evidence["rule_version"] = report["rule_version"]
        evidence["input_sha256"] = report["inputs"]
        evidence["comparison_boundary"] = report["comparison_boundary"]
        evidence["cases"] = [case["case"] for case in report["cases"]]
        evidence["differences"] = [{"case": case["case"], **diff}
                                   for case in report["cases"] for diff in case["differences"]]
        evidence["report_sha256"] = hashlib.sha256((ROOT / BATCH_SIXTEEN_REPORT).read_bytes()).hexdigest()
        if not report["cases"] or report["summary"]["failed_cases"] or any(
            diff["classification"] != "expected" or not diff["reason"].strip()
            for diff in evidence["differences"]
        ):
            raise ValueError("Comparison requires passing cases and individually explained differences")

        interpreters = [sys.executable] if sys.version_info >= (3, 11) else []
        interpreters.extend(filter(None, (shutil.which(f"python3.{minor}") for minor in (13, 12, 11, 14))))
        if not interpreters:
            raise ValueError("Python 3.11+ is required for the expansion regression suite")
        run("regression-venv", [interpreters[0], "-m", "venv", str(private / "venv")])
        python = str(private / "venv/bin/python")
        evidence["environment"]["validation_python"] = run("validation-python", [python, "--version"])
        run("python-requirements", [python, "-m", "pip", "install", "-r",
                                   "phase0/localization/requirements.txt"], timeout=120)
        offline_replay = private / "rule-comparison-replay.json"
        run("offline-rule-replay", [python, *comparison, str(offline_replay)], "Re-evaluate the same fixture inputs")
        run("offline-determinism", ["cmp", BATCH_SIXTEEN_REPORT, str(offline_replay)],
            "Byte-identical outputs from two independent interpreter runs")
        unit = run("python-regression", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])
        evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", unit)[1])
        run("worktree-whitespace", ["git", "diff", "--check"])
        index_env = {"GIT_INDEX_FILE": str(private / "index")}
        run("temporary-source-index", ["git", "read-tree", "HEAD"], extra_env=index_env)
        run("index-batch-files", ["git", "add", "--", *BATCH_SIXTEEN_SOURCE], extra_env=index_env)
        run("source-whitespace", ["git", "diff", "--cached", "--check"], extra_env=index_env)
        evidence["checks"][-1]["scope"] = list(BATCH_SIXTEEN_SOURCE)
        evidence["worktree_status_checked"] = bool(run("git-status", ["git", "status", "--short"]))
    except (RuntimeError, OSError, KeyError, TypeError, ValueError, IndexError) as error:
        evidence["error"] = str(error)
        print(f"Batch 16 failed. {error}. Private diagnostics: {private}", file=sys.stderr)
        return 1
    else:
        evidence["gate"]["exit_code"] = 0
        print(f"Batch 16 passed with {len(evidence['cases'])} offline comparison cases. Private diagnostics: {private}")
        return 0
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - start, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)


def batch_seventeen():
    # The rehearsal reuses the existing report, realtime and commerce validators.
    interpreters = [sys.executable] if sys.version_info >= (3, 11) else []
    interpreters.extend(filter(None, (shutil.which(f"python3.{minor}") for minor in (13, 12, 11, 14))))
    if not interpreters:
        raise RuntimeError("Batch 17 requires Python 3.11+")
    return subprocess.call([interpreters[0], str(ROOT / "scripts/validate-expansion-batch17.py")])


def batch_eighteen():
    from validate_expansion_candidate import validate_candidate

    return validate_candidate(ROOT, BASE_SHA, EVIDENCE_DIR, write_evidence)


if __name__ == "__main__":
    batches = {
        1: batch_one, 2: batch_two, 3: batch_three, 4: batch_four,
        5: batch_five, 6: batch_six, 7: batch_seven, 8: batch_eight, 9: batch_nine, 10: batch_ten,
        11: batch_eleven, 12: batch_twelve, 13: batch_thirteen, 14: batch_fourteen, 15: batch_fifteen, 16: batch_sixteen, 17: batch_seventeen,
        18: batch_eighteen,
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=int, choices=batches, required=True)
    args = parser.parse_args()
    sys.exit(batches[args.batch]())
