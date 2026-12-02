// Microphone capture: getUserMedia -> AudioWorklet -> 40 ms PCM16 frames at 16 kHz.
export class MicCapture {
  constructor() {
    this.context = null;
    this.stream = null;
    this.node = null;
  }

  async start(onFrame) {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        // Echo cancellation stops FloorVox hearing its own voice from the speaker, which keeps
        // barge-in working. Noise suppression and gain control help on a loud floor.
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    this.context = new AudioContext();
    await this.context.audioWorklet.addModule("/static/js/audio-capture-worklet.js");
    const source = this.context.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.context, "pcm-capture");
    this.node.port.onmessage = (event) => onFrame(event.data.pcm, event.data.rms);
    // Some browsers only run a worklet that reaches the output; a muted gain keeps it silent.
    const mute = this.context.createGain();
    mute.gain.value = 0;
    source.connect(this.node).connect(mute).connect(this.context.destination);
  }

  stop() {
    this.node?.port.close();
    this.stream?.getTracks().forEach((track) => track.stop());
    this.context?.close();
    this.context = this.stream = this.node = null;
  }
}
