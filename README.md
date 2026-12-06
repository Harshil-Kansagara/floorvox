<div align="center">

# FloorVox

**Voice-first operations agent for India's shop floors**

*Speak once, in your own language. The plant's systems are updated, safely.*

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
| 🔧 | **End-to-end workflow** | Fix with agreed success criteria, spares check and approval-gated purchase request from a single spoken report |
| 🔁 | **Verify and reopen** | Success criteria agreed before each fix; a measured trial closes the incident or reopens it, and a second reopen escalates to the plant lead |
| ↩️ | **Undo and audit trail** | Every action is logged with who confirmed it, and can be undone within a time window |
| 📈 | **Quality-loop numbers** | Incidents closed, first-time fix rate, time to close and pieces contained, counted from the action log |
| 📝 | **Bilingual shift summary** | Gujarati for the floor, English for management; Gemini writes it, code checks every number |
| 🧑‍💼 | **Ask FloorVox (plant head's agent)** | The plant lead or owner asks in plain language; the Gemini Enterprise agent answers from the floor's records, read-only, with incident IDs |
| 📱 | **Installable app** | A progressive web app for the supervisor's phone; plant data is never cached |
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
- **Human in the loop.** Every write is proposed, read back, confirmed and undoable. One yes per action: when the plant's rules call for a follow-up (a hold after a high reject rate, a release after a fix passes), FloorVox drafts it straight away and reads it back once. A voice undo finishes in the background and FloorVox says when it is done.
- **Safety by construction.** No connection to real equipment; safety steps come only from SOP text. They are read word for word the first time in an incident; after that FloorVox names them in one line and the screen shows them in full.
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

## Results

Measured on the demo plant. Raw files are in [`eval/results`](eval/results); method notes in
[`docs/benchmarks`](docs/benchmarks).

**Voice turn-taking** ([details](docs/benchmarks/step2-latency.md)). The same report with a spoken
correction ("40 piece reject… 45"), 10 runs per setting, reply time measured on the server:

| Language | Silence before replying | Reply p50 / p95 | Read-back had the corrected 45 |
|---|---|---|---|
| Hinglish | 500 ms | 756 / 841 ms | 0 of 10 (replied in the pause) |
| Hinglish | 800 ms | 952 / 965 ms | 10 of 10 |
| Gujarati | 800 ms | 913 / 966 ms | 10 of 10 |

**Plant knowledge (Agent Search).** 20 questions over the demo plant's 40 SOP passages and past fixes
([`eval/knowledge_questions.json`](eval/knowledge_questions.json)): the right passage was in the top 3
for 95% of questions and first for 75%; search p50 327 ms, p95 871 ms.

**Live end-to-end runs** (4–5 Dec 2026, Gemini Live and ERPNext v16 on Frappe Cloud, read from the
debug report of each run):

- A full loop by voice (rejection, hold, diagnosis, fix, trial, release) closed the incident in 3 to 4
  minutes of conversation, with one "haan" per action.
- Replies with tool calls and ERP writes: p50 1.8–2.1 s, p95 2.3–2.9 s. A cited diagnosis takes 7–8 s,
  covered by a spoken "Ek second, SOP check karta hoon".
- The second chatter incident on CNC-3 ranked first the fix that FloorVox had verified in the
  previous one (`INC-DFFB2C`), with high confidence: the loop learns from its own closed incidents.
- A voice undo answers in under 0.2 s; ERPNext finishes the cancellation in the background about
  0.5 s later.

**Step 11 evaluation on the live app** (6 Dec 2026, Cloud Run in Mumbai, measured from a laptop over
home broadband; harness: [`scripts/voice_eval.py`](scripts/voice_eval.py),
[`scripts/loop_eval.py`](scripts/loop_eval.py)).

15 recorded supervisor turns (Hinglish, Gujarati, English) replayed through `/ws/voice`, clean and
with a factory recording ([CC0](eval/noise)) mixed in at 20, 10 and 5 dB, 60 turns in all. "Asked
again" means FloorVox wrote nothing and asked for a field, usually a batch number it could not match
in ERPNext. A wrong draft was only a draft: each was read back aloud for the supervisor's "nahi", and
none was committed.

| Condition | Right | Asked again | Wrong draft | No draft when it must not | Cited the SOPs | Reply p50 / p95 |
|---|---|---|---|---|---|---|
| Clean | 12/15 | 1 | 2 | 3/3 | 2/2 | 1.75 / 2.22 s |
| 20 dB | 10/15 | 4 | 1 | 3/3 | 2/2 | 1.76 / 2.50 s |
| 10 dB | 9/15 | 6 | 0 | 3/3 | 2/2 | 1.63 / 2.17 s |
| 5 dB | 6/15 | 8 | 1 | 3/3 | 1/2 | 1.47 / 2.76 s |

The reply time runs from the last spoken word to the first reply audio and includes 0.8 s of
deliberate silence (`LIVE_VAD_SILENCE_MS`), so a supervisor can pause mid-sentence. Two of the wrong
drafts are a defect the agent filled in when the Gujarati clip's defect was not heard. A code check
added after this run ([`app/policy/heard.py`](app/policy/heard.py)) now refuses to draft a defect the
supervisor did not say; re-run on clips 01, 04, 05 and 09 (clean and 20 dB), clip 04 was asked again
instead of drafted, and no real report was blocked. The other wrong drafts are mishearings of a
number, which the read-back is there to catch.

10 complete quality loops, typed so every run says the same thing, each answered "haan" only after
the read-back: 8 of 10 closed with a verified fix and the full chain committed (rejection, hold, fix,
trial, release), with the spoken consent in the log for every committed step and a submitted
ERPNext document behind every rejection, hold and release. In the first loop the harness spoke
before the read-back arrived, and the second loop correctly asked whether it was the same report;
both count as failures. Gemini Live cost about ₹1 per voice turn and ₹18 per closed incident
(Gemini 3.8 Live list prices, ₹95/US$, failed loops included).

**Exception handling.** The seven exception cases of the
[problem statement](docs/problem-statement-v3.1.md) (§5: correction, missing field, ambiguous machine,
duplicate report, low-confidence ID, out of policy, undo) are scripted scenario tests in
[`tests/scenarios`](tests/scenarios/test_exceptions.py).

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

Open http://localhost:8080, tap **Boliye**, allow the microphone and speak, for example
"CNC-3 pe batch B-217 mein 45 piece reject, chatter marks." FloorVox reads the facts back and asks
for confirmation. Each reply shows its reply time, and the dock shows it measured on the phone
and on the server. The plant lead's action log is at http://localhost:8080/console.html.

With the demo plant seeded (step 6), say the report: FloorVox checks it against the ERP, reads it
back, shows a confirmation card and waits for "haan" (or a tap on HAAN) before anything changes in
ERPNext. Proposals and decisions are logged in Firestore and appear on the console within seconds.
How the agent is kept from acting on its own: [ADR 0007](docs/adr/0007-policy-engine-and-spoken-consent.md).
Browsers allow the microphone on `localhost` and on HTTPS only, so to try it on a phone use the
Cloud Run URL.

**Debug report (local only).** With `APP_ENV=local`, the voice screen and the console show a
**Debug report** button. It downloads one JSON file with the conversation, every action with its
step trace, incidents, knowledge answers, reply latency and the last server log lines: everything
needed to understand a test run. The button and its endpoint (`/api/debug/report`) do not exist on
Cloud Run.

### 3. Deploy to Cloud Run

```bash
gcloud config set project <your-project-id>
bash deploy/deploy_cloud_run.sh         # region asia-south1, service account floorvox-app
```

The command prints the service URL. Open it on a phone, tap **Start** and talk. Voice sessions are
long-lived WebSockets, so the script sets a 60-minute request timeout and session affinity.

### 4. Check model availability for your project

```bash
uv run python -m scripts.platform_check            # optional: --wav my_hinglish.wav --repeats 3
```

Tries each Gemini Live and text model in each location, measures time to first audio, and saves
spoken replies in Hinglish, Hindi and Gujarati to `spike_out/`. Put the recommended
`LIVE_MODEL` and `LIVE_MODEL_LOCATION` into `.env` and the deploy command.

Results on the FloorVox project (1 Dec 2026, median of repeated runs from a home connection):

| Model | Served from | Time to first audio |
|---|---|---|
| `gemini-3.8-live` | `asia-south1`, `us-central1` | ~690 ms (asia-south1), ~1,380 ms (us-central1) |
| `gemini-live-2.5-flash-native-audio` (fallback) | `us-central1` | ~1,170–4,130 ms |
| `gemini-3.8-flash` (text) | `global` | — |

Full results and findings: [docs/benchmarks/step1-platform-check.md](docs/benchmarks/step1-platform-check.md).
Voice latency through the deployed service: [docs/benchmarks/step2-latency.md](docs/benchmarks/step2-latency.md).

### 5. Measure reply latency

```bash
uv run python -m scripts.latency_probe --url wss://<service-url-host>/ws/voice \
    --wav audio-samples/my_hinglish.wav --runs 10
```

Streams a 16 kHz recording into the voice endpoint in real time, like a phone, and reports p50/p95
of **end of speech → first reply audio** as seen by the client (network included): after the full
report, and for the first reply when FloorVox answered a pause mid-report. It also reports the
server's own measurement and how long Gemini waited before deciding the turn was over. Results are saved to `eval/results/`. See
[ADR 0005](docs/adr/0005-measure-latency-from-end-of-speech.md) for how latency is defined.

### 6. Connect ERPNext

FloorVox reads stock and writes stock moves, purchase requests, machine status and quality records
in ERPNext (tested on v16). Without ERPNext settings it runs against a built-in demo plant instead.

1. In ERPNext, create a user for FloorVox (e.g. `floorvox-api@example.com`, no welcome email) with
   the roles **Stock Manager, Item Manager, Purchase User, Manufacturing Manager, Manufacturing
   User, Quality Manager, Maintenance User**. Not System Manager.
2. Open the user → **Settings → API Access → Generate Keys** and copy the secret (shown once).
3. Put `ERPNEXT_URL`, `ERPNEXT_API_KEY` and `ERPNEXT_API_SECRET` in `.env`, then:

```bash
uv run python -m scripts.erpnext_check          # read-only: access and document fields
uv run python -m scripts.seed_erpnext --check   # what the demo plant seed would create
uv run python -m scripts.seed_erpnext           # create it (safe to rerun)
uv run python -m scripts.reset_demo_plant       # after a rehearsal: undo FloorVox's changes
uv run python -m scripts.reset_demo_plant --purge   # same, then delete the cancelled documents
```

The reset cancels the documents FloorVox's API user submitted (they stay visible as Cancelled),
deletes its drafts, closes its Non Conformance copies (status Cancelled), sets CNC-3 back to Production and clears the
action log and incidents. `--purge` also deletes FloorVox's cancelled documents, for clean lists
before a demo recording; ERPNext keeps any that other records still link to, and the script says
which. The seed's opening stock and anything entered by people are never touched.

What each FloorVox action creates in ERPNext:

| FloorVox action | ERPNext | Where |
|---|---|---|
| Rejection | Stock Entry (Material Transfer), Finished Goods → Rejected | Stock › Stock Entry |
| Hold | Stock Entry, Finished Goods → Quarantine; Workstation → Problem | Stock Entry; Workstation |
| Purchase request | Material Request (Purchase): Draft, submitted when approved (status Pending) | Buying › Material Request |
| Incident (whole lifecycle) | Non Conformance under the procedure "FloorVox - Rejected Batch Handling": timeline in Details, fixes and trial results in Corrective Action, Resolved when verified | Quality › Non Conformance |
| Fix, trial result | No document of its own; written into the incident's Non Conformance | |
| Release | Stock Entry, Quarantine → Finished Goods; Workstation → Production | Stock Entry; Workstation |

4. For Cloud Run, store the key and secret in Secret Manager (the deploy script reads them):

```bash
printf '%s' '<api-key>'    | gcloud secrets create erpnext-api-key --data-file=-
printf '%s' '<api-secret>' | gcloud secrets create erpnext-api-secret --data-file=-
```

How FloorVox actions map to ERPNext documents: [ADR 0006](docs/adr/0006-erpnext-integration.md).

### 7. Plant knowledge (Agent Search)

FloorVox answers questions from the plant's own SOPs, machine card and past fixes, and suggests the
likely causes of an incident with their sources ([ADR 0010](docs/adr/0010-cited-knowledge-and-diagnosis.md)).
The demo plant's documents are in [`knowledge/`](knowledge/README.md). Without Agent Search,
FloorVox searches the same documents in memory.

1. Enable the **Discovery Engine API** and give your own account the **Discovery Engine Admin**
   role (the runtime account already has Discovery Engine User).
2. Create the data store and search app, and load the documents (safe to rerun after editing them):

```bash
uv run python -m scripts.setup_agent_search --check
uv run python -m scripts.setup_agent_search
```

3. Set `AGENT_SEARCH_ENGINE=floorvox-knowledge-app` in `.env`, wait a few minutes for indexing,
   then measure retrieval on the 20 questions in `eval/knowledge_questions.json`:

```bash
uv run python -m scripts.knowledge_eval
```

The result (hit@3, hit@1, search time) is saved in `eval/results/`.

### 8. Gemini Enterprise (the plant head's agent)

Plant heads ask about the shop floor from the Gemini Enterprise app: "What keeps failing on
CNC-3?", "First-time fix rate this week?", "What happened this shift?". The agent is an ADK agent
on Agent Runtime with four read-only tools over FloorVox's own records (Firestore incidents and
action log, Agent Search over the SOPs). It cannot change anything; writes stay on the shop floor
with a spoken read-back and a "haan". See [ADR 0011](docs/adr/0011-plant-head-agent-in-gemini-enterprise.md).

1. Create a Gemini Enterprise app in the console (Gemini Enterprise → Create app) and note its ID.
2. Create a staging bucket and fill in `.env`:
   ```bash
   gcloud storage buckets create gs://$GOOGLE_CLOUD_PROJECT-agent-staging --location=asia-south1
   # .env: PLANT_HEAD_AGENT_BUCKET=gs://...  GEMINI_ENTERPRISE_APP_ID=...
   ```
3. Grant the roles once (the agent reads Firestore and Agent Search; Gemini Enterprise calls it):
   ```bash
   uv run python -m scripts.plant_head_agent iam $(gcloud projects describe $GOOGLE_CLOUD_PROJECT --format='value(projectNumber)')
   ```
   and run the printed commands.
4. Try it locally against the real data, then deploy, ask, and register:
   ```bash
   uv run python -m scripts.plant_head_agent try "What keeps failing on CNC-3?"
   uv run python -m scripts.plant_head_agent deploy     # prints PLANT_HEAD_AGENT_RESOURCE
   uv run python -m scripts.plant_head_agent ask "First-time fix rate this week?"
   uv run python -m scripts.plant_head_agent register
   ```
5. Open the Gemini Enterprise app, pick **FloorVox** under Agents, and ask.
6. To ask it from the console too (**Ask FloorVox** panel), redeploy Cloud Run with
   `PLANT_HEAD_AGENT_RESOURCE` in `.env`; `deploy/deploy_cloud_run.sh` passes it on. The `iam`
   step already grants the Cloud Run service account `roles/aiplatform.user` to call the agent.

Running `deploy` again with `PLANT_HEAD_AGENT_RESOURCE` set updates the same agent.

The Gemini Enterprise web app signs users in through the organisation's identity provider
(Google Identity needs a Cloud Identity or Workspace organisation). A project without an
organisation can still deploy and register the agent, and test it in the Agent Runtime
playground, with `ask`, or from the console panel.

### Common commands

| Task | Command |
|---|---|
| Run locally (auto-reload) | `uv run floorvox` |
| Run tests | `uv run pytest` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format .` |
| Deploy to Cloud Run | `bash deploy/deploy_cloud_run.sh` |
| Voice evaluation (clips × noise levels) | `uv run python -m scripts.voice_eval --snr clean 20 10 5` |
| Quality loop evaluation (end to end) | `uv run python -m scripts.loop_eval --loops 10` |

Shortcuts for all of these are in the `Makefile` (`make run`, `make test`, …) on macOS, Linux or WSL.

## Configuration

| Variable | Description | Example |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | Google Cloud project ID | `floorvox-demo` |
| `LIVE_MODEL_LOCATION` | Location for Gemini Live calls | `asia-south1` |
| `LIVE_MODEL` | Gemini Live model ID | `gemini-3.8-live` |
| `TEXT_MODEL` | Gemini text model ID | `gemini-3.8-flash` |
| `TEXT_MODEL_LOCATION` | Location for text model calls | `global` |
| `LIVE_LANGUAGES` | Language hints for transcription (empty = auto-detect) | `hi-IN,gu-IN,en-IN` |
| `LIVE_VAD_SILENCE_MS` | Silence before a turn ends ([why 800](docs/benchmarks/step2-latency.md)) | `800` |
| `LIVE_VAD_END_SENSITIVITY` | `HIGH` ends turns sooner, `LOW` waits longer | `HIGH` |
| `LIVE_VOICE` | Optional prebuilt voice name | *(model default)* |
| `FIRESTORE_DATABASE` | Firestore database ID | `floorvox-db` |
| `ERPNEXT_URL` | ERPNext site (empty = built-in demo plant) | `https://your-site.frappe.cloud` |
| `ERPNEXT_API_KEY` / `ERPNEXT_API_SECRET` | FloorVox API user's keys (Secret Manager on Cloud Run) | — |
| `ERPNEXT_COMPANY` | Company to use (empty = the site's first) | — |
| `AGENT_SEARCH_ENGINE` | Agent Search app ID (empty = search the documents in memory) | `floorvox-knowledge-app` |
| `AGENT_SEARCH_DATA_STORE` | Agent Search data store ID | `floorvox-knowledge` |
| `AGENT_SEARCH_LOCATION` | Agent Search location | `global` |
| `PLANT_REJECT_RATE_LIMIT` | Reject rate above which FloorVox proposes a hold | `0.05` |
| `PLANT_APPROVAL_LIMIT_INR` | Purchases above this need the plant lead | `5000` |
| `PLANT_UNDO_WINDOW_S` | Seconds a committed action can be undone | `120` |
| `PLANT_MIN_TRIAL_PIECES` | Smallest trial that can verify a fix (SOP-QA-11 §2) | `10` |
| `PLANT_HEAD_AGENT_LOCATION` | Agent Runtime region for the plant head's agent | `asia-south1` |
| `PLANT_HEAD_AGENT_BUCKET` | Staging bucket for its deploy | — |
| `PLANT_HEAD_AGENT_RESOURCE` | The deployed agent (printed by `deploy`) | — |
| `GEMINI_ENTERPRISE_APP_ID` | The Gemini Enterprise app it is registered in | — |
| `GEMINI_ENTERPRISE_LOCATION` | That app's location: `global`, `us` or `eu` | `global` |
| `PLANT_TIMEZONE` | The plant's time zone (IANA name), for spoken times and shift boundaries | `Asia/Kolkata` |
| `LOG_LEVEL` | Logging level | `INFO` |
| `APP_ENV` | `local`, `test` or `cloud` | `local` |
| `PORT` | HTTP port | `8080` |

## Observability

Logs go to stdout only, never to files. Locally they are readable lines; on Cloud Run they are
structured JSON that Cloud Logging indexes (`severity`, `message` plus fields). View them under
Cloud Run → floorvox → Logs.

Every voice turn logs a `turn_latency` line with `ms` and `source`, so p50/p95 can be charted across
instances with a log-based metric. Recent turns on one instance are also served at
`GET /api/metrics/latency`.

## Project structure

```
floorvox/
├── app/                  # Python service deployed to Cloud Run
│   ├── main.py           # Entry point (`uv run floorvox`)
│   ├── core/             # Settings, application factory, logging, clients
│   ├── api/              # HTTP and WebSocket controllers
│   ├── agents/           # ADK agents (floor, plant head) and their prompts (Markdown)
│   ├── voice/            # Live session bridge, turn-taking config, latency measurement
│   ├── tools/            # Functions the agents may call (thin wrappers over services)
│   ├── actions/          # ActionDesk: propose, confirm, undo; the action log (Firestore)
│   ├── incidents/        # Incident lifecycle and the outcome verifier (Firestore)
│   ├── policy/           # Plant rules and the spoken-consent check
│   ├── knowledge/        # Plant documents: search (Agent Search or in-memory), cited diagnosis
│   ├── reports/          # Shift figures, outcome numbers and the bilingual shift summary
│   ├── erp/              # ERP gateway: ERPNext adapter, in-memory demo plant
│   └── models/           # Pydantic schemas
├── web/                  # Progressive web app: voice screen (index) and action log (console)
├── knowledge/            # Demo plant SOPs, machine card and past fixes (cited by FloorVox)
├── eval/                 # Evaluation harness and measured results
├── tests/                # Unit, integration and exception-scenario tests
├── deploy/               # Deployment scripts
├── scripts/              # Developer utilities (platform check, latency probe, icons)
└── docs/                 # Specification, architecture, ADRs, benchmarks, design system
```

## Safety

FloorVox never connects to real machines, PLCs or industrial networks. Machine status is a record in
the ERP, not a command to the machine. Stock, purchasing and machine records go to ERPNext through a
least-privilege API user, every consequential write requires human confirmation and can be undone,
and safety instructions are only ever quoted from the plant's own SOPs.

## Acknowledgements

Built for the **Build with Google Gemini** hackathon by Google Cloud, YourStory and Hack2skill.

## License

[MIT](LICENSE) © 2026 Harshil Kansagara · FloorVox Labs