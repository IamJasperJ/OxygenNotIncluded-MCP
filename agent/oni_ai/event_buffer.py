"""Bounded, arrival-ordered notification storage for the MCP connection."""

import asyncio
from collections import deque
from collections.abc import Callable

from .protocol import BridgeDisconnected, Event, EventBatch


class EventBuffer:
    def __init__(self, capacity: int = 500) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self.capacity = capacity
        self._events: deque[Event] = deque()
        self._seqs: deque[int] = deque()
        self._next_seq = 0
        self._dropped = 0
        self._changed = asyncio.Event()

    def push(self, event: Event) -> None:
        if len(self._events) == self.capacity:
            self._events.popleft()
            self._seqs.popleft()
            self._dropped += 1
        self._next_seq += 1
        self._seqs.append(self._next_seq)
        self._events.append(event)
        self.notify()

    def notify(self) -> None:
        self._changed.set()

    def clear_notification(self) -> None:
        self._changed.clear()

    async def wait_for_change(self, timeout_seconds: float) -> None:
        await asyncio.wait_for(self._changed.wait(), timeout_seconds)

    def mark(self) -> int:
        return self._next_seq + 1

    def since(self, seq: int) -> list[tuple[int, Event]]:
        return [(s, event) for s, event in zip(self._seqs, self._events) if s >= seq]

    def consume_seqs(self, seqs: set[int]) -> None:
        if not seqs:
            return
        retained_events: deque[Event] = deque()
        retained_seqs: deque[int] = deque()
        for s, event in zip(self._seqs, self._events):
            if s not in seqs:
                retained_seqs.append(s)
                retained_events.append(event)
        self._seqs = retained_seqs
        self._events = retained_events

    def has_match(self, events: list[str]) -> bool:
        return any("*" in events or event["method"] in events for event in self._events)

    def _take(self, events: list[str], *, timed_out: bool) -> EventBatch:
        matched: list[Event] = []
        retained: deque[Event] = deque()
        retained_seqs: deque[int] = deque()
        for s, event in zip(self._seqs, self._events):
            if "*" in events or event["method"] in events:
                matched.append(event)
            else:
                retained.append(event)
                retained_seqs.append(s)
        self._events = retained
        self._seqs = retained_seqs
        dropped = self._dropped
        self._dropped = 0
        return {"events": matched, "dropped": dropped, "timed_out": timed_out}

    async def wait(
        self,
        events: list[str],
        timeout_seconds: float,
        connected: Callable[[], bool],
    ) -> EventBatch:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while True:
            # No awaits between clearing, inspecting and starting the wait.
            self._changed.clear()
            if self.has_match(events):
                return self._take(events, timed_out=False)
            if not connected():
                raise BridgeDisconnected("桥接连接已断开")
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return self._take(events, timed_out=True)
            try:
                await asyncio.wait_for(self._changed.wait(), remaining)
            except TimeoutError:
                # Recheck storage at the deadline before declaring a timeout.
                if self.has_match(events):
                    return self._take(events, timed_out=False)
                return self._take(events, timed_out=True)
