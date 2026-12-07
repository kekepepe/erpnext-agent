"""Private artifacts and queued batch state for statement conversion."""

import csv
import hashlib
import json
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import InvalidOperation
from io import StringIO
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import frappe
from werkzeug.utils import send_file

from hardware_erp import business_api as api

from .profiles import ALLOWED_ROLES, REVIEW_ROLES, SAFE_ID, SAFE_NAME, validate_profile
from .statement import MAX_EXPANDED, MAX_PDF, MAX_PDFS, MAX_REQUEST, MAX_XLSX, open_xlsx, parse_statement, pdf_uploads
from .validator import STATUSES, convert, outside_items, prepare
from .xlsx_renderer import render

BATCH = "hardware_erp_stmt_batch"
ITEM = "hardware_erp_stmt_batch_item"
PROFILE = "hardware_erp_stmt_profile"
DOCTITLE = "Statement Invoice"
BATCH_ID = re.compile(r"SI-\d{8}-[a-f0-9]{32}")
ACTIVE = {"queued", "running"}
ITEM_FIELDS = ("sort_order", "statement_sequence", "po_no", "pdf_filename", "invoice_no", "output_filename", "vessel",
               "line_count", "pdf_total", "statement_total", "xlsx_total", "status", "dual_verify_status", "notes")


def rows(query, values=()):
    return frappe.db.sql(query, values, as_dict=True)


def error(status, code, zh, en):
    raise api.ApiError(status, code, en if api._request_is_english() else zh)


def invalid():
    error(422, "STATEMENT_INVALID", "请核对上传文件和批次参数。", "Check the uploaded files and batch settings.")


def missing():
    error(404, "STATEMENT_NOT_FOUND", "找不到批次或文件。", "The batch or file could not be found.")


def deny():
    error(403, "STATEMENT_FORBIDDEN", "当前岗位无权执行此操作。", "Your role cannot perform this action.")


def busy():
    error(409, "STATEMENT_BUSY", "批次正在处理，请稍后重试。", "This batch is processing. Try again later.")


def root():
    private = Path(frappe.get_site_path("private", "files")).resolve()
    path = private / "statement_invoice"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("invalid statement root")
    return path


def artifact(relative, namespace):
    private = root()
    base = private / namespace
    path = private / relative
    if base.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
        raise ValueError("invalid artifact path")
    return path.resolve()


def write(relative, namespace, data):
    path = artifact(relative, namespace)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_dump(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def check_request():
    size = frappe.request.content_length
    if size is None or size > MAX_REQUEST or frappe.request.mimetype != "multipart/form-data":
        invalid()


def upload(field, limit=MAX_XLSX, required=True):
    files = frappe.request.files.getlist(field)
    if not files and not required:
        return None
    if len(files) != 1:
        invalid()
    data = files[0].stream.read(limit + 1)
    if not data or len(data) > limit:
        invalid()
    return data


def pdf_input():
    files = frappe.request.files.getlist("pdfs")
    if not 1 <= len(files) <= MAX_PDFS:
        invalid()
    if any(not f.filename for f in files):
        invalid()
    if len(files) != 1 and any(f.filename.lower().endswith(".zip") for f in files):
        invalid()
    payload = [(f.filename, f.stream.read((MAX_REQUEST if f.filename.lower().endswith(".zip") else MAX_PDF) + 1))
               for f in files]
    if sum(len(content) for _, content in payload) > MAX_REQUEST:
        invalid()
    return pdf_uploads(payload)


def profile_list(full=False):
    output = []
    for row in rows(f"SELECT * FROM {PROFILE}" + ("" if full else " WHERE is_active=1") + " ORDER BY profile_id"):
        option = dict(profileId=row.profile_id, name=row.name, nameEn=row.name_en,
                      hasTemplate=bool(row.template_file_rel), isActive=bool(row.is_active))
        if full:
            option["config"] = json.loads(row.config_json)
        output.append(option)
    return output


def verify_template(data, profile):
    from .models import Line, Order, money

    amount = money("1.00")
    example = Line("1.00", "Sample", amount, "EA", amount, amount)
    book = open_xlsx(data)
    try:
        if any(cell.data_type in ("f", "e") for sheet in book for cell in sheet._cells.values()):
            raise ValueError("template contains formulas or errors")
    finally:
        book.close()
    render(data, Order("sample", "Sample", amount, amount, (example,)), "20990101", "1", profile)


def save_profile(operator):
    check_request()
    raw = frappe.request.form.get("config", "")
    if len(raw.encode("utf-8")) > api.MAX_BODY_BYTES:
        invalid()
    profile = validate_profile(json.loads(raw))
    profile_id = profile["profileId"]
    data = upload("template", required=False)
    active = boolean("isActive", True)
    # Seed the row to serialize concurrent first-time edits as well as updates.
    frappe.db.sql(f"""INSERT IGNORE INTO {PROFILE} (profile_id, name, name_en, config_json, updated_by, updated_at)
        VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6))""",
        (profile_id, profile["name"], profile["nameEn"], json_dump(profile), operator))
    previous = rows(f"SELECT template_file_rel, template_sha256 FROM {PROFILE} WHERE profile_id=%s FOR UPDATE",
                    (profile_id,))[0]
    relative, checksum = previous.template_file_rel, previous.template_sha256
    if data is not None:
        verify_template(data, profile)
        relative = f"templates/{uuid4().hex}.xlsx"
        write(relative, "templates", data)
        frappe.db.after_rollback.add(lambda: artifact(relative, "templates").unlink(missing_ok=True))
        if previous.template_file_rel:
            frappe.db.after_commit.add(lambda: artifact(previous.template_file_rel, "templates").unlink(missing_ok=True))
        checksum = digest(data)
    elif relative:
        verify_template(artifact(relative, "templates").read_bytes(), profile)
    frappe.db.sql(f"""UPDATE {PROFILE} SET name=%s, name_en=%s, config_json=%s, template_file_rel=%s,
        template_sha256=%s, is_active=%s, updated_by=%s, updated_at=UTC_TIMESTAMP(6) WHERE profile_id=%s""",
        (profile["name"], profile["nameEn"], json_dump(profile), relative, checksum, active, operator, profile_id))
    return {"profileId": profile_id}


def boolean(field, default):
    value = frappe.request.form.get(field)
    if value is None:
        return default
    if value not in {"true", "false", "1", "0"}:
        invalid()
    return value in {"true", "1"}


def batch_for(operator, roles, batch_id, *, mutate=False):
    suffix = " FOR UPDATE" if mutate else ""
    matches = rows(f"SELECT * FROM {BATCH} WHERE batch_id=%s{suffix}", (batch_id,))
    if not matches:
        missing()
    batch = matches[0]
    permitted = {"System Manager"} if mutate else REVIEW_ROLES
    if operator != batch.created_by and not permitted.intersection(roles):
        missing()
    return batch


def batch_view(batch, operator, roles):
    return dict(batchId=batch.batch_id, profileId=batch.profile_id, invoiceDate=batch.invoice_date,
                batchTag=batch.batch_tag, status=batch.status, progressStage=batch.progress_stage,
                progressDone=batch.progress_done, progressTotal=batch.progress_total,
                summary=json.loads(batch.summary_json or "{}"), error=batch.error_message,
                zipReady=bool(batch.zip_file_rel), canChange=(operator == batch.created_by or "System Manager" in roles),
                createdAt=str(batch.created_at), finishedAt=str(batch.finished_at) if batch.finished_at else None)


def page_parameters():
    try:
        page = int(frappe.request.args.get("page", "1"))
        size = int(frappe.request.args.get("pageSize", "50"))
    except ValueError:
        invalid()
    if not 1 <= page <= 10000 or not 1 <= size <= 200:
        invalid()
    return size, (page - 1) * size


def list_batches(operator, roles):
    size, offset = page_parameters()
    condition, params = ("", ()) if roles.intersection(REVIEW_ROLES) else ("WHERE created_by=%s", (operator,))
    matches = rows(f"SELECT * FROM {BATCH} {condition} ORDER BY created_at DESC, batch_id DESC LIMIT %s OFFSET %s",
                   params + (size + 1, offset))
    return dict(batches=[batch_view(row, operator, roles) for row in matches[:size]], hasMore=len(matches) > size)


def public_item(row):
    item = {name: row.get(name) for name in ITEM_FIELDS}
    item["notes"] = json.loads(item["notes"])
    for key in ("pdf_total", "statement_total", "xlsx_total"):
        if item[key] is not None:
            item[key] = str(item[key])
    return item


def detail(batch, operator, roles):
    size, offset = page_parameters()
    params = [batch.batch_id]
    clauses = ["batch_id=%s"]
    status = frappe.request.args.get("status")
    query = frappe.request.args.get("q", "").strip()
    if len(query) > 120 or status and status not in STATUSES:
        invalid()
    if status:
        clauses.append("status=%s")
        params.append(status)
    if query:
        clauses.append("(LOCATE(%s, po_no)>0 OR LOCATE(%s, vessel)>0 OR LOCATE(%s, invoice_no)>0)")
        params.extend([query] * 3)
    where = " AND ".join(clauses)
    matches = rows(f"SELECT * FROM {ITEM} WHERE {where} ORDER BY sort_order, id LIMIT %s OFFSET %s",
                   (*params, size + 1, offset))
    return dict(batch_view(batch, operator, roles), items=[public_item(row) for row in matches[:size]],
                hasMore=len(matches) > size)


def parse_create():
    form = frappe.request.form
    prefix, tag, date, profile = (form.get(key, "") for key in ("invoicePrefix", "batchTag", "invoiceDate", "profileId"))
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", prefix) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", tag):
        invalid()
    if not re.fullmatch(r"\d{8}", date) or not SAFE_ID.fullmatch(profile):
        invalid()
    datetime.strptime(date, "%Y%m%d")
    dual = boolean("enableDualVerify", bool(shutil.which("pdftotext")))
    skip = boolean("skipExisting", True)
    statement = upload("statement")
    template = upload("template", required=False)
    meta = dict(prefix=prefix, tag=tag, date=date, profile=profile, dual=dual, skip=skip,
                statement=digest(statement), template=digest(template) if template else None)
    return meta, statement, template


@contextmanager
def idempotency(operator, operation, target, key):
    if not api.IDEMPOTENCY_KEY_RE.fullmatch(key):
        error(400, "STATEMENT_KEY", "缺少有效的请求标识。", "A valid request identifier is required.")
    lock = api._idempotency_lock_name(operator, operation, target, key)
    if frappe.db.sql("SELECT GET_LOCK(%s, 10)", (lock,))[0][0] != 1:
        busy()
    try:
        frappe.db.rollback()
        yield
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock,))


def add_sources(batch_id, generation, files, existing):
    combined = dict(existing)
    for key, (name, content) in files.items():
        checksum = digest(content)
        relative = f"{batch_id}/inputs/{generation}/{len(combined)}-{uuid4().hex}.pdf"
        write(relative, batch_id, content)
        combined[key] = dict(name=name, path=relative, sha=checksum, size=len(content))
    if len(combined) > MAX_PDFS or sum(v["size"] for v in combined.values()) > MAX_EXPANDED:
        invalid()
    return combined


def queue(batch_id, generation):
    frappe.enqueue("hardware_erp.statement_invoice.service.run_batch", queue="long", timeout=3600,
                   enqueue_after_commit=True, batch_id=batch_id, generation=generation)


def create_batch(operator, files, meta, statement, template):
    profiles = rows(f"SELECT * FROM {PROFILE} WHERE profile_id=%s AND is_active=1 LOCK IN SHARE MODE", (meta["profile"],))
    if not profiles:
        invalid()
    selected = profiles[0]
    profile = json.loads(selected.config_json)
    if template is None:
        if not selected.template_file_rel:
            invalid()
        template = artifact(selected.template_file_rel, "templates").read_bytes()
        if digest(template) != selected.template_sha256:
            invalid()
    verify_template(template, profile)
    entries, _ = parse_statement(statement, profile)
    prepare(entries, files.values(), profile, meta["prefix"], meta["tag"])
    now = datetime.now(timezone.utc)
    batch_id = f"SI-{now:%Y%m%d}-{uuid4().hex}"
    generation = uuid4().hex
    directory = root() / batch_id
    directory.mkdir(mode=0o700)
    frappe.db.after_rollback.add(lambda: shutil.rmtree(directory, ignore_errors=True))
    statement_rel, template_rel = f"{batch_id}/statement.xlsx", f"{batch_id}/template.xlsx"
    write(statement_rel, batch_id, statement)
    write(template_rel, batch_id, template)
    manifest = add_sources(batch_id, generation, files, {})
    frappe.db.sql(f"""INSERT INTO {BATCH} (batch_id, profile_id, profile_json, pdf_manifest_json, generation,
        invoice_prefix, invoice_date, batch_tag, enable_dual_verify, skip_existing, status, progress_stage,
        statement_file_rel, template_file_rel, created_by, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued','queued',%s,%s,%s,UTC_TIMESTAMP(6))""",
        (batch_id, selected.profile_id, selected.config_json, json_dump(manifest), generation,
         meta["prefix"], meta["date"], meta["tag"], meta["dual"], meta["skip"], statement_rel, template_rel, operator))
    queue(batch_id, generation)
    return batch_id


def rerun(operator, roles, batch_id, files, skip):
    batch = batch_for(operator, roles, batch_id, mutate=True)
    if batch.status in ACTIVE:
        busy()
    generation = uuid4().hex
    old_inputs = json.loads(batch.pdf_manifest_json)
    directory = artifact(f"{batch_id}/inputs/{generation}", batch_id)
    frappe.db.after_rollback.add(lambda: shutil.rmtree(directory, ignore_errors=True))
    manifest = add_sources(batch_id, generation, files, old_inputs)

    def cleanup_replaced():
        for key in files.keys() & old_inputs.keys():
            artifact(old_inputs[key]["path"], batch_id).unlink(missing_ok=True)

    frappe.db.after_commit.add(cleanup_replaced)
    frappe.db.sql(f"""UPDATE {BATCH} SET pdf_manifest_json=%s, generation=%s, skip_existing=%s,
        status='queued', progress_stage='queued', progress_done=0, progress_total=0, error_message=NULL,
        progress_at=UTC_TIMESTAMP(6),
        finished_at=NULL WHERE batch_id=%s""", (json_dump(manifest), generation, batch.skip_existing if skip is None else skip, batch_id))
    queue(batch_id, generation)
    return batch_id


def remove(batch):
    if batch.status in ACTIVE:
        busy()
    frappe.db.sql(f"DELETE FROM {ITEM} WHERE batch_id=%s", (batch.batch_id,))
    frappe.db.sql(f"DELETE FROM {BATCH} WHERE batch_id=%s", (batch.batch_id,))
    directory = artifact(batch.batch_id, batch.batch_id)
    frappe.db.after_commit.add(lambda: shutil.rmtree(directory, ignore_errors=True))


def expire_batches():
    # Recover abandoned queue/job state after the configured job timeout,
    # even if a worker exited before its exception handler could run.
    frappe.db.sql(f"""UPDATE {BATCH} SET status='failed', progress_stage='failed',
        error_message='CONVERSION_FAILED', finished_at=UTC_TIMESTAMP(6)
        WHERE status IN ('queued', 'running') AND progress_at < UTC_TIMESTAMP(6) - INTERVAL 2 HOUR""")
    expired = rows(f"""SELECT * FROM {BATCH} WHERE finished_at < UTC_TIMESTAMP(6) - INTERVAL 30 DAY
        ORDER BY finished_at LIMIT 100 FOR UPDATE""")
    for batch in expired:
        remove(batch)
        api._record_audit("Administrator", "statement_expire", DOCTITLE, batch.batch_id, 200, "EXPIRED")


def download(batch, output):
    if output is None:
        path, name = batch.zip_file_rel, f"{batch.batch_id}.zip"
        mime = "application/zip"
    else:
        if not SAFE_NAME.fullmatch(output) or not output.endswith(".xlsx"):
            missing()
        matches = rows(f"SELECT output_file_rel FROM {ITEM} WHERE batch_id=%s AND output_filename=%s",
                       (batch.batch_id, output))
        path = matches[0].output_file_rel if matches else None
        name, mime = output, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if path and Path(path).name != output:
            missing()
    if not path:
        missing()
    try:
        stream = artifact(path, batch.batch_id).open("rb")
    except (FileNotFoundError, ValueError):
        missing()
    response = send_file(stream, frappe.request.environ, mimetype=mime,
                         as_attachment=True, download_name=name, conditional=False)
    response.content_length = stream.seek(0, 2)
    stream.seek(0)
    response.headers.update({"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
    return response


def write_batch(operator, roles, operation, target):
    check_request()
    files = pdf_input()
    meta, statement, template = parse_create() if operation == "statement_create" else (
        {"skip": boolean("skipExisting", None)}, None, None)
    request_digest = api.canonical_digest({"parameters": meta, "pdfs": sorted((name, digest(data))
                                          for name, data in files.values())})
    key = frappe.get_request_header("Idempotency-Key") or ""
    with idempotency(operator, operation, target, key):
        existing = api._lookup_idempotency(operator, operation, target, key)
        if existing:
            if existing.request_digest != request_digest:
                error(409, "STATEMENT_KEY_CONFLICT", "请求标识已用于其他内容。", "The request identifier is already in use.")
            return api._json_response(int(existing.response_status), json.loads(existing.response_json))
        if statement is not None:
            batch_id = create_batch(operator, files, meta, statement, template)
        else:
            batch_id = rerun(operator, roles, target, files, meta["skip"])
        payload = {"data": {"batchId": batch_id}}
        api._insert_idempotency(operator, operation, target, key, request_digest, 202, payload)
        api._record_audit(operator, operation, DOCTITLE, batch_id, 202, "QUEUED")
        frappe.db.commit()
        return api._json_response(202, payload)


def dispatch(method, path, operator, roles):
    if not ALLOWED_ROLES.intersection(roles):
        deny()
    parts = path.split("/")
    try:
        if parts == ["options"] and method == "GET":
            data = dict(profiles=profile_list(), canManageProfiles="System Manager" in roles,
                        pdftotextAvailable=bool(shutil.which("pdftotext")), maxUploadBytes=MAX_REQUEST,
                        maxPdfBytes=MAX_PDF, maxXlsxBytes=MAX_XLSX, maxPdfs=MAX_PDFS)
        elif parts == ["profiles"] and method in {"GET", "PUT"}:
            if "System Manager" not in roles:
                deny()
            if method == "PUT":
                data = save_profile(operator)
                api._record_audit(operator, "statement_profile", DOCTITLE, data["profileId"], 200, "OK")
            else:
                data = profile_list(full=True)
        elif parts == ["batches"] and method in {"GET", "POST"}:
            if method == "POST":
                return write_batch(operator, roles, "statement_create", "")
            data = list_batches(operator, roles)
        elif len(parts) >= 2 and parts[0] == "batches" and BATCH_ID.fullmatch(parts[1]):
            batch_id, action = parts[1], parts[2:]
            if method == "POST" and action == ["rerun"]:
                return write_batch(operator, roles, "statement_rerun", batch_id)
            batch = batch_for(operator, roles, batch_id, mutate=method == "DELETE")
            if method == "GET" and not action:
                data = detail(batch, operator, roles)
            elif method == "GET" and action == ["download", "zip"]:
                return download(batch, None)
            elif method == "GET" and action == ["download", "report"]:
                if not batch.zip_file_rel:
                    missing()
                from werkzeug.wrappers import Response

                items = rows(f"SELECT * FROM {ITEM} WHERE batch_id=%s ORDER BY sort_order, id", (batch_id,))
                return Response(csv_text(map(public_item, items), ITEM_FIELDS), mimetype="text/csv",
                                headers={"Content-Disposition": "attachment; filename=results.csv",
                                         "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
            elif method == "GET" and len(action) == 3 and action[:2] == ["download", "file"]:
                return download(batch, action[2])
            elif method == "DELETE" and not action:
                remove(batch)
                api._record_audit(operator, "statement_delete", DOCTITLE, batch_id, 200, "OK")
                data = dict(batchId=batch_id)
            else:
                missing()
        else:
            missing()
        return api._json_response(200, {"data": data})
    except (ValueError, BadZipFile, InvalidOperation, TypeError, KeyError, OverflowError):
        invalid()


def progress(batch_id, stage, done=0, total=0):
    frappe.db.sql(f"UPDATE {BATCH} SET progress_stage=%s, progress_done=%s, progress_total=%s, progress_at=UTC_TIMESTAMP(6) WHERE batch_id=%s",
                  (stage, done, total, batch_id))
    frappe.db.commit()


def csv_text(records, fields):
    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        safe = {}
        for field in fields:
            value = record.get(field)
            if isinstance(value, list):
                value = " | ".join(value)
            if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
                value = "'" + value
            safe[field] = value
        writer.writerow(safe)
    return buffer.getvalue().encode("utf-8-sig")


def package(directory, results, differences, enabled):
    with ZipFile(directory / "result.zip", "x", compression=ZIP_DEFLATED) as archive:
        for item in results:
            if item.get("output_file_rel"):
                archive.write(directory / item["output_filename"], item["output_filename"])
        archive.writestr("results.csv", csv_text(results, ITEM_FIELDS))
        for status, filename in (("MISSING_PDF", "missing_pdfs.csv"),
                                 ("SKIPPED_NOT_IN_STATEMENT", "outside_statement.csv")):
            archive.writestr(filename, csv_text((row for row in results if row["status"] == status), ITEM_FIELDS))
        if enabled:
            archive.writestr("audit_report.json", json_dump(differences))
            archive.writestr("audit_results.csv", csv_text(differences, ("invoice", "row", "field", "pdf", "xlsx", "reason")))


def store_results(batch_id, results):
    frappe.db.sql(f"DELETE FROM {ITEM} WHERE batch_id=%s", (batch_id,))
    fields = ITEM_FIELDS + ("output_file_rel", "source_sha256", "output_sha256", "dual_json")
    columns = ", ".join(fields)
    placeholders = ",".join(["%s"] * (len(fields) + 1))
    for item in results:
        values = tuple(json_dump(item.get(field, [])) if field in ("notes", "dual_json") else item.get(field)
                       for field in fields)
        frappe.db.sql(f"INSERT INTO {ITEM} (batch_id, {columns}) VALUES ({placeholders})",
                      (batch_id, *values))


def process(batch, directory):
    batch_id = batch.batch_id
    progress(batch_id, "statement")
    profile = json.loads(batch.profile_json)
    manifest = json.loads(batch.pdf_manifest_json)
    template = artifact(batch.template_file_rel, batch_id).read_bytes()
    entries, blanks = parse_statement(artifact(batch.statement_file_rel, batch_id).read_bytes(), profile)
    sources = [(file["name"], file) for file in manifest.values()]
    plan = prepare(entries, sources, profile, batch.invoice_prefix, batch.batch_tag)
    old = {row.invoice_no: row for row in rows(f"SELECT * FROM {ITEM} WHERE batch_id=%s AND status='OK'",
                                              (batch_id,))} if batch.skip_existing else {}
    verify = bool(batch.enable_dual_verify)
    results, differences = [], []
    reused = 0
    progress(batch_id, "orders", 0, len(plan))
    for index, (entry, name, invoice, matches) in enumerate(plan, 1):
        checksum = matches[0][1]["sha"] if len(matches) == 1 else None
        previous = old.get(invoice)
        data = None
        if (previous and checksum and previous.source_sha256 == checksum and previous.output_file_rel
                and (not verify or previous.dual_verify_status == "PASSED" or not shutil.which("pdftotext"))):
            try:
                candidate = artifact(previous.output_file_rel, batch_id).read_bytes()
            except FileNotFoundError:
                pass
            else:
                if digest(candidate) == previous.output_sha256:
                    data = candidate
                    item = public_item(previous)
                    reused += 1
        if data is None:
            inputs = [(label, artifact(meta["path"], batch_id).read_bytes()) for label, meta in matches] if len(matches) == 1 else matches
            item, data, audit = convert(entry, name, invoice, inputs, template, profile, batch.invoice_date, verify)
            differences.extend(dict(diff, invoice=invoice) for diff in audit)
            item["dual_json"] = audit
        if data is not None:
            relative = f"{batch_id}/outputs/{batch.generation}/{name}"
            write(relative, batch_id, data)
            item["output_file_rel"] = relative
            item["output_sha256"] = digest(data)
        item["source_sha256"] = checksum
        results.append(item)
        progress(batch_id, "orders", index, len(plan))
    results.extend(outside_items(entries, sources, profile))
    progress(batch_id, "package", len(plan), len(plan))
    package(directory, results, differences, verify)
    summary = {status: sum(item["status"] == status for item in results) for status in STATUSES}
    summary.update(total=len(results), blankSequences=blanks, dualDifferences=len(differences), reused=reused,
                   dualUnavailable=verify and not bool(shutil.which("pdftotext")))
    store_results(batch_id, results)
    frappe.db.sql(f"""UPDATE {BATCH} SET zip_file_rel=%s, summary_json=%s, progress_stage='complete',
        status=%s, finished_at=UTC_TIMESTAMP(6) WHERE batch_id=%s""",
        (f"{batch_id}/outputs/{batch.generation}/result.zip", json_dump(summary),
         "completed" if summary["OK"] == len(results) else "completed_with_warnings", batch_id))
    result = "COMPLETED" if summary["OK"] == len(results) else "COMPLETED_WITH_WARNINGS"
    api._record_audit(batch.created_by, "statement_convert", DOCTITLE, batch_id, 200, result)
    frappe.db.commit()


def run_batch(batch_id, generation):
    matches = rows(f"SELECT * FROM {BATCH} WHERE batch_id=%s FOR UPDATE", (batch_id,))
    if not matches or matches[0].generation != generation or matches[0].status != "queued":
        return
    batch = matches[0]
    frappe.db.sql(f"UPDATE {BATCH} SET status='running', progress_at=UTC_TIMESTAMP(6) WHERE batch_id=%s", (batch_id,))
    directory = artifact(f"{batch_id}/outputs/{generation}", batch_id)
    try:
        directory.mkdir(mode=0o700, parents=True)
        process(batch, directory)
    except Exception:
        frappe.db.rollback()
        shutil.rmtree(directory, ignore_errors=True)
        frappe.db.sql(f"""UPDATE {BATCH} SET status='failed', progress_stage='failed',
            error_message='CONVERSION_FAILED', finished_at=UTC_TIMESTAMP(6) WHERE batch_id=%s AND generation=%s""",
            (batch_id, generation))
        api._record_audit(batch.created_by, "statement_convert", DOCTITLE, batch_id, 500, "CONVERSION_FAILED")
        frappe.db.commit()
    else:
        if batch.zip_file_rel:
            previous = artifact(batch.zip_file_rel, batch_id).parent
            if previous != directory:
                shutil.rmtree(previous, ignore_errors=True)


def normalize_csrf_response(request, response):
    route = request.headers.get("X-Business-API-Route", "")
    if (response.status_code == 400 and route.strip("/").partition("/")[0] == "statement-invoices"
            and (response.get_json(silent=True) or {}).get("exc_type") == "CSRFTokenError"):
        message = ("The session security token is missing or invalid." if api._request_is_english()
                   else "缺少或无效的会话安全令牌。")
        clean = api._json_response(403, {"error": {"code": "CSRF_REQUIRED", "message": message, "issues": []}})
        response.status_code = clean.status_code
        response.set_data(clean.get_data())
        response.headers.update(clean.headers)
        api._record_audit(frappe.session.user, "statement_write", DOCTITLE, "", 403, "CSRF_REQUIRED", commit=True)
