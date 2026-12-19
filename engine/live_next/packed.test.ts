// S3 Studio local addition, 2026-12-19 (GPLv3).
import { deepStrictEqual, strictEqual, throws } from "node:assert";
import { ContextClassifier } from "./context.ts";
import { readPackedFrames } from "./packed.ts";
import { packedDevice, teamSessionOptions } from "./packed_dml.ts";

function pipe(...chunks: Uint8Array[]) {
  let index = 0;
  let pos = 0;
  return {
    readSync(dest: Uint8Array) {
      const chunk = chunks[index];
      if (!chunk) return null;
      const n = Math.min(dest.length, chunk.length - pos, 8191);
      dest.set(chunk.subarray(pos, pos + n));
      pos += n;
      if (pos === chunk.length) {
        index++;
        pos = 0;
      }
      return n;
    },
  };
}

function packet(map: boolean) {
  const bytes = new Uint8Array(33 + 1800 * (map ? 1008 : 408));
  new Float32Array(bytes.buffer, 0, 8).set([
    map ? 0 : 9,
    map ? 9 : 0,
    0,
    0,
    0,
    0,
    -4,
    6,
  ]);
  bytes[32] = Number(map);
  return bytes;
}

Deno.test("packed frames preserve BGR OCR, RGB team crops, offsets and clock", async () => {
  const long = packet(true), short = packet(false);
  long.set([1, 2, 3], 33 + 1800 * 69 + 169 * 3);
  long.set([4, 5, 6], 33 + 1800 * 347 + 598 * 3);
  long.set([7, 8, 9], 33 + 1800 * 348);
  long.set([10, 11, 12], 33 + 1800 * 408);
  long.set([13, 14, 15], 33 + 1800 * 1007 + 459 * 3);
  const classifier = await ContextClassifier.create("unused", undefined, true);
  for (const fps of [5, 10]) {
    const input = pipe(long.subarray(0, 7), long.subarray(7), short);
    const [a, b] = [...readPackedFrames(input, 2.5, fps)];
    strictEqual(a.t, 2.5);
    strictEqual(b.t, 2.5 + 1 / fps);
    deepStrictEqual([...a.timer.data.slice(-3)], [1, 2, 3]);
    deepStrictEqual([...a.feed.data.slice(-3)], [4, 5, 6]);
    deepStrictEqual([...a.top.slice(0, 3)], [9, 8, 7]);
    deepStrictEqual([...a.map.slice(0, 3)], [12, 11, 10]);
    deepStrictEqual([...a.enemies.slice(-3)], [15, 14, 13]);
    strictEqual(b.map.length + b.enemies.length, 0);
    const prediction = await classifier.predict(a.context, 512, 288, a.t);
    deepStrictEqual(prediction.offset, { dx: -4, dy: 6 });
    strictEqual(prediction.signals.map_open, true);
    strictEqual(
      (await classifier.predict(b.context, 512, 288)).signals.hud,
      true,
    );
    b.context.fill(0);
    strictEqual(
      (await classifier.predict(b.context, 512, 288)).signals.map_open,
      null,
    );
  }
});

Deno.test("packed stream accepts clean EOF and rejects truncated or corrupt frames", () => {
  const bytes = packet(false);
  strictEqual(readPackedFrames(pipe()).next().done, true);
  const decode = (b: Uint8Array) => readPackedFrames(pipe(b)).next();
  throws(() => decode(bytes.subarray(0, 32)), /Truncated/);
  throws(() => decode(bytes.subarray(0, -1)), /Truncated/);
  bytes[32] = 2;
  throws(() => decode(bytes), /Invalid/);
  bytes[32] = 0;
  new Float32Array(bytes.buffer, 0, 8)[3] = NaN;
  throws(() => decode(bytes), /Invalid/);
});

Deno.test("fixed DirectML batch uses explicit DXGI adapter only when enabled", () => {
  strictEqual(packedDevice("0", "1"), undefined);
  strictEqual(packedDevice("1"), 0);
  throws(() => packedDevice("1", "-1"), /Invalid/);
  strictEqual(teamSessionOptions().executionProviders, undefined);
  const gpu = teamSessionOptions(packedDevice("1", "1"));
  deepStrictEqual(gpu.executionProviders, [
    { name: "dml", deviceId: 1 },
    "cpu",
  ]);
  deepStrictEqual(gpu.freeDimensionOverrides, { batch: 8 });
});
