// Web Audio PCM Player for low-latency live audio stream playback

class AudioRelayPlayer {
  private audioCtx: AudioContext | null = null;
  private nextPlayTime: number = 0;
  private sampleRate: number = 16000;
  private isEnabled: boolean = false;

  public enable() {
    this.isEnabled = true;
    if (!this.audioCtx || this.audioCtx.state === 'closed') {
      this.audioCtx = new (window.AudioContext || (window as any).webkitAudioContext)({
        sampleRate: this.sampleRate,
      });
    }
    if (this.audioCtx.state === 'suspended') {
      this.audioCtx.resume();
    }
    this.nextPlayTime = this.audioCtx.currentTime;
  }

  public disable() {
    this.isEnabled = false;
    if (this.audioCtx) {
      this.audioCtx.close().catch(() => {});
      this.audioCtx = null;
    }
    this.nextPlayTime = 0;
  }

  public playChunk(base64Pcm: string) {
    if (!this.isEnabled || !base64Pcm) return;

    try {
      if (!this.audioCtx) {
        this.enable();
      }
      if (!this.audioCtx) return;

      // Decode base64 to 16-bit PCM
      const binaryString = atob(base64Pcm);
      const len = binaryString.length;
      const bytes = new Uint8Array(len);
      for (let i = 0; i < len; i++) {
        bytes[i] = binaryString.charCodeAt(i);
      }

      const pcm16 = new Int16Array(bytes.buffer);
      const float32 = new Float32Array(pcm16.length);
      for (let i = 0; i < pcm16.length; i++) {
        float32[i] = pcm16[i] / 32768.0;
      }

      // Create audio buffer
      const buffer = this.audioCtx.createBuffer(1, float32.length, this.sampleRate);
      buffer.copyToChannel(float32, 0);

      // Play buffer scheduled at nextPlayTime
      const source = this.audioCtx.createBufferSource();
      source.buffer = buffer;
      source.connect(this.audioCtx.destination);

      const currentTime = this.audioCtx.currentTime;
      if (this.nextPlayTime < currentTime) {
        this.nextPlayTime = currentTime;
      }

      source.start(this.nextPlayTime);
      this.nextPlayTime += buffer.duration;
    } catch (e) {
      console.error('[AudioRelayPlayer] Error playing audio chunk:', e);
    }
  }
}

export const audioRelayPlayer = new AudioRelayPlayer();
