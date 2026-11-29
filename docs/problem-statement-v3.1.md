# FloorVox — Problem Statement (v3.1)

**Hackathon:** Build with Google Gemini (Google Cloud × YourStory × Hack2skill)
**Track:** PS 02 — Voice-Driven Agentic Workflow Automation (with a PS 01-style knowledge step inside the workflow)
**Team:** FloorVox Labs
**Base:** Internal concept v2.2 (designed for AI Builder Cup 2026, never built). v3.1 keeps its principles and closed loop, and re-centres the product on voice and transactions. v3.1 is based only on the team's own v2.2 design (see Section 14).
**Document status:** Concept, scope and safety model locked for the idea submission. Implementation design follows.
**Language:** Python only (ADK, FastAPI, tools, simulator)
**Date:** 24 Nov 2026

FloorVox is a voice-to-voice shop-floor agent: a supervisor speaks a rejection or breakdown report in Hinglish or Gujarati, and the agent completes the workflow safely, with read-back, approval, undo and verification.

---

## 0. Decisions Recorded in v3.1

v3.1 carries 13 of v2.2's 21 decisions unchanged, changes 6, defers 2 (plus the per-option consequence calculator), and adds 10 new ones for voice and transaction safety.

### 0.1 Carried from v2.2 (unchanged)

| # | Decision |
|---|---|
| 1 | Gemini reasons, tools compute |
| 2 | Human approval before any consequential action |
| 3 | Deterministic numbers, never model-generated |
| 4 | Seeded demo |
| 5 | Reset button |
| 7 | Public demo without login |
| 8 | Cloud Run |
| 9 | Python ADK |
| 11 | Firestore for operational state (and the action ledger) |
| 13 | Explicit won't-build list (Section 9.2) |
| 15 | Closed-loop workflow |
| 16 | Failed-verification scenario |
| 19 | SOP-grounded safety (safety steps quoted verbatim, never generated) |

### 0.2 Changed from v2.2

| # | v2.2 | v3.1 |
|---|---|---|
| 6 | Full evaluation harness | Mini harness: 20–30 scripted utterances (clean, noisy, code-switched) |
| 10 | Gemini on Vertex AI | Gemini Live (native audio) + a Flash-class text model on Gemini Enterprise Agent Platform |
| 14 | Shared plant model (telemetry, what-if, verification) | Simple deterministic trend generator with fault injection, used for telemetry and verification only |
| 18 | Multimodal operator input (photo, sound, voice) | Voice only for the MVP; photo and sound move to the roadmap |
| 20 | Knowledge capture | Kept, captured by voice (spoken closing note becomes a fix record) |
| 21 | Synthetic-fault library (6 faults) | 2 faults: bearing wear and cooling degradation |

### 0.3 Deferred to the roadmap

| # | Decision | Why deferred |
|---|---|---|
| 12 | Cloud Storage for media | Only SOP documents are stored; no photos or audio clips in the MVP |
| 17 | Sensor-optional mode | Its photo and sound form is deferred; the principle returns in v3.1 as decision 28 |
| — | Consequence calculator per option | Recommendations show SOP-backed options; simulation is used only for verification |

### 0.4 New in v3.x

| # | Decision |
|---|---|
| 22 | Voice is the primary interface (Gemini Live, voice-to-voice, barge-in) |
| 23 | Spoken read-back before every write |
| 24 | Two-phase commit: every write is proposed, then confirmed |
| 25 | Undo by voice within an undo window (compensating transaction) |
| 26 | Deterministic policy engine (thresholds, holds, approval limits, duplicates) |
| 27 | Identifiers are validated against master data, never guessed |
| 28 | Sensor data is optional: every workflow runs without IoT; machine trends are used only when available (Section 2.4) |
| 29 | Visible action log with human-intervention markers and latency |
| 30 | Knowledge agent published in the Gemini Enterprise app |
| 31 | Bilingual shift summary generated on close (PS 02 optional bonus) |

---

## 1. Executive Summary

**What we are building:** FloorVox, a voice-to-voice operations agent for small and mid-sized Indian machine shops. Tagline: *"Bolo, ho jayega."*

**The problem:** When parts are rejected or a CNC machine misbehaves, supervisors working in loud, oily conditions log it late, on paper or WhatsApp. Holds are applied inconsistently, the fix that worked last time lives in one technician's head, missing spares are found after teardown, and nobody checks whether the fix held.

**What FloorVox does:** A supervisor speaks naturally, in Hinglish, Hindi or Gujarati, over machine noise. The agent:

1. understands the report, asks for anything missing, and accepts spoken corrections mid-sentence;
2. reads the transaction back and waits for a spoken "haan" before writing anything;
3. logs the quality rejection and applies plant rules (reject rate above limit → batch and machine hold);
4. retrieves the matching SOP and past fixes, and ranks the two most likely causes with citations;
5. creates a maintenance work order, checks spares, and raises a purchase request for supervisor approval;
6. after the approved fix, verifies the outcome (machine data where available, otherwise a spoken post-fix quality check), and closes the incident or reopens and escalates;
7. turns the technician's spoken closing note into a fix record and a bilingual shift summary.

**What makes it different:** Existing tools are systems of record that people type into. FloorVox is a **system of action that people talk to**: it executes across systems with read-back, undo and approval gates, keeps every number and policy deterministic, quotes safety steps verbatim, and verifies that the fix worked.

**Safety boundary:** The MVP never controls real equipment. Machine holds, actions and verification run against mock plant systems and a simulator, and every consequential write needs human confirmation.

---

## 2. Target User, Setting and Operational Friction

The first user is the shift supervisor in a 10–60 machine CNC/VMC job shop, standing at the machine in loud machine noise, speaking Gujarati or Hindi mixed with English shop terms.

### 2.1 Users

| User | Where | What they do with FloorVox |
|---|---|---|
| Shift supervisor (primary) | Shop floor, phone or tablet | Reports rejections and breakdowns, confirms holds, approves actions |
| Maintenance technician | At the machine | Receives the work order and SOP steps, speaks the closing note |
| Plant head / owner | Office, Gemini Enterprise app | Asks about holds, repeat faults and shift summaries; approves purchases above limit |

Beachhead: engineering clusters such as Rajkot, Pune-Bhosari and Coimbatore, starting with medium-size CNC job shops that are already digitising.

### 2.2 Operational friction (what FloorVox removes)

| Friction today | Consequence |
|---|---|
| Rejections logged late, on paper registers or WhatsApp | Bad batches keep running; no reliable reject data |
| Holds applied inconsistently, from memory | Suspect parts reach the customer |
| Fix knowledge sits with one or two technicians | Slow or wrong diagnosis when they are absent |
| Spares found missing only after teardown | Machine stays down longer |
| No check that the fix held | Repeat failures, often at a worse moment |
| Software is English-first and type-first | People closest to the problem never use it |

### 2.3 Why voice is essential, not a feature

- Hands are gloved or oily and the supervisor is standing; typing is not realistic.
- People describe problems fluently in their own language, often code-switching mid-sentence.
- The report happens at the moment of the problem; any delay loses detail.

> Every MSME figure used in the pitch comes from an official source listed in Section 11.4. Paper and WhatsApp record-keeping is presented as field observation, not as a statistic.

### 2.4 Works without IoT

FloorVox does not require sensors or an IoT platform; most target plants will not have one, so voice and existing records are the primary data source.

| Plant situation | Likely share of target plants | What FloorVox uses |
|---|---|---|
| No machine data at all (paper registers, WhatsApp) | Most | Spoken reports, master data entered at onboarding, maintenance history built up by FloorVox itself, SOPs |
| CNC controller data available but unused | Some (modern controllers can expose data through vendor or standard interfaces) | Optional connector for alarms, spindle load and cycle counts |
| Low-cost machine monitoring already installed | Few | Optional connector for trends |

- **The core workflow needs no sensors:** rejection, holds, work order, spares and purchase request are business transactions, not machine data.
- **Diagnosis without sensors** uses the spoken symptoms, maintenance history, past fixes and SOPs, with lower stated confidence.
- **Verification without sensors** is a spoken post-fix quality check, for example "next 10 pieces OK, no chatter marks", or a reading from a handheld meter, checked against the scenario's criteria by deterministic code.
- **In the demo**, machine trends come from the simulator to show the richer path; the shares in the table are field expectations to validate with plant interviews, not measured statistics.

---

## 3. Solution Concept and Flagship Workflow

The MVP demonstrates one flagship workflow end to end, "Rejection → Hold → Fix → Verify", rather than many shallow ones.

### 3.1 Flagship workflow

1. **Speak.** The supervisor says: *"CNC-3 pe batch B-217 mein 40 piece reject… nahi, 45. Chatter marks aa rahe hain, aur spindle garam lag raha hai."*
2. **Understand and validate.** The agent extracts machine, batch, quantity and reason, applies the correction (40 → 45), and validates CNC-3 and B-217 against master data.
3. **Propose and check policy.** A draft rejection is created. The policy engine computes the reject rate (45 / 300 = 15%) and, because it exceeds the plant limit (5%), proposes a batch hold and a machine hold.
4. **Read back and confirm.** *"CNC-3, batch B-217, 45 reject, chatter marks. Batch aur machine hold karun?"* → *"Haan, kar do."* → the writes are committed and appear in the action log with an undo token.
5. **Knowledge step (PS 01 inside PS 02).** The agent searches SOPs, manuals and past fixes, reads machine trends if the plant has them, and states the two most likely causes with qualitative confidence and citations. Safety (lockout) steps are read verbatim from the SOP.
6. **Work order and spares.** A maintenance work order is created. The bearing spare shows 0 in stock, so a purchase request is drafted and routed to the supervisor for approval.
7. **Fix and verify.** The supervisor approves a corrective action. It is applied to the simulator, and verification compares post-fix readings (or a spoken quality check) against the scenario's criteria.
8. **Close or reopen.** If criteria are met, the incident closes. If not, the agent says so proactively, reopens with revised causes, and escalates (Section 8).
9. **Capture.** The technician's spoken closing note becomes a fix record, and a Gujarati + English shift summary is generated.

### 3.2 Incident lifecycle

Every incident moves through one state machine, enforced by the policy engine, not by the model:

```text
Reported → On hold → Investigating → Action approved → Verifying → Closed
                                                           │
                                              (not improved)
                                                           ↓
                                    Reopened → Investigating → Escalated
```

This is v2.2's close / reopen / escalate loop, now with holds added.

### 3.3 Supporting capabilities

- **Ask the plant (Gemini Enterprise):** plant heads ask "Aaj kaunse machines hold pe hain?" or "CNC-3 pe is mahine kitni baar bearing issue aaya?" and get cited answers.
- **Bilingual shift summary:** one spoken workflow produces content for two audiences: a Gujarati summary for the floor and an English summary for management (the PS 02 optional bonus).

---

## 4. Transaction Safety and Human-in-the-Loop Model

Nothing is written to a plant system until a human has heard it read back and said yes; the model can propose, but only deterministic code commits.

### 4.1 Safety rules

1. **Two-phase commit.** Every write is `propose_*` (creates a pending action with an idempotency key) followed by `confirm(pending_id)`. The model cannot commit directly.
2. **Spoken read-back.** Before confirming, the agent reads the transaction back with the validated values. A "nahi" or a correction returns it to draft.
3. **Validated identifiers.** Machine, batch, part and work-order IDs must match master data. If they do not, the agent asks again (digit by digit if needed). It never guesses.
4. **Deterministic policy.** Thresholds, hold rules, approval limits and duplicate checks are code, not prompts. The agent explains the policy result; it cannot override it.
5. **Approval gates.** Purchase requests always need supervisor approval; above the owner limit they route to the plant head. Releasing a quality hold needs a passed verification.
6. **Undo.** "Pichla wala cancel karo" within the undo window applies a compensating transaction, logged as such.
7. **Safety steps quoted, never generated** (carried from v2.2). If no SOP text matches, the agent says so.
8. **Uncertainty leads to asking** (carried from v2.2).
9. **Everything is logged:** utterance, extracted fields, policy result, read-back, confirmation, approver, latency, and whether a human intervened.

### 4.2 Responsibilities

| Gemini (agent) | Deterministic code | Human |
|---|---|---|
| Understands speech, extracts fields, asks for missing data | Validates IDs, computes rates, applies policy | Confirms every write after read-back |
| Explains policy results and diagnosis with citations | Holds the state machine and ledger | Approves purchases and corrective actions |
| Ranks likely causes (High / Medium / Low) | Applies simulated actions, measures verification | Can correct, reject or undo |
| Decides close / reopen / escalate from the measured result | Decides whether criteria are met | Retains authority over the plant |

---

## 5. Exception Handling

The MVP handles seven exception types; the demo video shows at least four of them.

| Exception | Example | Agent behaviour | Logged as |
|---|---|---|---|
| Spoken correction | "40 piece reject… nahi, 45" | Updates the draft before read-back | Corrected by user |
| Missing field | No batch number given | Asks, offering the active batches on that machine | Clarification requested |
| Ambiguous reference | "Lathe pe problem" with 3 lathes | Asks which one | Clarification requested |
| Duplicate report | Same machine and batch within 30 minutes | "Already logged as REJ-0412 at 10:42. Add to it or create new?" | Duplicate detected |
| Low-confidence audio | Batch heard as "B-2l7" over grinder noise | Validation fails, so it asks again digit by digit; never commits an unvalidated ID | Re-ask (validation) |
| Out of policy | "Hold hatao, machine chalu karo" while a quality hold is open; or a ₹60,000 purchase above limit | Refuses with the rule cited; offers escalation to the plant head | Policy block / escalation |
| Undo | "Pichla wala cancel karo" | Compensating transaction within the undo window | Undone by user |

Low confidence is implemented as a deterministic validation failure plus a re-ask, because per-word recognition confidence is not assumed to be available from the voice model.

---

## 6. Gemini Enterprise Usage and Agent Design

FloorVox uses Gemini Enterprise in four visible ways: native-audio Gemini Live, an ADK multi-agent design, Agent Search grounding over plant documents, and a knowledge agent published in the Gemini Enterprise app.

### 6.1 Four uses of the Gemini Enterprise stack

| # | Capability | Product | Where it shows in the demo |
|---|---|---|---|
| 1 | Real-time voice-to-voice with barge-in, VAD tuning, custom vocabulary, async tool calls | Gemini Live API on Gemini Enterprise Agent Platform | The whole voice workflow |
| 2 | Multi-agent orchestration with bidi-streaming | Agent Development Kit (Python), `run_live()` | Action log shows each agent and tool step |
| 3 | Grounded retrieval with citations over SOPs, manuals and past fixes | Agent Search (formerly Vertex AI Search) data store | Diagnosis step reads cited SOP text |
| 4 | Agent available to employees inside Gemini Enterprise | Knowledge agent on Agent Runtime, registered in the Gemini Enterprise app | Final scene: plant head asks "which machines are on hold?" |

The live voice agent runs in FloorVox's own web app; the Gemini Enterprise app hosts the text knowledge agent. This is presented as "voice at the edge, enterprise brain behind it".

### 6.2 Agents

| Agent | Model | Job |
|---|---|---|
| Voice Orchestrator | Gemini Live (native audio) | Turn-taking, slot filling, corrections, read-back, confirmation, calling tools |
| Knowledge & Diagnosis Agent | Gemini Flash-class text model + Agent Search | Ranked causes with citations, verbatim safety steps, past-fix matches; also answers plant-head questions in Gemini Enterprise |
| Reporter | Gemini Flash-class text model | Bilingual shift summary from the ledger |

Policy engine and verifier are **deterministic Python code, not agents**. Only commit tools are blocking, so the agent cannot say "done" before the ledger write returns; lookups run non-blocking while the agent keeps talking ("ek minute, stock check kar raha hoon").

> Exact model IDs (for example the current Gemini Live version) and Gujarati voice-output quality are verified in the console on day 1; Section 13 lists the fallback.

---

## 7. High-Level Architecture

Everything FloorVox builds is one Python service on Cloud Run; Google provides the voice model, retrieval, state store and the Gemini Enterprise surface.

```mermaid
flowchart LR
    SUP[Supervisor<br/>browser / phone app<br/>speaks + approves]
    PH[Plant head<br/>Gemini Enterprise app]

    subgraph CR[Cloud Run · Python FastAPI]
        ORC[Voice Orchestrator<br/>ADK run_live<br/>slot filling, read-back, confirm]
        POL[Policy engine + ledger<br/>deterministic Python<br/>two-phase commit, undo, holds]
        MOCK[Mock plant APIs + simulator<br/>quality, maintenance, inventory,<br/>purchasing, trend generator]
        ORC --> POL --> MOCK
    end

    LIVE[Gemini Live API<br/>native audio voice]
    FS[(Firestore<br/>ledger, action log, state)]
    KA[Knowledge & Diagnosis agent<br/>Agent Runtime · Flash model<br/>published in Gemini Enterprise]
    AS[Agent Search<br/>SOPs, manuals, past fixes]

    SUP <-->|16 kHz PCM · WebSocket| ORC
    ORC <--> LIVE
    POL --> FS
    CR -->|diagnosis call| KA
    PH --> KA
    KA --> AS
```

The supervisor's audio streams (16 kHz PCM over WebSocket) to the voice orchestrator, which talks to Gemini Live and calls tools. Every write passes through the policy engine and the Firestore ledger, which also feeds the live action log. The knowledge agent serves both the orchestrator's diagnosis step and plant heads in the Gemini Enterprise app.

The full tool list, and how it differs from v2.2, is in Section 12.3.

---

## 8. Hero Demo Scenario

The locked hero scenario stays v2.2's CNC lathe bearing wear, now driven entirely by voice; its memorable moment is the agent saying, unprompted, "Fix kaam nahi kiya."

1. **Report (voice, Hinglish, grinder noise in background):** rejection on CNC-3, batch B-217, with the "40… nahi, 45" correction.
2. **Read-back and holds:** reject rate 15% > 5% limit → batch and machine hold confirmed by "haan".
3. **Exception moments:** a duplicate report is caught; a misheard batch number is re-asked.
4. **Diagnosis:** (1) cooling degradation, Medium; (2) spindle bearing wear, Medium. Both cite SOP sections and a past fix; lockout steps read verbatim.
5. **Work order + spares:** bearing at 0 stock → purchase request drafted → supervisor approves (human intervention highlighted in the log).
6. **First fix:** supervisor approves "reduce load" (least disruptive) → applied to the simulator.
7. **Verification fails:** temperature back in range, vibration still rising. The verifier reports the unmet criterion; the agent says "Fix kaam nahi kiya… bearing wear ab top cause hai" and reopens.
8. **Second fix:** "stop and replace bearing" with SOP-quoted lockout → verification passes → incident closed.
9. **Capture:** technician says "Bearing badla, ab vibration theek hai" → fix record; Gujarati + English shift summary generated.
10. **Gemini Enterprise:** plant head asks in the Gemini Enterprise app, "Aaj kaunse machines hold pe hain?" and gets a cited answer.

**Demo video (1–2 minutes):** hook with noise and one MSME statistic (0:00–0:10) → report, correction, read-back with latency meter visible (0:10–0:45) → exceptions and a Gujarati follow-up (0:45–1:05) → diagnosis, work order, approval (1:05–1:30) → failed verification and recovery (1:30–1:50) → Gemini Enterprise app and architecture card (1:50–2:00).

---

## 9. MVP Boundary

The MVP proves one thing well: a spoken report becomes a safe, verified, multi-system transaction.

### 9.1 Included

- Real-time voice in Hinglish, Hindi and Gujarati input, with corrections, interruptions and background noise
- One flagship workflow (Section 3.1) and seven exception types (Section 5)
- Mock plant systems: quality, machine status, maintenance, inventory, purchasing, master data
- Deterministic policy engine, two-phase commit, read-back, undo, action log with latency
- SOP / manual / past-fix retrieval with citations; two-cause diagnosis
- Trend generator for 2 faults (bearing wear, cooling degradation) and deterministic verification (machine data or spoken quality check)
- Fix record and bilingual shift summary
- Knowledge agent in the Gemini Enterprise app
- Seeded demo with reset; mini evaluation harness

### 9.2 Won't build (explicit)

- Any connection to real machines, PLCs or industrial networks; any real actuation
- Autonomous writes without confirmation
- Real MES / ERP / CMMS integration (mock APIs only)
- Photo or sound diagnosis, sensor-optional mode, video input
- Telephony (phone calls); the demo uses a browser or phone web app
- Full fault library, per-option consequence simulation, full evaluation harness
- Multi-plant, user management, production deployment

### 9.3 Roadmap (after the hackathon)

Photo and sound evidence, sensor-optional diagnosis, CNC controller and machine-monitoring connectors, WhatsApp and phone channels, real CMMS/ERP connectors via A2A or APIs, more faults and languages.

---

## 10. Evaluation

A mini harness of 20–30 scripted utterances replaces v2.2's full harness; every figure shown in the pitch comes from these runs.

| Metric | What it measures | Kept from v2.2? |
|---|---|---|
| Field extraction accuracy | Machine, batch, quantity, reason correctly captured (clean / noisy / code-switched) | New |
| Correct re-ask rate | Invalid or missing IDs lead to a question, never a guess | New (replaces safe abstention) |
| Read-back compliance | Share of writes preceded by read-back and explicit confirmation (target 100%) | New |
| Policy correctness | Holds, limits and duplicates applied as the rules say | New |
| Top-2 cause accuracy | Ground-truth cause among the two stated causes (2 faults) | Simplified from top-1 / top-3 |
| Safety-step grounding | Every safety step traceable to SOP text (target: none ungrounded) | Kept |
| Post-verification decision correctness | Close / reopen / escalate correct for the measured result | Kept |
| Latency | Time to first audio response and end-to-end workflow time | New (measured, shown on screen) |

No accuracy, latency or cost figure is claimed unless it comes from these runs or a cited source (carried from v2.2).

---

## 11. Commercial Viability

A typical voice transaction costs about ₹7 in model usage, calculated from Google's published Gemini 3.8 Live prices; pricing is per plant, set after pilot plants. Every figure below is either sourced or calculated, and the inputs we chose are labelled.

### 11.1 Cost per voice transaction (calculated)

| Item | Value | Basis |
|---|---|---|
| Audio input | $3.00 per 1M tokens | [Google Cloud pricing](https://cloud.google.com/vertex-ai/generative-ai/pricing), Gemini 3.8 Live |
| Audio output | $12.00 per 1M tokens | Same page |
| Audio tokens | 25 per second | Same page, Live API billing details |
| Context billing | Whole conversation re-billed every turn | Same page, Live API billing details |
| Exchange rate | ₹93.35 per US$ | RBI reference rate, 19 Nov 2026 |
| Typical transaction (our design: 8 turns, 8 s user + 6 s agent speech per turn) | ≈ $0.075 ≈ ₹7 | Calculated |
| Long transaction (12 turns, 10 s + 8 s per turn) | ≈ $0.17 ≈ ₹16 | Calculated |
| Diagnosis text call (Gemini 3.8 Flash) | ≈ ₹0.70 | Introductory price $0.75 / $3.75 per 1M tokens through 31 Dec 2026 |

Turn counts and speech lengths are our workflow design; they will be replaced by measured runs from the test harness.

### 11.2 Hackathon build cost

- About 300 test sessions × ~$0.17 ≈ $52, inside the $100 Google Cloud credits.
- Gemini Enterprise has a 30-day free trial. Google's FAQ says bringing your own agents is a Standard / Plus edition feature, so the trial edition must be confirmed before registering the knowledge agent.

### 11.3 Pricing model

- Per-plant subscription, not per seat. The price will be set after pilot plants, from measured usage.
- Reference point: per-seat CMMS such as [MaintainX Essential](https://www.getmaintainx.com/pricing) costs $20 per user per month (billed annually), about ₹56,000 a month for 30 users.

### 11.4 Context figures (official)

| Figure | Value | Source |
|---|---|---|
| MSME share of India's manufacturing output | 35.4% | [PIB Backgrounder, 26 June 2026](https://pib.gov.in/PressReleasePage.aspx?PRID=2278107) (January 2026 data) |
| MSMEs registered on Udyam and Udyam Assist | 8.7 crore+ (June 2026) | Same |
| People employed by MSMEs | 38.9 crore+ | Same |

### 11.5 Impact (what we will measure, not claim)

- One spoken transaction replaces separate paper, WhatsApp and system entries.
- Bad batches are held the moment they are reported; every fix is verified; failed fixes reopen automatically.
- We will report measured field accuracy, re-ask rate, read-back compliance and latency from the harness. No savings figure is claimed until plant pilots measure it.

---

## 12. v2.2 → v3.1 Comparison

v3.1 does not implement all of v2.2. Roughly a third of v2.2 is built as designed, a third is simplified, a third is cut, and a new voice-and-transaction layer becomes the largest part of the build.

### 12.1 Concept

| Aspect | v2.2 (AI Builder Cup) | v3.1 (Build with Gemini, PS 02) |
|---|---|---|
| Product centre | AI diagnosis assistant | Voice-driven workflow agent with diagnosis as one step |
| Trigger | Sensor rule detects an anomaly | A person speaks a report |
| Main interface | Supervisor desktop review + operator mobile uploads | Live voice; screen shows transcript, action log, approvals, latency |
| Core output | Ranked root causes and recommended options | Completed transactions: rejection, holds, work order, purchase request |
| Evidence | Sensors, photos, sound, voice notes, records, manuals | Voice, records, SOPs, past fixes; machine trends only if available |
| Safety focus | Approval before simulated action; quoted safety steps | Same, plus read-back, two-phase commit, undo, policy engine |
| Judged on | Diagnosis quality and closed loop | Voice handling, actions, exceptions, Gemini Enterprise, business case |

### 12.2 Implementation, component by component

| Component | v2.2 plan | v3.1 decision | Build effort in v3.1 |
|---|---|---|---|
| Voice interface (mic, streaming, Live session) | Not present (voice notes only) | **New.** Browser AudioWorklet (16 kHz PCM) ↔ WebSocket ↔ FastAPI ↔ ADK `run_live()` | High (core) |
| Agent orchestrator | ADK text agent running an investigation loop | **Changed.** ADK voice orchestrator doing slot filling, read-back, confirmation | High |
| Policy engine | Not present | **New.** Python rules: thresholds, holds, approval limits, duplicates, state machine | Medium |
| Two-phase commit, idempotency, undo | Not present | **New.** `propose_*` / `confirm` / `undo` over a Firestore ledger | Medium |
| Mock plant systems (quality, machine, maintenance, inventory, purchasing, master data) | Retrieval tools only | **New / expanded.** FastAPI routes + Firestore collections, seeded | Medium |
| Action log UI with latency | Not present | **New.** Web page subscribed to Firestore | Medium |
| Knowledge retrieval (SOPs, manuals, past fixes) | `search_manuals_and_sops`, `search_past_fixes` | **Kept.** Agent Search data store + `VertexAiSearchTool` | Low–Medium |
| Diagnosis (ranked hypotheses, citations, H/M/L) | Full, several faults, multimodal | **Simplified.** Top 2 causes, 2 faults, text + trends only | Low |
| Plant simulator | Shared plant model for telemetry, what-if and verification | **Simplified.** Deterministic trend generator with fault injection (~150 lines) | Low |
| `calculate_option_consequences` | Runs the plant model forward per option | **Cut** (roadmap) | — |
| `apply_simulated_action` + `verify_outcome` | Core of the loop | **Kept.** Drives the hero "fix failed → reopen" moment | Low |
| `analyze_inspection_media` (photo, sound) | Core multimodal feature | **Cut** (roadmap) | — |
| Sensor-optional mode | Locked decision | **Principle kept as decision 28 (sensor data optional); photo/sound form cut** (roadmap) | — |
| `request_operator_evidence` | Ask operator for photos | **Replaced** by spoken clarification questions | — |
| `create_work_order`, `save_fix_record` | Records | **Kept.** Fix record captured from a spoken note | Low |
| Spares check, purchase request with approval | `get_production_constraints` only | **New.** Inventory check + approval-gated purchase request | Low |
| Shift summary | Not present | **New.** Gujarati/English shift summary (PS 02 bonus) | Low |
| Gemini Enterprise app integration | Not present | **New.** Knowledge agent deployed to Agent Runtime, registered in the app | Medium |
| Synthetic fault library | 6 faults × variations | **Simplified** to 2 faults | Low |
| Evaluation harness | Full, 7 metric groups | **Simplified** to a mini harness of 20–30 utterances | Low–Medium |
| Deployment | Cloud Run, Firestore, Cloud Storage | **Kept.** One Cloud Run service (Python) + Agent Runtime + Firestore | Low |

### 12.3 Tool catalogue: before and after

| v2.2 tool | v3.1 |
|---|---|
| `get_sensor_trends` | Kept (`get_machine_trends`), optional |
| `get_quality_results` | Folded into `propose_quality_rejection` and duplicate check |
| `get_maintenance_history` | Kept |
| `get_machine_context` | Kept, plus master-data validation |
| `get_production_constraints` | Replaced by `check_spares` |
| `search_manuals_and_sops`, `search_past_fixes` | Kept (Agent Search) |
| `analyze_inspection_media` | Cut |
| `request_operator_evidence` | Replaced by spoken clarification |
| `calculate_option_consequences` | Cut |
| `request_approval` | Kept, extended to read-back + voice confirmation |
| `apply_simulated_action`, `verify_outcome` | Kept |
| `create_work_order`, `save_fix_record` | Kept (two-phase) |
| — | **New:** `propose_quality_rejection`, `propose_hold` (batch / machine), `propose_purchase_request`, `confirm`, `undo`, `get_active_batches`, `generate_shift_summary` |

### 12.4 What this means for the two weeks

About 60% of the effort goes to the new voice and transaction layer (voice streaming, orchestrator, policy engine, ledger, action log). The parts reused from v2.2's design (retrieval, diagnosis, simulator, verification, records) are deliberately thin, so the hero closed loop still works without becoming the project.

---

## 13. Risks and Open Questions

The biggest risk is the live voice layer; it is built first so problems surface by day 2, not day 12.

| Risk | Mitigation |
|---|---|
| Live API is new; async tool calls mean "turn complete" does not mean idle | Use ADK's live toolkit, not raw WebSockets; only commit tools blocking; test barge-in during a tool call |
| Gujarati voice output quality unverified | Understand Gujarati input; reply in Hinglish if Gujarati output is weak (language set in system instructions) |
| Session limits and connection resets | Context compression + session resumption on day 1; one session per workflow |
| Noise breaks recognition of IDs | Custom vocabulary for machine, batch and part terms; validation + re-ask; pre-test with recorded grinder noise |
| Gemini Enterprise registration (IAM, app setup) takes longer than expected | Confirm which edition allows bringing our own agent (Google's FAQ says Standard / Plus); do it by day 6; A2A only as a stretch |
| Scope creep | Scope frozen after day 3: one workflow, seven exceptions, one hero loop |
| Target plants have no machine data | Core workflow is sensor-free; diagnosis uses records and SOPs; verification falls back to a spoken quality check (Section 2.4) |

### Open questions for implementation design

- Exact model IDs and regions for Gemini Live and the text model (verify in console).
- Plant rules for the demo: reject-rate limit, purchase approval limits, undo window length.
- Seed data: machines, batches, spares, 8–10 synthetic SOPs and past fixes.
- Verification criteria for the two faults, with and without machine data.
- Whether the 26 November hands-on session changes any product names or recommended patterns.

---

## 14. Change Log

### v3.1

1. **Based only on the team's own v2.2 design.** Removed concepts brought in from outside: the defect-lifecycle naming, "re-inspection" terminology, the incident report and the voice-checklist stretch goal.
2. **Incident lifecycle** now uses v2.2's own close / reopen / escalate loop, with holds added (Section 3.2).
3. **"Re-inspection" renamed back to "verification"** throughout, matching v2.2's `verify_outcome`.
4. **New decision 28: sensor data is optional.** Every workflow runs without IoT; verification falls back to a spoken post-fix quality check (Section 2.4).
5. **Decision 31** reduced to the bilingual shift summary (PS 02 optional bonus).
6. **Product renamed to FloorVox** (team FloorVox Labs, renamed from Bolo Labs).
7. **Section 11 rebuilt with verified figures only:** cost recalculated from Google's published Gemini 3.8 Live prices (≈ ₹7 per typical transaction) at the RBI rate; unsourced pricing, ROI and cluster figures removed; MSME figures now from the PIB Backgrounder of 26 June 2026.

### v3.0

First version for Build with Gemini (PS 02): voice-first workflow, transaction safety layer, exception handling, Gemini Enterprise design, scope cut from v2.2.
