"""One supervisor's voice conversation: bridges the browser WebSocket and the live agent.

Browser -> server: binary frames of 16 kHz PCM16 mic audio, or JSON control messages
    {"type": "text", "text": "..."}   typed input (fallback when it is too loud to speak)
    {"type": "audio_end"}             the mic was switched off
Server -> browser: binary frames of 24 kHz PCM16 reply audio, or JSON events
    ready, heard, said, latency, interrupted, turn_complete, go_away, error, session_end,
    action (a proposal or decision for this session, for the confirmation card),
    safety (safety steps from the plant's SOPs, shown in full on the screen),
    usage (Gemini's token counts for a turn, for the cost in the evaluation)
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import Callable

from fastapi import WebSocket
from google.adk.agents import LiveRequestQueue
from google.adk.events import Event
from google.genai import types

from app.actions.events import ActionEvents
from app.models.actions import Action, ActionStatus
from app.policy.consent import ConsentTracker
from app.voice.audio import IN_MIME, AudioClock, EnergyEndTracker, parse_duration
from app.voice.latency import LatencyRecorder, TurnTimer
from app.voice.runner import LiveAgentRunner

logger = logging.getLogger("floorvox.voice")


class VoiceSession:
    """Runs two loops until either side ends: upstream (mic to agent), downstream (agent to ear)."""

    def __init__(
        self,
        websocket: WebSocket,
        runner: LiveAgentRunner,
        recorder: LatencyRecorder,
        consent: ConsentTracker,
        events: ActionEvents,
        user_id: str = "supervisor",
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._ws = websocket
        self._runner = runner
        self._recorder = recorder
        self._consent = consent
        self._events = events
        self._user_id = user_id
        self.session_id = uuid.uuid4().hex
        self._now = clock
        self._audio_clock = AudioClock()
        self._energy = EnergyEndTracker()
        self._turn = TurnTimer()
        self._replying = False
        self._notified: set[tuple] = set()

    async def run(self) -> None:
        queue = LiveRequestQueue()
        await self._ws.send_json({"type": "ready", "session_id": self.session_id})
        # Subscribe before the agent starts, so no proposal can be published unseen.
        with self._events.subscribe() as updates:
            await self._run_loops(queue, updates)

    async def _run_loops(self, queue: LiveRequestQueue, updates: asyncio.Queue) -> None:
        upstream = asyncio.create_task(self._upstream(queue), name="voice-upstream")
        downstream = asyncio.create_task(self._downstream(queue), name="voice-downstream")
        actions = asyncio.create_task(self._action_updates(queue, updates), name="voice-actions")
        tasks = {upstream, downstream, actions}
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if not task.cancelled() and task.exception():
                    error = task.exception()
                    logger.error("Voice session failed: %s", error, exc_info=error)
                    await self._safe_send({"type": "error", "message": str(error)[:200]})
        finally:
            # Runs on normal end and when the server cancels this session (shutdown, client
            # gone), so neither loop outlives the WebSocket and the Live connection is closed.
            queue.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._consent.forget(self.session_id)

    # Browser -> agent

    async def _upstream(self, queue: LiveRequestQueue) -> None:
        while True:
            message = await self._ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("bytes"):
                self._on_audio(queue, message["bytes"])
            elif message.get("text"):
                self._on_control(queue, json.loads(message["text"]))

    def _on_audio(self, queue: LiveRequestQueue, chunk: bytes) -> None:
        now = self._now()
        self._audio_clock.add(len(chunk), now)
        self._energy.feed(chunk, now)
        queue.send_realtime(types.Blob(data=chunk, mime_type=IN_MIME))

    def _on_control(self, queue: LiveRequestQueue, message: dict) -> None:
        kind = message.get("type")
        if kind == "text" and message.get("text", "").strip():
            self._turn.reset()
            self._turn.text_sent(self._now())
            self._consent.heard(self.session_id, message["text"])
            queue.send_content(
                types.Content(role="user", parts=[types.Part(text=message["text"].strip())])
            )
        elif kind == "audio_end":
            queue.send_audio_stream_end()

    # Agent -> browser

    async def _downstream(self, queue: LiveRequestQueue) -> None:
        events = self._runner.stream(queue, self._user_id, self.session_id)
        try:
            async for event in events:
                await self._on_event(event)
        finally:
            await events.aclose()  # close the Live connection now, not when garbage-collected
        await self._safe_send({"type": "session_end"})

    async def _on_event(self, event: Event) -> None:
        if event.error_code:
            await self._ws.send_json(
                {"type": "error", "message": event.error_message or event.error_code}
            )
        if event.voice_activity:
            self._on_voice_activity(event.voice_activity)
        if event.input_transcription and event.input_transcription.text:
            # Gemini 3.x sends one finished transcript per utterance; older models send pieces
            # and then the whole. Both go to the consent check (a repeat changes nothing).
            self._consent.heard(self.session_id, event.input_transcription.text)
            await self._send_transcript("heard", event.input_transcription)
        # Reply audio goes out before its transcript: the ear is waiting, the screen is not.
        for part in (event.content.parts or []) if event.content else []:
            blob = part.inline_data
            if blob and blob.data and (blob.mime_type or "").startswith("audio/"):
                await self._on_reply_audio(blob.data)
        if event.output_transcription and event.output_transcription.text:
            await self._send_transcript("said", event.output_transcription)
        for response in event.get_function_responses():
            card = (response.response or {}).get("screen_card")
            if card:  # safety steps for the screen, shown in full even when only named aloud
                await self._ws.send_json({"type": "safety", "card": card})
        if event.interrupted:
            self._turn.reset()
            self._replying = False
            await self._ws.send_json({"type": "interrupted"})
        if event.turn_complete:
            self._turn.reset()
            self._replying = False
            await self._ws.send_json({"type": "turn_complete"})
        if event.go_away:
            await self._ws.send_json({"type": "go_away"})
        if event.usage_metadata:
            await self._ws.send_json({"type": "usage", **usage_counts(event.usage_metadata)})

    def _on_voice_activity(self, activity: types.VoiceActivity) -> None:
        kind = activity.voice_activity_type
        if kind == types.VoiceActivityType.ACTIVITY_START:
            self._turn.reset()
        elif kind == types.VoiceActivityType.ACTIVITY_END:
            offset = parse_duration(activity.audio_offset)
            decided_at = self._audio_clock.time_at(offset) if offset is not None else None
            speech_end_at = (
                self._energy.last_voice_before(decided_at) if decided_at is not None else None
            )
            self._turn.vad_end(decided_at, speech_end_at)

    async def _on_reply_audio(self, data: bytes) -> None:
        if not self._replying:
            self._replying = True
            self._consent.agent_spoke(self.session_id)
        latency = self._turn.first_audio(self._now(), self._energy.last_voice_at)
        if latency:
            self._recorder.record(latency)
            await self._ws.send_json({"type": "latency", **latency.model_dump()})
        await self._ws.send_bytes(data)

    # Actions -> browser (confirmation card) and decisions made elsewhere -> agent

    async def _action_updates(self, queue: LiveRequestQueue, updates: asyncio.Queue) -> None:
        while True:
            action: Action = await updates.get()
            if action.session_id != self.session_id:
                continue
            payload = {"type": "action", "action": action.model_dump(mode="json")}
            await self._ws.send_json(payload)
            notice = self._notice_for_agent(action)
            if notice:
                queue.send_content(types.Content(role="user", parts=[types.Part(text=notice)]))

    def _notice_for_agent(self, action: Action) -> str | None:
        """Tells the agent about decisions it did not make itself (screen taps, plant lead) and
        about background work it started (an undo). Each change is told once."""
        key = (action.id, action.status.value, action.details.get("undo"))
        if key in self._notified:
            return None
        self._notified.add(key)
        undo = action.details.get("undo")
        if undo == "done" and action.status == ActionStatus.UNDONE:
            return f"[FloorVox] Undo finished: {action.title} was undone in the ERP."
        if undo == "failed":
            return f"[FloorVox] Undo failed, nothing changed: {action.error or action.title}."
        by = action.decided_by or ""
        if "(voice)" in by and "approved" not in by and "rejected by" not in by:
            return None
        if action.status == ActionStatus.COMMITTED:
            return f"[FloorVox] {action.title} is done ({by})."
        if action.status == ActionStatus.NEEDS_APPROVAL:
            return f"[FloorVox] {action.title} was sent to the plant lead for approval ({by})."
        if action.status == ActionStatus.DISCARDED:
            return f"[FloorVox] {action.title} was cancelled on the screen; nothing changed."
        if action.status == ActionStatus.REJECTED:
            return f"[FloorVox] The plant lead did not approve: {action.title}."
        if action.status == ActionStatus.UNDONE:
            return f"[FloorVox] {action.title} was undone ({by})."
        return None

    async def _send_transcript(self, kind: str, transcript: types.Transcription) -> None:
        await self._ws.send_json(
            {"type": kind, "text": transcript.text, "final": bool(transcript.finished)}
        )

    async def _safe_send(self, payload: dict) -> None:
        with contextlib.suppress(Exception):  # the browser may already be gone
            await self._ws.send_json(payload)


def usage_counts(usage: types.GenerateContentResponseUsageMetadata) -> dict:
    """Token counts Gemini reports for a turn, split by modality (audio and text are priced
    differently). Billed per turn, so the evaluation sums them to cost a call."""

    def by_modality(details) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in details or []:
            name = getattr(item.modality, "value", str(item.modality)) if item.modality else "TEXT"
            counts[name] = counts.get(name, 0) + (item.token_count or 0)
        return counts

    return {
        "prompt": usage.prompt_token_count or 0,
        "response": usage.candidates_token_count or 0,
        "thoughts": usage.thoughts_token_count or 0,
        "tool_use_prompt": usage.tool_use_prompt_token_count or 0,
        "prompt_by_modality": by_modality(usage.prompt_tokens_details),
        "response_by_modality": by_modality(usage.candidates_tokens_details),
    }
