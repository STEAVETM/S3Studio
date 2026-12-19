// S3 Studio local addition, 2026-12-19 (GPLv3).
import {
  type CameraFrame,
  ENEMY_H,
  ENEMY_W,
  FEED_H,
  FEED_W,
  MAP_H,
  MAP_W,
  TIMER_H,
  TIMER_W,
  TOP_H,
  TOP_W,
} from "./camera.ts";
import { Crop } from "./ocr.ts";

// Python sends 8 little-endian float32s, a map flag, then padded BGR24
// rows: timer, feed, top strip, and (only on map frames) map + enemies.
const STRIDE = 600;
const TOP = TIMER_H + FEED_H;
const MAP = TOP + TOP_H;
const ENEMIES = MAP + MAP_H;
const SHORT = MAP * STRIDE * 3;
const LONG = (ENEMIES + ENEMY_H) * STRIDE * 3;
type Reader = Pick<typeof Deno.stdin, "readSync">;

function readExact(reader: Reader, dest: Uint8Array, header = false): boolean {
  let offset = 0;
  while (offset < dest.length) {
    const n = reader.readSync(offset ? dest.subarray(offset) : dest);
    if (n === null) {
      if (header && !offset) return false;
      throw new Error("Truncated packed marker frame");
    }
    offset += n;
  }
  return true;
}

// Remove row padding and swap B/R in the same pass.
function rgb(src: Uint8Array, row: number, w: number, h: number): Uint8Array {
  const out = new Uint8Array(w * h * 3);
  for (let y = 0, i = 0; y < h; y++) {
    let p = (row + y) * STRIDE * 3;
    const end = p + w * 3;
    for (; p < end; p += 3) {
      out[i++] = src[p + 2];
      out[i++] = src[p + 1];
      out[i++] = src[p];
    }
  }
  return out;
}

export function* readPackedFrames(
  reader: Reader,
  start = 0,
  fps = 10,
): Generator<CameraFrame> {
  if (fps !== 10 && fps !== 5) {
    throw new Error("Expected 5 or 10 packed samples/s");
  }
  const header = new Uint8Array(33);
  const raw = new Uint8Array(LONG);
  const short = raw.subarray(0, SHORT);
  const empty = new Uint8Array(0);
  const blank = new Crop(new Uint8Array(3), 1, 1);
  let index = 0;
  while (readExact(reader, header, true)) {
    const map = header[32];
    if (
      map > 1 || !new Float32Array(header.buffer, 0, 8).every(Number.isFinite)
    ) {
      throw new Error("Invalid packed marker header");
    }
    readExact(reader, map ? raw : short);
    yield {
      t: start + index++ / fps,
      context: header.slice(0, 32),
      timer: Crop.fromRegion(raw, STRIDE, 0, 0, TIMER_W, TIMER_H),
      feed: Crop.fromRegion(raw, STRIDE, 0, TIMER_H, FEED_W, TOP),
      top: rgb(raw, TOP, TOP_W, TOP_H),
      map: map ? rgb(raw, MAP, MAP_W, MAP_H) : empty,
      enemies: map ? rgb(raw, ENEMIES, ENEMY_W, ENEMY_H) : empty,
      topHi: empty,
      rule: blank,
      objective: blank,
      marker: empty,
    };
  }
}
