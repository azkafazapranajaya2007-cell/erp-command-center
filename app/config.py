from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    redis_url: str
    procure_match_dir: Path
    margin_pulse_dir: Path
    finflow_ledger_dir: Path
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
    return Settings(
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        procure_match_dir=Path(os.getenv("PROCURE_MATCH_DIR", str(home / "procure-match"))),
        margin_pulse_dir=Path(os.getenv("MARGIN_PULSE_DIR", str(home / "margin-pulse"))),
        finflow_ledger_dir=Path(os.getenv("FINFLOW_LEDGER_DIR", str(home / "finflow-ledger"))),
    )
