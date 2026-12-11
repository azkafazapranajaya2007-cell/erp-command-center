import unittest

from app.event_bus import ErpEventBus, InMemoryStreamBackend
from app.schemas import EventEnvelope


class TestErpEventBus(unittest.TestCase):
    def test_publish_consume_and_ack(self) -> None:
        backend = InMemoryStreamBackend()
        bus = ErpEventBus(backend)
        bus.register_streams("erp:procurement")

        received: list[EventEnvelope] = []
        evt = EventEnvelope(
            event_type="procurement.invoice_approved",
            source_service="procure-adapter",
            payload={"invoice_number": "INV-100", "billed_unit_price": 15000},
        )
        msg_id = bus.publish_event("erp:procurement", evt)
        self.assertTrue(msg_id)

        count = bus.consume_batch("erp:procurement", "worker-1", received.append)
        self.assertEqual(count, 1)
        self.assertEqual(received[0].payload["invoice_number"], "INV-100")

        # Konsumsi kedua harus kosong karena sudah di-ack oleh consumer group
        second_count = bus.consume_batch("erp:procurement", "worker-1", received.append)
        self.assertEqual(second_count, 0)

    def test_dead_letter_queue_on_handler_failure(self) -> None:
        backend = InMemoryStreamBackend()
        bus = ErpEventBus(backend, dlq_stream="erp:dlq")
        bus.register_streams("erp:risk_engine")

        evt = EventEnvelope(
            event_type="risk.evaluation_completed",
            source_service="margin-worker",
            payload={"sku": "SKU-001"},
        )
        bus.publish_event("erp:risk_engine", evt)

        def broken_handler(_: EventEnvelope) -> None:
            raise RuntimeError("Simulated downstream timeout")

        processed = bus.consume_batch("erp:risk_engine", "worker-err", broken_handler)
        self.assertEqual(processed, 0)
        self.assertEqual(backend.stream_length("erp:dlq"), 1)


if __name__ == "__main__":
    unittest.main()
