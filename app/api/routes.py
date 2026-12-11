import csv
from datetime import datetime, timezone
import io
import sqlite3
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.schemas import EventEnvelope, InjectInvoiceRequest, TicketDecisionRequest

router = APIRouter(prefix="/api/v1")


def _authorize_role(request: Request, required_role: str) -> str:
    settings = request.app.state.settings
    provided_key = request.headers.get("X-API-Key", "").strip()

    if not provided_key:
        if settings.strict_rbac:
            raise HTTPException(status_code=401, detail="Missing X-API-Key header.")
        return "LEGACY_UNAUTHENTICATED"

    if provided_key == settings.controller_api_key:
        resolved_role = "CONTROLLER"
    elif provided_key == settings.operator_api_key:
        resolved_role = "OPERATOR"
    else:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key credentials.")

    if required_role == "CONTROLLER" and resolved_role != "CONTROLLER":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: CONTROLLER role required to approve/reject RED-zone tickets or reset sandbox.",
        )
    return resolved_role


@router.get("/health")
async def health_check(request: Request) -> dict:
    orchestrator = request.app.state.orchestrator
    bus_type = type(orchestrator.bus.backend).__name__
    return {
        "status": "healthy",
        "service": "erp-command-center",
        "version": "1.1.0",
        "event_bus_backend": bus_type,
        "rbac_strict": request.app.state.settings.strict_rbac,
    }


@router.get("/state")
async def get_system_state(request: Request) -> dict:
    orchestrator = request.app.state.orchestrator
    orchestrator.process_pending_events()
    return orchestrator.get_full_snapshot()


@router.post("/pipeline/trigger")
async def trigger_pipeline(request: Request) -> dict:
    role = _authorize_role(request, "OPERATOR")
    orchestrator = request.app.state.orchestrator
    evt = EventEnvelope(
        event_type="system.pipeline_triggered",
        source_service=f"control-plane-api ({role})",
        payload={"reason": "Manual operator synchronization", "role": role},
    )
    orchestrator.bus.publish_event(orchestrator.settings.stream_procurement, evt)
    await request.app.state.ws_manager.broadcast_json(evt.model_dump())
    processed = orchestrator.process_pending_events()
    return {"status": "triggered", "correlation_id": evt.correlation_id, "processed": processed}


@router.post("/events/inject-invoice")
async def inject_invoice_event(body: InjectInvoiceRequest, request: Request) -> dict:
    role = _authorize_role(request, "OPERATOR")
    orchestrator = request.app.state.orchestrator
    record = orchestrator.procure.inject_approved_invoice(
        invoice_number=body.invoice_number,
        po_number=body.po_number,
        item_code=body.item_code,
        billed_unit_price=body.billed_unit_price,
        price_variance_pct=body.price_variance_pct,
    )
    record["submitted_by_role"] = role
    evt = EventEnvelope(
        event_type="procurement.invoice_approved",
        source_service="procure-adapter",
        payload=record,
    )
    orchestrator.bus.publish_event(orchestrator.settings.stream_procurement, evt)
    await request.app.state.ws_manager.broadcast_json(evt.model_dump())
    processed = orchestrator.process_pending_events()
    return {
        "status": "published_and_processed",
        "role": role,
        "event": evt.model_dump(),
        "processed_count": processed,
        "snapshot": orchestrator.get_full_snapshot(),
    }


@router.post("/tickets/{ticket_id}/resolve")
async def resolve_governance_ticket(
    ticket_id: int, body: TicketDecisionRequest, request: Request
) -> dict:
    role = _authorize_role(request, "CONTROLLER")
    orchestrator = request.app.state.orchestrator
    try:
        resolution = orchestrator.margin.resolve_ticket(
            ticket_id=ticket_id,
            decision=body.decision,
            reviewer=f"{body.reviewer} [{role}]",
            notes=body.notes,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    evt = EventEnvelope(
        event_type="governance.ticket_resolved",
        source_service="governance-controller",
        payload=resolution,
    )
    orchestrator.bus.publish_event(orchestrator.settings.stream_procurement, evt)
    await request.app.state.ws_manager.broadcast_json(evt.model_dump())
    orchestrator.process_pending_events()

    return {
        "status": "resolved",
        "resolution": resolution,
        "snapshot": orchestrator.get_full_snapshot(),
    }


@router.get("/reports/audit-export")
async def export_audit_report(
    request: Request,
    fmt: str = Query("md", pattern="^(md|csv)$"),
) -> PlainTextResponse:
    _authorize_role(request, "OPERATOR")
    orchestrator = request.app.state.orchestrator
    orchestrator.process_pending_events()
    snap = orchestrator.get_full_snapshot()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    risk = snap.get("risk_summary", {})
    mc_list = risk.get("monte_carlo", [])
    liq = snap.get("liquidity", {})
    tickets = snap.get("pending_tickets", [])

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "generated_at",
            "sku",
            "autonomous_zone",
            "mean_profit_idr",
            "var_95_profit_idr",
            "loss_probability_pct",
            "suggested_min_price_idr",
            "recommended_action",
        ])
        for m in mc_list:
            writer.writerow([
                now_str,
                m.get("sku"),
                m.get("autonomous_zone"),
                round(m.get("mean_profit", 0), 2),
                round(m.get("var_95_profit", 0), 2),
                round(m.get("loss_probability_pct", 0), 2),
                round(m.get("suggested_min_price", 0), 2),
                m.get("recommended_action"),
            ])
        return PlainTextResponse(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="erp_audit_report.csv"'},
        )

    lines = [
        "# ERP Command Center — Executive Risk & Governance Audit Report",
        f"- **Generated At:** {now_str}",
        f"- **Calibrated Volatility:** {risk.get('calibrated_volatility_pct', 0)}% (n={risk.get('volatility_sample_count', 0)})",
        f"- **Authorized Working Capital:** Rp {int(liq.get('authorized_working_capital', 0)):,}",
        f"- **Net Cashflow:** Rp {int(liq.get('net_cashflow', 0)):,}",
        "",
        "## 1. Monte Carlo Profit-at-Risk (PaR) Matrix",
        "| SKU | Zone | Mean Profit (IDR) | VaR 95% (IDR) | Loss Prob (%) | Min Safe Price (IDR) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for m in mc_list:
        lines.append(
            f"| {m.get('sku')} | {m.get('autonomous_zone')} | "
            f"Rp {int(m.get('mean_profit', 0)):,} | Rp {int(m.get('var_95_profit', 0)):,} | "
            f"{m.get('loss_probability_pct', 0):.1f}% | Rp {int(m.get('suggested_min_price', 0)):,} |"
        )
    lines.extend(["", f"## 2. Open Human-in-the-Loop Tickets ({len(tickets)})"])
    if not tickets:
        lines.append("- No pending RED-zone approval tickets.")
    else:
        for t in tickets:
            lines.append(
                f"- **Ticket #{t['id']} ({t['sku_code']})**: Rp {t['old_price_idr']:,} -> "
                f"Rp {t['proposed_price_idr']:,} | {t['rationale']}"
            )
    return PlainTextResponse(
        content="\n".join(lines) + "\n",
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="erp_audit_report.md"'},
    )


@router.post("/system/reset-demo")
async def reset_demo_sandbox(request: Request) -> dict:
    role = _authorize_role(request, "CONTROLLER")
    orchestrator = request.app.state.orchestrator
    with orchestrator.margin._lock:
        conn = sqlite3.connect(str(orchestrator.settings.margin_db_path))
        try:
            conn.execute("UPDATE products SET selling_price_idr = 18000 WHERE sku_code = 'SKU-001';")
            conn.execute("UPDATE products SET selling_price_idr = 15000 WHERE sku_code = 'SKU-002';")
            conn.execute("DELETE FROM autonomous_actions;")
            conn.commit()
        finally:
            conn.close()

    evt = EventEnvelope(
        event_type="system.sandbox_reset",
        source_service=f"governance-controller ({role})",
        payload={"message": "Demo sandbox state restored to baseline defaults."},
    )
    orchestrator.bus.publish_event(orchestrator.settings.stream_procurement, evt)
    await request.app.state.ws_manager.broadcast_json(evt.model_dump())
    orchestrator.process_pending_events()
    return {
        "status": "reset_complete",
        "snapshot": orchestrator.get_full_snapshot(),
    }
