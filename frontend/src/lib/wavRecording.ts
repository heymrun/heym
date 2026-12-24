/** What speech recognition works with; recording finer than this only makes the upload larger. */
const SAMPLE_RATE = 16000;
const HEADER_BYTES = 44;

/** Mono samples between -1 and 1 as a 16-bit WAV file. */
export function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const view = new DataView(new ArrayBuffer(HEADER_BYTES + samples.length * 2));
  const text = (offset: number, value: string): void => {
    for (let i = 0; i < value.length; i += 1) view.setUint8(offset + i, value.charCodeAt(i));
  };
  text(0, "RIFF");
  view.setUint32(4, view.byteLength - 8, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // one channel
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, index) => {
    const clipped = Math.max(-1, Math.min(1, sample));
    view.setInt16(HEADER_BYTES + index * 2, Math.round(clipped * 0x7fff), true);
  });
  return new Blob([view.buffer], { type: "audio/wav" });
}

/**
 * A microphone recording as WAV. Browsers record WebM or MP4, which the speech recognition
 * on the Heym instance cannot open, but the browser that recorded it can.
 */
export async function recordingToWav(recording: Blob): Promise<Blob> {
  // Decoding resamples to the rate of its context.
  const context = new OfflineAudioContext(1, 1, SAMPLE_RATE);
  const decoded = await context.decodeAudioData(await recording.arrayBuffer());
  const mono = new Float32Array(decoded.length);
  for (let channel = 0; channel < decoded.numberOfChannels; channel += 1) {
    decoded.getChannelData(channel).forEach((sample, index) => {
      mono[index] += sample / decoded.numberOfChannels;
    });
  }
  return encodeWav(mono, SAMPLE_RATE);
}
