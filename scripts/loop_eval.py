"""Step 11: runs the whole quality loop end to end, several times, against the live stack
(Gemini Live, Firestore, ERPNext) and checks the outcome of each run.

One loop is one conversation, typed so that every run says the same thing: a rejection, the
batch hold, a question about the cause, a fix with its trial agreed in advance, the trial
result and the release. Whenever FloorVox reads back a draft, the harness answers "haan" (the
read-back must have been spoken first: the consent check refuses a yes before it).

A loop passes when the incident is closed with a passed fix and every step it needs was
committed by voice (rejection, fix, verification; and the release whenever a hold was placed),
with the consent kept in the log and a submitted ERPNext document behind every ERP step. A hold
is placed only above the plant's reject-rate limit (5%), so the default of 20 of 300 pieces
(6.7%) runs the whole loop including hold and release.

Run `uv run python -m scripts.reset_demo_plant` first, and again afterwards.

    uv run floorvox                                        # in another terminal
    uv run python -m scripts.loop_eval --loops 10

Results: eval/results/loops-<timestamp>.json and a Markdown table next to it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
import websockets

from scripts.live_cost import DEFAULT_USD_INR, LiveCost

RESULTS_DIR = Path(__file__).resolve().parents[1] / "eval" / "results"
REQUIRED = ("rejection", "fix", "verification")  # plus "release" whenever "hold" was committed
ERP_STEPS = {"rejection", "hold", "release"}  # steps that post stock or machine changes
QUIET_S = 2.0  # after turn_complete, how long nothing new must arrive before the next line
TURN_TIMEOUT_S = 45.0
MAX_YES_PER_LINE = 3


def script(pieces: int) -> list[str]:
    return [
        f"CNC-3 pe batch B-217 mein {pieces} piece chatter marks ki wajah se reject hue.",
        "Chatter marks ka sabse likely cause kya hai?",
        "Spindle bearing badal dete hain. Das piece ka trial, zero defect allowed.",
        "Trial ho gaya, das piece mein se zero defective.",
    ]


@dataclass
class LoopRun:
    loop: int
    session_id: str = ""
    incident_id: str = ""
    incident_status: str = ""
    committed: list[str] = field(default_factory=list)
    yes_sent: int = 0
    consent_logged: bool = False
    erp_submitted: bool = False
    passed: bool = False
    seconds: float = 0.0
    usage: dict = field(default_factory=dict)
    transcript: list[str] = field(default_factory=list)
    note: str = ""
    error: str = ""


class Conversation:
    """One typed conversation over /ws/voice; answers 'haan' to each read-back."""

    def __init__(self, ws, run: LoopRun, cost: LiveCost) -> None:
        self._ws = ws
        self._run = run
        self._cost = cost
        self._actions: dict[str, dict] = {}
        self._answered: set[str] = set()

    async def say(self, text: str) -> None:
        self._run.transcript.append(f"> {text}")
        await self._ws.send(json.dumps({"type": "text", "text": text}))
        await self._until_quiet()
        for _ in range(MAX_YES_PER_LINE):
            pending = [
                a
                for a in self._actions.values()
                if a["status"] == "proposed" and a["id"] not in self._answered
            ]
            if not pending:
                return
            self._answered.update(a["id"] for a in pending)
            self._run.yes_sent += 1
            self._run.transcript.append("> haan")
            await self._ws.send(json.dumps({"type": "text", "text": "haan"}))
            await self._until_quiet()

    async def _until_quiet(self) -> None:
        """Waits until FloorVox has finished its turn and nothing more follows for QUIET_S
        (after a tool call the agent may speak again without being asked)."""
        deadline = time.perf_counter() + TURN_TIMEOUT_S
        completed_at: float | None = None
        said: list[str] = []
        while time.perf_counter() < deadline:
            if completed_at and time.perf_counter() - completed_at >= QUIET_S:
                break
            try:
                message = await asyncio.wait_for(self._ws.recv(), 0.5)
            except TimeoutError:
                continue
            if isinstance(message, bytes):
                completed_at = None  # still speaking
                continue
            event = json.loads(message)
            kind = event.get("type")
            if kind == "turn_complete":
                completed_at = time.perf_counter()
            elif kind == "action":
                action = event["action"]
                self._actions[action["id"]] = action
                self._run.session_id = action.get("session_id") or self._run.session_id
                completed_at = None
            elif kind == "said" and event.get("text"):
                said.append(event["text"])
            elif kind == "usage":
                self._cost.add(event)
            elif kind == "error":
                self._run.error = str(event.get("message", ""))[:200]
        if said:
            self._run.transcript.append("< " + " ".join(said)[-400:])


class LoopEvaluation:
    def __init__(self, base_url: str, usd_inr: float, pieces: int) -> None:
        self._http = base_url.rstrip("/")
        self._ws = self._http.replace("http", "ws", 1) + "/ws/voice"
        self._usd_inr = usd_inr
        self._pieces = pieces

    async def run(self, loops: int) -> list[LoopRun]:
        runs = []
        for n in range(1, loops + 1):
            run = await self.run_loop(n)
            runs.append(run)
            print(
                f"loop {n:>2}: {'PASS' if run.passed else 'FAIL'}  {run.seconds:>5.0f} s  "
                f"₹{run.usage.get('inr', 0):.2f}  committed={','.join(run.committed) or '-'}"
                + (f"  ({run.note})" if run.note else "")
                + (f"  ERROR {run.error}" if run.error else "")
            )
        return runs

    async def run_loop(self, number: int) -> LoopRun:
        run = LoopRun(loop=number)
        cost = LiveCost(usd_inr=self._usd_inr)
        started = time.perf_counter()
        try:
            async with websockets.connect(self._ws, max_size=None) as ws:
                ready = json.loads(await asyncio.wait_for(ws.recv(), 20))
                run.session_id = ready.get("session_id", "")
                conversation = Conversation(ws, run, cost)
                for line in script(self._pieces):
                    await conversation.say(line)
        except Exception as exc:  # noqa: BLE001 - recorded per loop
            run.error = f"{type(exc).__name__}: {exc}"[:200]
        run.seconds = round(time.perf_counter() - started, 1)
        run.usage = cost.to_dict()
        async with httpx.AsyncClient(base_url=self._http, timeout=60) as client:
            await self._check(client, run)
        return run

    async def _check(self, client: httpx.AsyncClient, run: LoopRun) -> None:
        actions = [
            a
            for a in (await client.get("/api/actions", params={"limit": 200})).json()
            if a.get("session_id") == run.session_id
        ]
        committed = [a for a in actions if a["status"] == "committed"]
        run.committed = sorted({a["kind"] for a in committed})
        run.consent_logged = bool(committed) and all(
            a.get("consent") and "(voice)" in (a.get("decided_by") or "") for a in committed
        )
        erp = [a for a in committed if a["kind"] in ERP_STEPS]
        run.erp_submitted = bool(erp) and all(
            a["erp_refs"] and all(r["docstatus"] == 1 for r in a["erp_refs"]) for a in erp
        )
        incident_ids = {a.get("incident_id") for a in committed if a.get("incident_id")}
        if incident_ids:
            run.incident_id = sorted(incident_ids)[-1]
            incident = (await client.get(f"/api/incidents/{run.incident_id}")).json()
            run.incident_status = incident.get("status", "")
            passed_fix = any(
                (f.get("result") or {}).get("passed") for f in incident.get("fixes", [])
            )
        else:
            passed_fix = False
        judge(run, passed_fix)


def judge(run: LoopRun, passed_fix: bool) -> None:
    """Pass or fail from what was committed; also used to re-score a saved run."""
    required = list(REQUIRED) + (["release"] if "hold" in run.committed else [])
    missing = [k for k in required if k not in run.committed]
    run.passed = (
        not missing
        and run.incident_status == "closed"
        and passed_fix
        and run.consent_logged
        and run.erp_submitted
    )
    run.note = ""
    if missing:
        run.note = f"missing {', '.join(missing)}"
    elif not run.passed:
        run.note = (
            f"incident {run.incident_status or '-'}, consent={run.consent_logged}, "
            f"erp={run.erp_submitted}"
        )


class LoopReport:
    def __init__(self, runs: list[LoopRun], base_url: str) -> None:
        self.runs = runs
        self.base_url = base_url

    def summary(self) -> dict:
        passed = [r for r in self.runs if r.passed]
        cost = LiveCost(usd_inr=self.runs[0].usage.get("usd_inr", DEFAULT_USD_INR))
        for r in self.runs:
            part = LiveCost(usd_inr=cost.usd_inr)
            part.input_tokens = dict(r.usage.get("input_tokens", {}))
            part.output_tokens = dict(r.usage.get("output_tokens", {}))
            part.turns = r.usage.get("turns", 0)
            cost.merge(part)
        seconds = sorted(r.seconds for r in passed)
        return {
            "loops": len(self.runs),
            "passed": len(passed),
            "consent_logged": sum(r.consent_logged for r in self.runs),
            "erp_submitted": sum(r.erp_submitted for r in self.runs),
            "median_seconds_passed": seconds[len(seconds) // 2] if seconds else None,
            "inr_total": round(cost.inr, 2),
            "inr_per_closed_incident": round(cost.inr / len(passed), 2) if passed else None,
            "usd_inr": cost.usd_inr,
        }

    def markdown(self) -> str:
        s = self.summary()
        per = s["inr_per_closed_incident"]
        lines = [
            "| Loops | Closed with a verified fix | Consent in the log | ERPNext documents"
            " submitted | Median time per loop | ₹ per closed incident (Gemini Live) |",
            "|---|---|---|---|---|---|",
            f"| {s['loops']} | {s['passed']}/{s['loops']} | {s['consent_logged']}/{s['loops']} | "
            f"{s['erp_submitted']}/{s['loops']} | {s['median_seconds_passed'] or '-'} s | "
            f"{per if per is not None else '-'} |",
        ]
        return "\n".join(lines)

    def save(self) -> Path:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        path = RESULTS_DIR / f"loops-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        payload = {
            "base_url": self.base_url,
            "summary": self.summary(),
            "runs": [asdict(r) for r in self.runs],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        path.with_suffix(".md").write_text(self.markdown() + "\n", encoding="utf-8")
        return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the quality loop end to end, N times.")
    parser.add_argument("--url", default="http://localhost:8080", help="FloorVox base URL")
    parser.add_argument("--loops", type=int, default=10)
    parser.add_argument("--pieces", type=int, default=20, help="pieces rejected per loop")
    parser.add_argument("--usd-inr", type=float, default=DEFAULT_USD_INR)
    parser.add_argument("--rescore", type=Path, help="re-score a saved loops-*.json")
    args = parser.parse_args(argv)
    if args.rescore:
        return rescore(args.rescore)
    runs = asyncio.run(LoopEvaluation(args.url, args.usd_inr, args.pieces).run(args.loops))
    report = LoopReport(runs, args.url)
    print()
    print(report.markdown())
    print(f"\nSaved {report.save()}")
    return 0 if runs else 1


def rescore(path: Path) -> int:
    """Applies the current pass rule to a saved run (a closed incident here means its fix
    passed: FloorVox closes an incident only on a verified trial)."""
    saved = json.loads(path.read_text(encoding="utf-8"))
    runs = []
    for raw in saved["runs"]:
        run = LoopRun(**raw)
        judge(run, run.incident_status == "closed")
        runs.append(run)
        print(f"loop {run.loop:>2}: {'PASS' if run.passed else 'FAIL'}  {run.note}")
    report = LoopReport(runs, saved.get("base_url", ""))
    print()
    print(report.markdown())
    out = path.with_name(path.stem + "-rescored.json")
    out.write_text(
        json.dumps(
            {**saved, "summary": report.summary(), "runs": [asdict(r) for r in runs]},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out.with_suffix(".md").write_text(report.markdown() + "\n", encoding="utf-8")
    print(f"\nSaved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
