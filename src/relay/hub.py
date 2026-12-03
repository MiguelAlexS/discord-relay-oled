"""Own open stream subscriptions and signal demand."""
import asyncio
from contextlib import contextmanager

from .events import Event

SNAPSHOT = object()
OVERFLOW = object()


class Hub:
    def __init__(self):
        self.subscribers = {}
        self.reactions = {}

    def watching(self, channel):
        return bool(self.subscribers.get(channel))

    def _seed(self, channel, message):
        counts = self.reactions.setdefault(channel, {})
        return counts.setdefault(message["id"], {r["emoji"]: r["count"] for r in message["reactions"]})

    def seed_history(self, event):
        for message in event.payload["messages"]:
            counts = self._seed(event.payload["channel"], message)
            message["reactions"] = [{"emoji": emoji, "count": n} for emoji, n in counts.items()]

    def _send(self, streams, event):
        for queue in tuple(streams):
            if queue.full():
                # Disconnect slow readers so EventSource can recover from fresh history.
                streams.remove(queue)
                queue.get_nowait()
                queue.put_nowait(OVERFLOW)
            else:
                queue.put_nowait(event)

    def publish(self, event):
        payload = event.payload
        channel = payload["channel"]
        streams = self.subscribers.get(channel)
        if not streams:
            return
        seen = self.reactions.get(channel, {})
        if event.name == "message":
            self._seed(channel, payload)
        elif event.name == "edit" and payload["id"] not in seen:
            return
        elif event.name == "delete":
            ids = [id_ for id_ in payload["ids"] if id_ in seen]
            if not ids:
                return
            event = Event("delete", {**payload, "ids": ids})
        elif event.name in ("reaction_delta", "reaction_clear"):
            counts = seen.get(payload["message"])
            if counts is None:
                return
            emoji = payload["emoji"]
            if event.name == "reaction_delta":
                count = max(0, counts.get(emoji, 0) + payload["delta"])
                if count:
                    counts[emoji] = count
                else:
                    counts.pop(emoji, None)
                event = Event("reaction", {"channel": channel, "message": payload["message"],
                                           "emoji": emoji, "count": count})
            elif emoji is None:
                counts.clear()
            else:
                counts.pop(emoji, None)
        self._send(streams, event)

    def ready(self):
        self.reactions.clear()
        for streams in self.subscribers.values():
            self._send(streams, SNAPSHOT)

    @contextmanager
    def subscribe(self, gateway, channel):
        queue = asyncio.Queue(maxsize=64)
        streams = self.subscribers.setdefault(channel, set())
        streams.add(queue)
        gateway.demand(True)
        if gateway.lifecycle.state == "Live":
            queue.put_nowait(SNAPSHOT)
        try:
            yield queue
        finally:
            streams.discard(queue)
            if not streams and self.subscribers.get(channel) is streams:
                self.subscribers.pop(channel, None)
                self.reactions.pop(channel, None)
            gateway.demand(False)
