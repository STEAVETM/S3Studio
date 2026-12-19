// S3 Studio local addition, 2026-12-19 (GPLv3).
import type * as ort from "onnxruntime-node";

/** The index belongs to DXGI, independently of CUDA's device enumeration. */
export function packedDevice(
  enabled: string | undefined,
  id = "0",
): number | undefined {
  if (enabled !== "1") return undefined;
  if (!/^\d+$/.test(id) || Number(id) > 0x7fffffff) {
    throw new Error("Invalid S3SI_PACKED_DEVICE index");
  }
  return Number(id);
}

/** Both the icon and map models always read four allies and four enemies. */
export function teamSessionOptions(
  deviceId?: number,
): ort.InferenceSession.SessionOptions {
  const cpu = { intraOpNumThreads: 1, interOpNumThreads: 1 };
  if (deviceId === undefined) return cpu;
  return {
    ...cpu,
    executionProviders: [{ name: "dml", deviceId }, "cpu"],
    enableMemPattern: false,
    executionMode: "sequential",
    freeDimensionOverrides: { batch: 8 },
  };
}
