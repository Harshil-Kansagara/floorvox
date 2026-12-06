// FloorVox voice screen: wires the mic, the WebSocket, the speaker and the conversation stream.
import { ActionCards } from "./action-card.js";
import { DebugReport } from "./debug-report.js";
import { registerServiceWorker } from "./pwa.js";
import { MicCapture } from "./mic-capture.js";
import { PcmPlayer } from "./pcm-player.js";
import { VoiceClient } from "./voice-client.js";

const $ = (id) => document.getElementById(id);
const ui = {
  connChip: $("conn-chip"),
  connDot: $("conn-dot"),
  connLabel: $("conn-label"),
  log: $("log"),
  empty: $("empty"),
  pttWrap: $("ptt-wrap"),
  talk: $("talk"),
  talkIcon: $("talk-icon"),
  talkLabel: $("talk-label"),
  prompt: $("prompt"),
  promptDot: $("prompt-dot"),
  keyboard: $("keyboard-toggle"),
  form: $("text-form"),
  input: $("text-input"),
  replyStats: $("reply-stats"),
};

const clockTime = () =>
  new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

// Device-side end of speech: the last loud mic frame. Together with the server's measurement
// it shows how much of the wait is the network between the phone and Cloud Run.
class DeviceTurnTimer {
  constructor() {
    this.noiseFloor = 0;
    this.peak = 0;
    this.lastVoiceAt = null;
    this.waiting = false;
  }

  onFrame(rms, playing) {
    // Above the background and a tenth of the recent speech peak, as on the server.
    const voiced = rms >= Math.max(60, this.noiseFloor * 3, this.peak * 0.1);
    this.peak = Math.max(rms, this.peak * 0.996);
    this.noiseFloor =
      rms < this.noiseFloor ? rms : this.noiseFloor + 0.005 * (rms - this.noiseFloor);
    if (voiced && !playing) {
      this.lastVoiceAt = performance.now();
      this.waiting = true;
    }
  }

  onTyped() {
    this.lastVoiceAt = performance.now();
    this.waiting = true;
  }

  onReplyAudio() {
    if (!this.waiting || this.lastVoiceAt === null) return null;
    this.waiting = false;
    return Math.round(performance.now() - this.lastVoiceAt);
  }
}

// Supervisor and FloorVox messages, styled as in the Stitch design.
class Conversation {
  constructor(container, empty) {
    this.container = container;
    this.empty = empty;
    this.open = { heard: null, said: null };
    this.turns = []; // for the local debug report
  }

  history() {
    return this.turns
      .filter((t) => t.wrap.isConnected)
      .map((t) => ({
        at: t.at,
        who: t.who,
        text: t.text.textContent,
        reply_s: t.chip && !t.chip.classList.contains("hidden") ? t.chip.textContent : undefined,
      }));
  }

  bubble(kind) {
    if (this.open[kind]) return this.open[kind];
    this.empty.classList.add("hidden");
    const wrap = document.createElement("div");
    const header = document.createElement("div");
    const body = document.createElement("div");
    const text = document.createElement("p");
    const chip = document.createElement("span");
    header.className = "mb-1 flex items-center gap-2 px-1";
    text.className = "text-headline-md leading-snug text-primary";
    chip.className =
      "hidden rounded bg-secondary-fixed px-1.5 py-0.5 text-label-sm text-on-secondary-fixed tabular";
    if (kind === "heard") {
      wrap.className = "flex w-full flex-col items-end";
      header.innerHTML = `<span class="text-label-sm text-primary">Supervisor</span>
        <span class="text-label-sm text-outline tabular">${clockTime()}</span>`;
      body.className = "max-w-[94%] rounded-xl bg-surface-container-high p-space-md shadow-sm";
      body.append(text);
    } else {
      wrap.className = "flex w-full flex-col items-start";
      header.innerHTML = `<span class="flex items-center gap-1 text-label-sm uppercase text-secondary">
        <span class="material-symbols-outlined text-[16px]">smart_toy</span>FloorVox AI</span>`;
      header.append(chip);
      body.className =
        "relative max-w-[96%] overflow-hidden rounded-xl bg-surface-container-lowest p-space-md shadow-sm";
      body.innerHTML = '<div class="absolute bottom-0 left-0 top-0 w-2 bg-secondary-container"></div>';
      const inner = document.createElement("div");
      inner.className = "pl-2";
      inner.append(text);
      body.append(inner);
    }
    wrap.append(header, body);
    this.container.append(wrap);
    this.open[kind] = { text, chip, wrap };
    this.turns.push({ at: new Date().toISOString(), who: kind === "heard" ? "supervisor" : "floorvox", text, chip, wrap });
    return this.open[kind];
  }

  add(kind, text, final) {
    const { text: el } = this.bubble(kind);
    // Live transcripts arrive in pieces; a final message may repeat the whole sentence.
    el.textContent = final && text.length >= el.textContent.length ? text : el.textContent + text;
    if (kind === "said") this.open.heard = null;
    this.scroll();
  }

  replyLatency(ms) {
    const { chip } = this.bubble("said");
    chip.textContent = `${(ms / 1000).toFixed(1)}s`;
    chip.classList.remove("hidden");
  }

  note(text) {
    const line = document.createElement("div");
    line.className = "self-center rounded bg-surface-container px-2 py-1 text-label-sm text-on-surface-variant";
    line.textContent = text;
    this.container.append(line);
    this.scroll();
  }

  safetyCard(card) {
    // Safety steps from the plant's SOPs, in full. Read aloud the first time in an incident;
    // after that FloorVox only names them and this card carries the text.
    this.empty.classList.add("hidden");
    const wrap = document.createElement("div");
    wrap.className = "w-full rounded-xl border-2 border-error bg-error-container p-space-md text-on-error-container shadow-sm";
    const head = document.createElement("div");
    head.className = "mb-2 flex items-center gap-2 text-label-sm uppercase";
    head.innerHTML = '<span class="material-symbols-outlined text-[18px]">health_and_safety</span>';
    head.append(card.title || "Safety steps", card.read_aloud ? "" : " · on screen");
    wrap.append(head);
    for (const step of card.steps || []) {
      const title = document.createElement("p");
      title.className = "mt-2 font-semibold";
      title.textContent = `${step.cite} · ${step.heading}`;
      const text = document.createElement("p");
      text.className = "whitespace-pre-line text-body-md";
      text.textContent = step.text;
      wrap.append(title, text);
    }
    this.container.append(wrap);
    this.turns.push({ at: new Date().toISOString(), who: "screen", text: { textContent: `[safety card] ${(card.steps || []).map((s) => s.cite).join(", ")}` }, wrap });
    this.scroll();
  }

  closeTurn() {
    // A reply with no words ("…") is audio-only noise; keep the screen clean.
    for (const bubble of Object.values(this.open)) {
      if (bubble && !/[\p{L}\p{N}]/u.test(bubble.text.textContent)) bubble.wrap.remove();
    }
    this.open = { heard: null, said: null };
  }

  scroll() {
    this.container.scrollTop = this.container.scrollHeight;
    window.scrollTo({ top: document.body.scrollHeight });
  }
}

class FloorVoxApp {
  constructor() {
    this.mic = new MicCapture();
    this.player = null;
    this.client = null;
    this.timer = new DeviceTurnTimer();
    this.conversation = new Conversation(ui.log, ui.empty);
    this.cards = new ActionCards(ui.log, ui.empty, () => this.conversation.scroll());
    this.active = false;
    this.lastDeviceMs = null;
    this.lastServerMs = null;
    ui.talk.addEventListener("click", () => (this.active ? this.stop() : this.start()));
    ui.keyboard.addEventListener("click", () => this.toggleKeyboard());
    ui.form.addEventListener("submit", (event) => this.sendTyped(event));
    this.setConnection("offline");
  }

  async start() {
    this.setConnection("connecting");
    try {
      this.player ??= new PcmPlayer();
      await this.player.resume(); // must happen inside the tap
      this.client = new VoiceClient();
      this.bindClient();
      await this.client.connect();
      await this.mic.start((pcm, rms) => {
        this.timer.onFrame(rms, this.player.playing);
        this.client.sendAudio(pcm);
      });
      this.active = true;
      this.setMic(true);
      this.setConnection("live");
      this.setPrompt("listening");
    } catch (error) {
      this.stop();
      this.conversation.note(error.message || "Could not start the microphone");
    }
  }

  stop() {
    this.active = false;
    this.mic.stop();
    this.client?.close();
    this.player?.flush();
    this.setMic(false);
    this.setConnection("offline");
    this.setPrompt("idle");
  }

  bindClient() {
    const on = (type, handler) =>
      this.client.addEventListener(type, (event) => handler(event.detail));
    on("audio", ({ data }) => {
      const ms = this.timer.onReplyAudio();
      if (ms !== null) {
        this.lastDeviceMs = ms;
        this.conversation.replyLatency(ms);
        this.showStats();
      }
      this.player.play(data);
      this.setPrompt("speaking");
    });
    on("action", ({ action }) => {
      this.conversation.closeTurn(); // the card sits after the reply that proposed it
      this.cards.show(action);
    });
    on("safety", ({ card }) => this.conversation.safetyCard(card));
    on("heard", ({ text, final }) => this.conversation.add("heard", text, final));
    on("said", ({ text, final }) => this.conversation.add("said", text, final));
    on("latency", ({ ms }) => {
      this.lastServerMs = ms;
      this.showStats();
    });
    on("interrupted", () => {
      this.player.flush(); // barge-in: stop talking at once
      this.conversation.closeTurn();
      if (this.active) this.setPrompt("listening");
    });
    on("turn_complete", () => {
      this.conversation.closeTurn();
      if (this.active) this.setPrompt("listening");
    });
    on("error", ({ message }) => this.conversation.note(`Error: ${message}`));
    on("go_away", () => this.conversation.note("Session ending soon"));
    on("closed", () => {
      if (this.active) {
        this.conversation.note("Connection closed. Tap the button to start again.");
        this.stop();
      }
    });
  }

  toggleKeyboard() {
    ui.form.classList.toggle("hidden");
    ui.form.classList.toggle("flex");
    if (!ui.form.classList.contains("hidden")) ui.input.focus();
  }

  sendTyped(event) {
    event.preventDefault();
    const text = ui.input.value.trim();
    if (!text) return;
    if (!this.client?.open) {
      this.conversation.note("Tap the button first to connect");
      return;
    }
    this.timer.onTyped();
    this.conversation.add("heard", text, true);
    this.client.sendText(text);
    ui.input.value = "";
  }

  showStats() {
    const parts = [];
    if (this.lastDeviceMs !== null) parts.push(`Reply ${(this.lastDeviceMs / 1000).toFixed(1)} s on this phone`);
    if (this.lastServerMs !== null) parts.push(`${(this.lastServerMs / 1000).toFixed(1)} s server`);
    ui.replyStats.textContent = parts.join(" · ");
  }

  setMic(live) {
    ui.pttWrap.classList.toggle("ptt-live", live);
    ui.talk.classList.toggle("bg-primary-container", !live);
    ui.talk.classList.toggle("bg-secondary-container", live);
    ui.talkIcon.textContent = live ? "stop" : "mic";
    ui.talkLabel.textContent = live ? "Stop" : "Boliye";
    ui.talk.setAttribute("aria-label", live ? "Stop talking" : "Start talking to FloorVox");
  }

  setConnection(state) {
    const styles = {
      offline: ["bg-surface-container", "bg-outline", "text-on-surface-variant", "OFFLINE"],
      connecting: ["bg-secondary-fixed", "bg-secondary-container animate-pulse", "text-on-secondary-fixed", "CONNECTING"],
      live: ["bg-tertiary-container", "bg-tertiary-fixed animate-ping", "text-tertiary-fixed", "ONLINE"],
    }[state];
    ui.connChip.className = `flex items-center gap-1.5 rounded-xl px-2 py-1 ${styles[0]}`;
    ui.connDot.className = `h-2.5 w-2.5 rounded-full ${styles[1]}`;
    ui.connLabel.className = `text-label-sm ${styles[2]}`;
    ui.connLabel.textContent = styles[3];
  }

  setPrompt(state) {
    const prompts = {
      idle: ["bg-outline", "Tap to talk · Bolo"],
      listening: ["bg-secondary-container animate-pulse", "Listening on CNC-3… (Bolo, sun raha hoon)"],
      speaking: ["bg-on-tertiary-container", "FloorVox is replying · talk to interrupt"],
    }[state];
    ui.promptDot.className = `h-2.5 w-2.5 shrink-0 rounded-full ${prompts[0]}`;
    ui.prompt.textContent = prompts[1];
  }
}

const app = new FloorVoxApp();
new DebugReport(document.getElementById("debug-download"), app.conversation).init();

registerServiceWorker();
