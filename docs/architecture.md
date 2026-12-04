# Architecture

FloorVox is one Python service on Cloud Run that uses Gemini Live for voice, Firestore as its ledger,
and a knowledge agent on Agent Runtime that is also published in the Gemini Enterprise app.

## Data flow

1. The supervisor's phone streams 16 kHz PCM audio over a WebSocket (`/ws/voice`) to a
   `VoiceSession` on Cloud Run.
2. The session feeds an ADK `LiveRequestQueue`; the floor agent runs with `run_live()` on the
   Gemini Live model and streams 24 kHz reply audio back the same way, interrupted at once when the
   supervisor talks over it (barge-in).
3. Tools read and write the plant: stock, purchasing and machine status in ERPNext through the
   `ErpGateway` (ADR 0006), and FloorVox's own incidents and fixes in Firestore.
4. Every write goes through the policy engine: propose → read-back → confirm → ledger (Firestore).
5. The diagnosis step calls the knowledge agent, grounded in SOPs and past fixes via Agent Search.
6. Plant heads ask the same knowledge agent questions in the Gemini Enterprise app.

## Responsibility split

| Gemini (agents) | Deterministic code | Human |
|---|---|---|
| Understands speech, fills fields, asks for missing data | Validates IDs, computes rates, applies rules | Confirms every write after read-back |
| Explains rules and diagnosis with citations | Owns the lifecycle state machine and ledger | Approves purchases and corrective actions |
| Reports the verifier's close / reopen / escalate result | Decides whether verification criteria are met | Agrees the fix and its criteria before the trial; can undo |

## Code organisation (object-oriented layers)

| Layer | Folder | Classes | Responsibility |
|---|---|---|---|
| Composition root | `app/core` | `FloorVoxApplication`, `Settings` | Builds the app, wires dependencies once |
| Controllers | `app/api` | `HealthController`, `VoiceController`, … | HTTP / WebSocket only; no business logic |
| Agents | `app/agents` | `FloorAgentFactory`, `PromptLibrary` (later `KnowledgeAgent`, `Reporter`) | Build and configure ADK agents |
| Voice | `app/voice` | `VoiceSession`, `AdkLiveRunner`, `LiveRunConfigFactory`, `TurnTimer`, `LatencyRecorder` | Bridge browser and agent, turn-taking, latency |
| Actions | `app/actions` | `ActionDesk`, `ActionLedger` → `FirestoreActionLedger`, `InMemoryActionLedger`; `ActionEvents` | Propose, confirm, discard, undo, approve; the action log |
| Incidents | `app/incidents` | `IncidentDesk`, `OutcomeVerifier`, `NonConformanceMirror`, `IncidentRepository` → `FirestoreIncidentRepository`, `InMemoryIncidentRepository` | Incident lifecycle driven by confirmed actions; code, not the model, decides close or reopen |
| Knowledge | `app/knowledge` | `KnowledgeCorpus`, `KnowledgeSearch` → `AgentSearchKnowledgeSearch`, `InMemoryKnowledgeSearch`, `DiagnosisService`, `LearnedFixes`, `CauseRanker` → `GeminiCauseRanker` | Answers and diagnoses only from cited plant documents; safety steps quoted from the SOP |
| Policy | `app/policy` | `PolicyEngine`, `PlantRules`, `ConsentTracker` | Deterministic plant rules and the check for a spoken yes |
| Tools | `app/tools` | `PlantToolkit` | ADK function tools the floor agent calls; thin wrappers over `ActionDesk` |
| ERP | `app/erp` | `ErpGateway` (abstract) → `ErpNextGateway`, `InMemoryErpGateway`; `ErpGatewayFactory` | Stock, purchasing and machine status in the plant's ERP |
| Models | `app/models` | Pydantic models | Shared, validated data shapes |

Rules: dependencies are passed into constructors (no globals); controllers call services, never
repositories directly; agents reach the plant only through `tools/`.

Note: ADK calls tools as plain functions. `PlantToolkit` is a class whose bound methods are handed to
the agent, so tools stay object-oriented while matching ADK's interface.
