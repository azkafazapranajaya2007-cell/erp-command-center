import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

_FIXTURE_MARGIN = Path(__file__).resolve().parent / "fixtures" / "margin-pulse"
os.environ.setdefault("MARGIN_PULSE_DIR", str(_FIXTURE_MARGIN))
os.environ.setdefault("PROCURE_MATCH_DIR", tempfile.mkdtemp(prefix="procure_ci_"))
os.environ.setdefault("FINFLOW_LEDGER_DIR", tempfile.mkdtemp(prefix="finflow_ci_"))


from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class TestApiControlPlane(unittest.TestCase):
    def test_end_to_end_invoice_injection_and_ticket_approval(self) -> None:
        source_margin = Path(__file__).resolve().parent / "fixtures" / "margin-pulse"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sandbox_margin = tmp_path / "margin-pulse"
            shutil.copytree(source_margin / "db", sandbox_margin / "db")
            shutil.copytree(source_margin / "src", sandbox_margin / "src")
            shutil.copytree(source_margin / "data" / "samples", sandbox_margin / "data" / "samples")
            if (source_margin / "data" / "margin_pulse.db").exists():
                (sandbox_margin / "data").mkdir(parents=True, exist_ok=True)
                shutil.copy2(
                    source_margin / "data" / "margin_pulse.db",
                    sandbox_margin / "data" / "margin_pulse.db",
                )
                # Reset harga & tiket di sandbox agar skenario lonjakan biaya teruji deterministik
                conn = sqlite3.connect(str(sandbox_margin / "data" / "margin_pulse.db"))
                conn.execute("UPDATE products SET selling_price_idr = 18000 WHERE sku_code = 'SKU-001';")
                conn.execute("DELETE FROM autonomous_actions;")
                conn.commit()
                conn.close()

            settings = Settings(
                redis_url="redis://localhost:6379/0",
                procure_match_dir=tmp_path / "procure-match",
                margin_pulse_dir=sandbox_margin,
                finflow_ledger_dir=tmp_path / "finflow-ledger",
            )
            app = create_app(custom_settings=settings, use_in_memory_bus=True)

            with TestClient(app) as client:
                health = client.get("/api/v1/health")
                self.assertEqual(health.status_code, 200)

                inject_res = client.post(
                    "/api/v1/events/inject-invoice",
                    json={
                        "invoice_number": "INV-TEST-777",
                        "po_number": "PO-TEST-777",
                        "item_code": "MAT-KOPI-01",
                        "billed_unit_price": 22000,
                        "price_variance_pct": 15.0,
                    },
                )
                self.assertEqual(inject_res.status_code, 200)
                body = inject_res.json()
                self.assertGreaterEqual(len(body["snapshot"]["event_stream"]), 2)

                pending = body["snapshot"]["pending_tickets"]
                self.assertTrue(len(pending) >= 1)
                red_ticket = pending[0]
                self.assertEqual(red_ticket["sku_code"], "SKU-001")

                resolve_res = client.post(
                    f"/api/v1/tickets/{red_ticket['id']}/resolve",
                    json={
                        "decision": "APPROVE",
                        "reviewer": "Azka",
                        "notes": "Approved safe floor re-pricing",
                    },
                )
                self.assertEqual(resolve_res.status_code, 200)
                resolved_data = resolve_res.json()
                self.assertEqual(resolved_data["resolution"]["execution_status"], "HUMAN_APPROVED")
                self.assertGreater(resolved_data["resolution"]["applied_price_idr"], 18000)


if __name__ == "__main__":
    unittest.main()
