from __future__ import annotations

from google.adk.agents import Agent
from google.adk.models import Gemini

from app.agents.floor_agent import PromptLibrary
from app.core.config import Settings
from app.tools.plant_head_toolkit import PlantHeadToolkit


class PlantHeadAgentFactory:
    NAME = "plant_head_agent"
    DESCRIPTION = (
        "Answers questions about the CNC shop floor from FloorVox: incidents and the fixes that "
        "worked, first-time fix rate and time to close, the current shift, and the plant's SOPs. "
        "Read-only."
    )

    def __init__(self, settings: Settings, prompts: PromptLibrary | None = None) -> None:
        self._settings = settings
        self._prompts = prompts or PromptLibrary()

    def build(self) -> Agent:
        s = self._settings
        return Agent(
            name=self.NAME,
            model=Gemini(
                model=s.text_model,
                client_kwargs={
                    "enterprise": True,
                    "project": s.google_cloud_project,
                    "location": s.text_model_location,
                },
            ),
            description=self.DESCRIPTION,
            instruction=self._prompts.load(self.NAME),
            tools=PlantHeadToolkit(s).tools(),
        )
