"""Event bus port supporting Kafka (production/Docker) and partitioned In-Memory bus."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class EventEnvelope:
    event_id: str
    topic: str
    partition_key: str
    event_type: str
    aggregate_type: str
    aggregate_id: str
    payload: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)
    partition: int = 0
    offset: int = 0


EventHandler = Callable[[EventEnvelope], Awaitable[None]]


class EventBusPort(ABC):
    backend_name: str

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    def subscribe(self, topic: str, handler: EventHandler) -> None: ...

    @abstractmethod
    async def publish(self, envelope: EventEnvelope) -> None: ...

    @abstractmethod
    def health(self) -> dict[str, object]: ...


class InMemoryEventBus(EventBusPort):
    """Partitioned async pub/sub bus preserving per-key ordering semantics."""

    backend_name = "memory"

    def __init__(self, num_partitions: int = 4) -> None:
        self.num_partitions = num_partitions
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._offsets: dict[tuple[str, int], int] = defaultdict(int)
        self._published_count = 0
        self._delivered_count = 0
        self._queue: asyncio.Queue[EventEnvelope] = asyncio.Queue()
        self._worker_task: asyncio.Task[None] | None = None
        self._running = False

    def _partition_for_key(self, key: str) -> int:
        digest = hashlib.md5(key.encode("utf-8")).hexdigest()
        return int(digest, 16) % self.num_partitions

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._worker_task = asyncio.create_task(self._dispatch_loop())

    async def stop(self) -> None:
        self._running = False
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        if handler not in self._subscribers[topic]:
            self._subscribers[topic].append(handler)

    async def publish(self, envelope: EventEnvelope) -> None:
        part = self._partition_for_key(envelope.partition_key)
        envelope.partition = part
        envelope.offset = self._offsets[(envelope.topic, part)]
        self._offsets[(envelope.topic, part)] += 1
        self._published_count += 1
        await self._queue.put(envelope)

    async def dispatch_direct(self, envelope: EventEnvelope) -> None:
        """Process an envelope immediately (used by deterministic tests / DLQ replay)."""
        handlers = list(self._subscribers.get(envelope.topic, []))
        for handler in handlers:
            await handler(envelope)
            self._delivered_count += 1

    async def _dispatch_loop(self) -> None:
        while self._running:
            try:
                envelope = await asyncio.wait_for(self._queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            try:
                await self.dispatch_direct(envelope)
            except Exception:
                logger.exception(
                    "Unhandled error dispatching event %s on topic %s",
                    envelope.event_id,
                    envelope.topic,
                )
            finally:
                self._queue.task_done()

    def queue_depth(self) -> int:
        return self._queue.qsize()

    def health(self) -> dict[str, object]:
        return {
            "backend": self.backend_name,
            "status": "UP",
            "partitions": self.num_partitions,
            "published_count": self._published_count,
            "delivered_count": self._delivered_count,
            "queue_depth": self._queue.qsize(),
            "topics": sorted(self._subscribers.keys()),
        }


class KafkaEventBus(EventBusPort):
    """Production Kafka adapter built on `aiokafka` with keyed partitioning."""

    backend_name = "kafka"

    def __init__(
        self, bootstrap_servers: str, client_id: str, consumer_group: str
    ) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.client_id = client_id
        self.consumer_group = consumer_group
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._producer: Any = None
        self._consumer: Any = None
        self._consumer_task: asyncio.Task[None] | None = None
        self._running = False
        self._published_count = 0
        self._delivered_count = 0

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        if handler not in self._subscribers[topic]:
            self._subscribers[topic].append(handler)

    async def start(self) -> None:
        from aiokafka import AIOKafkaConsumer, AIOKafkaProducer  # type: ignore[import-not-found]

        self._producer = AIOKafkaProducer(
            bootstrap_servers=self.bootstrap_servers,
            client_id=self.client_id,
            acks="all",
            enable_idempotence=True,
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: k.encode("utf-8"),
        )
        await self._producer.start()
        topics = sorted(self._subscribers.keys())
        if topics:
            self._consumer = AIOKafkaConsumer(
                *topics,
                bootstrap_servers=self.bootstrap_servers,
                group_id=self.consumer_group,
                enable_auto_commit=False,
                auto_offset_reset="earliest",
                value_deserializer=lambda b: json.loads(b.decode("utf-8")),
            )
            await self._consumer.start()
            self._running = True
            self._consumer_task = asyncio.create_task(self._consume_loop())

    async def stop(self) -> None:
        self._running = False
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass
        if self._consumer is not None:
            await self._consumer.stop()
        if self._producer is not None:
            await self._producer.stop()

    async def publish(self, envelope: EventEnvelope) -> None:
        if self._producer is None:
            raise RuntimeError("KafkaEventBus producer not started")
        body = {
            "event_id": envelope.event_id,
            "topic": envelope.topic,
            "partition_key": envelope.partition_key,
            "event_type": envelope.event_type,
            "aggregate_type": envelope.aggregate_type,
            "aggregate_id": envelope.aggregate_id,
            "payload": envelope.payload,
            "headers": envelope.headers,
        }
        await self._producer.send_and_wait(
            envelope.topic, value=body, key=envelope.partition_key
        )
        self._published_count += 1

    async def _consume_loop(self) -> None:
        assert self._consumer is not None
        while self._running:
            try:
                async for msg in self._consumer:
                    raw = msg.value
                    envelope = EventEnvelope(
                        event_id=raw["event_id"],
                        topic=msg.topic,
                        partition_key=raw["partition_key"],
                        event_type=raw["event_type"],
                        aggregate_type=raw["aggregate_type"],
                        aggregate_id=raw["aggregate_id"],
                        payload=raw["payload"],
                        headers=raw.get("headers", {}),
                        partition=msg.partition,
                        offset=msg.offset,
                    )
                    for handler in self._subscribers.get(msg.topic, []):
                        await handler(envelope)
                        self._delivered_count += 1
                    await self._consumer.commit()
                    if not self._running:
                        break
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Kafka consume loop error; backing off 2s")
                await asyncio.sleep(2.0)

    def health(self) -> dict[str, object]:
        return {
            "backend": self.backend_name,
            "status": "UP" if self._producer is not None else "DOWN",
            "bootstrap_servers": self.bootstrap_servers,
            "published_count": self._published_count,
            "delivered_count": self._delivered_count,
            "topics": sorted(self._subscribers.keys()),
        }


def build_event_bus(settings: Settings) -> EventBusPort:
    if settings.event_bus_backend.lower() == "kafka":
        try:
            import aiokafka  # noqa: F401, type: ignore[import-not-found]

            return KafkaEventBus(
                bootstrap_servers=settings.kafka_bootstrap_servers,
                client_id=settings.kafka_client_id,
                consumer_group=settings.kafka_consumer_group,
            )
        except Exception as exc:
            logger.warning(
                "Kafka adapter unavailable (%s); falling back to in-memory event bus",
                exc,
            )
    return InMemoryEventBus()
