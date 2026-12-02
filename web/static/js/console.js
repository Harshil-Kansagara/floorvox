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
refreshLatency();
refreshErp();
setInterval(refreshLatency, 5000);
setInterval(refreshErp, 30_000);
setInterval(showShift, 60_000);
