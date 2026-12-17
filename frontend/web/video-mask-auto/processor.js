import { validTrial, CANDIDATE_VERSION } from './assets.js';
import { MaskWorkerClient } from './worker_client.js';
import { LocalBackgroundBlur } from '../video-mask-local/background-blur.js';

export const version = CANDIDATE_VERSION;
export function supportsBackgroundProcessors() {
  return !!globalThis.navigator?.gpu && typeof Worker !== 'undefined' &&
    typeof OffscreenCanvas !== 'undefined' && typeof createImageBitmap === 'function' &&
    !!globalThis.HTMLCanvasElement?.prototype.captureStream;
}

let prepared = null;
const active = new Set();

const MASK_LOG_LIMIT = 3000, MASK_EVENT_LIMIT = 300;
const maskLog = { frames: [], events: [], dropped: 0 };
const r1 = v => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);
function logEvent(kind, detail) {
  try {
    if (maskLog.events.length >= MASK_EVENT_LIMIT) maskLog.events.shift();
    maskLog.events.push({ at: r1(performance.now()), kind, ...(detail && typeof detail === 'object' ? detail : {}) });
  } catch (_) { /* Diagnostics must not interrupt video. */ }
}
function logFrame(record) {
  try {
    if (maskLog.frames.length >= MASK_LOG_LIMIT) { maskLog.frames.shift(); maskLog.dropped++; }
    maskLog.frames.push(record);
  } catch (_) { /* Diagnostics must not interrupt video. */ }
}
function maskLogSnapshot() {
  return { version: CANDIDATE_VERSION, exportedAtMs: r1(performance.now()), limit: MASK_LOG_LIMIT,
    dropped: maskLog.dropped, frames: maskLog.frames.slice(), events: maskLog.events.slice() };
}
export const maskLogApi = Object.freeze({
  size: () => maskLog.frames.length,
  clear: () => { maskLog.frames.length = 0; maskLog.events.length = 0; maskLog.dropped = 0; },
  dump: () => JSON.stringify(maskLogSnapshot()),
  download: () => {
    const text = JSON.stringify(maskLogSnapshot());
    const name = 'aveli-mask-log-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json';
    const anchor = document.createElement('a');
    anchor.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
    anchor.download = name; document.body.appendChild(anchor); anchor.click();
    setTimeout(() => { try { URL.revokeObjectURL(anchor.href); anchor.remove(); } catch (_) {} }, 1000);
    return name;
  },
});
try { globalThis.__aveliMaskLog = maskLogApi; } catch (_) { /* Diagnostics must not interrupt video. */ }

function sameGrant(a, b) {
  return a?.candidateVersion === b?.candidateVersion && a?.classroomId === b?.classroomId &&
    a?.expiresAtMs === b?.expiresAtMs;
}

export function cancelPreparation() {
  if (!prepared) return;
  clearTimeout(prepared.timer);
  prepared.client.close();
  prepared = null;
}

export function revoke() {
  cancelPreparation();
  for (const processor of active) processor.fail('segmentation');
}

export async function prepare(grant) {
  if (!validTrial(grant)) throw new Error('automatic_mask_authority_expired');
  if (!supportsBackgroundProcessors()) throw new Error('automatic_mask_unsupported');
  cancelPreparation();
  const entry = { grant: { ...grant }, client: new MaskWorkerClient() };
  prepared = entry;
  entry.timer = setTimeout(cancelPreparation, Math.max(1, grant.expiresAtMs - Date.now()));
  try {
    await entry.client.request('initialize');
    if (prepared !== entry || !validTrial(grant)) throw new Error('automatic_mask_cancelled');
    entry.ready = true;
  } catch (error) {
    if (prepared === entry) cancelPreparation();
    throw error;
  }
}

export function BackgroundProcessor(options) { return new AutomaticMaskProcessor(options); }

class AutomaticMaskProcessor {
  constructor(options) {
    this.options = options;
    this.generation = 0;
    this.configurationRequest = 0;
    this.ownedImages = new Set();
    this.sequence = 0;
    this.destroyed = false;
    this.failed = false;
    this.busy = false;
    this.captureEpoch = 0; this.captureId = 0; this.pendingCapture = null;
    this.captureCounters = { captured: 0, dispatched: 0, replacedPending: 0,
      discardedStale: 0, discardedIdentity: 0, discardedSourceRace: 0,
      skippedPreparing: 0, skippedDuplicate: 0, cancelledPending: 0, readyDispatch: 0, timerDispatch: 0 };
    this.lastSourceTimeMs = -Infinity; this.lastPresentedFrame = -1; this.lastDecodedFrame = -1; this.activeSlot = null;
    active.add(this);
    this.transformer = {
      cancelImageLoad: () => this.cancelImage?.(),
      cancelObservationWaits: () => this.client?.close(),
    };
  }

  requireAuthority() {
    if (this.destroyed || this.failed || !validTrial(this.options.automaticMaskTrial)) {
      throw new Error('automatic_mask_authority_expired');
    }
  }

  async init({ track, element }) {
    this.requireAuthority();
    if (!prepared?.ready || !sameGrant(prepared.grant, this.options.automaticMaskTrial)) {
      throw new Error('automatic_mask_preparation_required');
    }
    try {
      this.client = prepared.client;
      clearTimeout(prepared.timer);
      prepared = null;
      logEvent('init', { mode: this.options.mode, expiresInMs: this.options.automaticMaskTrial.expiresAtMs - Date.now() });
      this.source = element;
      if (typeof element.requestVideoFrameCallback !== 'function' || typeof element.cancelVideoFrameCallback !== 'function') throw new Error('automatic_mask_source_identity_unsupported');
      this.rawTrack = track;
      this.onEnded = () => this.fail('source');
      track.addEventListener('ended', this.onEnded);
      this.canvas = document.createElement('canvas');
      this.canvas.width = 1280; this.canvas.height = 720;
      this.context = this.canvas.getContext('2d');
      this.slots = Array.from({ length: 2 }, () => {
        const snapshot = this.canvas.cloneNode();
        const capture = snapshot.getContext('2d', { willReadFrequently: true });
        if (!capture) throw new Error('automatic_mask_canvas_unsupported');
        return { snapshot, capture, busy: false };
      });
      if (!this.context) throw new Error('automatic_mask_canvas_unsupported');
      this.stream = this.canvas.captureStream(0);
      this.processedTrack = this.stream.getVideoTracks()[0];
      if (!this.processedTrack?.requestFrame) throw new Error('automatic_mask_output_unsupported');
      this.expiryTimer = setTimeout(() => this.fail('segmentation'),
        Math.max(1, this.options.automaticMaskTrial.expiresAtMs - Date.now()));
      await this.configure(this.options);
      await this.submit();
    } catch (error) {
      this.fail();
      await this.destroy();
      throw error;
    }
  }

  releaseImage(image) {
    if (!image || !this.ownedImages.delete(image)) return;
    image.onload = image.onerror = null;
    image.src = '';
  }

  releasePendingImages() {
    for (const image of this.ownedImages) if (image !== this.image) this.releaseImage(image);
  }

  releaseAllImages() {
    this.image = null;
    for (const image of this.ownedImages) this.releaseImage(image);
  }

  async configure(options) {
    this.requireAuthority();
    if (!sameGrant(options.automaticMaskTrial, this.options.automaticMaskTrial)) {
      throw new Error('automatic_mask_requires_new_processor');
    }
    const request = ++this.configurationRequest;
    this.cancelImage?.();
    this.releasePendingImages();
    let image = null, operation = null;
    try {
      if (options.mode === 'virtual-background') {
        image = new Image(); this.ownedImages.add(image); image.crossOrigin = 'anonymous';
        await new Promise((resolve, reject) => {
          let settled = false;
          const timer = setTimeout(() => done(new Error('automatic_mask_image_timeout')), 8000);
          const cancel = () => done(new Error('automatic_mask_cancelled'));
          const done = error => {
            if (settled) return;
            settled = true; clearTimeout(timer); image.onload = image.onerror = null;
            if (this.cancelImage === cancel) this.cancelImage = null;
            if (error) { this.releaseImage(image); reject(error); } else resolve();
          };
          this.cancelImage = cancel;
          image.onload = () => done();
          image.onerror = () => done(new Error('automatic_mask_image_failed'));
          image.src = options.imagePath;
        });
      }
      this.requireAuthority();
      if (request !== this.configurationRequest) throw new Error('automatic_mask_cancelled');
      operation = this.commitConfiguration(options, image, request, this.configurationCommit);
      this.configurationCommit = operation;
      await operation;
    } finally {
      if (image !== this.image) this.releaseImage(image);
      if (operation && this.configurationCommit === operation) this.configurationCommit = null;
    }
  }

  async commitConfiguration(options, image, request, previous) {
    await previous?.catch(() => {});
    this.requireAuthority();
    if (request !== this.configurationRequest) throw new Error('automatic_mask_cancelled');
    const generation = ++this.generation;
    this.configuring = true;
    const cancelledCapture = this.cancelPendingCapture();
    this.cancelScheduled();
    try {
      if (this.active) await this.active;
      await cancelledCapture;
      this.requireAuthority();
      if (request !== this.configurationRequest) throw new Error('automatic_mask_cancelled');
      await this.client.request('reset', { generation });
      this.requireAuthority();
      if (generation !== this.generation || request !== this.configurationRequest) throw new Error('automatic_mask_cancelled');
      const replacedImage = this.image;
      this.options = options;
      this.image = image;
      logEvent('configure', { generation, mode: options.mode, blurRadius: options.blurRadius ?? null });
      this.releaseImage(replacedImage);
    } catch (error) {
      if (!this.destroyed && request === this.configurationRequest) this.fail();
      throw error;
    } finally {
      if (generation === this.generation) {
        this.configuring = false;
        if (this.sequence > 0) this.schedule();
      }
    }
  }

  async switchTo(options) {
    await this.configure({ ...options, automaticMaskTrial: this.options.automaticMaskTrial });
    await this.submit();
  }

  observe(kind, stage) {
    try {
      this.options.onProcessingObservation?.({ kind, stage,
        reasonCode: kind === 'error' ? 'segmentation_failed' : null,
        configurationGeneration: this.options.observationGeneration,
        mode: this.options.mode, occurredAtMs: performance.now(),
        frameSequence: this.sequence, maskSequence: this.sequence,
        ...(kind === 'frame' ? this.lastFrameTiming : {}) });
    } catch (_) { /* An observer may never prevent media cleanup. */ }
  }

  fail(stage = 'segmentation') {
    if (this.failed || this.destroyed) return;
    this.failed = true;
    logEvent('fail', { stage, generation: this.generation, sequence: this.sequence });
    this.cancelPendingCapture().catch(() => {});
    this.cancelScheduled();
    clearTimeout(this.expiryTimer);
    this.cancelImage?.();
    this.releaseAllImages();
    this.client?.close();
    this.compositor?.destroy();
    this.compositor = null;
    this.observe('error', stage);
    this.processedTrack?.stop();
  }

  cancelScheduled() {
    clearTimeout(this.timer); this.timer = null;
    this.scheduleEpoch = (this.scheduleEpoch || 0) + 1;
  }

  readyForDispatch(entry, now) {
    return entry && entry.ready && !entry.released && !entry.cancelled &&
      !entry.consuming && !entry.error && entry.bitmap && entry.preparedBitmap &&
      entry.generation === this.generation && entry.epoch === this.captureEpoch &&
      Number.isFinite(entry.capturedAtMs) && now >= entry.capturedAtMs && now - entry.capturedAtMs <= 50 &&
      Number.isFinite(entry.sourceTimeMs) && entry.sourceTimeMs > this.lastSourceTimeMs &&
      Number.isSafeInteger(entry.presentedFrame) && entry.presentedFrame > this.lastPresentedFrame &&
      Number.isSafeInteger(entry.sourceDecodedFrames) && entry.sourceDecodedFrames > this.lastDecodedFrame;
  }

  schedule() {
    this.cancelScheduled();
    if (this.busy || this.destroyed || this.failed || this.configuring) return;
    const epoch = this.scheduleEpoch, generation = this.generation;
    const valid = () => epoch === this.scheduleEpoch && generation === this.generation &&
      !this.busy && !this.destroyed && !this.failed && !this.configuring;
    const delay = () => Math.max(0, 1000 / (this.options.maxFps || 24) - (performance.now() - this.dispatchedAt));
    const run = (ready = false) => { if (valid()) { this.captureCounters[ready ? 'readyDispatch' : 'timerDispatch']++; this.submit().catch(() => {}); } };
    const entry = this.pendingCapture;
    if (delay() === 0 && this.readyForDispatch(entry, performance.now())) {
      Promise.resolve().then(() => {
        if (!valid()) return;
        if (this.pendingCapture === entry && delay() === 0 && this.readyForDispatch(entry, performance.now())) run(true);
        else this.timer = setTimeout(run, delay());
      });
    } else this.timer = setTimeout(run, delay());
  }

  submit() {
    if (this.busy || this.destroyed || this.failed || this.configuring) return Promise.resolve();
    this.busy = true;
    this.active = this.process().finally(() => { this.busy = false; this.active = null; this.schedule(); });
    return this.active;
  }

  releaseCapture(entry) {
    if (!entry || entry.released) return;
    entry.released = true;
    entry.bitmap?.close(); entry.preparedBitmap?.close();
    entry.bitmap = entry.preparedBitmap = null;
    if (entry.slot) entry.slot.busy = false;
  }

  cancelPendingCapture() {
    this.captureEpoch++; this.stopPrefetch();
    const entry = this.pendingCapture; this.pendingCapture = null;
    if (!entry) return Promise.resolve();
    entry.cancelled = true; this.captureCounters.cancelledPending++;
    if (entry.callbackId != null) {
      this.source?.cancelVideoFrameCallback(entry.callbackId); entry.callbackId = null;
      clearTimeout(entry.frameTimer); entry.resolveWaiting?.(null);
    }
    if (entry.ready) this.releaseCapture(entry);
    return entry.promise.then(() => this.releaseCapture(entry));
  }

  startCapture(generation, frameMetadata = null) {
    if (this.pendingCapture) return this.pendingCapture;
    if (this.destroyed || this.failed || this.configuring || generation !== this.generation) return null;
    const entry = { generation, epoch: this.captureEpoch, ready: false, released: false,
      callbackId: null, slot: null, capturedAtMs: null, sourceWaitStartedAtMs: performance.now() };
    this.pendingCapture = entry;
    entry.promise = new Promise(resolve => {
      entry.resolveWaiting = resolve;
      const cancelled = () => entry.cancelled || entry.epoch !== this.captureEpoch ||
        generation !== this.generation || this.destroyed || this.failed;
      const stop = error => {
        if (entry.callbackId != null) this.source?.cancelVideoFrameCallback(entry.callbackId);
        entry.callbackId = null; clearTimeout(entry.frameTimer);
        if (error) entry.error = error;
        this.releaseCapture(entry); resolve(null);
      };
      const retry = () => {
        if (frameMetadata) {
          stop(); if (this.pendingCapture === entry) this.pendingCapture = null;
        } else entry.callbackId = this.source.requestVideoFrameCallback(receive);
      };
      const receive = (_now, metadata) => {
        entry.callbackAtMs = performance.now();
        entry.callbackId = null;
        if (cancelled()) { stop(); return; }
        try {
          const sourceTimeMs = metadata.mediaTime * 1000;
          const presentedFrame = metadata.presentedFrames;
          const decodedFrame = this.source.getVideoPlaybackQuality?.().totalVideoFrames;
          if (!Number.isFinite(sourceTimeMs) || sourceTimeMs < 0 ||
              !Number.isSafeInteger(presentedFrame) || presentedFrame < 1 ||
              !Number.isSafeInteger(decodedFrame) || decodedFrame < 1) {
            throw new Error('automatic_mask_source_identity');
          }
          if (sourceTimeMs <= this.lastSourceTimeMs || presentedFrame <= this.lastPresentedFrame || decodedFrame <= this.lastDecodedFrame) {
            this.captureCounters.skippedDuplicate++; retry(); return;
          }
          const slot = this.slots.find(value => !value.busy);
          if (!slot) throw new Error('automatic_mask_snapshot_slots');
          entry.slot = slot; slot.busy = true;
          entry.captureId = ++this.captureId; this.captureCounters.captured++; entry.sourceTimeMs = sourceTimeMs;
          entry.presentedFrame = presentedFrame; entry.sourceDecodedFrames = decodedFrame;
          entry.capturedAtMs = performance.now();
          slot.capture.drawImage(this.source, 0, 0, 1280, 720);
          entry.snapshotCompletedAtMs = performance.now();
          if (this.source.getVideoPlaybackQuality().totalVideoFrames !== decodedFrame) {
            slot.busy = false; entry.slot = null; entry.capturedAtMs = null;
            this.captureCounters.discardedSourceRace++; retry(); return;
          }
          clearTimeout(entry.frameTimer);
          void (async () => {
            try {
              entry.rawBitmapStartedAtMs = performance.now();
              entry.bitmap = await createImageBitmap(slot.snapshot);
              entry.rawBitmapReadyAtMs = performance.now();
              if (cancelled()) { stop(); return; }
              entry.resizeStartedAtMs = performance.now();
              entry.preparedBitmap = await createImageBitmap(entry.bitmap, {
                resizeWidth: 1024, resizeHeight: 1024, resizeQuality: 'high',
              });
              entry.resizeReadyAtMs = performance.now();
              if (cancelled()) { stop(); return; }
              entry.ready = true; resolve(entry);
            } catch (error) { stop(error); }
          })();
        } catch (error) { stop(error); }
      };
      entry.frameTimer = setTimeout(() => stop(new Error('automatic_mask_source_frame_timeout')), 2000);
      if (frameMetadata) receive(performance.now(), frameMetadata);
      else entry.callbackId = this.source.requestVideoFrameCallback(receive);
    });
    return entry;
  }

  async takeCapture(generation) {
    for (let attempt = 0; attempt < 2; attempt++) {
      const entry = this.pendingCapture || this.startCapture(generation);
      if (!entry) return null;
      entry.consuming = true; entry.takeStartedAtMs = performance.now();
      const ready = await entry.promise;
      if (this.pendingCapture === entry) this.pendingCapture = null;
      if (entry.error && !entry.cancelled && generation === this.generation && !this.destroyed && !this.failed) throw entry.error;
      if (!ready || generation !== this.generation || this.destroyed || this.failed) { this.releaseCapture(entry); return null; }
      if (performance.now() - entry.capturedAtMs > 50) {
        this.captureCounters.discardedStale++; this.releaseCapture(entry); continue;
      }
      if (entry.sourceTimeMs <= this.lastSourceTimeMs || entry.presentedFrame <= this.lastPresentedFrame || entry.sourceDecodedFrames <= this.lastDecodedFrame) {
        this.captureCounters.discardedIdentity++; this.releaseCapture(entry); continue;
      }
      entry.readyConsumedAtMs = performance.now(); return entry;
    }
    return null;
  }

  stopPrefetch() {
    if (this.prefetchCallbackId != null) this.source?.cancelVideoFrameCallback(this.prefetchCallbackId);
    this.prefetchCallbackId = null;
  }

  prefetch(generation) {
    this.stopPrefetch();
    const current = () => this.activeSlot && !this.destroyed && !this.failed &&
      !this.configuring && generation === this.generation;
    const receive = (_now, metadata) => {
      const callbackRequestedAtMs = this.prefetchRequestedAtMs;
      this.prefetchCallbackId = null;
      if (!current()) return;
      try {
        const pending = this.pendingCapture;
        if (pending?.error) throw pending.error;
        if (pending && (!pending.ready || pending.consuming)) {
          this.captureCounters.skippedPreparing++;
        } else {
          const sourceTimeMs = metadata.mediaTime * 1000;
          const presentedFrame = metadata.presentedFrames;
          const decodedFrame = this.source.getVideoPlaybackQuality?.().totalVideoFrames;
          if (!Number.isFinite(sourceTimeMs) || sourceTimeMs < 0 ||
              !Number.isSafeInteger(presentedFrame) || presentedFrame < 1 ||
              !Number.isSafeInteger(decodedFrame) || decodedFrame < 1) {
            throw new Error('automatic_mask_source_identity');
          }
          if (sourceTimeMs <= (pending?.sourceTimeMs ?? this.lastSourceTimeMs) ||
              presentedFrame <= (pending?.presentedFrame ?? this.lastPresentedFrame) ||
              decodedFrame <= (pending?.sourceDecodedFrames ?? this.lastDecodedFrame)) {
            this.captureCounters.skippedDuplicate++;
          } else {
            if (pending) {
              this.pendingCapture = null;
              this.captureCounters.replacedPending++;
              this.releaseCapture(pending);
            }
            const captured = this.startCapture(generation, metadata);
            if (captured) captured.sourceWaitStartedAtMs = callbackRequestedAtMs;
          }
        }
        if (current()) { this.prefetchRequestedAtMs = performance.now(); this.prefetchCallbackId = this.source.requestVideoFrameCallback(receive); }
      } catch (_) { this.fail(); }
    };
    if (current()) { this.prefetchRequestedAtMs = performance.now(); this.prefetchCallbackId = this.source.requestVideoFrameCallback(receive); }
  }

  async process() {
    const generation = this.generation;
    let entry, returnedForeground = null;
    try {
      this.requireAuthority();
      entry = await this.takeCapture(generation);
      if (!entry) return;
      this.requireAuthority();
      if (generation !== this.generation) return;
      this.activeSlot = entry;
      this.capturedAt = entry.capturedAtMs;
      const previousSourceTimeMs = this.lastSourceTimeMs;
      this.lastSourceTimeMs = entry.sourceTimeMs;
      this.lastPresentedFrame = entry.presentedFrame; this.lastDecodedFrame = entry.sourceDecodedFrames;
      const frameSequence = this.sequence + 1;
      this.dispatchedAt = performance.now(); this.captureCounters.dispatched++;
      const body = { bitmap: entry.bitmap, preparedBitmap: entry.preparedBitmap,
        generation, frameSequence, sourceTimeMs: entry.sourceTimeMs, captureId: entry.captureId,
        captureCounters: { ...this.captureCounters }, snapshotCapturedAtMs: entry.capturedAtMs, sourceDecodedFrames: entry.sourceDecodedFrames, sourcePresentedFrame: entry.presentedFrame,
        preparedIdentity: { generation, sourceTimeMs: entry.sourceTimeMs, captureId: entry.captureId } };
      const request = this.client.request('frame', body, [entry.bitmap, entry.preparedBitmap]);
      entry.bitmap = entry.preparedBitmap = null;
      this.prefetch(generation);
      const result = await request;
      returnedForeground = result.foreground;
      const continuationAtMs = performance.now();
      this.requireAuthority();
      if (generation !== this.generation) return;
      if (result.generation !== generation || result.frameSequence !== frameSequence ||
          result.captureId !== entry.captureId || result.sourceTimeMs !== entry.sourceTimeMs ||
          !(returnedForeground instanceof ImageBitmap) || returnedForeground.width !== 1280 || returnedForeground.height !== 720) {
        throw new Error('automatic_mask_frame_mismatch');
      }
      const snapshot = entry.slot.snapshot;
      const compositeStartedAtMs = performance.now();
      const cutout = returnedForeground;
      const cutoutReadyAtMs = performance.now();
      if (this.options.mode === 'virtual-background') {
        const scale = Math.max(1280 / this.image.width, 720 / this.image.height);
        const width = this.image.width * scale, height = this.image.height * scale;
        this.context.drawImage(this.image, (1280 - width) / 2, (720 - height) / 2, width, height);
      } else if (this.options.mode === 'background-blur') {
        this.blur ??= new LocalBackgroundBlur(1280, 720);
        this.blur.draw(this.context, snapshot, cutout, this.options.blurRadius);
      } else { this.context.drawImage(snapshot, 0, 0); }
      if (this.options.mode !== 'disabled') this.context.drawImage(cutout, 0, 0);
      const compositeFinishedAtMs = performance.now();
      this.sequence = frameSequence;
      this.lastFrameTiming = { captureId: entry.captureId, sourceTimeMs: entry.sourceTimeMs,
        snapshotCapturedAtMs: entry.capturedAtMs, dispatchedAtMs: this.dispatchedAt,
        pendingAgeMs: this.dispatchedAt - entry.capturedAtMs, sourcePresentedFrame: entry.presentedFrame, sourceDecodedFrames: entry.sourceDecodedFrames };
      const requestFrameStartedAtMs = performance.now();
      this.processedTrack.requestFrame();
      const requestFrameCompletedAtMs = performance.now();
      this.observe('frame', 'output');
      logFrame({ seq: frameSequence, cap: entry.captureId, gen: generation, t: entry.sourceTimeMs,
        dt: Number.isFinite(previousSourceTimeMs) ? entry.sourceTimeMs - previousSourceTimeMs : null,
        wall: r1(continuationAtMs), inf: r1(result.inferenceMs), age: r1(this.dispatchedAt - entry.capturedAtMs),
        composite: r1(compositeFinishedAtMs - compositeStartedAtMs), mode: this.options.mode,
        ...(result.log && typeof result.log === 'object' ? result.log : { log: null }) });
      try { globalThis.__aveliMaskPhase?.({ generation, frameSequence, captureId: entry.captureId,
        sourceTimeMs: entry.sourceTimeMs, sourcePresentedFrame: entry.presentedFrame,
        sourceDecodedFrames: entry.sourceDecodedFrames, sourceWaitStartedAtMs: entry.sourceWaitStartedAtMs,
        callbackAtMs: entry.callbackAtMs, snapshotCapturedAtMs: entry.capturedAtMs,
        snapshotCompletedAtMs: entry.snapshotCompletedAtMs, rawBitmapStartedAtMs: entry.rawBitmapStartedAtMs,
        rawBitmapReadyAtMs: entry.rawBitmapReadyAtMs, resizeStartedAtMs: entry.resizeStartedAtMs,
        resizeReadyAtMs: entry.resizeReadyAtMs, takeStartedAtMs: entry.takeStartedAtMs,
        readyConsumedAtMs: entry.readyConsumedAtMs, dispatchedAtMs: this.dispatchedAt,
        workerClientReceivedAtMs: result.clientReceivedAtMs, continuationAtMs,
        compositeStartedAtMs, cutoutReadyAtMs, compositeFinishedAtMs,
        requestFrameStartedAtMs, requestFrameCompletedAtMs, inferenceMs: result.inferenceMs,
        counters: { ...this.captureCounters } }); } catch (_) { /* An observer failure must not interrupt video. */ }
    } catch (error) {
      logEvent('frame_error', { message: String(error?.message ?? error) });
      if (!this.destroyed) { this.fail(); throw error; }
    } finally {
      returnedForeground?.close();
      this.stopPrefetch();
      this.releaseCapture(entry);
      if (this.activeSlot === entry) this.activeSlot = null;
    }
  }

  async destroy() {
    if (this.destroyed) return;
    logEvent('destroy', { generation: this.generation, sequence: this.sequence });
    this.destroyed = true; this.generation++;
    active.delete(this);
    const cancelledCapture = this.cancelPendingCapture();
    this.cancelScheduled(); clearTimeout(this.expiryTimer);
    this.cancelImage?.(); this.releaseAllImages(); this.client?.close();
    this.rawTrack?.removeEventListener('ended', this.onEnded);
    await this.active?.catch(() => {});
    await cancelledCapture;
    this.stream?.getTracks().forEach(track => track.stop());
    this.blur?.destroy();
    this.compositor?.destroy(); this.compositor = null;
    for (const canvas of [this.canvas, ...(this.slots || []).map(slot => slot.snapshot)]) {
      if (canvas) canvas.width = canvas.height = 1;
    }
    this.source = this.image = this.rawTrack = null;
  }
}
