"""NATS JetStream event bus (optional multi-worker backend).

Events are derived-only: publishing is best-effort and failures are logged.
A durable pull consumer is shared by every worker using the same stream and
subscription filter, so each event is processed by exactly one worker.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Sequence
from uuid import UUID

import nats
from nats.aio.client import Client as NATS
from nats.aio.msg import Msg
from nats.js import api
from nats.js import errors as js_errors
from nats.js.client import JetStreamContext

from app.common import metrics
from app.messaging.bus import EventHandler
from app.messaging.events import Event
from app.messaging.subjects import domain_for_type, subject_for_type

logger = logging.getLogger(__name__)

_DUPLICATE_WINDOW_SECONDS = 120.0
_DEDUPE_SIZE = 2048


class NatsEventBus:
    def __init__(
        self,
        *,
        url: str,
        stream_name: str,
        subject_prefix: str = "events",
        retention_seconds: int = 86400,
        max_msgs: int = 1_000_000,
        connect_timeout_seconds: float = 2.0,
        publish_timeout_seconds: float = 2.0,
        ack_wait_seconds: int = 30,
        max_deliver: int = 5,
        max_ack_pending: int = 100,
        batch_size: int = 10,
        fetch_timeout_seconds: float = 1.0,
        name: str = "stone-agent",
    ) -> None:
        self._url = url
        self._stream = stream_name
        self._subject_prefix = subject_prefix
        self._retention_seconds = retention_seconds
        self._max_msgs = max_msgs
        self._connect_timeout = connect_timeout_seconds
        self._publish_timeout = publish_timeout_seconds
        self._ack_wait = ack_wait_seconds
        self._max_deliver = max_deliver
        self._max_ack_pending = max_ack_pending
        self._batch_size = batch_size
        self._fetch_timeout = fetch_timeout_seconds
        self._name = name

        self._handlers: dict[str, list[EventHandler]] = {}
        self._subscriptions: list[JetStreamContext.PullSubscription] = []
        self._tasks: set[asyncio.Task[None]] = set()
        self._seen: OrderedDict[UUID, None] = OrderedDict()
        self._processing = 0
        self._idle = asyncio.Condition()
        self._nc: NATS | None = None
        self._js: JetStreamContext | None = None
        self._started = False
        self._closed = False

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        if self._started:
            raise RuntimeError("subscribe() must be called before start()")
        subject = subject_for_type(event_type, prefix=self._subject_prefix)
        self._handlers.setdefault(subject, []).append(handler)

    async def start(self) -> None:
        if self._started:
            return
        if self._closed:
            raise RuntimeError("event bus is closed")

        try:
            self._nc = await nats.connect(
                self._url,
                name=f"stone-agent:{self._name}"[:120],
                connect_timeout=self._connect_timeout,
                max_reconnect_attempts=-1,
                reconnect_time_wait=1.0,
            )
            self._js = self._nc.jetstream()
            await self._ensure_stream()
            for subject in self._handlers:
                subscription = await self._ensure_consumer(subject)
                self._subscriptions.append(subscription)
                task = asyncio.create_task(
                    self._consume(subscription, subject),
                    name=f"nats-event-{subject}",
                )
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        except Exception:
            await self._close_connection()
            raise

        self._started = True

    async def publish(self, event: Event) -> None:
        domain = domain_for_type(event.event_type)
        if self._js is None or self._nc is None:
            metrics.EVENT_PUBLISH.labels(domain=domain, result="dropped_not_started").inc()
            logger.warning(
                "event bus not started; dropping event",
                extra={"event_id": str(event.event_id), "event_type": event.event_type},
            )
            return

        subject = subject_for_type(event.event_type, prefix=self._subject_prefix)
        payload = json.dumps(
            event.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        max_payload = getattr(self._nc, "max_payload", 0)
        if max_payload and len(payload) > max_payload:
            metrics.EVENT_PUBLISH.labels(domain=domain, result="dropped_oversized").inc()
            logger.warning(
                "event payload exceeds NATS max payload; dropping",
                extra={
                    "event_id": str(event.event_id),
                    "event_type": event.event_type,
                    "size": len(payload),
                    "max_payload": max_payload,
                },
            )
            return

        started = time.monotonic()
        try:
            await asyncio.wait_for(
                self._js.publish(
                    subject,
                    payload,
                    headers={"Nats-Msg-Id": str(event.event_id)},
                ),
                timeout=self._publish_timeout,
            )
        except TimeoutError:
            result = "timeout"
            logger.warning(
                "event publish timed out",
                extra={"event_id": str(event.event_id), "event_type": event.event_type},
            )
        except Exception:
            result = "error"
            logger.warning(
                "event publish failed",
                extra={"event_id": str(event.event_id), "event_type": event.event_type},
                exc_info=True,
            )
        else:
            result = "published"
        finally:
            metrics.EVENT_PUBLISH_DURATION.labels(domain=domain).observe(time.monotonic() - started)
        metrics.EVENT_PUBLISH.labels(domain=domain, result=result).inc()

    def ready(self) -> bool:
        return self._nc is not None and self._nc.is_connected and not self._closed

    async def drain(self) -> None:
        async with self._idle:
            await self._idle.wait_for(lambda: self._processing == 0)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True

        subscriptions, self._subscriptions = self._subscriptions, []
        for subscription in subscriptions:
            try:
                await asyncio.wait_for(subscription.unsubscribe(), timeout=1.0)
            except Exception:
                logger.debug("nats subscription unsubscribe failed", exc_info=True)

        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

        await self._close_connection()

    async def _close_connection(self) -> None:
        nc, self._nc = self._nc, None
        self._js = None
        if nc is not None:
            try:
                await nc.drain()
            except Exception:
                logger.debug("nats connection drain failed", exc_info=True)

    async def _ensure_stream(self) -> None:
        assert self._js is not None
        try:
            await self._js.stream_info(self._stream)
            return
        except js_errors.NotFoundError:
            pass

        config = api.StreamConfig(
            name=self._stream,
            subjects=[f"{self._subject_prefix}.>"],
            retention=api.RetentionPolicy.LIMITS,
            max_msgs=self._max_msgs,
            max_age=float(self._retention_seconds),
            storage=api.StorageType.FILE,
            discard=api.DiscardPolicy.OLD,
            duplicate_window=_DUPLICATE_WINDOW_SECONDS,
        )
        try:
            await self._js.add_stream(config)
        except js_errors.APIError as exc:
            # Another worker may have created the stream concurrently.
            try:
                await self._js.stream_info(self._stream)
            except js_errors.NotFoundError:
                raise exc from None

    async def _ensure_consumer(
        self,
        subject: str,
    ) -> JetStreamContext.PullSubscription:
        assert self._js is not None
        durable = self._consumer_name(self._stream, subject)
        config = api.ConsumerConfig(
            durable_name=durable,
            deliver_policy=api.DeliverPolicy.ALL,
            ack_policy=api.AckPolicy.EXPLICIT,
            ack_wait=self._ack_wait,
            max_deliver=self._max_deliver,
            max_ack_pending=self._max_ack_pending,
            filter_subject=subject,
        )
        try:
            await self._js.add_consumer(self._stream, config=config)
        except js_errors.APIError:
            # Existing consumer is reused; pull_subscribe below attaches to it.
            logger.debug(
                "nats consumer already exists",
                extra={"stream": self._stream, "subject": subject},
            )
        return await self._js.pull_subscribe(
            subject,
            durable=durable,
            stream=self._stream,
        )

    async def _consume(
        self,
        subscription: JetStreamContext.PullSubscription,
        subject: str,
    ) -> None:
        handlers = tuple(self._handlers.get(subject, ()))
        while not self._closed:
            try:
                messages = await subscription.fetch(
                    self._batch_size,
                    timeout=self._fetch_timeout,
                )
            except TimeoutError:
                continue
            except asyncio.CancelledError:
                raise
            except Exception:
                if self._closed:
                    logger.debug("nats consumer stopped", exc_info=True)
                    return
                metrics.EVENT_FETCH_FAILURES.inc()
                logger.warning("event fetch failed", exc_info=True)
                await asyncio.sleep(1.0)
                continue

            for message in messages:
                await self._dispatch(message, handlers)

    async def _dispatch(self, message: Msg, handlers: Sequence[EventHandler]) -> None:
        try:
            event = Event.from_dict(json.loads(message.data))
        except Exception:
            metrics.EVENT_CONSUME.labels(domain="other", result="invalid_payload").inc()
            logger.warning("invalid event payload; terminating message")
            await self._term(message)
            return

        domain = domain_for_type(event.event_type)
        deliveries = self._delivery_count(message)
        if deliveries > 1:
            metrics.EVENT_REDELIVERIES.labels(domain=domain).inc()

        if event.event_id in self._seen:
            metrics.EVENT_CONSUME.labels(domain=domain, result="duplicate").inc()
            await self._ack(message)
            return

        async with self._idle:
            self._processing += 1
        try:
            for handler in handlers:
                await handler(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            if deliveries >= self._max_deliver:
                metrics.EVENT_CONSUME.labels(domain=domain, result="handler_error_term").inc()
                logger.warning(
                    "event handler failed after max deliveries",
                    extra={
                        "event_id": str(event.event_id),
                        "event_type": event.event_type,
                    },
                    exc_info=True,
                )
                await self._term(message)
            else:
                metrics.EVENT_CONSUME.labels(domain=domain, result="handler_error_nak").inc()
                await self._nak(message)
            return
        finally:
            async with self._idle:
                self._processing -= 1
                self._idle.notify_all()

        self._remember(event.event_id)
        await self._ack(message)
        metrics.EVENT_CONSUME.labels(domain=domain, result="success").inc()

    def _delivery_count(self, message: Msg) -> int:
        try:
            metadata = message.metadata
        except Exception:
            metadata = None
        if metadata is None:
            metrics.EVENT_DELIVERY_METADATA_ERRORS.inc()
            return 1
        return int(metadata.num_delivered)

    def _remember(self, event_id: UUID) -> None:
        self._seen[event_id] = None
        while len(self._seen) > _DEDUPE_SIZE:
            self._seen.popitem(last=False)

    async def _ack(self, message: Msg) -> None:
        try:
            await message.ack()
        except Exception:
            metrics.EVENT_ACK_FAILURES.labels(op="ack").inc()
            logger.debug("nats ack failed", exc_info=True)

    async def _nak(self, message: Msg) -> None:
        try:
            await message.nak()
        except Exception:
            metrics.EVENT_ACK_FAILURES.labels(op="nak").inc()
            logger.debug("nats nak failed", exc_info=True)

    async def _term(self, message: Msg) -> None:
        try:
            await message.term()
        except Exception:
            metrics.EVENT_ACK_FAILURES.labels(op="term").inc()
            logger.debug("nats term failed", exc_info=True)

    @staticmethod
    def _consumer_name(stream: str, subject: str) -> str:
        digest = hashlib.sha256(f"{stream}:{subject}".encode()).hexdigest()[:16]
        return f"stone-{digest}"


__all__ = ["NatsEventBus"]
