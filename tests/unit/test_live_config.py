from google.genai import types

from app.agents.floor_agent import FloorAgentFactory, PromptLibrary
from app.core.config import Settings
from app.voice.live_config import LiveRunConfigFactory


def test_run_config_uses_settings() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        live_languages="gu-IN, hi-IN",
        live_vad_silence_ms=400,
        live_voice="",
    )
    config = LiveRunConfigFactory(settings).build()
    assert config.response_modalities == [types.Modality.AUDIO]
    assert config.input_audio_transcription.language_codes == ["gu-IN", "hi-IN"]
    assert "CNC-3" in config.input_audio_transcription.custom_vocabulary
    vad = config.realtime_input_config.automatic_activity_detection
    assert vad.silence_duration_ms == 400
    assert vad.end_of_speech_sensitivity == types.EndSensitivity.END_SENSITIVITY_HIGH
    assert config.speech_config is None


def test_empty_languages_means_auto_detect() -> None:
    config = LiveRunConfigFactory(
        Settings(_env_file=None, app_env="test", live_languages="")
    ).build()
    assert config.input_audio_transcription.language_codes is None


def test_agent_uses_live_model_location_and_read_back_prompt() -> None:
    settings = Settings(
        _env_file=None, app_env="test", google_cloud_project="p", live_model_location="us-central1"
    )
    agent = FloorAgentFactory(settings).build()
    assert agent.model.model == "gemini-3.8-live"
    assert agent.model.client_kwargs["location"] == "us-central1"
    assert "confirm_action" in agent.instruction and "Sahi hai?" in agent.instruction
    assert "Sahi hai?" in PromptLibrary().load("floor_agent")
