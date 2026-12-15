"""FastAPI application for AI-Native ERP Agent Service (Batch 1 Walking Skeleton)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import REPO_ROOT, Settings
from .erp.erpnext import ErpNextBusinessApiAdapter
from .erp.port import ErpAdapter, ErpAdapterError
from .erp.synthetic import SyntheticErpAdapter
from .llm.gateway import BYOKGateway, LLMGatewayError
from .llm.presets import PROVIDER_PRESETS, SUPPORTED_PROTOCOLS, SUPPORTED_PROVIDER_TYPES
from .security import SecretVault, mask_api_key
from .storage import AgentStore
from .workflows.quotation_flow import confirm_quotation_mode1_flow, run_quotation_walking_skeleton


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


class ConfirmQuotationRequest(BaseModel):
    confirmNote: str = Field(default="", max_length=500)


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


def _select_erp_adapter(settings: Settings) -> ErpAdapter:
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
    return SyntheticErpAdapter()


def create_app(
    *,
    settings: Settings | None = None,
    erp_adapter: ErpAdapter | None = None,
    gateway: BYOKGateway | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    store = AgentStore(cfg.db_path)
    vault = SecretVault(cfg.key_file_path, env_key=cfg.master_key_env)
    erp = erp_adapter or _select_erp_adapter(cfg)
    llm_gateway = gateway or BYOKGateway()

    app = FastAPI(title="AI-Native ERP Agent Service", version="0.1.0-batch1")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Expose internals on state for clean testing & Batch 2-6 extensibility
    app.state.settings = cfg
    app.state.store = store
    app.state.vault = vault
    app.state.erp = erp
    app.state.gateway = llm_gateway

    def _actor(x_operator: str | None, x_role: str | None) -> tuple[str, str]:
        operator = (x_operator or "sales_clerk_01").strip()
        role = (x_role or "sales_clerk").strip()
        return operator, role

    @app.get("/health")
    def health() -> dict[str, Any]:
        active = store.get_active_provider()
        return {
            "status": "ok",
            "version": "v1.0-batch1",
            "erp": erp.health(),
            "activeModel": _public_provider_view(active) if active else None,
        }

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
        operator, role = _actor(x_operator, x_role)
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

    # --- L3 Master Options & Batch 1 Quotation Walking Skeleton ---

    @app.get("/api/v1/erp/quotation-options")
    def get_quotation_options(
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor(x_operator, x_role)
        try:
            data = erp.get_quotation_options(operator=operator, role=role)
        except ErpAdapterError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from None
        return {"data": data}

    @app.post("/api/v1/chat/quotation")
    def chat_create_quotation(
        req: ChatQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, Any]:
        operator, role = _actor(x_operator, x_role)
        idem = (idempotency_key or f"qtn-{uuid.uuid4().hex[:12]}").strip()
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

    @app.get("/api/v1/quotations")
    def list_quotations() -> dict[str, Any]:
        return {"data": {"quotations": store.list_quotation_records(limit=30)}}

    @app.get("/api/v1/quotations/{quotation_id}")
    def get_quotation(quotation_id: str) -> dict[str, Any]:
        rec = store.get_quotation_record(quotation_id)
        if not rec:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "找不到该报价单。"})
        return {"data": rec}

    @app.post("/api/v1/quotations/{quotation_id}/confirm")
    def confirm_quotation(
        quotation_id: str,
        req: ConfirmQuotationRequest,
        x_operator: str | None = Header(default=None),
        x_role: str | None = Header(default=None),
    ) -> dict[str, Any]:
        operator, role = _actor(x_operator, x_role)
        try:
            result = confirm_quotation_mode1_flow(
                quotation_id=quotation_id,
                operator=operator,
                role=role,
                confirm_note=req.confirmNote,
                erp=erp,
                store=store,
                export_dir=cfg.export_dir,
            )
        except ErpAdapterError as exc:
            store.record_audit(
                operator=operator,
                role=role,
                action="confirm_quotation_mode1",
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
            raise HTTPException(status_code=404, detail="报价单模板文件不存在。")
        path = Path(rec["exportXlsxPath"])
        if not path.exists():
            raise HTTPException(status_code=404, detail="报价单模板文件已被清理。")
        return FileResponse(
            path=str(path),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{rec['erpQuotationId']}.xlsx",
        )

    @app.get("/api/v1/audit-logs")
    def list_audit_logs() -> dict[str, Any]:
        return {"data": {"logs": store.list_audit_logs(limit=40)}}

    dist_dir = REPO_ROOT / "agent_web" / "dist"
    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="agent_web")

    return app


app = create_app()
