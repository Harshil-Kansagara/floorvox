<div align="center">

# FloorVox

**Voice-first operations agent for India's shop floors**

*Speak once, in your own language. The plant's systems are updated, safely.*

[![CI](https://github.com/<your-username>/floorvox/actions/workflows/ci.yml/badge.svg)](https://github.com/<your-username>/floorvox/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Gemini](https://img.shields.io/badge/Gemini-Live%20API-4285F4)
![Google Cloud](https://img.shields.io/badge/Google%20Cloud-Cloud%20Run-34A853)
![License](https://img.shields.io/badge/license-MIT-green)

</div>

---

## Overview

Small and mid-sized machine shops run on paper registers, WhatsApp messages and memory. When parts are
rejected or a CNC machine misbehaves, the supervisor is standing in a loud plant with oily hands, so the
issue is logged late, holds are applied inconsistently, and nobody checks whether the fix held.

**FloorVox** lets that supervisor simply speak, in Hinglish, Hindi or Gujarati, and turns the report into
completed, auditable actions across quality, maintenance, inventory and purchasing. Every change is read
back and confirmed by a human before it is committed.

> "CNC-3 pe batch B-217 mein 40 piece reject… nahi, 45. Chatter marks aa rahe hain."

## Key features

| | Feature | Description |
|---|---|---|
| 🎙️ | **Native vernacular voice** | Real-time voice-to-voice in Hinglish, Hindi and Gujarati, with interruptions and spoken corrections |
| ✅ | **Read-back before every write** | Proposed actions are read back aloud and on screen; nothing is committed without a spoken "haan" |
| ⚖️ | **Deterministic plant rules** | Reject-rate holds, approval limits and duplicate checks enforced in code, not prompts |
| 📚 | **Cited diagnosis** | Likely causes ranked from SOPs and past fixes, with citations; safety steps quoted verbatim |
| 🔧 | **End-to-end workflow** | Work order, spares check and approval-gated purchase request from a single spoken report |
| 🔁 | **Verify and reopen** | Checks whether the fix worked and reopens and escalates if it did not |
| ↩️ | **Undo and audit trail** | Every action is logged with who confirmed it, and can be undone within a time window |
| 🏢 | **Gemini Enterprise** | A knowledge agent that plant heads can query from the Gemini Enterprise app |

## Architecture

```mermaid
flowchart LR
    SUP[Supervisor · PWA] <-->|16 kHz audio · WebSocket| ORC
    subgraph CR[Cloud Run · Python]
        ORC[Voice Orchestrator · ADK] --> TOOLS[Plant tools + simulator]
        ORC --> POL[Policy engine · two-phase commit]
    end
    ORC <--> LIVE[Gemini Live API]
    POL --> FS[(Firestore ledger)]
    CR -->|diagnosis| KA[Knowledge agent · Agent Runtime]
    PH[Plant head · Gemini Enterprise app] --> KA
    KA --> AS[Agent Search · SOPs & past fixes]
```

**Design principles**

- **Gemini reasons, code computes.** Numbers, rules and writes are deterministic Python.
- **Human in the loop.** Every write is proposed, read back, confirmed and undoable.
- **Safety by construction.** No connection to real equipment; safety steps come only from SOP text.
- **Works without IoT.** Voice and records are the primary data; machine data is optional.

See [docs/architecture.md](docs/architecture.md) and the [architecture decision records](docs/adr).

## Tech stack

| Layer | Technology |
|---|---|
| Voice & reasoning | Gemini Live API (native audio), Gemini Flash |
| Agents | Google Agent Development Kit (Python) |
| Enterprise | Gemini Enterprise app, Agent Runtime, Agent Search |
| Backend | Python 3.12, FastAPI, WebSocket |
| Data | Firestore, Cloud Storage |
| Hosting & ops | Cloud Run, Secret Manager, Cloud Logging |
| Frontend | Progressive web app (HTML, Tailwind CSS, JavaScript, Web Audio) |
| Tooling | uv, Ruff, pytest, pre-commit, GitHub Actions |

## Getting started

### Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [Google Cloud SDK](https://cloud.google.com/sdk) (`gcloud`)
- A Google Cloud project with billing enabled

### 1. Google Cloud setup (one time)

Region used throughout: **`asia-south1` (Mumbai)**.

**Enable these APIs** (Console → APIs & Services → Enable APIs):

| API | Used for |
|---|---|
| Cloud Run Admin API | Hosting the FloorVox service |
| Cloud Build API | Building the container from source |
| Artifact Registry API | Storing the built container image |
| Vertex AI API (Gemini Enterprise Agent Platform) | Gemini Live, Gemini text models, Agent Runtime |
| Cloud Firestore API | Plant data and the action ledger |
| Discovery Engine API | Agent Search over SOPs and past fixes |
| Secret Manager API | Secrets in production |
| Cloud Logging API | Logs from Cloud Run |
| Cloud Storage API | SOP documents |

**Create the Firestore database** `floorvox-db` (Standard edition, real-time updates on), location `asia-south1`.
The location cannot be changed after creation.

**Create the runtime service account** `floorvox-app` (IAM & Admin → Service Accounts) and grant it:

| Role | Why |
|---|---|
| Vertex AI User | Call Gemini models and agents |
| Cloud Datastore User | Read and write Firestore |
| Discovery Engine User | Query Agent Search |
| Secret Manager Secret Accessor | Read secrets at runtime |
| Logs Writer | Write logs |
| Storage Object Viewer | Read SOP documents |

**Grant the build service account** `PROJECT_NUMBER-compute@developer.gserviceaccount.com` the
**Cloud Run Builder** role, so `gcloud run deploy --source` can build the container.

The account that runs the deploy needs Cloud Run Admin, Cloud Build Editor and Service Account User
on `floorvox-app` (a project Owner already has these).

### 2. Run locally

```bash
git clone https://github.com/<your-username>/floorvox.git
cd floorvox
uv sync                                 # creates .venv and installs dependencies
cp .env.example .env                    # then set GOOGLE_CLOUD_PROJECT
gcloud auth application-default login   # local credentials for Google Cloud
uv run floorvox                         # http://localhost:8080
```

### 3. Deploy to Cloud Run

```bash
gcloud config set project <your-project-id>
bash deploy/deploy_cloud_run.sh         # region asia-south1, service account floorvox-app
```

The command prints the service URL. Opening it shows the FloorVox page with **API: ok (cloud)**.

### 4. Check model availability for your project

```bash
uv run python -m scripts.platform_check            # optional: --wav my_hinglish.wav --repeats 3
```

Tries each Gemini Live and text model in each location, measures time to first audio, and saves
spoken replies in Hinglish, Hindi and Gujarati to `spike_out/`. Put the recommended
`LIVE_MODEL` and `GOOGLE_CLOUD_LOCATION` into `.env` and the deploy command.

Results on the FloorVox project (1 Dec 2026, median of repeated runs from a home connection):

| Model | Served from | Time to first audio |
|---|---|---|
| `gemini-3.8-live` | `asia-south1`, `us-central1` | ~690 ms (asia-south1), ~1,380 ms (us-central1) |
| `gemini-live-2.5-flash-native-audio` (fallback) | `us-central1` | ~1,170–4,130 ms |
| `gemini-3.8-flash` (text) | `global` | — |

Full results and findings: [docs/benchmarks/step1-platform-check.md](docs/benchmarks/step1-platform-check.md).

### Common commands

| Task | Command |
|---|---|
| Run locally (auto-reload) | `uv run floorvox` |
| Run tests | `uv run pytest` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format .` |
| Deploy to Cloud Run | `bash deploy/deploy_cloud_run.sh` |

Shortcuts for all of these are in the `Makefile` (`make run`, `make test`, …) on macOS, Linux or WSL.

## Configuration

| Variable | Description | Example |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | Google Cloud project ID | `floorvox-demo` |
| `GOOGLE_CLOUD_LOCATION` | Location for Gemini Live calls | `asia-south1` |
| `LIVE_MODEL` | Gemini Live model ID | `gemini-3.8-live` |
| `TEXT_MODEL` | Gemini text model ID | `gemini-3.8-flash` |
| `TEXT_MODEL_LOCATION` | Location for text model calls | `global` |
| `FIRESTORE_DATABASE` | Firestore database ID | `floorvox-db` |
| `LOG_LEVEL` | Logging level | `INFO` |
| `APP_ENV` | `local`, `test` or `cloud` | `local` |
| `PORT` | HTTP port | `8080` |

## Observability

Logs go to stdout only, never to files. Locally they are readable lines; on Cloud Run they are
structured JSON that Cloud Logging indexes (`severity`, `message` plus fields such as `incident_id`
and `latency_ms`). View them under Cloud Run → floorvox → Logs.

## Project structure

```
floorvox/
├── app/                  # Python service deployed to Cloud Run
│   ├── main.py           # Entry point (`uv run floorvox`)
│   ├── core/             # Settings, application factory, logging, clients
│   ├── api/              # HTTP and WebSocket controllers
│   ├── agents/           # ADK agents: voice orchestrator, knowledge, reporter
│   ├── tools/            # Functions the agents may call (thin wrappers over services)
│   ├── policy/           # Rules engine, two-phase-commit ledger, incident lifecycle
│   ├── plant/            # Mock plant systems: quality, maintenance, inventory, purchasing
│   ├── sim/              # Machine trend simulator and outcome verifier
│   └── models/           # Pydantic schemas
├── web/                  # Progressive web app (voice screen + action log)
├── seed/                 # Demo plant data, synthetic SOPs and past fixes
├── eval/                 # Evaluation harness and measured results
├── tests/                # Unit and integration tests
├── deploy/               # Deployment scripts
├── scripts/              # Developer utilities (platform check)
└── docs/                 # Specification, architecture, ADRs, benchmarks, screenshots
```

## Safety

FloorVox never connects to real machines, PLCs or industrial networks. All actions run against mock
plant systems and a simulator, every consequential write requires human confirmation, and safety
instructions are only ever quoted from the plant's own SOPs.

## Acknowledgements

Built for the **Build with Google Gemini** hackathon by Google Cloud, YourStory and Hack2skill.

## License

[MIT](LICENSE) © 2026 Harshil Kansagara · FloorVox Labs
