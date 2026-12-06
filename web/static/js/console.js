import { DebugReport } from "./debug-report.js";
import { registerServiceWorker } from "./pwa.js";
import { bindAsk } from "./ask.js";

// Action-log console. Live today: voice reply-time metrics. Actions, incidents and the shift
// summary are filled in as those features land.
const $ = (id) => document.getElementById(id);

// The plant's shift pattern lives on the server (app/reports/figures.py).
async function showShift() {
  try {
    const shift = await (await fetch("/api/reports/current-shift")).json();
    $("shift").textContent = `Shift ${shift.label}`;
    $("shift-chip").textContent = `Shift ${shift.name}`;
  } catch {
    /* keeps the dash */
  }
}

async function refreshOutcomes() {
  try {
    const o = await (await fetch("/api/reports/outcomes")).json();
    $("out-closed").textContent = o.incidents_closed;
    $("out-closed-note").textContent = `${o.incidents_open} open · ${o.reopened} reopened`;
    $("out-ftf").textContent =
      o.first_time_fix_rate === null ? "–" : `${Math.round(o.first_time_fix_rate * 100)}%`;
    $("out-ftf-note").textContent = "closed with the first fix tried";
    $("out-ttc").textContent =
      o.median_minutes_to_close === null ? "–" : `${o.median_minutes_to_close} min`;
    $("out-ttc-note").textContent = "from rejection to verified fix";
    $("out-contained").textContent = o.pieces_contained;
    $("out-contained-note").textContent = "held in quarantine, not shipped";
  } catch {
    /* tiles keep their last values */
  }
}

function bindSummary() {
  const button = $("summary-write");
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Writing…";
    try {
      const s = await (await fetch("/api/reports/shift", { method: "POST" })).json();
      document.querySelector('[data-summary="en"]').textContent = s.english;
      document.querySelector('[data-summary="gu"]').textContent = s.gujarati;
      $("summary-source").textContent =
        s.written_by === "gemini"
          ? "Written by Gemini; every number checked against the action log."
          : "Fixed template (Gemini unavailable, or its numbers did not match the log).";
    } catch {
      $("summary-source").textContent = "Could not write the summary right now.";
    } finally {
      button.disabled = false;
      button.textContent = "Write";
    }
  });
}

async function refreshLatency() {
  try {
    const summary = await (await fetch("/api/metrics/latency")).json();
    const seconds = (ms) => (ms === null ? "–" : `${(ms / 1000).toFixed(2)} s`);
    $("lat-p50").textContent = seconds(summary.p50_ms);
    $("lat-p95").textContent = seconds(summary.p95_ms);
    $("lat-count").textContent = summary.count;
  } catch {
    $("lat-note").textContent = "Metrics unavailable right now.";
  }
}

async function refreshErp() {
  try {
    const erp = await (await fetch("/api/health/erp")).json();
    const label = erp.backend === "erpnext" ? "ERPNext" : "Demo ERP (offline)";
    $("erp-name").textContent = erp.company ? `${label} · ${erp.company}` : label;
    $("erp-name").title = erp.error || erp.url || "";
    $("erp-state").textContent = erp.connected ? "Live" : "Offline";
    $("erp-dot").className = `h-2 w-2 rounded-full ${erp.connected ? "bg-on-tertiary-container" : "bg-error"}`;
    $("erp-chip").className = `flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-label-sm uppercase ${
      erp.connected ? "bg-surface-container text-on-tertiary-container" : "bg-error-container text-on-error-container"
    }`;
  } catch {
    $("erp-name").textContent = "ERP status unavailable";
  }
}

// Action log -------------------------------------------------------------------------------

const esc = (text) =>
  String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const STATUS_CHIPS = {
  proposed: ["bg-secondary-fixed text-on-secondary-fixed", "Proposed"],
  needs_approval: ["bg-secondary text-on-secondary", "Needs approval"],
  committed: ["bg-surface-container text-on-tertiary-container", "Committed"],
  discarded: ["bg-surface-container text-on-surface-variant", "Cancelled"],
  rejected: ["bg-surface-container text-on-surface-variant", "Not approved"],
  undoing: ["bg-surface-container text-on-surface-variant", "Undoing…"],
  undone: ["bg-surface-container text-on-surface-variant", "Undone"],
  failed: ["bg-error-container text-on-error-container", "Failed"],
};
const KIND_ICONS = {
  rejection: "cancel_presentation",
  hold: "lock",
  purchase: "shopping_cart_checkout",
  fix: "build",
  verification: "fact_check",
  release: "lock_open",
};
let actions = [];
let filter = "all";
const EMPTY_ROW = $("actions").innerHTML;

const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);

function trace(a) {
  if (!a.trace?.length) return "";
  const steps = a.trace.map((t) => {
    const tone = !t.ok ? "text-error" : t.kind === "erp" ? "text-primary" : "text-on-surface-variant";
    const icon = t.kind === "erp" ? "database" : "smart_toy";
    return `<span class="inline-flex items-center gap-0.5 ${tone}" title="${t.kind === "erp" ? "ERPNext write" : "Agent tool call"}">
      <span class="material-symbols-outlined text-[13px]">${icon}</span>${esc(t.name)} <b class="tabular">${ms(t.ms)}</b></span>`;
  });
  return `<div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-label-sm normal-case">${steps.join('<span class="text-outline">·</span>')}</div>`;
}

function row(a) {
  const [chipClass, chipText] = STATUS_CHIPS[a.status] ?? STATUS_CHIPS.proposed;
  const time = new Date(a.proposed_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const highlight = a.status === "needs_approval" ? "bg-secondary-fixed/30" : a.status === "failed" ? "bg-error-container/20" : "";
  const refs = (a.erp_refs ?? [])
    .map((r) => `<span class="rounded bg-surface-container-high px-2 py-0.5 text-label-sm text-primary">${esc(r.doctype)} ${esc(r.name)}</span>`)
    .join(" ");
  const notes = (a.policy_notes ?? []).map((n) => `<span class="text-body-sm text-secondary">${esc(n)}</span>`).join("");
  const consent = !a.consent
    ? ""
    : a.consent.startsWith("tap:")
      ? `<span class="text-label-sm text-on-surface-variant">tapped ${esc(a.consent.slice(4).trim())} on screen</span>`
      : `<span class="text-label-sm text-on-surface-variant">said: “${esc(a.consent)}”</span>`;
  let buttons = "";
  if (a.status === "needs_approval") {
    const value = a.value_inr ? ` ₹${Math.round(a.value_inr).toLocaleString("en-IN")}` : "";
    buttons = `<button data-op="approve" data-id="${a.id}" class="rounded-lg bg-secondary px-3 py-2 text-label-md uppercase text-on-secondary">Approve${value}</button>
      <button data-op="reject" data-id="${a.id}" class="rounded-lg bg-surface-container-highest px-2.5 py-2 text-label-sm uppercase text-on-surface-variant">Reject</button>`;
  } else if (a.status === "committed" && a.undo_until && new Date(a.undo_until) > new Date()) {
    buttons = `<button data-op="undo" data-id="${a.id}" class="rounded bg-surface-container px-2.5 py-1 text-label-sm uppercase text-primary">Undo</button>`;
  }
  return `<tr class="border-t border-surface-container ${highlight}">
    <td class="px-4 py-3.5 align-top"><span class="rounded bg-surface-container px-2 py-0.5 text-label-md text-primary tabular">${time}</span></td>
    <td class="px-4 py-3.5 align-top"><div class="flex flex-col gap-1">
      <div class="flex items-center gap-2"><span class="material-symbols-outlined text-[18px] text-secondary">${KIND_ICONS[a.kind] ?? "bolt"}</span>
      <span class="text-headline-md text-primary">${esc(a.title)}</span></div>
      <span class="text-body-sm text-on-surface-variant">${esc(a.read_back)}</span>${notes}
      <div class="flex flex-wrap gap-1">${refs}</div>${trace(a)}${a.error ? `<span class="text-body-sm text-error">${esc(a.error)}</span>` : ""}</div></td>
    <td class="px-4 py-3.5 align-top"><span class="inline-flex rounded-full px-2.5 py-1 text-label-sm uppercase ${chipClass}">${chipText}</span></td>
    <td class="px-4 py-3.5 align-top"><div class="flex flex-col"><span class="text-label-md text-on-surface">${esc(a.decided_by ?? "Awaiting supervisor")}</span>${consent}</div></td>
    <td class="px-4 py-3.5 text-right align-top"><div class="flex flex-wrap justify-end gap-2">${buttons}</div></td></tr>`;
}

function renderActions() {
  const shown = filter === "all" ? actions : actions.filter((a) => a.status === filter);
  $("actions").innerHTML = shown.length ? shown.map(row).join("") : EMPTY_ROW;
  $("actions-count").textContent = `Showing ${shown.length} of ${actions.length} events`;
  const pending = actions.filter((a) => a.status === "needs_approval");
  const committed = (kind) => actions.filter((a) => a.kind === kind && a.status === "committed").length;
  $("kpi-holds").textContent = Math.max(0, committed("hold") - committed("release"));
  $("kpi-approvals").textContent = pending.length;
  const value = pending.reduce((sum, a) => sum + (a.value_inr ?? 0), 0);
  $("kpi-approvals-value").textContent = value ? `₹${Math.round(value).toLocaleString("en-IN")} waiting` : "";
  $("kpi-actions").textContent = actions.filter((a) => a.status === "committed").length;
  $("kpi-decisions").textContent = actions.filter((a) => a.decided_by).length;
  document.querySelectorAll(".filter").forEach((b) => {
    const active = b.dataset.filter === filter;
    b.classList.toggle("bg-primary-container", active);
    b.classList.toggle("text-on-primary", active);
    b.classList.toggle("text-on-surface-variant", !active);
  });
}

async function refreshActions() {
  try {
    actions = await (await fetch("/api/actions")).json();
    renderActions();
  } catch {
    /* keep the last list */
  }
}

function bindActions() {
  document.querySelectorAll(".filter").forEach((b) =>
    b.addEventListener("click", () => {
      filter = b.dataset.filter;
      renderActions();
    }),
  );
  $("actions").addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-op]");
    if (!button) return;
    button.disabled = true;
    const response = await fetch(`/api/actions/${button.dataset.id}/${button.dataset.op}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ by: "plant lead (console)" }),
    });
    if (!response.ok) alert((await response.json()).detail ?? "Could not apply");
    refreshActions();
  });
}

function bindLanguageTabs() {
  document.querySelectorAll(".lang-tab").forEach((tab) =>
    tab.addEventListener("click", () => {
      const lang = tab.dataset.lang;
      document.querySelectorAll(".lang-tab").forEach((t) => {
        const active = t === tab;
        t.classList.toggle("bg-surface-container-lowest", active);
        t.classList.toggle("shadow-sm", active);
        t.classList.toggle("text-primary", active);
        t.classList.toggle("text-on-surface-variant", !active);
      });
      document.querySelectorAll("[data-summary]").forEach((panel) => {
        panel.classList.toggle("hidden", panel.dataset.summary !== lang);
      });
    }),
  );
}

showShift();
setInterval(showShift, 60000);
refreshOutcomes();
setInterval(refreshOutcomes, 5000);
bindSummary();
bindAsk();
bindLanguageTabs();
bindActions();
// Incident lifecycle (the newest incident, open or just closed)
const STAGES = ["reported", "on_hold", "investigating", "action_approved", "verifying", "closed"];
const STAGE_LABELS = {
  reported: "Reported",
  on_hold: "On hold",
  investigating: "Investigating",
  action_approved: "Action approved",
  verifying: "Verifying",
  reopened: "Reopened",
  closed: "Closed",
  cancelled: "Cancelled",
};
const STAGE_ICONS = {
  reported: "report",
  on_hold: "lock",
  investigating: "search",
  action_approved: "build",
  verifying: "fact_check",
  reopened: "replay",
  closed: "verified",
  cancelled: "block",
};
const clock = (iso) => new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });

function renderIncident(incidents) {
  const open = incidents.filter((i) => !["closed", "cancelled"].includes(i.status));
  $("kpi-incidents").textContent = open.length;
  const incident = open[0] ?? incidents[0];
  if (!incident) return;
  const reached = new Set(incident.timeline.map((t) => t.status));
  const current = incident.status === "reopened" ? "investigating" : incident.status;
  const stepper = STAGES.map((stage) => {
    const done = reached.has(stage) && (stage !== current || stage === "closed");
    const now = stage === current && stage !== "closed";
    const tone = now ? "bg-secondary-container text-on-secondary" : done ? "bg-tertiary-container text-tertiary-fixed" : "bg-surface-container text-outline";
    return `<span class="flex items-center gap-1 rounded-full px-2 py-0.5 text-label-sm uppercase ${tone}">
      <span class="material-symbols-outlined text-[14px]">${STAGE_ICONS[stage]}</span>${STAGE_LABELS[stage]}</span>`;
  }).join('<span class="text-outline">›</span>');
  const flags = [
    incident.reopen_count ? `<span class="rounded bg-error-container px-2 py-0.5 text-label-sm uppercase text-on-error-container">Reopened ×${incident.reopen_count}</span>` : "",
    incident.escalated ? `<span class="rounded bg-error px-2 py-0.5 text-label-sm uppercase text-on-error">Escalated to plant lead</span>` : "",
    incident.status === "cancelled" ? `<span class="rounded bg-surface-container-highest px-2 py-0.5 text-label-sm uppercase text-on-surface-variant">Cancelled · rejection undone</span>` : "",
  ].join("");
  const fixes = incident.fixes.map((fx) => {
    const result = fx.result
      ? `<span class="${fx.result.passed ? "text-tertiary" : "text-error"} font-bold">${fx.result.passed ? "Passed" : "Failed"} · ${fx.result.defective}/${fx.result.trial_pieces}</span>`
      : `<span class="text-secondary font-bold">Waiting for trial</span>`;
    return `<li class="flex items-center justify-between gap-2 rounded-lg bg-surface-container-low px-space-sm py-2 text-body-sm">
      <span><span class="font-mono text-label-sm text-on-surface-variant">${esc(fx.id)}</span> ${esc(fx.description)}</span>${result}</li>`;
  }).join("");
  const timeline = incident.timeline.slice().reverse().map((t) => `
    <li class="flex gap-2 text-body-sm">
      <span class="material-symbols-outlined mt-0.5 text-[18px] ${t.status === "reopened" ? "text-error" : t.status === "closed" ? "text-tertiary" : "text-primary"}">${STAGE_ICONS[t.status] ?? "circle"}</span>
      <span class="flex flex-col"><span class="text-on-surface"><b>${STAGE_LABELS[t.status] ?? t.status}</b> · ${esc(t.note)}</span>
      <span class="text-label-sm text-outline">${clock(t.at)}${t.by ? ` · ${esc(t.by)}` : ""}</span></span></li>`).join("");
  $("incident").innerHTML = `
    <div class="flex flex-wrap items-center justify-between gap-2">
      <span class="text-body-md font-bold text-primary">${esc(incident.id)} · ${esc(incident.machine)} · ${esc(incident.batch ?? "")}</span>
      <span class="text-body-sm text-on-surface-variant">${esc(incident.defect)}</span></div>
    <div class="flex flex-wrap items-center gap-1">${stepper}</div>
    ${flags ? `<div class="flex flex-wrap gap-2">${flags}</div>` : ""}
    ${erpCopy(incident)}
    ${fixes ? `<ul class="flex flex-col gap-1">${fixes}</ul>` : ""}
    <ol class="flex max-h-72 flex-col gap-2 overflow-y-auto">${timeline}</ol>`;
}

function erpCopy(incident) {
  if (incident.erp_error) {
    return `<div class="flex items-start gap-1.5 rounded-lg bg-error-container px-space-sm py-2 text-body-sm text-on-error-container">
      <span class="material-symbols-outlined text-[18px]">sync_problem</span>
      <span>ERPNext copy not saved: ${esc(incident.erp_error)}. FloorVox retries on the next change.</span></div>`;
  }
  if (!incident.erp_ref) return "";
  const state = { closed: "Resolved", cancelled: "Cancelled" }[incident.status] ?? "Open";
  return `<span class="flex w-fit items-center gap-1 rounded bg-surface-container-high px-2 py-0.5 text-label-sm text-primary">
    <span class="material-symbols-outlined text-[16px]">verified_user</span>ERPNext Non Conformance ${esc(incident.erp_ref.name)} · ${state}</span>`;
}

async function refreshIncidents() {
  try {
    renderIncident(await (await fetch("/api/incidents")).json());
  } catch {
    /* the action table already shows connection problems */
  }
}

async function showRules() {
  try {
    const r = await (await fetch("/api/plant/rules")).json();
    const minutes = r.undo_window_s % 60 ? `${r.undo_window_s} s` : `${r.undo_window_s / 60} min`;
    $("rules").innerHTML = [
      `Reject rate above <b class="text-primary">${Math.round(r.reject_rate_hold_threshold * 1000) / 10}%</b> → propose a hold`,
      `Purchase above <b class="text-primary">₹${Math.round(r.purchase_approval_limit_inr).toLocaleString("en-IN")}</b> → plant lead approves`,
      `Undo allowed for <b class="text-primary">${minutes}</b> after a commit`,
      `A fix is verified on at least <b class="text-primary">${r.min_trial_pieces}</b> trial pieces`,
    ].map((line) => `<li>${line}</li>`).join("");
  } catch {
    /* shown as "–" */
  }
}

// Plant knowledge: the latest answers and their sources
async function refreshKnowledge() {
  try {
    const body = await (await fetch("/api/knowledge/recent")).json();
    $("knowledge-backend").textContent = body.backend === "agent-search" ? "Agent Search" : "In-memory";
    if (!body.entries.length) return;
    $("knowledge").innerHTML = body.entries.slice(0, 5).map((e) => {
      const sources = e.sources.map((s) => `<span class="rounded bg-surface-container-high px-1.5 py-0.5 text-label-sm text-primary">${esc(s)}</span>`).join(" ");
      const icon = e.kind === "diagnosis" ? "troubleshoot" : "menu_book";
      return `<li class="flex flex-col gap-1 rounded-lg bg-surface-container-low p-space-sm">
        <span class="flex items-center gap-1 text-body-sm font-bold text-primary"><span class="material-symbols-outlined text-[16px] text-secondary">${icon}</span>${esc(e.asked)}</span>
        <span class="text-body-sm text-on-surface-variant">${esc(e.summary)}</span>
        <div class="flex flex-wrap items-center gap-1">${sources || '<span class="text-label-sm text-outline">no source found</span>'}
          <span class="ml-auto text-label-sm text-outline">${clock(e.at)} · ${ms(e.ms)}</span></div></li>`;
    }).join("");
  } catch {
    /* the panel keeps its last content */
  }
}

refreshKnowledge();
setInterval(refreshKnowledge, 4000);
showRules();
refreshActions();
setInterval(refreshActions, 3000);
refreshIncidents();
setInterval(refreshIncidents, 3000);
refreshLatency();
refreshErp();
setInterval(refreshLatency, 5000);
setInterval(refreshErp, 30_000);
setInterval(showShift, 60_000);

new DebugReport($("debug-download")).init();

registerServiceWorker();
