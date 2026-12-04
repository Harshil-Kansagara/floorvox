// Local testing only: a "Download debug report" button that saves one JSON file with the
// conversation (voice screen), actions with their traces, incidents, knowledge answers, latency
// and recent server logs. Shown only when the server says APP_ENV=local.

export class DebugReport {
  constructor(button, conversation = null) {
    this.button = button;
    this.conversation = conversation;
  }

  async init() {
    if (!this.button) return;
    try {
      const health = await (await fetch("/api/health")).json();
      if (!health.debug) return;
    } catch {
      return;
    }
    this.button.classList.remove("hidden");
    this.button.classList.add("flex");
    this.button.addEventListener("click", () => this.download());
  }

  async download() {
    const server = await (await fetch("/api/debug/report")).json();
    const report = {
      page: location.pathname,
      browser: navigator.userAgent,
      conversation: this.conversation ? this.conversation.history() : undefined,
      ...server,
    };
    const stamp = new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `floorvox-debug-${stamp}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  }
}
