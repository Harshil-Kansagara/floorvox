// WebSocket client for /ws/voice. Binary frames are audio; text frames are JSON events.
export class VoiceClient extends EventTarget {
  constructor(url = VoiceClient.defaultUrl()) {
    super();
    this.url = url;
    this.socket = null;
  }

  static defaultUrl() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    return `${scheme}://${location.host}/ws/voice`;
  }

  get open() {
    return this.socket?.readyState === WebSocket.OPEN;
  }

  connect() {
    return new Promise((resolve, reject) => {
      this.socket = new WebSocket(this.url);
      this.socket.binaryType = "arraybuffer";
      this.socket.onopen = () => resolve();
      this.socket.onerror = () => reject(new Error("Could not connect to FloorVox"));
      this.socket.onclose = () => this.emit("closed", {});
      this.socket.onmessage = (message) => {
        if (message.data instanceof ArrayBuffer) {
          this.emit("audio", { data: message.data });
        } else {
          const event = JSON.parse(message.data);
          this.emit(event.type, event);
        }
      };
    });
  }

  sendAudio(pcmBuffer) {
    if (this.open) this.socket.send(pcmBuffer);
  }

  sendText(text) {
    if (this.open) this.socket.send(JSON.stringify({ type: "text", text }));
  }

  close() {
    if (this.open) this.socket.send(JSON.stringify({ type: "audio_end" }));
    this.socket?.close();
  }

  emit(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }
}
