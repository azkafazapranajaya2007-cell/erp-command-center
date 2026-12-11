from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Any


class ProcureMatchAdapter:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS purchase_orders (
                po_number TEXT PRIMARY KEY,
                vendor_name TEXT NOT NULL,
                item_code TEXT NOT NULL,
                ordered_qty INTEGER NOT NULL CHECK (ordered_qty > 0),
                unit_price REAL NOT NULL CHECK (unit_price >= 0),
                currency TEXT NOT NULL DEFAULT 'IDR',
                status TEXT NOT NULL DEFAULT 'OPEN',
                created_at TEXT NOT NULL,
                tax_rate_pct REAL NOT NULL DEFAULT 0.0,
                fx_rate_to_base REAL NOT NULL DEFAULT 1.0
            );
            CREATE TABLE IF NOT EXISTS vendor_invoices (
                invoice_number TEXT PRIMARY KEY,
                po_number TEXT NOT NULL,
                vendor_name TEXT NOT NULL,
                billed_qty INTEGER NOT NULL CHECK (billed_qty > 0),
                billed_unit_price REAL NOT NULL CHECK (billed_unit_price >= 0),
                invoice_date TEXT NOT NULL,
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
            );
            CREATE TABLE IF NOT EXISTS po_line_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                po_number TEXT NOT NULL,
                line_no INTEGER NOT NULL CHECK (line_no > 0),
                item_code TEXT NOT NULL,
                ordered_qty INTEGER NOT NULL CHECK (ordered_qty > 0),
                unit_price REAL NOT NULL CHECK (unit_price >= 0),
                tax_rate_pct REAL,
                UNIQUE(po_number, line_no),
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
            );
            CREATE TABLE IF NOT EXISTS audit_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT NOT NULL,
                po_number TEXT NOT NULL,
                vendor_name TEXT NOT NULL,
                ordered_qty INTEGER NOT NULL,
                received_qty INTEGER NOT NULL,
                billed_qty INTEGER NOT NULL,
                po_unit_price REAL NOT NULL,
                billed_unit_price REAL NOT NULL,
                price_variance_pct REAL NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                evaluated_at TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT 'IDR',
                tax_rate_pct REAL NOT NULL DEFAULT 0.0,
                fx_rate_to_base REAL NOT NULL DEFAULT 1.0,
                net_amount_base REAL NOT NULL DEFAULT 0.0,
                tax_amount_base REAL NOT NULL DEFAULT 0.0,
                gross_amount_base REAL NOT NULL DEFAULT 0.0,
                risk_score REAL NOT NULL DEFAULT 0.0,
                anomaly_flags TEXT NOT NULL DEFAULT '',
                override_status TEXT,
                override_reason TEXT,
                overridden_by TEXT,
                overridden_at TEXT,
                FOREIGN KEY (invoice_number) REFERENCES vendor_invoices(invoice_number),
                FOREIGN KEY (po_number) REFERENCES purchase_orders(po_number)
            );
            """
        )
        return conn

    def inject_approved_invoice(
        self,
        invoice_number: str,
        po_number: str,
        item_code: str,
        billed_unit_price: float,
        price_variance_pct: float = 4.5,
    ) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        vendor_name = "PT Nusantara Bahan Baku"
        qty = 100
        po_unit_price = round(billed_unit_price / (1.0 + (price_variance_pct / 100.0)), 2)
        net_amount = round(billed_unit_price * qty, 2)

        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO purchase_orders (
                        po_number, vendor_name, item_code, ordered_qty, unit_price,
                        currency, status, created_at, tax_rate_pct, fx_rate_to_base
                    ) VALUES (?, ?, ?, ?, ?, 'IDR', 'CLOSED', ?, 0.0, 1.0);
                    """,
                    (po_number, vendor_name, item_code, qty, po_unit_price, now_iso),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO po_line_items (
                        po_number, line_no, item_code, ordered_qty, unit_price, tax_rate_pct
                    ) VALUES (?, 1, ?, ?, ?, 0.0);
                    """,
                    (po_number, item_code, qty, po_unit_price),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO vendor_invoices (
                        invoice_number, po_number, vendor_name, billed_qty, billed_unit_price, invoice_date
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (invoice_number, po_number, vendor_name, qty, billed_unit_price, now_iso[:10]),
                )
                conn.execute(
                    """
                    INSERT INTO audit_results (
                        invoice_number, po_number, vendor_name, ordered_qty, received_qty, billed_qty,
                        po_unit_price, billed_unit_price, price_variance_pct, status, reason,
                        evaluated_at, currency, net_amount_base, gross_amount_base
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'APPROVED', ?, ?, 'IDR', ?, ?);
                    """,
                    (
                        invoice_number,
                        po_number,
                        vendor_name,
                        qty,
                        qty,
                        qty,
                        po_unit_price,
                        billed_unit_price,
                        price_variance_pct,
                        f"Control Plane verified invoice for {item_code}",
                        now_iso,
                        net_amount,
                        net_amount,
                    ),
                )
                conn.commit()
                return {
                    "invoice_number": invoice_number,
                    "po_number": po_number,
                    "item_code": item_code,
                    "billed_unit_price": billed_unit_price,
                    "price_variance_pct": price_variance_pct,
                    "evaluated_at": now_iso,
                }
            finally:
                conn.close()

    def get_recent_audits(self, limit: int = 10) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            return []
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT id, invoice_number, po_number, billed_unit_price,
                           price_variance_pct, COALESCE(override_status, status) AS effective_status,
                           evaluated_at
                    FROM audit_results
                    ORDER BY id DESC
                    LIMIT ?;
                    """,
                    (limit,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
