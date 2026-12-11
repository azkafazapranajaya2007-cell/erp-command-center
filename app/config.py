from dataclasses import dataclass
import os
from pathlib import Path
import shutil


def _resolve_margin_dir(home: Path) -> Path:
    env_dir = os.getenv("MARGIN_PULSE_DIR")
    if env_dir:
        return Path(env_dir)
    local_dir = home / "margin-pulse"
    if (local_dir / "src").exists():
        return local_dir

    # Cloud / CI self-contained fallback runtime
    repo_root = Path(__file__).resolve().parent.parent
    bundled_fixture = repo_root / "tests" / "fixtures" / "margin-pulse"
    runtime_dir = Path(os.getenv("ERP_RUNTIME_DIR", "/tmp/erp_cloud_runtime")) / "margin-pulse"
    if not (runtime_dir / "src").exists() and bundled_fixture.exists():
        runtime_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(bundled_fixture, runtime_dir, dirs_exist_ok=True)
    return runtime_dir


@dataclass(frozen=True)
class Settings:
    redis_url: str
    procure_match_dir: Path
    margin_pulse_dir: Path
    finflow_ledger_dir: Path
    operator_api_key: str = "op-demo-2026"
    controller_api_key: str = "ctrl-exec-2026"
    strict_rbac: bool = False
    stream_procurement: str = "erp:procurement"
    stream_risk: str = "erp:risk_engine"
    stream_ledger: str = "erp:ledger"
    stream_dlq: str = "erp:dlq"
    consumer_group: str = "erp-control-plane-group"

    @property
    def procure_db_path(self) -> Path:
        return self.procure_match_dir / "procure_match.db"

    @property
    def margin_db_path(self) -> Path:
        return self.margin_pulse_dir / "data" / "margin_pulse.db"

    @property
    def finflow_db_path(self) -> Path:
        return self.finflow_ledger_dir / "data" / "finflow_db.json"


def load_settings() -> Settings:
    home = Path.home()
    margin_dir = _resolve_margin_dir(home)
    is_cloud_fallback = str(margin_dir).startswith("/tmp/") or not (home / "margin-pulse" / "src").exists()
    default_base = Path(os.getenv("ERP_RUNTIME_DIR", "/tmp/erp_cloud_runtime")) if is_cloud_fallback else home

    return Settings(
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        procure_match_dir=Path(os.getenv("PROCURE_MATCH_DIR", str(default_base / "procure-match"))),
        margin_pulse_dir=margin_dir,
        finflow_ledger_dir=Path(os.getenv("FINFLOW_LEDGER_DIR", str(default_base / "finflow-ledger"))),
        operator_api_key=os.getenv("ERP_OPERATOR_KEY", "op-demo-2026"),
        controller_api_key=os.getenv("ERP_CONTROLLER_KEY", "ctrl-exec-2026"),
        strict_rbac=os.getenv("ERP_STRICT_RBAC", "false").lower() in ("1", "true", "yes"),
    )
