import asyncio
from decimal import Decimal
from typing import Any, Callable, Coroutine, Optional

from app.adapters.finflow_adapter import FinFlowAdapter
from app.adapters.margin_adapter import MarginPulseAdapter
from app.adapters.procure_adapter import ProcureMatchAdapter
from app.config import Settings
from app.event_bus import ErpEventBus
from app.schemas import EventEnvelope


class AutonomousPipelineOrchestrator:
    """
    Event-driven pipeline orchestrator bridging Redis Streams and the 3 domain adapters.
    """

    def __init__(
        self,
        settings: Settings,
        bus: ErpEventBus,
        procure: ProcureMatchAdapter,
        margin: MarginPulseAdapter,
        finflow: FinFlowAdapter,
        broadcaster: Optional[Callable[[dict[str, Any]], Coroutine[Any, Any, None]]] = None,
    ) -> None:
        self.settings = settings
        self.bus = bus
        self.procure = procure
        self.margin = margin
        self.finflow = finflow
        self.broadcaster = broadcaster
        self.latest_evaluation: dict[str, Any] = {}
        self.bus.register_streams(
            settings.stream_procurement,
            settings.stream_risk,
            settings.stream_ledger,
        )

    def _emit_ws(self, envelope: EventEnvelope) -> None:
        if not self.broadcaster:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.broadcaster(envelope.model_dump()))
        except RuntimeError:
            pass

    def handle_procurement_event(self, event: EventEnvelope) -> None:
        liq = self.finflow.get_liquidity_snapshot()
        budget_dec = Decimal(str(liq["authorized_decimal"]))

        item_code = event.payload.get("item_code") if event.event_type == "procurement.invoice_approved" else None
        unit_cost = event.payload.get("billed_unit_price") if event.event_type == "procurement.invoice_approved" else None

        eval_result = self.margin.evaluate_and_optimize(
            working_capital_budget=budget_dec,
            iterations=5_000,
            apply_self_heal=True,
            injected_item_code=item_code,
            injected_unit_cost=unit_cost,
        )
        clean_eval = {k: v for k, v in eval_result.items() if k != "portfolio_raw"}
        self.latest_evaluation = clean_eval

        risk_evt = EventEnvelope(
            correlation_id=event.correlation_id,
            event_type="risk.evaluation_completed",
            source_service="margin-worker",
            payload={
                "calibrated_volatility_pct": clean_eval["calibrated_volatility_pct"],
                "authorized_budget": clean_eval["portfolio"]["budget_limit"],
                "total_net_profit": clean_eval["portfolio"]["total_net_profit"],
                "monte_carlo": clean_eval["monte_carlo"],
                "guardrail_decisions": clean_eval["guardrail_decisions"],
            },
        )
        self.bus.publish_event(self.settings.stream_risk, risk_evt)
        self._emit_ws(risk_evt)

        ledger_records = self.finflow.post_portfolio_allocations(eval_result["portfolio_raw"])
        ledger_evt = EventEnvelope(
            correlation_id=event.correlation_id,
            event_type="ledger.posting_completed",
            source_service="finflow-worker",
            payload={"records": ledger_records},
        )
        self.bus.publish_event(self.settings.stream_ledger, ledger_evt)
        self._emit_ws(ledger_evt)

    def process_pending_events(self) -> int:
        total = 0
        total += self.bus.consume_batch(
            self.settings.stream_procurement,
            "control-plane-procure-consumer",
            self.handle_procurement_event,
            count=20,
            block_ms=10,
        )
        return total

    def get_full_snapshot(self) -> dict[str, Any]:
        liq = self.finflow.get_liquidity_snapshot()
        if not self.latest_evaluation:
            eval_result = self.margin.evaluate_and_optimize(
                working_capital_budget=Decimal(str(liq["authorized_decimal"])),
                iterations=3_000,
                apply_self_heal=False,
            )
            self.latest_evaluation = {k: v for k, v in eval_result.items() if k != "portfolio_raw"}

        recent_events: list[dict[str, Any]] = []
        for stream_name in (
            self.settings.stream_procurement,
            self.settings.stream_risk,
            self.settings.stream_ledger,
        ):
            for evt in self.bus.get_recent_events(stream_name, count=10):
                recent_events.append(evt.model_dump())

        recent_events.sort(key=lambda x: x["timestamp"], reverse=True)

        return {
            "liquidity": {k: v for k, v in liq.items() if k != "authorized_decimal"},
            "evaluation": self.latest_evaluation,
            "pending_tickets": self.margin.list_pending_tickets(),
            "recent_audits": self.procure.get_recent_audits(limit=8),
            "event_stream": recent_events[:20],
        }
