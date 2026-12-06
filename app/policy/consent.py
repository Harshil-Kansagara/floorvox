from __future__ import annotations

import asyncio
import re
from collections import defaultdict, deque
from datetime import UTC, datetime

YES = {
    "haan", "han", "ha", "haa", "ji", "jee", "hanji", "haanji", "sahi", "theek", "thik", "ok",
    "okay", "yes", "confirm", "done", "chalega",
    "हाँ", "हां", "हा", "जी", "सही", "ठीक",
    "હા", "હાં", "બરાબર", "ઠીક", "સાચું", "જી",
}  # fmt: skip
NO = {
    "nahi", "nahin", "nai", "na", "no", "mat", "ruko", "rukiye", "galat", "cancel", "wait",
    "नहीं", "नही", "ना", "मत", "रुको", "गलत",
    "ના", "નહીં", "નહિ", "ખોટું", "રોકો",
}  # fmt: skip
# Letters and combining marks of Latin, Devanagari and Gujarati, but not the danda (।, ॥),
# which Hindi uses as a full stop and would otherwise stick to the last word ("हां।").
WORD = re.compile(r"[\wऀ-ॣ०-ॿ઀-૿]+", re.UNICODE)


def classify(text: str) -> bool | None:
    """True for a clear yes, False for any no, None when neither was said."""
    words = {w.lower() for w in WORD.findall(text)}
    if words & NO:
        return False
    if words & YES:
        return True
    return None


class ConsentTracker:
    """Remembers what the supervisor said, with when, per voice session."""

    def __init__(self, clock=lambda: datetime.now(UTC)) -> None:
        self._now = clock
        self._said: dict[str, deque[tuple[datetime, str]]] = defaultdict(lambda: deque(maxlen=50))
        self._spoke: dict[str, deque[datetime]] = defaultdict(lambda: deque(maxlen=20))

    def heard(self, session_id: str, text: str) -> None:
        if text and text.strip():
            self._said[session_id].append((self._now(), text.strip()))

    def recent(self, session_id: str, seconds: float = 180) -> str:
        """Everything the supervisor said in this session in the last few minutes."""
        since = self._now().timestamp() - seconds
        return " ".join(
            text for at, text in self._said.get(session_id, ()) if at.timestamp() >= since
        )

    def agent_spoke(self, session_id: str) -> None:
        """FloorVox started a spoken reply (e.g. the read-back)."""
        self._spoke[session_id].append(self._now())

    def forget(self, session_id: str) -> None:
        self._said.pop(session_id, None)
        self._spoke.pop(session_id, None)

    def answer(self, session_id: str, proposed_at: datetime) -> str:
        """The supervisor's latest answer to a proposal.

        That is what they said since FloorVox last started speaking before their latest words
        (normally the read-back, or a repeated question), and never anything from before the
        proposal. This keeps out the report itself (its transcript can arrive just after the
        proposal, and "40... nahi, 45" must not count as a no) and an earlier unclear answer.
        """
        said = [(at, text) for at, text in self._said.get(session_id, ()) if at >= proposed_at]
        if not said:
            return ""
        latest = said[-1][0]
        starts = [at for at in self._spoke.get(session_id, ()) if proposed_at <= at <= latest]
        since = starts[-1] if starts else proposed_at
        return " ".join(text for at, text in said if at >= since)

    async def wait_for_answer(
        self, session_id: str, proposed_at: datetime, timeout_s: float = 2.5
    ) -> tuple[bool | None, str]:
        """The transcript can arrive slightly after the model's tool call, so wait briefly."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            text = self.answer(session_id, proposed_at)
            verdict = classify(text)
            if verdict is not None or loop.time() >= deadline:
                return verdict, text
            await asyncio.sleep(0.1)
