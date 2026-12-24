"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    host: str
    port: int
    db_path: Path
    plugins_dir: Path
    trust_proxy_headers: bool = True

    @classmethod
    def from_env(cls) -> "AppConfig":
        default_base = str(Path(__file__).resolve().parent.parent)
        base_dir = Path(os.environ.get("MESH_BASE_DIR", default_base))
        return cls(
            host=os.environ.get("MESH_HOST", "0.0.0.0"),
            port=int(os.environ.get("MESH_PORT", "8830")),
            db_path=Path(os.environ.get("MESH_DB_PATH", str(base_dir / "data" / "mesh.db"))),
            plugins_dir=Path(os.environ.get("MESH_PLUGINS_DIR", str(base_dir / "plugins"))),
            trust_proxy_headers=os.environ.get("MESH_TRUST_PROXY_HEADERS", "true").lower()
            in ("1", "true", "yes", "on"),
        )
