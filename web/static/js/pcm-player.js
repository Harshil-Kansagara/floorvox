// Plays the 24 kHz PCM16 reply as it streams in, gap-free, and stops instantly on barge-in.
const REPLY_RATE = 24000;

export class PcmPlayer {
  constructor() {
    this.context = new AudioContext();
    this.nextStart = 0;
    this.sources = new Set();
  }

  // Must be called from a tap or click: browsers only allow audio after a user gesture.
  async resume() {
    if (this.context.state !== "running") await this.context.resume();
  }

  get playing() {
    return this.sources.size > 0;
  }

  play(arrayBuffer) {
    const pcm = new Int16Array(arrayBuffer);
    const buffer = this.context.createBuffer(1, pcm.length, REPLY_RATE);
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) samples[i] = pcm[i] / 0x8000;

    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.context.destination);
    // Queue each chunk right after the previous one; a small lead avoids clicks.
    const startAt = Math.max(this.context.currentTime + 0.02, this.nextStart);
    source.start(startAt);
    this.nextStart = startAt + buffer.duration;
    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
  }

  // Barge-in: the supervisor started talking, so drop everything still queued.
  flush() {
    this.sources.forEach((source) => {
      try {
        source.stop();
      } catch {
        /* already stopped */
      }
    });
    this.sources.clear();
    this.nextStart = 0;
  }
}
