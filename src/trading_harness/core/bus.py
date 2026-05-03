"""In-process asyncio event bus.

Design (per D-05, D-06, D-07):
- One asyncio.Queue(maxsize=1000) per subscriber — isolates slow consumers
- @bus.subscribe(EventType) decorator registers handler at definition time
- bus.start() spawns persistent consumer tasks (must be awaited inside running loop)
- bus.publish(event) fans out to all matching queues; returns immediately
- _halt asyncio.Event: set by KillSwitch.trigger() → publish() drops events; _consume() discards
- Subscriber exceptions: logged at ERROR with full traceback; bus continues (D-07)
"""
import asyncio
import logging
from typing import Any, Callable, Coroutine, Dict, List, Tuple, Type

import structlog

logger = structlog.get_logger(__name__)


class EventBus:
    """Typed asyncio event bus. One asyncio.Queue per subscriber for fan-out isolation.

    Lifecycle:
        bus = EventBus()

        @bus.subscribe(BarEvent)
        async def handle_bar(event: BarEvent) -> None: ...

        await bus.start()      # must be awaited inside a running event loop
        await bus.publish(event)
        bus.halt()             # called by KillSwitch — stops all delivery
    """

    def __init__(self) -> None:
        # Maps event type → list of (queue, handler) tuples registered at subscribe-time
        self._subscribers: Dict[Type, List[Tuple[asyncio.Queue, Callable]]] = {}
        self._halt: asyncio.Event = asyncio.Event()
        self._started: bool = False
        self._consumer_tasks: List[asyncio.Task] = []

    def subscribe(self, event_type: Type) -> Callable:
        """Decorator: registers handler for event_type.

        Usage:
            @bus.subscribe(BarEvent)
            async def on_bar(event: BarEvent) -> None: ...

        NOTE: subscribe() can be called before bus.start(). Consumer tasks are
        created lazily in start() — this avoids Pitfall 1 (no running event loop).
        """
        def decorator(
            handler: Callable[..., Coroutine[Any, Any, None]]
        ) -> Callable[..., Coroutine[Any, Any, None]]:
            q: asyncio.Queue = asyncio.Queue(maxsize=1000)
            self._subscribers.setdefault(event_type, []).append((q, handler))
            return handler
        return decorator

    async def start(self) -> None:
        """Spawn persistent consumer tasks. Must be called once inside a running event loop."""
        if self._started:
            return
        self._started = True
        for event_type, subscribers in self._subscribers.items():
            for queue, handler in subscribers:
                task = asyncio.create_task(
                    self._consume(queue, handler, event_type.__name__),
                    name=f"bus_consumer_{event_type.__name__}_{handler.__name__}",
                )
                self._consumer_tasks.append(task)

    async def _consume(self, queue: asyncio.Queue, handler: Callable, event_type_name: str) -> None:
        """Persistent consumer loop for one subscriber queue."""
        while True:
            event = await queue.get()
            try:
                if self._halt.is_set():
                    # Bus halted — discard event, do not call handler
                    continue
                await handler(event)
            except Exception:
                logger.error(
                    "subscriber_exception",
                    event_type=event_type_name,
                    handler=handler.__name__,
                    exc_info=True,
                )
            finally:
                queue.task_done()

    async def publish(self, event: Any) -> None:
        """Fan-out event to all subscribers of its exact type.

        Returns immediately — handlers run in background consumer tasks.
        If halt flag is set, event is dropped silently.
        """
        if self._halt.is_set():
            return
        for queue, _ in self._subscribers.get(type(event), []):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "subscriber_queue_full",
                    event_type=type(event).__name__,
                    msg="Event dropped due to backpressure — consumer is too slow",
                )

    def halt(self) -> None:
        """Engage kill switch — all subsequent publish() calls are dropped.
        Events already in queues are discarded by _consume() loops.
        Called by KillSwitch.trigger() — do not call directly from outside core/.
        """
        self._halt.set()

    def resume(self) -> None:
        """Clear halt flag. For testing only — not safe in production."""
        self._halt.clear()

    @property
    def is_halted(self) -> bool:
        return self._halt.is_set()
