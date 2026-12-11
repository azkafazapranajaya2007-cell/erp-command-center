from datetime import datetime, timezone
from typing import Any, Literal
import uuid
from pydantic import BaseModel, Field


EventType = Literal[
    "procurement.invoice_approved",
    "risk.evaluation_completed",
    "governance.ticket_resolved",
    "ledger.posting_completed",
    "system.pipeline_triggered", "system.sandbox_reset",
]


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex[:12]}")
    correlation_id: str = Field(default_factory=lambda: f"corr_{uuid.uuid4().hex[:10]}")
    event_type: EventType
    source_service: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: dict[str, Any] = Field(default_factory=dict)


class InjectInvoiceRequest(BaseModel):
    invoice_number: str = Field(default="INV-2026-901", min_length=3)
    po_number: str = Field(default="PO-2026-001", min_length=3)
    item_code: str = Field(default="MAT-KOPI-01", min_length=2)
    billed_unit_price: float = Field(gt=0)
    price_variance_pct: float = Field(default=4.5)


class TicketDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    reviewer: str = Field(default="Azka (Operations Controller)", min_length=2)
    notes: str = Field(default="")
