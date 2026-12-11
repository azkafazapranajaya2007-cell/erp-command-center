from fastapi import APIRouter, HTTPException, Request

from app.schemas import EventEnvelope, InjectInvoiceRequest, TicketDecisionRequest

router = APIRouter(prefix="/api/v1")


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "erp-command-center"}


@router.get("/state")
async def get_system_state(request: Request) -> dict:
    orchestrator = request.app.state.orchestrator
    orchestrator.process_pending_events()
    return orchestrator.get_full_snapshot()


@router.post("/pipeline/trigger")
async def trigger_pipeline(request: Request) -> dict:
    orchestrator = request.app.state.orchestrator
    evt = EventEnvelope(
        event_type="system.pipeline_triggered",
        source_service="control-plane-api",
        payload={"reason": "Manual operator synchronization"},
    )
    orchestrator.bus.publish_event(orchestrator.settings.stream_procurement, evt)
    await request.app.state.ws_manager.broadcast_json(evt.model_dump())
    processed = orchestrator.process_pending_events()
    return {"status": "triggered", "correlation_id": evt.correlation_id, "processed": processed}


@router.post("/events/inject-invoice")
async def inject_invoice_event(body: InjectInvoiceRequest, request: Request) -> dict:
    orchestrator = request.app.state.orchestrator
    record = orchestrator.procure.inject_approved_invoice(
        invoice_number=body.invoice_number,
        po_number=body.po_number,
        item_code=body.item_code,
        billed_unit_price=body.billed_unit_price,
        price_variance_pct=body.price_variance_pct,
    )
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
        "event": evt.model_dump(),
        "processed_count": processed,
        "snapshot": orchestrator.get_full_snapshot(),
    }


@router.post("/tickets/{ticket_id}/resolve")
async def resolve_governance_ticket(
    ticket_id: int, body: TicketDecisionRequest, request: Request
) -> dict:
    orchestrator = request.app.state.orchestrator
    try:
        resolution = orchestrator.margin.resolve_ticket(
            ticket_id=ticket_id,
            decision=body.decision,
            reviewer=body.reviewer,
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
