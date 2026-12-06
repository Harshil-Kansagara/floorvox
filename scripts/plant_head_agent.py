"""Builds, deploys and registers the plant head's agent (Step 10).

    uv run python -m scripts.plant_head_agent try "What keeps failing on CNC-3?"
    uv run python -m scripts.plant_head_agent deploy        # Agent Runtime; prints the resource
    uv run python -m scripts.plant_head_agent ask "First-time fix rate this week?"
    uv run python -m scripts.plant_head_agent register      # adds it to the Gemini Enterprise app
    uv run python -m scripts.plant_head_agent iam           # the role grants it needs, as commands

Settings come from .env (PLANT_HEAD_AGENT_*, GEMINI_ENTERPRISE_*; see .env.example).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import sys

import httpx

from app.agents.plant_head_agent import PlantHeadAgentFactory
from app.core.config import Settings

APP_NAME = "floorvox_plant_head"
# Packages the agent needs where it runs, pinned to the versions it was built and tested with.
RUNTIME_PACKAGES = (
    "google-cloud-aiplatform[agent_engines,adk]",
    "google-adk",
    "google-genai",
    "google-cloud-firestore",
    "google-cloud-discoveryengine",
    "pydantic",
    "pydantic-settings",
    "httpx",
    "tzdata",
)


class PlantHeadAgentDeployer:
    def __init__(self, settings: Settings) -> None:
        self._s = settings

    # Local and remote questions

    async def try_locally(self, question: str) -> str:
        """Runs the agent on this machine against the real Firestore and Agent Search."""
        from google.adk.runners import InMemoryRunner
        from google.genai import types

        runner = InMemoryRunner(agent=PlantHeadAgentFactory(self._s).build(), app_name=APP_NAME)
        session = await runner.session_service.create_session(app_name=APP_NAME, user_id="cli")
        answer = []
        async for event in runner.run_async(
            user_id="cli",
            session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=question)]),
        ):
            if event.content and event.is_final_response():
                answer += [p.text for p in event.content.parts if p.text]
        return "\n".join(answer)

    def ask_deployed(self, question: str) -> str:
        # Keep the client in a variable: if it is garbage-collected, it closes the HTTP session
        # the remote agent still uses. The sync stream avoids aiohttp altogether.
        client = self._client()
        remote = client.agent_engines.get(name=self._resource())
        answer = []
        for event in remote.stream_query(user_id="cli", message=question):
            for part in (event.get("content") or {}).get("parts", []):
                if part.get("text"):
                    answer.append(part["text"])
        return "".join(answer)

    # Deploy

    def deploy(self) -> str:
        """Creates the agent on Agent Runtime, or updates it if PLANT_HEAD_AGENT_RESOURCE is
        set. Returns the resource name to put in .env."""
        import vertexai
        from vertexai import agent_engines

        if not self._s.plant_head_agent_bucket:
            raise SystemExit("Set PLANT_HEAD_AGENT_BUCKET (a gs:// bucket) in .env first.")
        vertexai.init(
            project=self._s.google_cloud_project,
            location=self._s.plant_head_agent_location,
            staging_bucket=self._s.plant_head_agent_bucket,
        )
        app = agent_engines.AdkApp(agent=PlantHeadAgentFactory(self._s).build(), app_name=APP_NAME)
        config = {
            "display_name": "FloorVox for plant heads",
            "description": PlantHeadAgentFactory.DESCRIPTION,
            "staging_bucket": self._s.plant_head_agent_bucket,
            "requirements": self.requirements(),
            # The agent's own code and the plant's documents (cited by section).
            # The toolkit carries the project, database and search app as plain values.
            "extra_packages": ["app", "knowledge"],
        }
        client = self._client()
        if self._s.plant_head_agent_resource:
            engine = client.agent_engines.update(
                name=self._s.plant_head_agent_resource, agent=app, config=config
            )
        else:
            engine = client.agent_engines.create(agent=app, config=config)
        return engine.api_resource.name

    @staticmethod
    def requirements() -> list[str]:
        pinned = []
        for spec in RUNTIME_PACKAGES:
            name = spec.split("[")[0]
            try:
                pinned.append(f"{spec}=={importlib.metadata.version(name)}")
            except importlib.metadata.PackageNotFoundError:
                pinned.append(spec)
        return pinned

    # Register in Gemini Enterprise

    def registration(self) -> tuple[str, dict, dict]:
        """The Discovery Engine request that adds the agent to the Gemini Enterprise app."""
        s = self._s
        if not s.gemini_enterprise_app_id:
            raise SystemExit("Set GEMINI_ENTERPRISE_APP_ID (the app's ID) in .env first.")
        location = s.gemini_enterprise_location
        host = (
            "discoveryengine.googleapis.com"
            if location == "global"
            else f"{location}-discoveryengine.googleapis.com"
        )
        url = (
            f"https://{host}/v1alpha/projects/{s.google_cloud_project}/locations/{location}/"
            f"collections/default_collection/engines/{s.gemini_enterprise_app_id}/"
            "assistants/default_assistant/agents"
        )
        body = {
            "displayName": "FloorVox",
            "description": PlantHeadAgentFactory.DESCRIPTION,
            "adkAgentDefinition": {
                "provisionedReasoningEngine": {"reasoningEngine": self._resource()}
            },
        }
        headers = {"X-Goog-User-Project": s.google_cloud_project}
        return url, body, headers

    def register(self, transport: httpx.BaseTransport | None = None) -> dict:
        import google.auth
        import google.auth.transport.requests

        url, body, headers = self.registration()
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials.refresh(google.auth.transport.requests.Request())
        headers["Authorization"] = f"Bearer {credentials.token}"
        with httpx.Client(transport=transport, timeout=60) as client:
            response = client.post(url, json=body, headers=headers)
        if response.status_code >= 400:
            raise SystemExit(f"Registration failed ({response.status_code}): {response.text}")
        return response.json()

    def iam_commands(self, project_number: str) -> list[str]:
        """Role grants: the agent reads Firestore and Agent Search; Gemini Enterprise calls the
        agent. Run once per project. Takes the project number (12 digits), not the project ID:
        Google names the service agents after the number."""
        if not project_number.isdigit():
            raise ValueError(
                f"{project_number!r} is not a project number. Get it with: gcloud projects "
                "describe <project-id> --format='value(projectNumber)'"
            )
        p = self._s.google_cloud_project
        runtime = f"service-{project_number}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"
        discovery = f"service-{project_number}@gcp-sa-discoveryengine.iam.gserviceaccount.com"
        grants = [
            (runtime, "roles/datastore.viewer"),
            (runtime, "roles/discoveryengine.viewer"),
            (runtime, "roles/aiplatform.user"),
            (discovery, "roles/aiplatform.user"),
            (discovery, "roles/aiplatform.viewer"),
            # The Cloud Run app asks the agent from the console's "Ask FloorVox" panel.
            (f"floorvox-app@{p}.iam.gserviceaccount.com", "roles/aiplatform.user"),
        ]
        return [
            f"gcloud projects add-iam-policy-binding {p} --member=serviceAccount:{member} "
            f"--role={role} --condition=None"
            for member, role in grants
        ]

    # Helpers

    def _client(self):
        import vertexai

        return vertexai.Client(
            project=self._s.google_cloud_project, location=self._s.plant_head_agent_location
        )

    def _resource(self) -> str:
        if not self._s.plant_head_agent_resource:
            raise SystemExit("Set PLANT_HEAD_AGENT_RESOURCE (printed by deploy) in .env first.")
        return self._s.plant_head_agent_resource


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Deploy and register the plant head's agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("try", "ask"):
        sub.add_parser(name).add_argument("question")
    sub.add_parser("deploy")
    sub.add_parser("register")
    sub.add_parser("iam").add_argument("project_number")
    args = parser.parse_args(argv)
    deployer = PlantHeadAgentDeployer(Settings())

    if args.command == "try":
        print(asyncio.run(deployer.try_locally(args.question)))
    elif args.command == "ask":
        print(deployer.ask_deployed(args.question))
    elif args.command == "deploy":
        name = deployer.deploy()
        print(f"Deployed. Add to .env:\nPLANT_HEAD_AGENT_RESOURCE={name}")
    elif args.command == "register":
        agent = deployer.register()
        print(f"Registered in Gemini Enterprise: {agent.get('name', agent)}")
    elif args.command == "iam":
        try:
            print("\n".join(deployer.iam_commands(args.project_number)))
        except ValueError as error:
            print(error)
            return 1


if __name__ == "__main__":
    sys.exit(main())
