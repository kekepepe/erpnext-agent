"""Configuration for agent_service."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    export_dir: Path
    key_file_path: Path
    erp_mode: str  # auto | erpnext | synthetic
    erpnext_base_url: str
    erpnext_api_key: str
    erpnext_api_secret: str
    master_key_env: str
    cors_origins: tuple[str, ...]

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("AGENT_ERP_DATA_DIR", str(SERVICE_ROOT / "data"))).resolve()
        data_dir.mkdir(parents=True, exist_ok=True)
        export_dir = data_dir / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        origins_raw = os.getenv(
            "AGENT_ERP_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8096,http://127.0.0.1:8096",
        )
        origins = tuple(item.strip() for item in origins_raw.split(",") if item.strip())
        return cls(
            data_dir=data_dir,
            db_path=data_dir / "agent_erp.db",
            export_dir=export_dir,
            key_file_path=data_dir / ".master.key",
            erp_mode=os.getenv("ERP_BACKEND_MODE", "auto").strip().lower(),
            erpnext_base_url=os.getenv("ERPNEXT_BASE_URL", "http://localhost:8080").rstrip("/"),
            erpnext_api_key=os.getenv("ERPNEXT_API_KEY", "").strip(),
            erpnext_api_secret=os.getenv("ERPNEXT_API_SECRET", "").strip(),
            master_key_env=os.getenv("AGENT_ERP_MASTER_KEY", "").strip(),
            cors_origins=origins,
        )
