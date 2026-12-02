// Runs on the audio thread. Turns the mic signal (usually 44.1 or 48 kHz float) into
// 16 kHz 16-bit PCM frames of 40 ms, the format Gemini Live expects.
const TARGET_RATE = 16000;
const FRAME_SAMPLES = 640; // 40 ms at 16 kHz

class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / TARGET_RATE; // input samples per output sample
    this.phase = 0;
    this.sum = 0;
    this.count = 0;
    this.frame = new Int16Array(FRAME_SAMPLES);
    this.filled = 0;
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i++) {
      // Average the input samples that fall into each output sample: a simple low-pass
      // filter that avoids aliasing when downsampling.
      this.sum += channel[i];
      this.count += 1;
      this.phase += 1;
      if (this.phase >= this.step) {
        this.phase -= this.step;
        const value = Math.max(-1, Math.min(1, this.sum / this.count));
        this.sum = 0;
        this.count = 0;
        this.frame[this.filled++] = value < 0 ? value * 0x8000 : value * 0x7fff;
        if (this.filled === FRAME_SAMPLES) this.flush();
      }
    }
    return true;
  }

  flush() {
    let energy = 0;
    for (let i = 0; i < FRAME_SAMPLES; i++) energy += this.frame[i] * this.frame[i];
    const rms = Math.sqrt(energy / FRAME_SAMPLES);
    const pcm = this.frame.slice().buffer;
    this.port.postMessage({ pcm, rms }, [pcm]);
    this.filled = 0;
  }
}

registerProcessor("pcm-capture", PcmCaptureProcessor);
