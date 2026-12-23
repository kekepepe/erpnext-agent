"""Server-bound session, attachment and replay access. Only the Agent SQLite store is used."""

import io
import json
import re
import uuid
import zipfile
from datetime import datetime, timezone

from ..auth import get_current_actor_context
from ..erp.port import ErpAdapterError
from ..workflows.doc_preview import collect_document_files
from .audit import sanitized
from .permissions import evaluate_effective_permissions, require_tool
from .registry import PURCHASE, SALES


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def invalid(message):
    raise ErpAdapterError(422, "INVALID_INPUT", message)


def forbidden():
    raise ErpAdapterError(403, "SESSION_FORBIDDEN", "无权访问此会话或其资料。")


def clean_context(value):
    if not value:
        return None
    if not isinstance(value, dict):
        invalid("页面引用格式错误。")
    name = value.get("docname") or value.get("docName") or value.get("docId")
    kind = value.get("doctype") or value.get("docType")
    if not name or not kind:
        return None
    if not all(isinstance(v, str) and len(v) <= 140 and not re.search(r"[/\\\r\n]|\.\.", v)
               for v in (kind, name)):
        invalid("单据引用无效。")
    return {"docType": sanitized(kind), "docId": sanitized(name), "doctype": sanitized(kind), "docname": sanitized(name),
            "isDirty": bool(value.get("isDirty") or value.get("dirty") or value.get("isNew"))}


def revise(detail, body, *, patch=False):
    if "constraints" in body and not isinstance(body["constraints"], dict):
        invalid("会话限制格式错误。")
    if "title" in body:
        detail["title"] = str(sanitized(body["title"]))[:100]
    if body.get("readOnly") is True or (body.get("constraints") or {}).get("readOnly") is True:
        detail["constraints"]["readOnly"] = True
    if "pageContext" in body or "activeDocRef" in body:
        doc = clean_context(body.get("pageContext") or body.get("activeDocRef"))
        old = detail.get("activeDocRef")
        if doc and old and (doc["docId"], doc["docType"]) != (old["docId"], old["docType"]):
            detail["contextConflict"] = doc
        elif doc:
            detail.update(activeDocRef=doc, contextConflict=None)
        elif patch and "activeDocRef" in body and body["activeDocRef"] is None:
            detail.update(activeDocRef=None, contextConflict=None)
    if "selectedRowIds" in body:
        ids = body["selectedRowIds"]
        if not isinstance(ids, list) or not all(isinstance(i, str) and re.fullmatch(r"row_\d+", i) for i in ids):
            invalid("请选择本会话中的有效行。")
        detail["selectedRowIds"] = ids


def access_snapshot(actor, permissions):
    return {"roles": sorted(actor["canonicalRoles"]), "scopes": permissions["scopes"],
            "blocked": permissions["blockedFields"],
            "tools": [t["toolId"] for t in permissions["tools"] if t["enabledInBatch"] and t["permitted"] and not t["requireExtraConfirm"]]}


class Sessions:
    def __init__(self, store, erp, resolver, site, company=None, data_dir=None, export_dir=None):
        self.export_dir = export_dir or store.db_path.parent / "exports"
        self.data_dir = data_dir or store.db_path.parent
        self.store, self.erp, self.resolver = store, erp, resolver
        self.actor = get_current_actor_context()
        self.site = self.actor["authMode"] + ":" + site
        self.owner = self.actor["operator"]
        self.company = company
        self.kw = {"operator": self.owner, "role": self.actor["role"]}

    def permissions(self, fresh=False):
        actor = self.actor
        if fresh and actor["authMode"] == "erpnext_session":
            actor = self.resolver.resolve(cookie_header=actor["_cookieHeader"])
            if actor["operator"] != self.owner or set(actor["canonicalRoles"]) != set(self.actor["canonicalRoles"]):
                forbidden()
        perms = evaluate_effective_permissions(actor, self.store, {"readOnly": True})
        require_tool(perms, "get_context")
        return perms

    def create(self, body):
        perms = self.permissions()
        companies = perms["scopes"]["companies"]
        company = body.get("companyId") or self.company or (companies[0] if companies else None)
        if company and not isinstance(company, str):
            invalid("公司编号无效。")
        if not company and self.erp.mode_name == "synthetic":
            company = self.erp.default_company_id
        if self.erp.mode_name == "erpnext" and companies is None:
            roles = set(self.actor["canonicalRoles"])
            if roles.intersection(SALES):
                opts = self.erp.get_quotation_options(**self.kw)
            else:
                kind = "purchase_order" if roles.intersection(PURCHASE) else "sales_order"
                opts = self.erp.get_order_options(**self.kw, order_type=kind)
            companies = [c["id"] for c in opts["companies"]]
            company = company or opts["defaults"]["companyId"]
        if not company or (self.company and self.company != company) or (companies is not None and company not in companies):
            forbidden()
        if companies is None:
            if self.erp.mode_name == "synthetic":
                if company != self.erp.default_company_id:
                    forbidden()

        sid, stamp = uid("session"), now_iso()
        detail = {"sessionId": sid, "id": sid, "title": "新会话", "ownerOperator": self.owner,
                  "companyId": company, "createdAt": stamp, "updatedAt": stamp,
                  "constraints": {"readOnly": False}, "activeDocRef": None, "contextConflict": None,
                  "selectedRowIds": [], "messages": [], "attachments": [], "workingQuote": None,
                  "lastRunId": None, "runs": [], "workingResult": None, "exports": [],
                  "workingDraft": None, "pendingConfirmation": None, "writeVerification": None}
        revise(detail, body)
        with self.store._connect() as conn:
            conn.execute("INSERT INTO agent_sessions VALUES (?,?,?,?,?,?,?)",
                         (sid, self.site, company, self.owner, json.dumps(access_snapshot(self.actor, perms)),
                          json.dumps(detail), stamp))
        return detail

    def _authorized(self, row, perms, *, projection=False):
        if not row:
            raise ErpAdapterError(404, "SESSION_NOT_FOUND", "会话不存在。")
        if (row["site_id"] != self.site or row["owner_operator"] != self.owner
                or self.company and self.company != row["company_id"]):
            forbidden()
        prior = json.loads(row["access_json"])
        current = access_snapshot(self.actor, perms)
        if (not set(prior["roles"]).issubset(current["roles"]) or prior["scopes"] != current["scopes"]
                or (not projection and set(current["blocked"]) - set(prior["blocked"]))
                or set(prior["tools"]) - set(current["tools"]) - {"export_file"}):
            forbidden()
        return json.loads(row["detail_json"])

    def get(self, sid, fresh=False):
        perms = self.permissions(fresh)
        with self.store._connect() as conn:
            row = conn.execute("SELECT * FROM agent_sessions WHERE session_id=?", (sid,)).fetchone()
        return self._authorized(row, perms)

    def list(self):
        perms = self.permissions()
        with self.store._connect() as conn:
            rows = conn.execute("SELECT * FROM agent_sessions WHERE site_id=? AND owner_operator=? "
                                "ORDER BY updated_at DESC", (self.site, self.owner)).fetchall()
        out = []
        for row in rows:
            try:
                detail = self._authorized(row, perms)
            except ErpAdapterError:
                continue
            out.append({k: detail[k] for k in ("sessionId", "id", "companyId", "title", "createdAt",
                                               "updatedAt", "constraints", "lastRunId", "activeDocRef")})
        return out

    @staticmethod
    def save(conn, detail):
        detail["updatedAt"] = now_iso()
        conn.execute("UPDATE agent_sessions SET detail_json=?,updated_at=? WHERE session_id=?",
                     (json.dumps(detail), detail["updatedAt"], detail["sessionId"]))

    def editable(self, conn, sid):
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM agent_runs WHERE session_id=? AND status='running'", (sid,)).fetchone():
            raise ErpAdapterError(409, "RUN_ACTIVE", "本会话仍在处理上一轮请求。")
        detail = self.get(sid)
        from .confirmations import invalidate
        invalidate(conn, detail)
        # Record newly granted access before storing results that may depend on it.
        conn.execute("UPDATE agent_sessions SET access_json=? WHERE session_id=?",
                     (json.dumps(access_snapshot(self.actor, self.permissions())), sid))
        return detail

    def patch(self, sid, body):
        self.get(sid)
        with self.store._connect() as conn:
            detail = self.editable(conn, sid)
            revise(detail, body, patch=True)
            self.save(conn, detail)
        return detail

    def delete(self, sid):
        """Delete an owner's local chat session and ephemeral artifacts. Never touches ERP docs, audits, or saved memories."""
        self.permissions(fresh=True)
        export_files_to_unlink = []
        with self.store._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM agent_sessions WHERE session_id=?", (sid,)).fetchone()
            if not row:
                raise ErpAdapterError(404, "SESSION_NOT_FOUND", "会话不存在。")
            if (row["site_id"] != self.site or row["owner_operator"] != self.owner
                    or (self.company and self.company != row["company_id"])):
                forbidden()
            active = conn.execute(
                "SELECT 1 FROM agent_runs WHERE session_id=? AND status IN ('queued','running') LIMIT 1",
                (sid,),
            ).fetchone()
            if active:
                raise ErpAdapterError(409, "SESSION_BUSY", "当前会话仍有任务正在运行，请先停止后再删除。")
            detail = json.loads(row["detail_json"])
            # Delete session-scoped ephemeral records in strict child-to-parent FK order
            conn.execute("DELETE FROM agent_confirmations WHERE session_id=?", (sid,))
            conn.execute(
                "DELETE FROM agent_run_events WHERE run_id IN (SELECT run_id FROM agent_runs WHERE session_id=?)",
                (sid,),
            )
            conn.execute("DELETE FROM agent_session_results WHERE session_id=?", (sid,))
            conn.execute("DELETE FROM agent_session_attachments WHERE session_id=?", (sid,))
            conn.execute("DELETE FROM agent_runs WHERE session_id=?", (sid,))
            exp_rows = conn.execute(
                "SELECT filename, scope_json FROM agent_export_files WHERE operator=?",
                (self.owner,),
            ).fetchall()
            for er in exp_rows:
                try:
                    sc = json.loads(er["scope_json"] or "{}")
                except ValueError:
                    sc = {}
                if sc.get("sessionId") == sid:
                    conn.execute("DELETE FROM agent_export_files WHERE filename=?", (er["filename"],))
                    export_files_to_unlink.append(er["filename"])
            conn.execute("DELETE FROM agent_sessions WHERE session_id=?", (sid,))

        export_root = self.export_dir.resolve()
        for fname in export_files_to_unlink:
            try:
                target = (self.export_dir / fname).resolve()
                if target.parent == export_root and target.is_file():
                    target.unlink()
            except OSError:
                pass

        self.store.record_audit(
            self.owner,
            self.actor["role"],
            "agent_session_deleted",
            "AgentSession",
            sid,
            "OK",
            {"title": str(detail.get("title") or "")[:100]},
        )
        return {"deleted": True, "sessionId": sid}

    def upload(self, sid, filename, content):
        self.get(sid)
        permissions = self.permissions()
        require_tool(permissions, "read_file")
        if {"rows", "text", "rawText"} & set(permissions["blockedFields"]):
            forbidden()
        if (not filename or re.search(r"[/\\\r\n]", filename)
                or not re.search(r"\.(xlsx|csv|txt|pdf|docx|png|jpg|jpeg|webp)$", filename, re.I)):
            invalid("仅接受 XLSX、CSV、TXT、PDF、DOCX 或 PNG、JPEG、WebP 图片。")
        if not content or len(content) > 10 * 1024 * 1024:
            invalid("文件为空或超过 10 MB。")
        if filename.lower().endswith((".docx", ".xlsx")):
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    if sum(f.file_size for f in z.infolist()) > 32 * 1024 * 1024:
                        invalid("解压后文件过大。")
            except zipfile.BadZipFile:
                invalid("文档格式无效。")
        if filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            from PIL import Image
            try:
                with Image.open(io.BytesIO(content)) as image:
                    if image.format not in ("PNG", "JPEG", "WEBP") or image.width * image.height > 24000000:
                        invalid("图片格式或尺寸无效。")
                    image.verify()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                invalid("图片无法识别。")
        aid = uid("file")
        url = f"/api/v2/agent/sessions/{sid}/attachments/{aid}"
        meta = {"attachmentId": aid, "id": aid, "fileRef": aid, "filename": sanitized(filename),
                "name": sanitized(filename), "sizeBytes": len(content), "createdAt": now_iso(),
                "format": filename.rsplit(".", 1)[1].lower(), "streamUrl": url + "/stream",
                "previewUrl": url + "/preview", "downloadUrl": url + "/stream?download=1"}
        with self.store._connect() as conn:
            detail = self.editable(conn, sid)
            conn.execute("INSERT INTO agent_session_attachments VALUES (?,?,?,?)",
                         (aid, sid, json.dumps(meta), content))
            detail["attachments"].append(meta)
            self.save(conn, detail)
        return meta

    def file(self, sid, aid):
        self.get(sid)
        permissions = self.permissions()
        require_tool(permissions, "read_file")
        if {"rows", "text", "rawText"} & set(permissions["blockedFields"]):
            forbidden()
        if not isinstance(aid, str) or not re.fullmatch(r"file_[0-9a-f]{32}", aid):
            invalid("仅允许本会话的附件引用。")
        with self.store._connect() as conn:
            row = conn.execute("SELECT metadata_json,content FROM agent_session_attachments "
                               "WHERE session_id=? AND attachment_id=?", (sid, aid)).fetchone()
        if not row:
            forbidden()
        meta = json.loads(row[0])
        if meta.get("docId"):
            files = self._document_files(sid, meta["docId"])
            entry = files.get(meta["fileKey"])
            if not entry or entry["filename"] != meta["filename"] or entry["sizeBytes"] > 10 * 1024 * 1024:
                forbidden()
            return meta, entry["path"].read_bytes()
        return meta, row[1]

    def _document_files(self, sid, doc_id):
        # Re-resolve through the existing file guard on every access. No path comes from a tool.
        session = self.get(sid)
        require_tool(self.permissions(), "read_document")
        if self.actor["authMode"] != "synthetic_demo" or self.erp.mode_name != "synthetic":
            raise ErpAdapterError(501, "LIVE_UNAVAILABLE", "实站未接通报价附件接口。")
        record = self.store.get_quotation_record(doc_id)
        if not record or record["payload"].get("companyId") != session["companyId"]:
            forbidden()
        return collect_document_files(doc_type="quotation", doc_id=doc_id, **self.kw,
                                      store=self.store, data_dir=self.data_dir)["_internalFiles"]

    def document_attachments(self, sid, doc_id):
        entries = self._document_files(sid, doc_id)
        files = []
        with self.store._connect() as conn:
            for key, entry in entries.items():
                aid = uid("file")
                meta = {"fileRef": aid, "id": aid, "attachmentId": aid, "docId": doc_id, "fileKey": key,
                        "filename": entry["filename"], "sizeBytes": entry["sizeBytes"],
                        "format": entry["filename"].rsplit(".", 1)[-1].lower(),
                        "previewUrl": entry["previewDataUrl"], "streamUrl": entry["streamUrl"]}
                conn.execute("INSERT INTO agent_session_attachments VALUES (?,?,?,?)",
                             (aid, sid, json.dumps(meta), b""))
                files.append(meta)
        return files

    def structured_result(self, sid, ref):
        from .tools_b import project_result

        perms = self.permissions(fresh=True)
        with self.store._connect() as conn:
            session = conn.execute("SELECT * FROM agent_sessions WHERE session_id=?", (sid,)).fetchone()
            self._authorized(session, perms, projection=True)
            row = conn.execute("SELECT tool_id,result_json FROM agent_session_results "
                               "WHERE session_id=? AND result_ref=?", (sid, ref)).fetchone()
        if not row:
            forbidden()
        require_tool(perms, row["tool_id"])
        data = json.loads(row["result_json"])["data"]
        if not data.get("kind") or "columns" not in data:
            forbidden()
        return project_result(data, perms)

    def result(self, sid, rid, tool, result):
        with self.store._connect() as conn:
            conn.execute("INSERT INTO agent_session_results VALUES (?,?,?,?,?)",
                         (result["resultRef"], sid, rid, tool, json.dumps(result)))

    def run(self, rid, fresh=False):
        with self.store._connect() as conn:
            row = conn.execute("SELECT session_id,detail_json FROM agent_runs WHERE run_id=?", (rid,)).fetchone()
        if not row:
            raise ErpAdapterError(404, "RUN_NOT_FOUND", "运行不存在。")
        self.get(row[0], fresh)
        return json.loads(row[1])

    def events(self, rid, after=0):
        with self.store._connect() as conn:
            rows = conn.execute("SELECT event_json FROM agent_run_events WHERE run_id=? AND seq>? ORDER BY seq",
                                (rid, after)).fetchall()
        return [json.loads(row[0]) for row in rows]
