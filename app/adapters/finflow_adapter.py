from decimal import Decimal
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any


class FinFlowAdapter:
    def __init__(self, finflow_db_path: Path, margin_pulse_dir: Path) -> None:
        self.finflow_db_path = finflow_db_path
        self._lock = threading.RLock()
        if str(margin_pulse_dir) not in sys.path:
            sys.path.insert(0, str(margin_pulse_dir))

    def _ensure_db(self) -> dict[str, Any]:
        with self._lock:
            self.finflow_db_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.finflow_db_path.exists():
                seed = {
                    "allocation_rules": {"needs": 50.0, "savings": 30.0, "growth": 20.0},
                    "transactions": [
                        {
                            "id": "TX-001",
                            "date": "2026-12-01",
                            "tx_type": "INCOME",
                            "bucket": "growth",
                            "category": "Initial Working Capital Seed",
                            "amount": 2500000.0,
                            "note": "Control plane bootstrap seed",
                        }
                    ],
                }
                tmp_file = self.finflow_db_path.with_suffix(".tmp")
                tmp_file.write_text(json.dumps(seed, indent=4), encoding="utf-8")
                os.replace(tmp_file, self.finflow_db_path)
            return json.loads(self.finflow_db_path.read_text(encoding="utf-8"))

    def get_liquidity_snapshot(self) -> dict[str, Any]:
        from src.erp_connector import fetch_available_working_capital

        with self._lock:
            data = self._ensure_db()
            snap = fetch_available_working_capital(self.finflow_db_path)
            bucket_totals = {"needs": 0.0, "savings": 0.0, "growth": 0.0}
            for tx in data.get("transactions", []):
                b = tx.get("bucket", "")
                if b in bucket_totals:
                    bucket_totals[b] += float(tx.get("amount", 0.0))

            return {
                "total_income": float(snap.total_income),
                "total_outflow": float(snap.total_outflow),
                "net_cashflow": float(snap.net_cashflow),
                "authorized_working_capital": float(snap.authorized_working_capital),
                "authorized_decimal": snap.authorized_working_capital,
                "bucket_totals": bucket_totals,
                "recent_transactions": list(reversed(data.get("transactions", [])[-8:])),
            }

    def post_portfolio_allocations(self, portfolio_raw: Any) -> list[dict[str, Any]]:
        from src.erp_connector import push_portfolio_to_finflow

        with self._lock:
            self._ensure_db()
            records = push_portfolio_to_finflow(portfolio_raw, self.finflow_db_path)
            return [
                {
                    "tx_id": r.tx_id,
                    "tx_type": r.tx_type,
                    "bucket": r.bucket,
                    "category": r.category,
                    "amount": float(r.amount),
                    "status": r.status,
                }
                for r in records
            ]
