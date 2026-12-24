import { afterEach, describe, expect, it, vi } from "vitest";

import { encodeWav, recordingToWav } from "./wavRecording";

async function readWav(blob: Blob): Promise<{ rate: number; samples: number[] }> {
  const view = new DataView(await blob.arrayBuffer());
  const samples = [];
  for (let offset = 44; offset < view.byteLength; offset += 2) {
    samples.push(view.getInt16(offset, true));
  }
  expect(view.getUint32(4, true)).toBe(view.byteLength - 8);
  expect(view.getUint32(40, true)).toBe(samples.length * 2);
  return { rate: view.getUint32(24, true), samples };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("encodeWav", () => {
  it("writes 16-bit mono samples and clips what is too loud", async () => {
    const blob = encodeWav(new Float32Array([0, 1, -1, 2, -2]), 16000);

    expect(blob.type).toBe("audio/wav");
    expect(await readWav(blob)).toEqual({ rate: 16000, samples: [0, 32767, -32767, 32767, -32767] });
  });
});

describe("recordingToWav", () => {
  it("mixes the channels of a decoded recording at 16 kHz", async () => {
    const channels = [new Float32Array([1, 0]), new Float32Array([0, 0])];
    const rates: number[] = [];
    vi.stubGlobal(
      "OfflineAudioContext",
      class {
        constructor(_channels: number, _length: number, rate: number) {
          rates.push(rate);
        }
        decodeAudioData = async (): Promise<unknown> => ({
          length: 2,
          numberOfChannels: 2,
          getChannelData: (index: number) => channels[index],
        });
      },
    );

    const wav = await recordingToWav(new Blob(["webm"], { type: "audio/webm" }));

    expect(rates).toEqual([16000]);
    expect(await readWav(wav)).toEqual({ rate: 16000, samples: [16384, 0] });
  });
});
