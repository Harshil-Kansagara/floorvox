from __future__ import annotations

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.genai import types

from app.core.config import Settings

# Terms the transcriber should not "correct" into everyday words. Batch numbers are left out on
# purpose: with "B-217" listed, a spoken "B do saat ek" (B-271) was transcribed as B-217 in a live
# run, so the vocabulary turned a wrong batch into a plausible one. A batch ID must be heard as
# spoken and then checked against the ERP (app/actions/references.py), never nudged towards it.
SHOP_FLOOR_VOCABULARY = [
    "FloorVox",
    "CNC-1",
    "CNC-2",
    "CNC-3",
    "CNC-4",
    "VMC-1",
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
