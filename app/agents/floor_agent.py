from __future__ import annotations

from pathlib import Path

from google.adk.agents import Agent
from google.adk.models import Gemini

from app.core.config import Settings
from app.tools.monitor import ToolCallMonitor

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

class PromptLibrary:
    """Loads agent instructions from Markdown files, so prompts are reviewed like code."""

    def __init__(self, directory: Path = PROMPTS_DIR) -> None:
        self._directory = directory

    def load(self, name: str) -> str:
        return (self._directory / f"{name}.md").read_text(encoding="utf-8")


class FloorAgentFactory:
    """Creates the shop-floor voice agent with its plant tools."""

    NAME = "floor_agent"

    def __init__(
        self,
        settings: Settings,
        tools: list | None = None,
        prompts: PromptLibrary | None = None,
        monitor: ToolCallMonitor | None = None,
    ) -> None:
        self._settings = settings
        self._tools = tools or []
        self._monitor = monitor or ToolCallMonitor()
        self._prompts = prompts or PromptLibrary()

    def build(self) -> Agent:
        s = self._settings
        model = Gemini(
            model=s.live_model,
            # The Live model has its own location (ADR 0004); the client is created lazily.
            client_kwargs={
                "enterprise": True,
                "project": s.google_cloud_project,
                "location": s.live_model_location,
            },
        )
        return Agent(
            name=self.NAME,
            model=model,
            description="Voice assistant for CNC shop-floor supervisors.",
            instruction=self._prompts.load(self.NAME),
            tools=self._tools,
            before_tool_callback=self._monitor.before,
            after_tool_callback=self._monitor.after,
            on_tool_error_callback=self._monitor.on_error,
        )
