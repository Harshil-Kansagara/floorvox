// Action-log console. Live today: voice reply-time metrics. Actions, incidents and the shift
// summary are filled in as those features land.
const $ = (id) => document.getElementById(id);

// Demo plant shift pattern; a real plant's pattern would come from its settings.
const SHIFTS = [
  { name: "A", start: "06:00", end: "14:30" },
  { name: "B", start: "14:30", end: "23:00" },
  { name: "C", start: "23:00", end: "06:00" },
];

function currentShift(now = new Date()) {
  const minutes = now.getHours() * 60 + now.getMinutes();
  const toMinutes = (hhmm) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3));
  return SHIFTS.find(({ start, end }) => {
    const s = toMinutes(start);
    const e = toMinutes(end);
    return s < e ? minutes >= s && minutes < e : minutes >= s || minutes < e;
  });
}

function showShift() {
  const shift = currentShift();
  $("shift").textContent = `Shift ${shift.name} (${shift.start}–${shift.end})`;
  $("shift-chip").textContent = `Shift ${shift.name}`;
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
  undone: ["bg-surface-container text-on-surface-variant", "Undone"],
  failed: ["bg-error-container text-on-error-container", "Failed"],
};
const KIND_ICONS = { rejection: "cancel_presentation", hold: "lock", purchase: "shopping_cart_checkout" };
let actions = [];
let filter = "all";
const EMPTY_ROW = $("actions").innerHTML;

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
      <div class="flex flex-wrap gap-1">${refs}</div>${a.error ? `<span class="text-body-sm text-error">${esc(a.error)}</span>` : ""}</div></td>
    <td class="px-4 py-3.5 align-top"><span class="inline-flex rounded-full px-2.5 py-1 text-label-sm uppercase ${chipClass}">${chipText}</span></td>
    <td class="px-4 py-3.5 align-top"><div class="flex flex-col"><span class="text-label-md text-on-surface">${esc(a.decided_by ?? "Awaiting supervisor")}</span>${consent}</div></td>
    <td class="px-4 py-3.5 text-right align-top"><div class="flex flex-wrap justify-end gap-2">${buttons}</div></td></tr>`;
}

function renderActions() {
  const shown = filter === "all" ? actions : actions.filter((a) => a.status === filter);
  $("actions").innerHTML = shown.length ? shown.map(row).join("") : EMPTY_ROW;
  $("actions-count").textContent = `Showing ${shown.length} of ${actions.length} events`;
  const pending = actions.filter((a) => a.status === "needs_approval");
  const holds = actions.filter((a) => a.kind === "hold" && a.status === "committed");
  $("kpi-holds").textContent = holds.length;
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
bindLanguageTabs();
bindActions();
refreshActions();
setInterval(refreshActions, 3000);
refreshLatency();
refreshErp();
setInterval(refreshLatency, 5000);
setInterval(refreshErp, 30_000);
setInterval(showShift, 60_000);
