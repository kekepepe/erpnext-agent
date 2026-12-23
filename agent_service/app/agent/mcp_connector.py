"""Stateless MCP transport and REST facade over the same personal tool sessions."""
import json
from copy import deepcopy
from urllib.parse import quote

from pydantic import ValidationError

from ..auth import public_actor_dict
from ..erp.port import ErpAdapterError
from . import confirmations, knowledge, runtime, tools_c
from .connector_tokens import STATUS_TOOL, check_grant, constraints
from .permissions import evaluate_effective_permissions, require_tool
from .registry import C_INPUTS
from .runtime import public_data
from .sessions import Sessions, forbidden, invalid, now_iso, uid

VERSIONS = ("2025-06-18", "2025-03-26")
WRITES = {"create_draft", "update_draft"}
INSTRUCTIONS = ("授权查询与分析直接返回。沿用结果的 sessionId 继续处理。创建或修改草稿仅发起申请，"
                "须本人在 ERP 确认并回读验证。禁止提交、审批、过账、付款、删除、外发或改权。")


def deny():
    raise ErpAdapterError(403, "FORBIDDEN", "此令牌无权执行该操作。")


def tools(actor):
    result = []
    for tool in actor["_permissions"]["tools"]:
        if not tool["enabledInBatch"] or not tool["permitted"] or tool["requireExtraConfirm"]:
            continue
        name = tool["toolId"]
        if tool["riskLevel"] not in ("L0", "L1", "L2") and name not in WRITES:
            continue
        schema = deepcopy(tool["inputSchema"])
        desc = tool["description"]
        if name in WRITES:
            desc = "仅生成待本人确认的草稿申请，不写入 ERP。"
        if name == "prepare_draft":
            schema["properties"]["message"] = {"type": "string", "maxLength": 4000,
                "description": "商品、数量、单位，或对原单的修改，例如 100件 M8x30内六角螺栓"}
        schema["properties"]["sessionId"] = {"type": "string", "description": "前次调用返回的专属会话编号"}
        result.append({"name": name, "inputSchema": schema, "description": desc})
    allowed = actor["_connectorToken"]["allowedTools"]
    if not allowed or STATUS_TOOL in allowed:
        result.append({"name": STATUS_TOOL, "description": "查询本令牌申请的本人草稿确认状态和回读单号。",
                       "inputSchema": {"type": "object", "properties": {"confirmationId": {"type": "string"}},
                                       "required": ["confirmationId"], "additionalProperties": False}})
    return result


def identity(actor):
    profile = public_data(public_actor_dict(actor), actor["_blockedFields"])
    return {**profile, "authMode": "connector_token", "allowedTools": [t["name"] for t in tools(actor)],
            "readOnly": actor["_connectorToken"]["readOnly"],
            "allowDraftRequest": actor["_connectorToken"]["allowDraftRequest"]}


class ConnectorSessions(Sessions):
    """Use a private namespace per grant. Human decisions use the browser's own ERP transport."""
    def __init__(self, repo, grant):
        super().__init__(repo.store, repo.erp, repo.resolver, repo.resolver.erpnext_base_url,
                         repo.company, repo.data_dir, repo.export_dir)
        self.grant = grant
        self.site = "connector:" + grant["tokenId"] + ":" + repo.resolver.erpnext_base_url
        self.browser = repo.actor["authMode"] != "connector_token"
        self.actor = dict(repo.actor)
        # Legacy Batch B uses the repo marker solely for live versus demo routing.
        # HTTP authentication remains the current request's unmodified ContextVar.
        if not self.browser and self.erp.mode_name == "erpnext":
            self.actor["authMode"] = "erpnext_session"

    def permissions(self, fresh=False):
        actor = self.actor
        if fresh and self.browser:
            with self.store._connect() as conn:
                row = conn.execute("SELECT * FROM agent_connector_tokens WHERE token_id=?",
                                   (self.grant["tokenId"],)).fetchone()
            check_grant(row, self.erp.mode_name)
            if self.erp.mode_name == "erpnext":
                actor = self.resolver.resolve(cookie_header=actor["_cookieHeader"])
                if actor["operator"] != self.owner:
                    forbidden()
        return evaluate_effective_permissions(actor, self.store, constraints(self.grant))

    def active(self, sid):
        if sid:
            return self.get(sid)
        return self.create({"readOnly": self.grant["readOnly"]})


def _confirmation_rows(repo, cid=None):
    with repo.store._connect() as conn:
        return conn.execute("""SELECT c.*,t.name,t.token_id,t.scope_json,
            t.status AS grant_status,t.expires_at AS grant_expiry FROM agent_confirmations c
            JOIN agent_sessions s ON s.session_id=c.session_id
            JOIN agent_connector_tokens t ON s.site_id=('connector:' || t.token_id || ':' || ?)
            WHERE c.owner_operator=? AND t.owner_operator=c.owner_operator AND t.erp_mode=?
            AND (? IS NULL OR c.confirmation_id=?) ORDER BY c.created_at DESC""",
            (repo.resolver.erpnext_base_url, repo.owner, repo.erp.mode_name, cid, cid)).fetchall()


def decision_repo(repo, cid):
    rows = _confirmation_rows(repo, cid)
    if not rows:
        return repo
    return ConnectorSessions(repo, _grant(rows[0]))


def _grant(row):
    return {**json.loads(row["scope_json"]), "tokenId": row["token_id"], "name": row["name"]}


def confirmation_list(repo, cid=None):
    cards = []
    for row in _confirmation_rows(repo, cid):
        if cid and row["token_id"] != repo.grant["tokenId"]:
            deny()
        detail_repo = repo if cid else ConnectorSessions(repo, _grant(row))
        try:
            detail_repo.get(row["session_id"])
        except ErpAdapterError:
            if cid:
                raise
            continue
        draft = json.loads(row["payload_json"])
        status = row["status"]
        if status == "pending" and row["expires_at"] <= now_iso():
            status = "expired"
        if status == "pending" and (row["grant_status"] != "active" or row["grant_expiry"] <= now_iso()):
            status = "invalidated"
        card = {"confirmationId": row["confirmation_id"], "sessionId": row["session_id"], "runId": row["run_id"],
                "ownerOperator": row["owner_operator"], "action": row["action"], "docType": row["doc_type"],
                "targetDocId": row["target_doc_id"], "draftRef": row["draft_ref"], "draftVersion": row["draft_version"],
                "status": status, "impactSummary": row["impact_summary"], "diff": json.loads(row["diff_json"]),
                "payloadSummary": {k: draft.get(k) for k in ("partnerName", "grandTotal", "currency", "lines")},
                "resultDocId": row["result_doc_id"], "readBackVerified": bool(row["read_back_verified"]),
                "expiresAt": row["expires_at"], "createdAt": row["created_at"], "updatedAt": row["updated_at"]}
        card = public_data(card, detail_repo.permissions()["blockedFields"])
        if not cid:
            card.update(tokenId=row["token_id"], tokenName=row["name"])
        cards.append(card)
    if cid:
        if not cards:
            deny()
        return cards[0]
    return cards


def _request_confirmation(box, name, args, conn):
    try:
        params = C_INPUTS[name].model_validate(args)
    except ValidationError:
        invalid("请提供当前草稿引用、版本和更新目标。")
    draft = box.draft
    if (not draft or not draft["isTemporary"] or draft["action"] + "_draft" != name
            or draft["draftRef"] != params.draftRef or draft["version"] != params.version
            or name == "update_draft" and params.docId != draft["targetDocId"]
            or not draft.get("validation", {}).get("canRequestConfirm")):
        invalid("请先校验当前版本的临时稿。")
    tools_c.authorize_write(box.repo, draft)
    box.trade = {"save": True}
    now = runtime.clock_ms()
    run = {"id": box.rid, "runId": box.rid, "sessionId": box.sid, "operator": box.repo.owner,
           "createdAt": now_iso(), "status": "awaiting_confirmation", "acceptedAtMs": now, "seq": 0,
           "_calls": {}, "_wait": [[now, None]], "workingDraft": draft, "userMessage": name,
           "reply": "等待本人在 ERP 确认，仅保存草稿。", "source": "external_connector",
           "tokenId": box.repo.grant["tokenId"], "tokenName": box.repo.grant["name"]}
    conn.execute("INSERT INTO agent_runs VALUES (?,?,?,?)", (box.rid, box.sid, run["status"], "{}"))
    card = confirmations.create(conn, box, run)
    card.update(source=run["source"], tokenId=run["tokenId"], tokenName=run["tokenName"])
    run["pendingConfirmation"] = card
    runtime._append(conn, run, "awaiting_confirmation", {"confirmation": card})
    box.session.update(pendingConfirmation=card, lastRunId=box.rid)
    box.session["runs"].append(runtime.public_run(run))
    return {"status": "awaiting_human_confirmation", "confirmationId": card["confirmationId"],
            "action": name, "docType": draft["docType"], "summary": run["reply"], "diff": card["differences"],
            "erpConfirmPath": "/app/hardware-workbench#agent-connector-confirmations", "expiresAt": card["expiresAt"],
            "nextStep": "请由员工本人在 ERP「设置 → Agent 权限与自动化 → 外部智能体连接器」点击确认保存草稿，随后调用 get_confirmation_status 查询真实单号。"}


def _links(obj, kind=""):
    if isinstance(obj, list):
        for item in obj:
            _links(item, kind)
    if not isinstance(obj, dict):
        return
    kind = obj.get("docType") or obj.get("doctype") or kind
    doc = obj.get("docId") or obj.get("resultDocId") or obj.get("targetDocId")
    if obj.get("salesOrderId") and not doc:
        kind, doc = "sales_order", obj["salesOrderId"]
    if kind and doc:
        slug = str(kind).lower().replace("_", "-").replace(" ", "-")
        obj["erpPath"] = "/app/" + quote(slug, safe="-") + "/" + quote(str(doc), safe="")
    for child in obj.values():
        if isinstance(child, (dict, list)):
            _links(child, kind)


def _invoke(repo, name, args, sid):
    if name == STATUS_TOOL:
        if set(args) != {"confirmationId"} or not isinstance(args["confirmationId"], str) or not args["confirmationId"]:
            invalid("缺少确认编号。")
        return confirmation_list(repo, args["confirmationId"])
    detail = repo.active(sid)
    message = args.pop("message", "") if name == "prepare_draft" else ""
    if not isinstance(message, str) or len(message) > 4000:
        invalid("请提供有效的拟稿说明。")
    box = runtime.BusinessToolbox(repo, detail, uid("run"), message)
    state = detail.get("connectorState", {})
    box.rows, box.customer = state.get("rows", []), state.get("customer", "")
    box.refs = dict.fromkeys(state.get("refs", []))
    box.draft, box.order_input = detail["workingDraft"], state.get("orderInput")
    if name in WRITES:
        with repo.store._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = repo.get(box.sid, fresh=True)
            if current != detail or current["pendingConfirmation"]:
                raise ErpAdapterError(409, "CONFIRMATION_PENDING", "请核对最新草稿和待确认事项。")
            result = _request_confirmation(box, name, args, conn)
            repo.save(conn, detail)
    else:
        snapshot = deepcopy(detail)
        if detail["pendingConfirmation"] and name in C_INPUTS:
            raise ErpAdapterError(409, "CONFIRMATION_PENDING", "请先处理已有确认。")
        if name == "match_items" and args.get("rows"):
            box.rows = []
        result = box.invoke(name, args)
        if name == "read_document" and result["data"].get("id"):
            result["data"].update(docType="quotation", docId=result["data"]["id"])
        detail["connectorState"] = public_data({"rows": box.rows, "customer": box.customer,
            "refs": list(box.refs)[-50:], "orderInput": box.order_input}, repo.permissions()["blockedFields"])
        detail.update(workingDraft=box.draft, workingQuote=box.quote or box.previous,
                      workingResult=box.working_result or detail["workingResult"])
        with repo.store._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if repo.get(box.sid) != snapshot:
                raise ErpAdapterError(409, "SESSION_CHANGED", "会话已更新，请重新核对。")
            repo.save(conn, detail)
    return {**result, "sessionId": box.sid}


def call(repo, name, arguments, audit, sid=None):
    actor = repo.actor
    if not isinstance(name, str) or not isinstance(arguments, dict):
        invalid("工具名称或参数无效。")
    audit["tool_id"] = name
    blocked = actor["_blockedFields"]
    args = public_data(arguments, blocked)
    audit["args"] = dict(args)
    if name not in {t["name"] for t in tools(actor)}:
        deny()
    if args != arguments:
        invalid("参数含受限字段或凭据。")
    sid = args.pop("sessionId", sid)
    if sid is not None and (not isinstance(sid, str) or not sid):
        invalid("会话编号无效。")
    scoped = ConnectorSessions(repo, actor["_connectorToken"])
    if name != STATUS_TOOL:
        require_tool(scoped.permissions(), name)
    result = public_data(_invoke(scoped, name, args, sid), blocked)
    result.setdefault("source", repo.erp.mode_name)
    result.setdefault("asOf", now_iso())
    result.setdefault("coverage", "当前员工及令牌授权范围")
    _links(result)
    audit.update(cid=result.get("confirmationId"), status=result.get("status", "ok"),
                 summary=result.get("summary") or result.get("status", "ok"))
    return result


def resources(actor):
    items = {"erp://whoami": "当前身份与有效权限"}
    if "read_knowledge" in {t["name"] for t in tools(actor)}:
        for doc in knowledge.lookup(actor["canonicalRoles"])[0]:
            items["erp://knowledge/" + doc["docId"]] = doc["title"]
    return items


def rpc(repo, body, audit, version):
    actor = repo.actor
    method = body.get("method")
    params = body.get("params", {})
    if body.get("jsonrpc") != "2.0" or not isinstance(method, str) or not isinstance(params, dict):
        return {"error": {"code": -32600, "message": "请求格式无效。"}}
    audit["method"] = method
    if method == "initialize":
        info = params.get("clientInfo")
        if isinstance(info, dict) and isinstance(info.get("name"), str):
            audit["client"] = info["name"]
        data = {"protocolVersion": version, "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "hardware-erp-connector", "version": "2.1.0"}, "instructions": INSTRUCTIONS}
    elif method == "notifications/initialized" and "id" not in body:
        return None
    elif method == "ping":
        data = {}
    elif method == "tools/list":
        data = {"tools": tools(actor)}
    elif method == "tools/call":
        try:
            result = call(repo, params.get("name"), params.get("arguments", {}), audit, params.get("sessionId"))
            failed = result.get("status") in ("unavailable", "forbidden", "invalid_input")
        except ErpAdapterError as exc:
            if exc.status_code == 403:
                raise
            failed = True
            audit.update(status="error", summary=exc.code)
            result = {"code": exc.code, "message": public_data(exc.message)}
        data = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "structuredContent": result, "isError": failed}
    elif method == "resources/list":
        data = {"resources": [{"uri": uri, "name": title, "mimeType": "application/json"}
                              for uri, title in resources(actor).items()]}
    elif method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or uri not in resources(actor):
            deny()
        content = identity(actor) if uri == "erp://whoami" else public_data(
            knowledge.lookup(actor["canonicalRoles"], docId=uri.rsplit("/", 1)[1])[0], actor["_blockedFields"])
        data = {"contents": [{"uri": uri, "mimeType": "application/json",
                             "text": json.dumps(content, ensure_ascii=False)}]}
    else:
        return {"error": {"code": -32601, "message": "不支持该方法。"}}
    return {"result": data}
