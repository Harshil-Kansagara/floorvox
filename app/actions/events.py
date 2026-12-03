from __future__ import annotations
import asyncio
from contextlib import contextmanager

from app.models.actions import Action

class ActionEvents:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[Action]] = set()
        
    @contextmanager
    def subscribe(self):
        queue: asyncio.Queue[Action] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)
    
    def publish(self, action: Action) -> None:
        for queue in list(self._subscribers):
            if not queue.full():
                queue.put_nowait(action.model_copy(deep=True))