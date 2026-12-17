export const PERSON_MODULE_URL = '/vendor/livekit_track_processors_0.8.2.aveli.95140398.js';
export const PERSON_ASSETS = Object.freeze({
  tasksVisionFileSet: '/vendor/mediapipe/tasks-vision-0.10.14/wasm',
  modelAssetPath: '/vendor/mediapipe/selfie_segmenter/selfie_segmenter_float16_191ac9529ae5.tflite',
});

function effectOptions(options) {
  if (options.mode === 'background-blur' && Number.isFinite(options.blurRadius) && options.blurRadius > 0) {
    return { blurRadius: options.blurRadius, imagePath: undefined, backgroundDisabled: false };
  }
  if (options.mode === 'virtual-background' && typeof options.imagePath === 'string' && options.imagePath) {
    return { blurRadius: undefined, imagePath: options.imagePath, backgroundDisabled: false };
  }
  throw new Error('automatic_person_invalid_effect');
}

async function prepareBackground(path, signal) {
  const response = await fetch(path, { signal, credentials: 'same-origin' });
  if (!response.ok || (response.headers.get('content-type') || '').toLowerCase().startsWith('text/html')) {
    throw new Error('automatic_person_image_failed');
  }
  const blob = await response.blob();
  const bitmap = await createImageBitmap(blob);
  bitmap.close();
  if (signal.aborted) throw new Error('automatic_person_cancelled');
  const pathToRelease = URL.createObjectURL(blob);
  return { path: pathToRelease, release: () => URL.revokeObjectURL(pathToRelease) };
}

export class PersonCompositor {
  constructor({ loadTransformer = async () => (await import(PERSON_MODULE_URL)).BackgroundTransformer,
    createCanvas = () => new OffscreenCanvas(1280, 720),
    createInput = () => document.createElement('video'), prepareImage = prepareBackground,
    clock = () => performance.now() } = {}) {
    this.loadTransformer = loadTransformer;
    this.createCanvas = createCanvas;
    this.createInput = createInput;
    this.prepareImage = prepareImage;
    this.clock = clock;
    this.closed = false;
    this.ready = false;
    this.epoch = 0;
    this.generation = null;
    this.lastSequence = 0;
    this.configurationRequest = 0;
  }

  initialize() {
    if (this.closed) return Promise.reject(new Error('automatic_person_closed'));
    this.initializing ??= this.initializeOnce();
    return this.initializing;
  }

  async initializeOnce() {
    try {
      const Transformer = await this.loadTransformer();
      if (this.closed) throw new Error('automatic_person_closed');
      this.canvas = this.createCanvas();
      this.input = this.createInput(); // Unattached element; never getUserMedia.
      this.transformer = new Transformer({ assetPaths: { ...PERSON_ASSETS }, blurRadius: 10,
        onFrameProcessed: stats => { this.stats = { ...stats }; } });
      await this.transformer.init({ outputCanvas: this.canvas, inputElement: this.input });
      if (this.closed) throw new Error('automatic_person_closed');
    } catch (error) {
      await this.releaseTransformer();
      throw error;
    }
  }

  async configure(options, generation) {
    const next = effectOptions(options);
    if (!Number.isSafeInteger(generation) || generation < 1 || this.closed) {
      throw new Error('automatic_person_invalid_generation');
    }
    const request = ++this.configurationRequest;
    this.preparingImage?.abort();
    this.transformer?.cancelImageLoad?.();
    const controller = new AbortController();
    this.preparingImage = controller;
    const timeout = setTimeout(() => controller.abort(), 8000);
    let image;
    try {
      await this.initialize();
      if (next.imagePath) image = await this.prepareImage(next.imagePath, controller.signal);
      clearTimeout(timeout);
      if (this.closed || controller.signal.aborted || request !== this.configurationRequest) {
        throw new Error('automatic_person_cancelled');
      }
      await this.committing?.catch(() => {});
      if (this.closed || request !== this.configurationRequest) throw new Error('automatic_person_cancelled');
      const operation = this.commitConfiguration({ ...next, imagePath: image?.path }, options.mode, generation, request);
      this.committing = operation;
      try { await operation; }
      finally { if (this.committing === operation) this.committing = null; }
    } finally {
      clearTimeout(timeout);
      if (this.preparingImage === controller) this.preparingImage = null;
      image?.release();
    }
  }

  async commitConfiguration(next, mode, generation, request) {
    const wasReady = this.ready;
    this.ready = false;
    try {
      await this.active?.catch(() => {});
      if (this.closed || request !== this.configurationRequest) throw new Error('automatic_person_cancelled');
      this.epoch++;
      this.transformer.beginObservationConfiguration(generation, mode, () => {});
      await this.transformer.update(next);
      if (this.closed || request !== this.configurationRequest) throw new Error('automatic_person_cancelled');
      this.transformer.commitObservationConfiguration();
      this.generation = generation;
      this.mode = mode;
      this.lastSequence = 0;
      this.ready = true;
    } catch (error) {
      if (!this.closed) {
        if (wasReady) {
          this.transformer.beginObservationConfiguration(this.generation, this.mode, () => {});
          this.transformer.commitObservationConfiguration();
        }
        this.ready = wasReady;
      }
      throw error;
    }
  }

  render(frame, identity) {
    if (this.closed || !this.ready || this.active || identity?.generation !== this.generation ||
        !Number.isSafeInteger(identity?.frameSequence) || identity.frameSequence <= this.lastSequence ||
        frame?.displayWidth !== 1280 || frame?.displayHeight !== 720 ||
        !Number.isFinite(frame?.timestamp) || frame.timestamp < 0 || frame.timestamp !== identity?.timestampUs) {
      frame?.close();
      return Promise.reject(new Error('automatic_person_frame_mismatch'));
    }
    this.lastSequence = identity.frameSequence;
    this.active = this.renderOnce(frame, { ...identity }, this.epoch)
      .finally(() => { this.active = null; });
    return this.active;
  }

  async renderOnce(frame, identity, epoch) {
    const start = this.clock();
    let output = null, outputs = 0;
    this.stats = null;
    try {
      await this.transformer.transform(frame, { enqueue: value => {
        outputs++;
        if (outputs === 1) output = value;
        else value.close();
      } });
      if (this.closed || epoch !== this.epoch || outputs !== 1 || !output || output === frame ||
          output.displayWidth !== 1280 || output.displayHeight !== 720 || output.timestamp !== identity.timestampUs) {
        throw new Error('automatic_person_output_mismatch');
      }
      const result = { ...identity, frame: output, personMs: this.clock() - start,
        modelStats: this.stats };
      output = null; // Caller owns this current-frame composite and must close it.
      return result;
    } finally {
      output?.close();
      frame.close(); // VideoFrame.close is idempotent; also handles rejected mocks.
    }
  }

  async releaseTransformer() {
    const transformer = this.transformer;
    this.transformer = null;
    if (transformer) await transformer.destroy();
    if (this.canvas) this.canvas.width = this.canvas.height = 1;
    this.canvas = this.input = null;
  }

  destroy() {
    if (this.destroying) return this.destroying;
    this.closed = true;
    this.ready = false;
    this.epoch++;
    this.preparingImage?.abort();
    this.transformer?.cancelImageLoad?.();
    this.transformer?.cancelObservationWaits?.();
    this.destroying = (async () => {
      await this.initializing?.catch(() => {});
      await this.committing?.catch(() => {});
      await this.active?.catch(() => {});
      await this.releaseTransformer();
    })();
    return this.destroying;
  }
}
