"""Builds the Gemini Live settings for a voice session: languages, vocabulary and turn-taking."""

from __future__ import annotations

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from app.core.config import Settings

# Terms the transcriber should not "correct" into everyday words. In later steps this list is
# extended from the plant's own machines, batches and parts.
SHOP_FLOOR_VOCABULARY = [
    "FloorVox",
    "CNC-1",
    "CNC-2",
    "CNC-3",
    "CNC-4",
    "VMC-1",
    "B-217",
    "batch",
    "reject",
    "rework",
    "hold",
    "chatter marks",
    "burr",
    "ovality",
    "taper",
    "spindle",
    "tailstock",
    "chuck",
    "insert",
    "coolant",
    "બેચ",
    "રિજેક્ટ",
    "ચેટર માર્ક્સ",
    "बैच",
    "रिजेक्ट",
]


class LiveRunConfigFactory:
    """Creates the ADK RunConfig used for every bidirectional voice session."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build(self) -> RunConfig:
        s = self._settings
        return RunConfig(
            streaming_mode=StreamingMode.BIDI,
            response_modalities=[types.Modality.AUDIO],
            speech_config=self._speech_config(),
            input_audio_transcription=types.AudioTranscriptionConfig(
                language_codes=s.live_language_codes or None,
                custom_vocabulary=SHOP_FLOOR_VOCABULARY,
            ),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    end_of_speech_sensitivity=types.EndSensitivity(
                        f"END_SENSITIVITY_{s.live_vad_end_sensitivity.upper()}"
                    ),
                    silence_duration_ms=s.live_vad_silence_ms,
                ),
                # Barge-in: the supervisor speaking over a reply stops the reply.
                activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            ),
        )

    def _speech_config(self) -> types.SpeechConfig | None:
        if not self._settings.live_voice:
            return None
        return types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=self._settings.live_voice
                )
            )
        )
