"""Run final regressions on the existing disposable expansion site."""

from datetime import datetime, timezone
import hashlib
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


def validate_candidate(root, base_sha, evidence_dir, write_evidence):
    started = time.monotonic()
    private = Path(tempfile.mkdtemp(prefix="erp-expansion-b18-"))
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("COMPOSE_", "PHASE0_", "ERP_EXPANSION_", "PYTHON", "GIT_INDEX_FILE"))}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    evidence = {
        "batch": 18,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "gate": {"command": "python3 scripts/validate-expansion-batch.py --batch 18", "exit_code": 1},
        "baseline": {"sha": base_sha, "branch": "feat/erp-expansion"},
        "environment": {"platform": f"{platform.system()} {platform.machine()}",
                        "gate_python": platform.python_version()},
        "checks": [],
        "unexecuted": {
            "separate_main_worktree_changes": "Statement-to-table and site-wide language changes outside candidate scope",
            "earlier_batch_gates": "Batch 1–17 closed evidence reused. This gate does not bootstrap or restore a site.",
            "remote_push": "Coordinator action after local handoff",
        },
        "unacceptable_without_real_inputs": [
            "Q4 real roles/headcount and W4 UAT", "Q6 finance rules and sign-off",
            "Q7 confirmed English source/target and sanitized samples",
            "First-release scope, real channel, inventory reservations, payments and logistics",
            "M1 real migration, A1 operations and immutable production release approval",
        ],
        "entrypoints": {
            "dashboard_and_commerce": "/desk/hardware-workbench",
            "b2b": "/b2b-order", "w6": "/w6-entry",
            "reports": "/api/business/v1/reports/query",
            "realtime": "/api/business/v1/realtime/subscriptions",
            "commerce": "/api/business/v1/commerce",
            "offline_rules": "scripts/compare-expansion-rules.py",
            "candidate": "docs/EXPANSION_PREVIEW_CANDIDATE.md",
            "runbook": "docs/EXPANSION_PREVIEW_RUNBOOK.md",
            "handoff": "docs/AI_HANDOFF.md",
        },
    }

    def run(name, command, cases=None, timeout=180, capture_only=False):
        tick = time.monotonic()
        public = [arg.replace(str(private), "<private-run-dir>") for arg in command]
        if "python-venv" == name:
            public[0] = Path(public[0]).name
        check = {"name": name, "command": shlex.join(public), "exit_code": None}
        if cases is not None:
            check["cases"] = cases
        evidence["checks"].append(check)
        log = private / (name + ".log")
        try:
            with log.open("wb") as handle:
                result = subprocess.run(command, cwd=root, env=env,
                                        stdout=subprocess.PIPE if capture_only else handle,
                                        stderr=handle if capture_only else subprocess.STDOUT, timeout=timeout)
            check["exit_code"] = result.returncode
            if result.returncode:
                raise RuntimeError(f"{name} exited {result.returncode}")
        except subprocess.TimeoutExpired:
            check["failure"] = f"timed out after {timeout} seconds"
            raise RuntimeError(f"{name} timed out") from None
        finally:
            check["duration_seconds"] = round(time.monotonic() - tick, 3)
        output = result.stdout.decode() if capture_only else log.read_text(errors="replace")
        return output.strip()

    def expect(condition, message):
        if not condition:
            raise RuntimeError(message)

    try:
        head = run("git-head", ["git", "rev-parse", "HEAD"])
        expect(run("branch", ["git", "branch", "--show-current"]) == "feat/erp-expansion",
               "Unexpected expansion branch")
        expect(run("git-parent", ["git", "rev-parse", f"{head}^"]) == base_sha or head == base_sha,
               "Candidate must descend directly from the planned baseline")
        for item in ("candidate", "runbook", "handoff"):
            expect((root / evidence["entrypoints"][item]).is_file(), f"Missing {item} document")

        prior = []
        evidence["batch_evidence_index"] = []
        for number in range(1, 18):
            path = evidence_dir / f"batch-{number}.json"
            contents = path.read_bytes()
            record = json.loads(contents)
            expect(record["batch"] == number and record["gate"]["exit_code"] == 0,
                   f"Batch {number} lacks a passing gate")
            prior.append(record)
            evidence["batch_evidence_index"].append({
                "batch": number, "path": str(path.relative_to(root)),
                "gate": record["gate"], "sha256": hashlib.sha256(contents).hexdigest(),
            })
        batch15, batch17 = prior[14], prior[16]
        admin_browser = next(check["results"] for check in batch15["checks"]
                             if check["name"] == "commerce-admin-browser-regression")
        evidence["historical_browser_checks"] = {
            "batch15_b2b": len(batch15["browser_e2e"]["cases"]),
            "batch15_internal_commerce": len(admin_browser["cases"]),
        }
        retained = batch17["cleanup"]["interrupted_development_fixtures"]["cases"]
        missing = [case for case in retained if case.get("native_docstatus") == "missing"]
        restore = batch17["differences"]["restore_business_fields"]
        expect(len(missing) == 1 and missing[0]["difference_codes"] == ["NATIVE_SALES_ORDER_MISSING"],
               "Batch 17 interrupted fixture discrepancy differs from handoff")
        expect(not restore and batch17["closeout_status"] == "DONE",
               "Batch 17 lacks final restore parity and closeout")
        evidence["differences"] = {
            "batch17_retained_earlier_synthetic_missing_drafts": len(missing),
            "batch17_retained_difference_codes": missing[0]["difference_codes"],
            "batch17_final_restore_field_differences": restore,
        }

        interpreter = sys.executable if sys.version_info >= (3, 11) else next(
            (path for minor in (13, 12, 11, 14) if (path := shutil.which(f"python3.{minor}"))), None)
        expect(interpreter, "Python 3.11+ is required")
        run("python-venv", [interpreter, "-m", "venv", str(private / "venv")])
        python = str(private / "venv/bin/python")
        evidence["environment"]["validation_python"] = run("python-version", [python, "--version"])
        evidence["environment"]["node"] = run("node-version", ["node", "--version"])
        run("python-requirements", [python, "-m", "pip", "install", "-r",
                                    "phase0/localization/requirements.txt"])
        run("python-compile", [python, "-m", "compileall", "-q", "apps", "scripts"])
        py = run("python-tests", [python, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py"])
        evidence["checks"][-1]["cases"] = int(re.search(r"Ran (\d+) tests?", py)[1])
        tests = sorted(str(path.relative_to(root)) for path in (root / "scripts").glob("test_*.js"))
        node = run("node-tests", ["node", "--test", *tests])
        evidence["checks"][-1]["cases"] = int(re.search(r"# tests (\d+)", node)[1])

        initial = prior[0]["environment"]
        project = initial["compose_project"]
        expect(re.fullmatch(r"erp_expansion_b1_[a-f0-9]{12}", project)
               and initial["site"] == "frontend"
               and batch17["environment"]["compose_project"] == project, "Invalid isolated project ancestry")
        compose = ["docker", "compose", "-p", project, "-f", "phase0/compose.yaml"]
        backend = f"{project}-backend-1"
        env.update(COMPOSE_PROJECT_NAME=project, ERP_EXPANSION_BATCH7_CONTAINER=backend)
        evidence["environment"].update(compose_project=project, site=initial["site"], image=initial["image"])
        evidence["environment"]["docker_engine"] = run("docker-engine", ["docker", "info", "--format", "{{.ServerVersion}}"])
        evidence["environment"]["compose_version"] = run("compose-version", ["docker", "compose", "version"])
        volumes = sorted(run("source-volumes", ["docker", "volume", "ls", "--filter",
                             f"label=com.docker.compose.project={project}", "--format", "{{.Name}}"]).splitlines())
        expect(volumes == sorted(initial["volumes"]), "Existing volumes differ from Batch 1")
        evidence["environment"]["volumes"] = volumes
        owner = run("source-project-root", ["docker", "inspect", "-f",
                    '{{index .Config.Labels "com.docker.compose.project.working_dir"}}', backend])
        expect(Path(owner).resolve() == root / "phase0", "Existing site is attached to a different source checkout")
        binding = run("source-port", [*compose, "port", "frontend", "8080"])
        port = re.fullmatch(r"127\.0\.0\.1:([0-9]+)", binding)
        expect(port and port[1] != "8080", "Expected isolated, non-8080 loopback binding")
        base = f"http://{binding}"
        env.update(PHASE0_BASE_URL=base, PHASE0_CHECK_PORT=port[1])
        evidence["environment"].update(base_url=base, prior_base_url=batch17["environment"]["base_url"])
        origins = ("ERP_EXPANSION_REALTIME_ORIGIN", "ERP_EXPANSION_COMMERCE_ORIGIN")
        current = [run(f"current-origin-{index}", ["docker", "exec", backend, "printenv", key])
                   for index, key in enumerate(origins, 1)]
        if current != [base, base]:
            env.update({key: base for key in origins})
            env["ERP_EXPANSION_IMAGE_TAG"] = project.replace("_", "-")
            env["ERP_EXPANSION_MOCK_ORDER_SECRET"] = run(
                "preserve-existing-mock-signer", ["docker", "exec", backend, "printenv",
                                                  "ERP_EXPANSION_MOCK_ORDER_SECRET"], capture_only=True)
            expect(bool(env["ERP_EXPANSION_MOCK_ORDER_SECRET"]), "Existing synthetic mock signer is missing")
            overlays = ["phase0/compose.zh.yaml", "phase0/compose.workbench.yaml",
                        *(f"phase0/expansion/compose.batch-{n}.yaml" for n in (1, 3, 4, 7, 8, 9, 15))]
            full = [*compose, *(arg for path in overlays for arg in ("-f", path))]
            run("rebind-backend-origins", [*full, "up", "-d", "--no-deps", "--no-build",
                                           "--force-recreate", "backend"])
            del env["ERP_EXPANSION_MOCK_ORDER_SECRET"]
            evidence["environment"]["origin_rebound"] = True
        run("reload-frontend-upstream", [*compose, "exec", "-T", "frontend", "nginx", "-s", "reload"])
        run("clear-source-site-cache", [*compose, "exec", "-T", "backend", "bench", "--site",
                                       initial["site"], "clear-cache"])
        run("wait-native-ping", ["curl", "--fail", "--silent", "--show-error", "--retry", "12",
                                 "--retry-all-errors", "--retry-delay", "1", f"{base}/api/method/ping"])
        health = run("site-health", ["./scripts/phase0-check.sh"])
        evidence["environment"]["apps"] = health.splitlines()[:-1]

        checks = (
            ("w6", "phase0-validate-w6-adapter.py", (), 10),
            ("native-reporting-and-bilingual-print", "phase0-validate-reporting.py", (),
             "Native stock, trade, AR/AP and GL facts, cancellation and zh/en print previews"),
            ("native-report-access", "phase0-validate-output.py", ("--reports-only",),
             "Seven R1 native reports and cross-company deny-or-empty checks"),
            ("expansion-native-reports", "validate-expansion-reports.py", ("native",),
             "Scope, permission revocation, export/drill-down and factual parity"),
            ("native-language-and-access", "phase0-validate-access.py", (),
             "Simplified Chinese site and five role sessions, allow/deny, approval, cancellation and audit"),
            ("native-workbench-access", "phase0-validate-workbench.py", (),
             "Guest denied and nine job-role views scoped to authorized records"),
            ("native-realtime", "validate-expansion-realtime.py", ("native",),
             "Native commit after subscription, rollback, scoped denial and resumed polling"),
        )
        for name, script, arguments, cases in checks:
            output = run(name, [python, f"scripts/{script}", *arguments], cases)
            if name == "w6":
                expect("ALL W6 ADAPTER CHECKS PASSED" in output, "W6 success summary missing")
            if name == "native-report-access":
                evidence["checks"][-1]["results"] = json.loads(output.splitlines()[-1])
            if name in ("expansion-native-reports", "native-realtime"):
                result = json.loads(output)
                evidence["checks"][-1].update(cases=result["cases"], differences=result["differences"])
            if name in ("native-reporting-and-bilingual-print", "native-language-and-access"):
                summary = next(line[9:] for line in output.splitlines() if line.startswith("EVIDENCE "))
                result = json.loads(summary)
                fields = (("interfaces", "print_previews") if name == "native-reporting-and-bilingual-print"
                          else ("site_language", "resolved_session_languages", "workflows"))
                evidence["checks"][-1]["results"] = {key: result[key] for key in fields}
            if name == "native-workbench-access":
                evidence["checks"][-1]["results"] = output.splitlines()
        screenshots = private / "screenshots"
        screenshots.mkdir()
        browser = run("b2b-browser-language-permissions", [
            "node", "scripts/validate-expansion-batch15-browser.js", "--native-url", base,
            "--python", python, "--screenshots-dir", str(screenshots),
        ])
        browser_record = json.loads(browser)
        evidence["checks"][-1]["cases"] = browser_record["cases"]
        evidence["checks"][-1]["results"] = {
            key: browser_record[key] for key in ("browser", "bilingual", "viewports", "native_boundary_deltas")
        }
        run("worktree-whitespace", ["git", "diff", "--check"])
        run("index-whitespace", ["git", "diff", "--cached", "--check"])
        evidence["gate"]["exit_code"] = 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        evidence["error"] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print(f"Batch 18 failed. {evidence['error']}. Private logs: {private}", file=sys.stderr)
    finally:
        evidence["gate"]["duration_seconds"] = round(time.monotonic() - started, 3)
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence(evidence)
    if evidence["gate"]["exit_code"] == 0:
        print(f"Batch 18 passed. Private logs: {private}")
    return evidence["gate"]["exit_code"]
