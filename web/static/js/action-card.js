// Confirmation card on the voice screen (Stitch: "Pending supervisor confirmation").
// One card per action; it updates in place as the action moves from proposed to done.

const esc = (text) =>
  String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const VERBS = {
  rejection: (a) => `Record ${a.quantity} rejected`,
  hold: () => "Hold batch and machine",
  purchase: () => "Raise purchase request",
  fix: () => "Agree this fix",
  verification: () => "Record trial result",
  release: () => "Release batch and machine",
};

const FLOORVOX_ONLY = new Set(["fix", "verification"]);

const criteriaText = (c) =>
  c ? `${c.trial_pieces} trial pieces, at most ${c.allowed_defects} with ${c.defect || "the defect"}` : "";

const BANNERS = {
  proposed: ["bg-secondary-container text-on-secondary", "warning", "Pending supervisor confirmation", "Action required"],
  needs_approval: ["bg-secondary-fixed text-on-secondary-fixed", "hourglass_top", "Waiting for plant lead approval", "Approval"],
  committed: ["bg-tertiary-container text-tertiary-fixed", "check_circle", "Done in ERP", "Committed"],
  discarded: ["bg-surface-container-high text-primary", "close", "Cancelled · nothing changed", "Nahi"],
  rejected: ["bg-surface-container-high text-primary", "block", "Plant lead did not approve", "Not approved"],
  undoing: ["bg-surface-container-high text-primary", "hourglass_top", "Undoing in ERP…", "Undoing"],
  undone: ["bg-surface-container-high text-primary", "undo", "Undone in ERP", "Undone"],
  failed: ["bg-error text-on-error", "error", "ERP refused · nothing changed", "Failed"],
};

export class ActionCards {
  constructor(container, empty, onScroll) {
    this.container = container;
    this.empty = empty;
    this.onScroll = onScroll;
    this.cards = new Map();
    this.timers = new Map();
    this.pendingId = null;
    this.pending = document.getElementById("pending");
    document.getElementById("pending-yes").addEventListener("click", () => this.decide("confirm"));
    document.getElementById("pending-no").addEventListener("click", () => this.decide("discard"));
  }

  // The latest proposal also gets HAAN / NAHI in the dock, so they never scroll out of reach.
  updatePending(action) {
    if (action.status === "proposed") {
      this.pendingId = action.id;
      document.getElementById("pending-title").textContent = action.title;
      this.pending.classList.replace("hidden", "flex");
    } else if (action.id === this.pendingId) {
      this.pendingId = null;
      this.pending.classList.replace("flex", "hidden");
    }
  }

  async decide(op) {
    if (!this.pendingId) return;
    const id = this.pendingId;
    this.pending.classList.replace("flex", "hidden");
    const response = await fetch(`/api/actions/${id}/${op}`, { method: "POST" });
    if (response.ok) this.show(await response.json());
    else this.pending.classList.replace("hidden", "flex");
  }

  show(action) {
    this.updatePending(action);
    this.empty.classList.add("hidden");
    let card = this.cards.get(action.id);
    if (!card) {
      card = document.createElement("section");
      card.className = "flex flex-col overflow-hidden rounded-xl bg-surface-container-lowest shadow-lg";
      card.addEventListener("click", (event) => this.onButton(event, action.id));
      this.container.append(card);
      this.cards.set(action.id, card);
    }
    card.innerHTML = this.render(action);
    this.startUndoTimer(action, card);
    this.onScroll();
  }

  render(a) {
    let [bannerClass, icon, label, chip] = BANNERS[a.status] ?? BANNERS.proposed;
    // Fixes and trial results are FloorVox records (Firestore and the incident), not ERP documents.
    if (FLOORVOX_ONLY.has(a.kind)) label = { committed: "Recorded in FloorVox", undone: "Undone" }[a.status] ?? label;
    if (a.status === "committed" && a.details?.undo === "failed") label = "Undo failed · still done in ERP";
    const fields = [];
    if (a.machine) fields.push(["Machine station", a.machine, ""]);
    if (a.batch) fields.push(["Target batch", a.batch, a.item_code ?? ""]);
    if (a.kind === "purchase") fields.push(["Spare part", a.item_code, a.value_inr ? `≈ ₹${Math.round(a.value_inr).toLocaleString("en-IN")}` : ""]);
    const grid = fields
      .map(([k, v, sub]) => `<div class="flex flex-col"><span class="text-label-sm uppercase tracking-wider text-on-surface-variant">${esc(k)}</span>
        <span class="text-headline-md text-primary">${esc(v)}</span><span class="text-label-sm text-outline">${esc(sub)}</span></div>`)
      .join("");
    const quantity =
      a.kind === "rejection"
        ? `<div class="col-span-2 flex flex-col pt-2"><span class="flex items-center gap-1 text-label-sm uppercase tracking-wider text-error">
             <span class="material-symbols-outlined text-[16px]">cancel</span>Scrap / reject count</span>
             <span class="text-headline-xl-mobile text-error tabular">${esc(a.quantity)} pieces</span></div>`
        : a.kind === "hold"
          ? `<div class="col-span-2 flex flex-col pt-2"><span class="text-label-sm uppercase tracking-wider text-on-surface-variant">To quarantine</span>
             <span class="text-headline-md text-primary tabular">${esc(a.quantity)} pieces · machine to Problem</span></div>`
          : a.kind === "fix"
            ? `<div class="col-span-2 flex flex-col pt-2"><span class="flex items-center gap-1 text-label-sm uppercase tracking-wider text-on-surface-variant">
               <span class="material-symbols-outlined text-[16px]">fact_check</span>Success criteria · agreed before the trial</span>
               <span class="text-body-md font-bold text-primary">${esc(criteriaText(a.details?.criteria))}</span></div>`
            : a.kind === "verification"
              ? `<div class="col-span-2 flex flex-col pt-2"><span class="text-label-sm uppercase tracking-wider text-on-surface-variant">Trial result</span>
                 <span class="text-headline-xl-mobile tabular ${a.details?.defective ? "text-error" : "text-tertiary"}">${esc(a.details?.defective)} of ${esc(a.details?.trial_pieces)} defective</span>
                 <span class="text-label-sm text-outline">Needed: ${esc(criteriaText(a.details?.criteria))}</span></div>`
              : a.kind === "release"
                ? `<div class="col-span-2 flex flex-col pt-2"><span class="text-label-sm uppercase tracking-wider text-on-surface-variant">Back to Finished Goods</span>
                   <span class="text-headline-md text-primary tabular">${esc(a.quantity)} pieces · machine to Production</span></div>`
                : "";
    const REASON_LABELS = { rejection: "Defect symptom", fix: "Fix", verification: "Fix being checked" };
    const reason = a.reason
      ? `<div class="col-span-2 flex flex-col"><span class="text-label-sm uppercase tracking-wider text-on-surface-variant">${REASON_LABELS[a.kind] ?? "Reason"}</span>
         <span class="text-body-md font-bold text-primary">${esc(a.reason)}</span></div>`
      : "";
    const rules = (a.policy_notes ?? [])
      .map((note) => `<div class="flex items-start gap-space-xs rounded-xl bg-surface-container p-space-sm">
          <span class="material-symbols-outlined mt-0.5 shrink-0 text-[22px] text-secondary">shield</span>
          <div class="flex flex-col"><span class="text-label-sm uppercase text-secondary">Plant rule</span>
          <p class="mt-0.5 text-body-sm leading-tight text-on-surface">${esc(note)}</p></div></div>`)
      .join("");
    const erp = (a.erp_refs ?? []).length
      ? `<div class="flex flex-wrap gap-1.5">${a.erp_refs
          .map((r) => `<span class="rounded bg-surface-container-high px-2 py-0.5 text-label-sm text-primary">${esc(r.doctype)} ${esc(r.name)} · ${["draft", "submitted", "cancelled"][r.docstatus]}</span>`)
          .join("")}</div>`
      : "";
    const error = a.error ? `<p class="text-body-sm text-error">${esc(a.error)}</p>` : "";
    return `
      <div class="flex items-center justify-between px-space-md py-space-sm ${bannerClass}">
        <div class="flex items-center gap-2"><span class="material-symbols-outlined text-[24px]">${icon}</span>
          <span class="text-label-md uppercase tracking-wider">${esc(label)}</span></div>
        <span class="rounded bg-primary px-2 py-1 text-label-sm uppercase text-on-primary">${esc(chip)}</span>
      </div>
      <div class="flex flex-col gap-space-md p-space-md">
        <div class="grid grid-cols-2 gap-space-sm rounded-xl bg-surface-container-low p-space-sm">${grid}${quantity}${reason}</div>
        ${rules}${erp}${error}${this.buttons(a)}
      </div>`;
  }

  buttons(a) {
    if (a.status === "proposed") {
      return `<div class="flex flex-col gap-space-sm">
        <button data-op="confirm" class="press flex min-h-[64px] w-full items-center justify-between rounded-xl bg-tertiary-container px-space-md text-tertiary-fixed">
          <span class="flex items-center gap-space-sm"><span class="material-symbols-outlined text-[28px]">check_circle</span>
          <span class="flex flex-col text-left"><span class="text-label-lg uppercase">Haan · ${esc(VERBS[a.kind]?.(a) ?? "Confirm")}</span>
          <span class="text-label-sm opacity-90">${a.requires_approval ? "Then the plant lead approves" : "Changes the ERP; undo available"}</span></span></span>
          <span class="material-symbols-outlined text-[26px]">arrow_forward</span></button>
        <button data-op="discard" class="flex min-h-[58px] w-full items-center justify-between rounded-xl bg-surface-container-high px-space-md text-primary">
          <span class="flex items-center gap-space-sm"><span class="material-symbols-outlined text-[24px]">close</span>
          <span class="flex flex-col text-left"><span class="text-label-md uppercase">Nahi · Don't do it</span>
          <span class="text-label-sm text-on-surface-variant">The draft is deleted</span></span></span></button>
      </div>`;
    }
    if (a.status === "committed" && a.undo_until && new Date(a.undo_until) > new Date()) {
      return `<button data-op="undo" class="flex min-h-[56px] w-full items-center justify-center gap-2 rounded-xl border-2 border-[#94A3B8] bg-surface-container-lowest text-label-lg uppercase text-primary">
        <span class="material-symbols-outlined">undo</span><span>Undo</span><span data-countdown class="tabular"></span></button>`;
    }
    return "";
  }

  startUndoTimer(action, card) {
    clearInterval(this.timers.get(action.id));
    const label = card.querySelector("[data-countdown]");
    if (!label) return;
    const tick = () => {
      const left = Math.max(0, Math.round((new Date(action.undo_until) - new Date()) / 1000));
      label.textContent = `(${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")})`;
      if (!left) {
        clearInterval(this.timers.get(action.id));
        card.querySelector("[data-op=undo]")?.remove();
      }
    };
    tick();
    this.timers.set(action.id, setInterval(tick, 1000));
  }

  async onButton(event, id) {
    const button = event.target.closest("button[data-op]");
    if (!button) return;
    button.disabled = true;
    button.classList.add("opacity-60");
    const response = await fetch(`/api/actions/${id}/${button.dataset.op}`, { method: "POST" });
    if (response.ok) this.show(await response.json());
    else {
      button.disabled = false;
      button.classList.remove("opacity-60");
      alertBanner(button, (await response.json()).detail ?? "Could not apply");
    }
  }
}

function alertBanner(near, text) {
  const note = document.createElement("p");
  note.className = "text-body-sm text-error";
  note.textContent = text;
  near.after(note);
}
