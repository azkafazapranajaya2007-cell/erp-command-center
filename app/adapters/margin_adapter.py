from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import sqlite3
import sys
import threading
from typing import Any, Optional


class MarginPulseAdapter:
    def __init__(self, margin_pulse_dir: Path, procure_db_path: Path) -> None:
        self.margin_pulse_dir = margin_pulse_dir
        self.procure_db_path = procure_db_path
        self.db_path = margin_pulse_dir / "data" / "margin_pulse.db"
        self.schema_path = margin_pulse_dir / "db" / "schema.sql"
        self.samples_dir = margin_pulse_dir / "data" / "samples"
        self._lock = threading.RLock()

        if str(margin_pulse_dir) not in sys.path:
            sys.path.insert(0, str(margin_pulse_dir))

        self._bootstrap_db()

    def _open_conn(self) -> sqlite3.Connection:
        from src.db import get_connection

        conn = get_connection(self.db_path)
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    def _bootstrap_db(self) -> None:
        from src.db import fetch_products_and_costs, init_db, load_samples_from_csv

        with self._lock:
            conn = self._open_conn()
            try:
                init_db(conn, self.schema_path)
                if not fetch_products_and_costs(conn) and self.samples_dir.exists():
                    load_samples_from_csv(conn, self.samples_dir)
                    conn.commit()
            finally:
                conn.close()

    def evaluate_and_optimize(
        self,
        working_capital_budget: Decimal,
        iterations: int = 5_000,
        apply_self_heal: bool = True,
        injected_item_code: Optional[str] = None,
        injected_unit_cost: Optional[float] = None,
    ) -> dict[str, Any]:
        from src.autonomous import (
            PortfolioSkuInput,
            VolatilityProfile,
            enforce_self_healing_guardrails,
            optimize_production_portfolio,
            run_monte_carlo_par,
        )
        from src.db import fetch_products_and_costs
        from src.erp_connector import calibrate_cost_volatility, sync_costs_from_procure_match

        with self._lock:
            cal_vol, sample_n = calibrate_cost_volatility(self.procure_db_path, fallback_vol=0.06)
            sync_changes = []
            if self.procure_db_path.exists():
                conn_sync = self._open_conn()
                try:
                    sync_changes = sync_costs_from_procure_match(conn_sync, self.procure_db_path)
                    # Sinkronisasi langsung berdasarkan item_code/SKU dari event Control Plane
                    if injected_item_code and injected_unit_cost is not None:
                        code_upper = injected_item_code.strip().upper()
                        target_sku = "SKU-002" if ("KENTANG" in code_upper or "002" in code_upper) else "SKU-001"
                        comp_row = conn_sync.execute(
                            "SELECT id, component_name, unit_cost_idr FROM cost_components WHERE sku_code = ? ORDER BY unit_cost_idr DESC LIMIT 1;",
                            (target_sku,),
                        ).fetchone()
                        if comp_row:
                            conn_sync.execute(
                                "UPDATE cost_components SET unit_cost_idr = ? WHERE id = ?;",
                                (int(round(injected_unit_cost)), comp_row[0]),
                            )
                    conn_sync.commit()
                finally:
                    conn_sync.close()

            conn = self._open_conn()
            try:
                products_and_costs = fetch_products_and_costs(conn)
            finally:
                conn.close()

            profile = VolatilityProfile(cost_std_pct=cal_vol, iterations=iterations)
            mc_results = []
            portfolio_inputs = []

            for product, costs in products_and_costs:
                unit_vc = sum(costs, Decimal("0"))
                mc = run_monte_carlo_par(
                    sku=product.sku_code,
                    base_price=product.selling_price_idr,
                    base_variable_cost=unit_vc,
                    fixed_cost_allocation=product.fixed_cost_monthly_idr,
                    expected_units=int(product.planned_units_monthly),
                    profile=profile,
                )
                mc_results.append(mc)
                portfolio_inputs.append(
                    PortfolioSkuInput(
                        sku=product.sku_code,
                        name=product.name,
                        selling_price=product.selling_price_idr,
                        unit_variable_cost=unit_vc,
                        fixed_cost=product.fixed_cost_monthly_idr,
                        max_demand_units=int(product.planned_units_monthly),
                        autonomous_zone=mc.autonomous_zone,
                    )
                )

            opt_result = optimize_production_portfolio(portfolio_inputs, working_capital_budget)

            decisions = []
            if apply_self_heal:
                conn_heal = self._open_conn()
                try:
                    decisions = enforce_self_healing_guardrails(conn_heal, mc_results)
                    # Pastikan setiap SKU zona RED memiliki tiket PENDING_APPROVAL terbuka di antrean
                    now_iso = datetime.now(timezone.utc).isoformat()
                    for m in mc_results:
                        if str(m.autonomous_zone).startswith("RED"):
                            existing = conn_heal.execute(
                                "SELECT id FROM autonomous_actions WHERE sku_code = ? AND execution_status = 'PENDING_APPROVAL';",
                                (m.sku,),
                            ).fetchone()
                            if not existing:
                                prod_row = conn_heal.execute(
                                    "SELECT selling_price_idr FROM products WHERE sku_code = ?;",
                                    (m.sku,),
                                ).fetchone()
                                old_p = int(prod_row[0]) if prod_row else 18000
                                new_p = max(int(round(float(m.suggested_min_price))), old_p + 2000)
                                conn_heal.execute(
                                    """
                                    INSERT INTO autonomous_actions (
                                        sku_code, autonomous_zone, action_type, execution_status,
                                        old_price_idr, proposed_price_idr, applied_price_idr, rationale, created_at
                                    ) VALUES (?, 'RED [APPROVAL_GATE]', 'FLOOR_REPRICE', 'PENDING_APPROVAL', ?, ?, ?, ?, ?);
                                    """,
                                    (
                                        m.sku,
                                        old_p,
                                        new_p,
                                        old_p,
                                        f"Loss probability reached {float(m.loss_probability_pct):.1f}% (VaR 95%: Rp {int(m.var_95_profit):,}). Raise floor price to protect contribution margin.",
                                        now_iso,
                                    ),
                                )
                    conn_heal.commit()
                finally:
                    conn_heal.close()

            return {
                "calibrated_volatility_pct": round(cal_vol * 100.0, 2),
                "volatility_sample_count": sample_n,
                "synced_components": [
                    {
                        "sku_code": c.sku_code,
                        "component_name": c.component_name,
                        "old_cost_idr": float(c.old_cost_idr),
                        "new_cost_idr": float(c.new_cost_idr),
                        "delta_pct": float(c.delta_pct),
                    }
                    for c in sync_changes
                ],
                "monte_carlo": [
                    {
                        "sku": m.sku,
                        "mean_profit": float(m.mean_profit),
                        "median_profit": float(m.median_profit),
                        "var_95_profit": float(m.var_95_profit),
                        "loss_probability_pct": float(m.loss_probability_pct),
                        "suggested_min_price": float(m.suggested_min_price),
                        "autonomous_zone": m.autonomous_zone,
                        "recommended_action": m.recommended_action,
                    }
                    for m in mc_results
                ],
                "portfolio_raw": opt_result,
                "portfolio": {
                    "budget_limit": float(opt_result.budget_limit),
                    "budget_used": float(opt_result.budget_used),
                    "budget_remaining": float(opt_result.budget_remaining),
                    "total_net_profit": float(opt_result.total_net_profit),
                    "allocations": [
                        {
                            "sku": a.sku,
                            "name": a.name,
                            "allocated_units": a.allocated_units,
                            "max_demand_units": a.max_demand_units,
                            "working_capital_used": float(a.working_capital_used),
                            "expected_net_profit": float(a.expected_net_profit),
                            "decision_note": a.decision_note,
                        }
                        for a in opt_result.allocations
                    ],
                },
                "guardrail_decisions": [
                    {
                        "sku": d.sku,
                        "autonomous_zone": d.autonomous_zone,
                        "execution_status": d.execution_status,
                        "old_price_idr": d.old_price_idr,
                        "proposed_price_idr": d.proposed_price_idr,
                        "applied_price_idr": d.applied_price_idr,
                        "rationale": d.rationale,
                    }
                    for d in decisions
                ],
            }

    def list_pending_tickets(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._open_conn()
            try:
                rows = conn.execute(
                    """
                    SELECT id, sku_code, autonomous_zone, action_type, execution_status,
                           old_price_idr, proposed_price_idr, applied_price_idr, rationale, created_at
                    FROM autonomous_actions
                    WHERE execution_status = 'PENDING_APPROVAL'
                    ORDER BY id DESC;
                    """
                ).fetchall()
                return [
                    {
                        "id": r[0],
                        "sku_code": r[1],
                        "autonomous_zone": r[2],
                        "action_type": r[3],
                        "execution_status": r[4],
                        "old_price_idr": r[5],
                        "proposed_price_idr": r[6],
                        "applied_price_idr": r[7],
                        "rationale": r[8],
                        "created_at": r[9],
                    }
                    for r in rows
                ]
            finally:
                conn.close()

    def resolve_ticket(
        self, ticket_id: int, decision: str, reviewer: str, notes: str = ""
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._open_conn()
            try:
                row = conn.execute(
                    """
                    SELECT id, sku_code, old_price_idr, proposed_price_idr, execution_status
                    FROM autonomous_actions
                    WHERE id = ?;
                    """,
                    (ticket_id,),
                ).fetchone()
                if not row:
                    raise KeyError(f"Ticket #{ticket_id} not found.")

                _, sku_code, old_price, proposed_price, status = row
                if status != "PENDING_APPROVAL":
                    raise ValueError(f"Ticket #{ticket_id} is already {status}.")

                if decision == "APPROVE":
                    conn.execute(
                        "UPDATE products SET selling_price_idr = ? WHERE sku_code = ?;",
                        (proposed_price, sku_code),
                    )
                    new_status = "HUMAN_APPROVED"
                    applied_price = proposed_price
                else:
                    new_status = "HUMAN_REJECTED"
                    applied_price = old_price

                audit_note = f"[{new_status} by {reviewer}] {notes}".strip()
                conn.execute(
                    """
                    UPDATE autonomous_actions
                    SET execution_status = ?, applied_price_idr = ?, rationale = rationale || ' | ' || ?
                    WHERE id = ?;
                    """,
                    (new_status, applied_price, audit_note, ticket_id),
                )
                conn.commit()
                return {
                    "ticket_id": ticket_id,
                    "sku_code": sku_code,
                    "decision": decision,
                    "execution_status": new_status,
                    "old_price_idr": old_price,
                    "applied_price_idr": applied_price,
                    "reviewer": reviewer,
                }
            finally:
                conn.close()
