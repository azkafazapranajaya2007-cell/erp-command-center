"""
Redis Streams Event Bus with Consumer Groups, Idempotent Ack, & Dead-Letter Queue (DLQ).
Supports both real Redis backend and an in-memory fallback adapter for fast isolated unit testing.
"""

from collections import defaultdict
import json
from typing import Any, Callable, Protocol
import uuid

import redis

from app.schemas import EventEnvelope


class StreamBackend(Protocol):
    def ensure_group(self, stream: str, group: str) -> None: ...
    def publish(self, stream: str, fields: dict[str, str]) -> str: ...
    def read_group(
        self, stream: str, group: str, consumer: str, count: int = 10, block_ms: int = 100
    ) -> list[tuple[str, dict[str, str]]]: ...
    def ack(self, stream: str, group: str, message_id: str) -> None: ...
    def stream_length(self, stream: str) -> int: ...
    def recent_entries(self, stream: str, count: int = 20) -> list[tuple[str, dict[str, str]]]: ...


class RedisStreamBackend:
    def __init__(self, redis_url: str) -> None:
        self.client = redis.Redis.from_url(redis_url, decode_responses=True)

    def ensure_group(self, stream: str, group: str) -> None:
        try:
            self.client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def publish(self, stream: str, fields: dict[str, str]) -> str:
        return str(self.client.xadd(stream, fields))

    def read_group(
        self, stream: str, group: str, consumer: str, count: int = 10, block_ms: int = 100
    ) -> list[tuple[str, dict[str, str]]]:
        response = self.client.xreadgroup(
            groupname=group,
            consumername=consumer,
            streams={stream: ">"},
            count=count,
            block=block_ms,
        )
        if not response:
            return []
        _, entries = response[0]
        return [(str(msg_id), dict(data)) for msg_id, data in entries]

    def ack(self, stream: str, group: str, message_id: str) -> None:
        self.client.xack(stream, group, message_id)

    def stream_length(self, stream: str) -> int:
        if not self.client.exists(stream):
            return 0
        return int(self.client.xlen(stream))

    def recent_entries(self, stream: str, count: int = 20) -> list[tuple[str, dict[str, str]]]:
        if not self.client.exists(stream):
            return []
        entries = self.client.xrevrange(stream, count=count)
        return [(str(msg_id), dict(data)) for msg_id, data in entries]


class InMemoryStreamBackend:
    """Deterministic in-memory Redis Streams emulator for fast unit tests."""

    def __init__(self) -> None:
        self._streams: dict[str, list[tuple[str, dict[str, str]]]] = defaultdict(list)
        self._cursors: dict[tuple[str, str], int] = defaultdict(int)
        self._acked: dict[tuple[str, str], set[str]] = defaultdict(set)

    def ensure_group(self, stream: str, group: str) -> None:
        _ = self._streams[stream]
        _ = self._cursors[(stream, group)]

    def publish(self, stream: str, fields: dict[str, str]) -> str:
        msg_id = f"{len(self._streams[stream]) + 1}-{uuid.uuid4().hex[:6]}"
        self._streams[stream].append((msg_id, dict(fields)))
        return msg_id

    def read_group(
        self, stream: str, group: str, consumer: str, count: int = 10, block_ms: int = 100
    ) -> list[tuple[str, dict[str, str]]]:
        entries = self._streams[stream]
        idx = self._cursors[(stream, group)]
        batch = entries[idx : idx + count]
        self._cursors[(stream, group)] = idx + len(batch)
        return batch

    def ack(self, stream: str, group: str, message_id: str) -> None:
        self._acked[(stream, group)].add(message_id)

    def stream_length(self, stream: str) -> int:
        return len(self._streams[stream])

    def recent_entries(self, stream: str, count: int = 20) -> list[tuple[str, dict[str, str]]]:
        return list(reversed(self._streams[stream][-count:]))


class ErpEventBus:
    def __init__(
        self,
        backend: StreamBackend,
        consumer_group: str = "erp-control-plane-group",
        dlq_stream: str = "erp:dlq",
    ) -> None:
        self.backend = backend
        self.consumer_group = consumer_group
        self.dlq_stream = dlq_stream

    def register_streams(self, *streams: str) -> None:
        for stream in streams:
            self.backend.ensure_group(stream, self.consumer_group)

    def publish_event(self, stream: str, envelope: EventEnvelope) -> str:
        payload_json = envelope.model_dump_json()
        return self.backend.publish(
            stream,
            {
                "event_id": envelope.event_id,
                "correlation_id": envelope.correlation_id,
                "event_type": envelope.event_type,
                "source_service": envelope.source_service,
                "envelope": payload_json,
            },
        )

    def consume_batch(
        self,
        stream: str,
        consumer_name: str,
        handler: Callable[[EventEnvelope], Any],
        count: int = 10,
        block_ms: int = 100,
    ) -> int:
        self.backend.ensure_group(stream, self.consumer_group)
        entries = self.backend.read_group(
            stream=stream,
            group=self.consumer_group,
            consumer=consumer_name,
            count=count,
            block_ms=block_ms,
        )
        processed = 0
        for msg_id, raw_fields in entries:
            try:
                envelope = EventEnvelope.model_validate_json(raw_fields["envelope"])
                handler(envelope)
                self.backend.ack(stream, self.consumer_group, msg_id)
                processed += 1
            except Exception as exc:
                self.backend.publish(
                    self.dlq_stream,
                    {
                        "failed_stream": stream,
                        "failed_message_id": msg_id,
                        "error": str(exc),
                        "raw_payload": json.dumps(raw_fields),
                    },
                )
                self.backend.ack(stream, self.consumer_group, msg_id)
        return processed

    def get_recent_events(self, stream: str, count: int = 20) -> list[EventEnvelope]:
        entries = self.backend.recent_entries(stream, count=count)
        result: list[EventEnvelope] = []
        for _, raw_fields in entries:
            if "envelope" in raw_fields:
                result.append(EventEnvelope.model_validate_json(raw_fields["envelope"]))
        return result
