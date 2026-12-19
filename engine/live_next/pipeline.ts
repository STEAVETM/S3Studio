// Modified by S3 Studio on 2026-12-19. Optional marker-only packed input.
// Based on spacemeowx2/s3si.ts c95cf013d507a5a8841b31770fb3718d7522b571 (GPLv3).
// Local feed callback, bounded event history and reduced detector/event set.
/**
 * OCR + context + temporal live pipeline.
 *
 * Every frame runs the screen-context classifier and the deterministic
 * temporal state machine.  The expensive OCR readers are event-scheduled
 * instead of run on every frame:
 *
 *   timer    2 Hz, always (cheap; proves the battle HUD is up)
 *   feed     immediately on a text-column change, then 0.4 s, and never at all
 *            when the visual detector sees no notification card
 *
 * Recognition never gates a state for a fixed time.  The temporal FSM owns the
 * screen state; the scheduler only decides when to spend an inference.
 */

import { ContextClassifier, type Signals } from "./context.ts";
import { readPackedFrames } from "./packed.ts";
import { packedDevice } from "./packed_dml.ts";
import {
  type CameraFrame,
  type CameraOptions,
  MARKER_H,
  MARKER_W,
  readCameraFrames,
} from "./camera.ts";
import { detectFeedCards, type FeedCard } from "./feed_cards.ts";
import { HudOffsetAggregator, type LayoutOffset } from "./layout.ts";
import { type Observation, OnlineFusion, type StepEvent } from "./temporal.ts";
import {
  Crop,
  findTextLines,
  SplatoonOCR,
  type UiLang,
  type UiLangOption,
} from "./ocr.ts";
import {
  type AssistEpisode,
  AssistEpisodeTracker,
  AssistYoloDetector,
  defaultAssistModelPath,
  type YoloDetection,
} from "./assist_yolo.ts";
import { EnemyDeathGate } from "./enemy_death_gate.ts";
import { NonFiniteModelOutputError } from "./model_manifest.ts";
import { TwoStageGate } from "./two_stage_gate.ts";
import { CaptureDropCounter } from "./capture_drops.ts";
import { Ewma, FrameRateMeter } from "./health.ts";
import { NameBook } from "./names.ts";
import { type LlmNameOptions, recognizeName } from "./llm-name.ts";
import {
  ObjectiveScoreReader,
  type ObjectiveState,
} from "./objective_score.ts";
import { type ModeHint, ModeHintTracker } from "./mode_hint.ts";
import { bgrToPngDataUrl } from "./png.ts";
import {
  readSpecialTiles,
  type SpecialEvent,
  SpecialHudTracker,
  type SpecialSide,
  type SpecialTileRead,
  WipeoutLatch,
} from "./special_hud.ts";
import { TeamLedger, type TeamState } from "./team.ts";

export type PipelineOptions = CameraOptions & {
  /** Only the marker sink omits objective and rotation OCR. */
  markerInput?: "standard" | "packed";
  /** Bound decoder state when the caller stores the full event log externally. */
  eventHistoryLimit?: number;
  models: string;
  recognitionModels: string;
  contextModel: string;
  /**
   * @deprecated The live path now uses a deterministic hysteresis FSM.
   * The path is accepted for compatibility with older launch commands.
   */
  hmm?: string;
  /** Optional closed-set roster for kill-feed victim matching. */
  roster?: string[] | null;
  /**
   * UI language of the recording: `zh-Hans` (default), `zh-Hant`, `ja`, `en`
   * or `auto` (first readable feed row). Only the feed grammar
   * changes; OCR itself is multilingual.
   */
  uiLang?: UiLangOption;
  /** Enables the eight-slot icon/map ledger (models_b4). */
  teamModels?: string;
  /**
   * Read the native top-HUD tiles for special-ready state and wipeouts.
   * Default true; it only needs the extra crop, no model.
   */
  specialHud?: boolean;
  /** Local recorder may request native-PTS validation independently of OCR. */
  onFeedFrame?: (feed: Crop, t: number) => void;
  /**
   * Assist YOLO model.  Defaults to `<models>/assist-yolo.onnx`; when the file
   * is missing the pipeline logs once and runs with assists disabled.
   */
  assistModel?: string;
  /** Vision LLM for the canonical victim name and its Chinese meaning. */
  llm?: LlmNameOptions;
  /** Fixed top-HUD calibration offset in nominal 1920x1080 space. */
  layoutOffset?: LayoutOffset;
  /**
   * Infer `layoutOffset` from the context model's `offset` head.  No extra
   * model is loaded: confident `hud` frames already carry `(dx, dy)`.
   */
  autoLayout?: boolean;
  /**
   * @deprecated Alias for `autoLayout`; the old `hud11n_960.onnx` one-shot
   * detector is no longer loaded.
   */
  layoutModel?: string;
  /** Optional threshold calibration JSON for `contextModel`. */
  contextCalibration?: string;
  log?: (line: string) => void;
  trace?: boolean;
  onObservation?: (observation: Observation) => void;
  /** Late canonical name for an identity (LLM reading). */
  onName?: (
    update: {
      id: number;
      victim: string;
      meaning: string | null;
      merged: number[];
    },
  ) => void;
};

/** Enemy slots are indices 4..7 of the eight-slot top-HUD ledger. */
function enemySlotsOf(slots: readonly string[]): boolean[] {
  const out: boolean[] = [];
  for (let i = 4; i < 8; i++) out.push(slots[i] !== "D");
  return out;
}

export type PipelineEvent =
  | {
    type: "session_start";
    t: number;
    session_id: number;
    battle_id: number;
  }
  | {
    type: "session_end";
    t: number;
    session_id: number;
    battle_id: number;
    kills: number;
  }
  | {
    type: "kill" | "assist";
    t: number;
    session_id: number | null;
    battle_id: number;
    victim: string | null;
    /** Stable per-battle identity; the overlay groups rows by this. */
    victim_id: number;
    victim_meaning: string | null;
    marker: string;
    kills: number;
    assists?: number;
  }
  | {
    type: "special_ready";
    t: number;
    battle_id: number;
    side: SpecialSide;
    /** 0..3 within the side, in top-HUD order. */
    slot: number;
  }
  | {
    type: "special_used";
    t: number;
    battle_id: number;
    side: SpecialSide;
    slot: number;
  }
  | {
    type: "wipeout";
    t: number;
    battle_id: number;
    side: SpecialSide;
    /** Battle-clock position (0:00 at the bell) for the overlay chart. */
    battle_t: number;
  };

export type PipelineState = {
  type: "state";
  live: true;
  t: number;
  battle_id: number;
  kills: number;
  assists: number;
  /** kills + assists: the result screen's combined splat counter. */
  kills_total: number;
  /** Assist-shaped hits dropped as fixed HUD (debug/diagnostic only). */
  assists_filtered: number;
  /** Two-stage gate: how many frames ran L2 vs were skipped. */
  assist_l2?: {
    total_frames: number;
    l2_frames_evaluated: number;
    l2_frames_skipped: number;
    windows_opened: number;
    skip_ratio: number;
    evaluation_ratio: number;
  };
  alive_self: number;
  alive_enemy: number;
  team_kills: number;
  team_deaths: number;
  battle_t: number;
  /** Configured analysis rate (`--fps`), not the measured one. */
  fps: number;
  /** Frames actually processed per wall-clock second (0 = not measured yet). */
  effective_fps?: number;
  /** Frames processed since startup, used to ignore model warm-up. */
  frames: number;
  /**
   * Live capture only: frames ffmpeg/dshow dropped before this process saw
   * them. Session total plus the trailing 5 s window, so a starved capture
   * pipeline is visible even when the mailbox is empty and `dropped_frames`
   * is 0.
   */
  capture_dropped_frames?: number;
  capture_drops_recent?: number;
  source: string;
  active: boolean;
  scene?: string;
  kills_matched: number;
  kills_unmatched: number;
  slots?: string[];
  /** Live diagnostics: what the screen context and temporal FSM saw last frame. */
  context?: string;
  confidence?: number;
  signals?: Signals;
  timer?: number | null;
  hmm?: string;
  /** How far the analysis clock trails the wall clock, in ms. */
  lag_ms?: number;
  /** Wall time the last frame spent in process(), smoothed over recent frames. */
  process_ms?: number;
  /** Live mailbox: raw frames dropped before they reached the decoders. */
  dropped_frames?: number;
  /** Live buffer: raw frames still queued behind the last decoded frame. */
  queue_depth?: number;
  /** Live buffer: queued backlog expressed as video time, in ms. */
  queue_ms?: number;
  /** Measured or explicit top-HUD offset in nominal 1920x1080 space. */
  layout_offset?: LayoutOffset;
  /**
   * Ranked objective counters read from the top HUD.  `null` in Turf War, the
   * lobby, the result screen and before the first confirmed read.
   * `myLead = enemyRemaining - myRemaining` (positive = our team ahead).
   */
  objective?: ObjectiveState | null;
  /** Ally special-ready flags, top-HUD slot order. */
  special_ready_self?: boolean[];
  /** Enemy special-ready flags, top-HUD slot order. */
  special_ready_enemy?: boolean[];
  special_ready_self_count?: number;
  special_ready_enemy_count?: number;
};

type OcrCache = {
  timer: { t: number; seconds: number | null; confidence: number };
  /** Decoded kill rows from the most recent feed read, oldest first. */
  feed: {
    t: number;
    rows: Array<{
      marker: string;
      victim: string | null;
      key: string | null;
      confidence: number;
      /** Top edge of the row inside the feed crop; disambiguates stacked cards. */
      y: number;
      /** Full-width row image for the vision LLM. */
      card: Crop;
    }>;
  } | null;
};

const FEED_STRIDE = 4;
const TIMER_STRIDE = 5;
/**
 * Objective counters change at most a few points per second.  Reading them at
 * half the frame cadence (~5 Hz at 10 fps) halves the extra cost while a
 * two-read confirmation still lands within ~0.4 s.
 */
const OBJECTIVE_STRIDE = 2;
/** Same acceptance floor as the offline adapter: low-confidence timer reads
 * are loading-screen noise, not battle time. */
const MIN_TIMER_CONFIDENCE = 0.8;

/**
 * Coarse white-text signature of the kill-feed text column.  The feed is a
 * static stack of rows; only a new row changes the signature, so unchanged
 * frames skip both OCR heads.  This is a content trigger, not a hold timer.
 *
 * The 205 luma threshold matches `findTextLines` / `hasKillfeedCandidate`:
 * with 170 every bright ink splash and map bloom behind the feed counted as a
 * signature change and re-ran PP-OCRv5 several times per second.
 */
function feedSignature(crop: Crop): number {
  let hash = 2166136261;
  const x0 = Math.min(169, Math.max(0, crop.width - 1));
  for (let y = 0; y < crop.height; y += 2) {
    for (let x = x0; x < crop.width; x += 2) {
      const i = (y * crop.width + x) * 3;
      const luma = (crop.data[i] + crop.data[i + 1] + crop.data[i + 2]) / 3;
      if (luma >= 205) {
        hash ^= ((x << 9) | y) >>> 0;
        hash = Math.imul(hash, 16777619) >>> 0;
      }
    }
  }
  return hash;
}

export class LivePipeline {
  #opts: PipelineOptions;
  #context: ContextClassifier;
  #ocr: SplatoonOCR;
  #fusion: OnlineFusion;
  #objective: ObjectiveScoreReader | null = null;
  /** Lobby/VS/result OCR latch for the current Anarchy rotation mode. */
  #modeHint = new ModeHintTracker();
  #lastModeOcrT = -Infinity;
  #lastModeHint: ModeHint | null = null;
  #team: TeamLedger | null = null;
  #teamState: TeamState | null = null;
  #special: SpecialHudTracker | null = null;
  #wipeouts = new WipeoutLatch();
  #cache: OcrCache = {
    timer: { t: -Infinity, seconds: null, confidence: 0 },
    feed: null,
  };
  /** Physical capsules detected on the current frame; lifecycle truth. */
  #feedCards: FeedCard[] = [];
  /** True when this frame actually inspected the feed crop. */
  #feedObserved = false;
  #frames = 0;
  #feedSig = -1;
  #lastFeedOcrT = -Infinity;
  #names = new NameBook();
  #llmQueue: Array<() => Promise<void>> = [];
  #llmInFlight = 0;
  #llmFailed = false;
  #kills = 0;
  #assists = 0;
  /** Assist YOLO detector; null when the model has not been shipped yet. */
  #assist: AssistYoloDetector | null = null;
  /** Cross-frame episode tracker for raw YOLO hits. */
  #episodes = new AssistEpisodeTracker();
  /** Causal gate: an assist marker needs an enemy death to explain it. */
  #enemyGate = new EnemyDeathGate();
  /** L1 -> L2 scheduler: YOLO only runs inside enemy-death / kill windows. */
  #stageGate = new TwoStageGate();
  /** One-shot warning when an export starts emitting non-finite values. */
  #warnedNonFinite = false;
  /** Latched after a non-finite output so a broken export is not re-run. */
  #assistNonFinite = false;
  /** Icon-only ledger used for the gate when the full team ledger is off. */
  #enemyReader: TeamLedger | null = null;
  #enemySlots: boolean[] | null = null;
  #warnedNoGate = false;
  /** First frame the gate had no enemy data, for the delayed warning. */
  #noGateSince = -1;
  #hudFiltered = 0;
  /**
   * Episodes waiting for their ±1.5 s window to close.  The enemy icon lags
   * the event, so a marker is only judged once the death it explains can
   * still appear on the HUD.
   */
  #pendingAssists: Array<{ episode: AssistEpisode; decideAt: number }> = [];
  #lastMarkerT = -Infinity;
  /** Start of the last emitted assist, to collapse pan-split episodes. */
  #lastAssistT = -Infinity;
  #battleId = 0;
  #battleStart = 0;
  #sessionStart = -1;
  #lastCtx:
    | { t: number; signals: Signals; cls: string; confidence: number }
    | null = null;
  #lastState: PipelineState | null = null;
  #lastScene = "";
  #menuScore = 0;
  #suppressed = false;
  #lastT = 0;
  /** Wall clock of the first frame and the t it carried. */
  #startWall = 0;
  #startT = 0;
  /** Live mailbox: capture time of the last frame, clock origin, and drops. */
  #liveClockOriginMs: number | null = null;
  #lastCapturedAtMs: number | undefined;
  #droppedBase = 0;
  #droppedInRun = 0;
  /** Live buffer: raw frames still queued behind the last decoded frame. */
  #queueDepth: number | undefined;
  /**
   * Wall time a frame spends in `process()`, smoothed over recent frames, so a
   * single ONNX stall does not warn but a CPU that is consistently over budget
   * does (see `health.ts`).
   */
  #processMs = new Ewma(0.25);
  /** Frames actually processed per wall second (trailing window). */
  #frameRate = new FrameRateMeter(3000);
  /** ffmpeg/dshow drops, counted from its stderr for the whole run. */
  #captureDrops = new CaptureDropCounter();
  /** `performance.now()` when the last frame finished processing. */
  #lastFrameDoneAt = 0;
  #log: (line: string) => void;
  /** Applied HUD offset; auto-calibration or the explicit option. */
  #layoutOffset: LayoutOffset | undefined;
  #autoLayout: boolean;
  #layoutAggregator = new HudOffsetAggregator(15);
  #layoutDone = true;
  /** Game-clock anchor so chart x-axis tracks real battle time (0:00..5:00+). */
  #clockDuration: number | null = null;
  #clockPrevTimer: number | null = null;
  #clockZeroSamples: number[] = [];
  #clockZeroT: number | null = null;

  private constructor(
    opts: PipelineOptions,
    context: ContextClassifier,
    ocr: SplatoonOCR,
    fusion: OnlineFusion,
  ) {
    this.#opts = opts;
    this.#context = context;
    this.#ocr = ocr;
    this.#fusion = fusion;
    this.#log = opts.log ?? (() => undefined);
    this.#layoutOffset = opts.layoutOffset;
    // An explicit offset wins; otherwise auto-calibration runs only when it
    // was requested.  `layoutModel` is kept as a deprecated alias so old
    // callers enable the path without loading the removed detector.
    this.#autoLayout = opts.autoLayout === true ||
      opts.layoutModel !== undefined;
    this.#layoutDone = !this.#autoLayout || opts.layoutOffset !== undefined;
  }

  static async create(opts: PipelineOptions): Promise<LivePipeline> {
    const log = opts.log ?? (() => undefined);
    const packed = opts.markerInput === "packed";
    const deviceId = packed
      ? packedDevice(Deno.env.get("S3SI_PACKED_DML"), Deno.env.get("S3SI_PACKED_DEVICE"))
      : undefined;
    const [context, ocr, team, assist, enemyReader] = await Promise.all(
      [
        ContextClassifier.create(opts.contextModel, opts.contextCalibration, packed),
        SplatoonOCR.create(opts.recognitionModels, { uiLang: opts.uiLang }),
        opts.teamModels
          ? TeamLedger.create(opts.teamModels, { deviceId })
          : Promise.resolve(null),
        AssistYoloDetector.create({
          modelPath: opts.assistModel ??
            defaultAssistModelPath(opts.models),
          log,
        }),
        // Full ledger off: still read the four enemy icons from the top HUD
        // so the assist gate has ground truth.  Icon-only is ~400 kB and one
        // 560x60 inference at 5 Hz.
        opts.teamModels
          ? Promise.resolve(null)
          : TeamLedger.create(opts.models, { map: false }),
      ],
    );
    const pipeline = new LivePipeline(
      opts,
      context,
      ocr,
      // Live server runs are unbounded; keep the frame tail and event history
      // small.  File replay keeps the full arrays for offline comparison.
      new OnlineFusion({
        maxFrames: 64,
        maxHistory: opts.eventHistoryLimit ?? (opts.file ? Infinity : 200),
      }),
    );
    pipeline.#team = team;
    // The special tracker needs no model: it reads the native top tiles.
    if (opts.specialHud !== false) {
      pipeline.#special = new SpecialHudTracker();
    }
    if (!opts.markerInput) {
      pipeline.#objective = new ObjectiveScoreReader(
        (crop) => ocr.recognizeLine(crop, { pad: 2 }),
      );
    }
    pipeline.#assist = assist;
    pipeline.#enemyReader = enemyReader;
    return pipeline;
  }

  get fusion(): OnlineFusion {
    return this.#fusion;
  }

  /** Resolved UI language used for kill prompts. */
  get uiLang(): UiLang {
    return this.#ocr.uiLang;
  }

  /**
   * Milliseconds since the last frame finished. `/healthz` reads this so a
   * frozen pipeline is visible between frames, which no state snapshot can
   * show. `-1` until the first frame arrives.
   */
  get lastFrameAgeMs(): number {
    if (!this.#lastFrameDoneAt) return -1;
    return Math.max(0, Math.round(performance.now() - this.#lastFrameDoneAt));
  }

  /** Upstream drops inside the trailing 5 s window, evaluated right now. */
  get captureDropsRecent(): number {
    return this.#captureDrops.recent();
  }

  get state(): PipelineState {
    return this.#snapshot();
  }

  /** Feed one camera frame; returns events that became final on this frame. */
  async process(frame: CameraFrame): Promise<PipelineEvent[]> {
    this.#frames++;
    this.#lastT = frame.t;
    if (frame.capturedAtMs !== undefined) {
      this.#lastCapturedAtMs = frame.capturedAtMs;
    }
    if (frame.dropped !== undefined) this.#droppedInRun = frame.dropped;
    if (frame.queueDepth !== undefined) this.#queueDepth = frame.queueDepth;
    if (this.#cache.feed && frame.t - this.#cache.feed.t > 0.6) {
      this.#cache.feed = null;
    }
    if (this.#opts.trace) {
      this.#log(`frame ${this.#frames} t=${frame.t.toFixed(1)}`);
    }
    const prediction = await this.#context.predict(
      frame.context,
      512,
      288,
      frame.t,
    );
    if (this.#opts.trace) this.#log(`  context ${prediction.class}`);
    const signals = prediction.signals;
    this.#lastCtx = {
      t: frame.t,
      signals,
      cls: prediction.class,
      confidence: prediction.confidence,
    };
    const inBattle = this.#fusion.sessionOpen;
    const active = inBattle || signals.hud === true ||
      signals.map_open === true;
    // Kick the icon/map ledger off now and let it overlap the OCR readers
    // below.  It is independent single-threaded ONNX work; awaiting it here
    // would serialize the whole frame.
    const teamPromise = this.#team && active &&
        (signals.hud === true || signals.map_open === true)
      ? this.#team.observe(frame, signals)
      : null;
    // Without the full ledger the assist gate still needs the four enemy
    // icons; the icon-only reader is cheap enough for 5 Hz.
    const enemyPromise = !this.#team && this.#enemyReader && active &&
        signals.hud === true && this.#frames % 2 === 0
      ? this.#enemyReader.observe(frame, signals)
      : null;

    const timer = this.#cache.timer;
    const liveTimer = timer.seconds !== null && timer.seconds > 0 &&
      timer.confidence >= MIN_TIMER_CONFIDENCE &&
      frame.t - timer.t <= 2.5;
    const menuish = prediction.class === "menu" ||
      prediction.class === "result_screen";
    // A readable counting battle timer contradicts a menu/result frame; do
    // not let transient menu hits accumulate during live play.
    if (liveTimer) this.#menuScore = 0;
    else {
      // Flicker-tolerant evidence: a menu/result frame adds one, any other
      // frame decays one.  Five net frames close the battle; one blip cannot.
      this.#menuScore = menuish
        ? Math.min(8, this.#menuScore + 1)
        : Math.max(0, this.#menuScore - 1);
    }
    const forcedEvents: StepEvent[] = [];
    if (this.#menuScore >= 5 && !liveTimer) {
      if (this.#fusion.sessionOpen) {
        forcedEvents.push(...this.#fusion.forceSessionEnd(frame.t));
        this.#feedSig = -1;
      }
      this.#suppressed = true;
      this.#menuScore = 0;
    }
    if (this.#opts.trace) {
      this.#log(
        `trace t=${frame.t.toFixed(1)} ctx=${prediction.class} ` +
          `conf=${prediction.confidence.toFixed(3)} ` +
          `hud=${signals.hud} map=${signals.map_open} ` +
          `menu=${signals.menu} finish=${signals.finish_banner} ` +
          `result=${signals.result_screen}`,
      );
    }

    if (
      this.#frames % TIMER_STRIDE === 0 ||
      this.#cache.timer.t < 0 ||
      // Read immediately on HUD onset (or while the timer is still missing),
      // then let the stride hold the steady 2 Hz cadence.
      (signals.hud === true && this.#cache.timer.seconds === null &&
        frame.t - this.#cache.timer.t >= 0.2)
    ) {
      const reading = await this.#ocr.timerCrop(frame.timer);
      this.#cache.timer = {
        t: frame.t,
        seconds: reading.rejected ? null : reading.seconds,
        confidence: reading.confidence,
      };
      this.#updateClock(frame.t, this.#cache.timer);
      if (this.#opts.trace) this.#log(`  timer ${this.#cache.timer.seconds}`);
    }

    // Zero-cost layout calibration using the context model's offset head,
    // gated to live in-battle HUD frames so lobby/transition frames cannot
    // lock a stale offset across subsequent battles.
    const liveTimerNow = this.#cache.timer.seconds !== null &&
      this.#cache.timer.seconds > 0 &&
      this.#cache.timer.confidence >= MIN_TIMER_CONFIDENCE &&
      frame.t - this.#cache.timer.t <= 2.5;
    this.#maybeCalibrate(signals, prediction, liveTimerNow);

    // The lobby / VS / result screens name the current Anarchy rotation rule.
    // Latch it before the first HUD frame so Rainmaker/Clam/Zones do not have
    // to be inferred from the tiny in-battle icon.
    if (!this.#opts.markerInput) await this.#readModeHint(frame, prediction);

    // Ranked objective counters.  A readable battle timer proves the HUD is
    // up even when the context classifier abstains; the X-map, Finish banner,
    // result and menu all hide the plates, so hold the last confirmed score
    // there instead of letting background ink produce numbers.
    const objectiveReadable = active && this.#fusion.sessionOpen &&
      liveTimerNow && signals.hud !== false &&
      signals.map_open !== true && signals.finish_banner !== true &&
      signals.result_screen !== true && signals.menu !== true;
    if (
      this.#objective && this.#frames % OBJECTIVE_STRIDE === 0
    ) {
      // The camera already shifted the objective crop by the explicit start
      // offset; only an auto-calibrated refinement still needs to move the
      // sub-ROIs inside that crop.
      const dx = (this.#layoutOffset?.dx ?? 0) -
        (this.#opts.layoutOffset?.dx ?? 0);
      const dy = (this.#layoutOffset?.dy ?? 0) -
        (this.#opts.layoutOffset?.dy ?? 0);
      const objective = await this.#objective.observe(
        frame.objective,
        frame.t,
        this.#battleId,
        objectiveReadable,
        dx === 0 && dy === 0 ? undefined : { dx, dy },
      );
      if (this.#opts.trace && this.#frames % 10 === 0) {
        this.#log(
          `  objective ${
            objective
              ? `${objective.myRemaining}:${objective.enemyRemaining}` +
                (objective.myLead >= 0
                  ? ` +${objective.myLead}`
                  : ` ${objective.myLead}`)
              : "-"
          }${objectiveReadable ? "" : " (hold)"}`,
        );
      }
    }

    const feedVisible = signals.result_screen !== true && signals.menu !== true;
    // A new row is fully visible only until the next row pushes it up, so it
    // must be read as soon as the text column changes instead of waiting for
    // the next stride tick.  The row tracker needs two readings before it
    // counts a row, so a one-frame slide-in artifact cannot mint a kill; the
    // 0.1 s floor caps an animated feed.
    // Physical capsules are the event identity; detect them on every frame so
    // an OCR miss or a name change cannot break a track.
    this.#feedCards = [];
    // HUD-loss frames are not evidence that a feed capsule disappeared; the
    // Transitions can hide the HUD while the toast stays.
    this.#feedObserved = active && feedVisible && signals.hud !== false;
    if (active && feedVisible) {
      const signature = feedSignature(frame.feed);
      const changed = signature !== this.#feedSig;
      // A new row is fully visible only until the next row pushes it up, so it
      // must be read as soon as the text column changes; unchanged frames only
      // need a 0.4 s refresh.  The 0.1 s floor caps an animated feed.
      const due = frame.t - this.#lastFeedOcrT >= 0.4;
      // The visual card detector is the gate: a capsule with the squid icon
      // and a bright text line is the only thing that can be a kill row.  It
      // also rejects the X-map's 开始地点 label and bright gameplay ink, and
      // it hands the recogniser a dynamic text ROI (no fixed 855/800 column).
      const cards = detectFeedCards(frame.feed);
      this.#feedCards = cards;
      if (!cards.length) {
        // Unframed text is not a kill card. Native icon hints run independently.
        this.#cache.feed = null;
        this.#feedSig = signature;
        this.#lastFeedOcrT = frame.t;
      } else if ((changed || due) && frame.t - this.#lastFeedOcrT >= 0.1) {
        this.#feedSig = signature;
        this.#lastFeedOcrT = frame.t;
        const rows = await this.#ocr.killfeedCrop(
          frame.feed,
          this.#opts.roster ?? null,
          false,
          cards,
        );
        const marked = rows.filter((item) => item.marker === "kill");
        this.#cache.feed = marked.length
          ? {
            t: frame.t,
            rows: marked.map((item) => ({
              marker: item.marker!,
              victim: item.victim,
              key: item.rawVictim,
              confidence: item.confidence,
              y: Math.round(item.card?.yc ?? (item.box.y1 + item.box.y2) / 2),
              card: frame.feed.sub(
                0,
                Math.max(0, item.box.y1 - 8),
                frame.feed.width,
                Math.min(item.box.y2 + 8, frame.feed.height),
              ),
            })),
          }
          : null;
        if (this.#opts.trace) {
          this.#log(
            `  feed ${
              marked.map((item) => `${item.marker}:${item.victim ?? "-"}`)
                .join(" | ") || "-"
            }`,
          );
        }
      } else if (this.#cache.feed) {
        // Unchanged row inside the refresh window: keep the tracker timeline
        // continuous without paying for another PP-OCRv5 sweep.
        this.#cache.feed.t = frame.t;
      }
    } else if (!active) {
      this.#cache.feed = null;
      this.#feedSig = -1;
      this.#lastFeedOcrT = -Infinity;
    }

    if (
      this.#opts.trace &&
      (this.#frames % TIMER_STRIDE === 0 || this.#frames % FEED_STRIDE === 0)
    ) {
      this.#log(
        `ocr t=${frame.t.toFixed(1)} timer=${this.#cache.timer.seconds} ` +
          `feed=${
            this.#cache.feed?.rows.map((row) => row.victim).join("|") ?? "-"
          }`,
      );
    }
    if (this.#suppressed) {
      const timer = this.#cache.timer;
      const fresh = timer.seconds !== null &&
        timer.confidence >= MIN_TIMER_CONFIDENCE &&
        frame.t - timer.t <= 0.6;
      if (fresh && signals.hud === true) this.#suppressed = false;
    }

    if (teamPromise) {
      this.#teamState = await teamPromise;
      this.#enemySlots = enemySlotsOf(this.#teamState.slots);
    } else if (enemyPromise) {
      this.#enemySlots = enemySlotsOf((await enemyPromise).slots);
    }
    // Ground truth for the assist gate: an enemy icon flipping alive -> dead.
    // The same transitions open the L2 activation window, so the expensive
    // detector only runs while a marker is causally possible.
    const enemyDeaths = this.#enemyGate.updateSlots(frame.t, this.#enemySlots);
    this.#stageGate.observeDeaths(frame.t, enemyDeaths);
    const observation = this.#observation(frame.t, signals, active);
    this.#opts.onObservation?.(observation);
    const result = this.#fusion.step(observation);
    this.#lastScene = result.frame.state;
    if (this.#opts.trace) {
      this.#log(
        `  fusion state=${result.frame.state} session=${this.#fusion.sessionOpen} ` +
          `active=${this.#activeNow()}`,
      );
    }
    const events = this.#mapEvents(
      [...forcedEvents, ...result.events],
      frame.t,
    );
    // Fixed-HUD tactical events: the special state machine reads the native
    // top tiles, and a wipeout is derived from the 4v4 alive counts.  Both run
    // after the roster update above so this frame uses the same alive state the
    // overlay is about to show.
    const tactical: PipelineEvent[] = [];
    if (this.#special) {
      // The X-map replaces the whole top strip, so it is not evidence.  Feed
      // the tracker the same HUD/active gate as the icon ledger.
      const paused = !active || signals.map_open === true ||
        signals.hud !== true;
      const reads: SpecialTileRead[] | null = frame.topHi.byteLength
        ? readSpecialTiles(frame.topHi)
        : null;
      for (
        const event of this.#special.observe(frame.t, reads, {
          alive: this.#teamState?.slots,
          paused,
          personalSlot: null,
        })
      ) {
        if (event.type !== "death_with_special") tactical.push(this.#mapTactical(event));
      }
    }
    const session = this.#fusion.sessions[this.#fusion.sessions.length - 1];
    for (
      const event of this.#wipeouts.update(
        frame.t,
        {
          self: this.#teamState?.aliveSelf ?? 4,
          enemy: this.#teamState?.aliveEnemy ?? 4,
        },
        this.#fusion.sessionOpen && active,
      )
    ) {
      tactical.push({
        type: "wipeout",
        t: event.t,
        battle_id: this.#battleId,
        side: event.side,
        battle_t: this.#battleTime(frame.t, session, active),
      });
    }
    events.push(...tactical);
    const markerEvents = await this.#stepAssists(frame, signals, active);
    if (markerEvents.length) events.push(...markerEvents);
    this.#lastState = this.#snapshot(result.frame.state);
    return events;
  }

  finish(): PipelineEvent[] {
    return this.#mapEvents(this.#fusion.finalize(), this.#lastT);
  }

  /**
   * OCR the rule name from the lobby/VS/result screen.
   *
   * The context crop is the only whole-screen view available to the live path;
   * at 512x288 the large pre-battle rule banner is still readable with the line
   * recognizer.  Runs at 1 Hz and only outside a battle session, so it costs
   * almost nothing on the frame loop and cannot confuse in-battle kill text.
   */
  async #readModeHint(
    frame: CameraFrame,
    prediction: { class: string },
  ): Promise<void> {
    const phaseMenu = prediction.class === "menu" ||
      prediction.class === "result_screen";
    if (this.#fusion.sessionOpen && !phaseMenu) return;
    if (frame.t - this.#lastModeOcrT < 1.0) return;
    this.#lastModeOcrT = frame.t;
    const ctx = frame.rule;
    const lines = findTextLines(ctx, { minHeight: 10, maxLines: 6 })
      .filter((line) =>
        line.y2 - line.y1 >= 12 && line.y2 - line.y1 <= 90 &&
        line.x2 - line.x1 >= 20
      )
      .sort((a, b) => a.y1 - b.y1)
      .slice(0, 4);
    if (!lines.length) return;
    const texts: string[] = [];
    for (const line of lines) {
      const reading = await this.#ocr.recognizeLine(
        ctx.sub(line.x1, line.y1, line.x2, line.y2),
        { pad: 1 },
      );
      if (reading.confidence >= 0.4 && reading.text.trim()) {
        texts.push(reading.text.trim());
      }
    }
    if (!texts.length) return;
    const hint = this.#modeHint.observe(frame.t, texts.join(" "));
    if (hint && hint !== this.#lastModeHint) {
      this.#lastModeHint = hint;
      this.#objective?.setModeHint(hint);
      this.#log(`[mode] rule hint ${hint} from "${texts.join(" ")}"`);
    }
  }

  /**
   * Zero-cost layout calibration from the context model's offset head.
   *
   * Every confident `hud` frame carries a predicted `(dx, dy)` in nominal
   * 1920x1080 pixels.  After 15 such frames the per-axis median is applied to
   * the top-HUD icon windows; no extra model and no extra inference.
   */
  #maybeCalibrate(
    signals: Signals,
    prediction: { confidence: number; offset?: LayoutOffset },
    liveTimer: boolean,
  ): void {
    if (this.#layoutDone || !this.#autoLayout) return;
    if (!this.#fusion.sessionOpen || !liveTimer) return;
    if (signals.hud !== true || prediction.confidence < 0.85) return;
    if (!prediction.offset) return;

    this.#layoutAggregator.add(prediction.offset);
    if (!this.#layoutAggregator.ready) return;

    const offset = this.#layoutAggregator.estimate();
    if (!offset) return;
    this.#layoutOffset = offset;
    this.#team?.setOffset(offset.dx, offset.dy);
    this.#layoutDone = true;
    this.#log(
      `[layout] calibrated hud offset dx=${offset.dx} dy=${offset.dy} ` +
        `(frames=${this.#layoutAggregator.count})`,
    );
  }

  #updateClock(
    t: number,
    timer: { t: number; seconds: number | null; confidence: number },
  ): void {
    if (
      !this.#fusion.sessionOpen ||
      timer.seconds === null ||
      timer.confidence < MIN_TIMER_CONFIDENCE ||
      timer.seconds <= 0 ||
      timer.seconds > 300
    ) return;
    if (this.#clockDuration === null) {
      if (timer.seconds > 180) {
        this.#clockDuration = 300;
      } else if (
        timer.seconds >= 175 &&
        timer.seconds <= 180 &&
        this.#sessionStart >= 0 &&
        t - this.#sessionStart <= 12
      ) {
        this.#clockDuration = 180;
      }
    }
    const prev = this.#clockPrevTimer;
    this.#clockPrevTimer = timer.seconds;
    if (this.#clockDuration === null) return;
    if (timer.seconds >= this.#clockDuration) return;
    const estZero = t - (this.#clockDuration - timer.seconds);
    if (
      prev !== null && timer.seconds < prev && this.#clockZeroSamples.length < 5
    ) {
      this.#clockZeroSamples.push(estZero);
      const sorted = [...this.#clockZeroSamples].sort((a, b) => a - b);
      this.#clockZeroT = sorted[Math.floor(sorted.length / 2)];
    } else if (this.#clockZeroT === null) {
      this.#clockZeroT = estZero;
    }
  }

  #battleTime(
    t: number,
    session: { start: number } | undefined,
    active: boolean,
  ): number {
    if (!session || !active) return 0;
    if (this.#clockZeroT !== null) return Math.max(0, t - this.#clockZeroT);
    if (this.#clockDuration !== null) return 0;
    return Math.max(0, t - session.start);
  }

  #observation(t: number, signals: Signals, active: boolean): Observation {
    const timer = this.#cache.timer;
    const timerValid = timer.seconds !== null &&
      timer.confidence >= MIN_TIMER_CONFIDENCE &&
      t - timer.t <= 0.6;
    const feed = this.#cache.feed;
    const feedFresh = feed !== null && t - feed.t <= 0.5;

    const sessionOpen = this.#fusion.sessionOpen;
    let map = signals.map_open;
    let hud = signals.hud;
    let menu = signals.menu;
    let finish = signals.finish_banner;
    let result = signals.result_screen;
    let timerObs = timerValid
      ? { visible: true, seconds: timer.seconds }
      : null;

    if (
      this.#suppressed || (!sessionOpen && !timerValid && signals.hud !== true)
    ) {
      // Before the first readable HUD/timer frame there is no battle.  The
      // pre-battle loading map and VS screen otherwise open phantom FSM
      // sessions.  This gate is released by HUD evidence, not by a timer.
      map = false;
      hud = false;
      menu = true;
      finish = false;
      result = false;
      timerObs = null;
    } else if (sessionOpen && signals.hud === null && timerValid) {
      // A readable battle timer proves the normal HUD is up: the X-map,
      // Finish banner, result and menu all hide it.  Fill the classifier's
      // abstention instead of feeding ``live + map=unknown`` to the FSM,
      // which otherwise decodes a false death at the battle-start transition.
      map = false;
      hud = true;
      menu = false;
      finish = false;
      result = false;
    }

    // The X-map, Finish banner, result and menu replace the battle HUD; a
    // timer cached from just before the transition is stale evidence, not a
    // live HUD read.
    if (map === true || finish === true || result === true || menu === true) {
      timerObs = null;
    }

    const feedRows = feedFresh && active && result !== true && menu !== true
      ? feed!.rows.map((row) => ({
        marker: row.marker,
        victim: row.victim,
        key: row.key,
        confidence: row.confidence,
        y: row.y,
      }))
      : [];

    return {
      t,
      map,
      hud,
      menu,
      finish_banner: finish,
      result_screen: result,
      timer: timerObs,
      death_banner: null,
      respawn: null,
      feed: feedRows.length ? feedRows[feedRows.length - 1] : null,
      feedRows,
      feedCards: this.#feedCards.map((card) => ({
        y: card.yc,
        fingerprint: card.fingerprint,
      })),
      feedObserved: this.#feedObserved,
      overlay: null,
    };
  }

  /**
   * Assist markers: full-frame YOLO at 5 Hz, gated by an enemy death.
   *
   * The model proposes round badges; the top-HUD enemy icons decide whether
   * one actually happened.  A marker is emitted only when it can spend an
   * unconsumed `alive -> dead` transition from the enemy team inside its
   * ±1.5 s window, which is what keeps the localised "Nice!" prompt, the
   * objective plate and teammate deaths out of the count.
   */
  async #stepAssists(
    frame: CameraFrame,
    signals: Signals,
    active: boolean,
  ): Promise<PipelineEvent[]> {
    const out: PipelineEvent[] = [];
    // Decide anything whose window has closed before the scene gates return,
    // so a marker that is still waiting when the map opens is not lost.
    this.#resolvePendingAssists(frame.t, out);
    // L1 always runs (HUD state machine); this only decides whether the
    // expensive L2 inference may spend this frame.
    const l2Open = this.#stageGate.beginFrame(frame.t);

    // A menu or the result screen ends the playfield for good; an open map or
    // the death cam only hides it for a moment, so those frames pause the
    // tracker instead of dropping an assist that is still being voted on.
    if (
      !active || signals.menu === true || signals.result_screen === true ||
      this.#lastScene === "finish"
    ) {
      this.#episodes.suppress();
      return out;
    }
    if (
      signals.map_open === true || this.#lastScene === "map" ||
      this.#lastScene === "dead_map"
    ) {
      this.#episodes.pause(frame.t);
      return out;
    }
    this.#episodes.resume(frame.t);
    if (!this.#assist) return out;
    if (this.#assistNonFinite) return out;
    if (!this.#enemyGate.active) {
      // The icon ledger needs a HUD frame before it reports; only complain
      // once the battle has been running for a few seconds without data.
      if (this.#noGateSince < 0) this.#noGateSince = frame.t;
      if (!this.#warnedNoGate && frame.t - this.#noGateSince > 3) {
        this.#warnedNoGate = true;
        this.#log(
          "assist detection is waiting for top-HUD enemy readings; " +
            "no assists will be counted until they appear",
        );
      }
      return out;
    }
    this.#noGateSince = -1;
    // Outside the L1 activation window L2 preprocessing and ONNX inference are
    // skipped entirely; the frame is counted as a gate skip instead.
    if (!l2Open) return out;
    if (frame.t - this.#lastMarkerT < 0.19) return out;
    this.#lastMarkerT = frame.t;
    this.#stageGate.noteEvaluated();
    let detections: YoloDetection[];
    try {
      detections = await this.#assist.detect({
        data: frame.marker,
        width: MARKER_W,
        height: MARKER_H,
      });
    } catch (error) {
      if (!(error instanceof NonFiniteModelOutputError)) throw error;
      // Never translate a broken export into a silent zero-assist frame.
      this.#assistNonFinite = true;
      if (!this.#warnedNonFinite) {
        this.#warnedNonFinite = true;
        this.#log(
          `assist model emitted non-finite values (${error.nonFinite}/` +
            `${error.total}, first index ${error.firstIndex}); ` +
            `assists are disabled until the export is fixed`,
        );
      }
      return out;
    }
    if (!detections.length) return out;
    for (
      const episode of this.#episodes.update(frame.t, detections, MARKER_H)
    ) {
      // Wait until the enemy icon has had its ±1.5 s to flip before judging.
      this.#pendingAssists.push({
        episode,
        decideAt: episode.endT + 1.5,
      });
    }
    this.#resolvePendingAssists(frame.t, out);
    return out;
  }

  /** Pair due episodes with an enemy death; emit or count as filtered. */
  #resolvePendingAssists(t: number, out: PipelineEvent[]): void {
    const keep: Array<{ episode: AssistEpisode; decideAt: number }> = [];
    for (const pending of this.#pendingAssists) {
      if (pending.decideAt > t) {
        keep.push(pending);
        continue;
      }
      const episode = pending.episode;
      // A pan can split one marker into two episodes; one assist per 1.5 s.
      if (episode.startT - this.#lastAssistT < 1.5) continue;
      const death = this.#enemyGate.consumeAssist(
        episode.startT,
        episode.endT,
      );
      if (!death) {
        this.#hudFiltered++;
        continue;
      }
      this.#assists++;
      this.#lastAssistT = episode.startT;
      out.push({
        type: "assist",
        t: episode.startT,
        session_id: this.#fusion.sessions.length
          ? this.#fusion.sessions[this.#fusion.sessions.length - 1].id
          : 0,
        battle_id: this.#battleId,
        victim: null,
        victim_id: 0,
        victim_meaning: null,
        marker: "assist",
        kills: this.#kills,
        assists: this.#assists,
      });
    }
    this.#pendingAssists = keep;
  }

  #mapEvents(events: StepEvent[], t: number): PipelineEvent[] {
    const out: PipelineEvent[] = [];
    for (const event of events) {
      const mapped = this.#mapEvent(event, t);
      if (mapped) out.push(mapped);
    }
    return out;
  }

  /** Special-HUD event to protocol event (adds the current battle id). */
  #mapTactical(event: Exclude<SpecialEvent, { type: "death_with_special" }>): PipelineEvent {
    return {
      type: event.type,
      t: event.t,
      battle_id: this.#battleId,
      side: event.side,
      slot: event.slot,
    };
  }

  #mapEvent(event: StepEvent, t: number): PipelineEvent | null {
    switch (event.type) {
      case "session_start": {
        this.#battleId++;
        this.#battleStart = event.t;
        this.#sessionStart = event.t;
        this.#kills = 0;
        this.#assists = 0;
        this.#episodes.reset();
        this.#enemyGate.reset();
        this.#stageGate.reset();
        this.#warnedNonFinite = false;
        this.#enemySlots = null;
        this.#warnedNoGate = false;
        this.#noGateSince = -1;
        this.#hudFiltered = 0;
        this.#pendingAssists = [];
        this.#lastMarkerT = -Infinity;
        this.#lastAssistT = -Infinity;
        this.#team?.reset();
        this.#teamState = null;
        this.#names.reset();
        this.#llmQueue = [];
        this.#clockDuration = null;
        this.#clockPrevTimer = null;
        this.#clockZeroSamples = [];
        this.#clockZeroT = null;
        this.#special?.reset();
        this.#wipeouts.reset();
        if (this.#autoLayout && !this.#opts.layoutOffset) {
          this.#layoutAggregator = new HudOffsetAggregator(15);
          this.#layoutDone = false;
        }
        this.#cache.feed = null;
        this.#feedSig = -1;
        this.#lastFeedOcrT = -Infinity;
        this.#objective?.reset();
        return {
          type: "session_start",
          t: event.t,
          session_id: event.session_id ?? 0,
          battle_id: this.#battleId,
        };
      }
      case "session_end":
        this.#objective?.reset();
        return {
          type: "session_end",
          t: event.t,
          session_id: event.session_id ?? 0,
          battle_id: this.#battleId,
          kills: this.#kills,
        };
      case "death_start":
      case "death_end":
        return null;
      case "kill_feed": {
        // Assists are out of scope; only a direct kill increments K.  A null
        // victim is not grounds to drop the kill: the visual card plus the
        // verb are the evidence, and the name is best-effort enrichment.
        if (event.marker !== "kill") return null;
        const victim = event.victim?.trim() || null;
        const identity = victim
          ? this.#names.observe(victim, event.confidence ?? 1, event.t)
          : null;
        const rows = (this.#cache.feed?.rows ?? []).filter((row) =>
          row.marker === "kill"
        );
        const card =
          (victim ? rows.find((row) => row.victim === victim) : undefined) ??
            rows[rows.length - 1];
        if (card && victim && identity) {
          this.#enqueueName(
            identity.id,
            card.card,
            victim,
            this.#battleId,
          );
        }
        this.#kills++;
        this.#enemyGate.consumeKill(event.t);
        // The feed is fast and the enemy icon lags: open the L2 window now so
        // the marker is not skipped while the HUD catches up.
        this.#stageGate.observeKill(event.t);
        return {
          type: "kill",
          t: event.t,
          session_id: event.session_id ?? null,
          battle_id: this.#battleId,
          victim: identity?.name ?? null,
          victim_id: identity?.id ?? -1,
          victim_meaning: identity?.meaning ?? null,
          marker: "kill",
          kills: this.#kills,
        };
      }
      default:
        return {
          type: "session_end",
          t,
          session_id: 0,
          battle_id: this.#battleId,
          kills: this.#kills,
        };
    }
  }

  /**
   * Read the row with the vision model.  The kill is already counted; this
   * only replaces the OCR spelling with the canonical name + Chinese meaning.
   * Two calls run at once so a slow gateway cannot stall the frame loop.
   */
  #enqueueName(
    id: number,
    card: Crop,
    ocrText: string,
    generation: number,
  ): void {
    const llm = this.#opts.llm;
    if (!llm) return;
    this.#llmQueue.push(async () => {
      try {
        const png = bgrToPngDataUrl(card.data, card.width, card.height, 3);
        const reading = await recognizeName(
          png,
          llm,
          ocrText,
          this.#names.knownNames(),
        );
        // A later success re-enables logging so a transient outage does not
        // silence the next, different failure for the rest of the stream.
        this.#llmFailed = false;
        if (!reading || generation !== this.#battleId) return;
        const applied = this.#names.applyLlm(id, reading.name, reading.meaning);
        if (!applied) return;
        if (reading.verb && reading.verb !== "kill") {
          this.#log(
            `llm: ${reading.name} read as ${reading.verb}, kill-feed marker was kill`,
          );
        }
        this.#opts.onName?.({
          id: applied.id,
          victim: applied.name,
          meaning: applied.meaning,
          merged: applied.merged,
        });
      } catch (error) {
        if (!this.#llmFailed) {
          this.#llmFailed = true;
          this.#log(
            `llm name failed: ${
              error instanceof Error ? error.message : error
            }`,
          );
        }
      }
    });
    this.#drainLlm();
  }

  #drainLlm(): void {
    while (this.#llmInFlight < 2 && this.#llmQueue.length) {
      const task = this.#llmQueue.shift()!;
      this.#llmInFlight++;
      task().finally(() => {
        this.#llmInFlight--;
        this.#drainLlm();
      });
    }
  }

  #activeNow(): boolean {
    const timer = this.#cache.timer;
    const timerFresh = timer.seconds !== null &&
      timer.confidence >= MIN_TIMER_CONFIDENCE &&
      this.#lastT - timer.t <= 2.5;
    const phase = this.#lastCtx?.cls;
    // The map hides the timer and its fade frames can classify as unknown.
    // While the FSM still says this is live/dead/map/finish, keep the overlay
    // visible instead of flickering off for the duration of the held map.
    const sceneBattle = this.#lastScene === "live" ||
      this.#lastScene === "dead" ||
      this.#lastScene === "map" ||
      this.#lastScene === "dead_map" ||
      this.#lastScene === "finish";
    const battlePhase = timerFresh ||
      sceneBattle ||
      phase === "map_open" ||
      phase === "finish_banner";
    return this.#fusion.sessionOpen &&
      battlePhase &&
      phase !== "menu" &&
      phase !== "result_screen";
  }

  #snapshot(scene?: string): PipelineState {
    const session = this.#fusion.sessions[this.#fusion.sessions.length - 1];
    const active = this.#activeNow();
    return {
      type: "state",
      live: true,
      t: this.#lastT,
      battle_id: this.#battleId,
      kills: this.#kills,
      assists: this.#assists,
      kills_total: this.#kills + this.#assists,
      assists_filtered: this.#hudFiltered,
      ...(this.#assist ? { assist_l2: this.#stageGate.stats() } : {}),
      alive_self: this.#teamState?.aliveSelf ?? 4,
      alive_enemy: this.#teamState?.aliveEnemy ?? 4,
      team_kills: this.#teamState?.teamKills ?? 0,
      team_deaths: this.#teamState?.teamDeaths ?? 0,
      battle_t: this.#battleTime(this.#lastT, session, active),
      fps: this.#opts.fps ?? 10,
      effective_fps:
        Math.round(this.#frameRate.current(performance.now()) * 10) /
        10,
      frames: this.#frames,
      ...(this.#opts.file ? {} : {
        capture_dropped_frames: this.#captureDrops.total,
        capture_drops_recent: this.#captureDrops.recent(),
      }),
      source: this.#opts.file ?? this.#opts.device ?? "camera",
      active,
      scene,
      kills_matched: this.#kills,
      kills_unmatched: 0,
      slots: this.#teamState?.slots,
      context: this.#lastCtx?.cls,
      confidence: this.#lastCtx?.confidence,
      signals: this.#lastCtx?.signals,
      timer: this.#cache.timer.seconds,
      hmm: this.#lastScene,
      lag_ms: this.#lagMs(),
      process_ms: Math.round(this.#processMs.value),
      ...(this.#special
        ? {
          special_ready_self: this.#special.state().self,
          special_ready_enemy: this.#special.state().enemy,
          special_ready_self_count: this.#special.state().selfCount,
          special_ready_enemy_count: this.#special.state().enemyCount,
        }
        : {}),
      ...(this.#layoutOffset ? { layout_offset: this.#layoutOffset } : {}),
      objective: active ? this.#objective?.state ?? null : null,
      ...(!this.#opts.file || this.#droppedBase + this.#droppedInRun > 0
        ? { dropped_frames: this.#droppedBase + this.#droppedInRun }
        : {}),
      ...(this.#queueDepth !== undefined
        ? {
          queue_depth: this.#queueDepth,
          queue_ms: Math.round(
            this.#queueDepth * 1000 / (this.#opts.fps ?? 10),
          ),
        }
        : {}),
    };
  }

  #lagMs(): number {
    // Live: compare the last captured frame against the wall clock now, so
    // mailbox drops and slow inference both show up as real picture age.
    if (this.#lastCapturedAtMs !== undefined) {
      return Math.max(
        0,
        Math.round(performance.now() - this.#lastCapturedAtMs),
      );
    }
    // File replay is not a live picture, so there is no wall-clock lag.
    if (this.#opts.file && this.#opts.realtime === false) return 0;
    if (!this.#startWall) return 0;
    return Math.max(
      0,
      Math.round(
        performance.now() - this.#startWall -
          (this.#lastT - this.#startT) * 1000,
      ),
    );
  }

  async *run(): AsyncGenerator<
    { state: PipelineState; events: PipelineEvent[] }
  > {
    // Re-entrant after a live camera restart: preserve the monotonic live
    // clock origin across reconnects so `frame.t` never jumps back to 0 (which
    // would freeze OCR caches, FeedTracker and RosterLedger time deltas).
    this.#startWall = 0;
    this.#startT = 0;
    this.#frameRate.reset();
    this.#droppedBase += this.#droppedInRun;
    this.#droppedInRun = 0;
    if (!this.#opts.file && this.#liveClockOriginMs === null) {
      this.#liveClockOriginMs = performance.now();
    }
    const frames = this.#opts.markerInput === "packed"
      ? readPackedFrames(Deno.stdin, this.#opts.start, this.#opts.fps)
      : readCameraFrames({
        ...this.#opts,
        includeTeam: Boolean(this.#opts.teamModels),
        includeHi: this.#opts.specialHud !== false,
        layoutOffset: this.#opts.layoutOffset,
        clockOriginMs: this.#liveClockOriginMs ?? undefined,
        captureDrops: this.#captureDrops,
      });
    for await (const frame of frames) {
      if (!this.#startWall) {
        this.#startWall = performance.now();
        this.#startT = frame.t;
      }
      const started = performance.now();
      this.#opts.onFeedFrame?.(frame.feed, frame.t);
      const events = await this.process(frame);
      const finished = performance.now();
      // The first frames pay for model warm-up; averaging them in would show a
      // lag warning for the first seconds of every session.
      if (this.#frames > 3) this.#processMs.push(finished - started);
      this.#frameRate.tick(finished);
      this.#lastFrameDoneAt = finished;
      yield { state: this.state, events };
    }
    const events = this.finish();
    if (events.length) yield { state: this.state, events };
  }
}
