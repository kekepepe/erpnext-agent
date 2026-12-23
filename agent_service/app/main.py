"""FastAPI application for AI-Native ERP Agent Service (v1.0 Complete — Batches 1–6)."""

from __future__ import annotations

import json
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import confirmations, runtime, tools_c, mcp_connector
from .agent.connector_tokens import ConnectorTokens, STATUS_TOOL
from .agent.sessions import Sessions, invalid
from .agent.tools_a import preview
from .agent.registry import DOC_ROLES
from .agent.permissions import change_policy, evaluate_effective_permissions, is_permitted, policy_overview, require_tool
from .auth import (SessionAuthResolver, actor_roles, get_current_actor_context, public_actor_dict,
                   reset_current_actor_context, set_current_actor_context)
from .config import REPO_ROOT, Settings
from .erp.erpnext import ErpNextBusinessApiAdapter
from .erp.port import ErpAdapter, ErpAdapterError
from .erp.synthetic import SyntheticErpAdapter
from .llm.gateway import BYOKGateway, LLMGatewayError
from .llm.presets import PROVIDER_PRESETS, SUPPORTED_PROTOCOLS, SUPPORTED_PROVIDER_TYPES
from .security import SecretVault, mask_api_key
from .storage import AgentStore
from .workflows.alert_engine import (
    build_alert_summary,
    draft_po_from_alert_flow,
    resolve_alert_flow,
    scan_alerts_flow,
    snooze_alert_flow,
)
from .workflows.computer_use_sandbox import (
    cancel_computer_use_task_flow,
    confirm_computer_use_task_flow,
    resolve_computer_use_screenshot_path,
    start_computer_use_task_flow,
)
from .workflows.doc_preview import (
    check_legacy_read,
    _parse_docx_bytes_preview,
    _parse_xlsx_bytes_preview,
    build_file_preview_payload,
    collect_document_files,
    collect_live_erp_document_bundle,
    fetch_and_preview_erp_attachment,
    fetch_live_erp_doc,
    render_erp_doc_docx_bytes,
    render_erp_doc_pdf_bytes,
    render_erp_doc_xlsx_bytes,
    resolve_authorized_file_path,
)
from .workflows.dynamic_planner import (
    authorize_export,
    check_plan_access,
    create_or_reanalyze_dynamic_plan,
    visible_trace,
    execute_dynamic_plan,
    run_personal_shortcut_flow,
    save_personal_shortcut_flow,
)
from .workflows.fulfillment_flow import (
    add_parcels_flow,
    close_backorder_remaining_flow,
    create_after_sales_flow,
    create_partial_shipment_flow,
    lookup_tracking_flow,
)
from .workflows.order_flow import (
    apply_order_amendment_flow,
    confirm_order_flow,
    create_order_flow,
    get_order_detail_flow,
    preview_order_amendment,
    reject_order_flow,
    submit_order_flow,
    update_order_draft_flow,
)
from .workflows.qa_flow import answer_operational_question
from .workflows.quotation_flow import (
    apply_decision_option_flow,
    confirm_quotation_mode1_flow,
    get_quotation_detail_flow,
    reject_quotation_to_draft_flow,
    run_inquiry_file_upload_flow,
    run_quotation_walking_skeleton,
    submit_quotation_for_manager_flow,
    update_quotation_draft_flow,
)
from .workflows.screenshot_purchase_flow import (
    confirm_and_receive_screenshot_flow,
    ingest_screenshot_purchase_flow,
    reject_screenshot_purchase_flow,
    reship_from_wakeup_todo_flow,
    submit_screenshot_purchase_flow,
    update_screenshot_purchase_flow,
)
from .workflows.v2_router import BUILTIN_WORKFLOWS, dispatch_v2_chat
from .workflows.workflow_evolution import (
    approve_workflow_candidate_flow,
    get_evolution_overview,
    reject_workflow_candidate_flow,
    rollback_evolved_workflow_flow,
    run_weekly_reflection_flow,
    toggle_evolved_workflow_flow,
    _require_boss_role,
)


class ModelProviderUpsertRequest(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=80)
    providerType: str = Field(..., min_length=1)
    protocol: str = Field(..., min_length=1)
    baseUrl: str = Field(..., min_length=8, max_length=300)
    modelId: str = Field(..., min_length=1, max_length=120)
    apiKey: str | None = Field(default=None, max_length=500)
    capabilities: list[str] = Field(default_factory=lambda: ["text"])
    isActive: bool = True


class ModelConnectionTestRequest(BaseModel):
    providerId: str | None = None
    protocol: str | None = None
    baseUrl: str | None = None
    modelId: str | None = None
    apiKey: str | None = None


class ChatQuotationRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    customerId: str | None = None
    approvalMode: int | None = Field(default=1, description="0=auto, 1=manual, 2=agent-advised, 3=agent-decision-support")


class QuotationLineEditItem(BaseModel):
    productId: str = Field(..., min_length=1)
    quantity: str = Field(..., min_length=1)
    uom: str | None = None
    rate: str = Field(..., min_length=1)
    priceSource: str = ""
    rawText: str = ""
    remark: str = ""


class QuotationUpdateRequest(BaseModel):
    revision: int | None = None
    customerId: str | None = None
    transactionDate: str | None = None
    validTill: str | None = None
    remarks: str | None = None
    approvalMode: int | None = None
    selectedOptionId: str | None = None
    lines: list[QuotationLineEditItem] = Field(..., min_length=1, max_length=100)


class ApprovalModeSwitchRequest(BaseModel):
    approvalMode: int | None = Field(default=None, ge=1, le=3)
    selectedOptionId: str | None = None


class SubmitQuotationRequest(BaseModel):
    submitNote: str = Field(default="", max_length=500)


class RejectQuotationRequest(BaseModel):
    reason: str = Field(default="", max_length=500)


class ConfirmQuotationRequest(BaseModel):
    confirmNote: str = Field(default="", max_length=500)
    requireSubmittedStage: bool = False


class QuickProductCreateRequest(BaseModel):
    id: str = Field(..., min_length=2, max_length=60)
    label: str = Field(..., min_length=1, max_length=120)
    englishName: str = Field(default="", max_length=160)
    specification: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=80)
    uom: str = Field(default="件", max_length=20)
    boxFactor: str | None = None
    tier2Price: str = Field(default="10.00")
    retailPrice: str | None = None
    minimumSale: str | None = None
    costPrice: str | None = None
    stockQty: str = Field(default="100")
    abcClass: str = Field(default="C")
    isFrequentlyUsed: bool = False
    minStockQty: str = Field(default="0")
    avgDailySales: str = Field(default="0")
    leadTimeDays: int = Field(default=5, ge=1, le=90)
    preferredSupplier: str = Field(default="SUP-01")
    bindAliasRawText: str | None = None
    bindCustomerId: str = ""


class AliasUpsertRequest(BaseModel):
    rawText: str = Field(..., min_length=1, max_length=200)
    productId: str = Field(..., min_length=1, max_length=80)
    customerId: str = ""
    uom: str = ""
    conversionFactor: str = "1"


class ApprovalPolicyUpdateRequest(BaseModel):
    requireManagerApproval: bool


class PriceQuoteLookupRequest(BaseModel):
    customerId: str
    productId: str
    quantity: str = "1"
    uom: str | None = None
    proposedRate: str | None = None


class OrderProfileUpsertRequest(BaseModel):
    id: str | None = None
    customerId: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=100)
    fileTypes: list[str] = Field(default_factory=lambda: ["xlsx", "csv", "pdf", "txt"])
    headerRowHint: int = 0
    columnMap: dict[str, str]
    defaultCurrency: str = "CNY"
    defaultLanguage: str = "en"
    notes: str = ""


class ChatOrderRequest(BaseModel):
    orderType: str = Field(default="sales_order")
    message: str = Field(..., min_length=1, max_length=8000)
    partnerId: str | None = None
    externalPoNo: str = ""
    transactionDate: str = ""
    approvalMode: int = Field(default=0, ge=0, le=3)


class OrderLineEditItem(BaseModel):
    productId: str = Field(..., min_length=1)
    quantity: str = Field(..., min_length=1)
    uom: str = ""
    rate: str | None = None
    priceSource: str = ""
    rawText: str = ""
    englishRequirement: str = ""
    remark: str = ""


class OrderUpdateRequest(BaseModel):
    revision: int | None = None
    partnerId: str | None = None
    externalPoNo: str | None = None
    transactionDate: str | None = None
    deliveryDate: str | None = None
    urgency: str | None = None
    remarks: str | None = None
    approvalMode: int | None = None
    lines: list[OrderLineEditItem] = Field(..., min_length=1, max_length=100)


class OrderAmendmentRequest(BaseModel):
    reason: str = ""
    lines: list[OrderLineEditItem] = Field(..., min_length=1, max_length=100)


class OrderShippedQtyRequest(BaseModel):
    shippedByProduct: dict[str, str]


class ParcelInputItem(BaseModel):
    carrierName: str = Field(..., min_length=1, max_length=60)
    trackingNo: str = Field(..., min_length=2, max_length=80)
    shipmentId: str = ""
    parcelSeq: str = ""
    packedItemsSummary: str = ""
    shippingFee: str = "0.00"
    shippedAt: str = ""
    remark: str = ""


class CreateShipmentRequest(BaseModel):
    shipQuantities: dict[str, str] | None = None
    autoSplitByStock: bool = True
    shortageReason: str = "现货不足，准备后续补货再发"
    expectedReshipDate: str = ""
    parcels: list[ParcelInputItem] = Field(default_factory=list)
    remark: str = ""


class AddParcelsRequest(BaseModel):
    shipmentId: str = ""
    parcels: list[ParcelInputItem] = Field(..., min_length=1, max_length=30)


class CloseBackorderRequest(BaseModel):
    reason: str = "客户确认取消剩余未发数量"


class AfterSalesCreateRequest(BaseModel):
    recordType: str = Field(..., description="free_reship | sales_return")
    productId: str = Field(..., min_length=1)
    quantity: str = Field(..., min_length=1)
    reason: str = ""
    carrierName: str = ""
    trackingNo: str = ""
    originalShipmentId: str = ""


class OperationalQARequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class ScreenshotLineEditItem(BaseModel):
    rawTitle: str = ""
    productId: str = ""
    uom: str = "件"
    quantity: str = "1"
    unitPrice: str = "0.00"


class ScreenshotUpdateRequest(BaseModel):
    platform: str | None = None
    externalOrderNo: str | None = None
    shopName: str | None = None
    carrierName: str | None = None
    trackingNo: str | None = None
    targetMode: str | None = None
    freightAmount: str | None = None
    discountAmount: str | None = None
    paidAmount: str | None = None
    lines: list[ScreenshotLineEditItem] | None = None


class WakeupReshipRequest(BaseModel):
    carrierName: str = "顺丰速运"
    trackingNo: str = ""


class AlertScanRequest(BaseModel):
    nowIso: str | None = None


class AlertRulesUpdateRequest(BaseModel):
    abcClasses: list[str] | None = None
    includeFrequentlyUsed: bool | None = None
    includeCWithMinStock: bool | None = None
    safetyDays: int | None = Field(default=None, ge=0, le=60)
    restockTargetDays: int | None = Field(default=None, ge=1, le=120)
    urgentSlaHours: float | None = Field(default=None, ge=0.25, le=72)
    normalSlaHours: float | None = Field(default=None, ge=1, le=720)
    pendingApprovalSlaHours: float | None = Field(default=None, ge=0.5, le=240)
    enableBackorderOverdue: bool | None = None


class AlertDraftPoRequest(BaseModel):
    quantity: str | None = None
    supplierId: str | None = None
    approvalMode: int = Field(default=2, ge=1, le=3)
    note: str = Field(default="", max_length=400)


class AlertSnoozeRequest(BaseModel):
    hours: int = Field(default=24, ge=1, le=720)
    reason: str = Field(default="", max_length=300)


class AlertResolveRequest(BaseModel):
    reason: str = Field(default="", max_length=300)


class DynamicPlanReanalyzeRequest(BaseModel):
    feedback: str = Field(..., min_length=1, max_length=1000)


class PersonalShortcutCreateRequest(BaseModel):
    title: str = Field(default="", max_length=80)
    promptTemplate: str = Field(..., min_length=1, max_length=1000)
    intentId: str | None = None


class EvolutionConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    scheduleDay: str | None = None
    scheduleHour: int | None = Field(default=None, ge=0, le=23)
    lookbackDays: int | None = Field(default=None, ge=7, le=180)
    activeRecentDays: int | None = Field(default=None, ge=1, le=30)
    minOccurrences: int | None = Field(default=None, ge=2, le=100)
    minDistinctUsers: int | None = Field(default=None, ge=1, le=20)
    minMultiUserOccurrences: int | None = Field(default=None, ge=2, le=100)
    minConsistency: float | None = Field(default=None, ge=0.5, le=1.0)
    minPositiveRate: float | None = Field(default=None, ge=0.5, le=1.0)
    emptyWeekSilent: bool | None = None


class EvolutionReflectRequest(BaseModel):
    triggerMode: str = Field(default="manual", max_length=40)


class CandidateApproveRequest(BaseModel):
    name: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=240)
    reviewNote: str = Field(default="", max_length=300)


class CandidateRejectRequest(BaseModel):
    reason: str = Field(default="", max_length=300)


class EvolvedWorkflowToggleRequest(BaseModel):
    status: str = Field(..., description="active | disabled")


class ComputerUsePolicyUpdateRequest(BaseModel):
    enabled: bool | None = None
    allowedHosts: list[str] | None = None
    allowFileDownloadToPreview: bool | None = None
    maxStepsPerTask: int | None = Field(default=None, ge=3, le=25)


class ComputerUseStartRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=1000)
    targetUrl: str = Field(default="", max_length=500)


class ComputerUseConfirmRequest(BaseModel):
    confirmationToken: str = Field(default="", max_length=120)


def _public_provider_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "providerType": row["providerType"],
        "protocol": row["protocol"],
        "baseUrl": row["baseUrl"],
        "modelId": row["modelId"],
        "keyMasked": row["keyMasked"],
        "capabilities": row["capabilities"],
        "isActive": row["isActive"],
        "createdAt": row["createdAt"],
        "updatedAt": row["updatedAt"],
    }


def _select_erp_adapter(settings: Settings, store: AgentStore) -> ErpAdapter:
    if settings.erp_mode == "erpnext":
        return ErpNextBusinessApiAdapter(
            settings.erpnext_base_url,
            settings.erpnext_api_key,
            settings.erpnext_api_secret,
        )
    if settings.erp_mode == "auto":
        live = ErpNextBusinessApiAdapter(
            settings.erpnext_base_url,
            settings.erpnext_api_key,
            settings.erpnext_api_secret,
        )
        if live.health().get("connected"):
            return live
    return SyntheticErpAdapter(extra_products=store.list_custom_products())


def create_app(
    *,
    settings: Settings | None = None,
    erp_adapter: ErpAdapter | None = None,
    gateway: BYOKGateway | None = None,
    auth_resolver: SessionAuthResolver | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    store = AgentStore(cfg.db_path)
    vault = SecretVault(cfg.key_file_path, env_key=cfg.master_key_env)
    erp = erp_adapter or _select_erp_adapter(cfg, store)
    llm_gateway = gateway or BYOKGateway()
    session_auth = auth_resolver or SessionAuthResolver(
        erpnext_base_url=cfg.erpnext_base_url,
        erp_mode=erp.mode_name,
    )

    connector = ConnectorTokens(store, vault, erp, session_auth)

    async def authenticated_request(request: Request):
        path = request.url.path
        if path == "/health":
            yield
            return
        headers = request.headers
        auth = headers.getlist("authorization")
        if path == "/mcp" or path.startswith("/api/connector/v1/"):
            audit = {"start": time.monotonic(), "method": request.method + " " + request.scope["route"].path,
                     "protocol": "mcp" if path == "/mcp" else "openapi", "http": 200,
                     "summary": "ok", "status": "ok", "client": headers.get("user-agent", "")}
            request.state.connector_audit = audit
            scheme, _, raw = auth[0].partition(" ") if len(auth) == 1 else ("", "", "")
            try:
                actor = await run_in_threadpool(connector.resolve_bearer_token,
                                                raw.strip() if scheme.lower() == "bearer" else "", audit)
                origin = headers.get("origin")
                if origin and origin not in (*cfg.cors_origins, str(request.base_url).rstrip("/")):
                    raise ErpAdapterError(403, "FORBIDDEN", "不允许的来源。")
                token = set_current_actor_context(actor)
                try:
                    yield
                finally:
                    reset_current_actor_context(token)
            except RequestValidationError as exc:
                audit.update(http=422, status="error", summary="INVALID_INPUT")
                raise ErpAdapterError(422, "INVALID_INPUT", "请求格式无效。") from exc
            except ErpAdapterError as exc:
                audit.update(http=exc.status_code, status="error", summary=exc.code)
                raise
            except Exception as exc:
                audit.update(http=500, status="error", summary="CONNECTOR_ERROR")
                raise ErpAdapterError(500, "CONNECTOR_ERROR", "外联调用失败。") from exc
            finally:
                await run_in_threadpool(connector.audit, audit)
            return
        if any("erp_pat_" in h.lower() for h in auth):
            raise ErpAdapterError(403, "CONNECTOR_MANAGEMENT_FORBIDDEN", "外部令牌禁止访问内部接口。")
        operator, role = headers.get("x-operator"), headers.get("x-role")
        if path.startswith("/api/v2/documents/") and path.endswith("/stream"):
            operator = operator or request.query_params.get("operator")
            role = role or request.query_params.get("role")
        cookie = headers.get("cookie")
        personal_resource = "doc_type" in request.path_params or path.startswith((
            "/api/v2/plans", "/api/v2/exports/", "/api/v2/traces", "/api/v2/shortcuts",
            "/api/v2/computer-use/tasks", "/api/v2/evolution/", "/api/v2/agent/",
        ))
        if (personal_resource and operator is None and role is None and "x-roles" not in headers
                and not SessionAuthResolver._extract_sid(cookie)):
            raise ErpAdapterError(401, "SESSION_REQUIRED", "请先登录。")
        actor = await run_in_threadpool(
            session_auth.resolve, cookie_header=cookie, x_operator=operator, x_role=role,
            x_roles=headers.get("x-roles"), x_warehouses=headers.get("x-warehouses"),
        )
        if (cfg.erp_mode == "erpnext" or erp.mode_name == "erpnext") and actor["authMode"] != "erpnext_session":
            raise ErpAdapterError(401, "SESSION_REQUIRED", "请先登录 ERPNext。")
        if not actor["canonicalRoles"] and path != "/api/v2/auth/whoami" and not path.startswith("/api/v2/agent/permissions/"):
            raise ErpAdapterError(403, "FORBIDDEN", "未分配业务岗位。")
        permissions = await run_in_threadpool(evaluate_effective_permissions, actor, store)
        actor.update(policyVersion=permissions["policyVersion"], _permissions=permissions,
                     _blockedFields=permissions["blockedFields"], _allowSanitizedLlm=permissions["summary"]["allowSanitizedLlm"])
        token = set_current_actor_context(actor)
        try:
            if request.method == "GET" and path.startswith("/api/v1/"):
                # V1 synthetic fixtures also exercise anonymous legacy file links.
                if (actor["authMode"] == "erpnext_session" or operator is not None or role is not None
                        or "x-roles" in headers or "x-warehouses" in headers or permissions["blockedFields"]
                        or permissions["scopes"]["warehouses"] is not None):
                    await run_in_threadpool(check_legacy_read, request, actor, store)
            if path.startswith("/api/v2/documents/"):
                require_tool(permissions, "preview_document")
                require_tool(permissions, "read_document")
                if "/stream" in path:
                    require_tool(permissions, "export_file")
            if path.startswith("/api/v2/computer-use/tasks/") and request.method == "POST":
                task = await run_in_threadpool(store.get_computer_use_task, request.path_params["task_id"])
                if task and task["operator"] != actor["operator"]:
                    raise ErpAdapterError(403, "FORBIDDEN", "请由任务发起人确认或取消。")
            if path.startswith("/api/v2/shortcuts"):
                require_tool(permissions, "read_shortcut")
            if path.startswith("/api/v1/") and any(part in path for part in (
                "/export.", "/source-attachment", "/packing-list.", "/image",
            )):
                require_tool(permissions, "export_file")
            yield
        finally:
            reset_current_actor_context(token)

    app = FastAPI(title="AI-Native ERP Agent Service", version="1.0.0",
                  dependencies=[Depends(authenticated_request)])

    @app.exception_handler(ErpAdapterError)
    async def permission_error(request: Request, exc: ErpAdapterError):
        if hasattr(request.state, "connector_audit"):
            return JSONResponse({"detail": {"code": exc.code, "message": runtime.public_data(exc.message)}},
                                status_code=exc.status_code)
        return JSONResponse({"detail": {"code": exc.code, "message": exc.message}}, status_code=exc.status_code)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def reject_removed_floating_drawer(request: Request, call_next):
        if (request.query_params.get("embed") or "").strip().lower() == "drawer":
            return JSONResponse(
                {
                    "detail": {
                        "code": "FLOATING_DRAWER_REMOVED",
                        "message": "悬浮对话抽屉与悬浮窗已移除，请使用智能对话中枢。",
                    }
                },
                status_code=410,
            )
        return await call_next(request)

    app.state.settings = cfg
    app.state.store = store
    app.state.vault = vault
    app.state.erp = erp
    app.state.gateway = llm_gateway
    app.state.auth_resolver = session_auth

    def _actor() -> tuple[str, str]:
        ident = get_current_actor_context()
        return ident["operator"], ident["role"]

    @app.get("/health")
    def health() -> dict[str, Any]:
        active = store.get_active_provider()
        return {
            "status": "ok",
            "version": "v1.0.0",
            "erp": erp.health(),
            "activeModel": _public_provider_view(active) if active else None,
            "approvalPolicy": store.get_approval_policy(),
            "alertSummary": build_alert_summary(store),
        }

    # --- Approval Policy ---

    @app.get("/api/v1/policies/approval")
    def get_approval_policy() -> dict[str, Any]:
        return {"data": store.get_approval_policy()}

    @app.put("/api/v1/policies/approval")
    def update_approval_policy(
        req: ApprovalPolicyUpdateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        saved = store.set_approval_policy(req.requireManagerApproval, operator=operator)
        store.record_audit(
            operator=operator,
            role=role,
            action="update_approval_policy",
            target_type="ApprovalPolicy",
            target_id="default",
            status="OK",
            detail=saved,
        )
        return {"data": saved}

    # --- BYOK Model Center ---

    @app.get("/api/v1/models/presets")
    def list_model_presets() -> dict[str, Any]:
        return {"data": {"presets": PROVIDER_PRESETS}}

    @app.get("/api/v1/models/providers")
    def list_model_providers() -> dict[str, Any]:
        rows = [_public_provider_view(r) for r in store.list_providers()]
        return {"data": {"providers": rows}}

    @app.post("/api/v1/models/providers")
    def upsert_model_provider(
        req: ModelProviderUpsertRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        if req.providerType not in SUPPORTED_PROVIDER_TYPES:
            raise HTTPException(status_code=422, detail=f"不支持的服务商类型：{req.providerType}")
        if req.protocol not in SUPPORTED_PROTOCOLS:
            raise HTTPException(status_code=422, detail=f"不支持的协议：{req.protocol}")

        provider_id = (req.id or f"mdl-{uuid.uuid4().hex[:8]}").strip()
        existing = store.get_provider(provider_id)
        raw_key = (req.apiKey or "").strip()
        if raw_key:
            encrypted_key = vault.encrypt(raw_key)
            key_masked = mask_api_key(raw_key)
        elif existing is not None:
            encrypted_key = existing["encryptedApiKey"]
            key_masked = existing["keyMasked"]
        else:
            raise HTTPException(status_code=422, detail="新建模型配置必须填写 API Key。")

        saved = store.upsert_provider(
            {
                "id": provider_id,
                "name": req.name.strip(),
                "provider_type": req.providerType,
                "protocol": req.protocol,
                "base_url": req.baseUrl.strip().rstrip("/"),
                "model_id": req.modelId.strip(),
                "encrypted_api_key": encrypted_key,
                "key_masked": key_masked,
                "capabilities": req.capabilities,
                "is_active": req.isActive,
            }
        )
        store.record_audit(
            operator=operator,
            role=role,
            action="upsert_model_provider",
            target_type="ModelProvider",
            target_id=provider_id,
            status="OK",
            detail={"providerType": req.providerType, "protocol": req.protocol, "modelId": req.modelId},
        )
        return {"data": _public_provider_view(saved)}

    @app.post("/api/v1/models/providers/{provider_id}/activate")
    def activate_model_provider(provider_id: str) -> dict[str, Any]:
        updated = store.set_active_provider(provider_id)
        if not updated:
            raise HTTPException(status_code=404, detail="找不到该模型配置。")
        return {"data": _public_provider_view(updated)}

    @app.delete("/api/v1/models/providers/{provider_id}")
    def delete_model_provider(provider_id: str) -> dict[str, Any]:
        deleted = store.delete_provider(provider_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="找不到该模型配置。")
        return {"data": {"deleted": True, "id": provider_id}}

    @app.post("/api/v1/models/test")
    def test_model_connection(req: ModelConnectionTestRequest) -> dict[str, Any]:
        if req.providerId:
            existing = store.get_provider(req.providerId)
            if not existing:
                raise HTTPException(status_code=404, detail="找不到该模型配置。")
            protocol = req.protocol or existing["protocol"]
            base_url = req.baseUrl or existing["baseUrl"]
            model_id = req.modelId or existing["modelId"]
            api_key = (req.apiKey or "").strip() or vault.decrypt(existing["encryptedApiKey"])
        else:
            protocol = (req.protocol or "").strip()
            base_url = (req.baseUrl or "").strip()
            model_id = (req.modelId or "").strip()
            api_key = (req.apiKey or "").strip()
            if not all([protocol, base_url, model_id, api_key]):
                raise HTTPException(status_code=422, detail="测试连通性需提供 protocol、baseUrl、modelId 和 apiKey。")
        try:
            result = llm_gateway.test_connection(
                protocol=protocol,
                base_url=base_url,
                api_key=api_key,
                model_id=model_id,
            )
        except LLMGatewayError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from None
        return {"data": result}

    # --- Master Options, Price Lookup, Quick Product, Alias Memory ---

    @app.get("/api/v1/erp/quotation-options")
    def get_quotation_options(
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = erp.get_quotation_options(operator=operator, role=role)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/erp/price-quote")
    def lookup_price_quote(
        req: PriceQuoteLookupRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            opts = erp.get_quotation_options(operator=operator, role=role)
            data = erp.resolve_price_quote(
                operator=operator,
                role=role,
                company_id=opts["defaults"]["companyId"],
                customer_id=req.customerId,
                product_id=req.productId,
                quantity=req.quantity,
                posting_date=opts["defaults"]["transactionDate"],
                uom=req.uom,
                proposed_rate=req.proposedRate,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/erp/products/quick")
    def quick_create_product(
        req: QuickProductCreateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            product = erp.create_quick_product(
                operator=operator,
                role=role,
                payload=req.model_dump(),
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None

        store.save_custom_product(product, created_by=operator)
        alias_saved = None
        if req.bindAliasRawText and req.bindAliasRawText.strip():
            alias_saved = store.upsert_sku_alias(
                raw_text=req.bindAliasRawText,
                product_id=product["id"],
                customer_id=req.bindCustomerId,
                uom=product["uom"],
                conversion_factor="1",
                confirmed_by=operator,
            )
        store.record_audit(
            operator=operator,
            role=role,
            action="create_quick_product",
            target_type="Item",
            target_id=product["id"],
            status="OK",
            detail={"label": product["label"], "aliasBound": bool(alias_saved)},
        )
        return {"data": {"product": product, "alias": alias_saved}}

    @app.get("/api/v1/aliases")
    def list_aliases(customerId: str | None = None) -> dict[str, Any]:
        return {"data": {"aliases": store.list_sku_aliases(customer_id=customerId, limit=100)}}

    @app.post("/api/v1/aliases")
    def upsert_alias(
        req: AliasUpsertRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        saved = store.upsert_sku_alias(
            raw_text=req.rawText,
            product_id=req.productId,
            customer_id=req.customerId,
            uom=req.uom,
            conversion_factor=req.conversionFactor,
            confirmed_by=operator,
        )
        store.record_audit(
            operator=operator,
            role=role,
            action="upsert_sku_alias",
            target_type="SkuAlias",
            target_id=req.productId,
            status="OK",
            detail={"rawText": req.rawText, "customerId": req.customerId},
        )
        return {"data": saved}

    @app.delete("/api/v1/aliases/{alias_id}")
    def delete_alias(alias_id: int) -> dict[str, Any]:
        if not store.delete_sku_alias(alias_id):
            raise HTTPException(status_code=404, detail="找不到该别名记录。")
        return {"data": {"deleted": True, "id": alias_id}}

    # --- Quotations: Chat / File Upload / Inline Edit / 3-Mode / 2-Stage Approval / Export ---

    @app.post("/api/v1/chat/quotation")
    def chat_create_quotation(
        req: ChatQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        operator, role = _actor()
        idem = (idempotency_key or f"qtn-{uuid.uuid4().hex[:12]}").strip()
        mode_arg = None if req.approvalMode in (None, 0) else req.approvalMode
        try:
            result = run_quotation_walking_skeleton(
                message=req.message,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                export_dir=cfg.export_dir,
                customer_id_override=req.customerId,
                requested_approval_mode=mode_arg,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="create_quotation_draft",
                target_type="Quotation",
                target_id="",
                status=exc.code,
                detail={"message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": result}

    @app.post("/api/v1/chat/quotation/upload")
    async def upload_inquiry_quotation(
        file: UploadFile = File(...),
        message: str = Form(default=""),
        customerId: str | None = Form(default=None),
        approvalMode: int = Form(default=0),
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        operator, role = _actor()
        idem = (idempotency_key or f"qtn-file-{uuid.uuid4().hex[:12]}").strip()
        raw_bytes = await file.read()
        if len(raw_bytes) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail={"code": "FILE_TOO_LARGE", "message": "询价文件不得超过 10MB。"})
        mode_arg = None if approvalMode == 0 else approvalMode
        try:
            result = run_inquiry_file_upload_flow(
                filename=file.filename or "inquiry.txt",
                content=raw_bytes,
                message=message,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                export_dir=cfg.export_dir,
                customer_id_override=customerId or None,
                requested_approval_mode=mode_arg,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="upload_inquiry_quotation",
                target_type="Quotation",
                target_id="",
                status=exc.code,
                detail={"filename": file.filename, "message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": result}

    @app.get("/api/v1/quotations")
    def list_quotations() -> dict[str, Any]:
        return {"data": {"quotations": store.list_quotation_records(limit=30)}}

    @app.get("/api/v1/quotations/{quotation_id}")
    def get_quotation(quotation_id: str) -> dict[str, Any]:
        try:
            data = get_quotation_detail_flow(quotation_id=quotation_id, erp=erp, store=store)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.put("/api/v1/quotations/{quotation_id}")
    def update_quotation(
        quotation_id: str,
        req: QuotationUpdateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = update_quotation_draft_flow(
                quotation_id=quotation_id,
                payload=req.model_dump(exclude_none=True),
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="update_quotation_draft",
                target_type="Quotation",
                target_id=quotation_id,
                status=exc.code,
                detail={"message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/quotations/{quotation_id}/approval-mode")
    def switch_approval_mode_or_option(
        quotation_id: str,
        req: ApprovalModeSwitchRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = apply_decision_option_flow(
                quotation_id=quotation_id,
                approval_mode=req.approvalMode,
                selected_option_id=req.selectedOptionId,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/quotations/{quotation_id}/submit")
    def submit_quotation(
        quotation_id: str,
        req: SubmitQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = submit_quotation_for_manager_flow(
                quotation_id=quotation_id,
                submit_note=req.submitNote,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="submit_quotation_for_manager",
                target_type="Quotation",
                target_id=quotation_id,
                status=exc.code,
                detail={"message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/quotations/{quotation_id}/reject")
    def reject_quotation(
        quotation_id: str,
        req: RejectQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = reject_quotation_to_draft_flow(
                quotation_id=quotation_id,
                reason=req.reason,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="reject_quotation_to_draft",
                target_type="Quotation",
                target_id=quotation_id,
                status=exc.code,
                detail={"message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/quotations/{quotation_id}/confirm")
    def confirm_quotation(
        quotation_id: str,
        req: ConfirmQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            result = confirm_quotation_mode1_flow(
                quotation_id=quotation_id,
                operator=operator,
                role=role,
                confirm_note=req.confirmNote,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
                require_submitted_stage=req.requireSubmittedStage,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="confirm_quotation",
                target_type="Quotation",
                target_id=quotation_id,
                status=exc.code,
                detail={"message": exc.message},
            )
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": result}

    @app.get("/api/v1/quotations/{quotation_id}/export.xlsx")
    def download_quotation_xlsx(quotation_id: str):
        rec = store.get_quotation_record(quotation_id)
        if not rec or not rec.get("exportXlsxPath"):
            raise HTTPException(status_code=404, detail="报价单 Excel 模板文件不存在。")
        path = Path(rec["exportXlsxPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="报价单 Excel 模板文件已被清理。")
        return FileResponse(
            path=str(path),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{rec['erpQuotationId']}.xlsx",
        )

    @app.get("/api/v1/quotations/{quotation_id}/export.pdf")
    def download_quotation_pdf(quotation_id: str):
        rec = store.get_quotation_record(quotation_id)
        if not rec:
            raise HTTPException(status_code=404, detail="找不到报价记录。")
        pkg = store.get_approval_package(rec["erpQuotationId"])
        pdf_path = Path(pkg["exportPdfPath"]) if (pkg and pkg.get("exportPdfPath")) else (cfg.export_dir / f"{rec['erpQuotationId']}.pdf")
        if not pdf_path.exists():
            raise HTTPException(status_code=404, detail="报价单 PDF 文件不存在。")
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            filename=f"{rec['erpQuotationId']}.pdf",
        )

    @app.get("/api/v1/audit-logs")
    def list_audit_logs() -> dict[str, Any]:
        return {"data": {"logs": store.list_audit_logs(limit=40)}}

    # --- Batch 3: Customer Order Profiles, Bilingual Sales Orders, Purchase Orders & Amendment Diff ---

    @app.get("/api/v1/erp/order-options")
    def get_order_options(
        orderType: str = "sales_order",
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = erp.get_order_options(operator=operator, role=role, order_type=orderType)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/order-profiles")
    def list_order_profiles(customerId: str | None = None) -> dict[str, Any]:
        return {"data": {"profiles": store.list_order_profiles(customer_id=customerId)}}

    @app.post("/api/v1/order-profiles")
    def upsert_order_profile(
        req: OrderProfileUpsertRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        prof_id = (req.id or f"prof-{uuid.uuid4().hex[:8]}").strip()
        saved = store.upsert_order_profile({**req.model_dump(), "id": prof_id}, operator=operator)
        store.record_audit(
            operator=operator,
            role=role,
            action="upsert_order_profile",
            target_type="OrderProfile",
            target_id=prof_id,
            status="OK",
            detail={"customerId": req.customerId, "name": req.name},
        )
        return {"data": saved}

    @app.delete("/api/v1/order-profiles/{profile_id}")
    def delete_order_profile(profile_id: str) -> dict[str, Any]:
        if not store.delete_order_profile(profile_id):
            raise HTTPException(status_code=404, detail="找不到该客户来单模板。")
        return {"data": {"deleted": True, "id": profile_id}}

    @app.post("/api/v1/orders/chat")
    def create_order_from_chat(
        req: ChatOrderRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        operator, role = _actor()
        idem = (idempotency_key or f"ord-{uuid.uuid4().hex[:12]}").strip()
        mode_arg = None if req.approvalMode == 0 else req.approvalMode
        try:
            data = create_order_flow(
                order_type=req.orderType,
                message=req.message,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                export_dir=cfg.export_dir,
                attachments_dir=cfg.data_dir / "attachments",
                partner_id_override=req.partnerId,
                requested_approval_mode=mode_arg,
                external_po_no_override=req.externalPoNo,
                transaction_date_override=req.transactionDate,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/upload")
    async def create_order_from_upload(
        file: UploadFile = File(...),
        orderType: str = Form(default="sales_order"),
        message: str = Form(default=""),
        partnerId: str | None = Form(default=None),
        externalPoNo: str = Form(default=""),
        approvalMode: int = Form(default=0),
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        operator, role = _actor()
        idem = (idempotency_key or f"ord-file-{uuid.uuid4().hex[:12]}").strip()
        raw_bytes = await file.read()
        if len(raw_bytes) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail={"code": "FILE_TOO_LARGE", "message": "来单文件不得超过 15MB。"})
        mode_arg = None if approvalMode == 0 else approvalMode
        try:
            data = create_order_flow(
                order_type=orderType,
                message=message,
                operator=operator,
                role=role,
                idempotency_key=idem,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                export_dir=cfg.export_dir,
                attachments_dir=cfg.data_dir / "attachments",
                partner_id_override=partnerId or None,
                requested_approval_mode=mode_arg,
                external_po_no_override=externalPoNo,
                file_name=file.filename or "customer_po.txt",
                file_bytes=raw_bytes,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/orders")
    def list_orders(orderType: str | None = None) -> dict[str, Any]:
        actor = get_current_actor_context()
        orders = store.list_order_records(order_type=orderType, limit=50)
        return {"data": {"orders": [o for o in orders if actor_roles(actor["role"]) & DOC_ROLES[o["orderType"]]]}}

    @app.get("/api/v1/orders/{order_id}")
    def get_order_detail(order_id: str) -> dict[str, Any]:
        try:
            data = get_order_detail_flow(order_id=order_id, erp=erp, store=store)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.put("/api/v1/orders/{order_id}")
    def update_order(
        order_id: str,
        req: OrderUpdateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = update_order_draft_flow(
                order_id=order_id,
                payload=req.model_dump(exclude_none=True),
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/submit")
    def submit_order(
        order_id: str,
        req: SubmitQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = submit_order_flow(
                order_id=order_id,
                submit_note=req.submitNote,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/reject")
    def reject_order(
        order_id: str,
        req: RejectQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = reject_order_flow(
                order_id=order_id,
                reason=req.reason,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/confirm")
    def confirm_order(
        order_id: str,
        req: ConfirmQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = confirm_order_flow(
                order_id=order_id,
                confirm_note=req.confirmNote,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
                require_submitted_stage=req.requireSubmittedStage,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/shipped-qty")
    def record_order_shipped_qty(
        order_id: str,
        req: OrderShippedQtyRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        existing = store.get_order_record(order_id)
        if not existing:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "找不到订单记录。"})
        try:
            updated_doc = erp.set_order_line_shipped_qty(
                operator=operator,
                role=role,
                order_id=existing["erpOrderId"],
                shipped_by_product=req.shippedByProduct,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        store.save_order_record({**existing, "payload": updated_doc})
        return {"data": get_order_detail_flow(order_id=existing["erpOrderId"], erp=erp, store=store)}

    @app.post("/api/v1/orders/{order_id}/amend/preview")
    def preview_amendment(order_id: str, req: OrderAmendmentRequest) -> dict[str, Any]:
        try:
            data = preview_order_amendment(
                order_id=order_id,
                proposed_lines=[ln.model_dump() for ln in req.lines],
                erp=erp,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/amend/apply")
    def apply_amendment(
        order_id: str,
        req: OrderAmendmentRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = apply_order_amendment_flow(
                order_id=order_id,
                proposed_lines=[ln.model_dump() for ln in req.lines],
                reason=req.reason,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/orders/{order_id}/export.xlsx")
    def download_order_xlsx(order_id: str):
        rec = store.get_order_record(order_id)
        if not rec or not rec.get("exportXlsxPath"):
            raise HTTPException(status_code=404, detail="订单 Excel 模板文件不存在。")
        path = Path(rec["exportXlsxPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="订单 Excel 模板文件不存在。")
        return FileResponse(
            path=str(path),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{rec['erpOrderId']}.xlsx",
        )

    @app.get("/api/v1/orders/{order_id}/export.pdf")
    def download_order_pdf(order_id: str):
        rec = store.get_order_record(order_id)
        if not rec or not rec.get("exportPdfPath"):
            raise HTTPException(status_code=404, detail="订单 PDF 文件不存在。")
        path = Path(rec["exportPdfPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="订单 PDF 文件不存在。")
        return FileResponse(
            path=str(path),
            media_type="application/pdf",
            filename=f"{rec['erpOrderId']}.pdf",
        )

    @app.get("/api/v1/orders/{order_id}/source-attachment")
    def download_order_source_attachment(order_id: str):
        rec = store.get_order_record(order_id)
        if not rec or not rec.get("sourceAttachmentPath"):
            raise HTTPException(status_code=404, detail="该订单未绑定客户原始来单附件。")
        path = Path(rec["sourceAttachmentPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="原始来单附件不存在。")
        return FileResponse(path=str(path), filename=rec.get("sourceFilename") or path.name)

    # --- Batch 4: Partial Shipments, Backorder Pool, Multi-Tracking Parcels, After-Sales & Tier-R Q&A ---

    @app.post("/api/v1/orders/{order_id}/shipments")
    def create_order_shipment(
        order_id: str,
        req: CreateShipmentRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = create_partial_shipment_flow(
                sales_order_id=order_id,
                ship_quantities=req.shipQuantities,
                auto_split_by_stock=req.autoSplitByStock,
                shortage_reason=req.shortageReason,
                expected_reship_date=req.expectedReshipDate,
                parcels=[p.model_dump() for p in req.parcels],
                remark=req.remark,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/shipments")
    def list_shipments(salesOrderId: str | None = None) -> dict[str, Any]:
        return {"data": {"shipments": store.list_shipments(sales_order_id=salesOrderId)}}

    @app.get("/api/v1/shipments/{shipment_id}/packing-list.xlsx")
    def download_packing_list_xlsx(shipment_id: str):
        shp = store.get_shipment(shipment_id)
        if not shp or not shp.get("packingListXlsxPath"):
            raise HTTPException(status_code=404, detail="分批装箱单 Excel 文件不存在。")
        path = Path(shp["packingListXlsxPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="分批装箱单 Excel 文件不存在。")
        return FileResponse(
            path=str(path),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{shipment_id}_packing_list.xlsx",
        )

    @app.get("/api/v1/shipments/{shipment_id}/packing-list.pdf")
    def download_packing_list_pdf(shipment_id: str):
        shp = store.get_shipment(shipment_id)
        if not shp or not shp.get("packingListPdfPath"):
            raise HTTPException(status_code=404, detail="分批装箱单 PDF 文件不存在。")
        path = Path(shp["packingListPdfPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="分批装箱单 PDF 文件不存在。")
        return FileResponse(path=str(path), media_type="application/pdf", filename=f"{shipment_id}_packing_list.pdf")

    @app.get("/api/v1/backorders")
    def list_backorders(
        salesOrderId: str | None = None,
        customerId: str | None = None,
        onlyOpen: bool = True,
    ) -> dict[str, Any]:
        rows = store.query_backorders(sales_order_id=salesOrderId, customer_id=customerId, only_open=onlyOpen)
        return {"data": {"backorders": rows}}

    @app.post("/api/v1/backorders/{backorder_id}/close")
    def close_backorder(
        backorder_id: str,
        req: CloseBackorderRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = close_backorder_remaining_flow(
                backorder_id=backorder_id,
                reason=req.reason,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/parcels")
    def add_order_parcels(
        order_id: str,
        req: AddParcelsRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            created = add_parcels_flow(
                sales_order_id=order_id,
                shipment_id=req.shipmentId,
                parcels=[p.model_dump() for p in req.parcels],
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {"parcels": created}}

    @app.get("/api/v1/orders/{order_id}/parcels")
    def list_order_parcels(order_id: str) -> dict[str, Any]:
        return {"data": {"parcels": store.list_parcels(sales_order_id=order_id)}}

    @app.delete("/api/v1/parcels/{parcel_id}")
    def delete_parcel(parcel_id: str) -> dict[str, Any]:
        if not store.delete_parcel(parcel_id):
            raise HTTPException(status_code=404, detail="找不到该快递记录。")
        return {"data": {"deleted": True, "id": parcel_id}}

    @app.get("/api/v1/tracking/lookup")
    def lookup_tracking(trackingNo: str) -> dict[str, Any]:
        try:
            data = lookup_tracking_flow(tracking_no=trackingNo, store=store)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/orders/{order_id}/after-sales")
    def create_after_sales(
        order_id: str,
        req: AfterSalesCreateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = create_after_sales_flow(
                sales_order_id=order_id,
                record_type=req.recordType,
                product_id=req.productId,
                quantity=req.quantity,
                reason=req.reason,
                carrier_name=req.carrierName,
                tracking_no=req.trackingNo,
                original_shipment_id=req.originalShipmentId,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/after-sales")
    def list_after_sales(salesOrderId: str | None = None) -> dict[str, Any]:
        return {"data": {"records": store.list_after_sales_records(sales_order_id=salesOrderId)}}

    @app.post("/api/v1/chat/qa")
    def chat_operational_qa(
        req: OperationalQARequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = answer_operational_question(
                question=req.question,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    # --- Batch 5: Taobao/1688 Purchase Screenshot Ingestion, Stock-In & Backorder Auto-Wakeup ---

    @app.post("/api/v1/screenshot-purchases/ingest")
    async def ingest_screenshot_purchase(
        file: UploadFile | None = File(default=None),
        fallbackText: str = Form(default=""),
        targetMode: str = Form(default="po_and_receipt"),
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        img_bytes = await file.read() if file is not None else None
        if img_bytes and len(img_bytes) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail={"code": "FILE_TOO_LARGE", "message": "截图文件不得超过 15MB。"})
        try:
            data = ingest_screenshot_purchase_flow(
                image_filename=file.filename or "screenshot.png" if file is not None else "",
                image_bytes=img_bytes,
                fallback_text=fallbackText,
                target_mode=targetMode,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                attachments_dir=cfg.data_dir / "attachments",
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/screenshot-purchases")
    def list_screenshot_purchases() -> dict[str, Any]:
        policy = store.get_approval_policy()
        rows = [
            {
                **r,
                "requireManagerApproval": policy["requireManagerApproval"],
                "imageUrl": f"/api/v1/screenshot-purchases/{r['id']}/image" if r.get("imagePath") else "",
            }
            for r in store.list_screenshot_purchases(limit=50)
        ]
        return {"data": {"records": rows}}

    @app.get("/api/v1/screenshot-purchases/{record_id}")
    def get_screenshot_purchase(record_id: str) -> dict[str, Any]:
        rec = store.get_screenshot_purchase(record_id)
        if not rec:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "找不到截图采购记录。"})
        policy = store.get_approval_policy()
        return {
            "data": {
                **rec,
                "requireManagerApproval": policy["requireManagerApproval"],
                "imageUrl": f"/api/v1/screenshot-purchases/{rec['id']}/image" if rec.get("imagePath") else "",
            }
        }

    @app.put("/api/v1/screenshot-purchases/{record_id}")
    def update_screenshot_purchase(
        record_id: str,
        req: ScreenshotUpdateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = update_screenshot_purchase_flow(
                record_id=record_id,
                payload=req.model_dump(exclude_none=True),
                operator=operator,
                role=role,
                erp=erp,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/screenshot-purchases/{record_id}/submit")
    def submit_screenshot_purchase(
        record_id: str,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = submit_screenshot_purchase_flow(record_id=record_id, operator=operator, role=role, store=store)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/screenshot-purchases/{record_id}/reject")
    def reject_screenshot_purchase(
        record_id: str,
        req: RejectQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = reject_screenshot_purchase_flow(
                record_id=record_id, reason=req.reason, operator=operator, role=role, store=store
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/screenshot-purchases/{record_id}/confirm")
    def confirm_screenshot_purchase(
        record_id: str,
        req: ConfirmQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = confirm_and_receive_screenshot_flow(
                record_id=record_id,
                confirm_note=req.confirmNote,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                require_submitted_stage=req.requireSubmittedStage,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/screenshot-purchases/{record_id}/image")
    def download_screenshot_image(record_id: str):
        rec = store.get_screenshot_purchase(record_id)
        if not rec or not rec.get("imagePath"):
            raise HTTPException(status_code=404, detail="截图原图不存在。")
        path = Path(rec["imagePath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="截图原图不存在。")
        return FileResponse(path=str(path), filename=rec.get("imageFilename") or path.name)

    @app.get("/api/v1/wakeup-todos")
    def list_wakeup_todos(onlyOpen: bool = True) -> dict[str, Any]:
        return {"data": {"todos": store.list_wakeup_todos(only_open=onlyOpen)}}

    @app.post("/api/v1/wakeup-todos/{todo_id}/reship")
    def reship_from_wakeup_todo(
        todo_id: str,
        req: WakeupReshipRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = reship_from_wakeup_todo_flow(
                todo_id=todo_id,
                carrier_name=req.carrierName,
                tracking_no=req.trackingNo,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    # --- Batch 6: Proactive Alert Engine (ABC Low Stock + Order SLA) ---

    @app.get("/api/v1/alerts")
    def list_alerts(
        status: str = "all",
        category: str = "all",
        autoScan: bool = False,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        if autoScan:
            scan_alerts_flow(operator=operator, role=role, erp=erp, store=store)
        return {
            "data": {
                "summary": build_alert_summary(store),
                "rules": store.get_alert_rules(),
                "alerts": store.list_alerts(status=status, category=category, limit=150),
                "wakeupTodos": store.list_wakeup_todos(only_open=True),
            }
        }

    @app.post("/api/v1/alerts/scan")
    def run_alert_scan(
        req: AlertScanRequest | None = None,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = scan_alerts_flow(
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                now_iso=req.nowIso if req else None,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v1/alerts/rules")
    def get_alert_rules() -> dict[str, Any]:
        return {"data": store.get_alert_rules()}

    @app.put("/api/v1/alerts/rules")
    def update_alert_rules(
        req: AlertRulesUpdateRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        saved = store.set_alert_rules(req.model_dump(exclude_none=True), operator=operator)
        store.record_audit(
            operator=operator,
            role=role,
            action="ALERT_RULES_UPDATED",
            target_type="AlertRules",
            target_id="default",
            status="success",
            detail=saved,
        )
        return {"data": saved}

    @app.post("/api/v1/alerts/{alert_id}/draft-po")
    def draft_po_from_alert(
        alert_id: str,
        req: AlertDraftPoRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = draft_po_from_alert_flow(
                alert_id=alert_id,
                quantity=req.quantity,
                supplier_id=req.supplierId,
                approval_mode=req.approvalMode,
                note=req.note,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/alerts/{alert_id}/snooze")
    def snooze_alert(
        alert_id: str,
        req: AlertSnoozeRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = snooze_alert_flow(
                alert_id=alert_id,
                hours=req.hours,
                reason=req.reason,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/alerts/{alert_id}/resolve")
    def resolve_alert(
        alert_id: str,
        req: AlertResolveRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = resolve_alert_flow(
                alert_id=alert_id,
                reason=req.reason,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    # --- v2-Batch 1 & 2: Auth WhoAmI, Unified Semantic Chat Dispatcher & Offline Multi-Format Document Preview ---

    @app.get("/api/v2/auth/whoami")
    def v2_auth_whoami():
        return {"data": public_actor_dict(get_current_actor_context())}

    @app.get("/api/v2/agent/permissions/me")
    def my_permissions():
        actor = get_current_actor_context()
        return {"data": {**actor["_permissions"], "actor": public_actor_dict(actor)}}

    @app.get("/api/v2/agent/permissions/policy")
    def get_policy():
        return {"data": policy_overview(get_current_actor_context(), store)}

    @app.put("/api/v2/agent/permissions/policy/{role_key}")
    def put_policy(role_key: str, payload: dict[str, Any]):
        result = change_policy(get_current_actor_context(), store, role_key, payload)
        session_auth.invalidate_cache()
        return {"data": result}

    # Both chat surfaces use these routes. No fallback into v1 draft flows.
    def agent_sessions(request: Request):
        return Sessions(store, erp, session_auth, cfg.erpnext_base_url,
                        request.headers.get("x-company-id") or request.query_params.get("companyId"), cfg.data_dir, cfg.export_dir)

    def external_repo():
        return Sessions(store, erp, session_auth, cfg.erpnext_base_url, None, cfg.data_dir, cfg.export_dir)

    @app.get("/api/v2/agent/connector/tokens")
    def connector_list():
        return {"data": connector.list_tokens(get_current_actor_context())}

    @app.post("/api/v2/agent/connector/tokens")
    def connector_issue(body: dict):
        result = connector.issue_token(get_current_actor_context(), body)
        return JSONResponse({"data": result}, headers={"Cache-Control": "no-store"})

    @app.delete("/api/v2/agent/connector/tokens/{token_id}")
    def connector_revoke(token_id: str):
        return {"data": connector.revoke(get_current_actor_context(), token_id)}

    @app.get("/api/v2/agent/connector/audit")
    def connector_audit(limit: int = 50):
        return {"data": {"logs": connector.logs(get_current_actor_context(), limit)}}

    @app.get("/api/v2/agent/connector/confirmations")
    def connector_confirmations():
        return {"data": {"confirmations": mcp_connector.confirmation_list(external_repo())}}

    @app.get("/api/connector/v1/whoami")
    def external_identity():
        return {"data": mcp_connector.identity(get_current_actor_context())}

    @app.get("/api/connector/v1/tools")
    def external_tools():
        return {"data": {"tools": mcp_connector.tools(get_current_actor_context())}}

    @app.post("/api/connector/v1/tools/{tool_id}/call")
    def external_call(request: Request, tool_id: str, body: dict):
        if set(body) - {"arguments", "sessionId"}:
            invalid("仅接受工具参数和会话编号。")
        return {"data": mcp_connector.call(external_repo(), tool_id, body.get("arguments", {}),
                                           request.state.connector_audit, body.get("sessionId"))}

    @app.get("/api/connector/v1/confirmations/{confirmation_id}")
    def external_confirmation(request: Request, confirmation_id: str):
        return {"data": mcp_connector.call(external_repo(), STATUS_TOOL, {"confirmationId": confirmation_id},
                                           request.state.connector_audit)}

    @app.post("/mcp")
    def connector_mcp(request: Request, body: dict):
        params = body.get("params")
        version = request.headers.get("mcp-protocol-version", mcp_connector.VERSIONS[0])
        if body.get("method") == "initialize" and isinstance(params, dict):
            version = params.get("protocolVersion")
            if version not in mcp_connector.VERSIONS:
                version = mcp_connector.VERSIONS[0]
        if version not in mcp_connector.VERSIONS:
            raise ErpAdapterError(400, "UNSUPPORTED_VERSION", "协议版本不支持。")
        headers = {"Mcp-Protocol-Version": version, "Cache-Control": "no-store"}
        audit = request.state.connector_audit
        mid = body.get("id")
        if mid is not None and (type(mid) not in (str, int) or runtime.public_data(mid) != mid):
            invalid("无效的请求编号。")
        try:
            payload = mcp_connector.rpc(external_repo(), body, audit, version)
        except ErpAdapterError as exc:
            audit.update(http=exc.status_code, status="error", summary=exc.code)
            return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32000, "message": runtime.public_data(exc.message), "data": {"code": exc.code}}},
                status_code=exc.status_code, headers=headers)
        if payload is None:
            audit["http"] = 202
            return Response(status_code=202, headers=headers)
        if "error" in payload:
            audit.update(status="error", summary=payload["error"]["message"])
        return JSONResponse({"jsonrpc": "2.0", "id": mid, **payload}, headers=headers)

    @app.get("/api/v2/agent/confirmations/{confirmation_id}")
    def get_confirmation(request: Request, confirmation_id: str):
        return {"data": confirmations.get(mcp_connector.decision_repo(agent_sessions(request), confirmation_id), confirmation_id)}

    @app.post("/api/v2/agent/confirmations/{confirmation_id}/decide")
    def decide_confirmation(request: Request, confirmation_id: str, body: dict):
        return {"data": confirmations.decide(mcp_connector.decision_repo(agent_sessions(request), confirmation_id), confirmation_id, body)}

    @app.post("/api/v2/agent/sessions/{session_id}/verify-rows")
    def verify_agent_rows(request: Request, session_id: str, body: dict):
        return {"data": tools_c.verify_rows(agent_sessions(request), session_id, body)}

    @app.post("/api/v2/agent/sessions/{session_id}/save-memory")
    def save_agent_memory(request: Request, session_id: str, body: dict | None = None):
        from .agent import tools_d
        return {"data": tools_d.save_session_memory(agent_sessions(request), session_id, body or {})}

    @app.get("/api/v2/agent/memories")
    def list_agent_memories(request: Request):
        from .agent import tools_d
        return {"data": tools_d.list_memories(agent_sessions(request))}

    @app.get("/api/v2/agent/sessions/{session_id}/results/{result_ref}")
    def get_agent_result(request: Request, session_id: str, result_ref: str):
        return {"data": agent_sessions(request).structured_result(session_id, result_ref)}

    @app.get("/api/v2/agent/exports/{export_id}")
    def get_agent_export(request: Request, export_id: str):
        repo = agent_sessions(request)
        record = store.result_export(export_id)
        if not record or record["operator"] != repo.owner:
            raise ErpAdapterError(403, "EXPORT_FORBIDDEN", "无权下载此文件。")
        scope = record["scope"]
        perms = repo.permissions(fresh=True)
        require_tool(perms, "export_file")
        if any(t["requireExtraConfirm"] for t in perms["tools"] if t["toolId"] == "export_file"):
            raise ErpAdapterError(403, "EXPORT_FORBIDDEN", "当前策略要求重新确认。")
        repo.get(scope["sessionId"])
        result = repo.structured_result(scope["sessionId"], scope["resultRef"])
        if not set(scope["fields"]).issubset(c["key"] for c in result["columns"]):
            raise ErpAdapterError(403, "EXPORT_FORBIDDEN", "列授权已变更，请重新导出。")
        target = (cfg.export_dir / record["filename"]).resolve()
        if target.parent != cfg.export_dir.resolve() or not target.is_file():
            raise ErpAdapterError(404, "FILE_NOT_FOUND", "导出文件不存在。")
        return FileResponse(path=target, filename=scope["filename"], headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/v2/agent/sessions")
    def list_sessions(request: Request):
        return {"data": {"sessions": agent_sessions(request).list()}}

    @app.post("/api/v2/agent/sessions")
    def create_session(request: Request, body: dict | None = None):
        return {"data": agent_sessions(request).create(body or {})}

    @app.get("/api/v2/agent/sessions/{session_id}")
    def get_session(request: Request, session_id: str):
        return {"data": agent_sessions(request).get(session_id)}

    @app.patch("/api/v2/agent/sessions/{session_id}")
    def patch_session(request: Request, session_id: str, body: dict):
        return {"data": agent_sessions(request).patch(session_id, body)}

    @app.delete("/api/v2/agent/sessions/{session_id}")
    def delete_session(request: Request, session_id: str):
        return {"data": agent_sessions(request).delete(session_id)}

    @app.post("/api/v2/agent/sessions/{session_id}/attachments")
    def upload_attachment(request: Request, session_id: str, file: UploadFile = File(...)):
        repo = agent_sessions(request)
        repo.get(session_id)
        return {"data": repo.upload(session_id, file.filename, file.file.read(10 * 1024 * 1024 + 1))}

    @app.get("/api/v2/agent/sessions/{session_id}/attachments/{attachment_id}/preview")
    def preview_attachment(request: Request, session_id: str, attachment_id: str):
        repo = agent_sessions(request)
        require_tool(repo.permissions(), "preview_document")
        return {"data": preview(*repo.file(session_id, attachment_id))}

    @app.get("/api/v2/agent/sessions/{session_id}/attachments/{attachment_id}/stream")
    def stream_attachment(request: Request, session_id: str, attachment_id: str, download: bool = False):
        repo = agent_sessions(request)
        meta, blob = repo.file(session_id, attachment_id)
        require_tool(repo.permissions(), "export_file" if download else "preview_document")
        filename = meta["filename"]
        disposition = "attachment" if download else "inline"
        return Response(blob, media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "sandbox",
                                 "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename, safe='')}"})

    @app.post("/api/v2/agent/sessions/{session_id}/runs")
    async def start_agent_run(request: Request, session_id: str, wait: bool = False):
        repo = agent_sessions(request)
        await run_in_threadpool(repo.get, session_id)
        try:
            if "multipart/form-data" in request.headers.get("content-type", ""):
                async with request.form() as form:
                    body = dict(form)
                    file = body.pop("file", None)
                    for key in ("pageContext", "selectedRowIds", "readOnly", "selections"):
                        if key in body:
                            body[key] = json.loads(body[key])
                    if file:
                        attachment = await run_in_threadpool(repo.upload, session_id, file.filename,
                                                             await file.read(10 * 1024 * 1024 + 1))
                        body["fileRef"] = attachment["fileRef"]
            else:
                body = await request.json()
            if not isinstance(body, dict):
                invalid("请求格式错误。")
        except (ValueError, TypeError, AttributeError):
            invalid("请核对消息、附件和页面引用格式。")
        return {"data": await run_in_threadpool(runtime.start, repo, session_id, body, llm_gateway, vault, wait=wait)}

    @app.get("/api/v2/agent/runs/{run_id}")
    def get_agent_run(request: Request, run_id: str):
        repo = agent_sessions(request)
        return {"data": {**runtime.public_run(repo.run(run_id)), "events": repo.events(run_id)}}

    @app.get("/api/v2/agent/runs/{run_id}/events/poll")
    def poll_agent_events(request: Request, run_id: str, afterSeq: int = 0):
        repo = agent_sessions(request)
        run = runtime.public_run(repo.run(run_id))
        events = repo.events(run_id, afterSeq)
        return {"data": {"runId": run_id, "events": events, "timing": run["timing"], "status": run["status"],
                         "done": run["status"] != "running", "nextSeq": events[-1]["seq"] if events else afterSeq}}

    @app.get("/api/v2/agent/runs/{run_id}/events")
    def stream_agent_events(request: Request, run_id: str, afterSeq: int = 0):
        repo = agent_sessions(request)
        repo.run(run_id)
        cursor = request.headers.get("last-event-id", "")
        after = max(afterSeq, int(cursor) if cursor.isdecimal() and len(cursor) < 12 else 0)

        def stream():
            seq = after
            last_check = 0
            try:
                while True:
                    refresh = time.monotonic() - last_check > 1
                    run = repo.run(run_id, fresh=refresh)
                    if refresh:
                        last_check = time.monotonic()
                    for event in repo.events(run_id, seq):
                        repo.get(run["sessionId"], fresh=True)
                        seq = event["seq"]
                        yield f"id: {seq}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                    if run["status"] != "running":
                        break
                    time.sleep(.08)
            except ErpAdapterError:
                return

        return StreamingResponse(stream(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})

    @app.post("/api/v2/agent/runs/{run_id}/stop")
    def stop_agent_run(request: Request, run_id: str):
        return {"data": runtime.stop(agent_sessions(request), run_id)}

    @app.post("/api/v2/agent/runs/{run_id}/clarify")
    def clarify_agent_run(request: Request, run_id: str, body: dict, wait: bool = False):
        repo = agent_sessions(request)
        run = repo.run(run_id)
        return {"data": runtime.start(repo, run["sessionId"], body, llm_gateway, vault, parent=run_id, wait=wait)}

    @app.post("/api/v2/agent/runs/{run_id}/page-feedback")
    def post_agent_page_feedback(request: Request, run_id: str, body: dict):
        from .agent.tools_d import record_page_feedback
        return {"data": record_page_feedback(agent_sessions(request), run_id, body)}

    @app.get("/api/v2/workflows")
    def list_v2_workflows() -> dict[str, Any]:
        evolved_items = [
            {
                "id": wf["id"],
                "name": wf["name"],
                "category": f"自进化 L1 · v{wf['version']}",
                "widget": "dynamic_plan",
                "description": wf["description"],
                "samplePrompt": wf["samplePrompt"],
                "source": "evolved",
                "version": wf["version"],
                "hitCount": wf["hitCount"],
            }
            for wf in store.list_evolved_workflows(only_active=True)
            if actor_roles(_actor()[1]).intersection(wf["allowedRoles"])
            and is_permitted(get_current_actor_context()["_permissions"], "read_procedure")
        ]
        builtins = [{**w, "source": "builtin"} for w in BUILTIN_WORKFLOWS]
        return {"data": {"workflows": builtins + evolved_items}}

    @app.post("/api/v2/chat/dispatch")
    async def v2_chat_dispatch(
        request: Request,
        message: str = Form(default=""),
        approvalMode: int = Form(default=0),
        customerId: str = Form(default=""),
        file: UploadFile | None = File(default=None),
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        file_name = ""
        file_bytes: bytes | None = None
        if file is not None:
            file_name = file.filename or "upload.bin"
            file_bytes = await file.read()
        if not message.strip() and not file_bytes:
            raise HTTPException(status_code=422, detail={"code": "EMPTY_INPUT", "message": "请输入对话指令或上传文件/截图。"})
        try:
            data = dispatch_v2_chat(
                message=message,
                file_name=file_name,
                file_bytes=file_bytes,
                approval_mode=approvalMode,
                customer_id=customerId.strip() or None,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                vault=vault,
                gateway=llm_gateway,
                export_dir=cfg.export_dir,
                idempotency_key=idempotency_key,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v2/documents/erp-doc/{doctype}/{docname}/bundle")
    def get_erp_document_preview_bundle(
        doctype: str,
        docname: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        cookie_header = request.headers.get("cookie")
        operator, role = _actor()
        try:
            bundle = collect_live_erp_document_bundle(
                erpnext_base_url=cfg.erpnext_base_url,
                doctype=doctype,
                docname=docname,
                cookie_header=cookie_header,
                operator=operator,
                role=role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": bundle}

    @app.get("/api/v2/documents/erp-doc/{doctype}/{docname}/stream/{fmt}")
    def stream_erp_document_export(
        doctype: str,
        docname: str,
        fmt: str,
        request: Request,
        download: int = 0,
    ):
        cookie_header = request.headers.get("cookie")
        fmt_clean = (fmt or "").strip().lower()
        if fmt_clean not in ("pdf", "xlsx", "docx"):
            raise HTTPException(status_code=400, detail={"code": "INVALID_FORMAT", "message": "仅支持 pdf / xlsx / docx 格式。"})
        try:
            doc = fetch_live_erp_doc(
                erpnext_base_url=cfg.erpnext_base_url,
                doctype=doctype,
                docname=docname,
                cookie_header=cookie_header,
            )
            if fmt_clean == "pdf":
                content = render_erp_doc_pdf_bytes(doctype, doc)
                mime = "application/pdf"
            elif fmt_clean == "xlsx":
                content = render_erp_doc_xlsx_bytes(doctype, doc)
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                content = render_erp_doc_docx_bytes(doctype, doc)
                mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None

        filename = f"{docname}.{fmt_clean}"
        disp = "attachment" if download else "inline"
        ascii_fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in filename) or f"document.{fmt_clean}"
        encoded_name = quote(filename, safe="")
        return Response(
            content=content,
            media_type=mime,
            headers={
                "Content-Disposition": f'{disp}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/v2/documents/erp-doc/{doctype}/{docname}/preview/{fmt}")
    def preview_erp_document_export(
        doctype: str,
        docname: str,
        fmt: str,
        request: Request,
    ) -> dict[str, Any]:
        cookie_header = request.headers.get("cookie")
        fmt_clean = (fmt or "").strip().lower()
        if fmt_clean not in ("xlsx", "docx"):
            raise HTTPException(status_code=400, detail={"code": "INVALID_FORMAT", "message": "结构化预览仅支持 xlsx / docx 格式。"})
        try:
            doc = fetch_live_erp_doc(
                erpnext_base_url=cfg.erpnext_base_url,
                doctype=doctype,
                docname=docname,
                cookie_header=cookie_header,
            )
            if fmt_clean == "xlsx":
                raw = render_erp_doc_xlsx_bytes(doctype, doc)
                parsed = _parse_xlsx_bytes_preview(raw, f"{docname}.xlsx")
            else:
                raw = render_erp_doc_docx_bytes(doctype, doc)
                parsed = _parse_docx_bytes_preview(raw)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {"filename": f"{docname}.{fmt_clean}", **parsed}}

    @app.get("/api/v2/documents/erp-attachment/preview")
    def preview_erp_attachment_offline(
        fileUrl: str,
        request: Request,
    ) -> dict[str, Any]:
        cookie_header = request.headers.get("cookie")
        try:
            data = fetch_and_preview_erp_attachment(
                erpnext_base_url=cfg.erpnext_base_url,
                file_url=fileUrl,
                cookie_header=cookie_header,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v2/documents/{doc_type}/{doc_id}/files")
    def list_document_files(
        doc_type: str,
        doc_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            bundle = collect_document_files(
                doc_type=doc_type,
                doc_id=doc_id,
                operator=operator,
                role=role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {k: v for k, v in bundle.items() if k != "_internalFiles"}}

    @app.get("/api/v2/documents/{doc_type}/{doc_id}/files/{file_key}/preview")
    def preview_document_file_data(
        doc_type: str,
        doc_id: str,
        file_key: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = build_file_preview_payload(
                doc_type=doc_type,
                doc_id=doc_id,
                file_key=file_key,
                operator=operator,
                role=role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v2/documents/{doc_type}/{doc_id}/files/{file_key}/stream")
    def stream_document_file(
        doc_type: str,
        doc_id: str,
        file_key: str,
        request: Request,
        download: int = 0,
        operator: str | None = None,
        role: str | None = None,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ):
        eff_op, eff_role = _actor()
        try:
            path, filename, mime = resolve_authorized_file_path(
                doc_type=doc_type,
                doc_id=doc_id,
                file_key=file_key,
                operator=eff_op,
                role=eff_role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        disp = "attachment" if download else "inline"
        ascii_fallback = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in filename) or "document"
        encoded_name = quote(filename, safe="")
        return FileResponse(
            path=str(path),
            media_type=mime,
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f"{disp}; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_name}"
            },
        )

    # --- v2-Batch 4: L2 Dynamic Planner, Intent Memory & Personal Shortcuts ---

    @app.get("/api/v2/plans")
    def list_v2_plans(limit: int = 30) -> dict[str, Any]:
        actor = get_current_actor_context()
        plans = store.list_unmatched_intents(limit=limit, operator=actor["operator"])
        return {"data": {"plans": [check_plan_access(rec, store) for rec in plans]}}

    @app.get("/api/v2/plans/{intent_id}")
    def get_v2_plan(intent_id: str) -> dict[str, Any]:
        rec = store.get_unmatched_intent(intent_id)
        if not rec:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "找不到动态计划。"})
        return {"data": check_plan_access(rec, store)}

    @app.post("/api/v2/plans/{intent_id}/reanalyze")
    def reanalyze_v2_plan(
        intent_id: str,
        req: DynamicPlanReanalyzeRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = create_or_reanalyze_dynamic_plan(
                prompt="",
                feedback=req.feedback,
                existing_intent_id=intent_id,
                operator=operator,
                role=role,
                store=store,
                vault=vault,
                gateway=llm_gateway,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/plans/{intent_id}/execute")
    def execute_v2_plan(
        intent_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = execute_dynamic_plan(
                intent_id=intent_id,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v2/exports/{filename}")
    def download_v2_export(filename: str):
        safe_name = Path(filename).name
        if not safe_name.startswith("DYN-") or not safe_name.endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="非法导出文件名。")
        authorize_export(safe_name, store)
        target = (cfg.export_dir / safe_name).resolve()
        if not target.is_file() or not target.is_relative_to(cfg.export_dir.resolve()):
            raise HTTPException(status_code=404, detail="导出文件不存在。")
        return FileResponse(path=str(target), filename=safe_name, headers={"Cache-Control": "private, no-store"})

    @app.get("/api/v2/shortcuts")
    def list_v2_shortcuts(
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, _ = _actor()
        shortcuts = store.list_personal_shortcuts(operator)
        return {"data": {"shortcuts": [
            sc for sc in shortcuts if not sc["toolSequence"] or visible_trace(
                {"slots": sc["planTemplate"]}
            )
        ]}}

    @app.post("/api/v2/shortcuts")
    def create_v2_shortcut(
        req: PersonalShortcutCreateRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        data = save_personal_shortcut_flow(
            title=req.title,
            prompt_template=req.promptTemplate,
            intent_id=req.intentId,
            operator=operator,
            role=role,
            store=store,
        )
        return {"data": data}

    @app.post("/api/v2/shortcuts/{shortcut_id}/run")
    def run_v2_shortcut(
        shortcut_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = run_personal_shortcut_flow(
                shortcut_id=shortcut_id,
                operator=operator,
                role=role,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.delete("/api/v2/shortcuts/{shortcut_id}")
    def delete_v2_shortcut(
        shortcut_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, _ = _actor()
        deleted = store.delete_personal_shortcut(shortcut_id, operator)
        if not deleted:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "未找到本人快捷指令。"})
        return {"data": {"deleted": True, "id": shortcut_id}}

    @app.get("/api/v2/traces")
    def list_v2_traces(limit: int = 50) -> dict[str, Any]:
        actor = get_current_actor_context()
        traces = store.list_execution_traces(limit=limit, operator=None if actor["isAdmin"] else actor["operator"])
        return {"data": {"traces": [t for t in traces if visible_trace(t)]}}

    @app.get("/api/v2/traces/{trace_id}")
    def get_v2_trace(trace_id: str):
        actor = get_current_actor_context()
        trace = store.get_execution_trace(trace_id)
        if not trace:
            raise ErpAdapterError(404, "NOT_FOUND", "找不到轨迹。")
        if (not actor["isAdmin"] and trace["operator"] != actor["operator"]) or not visible_trace(trace):
            raise ErpAdapterError(403, "FORBIDDEN", "无权查看此轨迹。")
        return {"data": trace}

    # --- v2-Batch 5: L3 Weekly Sunday High-Threshold Self-Evolution & Boss Approval Workshop ---

    @app.get("/api/v2/evolution/overview")
    def get_v2_evolution_overview() -> dict[str, Any]:
        _require_boss_role(_actor()[1])
        return {"data": get_evolution_overview(store)}

    @app.put("/api/v2/evolution/config")
    def update_v2_evolution_config(
        req: EvolutionConfigUpdateRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            _require_boss_role(role)
            updated = store.set_evolution_config(req.model_dump(exclude_none=True), operator=operator)
            store.record_audit(
                operator=operator,
                role=role,
                action="update_evolution_config",
                target_type="EvolutionConfig",
                target_id="evolution_reflection_policy",
                status="OK",
                detail=updated,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {"config": updated}}

    @app.post("/api/v2/evolution/reflect")
    def trigger_v2_weekly_reflection(
        req: EvolutionReflectRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            _require_boss_role(role)
            data = run_weekly_reflection_flow(
                trigger_mode=req.triggerMode,
                operator=operator,
                role=role,
                store=store,
                vault=vault,
                gateway=llm_gateway,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/evolution/candidates/{candidate_id}/approve")
    def approve_v2_workflow_candidate(
        candidate_id: str,
        req: CandidateApproveRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = approve_workflow_candidate_flow(
                candidate_id=candidate_id,
                name_override=req.name,
                description_override=req.description,
                review_note=req.reviewNote,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/evolution/candidates/{candidate_id}/reject")
    def reject_v2_workflow_candidate(
        candidate_id: str,
        req: CandidateRejectRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = reject_workflow_candidate_flow(
                candidate_id=candidate_id,
                reason=req.reason,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/evolution/workflows/{workflow_id}/toggle")
    def toggle_v2_evolved_workflow(
        workflow_id: str,
        req: EvolvedWorkflowToggleRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = toggle_evolved_workflow_flow(
                workflow_id=workflow_id,
                status=req.status,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {"workflow": data}}

    @app.post("/api/v2/evolution/workflows/{workflow_id}/rollback")
    def rollback_v2_evolved_workflow(
        workflow_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = rollback_evolved_workflow_flow(
                workflow_id=workflow_id,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.delete("/api/v2/evolution/ignored/{cluster_key}")
    def unignore_v2_cluster(
        cluster_key: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            _require_boss_role(role)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        removed = store.remove_ignored_cluster(cluster_key)
        if not removed:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "未找到该忽略项。"})
        store.record_audit(
            operator=operator,
            role=role,
            action="remove_ignored_cluster",
            target_type="IgnoredCluster",
            target_id=cluster_key,
            status="OK",
            detail={},
        )
        return {"data": {"removed": True, "clusterKey": cluster_key}}

    # --- v2-Batch 6: Tier 3 Governed Computer Use Sandbox Fallback ---

    @app.get("/api/v2/computer-use/policy")
    def get_v2_computer_use_policy() -> dict[str, Any]:
        return {"data": {"policy": store.get_computer_use_policy()}}

    @app.put("/api/v2/computer-use/policy")
    def update_v2_computer_use_policy(
        req: ComputerUsePolicyUpdateRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            _require_boss_role(role)
            updated = store.set_computer_use_policy(req.model_dump(exclude_none=True), operator=operator)
            store.record_audit(
                operator=operator,
                role=role,
                action="update_computer_use_policy",
                target_type="ComputerUsePolicy",
                target_id="computer_use_policy",
                status="OK",
                detail=updated,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": {"policy": updated}}

    @app.get("/api/v2/computer-use/tasks")
    def list_v2_computer_use_tasks(limit: int = 30) -> dict[str, Any]:
        actor = get_current_actor_context()
        tasks = store.list_computer_use_tasks(limit=limit, operator=None if actor["isAdmin"] else actor["operator"])
        return {"data": {"tasks": [{**task, "confirmationToken": ""} if task["operator"] != actor["operator"]
                                    else task for task in tasks]}}

    @app.get("/api/v2/computer-use/tasks/{task_id}")
    def get_v2_computer_use_task(task_id: str) -> dict[str, Any]:
        task = store.get_computer_use_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "找不到受控浏览器任务。"})
        actor = get_current_actor_context()
        if task["operator"] != actor["operator"] and not actor["isAdmin"]:
            raise ErpAdapterError(403, "FORBIDDEN", "无权访问他人的浏览器任务。")
        if task["operator"] != actor["operator"]:
            task["confirmationToken"] = ""
        return {"data": task}

    @app.post("/api/v2/computer-use/tasks")
    def start_v2_computer_use_task(
        req: ComputerUseStartRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = start_computer_use_task_flow(
                prompt=req.prompt,
                target_url=req.targetUrl,
                operator=operator,
                role=role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/computer-use/tasks/{task_id}/confirm")
    def confirm_v2_computer_use_task(
        task_id: str,
        req: ComputerUseConfirmRequest,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = confirm_computer_use_task_flow(
                task_id=task_id,
                confirmation_token=req.confirmationToken,
                operator=operator,
                role=role,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v2/computer-use/tasks/{task_id}/cancel")
    def cancel_v2_computer_use_task(
        task_id: str,
        request: Request,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor()
        try:
            data = cancel_computer_use_task_flow(
                task_id=task_id,
                operator=operator,
                role=role,
                store=store,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.get("/api/v2/computer-use/tasks/{task_id}/screenshot/{step_no}")
    def get_v2_computer_use_screenshot(task_id: str, step_no: int):
        try:
            get_v2_computer_use_task(task_id)
            path = resolve_computer_use_screenshot_path(
                task_id=task_id,
                step_no=step_no,
                store=store,
                data_dir=cfg.data_dir,
            )
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return FileResponse(path=str(path), media_type="image/png", filename=path.name, headers={"Cache-Control": "private, no-store"})

    dist_dir = REPO_ROOT / "agent_web" / "dist"
    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="agent_web")

    return app


app = create_app()
