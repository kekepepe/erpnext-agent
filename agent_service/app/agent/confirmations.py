"""Durable one-shot human authorization, independent native read-back and wait accounting."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ..erp.port import ErpAdapterError
from . import runtime, tools_c
from .registry import C_INPUTS
from .sessions import forbidden, invalid, now_iso, uid

SUCCESS = "草稿已保存（未提交、未过账、未扣库），正式审批请前往原 ERP 流程办理。"
UNKNOWN = "写入结果待核实，请核对 ERP 原单，禁止重复保存。"


def create(conn, box, run):
    draft = box.draft
    if not box.trade["save"] or not draft["validation"]["canRequestConfirm"]:
        forbidden()
    args = {"draftRef": draft["draftRef"], "version": draft["version"]}
    if draft["action"] == "update":
        args["docId"] = draft["targetDocId"]
    C_INPUTS[draft["action"]+"_draft"].model_validate(args)
    cid, stamp = uid("confirm"), now_iso()
    card = {k: draft[k] for k in ("docType", "docTypeLabel", "targetDocId", "targetVersion", "draftRef",
                                  "impactSummary", "partnerName", "grandTotal", "currency", "lines", "differences")}
    card.update(confirmationId=cid, runId=box.rid, sessionId=box.sid, action=draft["action"]+"_draft",
                draftVersion=draft["version"], status="pending", summary=run["reply"],
                expiresAt=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat(),
                validationPassed=True, warnings=draft["validation"]["warnings"], readBackRequired=True)
    conn.execute("""INSERT INTO agent_confirmations
        (confirmation_id,session_id,run_id,owner_operator,action,doc_type,target_doc_id,target_version,
         draft_ref,draft_version,content_digest,idempotency_key,status,expires_at,payload_json,diff_json,
         impact_summary,created_at,updated_at,external_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, box.sid, box.rid, box.repo.owner, card["action"], draft["docType"], draft["targetDocId"],
         draft["targetVersion"], draft["draftRef"], draft["version"], draft["contentDigest"], uid("idem"),
         "pending", card["expiresAt"], json.dumps(draft), json.dumps(card["differences"]),
         card["impactSummary"], stamp, stamp, tools_c.external_key(box.repo, draft)))
    return card


def resume(conn, run, reason):
    run["_wait"][-1][1] = runtime.clock_ms()
    run.update(status="running", pendingConfirmation=None)
    runtime._append(conn, run, "resumed", {"decision": reason})


def invalidate(conn, detail, status="invalidated"):
    card = detail.get("pendingConfirmation")
    if not card:
        return
    conn.execute("UPDATE agent_confirmations SET status=?,updated_at=? WHERE confirmation_id=? AND status='pending'",
                 (status, now_iso(), card["confirmationId"]))
    run = json.loads(conn.execute("SELECT detail_json FROM agent_runs WHERE run_id=?", (card["runId"],)).fetchone()[0])
    resume(conn, run, status)
    text = "确认已过期，未保存。" if status == "expired" else "会话已更新，原确认失效，未保存。"
    run.update(status="completed", reply=text, finalReply=text, answer=text, endedAtMs=runtime.clock_ms())
    runtime._append(conn, run, "run_completed", {"finalReply": text, "confirmationStatus": status})
    detail["pendingConfirmation"] = None
    detail["runs"][-1] = runtime.public_run(run)


def _load(repo, conn, cid):
    row = conn.execute("SELECT * FROM agent_confirmations WHERE confirmation_id=?", (cid,)).fetchone()
    if not row or row["owner_operator"] != repo.owner:
        forbidden()
    detail = repo.get(row["session_id"], fresh=True)
    if row["status"] == "pending" and datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        invalidate(conn, detail, "expired")
        repo.save(conn, detail)
        conn.commit()
        return {**row, "status": "expired"}, detail
    return row, detail


def get(repo, cid):
    with repo.store._connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row, detail = _load(repo, conn, cid)
        if row["response_json"]:
            return json.loads(row["response_json"])
        if row["status"] == "pending":
            return detail["pendingConfirmation"]
        return {"confirmationId": cid, "status": row["status"], "runId": row["run_id"],
                "sessionId": row["session_id"], "docType": row["doc_type"], "readBackVerified": False}


def _write(repo, draft, key):
    kind, target = draft["docType"], draft["targetDocId"]
    payload = {k: draft[k] for k in ("companyId", "currency", "transactionDate", "validTill", "deliveryDate",
                                     "externalPoNo", "lines") if k in draft}
    payload["customerId" if kind == "quotation" else "partnerId"] = draft["partnerId"]
    args = {**repo.kw, "payload": payload, "idempotency_key": key}
    if target:
        payload["revision"] = draft["targetVersion"]
        if kind == "quotation":
            return repo.erp.update_quotation_draft(quotation_id=target, **args)
        return repo.erp.update_order_draft(order_id=target, **args)
    if kind == "quotation":
        return repo.erp.create_quotation_draft(**args)
    return repo.erp.create_order_draft(order_type=kind, **args)


def _verify(repo, draft, key):
    kind, target = draft["docType"], draft["targetDocId"]
    check = {"docType": kind, "docId": target or None, "version": None, "verified": False,
             "docstatus": None, "grandTotal": None, "lineCount": None, "summary": UNKNOWN}
    try:
        receipt = _write(repo, draft, key)
    except Exception as exc:
        if isinstance(exc, ErpAdapterError) and exc.status_code in (400, 401, 403, 404, 409, 422):
            raise
        # An inconclusive POST is never repeated. Consult the same native receipt or target.
        try:
            probe = target or repo.erp.lookup_draft_receipt(**repo.kw, doc_type=kind, idempotency_key=key)["id"]
            check["docId"] = tools_c.read(repo, kind, probe)["id"]
        except Exception:
            pass
        return check
    try:
        doc_id = receipt["id"]
        if not doc_id or (target and target != doc_id):
            return check
        check["docId"] = doc_id
        actual = tools_c.read(repo, kind, doc_id)
        if actual["id"] != doc_id or actual["companyId"] != draft["companyId"]:
            return check
        version = actual.get("version") or actual.get("revision")
        check.update(version=version, docstatus=actual["docstatus"], grandTotal=actual["grandTotal"],
                     lineCount=len(actual["lines"]))
        if (actual["docstatus"] != 0 or actual["status"] != "draft" or not version or
                str(version) != str(receipt.get("version") or receipt.get("revision")) or
                actual.get("partnerId", actual.get("customerId")) != draft["partnerId"] or
                actual["currency"] != draft["currency"] or Decimal(str(actual["grandTotal"])) != Decimal(draft["grandTotal"])):
            return check
        for a, b in zip(actual["lines"], draft["lines"], strict=True):
            if (a["productId"] != b["productId"] or a["uom"] != b["uom"] or
                    any(Decimal(str(a[k])) != Decimal(str(b[k])) for k in ("quantity", "rate", "amount"))):
                return check
        check.update(verified=True, summary=SUCCESS)
    except Exception:
        pass  # Unknown read-back is not evidence of success.
    return check


def _finish(repo, conn, row, run, decision, check=None, call=None, failed=False):
    verified = bool(check and check["verified"])
    status = ("cancelled" if decision == "cancel" else "invalidated" if failed else
              "executed" if verified else "pending_verification")
    message = "已取消，未写入 ERP。" if decision == "cancel" else "写入被拒绝，请重新核对。" if failed else check["summary"]
    if call:
        runtime._append(conn, run, "tool_finished", {"toolId": row["action"], "summary": message,
                        "status": "ok" if verified else status}, call=call)
        runtime._append(conn, run, "write_verified", {**check, "writeVerification": check})
        run["writeVerification"] = check
    if verified:
        run["workingDraft"].update(isTemporary=False, savedToErp=True, targetDocId=check["docId"], targetVersion=check["version"])
    run.update(status="partial" if status == "pending_verification" else "failed" if failed else "completed",
               reply=message, answer=message, finalReply=message, endedAtMs=runtime.clock_ms())
    runtime._append(conn, run, "run_"+run["status"], {"finalReply": message, "status": run["status"],
                    "workingDraft": run["workingDraft"], "writeVerification": check, "confirmationStatus": status})
    run["_resolved"] = True
    runtime._save_response(repo, conn, run)
    response = {"confirmationId": row["confirmation_id"], "sessionId": row["session_id"], "runId": row["run_id"],
                "status": status, "decision": decision, "docType": row["doc_type"], "docId": (check or {}).get("docId"),
                "version": (check or {}).get("version"), "readBackVerified": verified, "writeVerification": check,
                "message": message, "timing": runtime.public_run(run)["timing"]}
    conn.execute("""UPDATE agent_confirmations SET status=?,result_doc_id=?,result_version=?,read_back_verified=?,
                 updated_at=?,response_json=? WHERE confirmation_id=?""",
                 (status, response["docId"], response["version"], verified, now_iso(), json.dumps(response), row["confirmation_id"]))
    return response


def decide(repo, cid, body):
    decision = body.get("decision")
    if decision not in ("confirm", "cancel") or set(body) - {"decision", "note"} or not isinstance(body.get("note", ""), str):
        invalid("请明确选择确认或取消。")
    with repo.store._connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row, detail = _load(repo, conn, cid)
        if row["status"] == "expired":
            raise ErpAdapterError(410, "CONFIRMATION_EXPIRED", "确认已过期。")
        if row["status"] in ("executed", "pending_verification", "cancelled"):
            result = json.loads(row["response_json"])
            if result["decision"] == decision:
                return result
        if row["status"] != "pending":
            raise ErpAdapterError(409, "CONFIRMATION_INVALIDATED", "确认已失效或已处理。")
        draft = json.loads(row["payload_json"])
        run = json.loads(conn.execute("SELECT detail_json FROM agent_runs WHERE run_id=?", (row["run_id"],)).fetchone()[0])
        if (run["status"] != "awaiting_confirmation" or detail["lastRunId"] != row["run_id"] or
                detail["workingDraft"] != draft or detail["pendingConfirmation"]["confirmationId"] != cid or
                tools_c.digest({k: v for k, v in draft.items() if k not in ("validation", "contentDigest")}) != row["content_digest"]):
            raise ErpAdapterError(409, "CONFIRMATION_INVALIDATED", "原稿已变化。")
        if row["action"] != draft["action"]+"_draft" or row["doc_type"] != draft["docType"] or (
                row["target_doc_id"] != draft["targetDocId"] or str(row["target_version"]) != str(draft["targetVersion"])
                or row["draft_ref"] != draft["draftRef"] or row["draft_version"] != draft["version"]):
            raise ErpAdapterError(409, "CONFIRMATION_INVALIDATED", "确认内容已变化。")
        resume(conn, run, decision)
        if decision == "cancel":
            return _finish(repo, conn, row, run, decision)
        try:
            conn.execute("UPDATE agent_confirmations SET status='executing',updated_at=? WHERE confirmation_id=?",
                         (now_iso(), cid))
        except sqlite3.IntegrityError:
            raise ErpAdapterError(409, "DUPLICATE_EXTERNAL_ORDER", "平台订单号重复，请勿再次保存。") from None
        call = uid("call")
        run["_writing"] = True
        runtime._append(conn, run, "tool_started", {"toolId": row["action"], "summary": "核验权限与草稿版本"}, call=call)
    try:
        repo.get(row["session_id"], fresh=True)
        tools_c.authorize_write(repo, draft)
        validation = tools_c.validate(repo, draft, exclude=cid)
        if (draft.get("screenshotCheck") or {}).get("duplicateBlocked"):
            raise ErpAdapterError(409, "DUPLICATE_EXTERNAL_ORDER", "平台订单号已存在。")
        if not validation["valid"]:
            invalid("草稿复验未通过。")
        tools_c.authorize_write(repo, draft)
        check = _verify(repo, draft, row["idempotency_key"])
    except Exception as exc:
        with repo.store._connect() as conn:
            run = runtime._locked(conn, row["run_id"])
            _finish(repo, conn, row, run, decision, {"verified": False, "summary": "执行被拒绝。"}, call, failed=True)
        if isinstance(exc, ErpAdapterError):
            raise
        raise ErpAdapterError(503, "VALIDATION_UNAVAILABLE", "无法复验，已中止。") from exc
    with repo.store._connect() as conn:
        run = runtime._locked(conn, row["run_id"])
        return _finish(repo, conn, row, run, decision, check, call)
