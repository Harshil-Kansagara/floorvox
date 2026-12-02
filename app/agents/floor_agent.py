from pathlib import Path

from google.adk.agents import Agent
from google.adk.models import Gemini

from app.core.config import Settings

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

class PromptLibrary:
    """Loads agent instruction from Markdown files, so prompts are reviewed like code."""
    
    def __init__(self, directory: Path = PROMPTS_DIR) -> None:
        self._directory = directory
    
    def load(self, name: str) -> str:
        return (self._directory / f"{name}.md").read_text(encoding="utf-8")

class FloorAgentFactory:
    """Creates the shop-floor voice agent."""
    
    NAME = "floor_agent"
    
    def __init__(self, settings: Settings, prompts: PromptLibrary | None = None) -> None:
        self._settings = settings
        self._prompts = prompts or PromptLibrary()
        
    def build(self) -> Agent:
        s = self._settings
        model = Gemini(
            model=s.live_model,
            client_kwargs={
                "enterprise": True,
                "project": s.google_cloud_project,
                "location": s.live_model_location
            },
        )
        return Agent(
            name=self.NAME,
            model=model,
            description="Voice assistant for CNC shop-floor supervisors.",
            instruction=self._prompts.load(self.NAME)
        )