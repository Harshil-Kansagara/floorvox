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
setInterval(refreshLatency, 5000);
setInterval(showShift, 60_000);
