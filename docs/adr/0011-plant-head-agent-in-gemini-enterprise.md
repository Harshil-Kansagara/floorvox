# ADR 0011: The plant head's agent in Gemini Enterprise, read-only

- Status: Accepted (6 Dec 2026)

## Context
The supervisor works by voice on the floor. The plant head works at a desk, in the tools the
company already uses, and asks different questions: what keeps failing, which fix worked, how the
quality loop is doing, what happened this shift. Gemini Enterprise is where those questions are
already asked, so FloorVox should answer there rather than in another dashboard.

## Decision
1. **An ADK agent on Agent Runtime, registered in a Gemini Enterprise app** (`app/agents/plant_head_agent.py`,
   `app/tools/plant_head_toolkit.py`, `scripts/plant_head_agent.py`). It uses the text model (Gemini Flash, `TEXT_MODEL`), not Live.
2. **Four read-only tools over FloorVox's own records**: `incident_history` and
   `quality_loop_numbers` (Firestore incidents and action log, counted by the same code as the
   console), `shift_report` (the same figures as the shift summary), and `search_plant_documents`
   (Agent Search over the SOPs, plus fixes FloorVox verified itself). Every answer cites incident
   IDs and SOP sections.
3. **No writes.** Rejections, holds, fixes, releases and purchases happen only on the shop floor,
   proposed by the voice agent, read back and confirmed by a supervisor. A desk agent that could
   release a held batch would bypass that.
4. **Deployable as a pickled object**: clients are created on first use and the settings travel as
   plain values (Agent Runtime reserves `GOOGLE_CLOUD_PROJECT`), so the agent can be pickled; a test
   checks this. The deploy pins the runtime packages to the versions tested locally.
5. **The console asks the same deployed agent** (`app/agents/plant_head_remote.py`, the **Ask
   FloorVox** panel). The Cloud Run app calls the agent's `streamQuery` REST endpoint directly, so
   the image does not carry the Agent Platform SDK. The panel shows which tools the agent called,
   so every answer can be traced to the records it read.

## Consequences
- Plant heads get answers from the same numbers the supervisor and the console see, with sources.
- One more deployment (Agent Runtime) to keep in step with the code: `deploy` again updates it.
- Gemini Enterprise needs its own app and licence; registration is a one-time admin step.
- The Gemini Enterprise web app signs users in through the organisation's identity provider. The
  demo project has no Cloud Identity organisation, so the agent is registered but shown through
  the Agent Runtime playground and the console panel; in a company with Workspace or Cloud
  Identity, plant heads use it from Gemini Enterprise with no code change.
