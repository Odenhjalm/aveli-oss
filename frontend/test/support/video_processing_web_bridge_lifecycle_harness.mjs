import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const bridgeSource = await readFile(
  new URL('../../web/aveli_livekit_background_blur.js', import.meta.url),
  'utf8',
);
const plain = (value) => JSON.parse(JSON.stringify(value));

function fixture({
  missingConstructor = false,
  missingLegacy = false,
  failInit = false,
  failDestroy = false,
  htmlAssets = false,
  htmlModule = false,
  htmlAssetUrls = new Set(),
  importError = null,
  importBarrier = null,
  bitmapBarrier = null,
  failBitmap = () => false,
  initError = null,
  initBarrier = null,
  playBarrier = null,
  shortenStartDeadline = false,
  query = '',
  localImportBarrier = null,
  holdFirstComposite = false,
  calibrations = undefined,
} = {}) {
  const counts = {
    calibrationFetches: 0,
    preflightFetches: 0,
    moduleLoads: 0,
    constructors: 0,
    legacyConstructors: 0,
    init: 0,
    switches: 0,
    destroy: 0,
    hiddenSourceCreated: 0,
    hiddenSourceDisposed: 0,
    bitmapsCreated: 0,
    bitmapsClosed: 0,
  };
  const processors = [];
  const constructorOptions = [];
  const preflightRequests = [];
  const importedUrls = [];
  const localState = { prepared: false, device: null };
  let setupOptions = null;
  let time = 0;
  async function fetch(url, init) {
    if (String(url) === '/video-effects/calibrations.json') {
      counts.calibrationFetches++;
      assert.equal(init && init.cache, 'no-store');
      if (calibrations === undefined) return { ok: false, status: 404 };
      return { ok: true, status: 200, async json() { return calibrations; } };
    }
    counts.preflightFetches++;
    preflightRequests.push({ url, method: (init && init.method) || 'GET' });
    return {
      status: 200,
      ok: true,
      async blob() { return {}; },
      headers: { get: (name) => (name === 'content-type'
        ? ((String(url).startsWith('/vendor/mediapipe/')
          ? htmlAssets || htmlAssetUrls.has(String(url)) : (typeof htmlModule === 'function' ? htmlModule() : htmlModule))
          ? 'text/html; charset=utf-8' : 'application/octet-stream')
        : null) },
    };
  }

  function makeProcessor(options) {
    constructorOptions.push(plain(options));
    const processor = {
      observationOptions: options,
      mode: options.mode === 'disabled' ? 'background-blur' : options.mode,
      processedTrack: null,
      switchOptions: [],
      failSwitch: false,
      changeIdentity: false,
      switchBarrier: null,
      async init({ track, element }) {
        counts.init++;
        assert.equal(track.kind, 'video');
        assert.equal(element.srcObject.tracks[0], track);
        if (initBarrier) await initBarrier;
        if (initError) throw initError;
        if (failInit) throw new Error('Processor init failed');
        this.processedTrack = { kind: 'video', id: 'processed-' + counts.init };
        if (!holdFirstComposite) this.emitFirstComposite();
      },
      emitFirstComposite(overrides = {}) {
        options.onProcessingObservation?.({kind:'frame', stage:'output',
          mode:options.mode, configurationGeneration:options.observationGeneration,
          frameSequence:1, maskSequence:1, occurredAtMs:0, ...overrides});
      },
      async switchTo(next) {
        counts.switches++;
        this.switchOptions.push(plain(next));
        this.mode = next.mode;
        if (this.switchBarrier) await this.switchBarrier;
        if (this.failSwitch) throw new Error('Image load failed');
        if (this.changeIdentity) this.processedTrack = { kind: 'video' };
      },
      async destroy() {
        counts.destroy++;
        if (typeof failDestroy === 'function' ? failDestroy() : failDestroy) throw new Error('Processor destroy failed');
      },
    };
    processors.push(processor);
    return processor;
  }

  const module = { supportsBackgroundProcessors: () => true };
  if (!missingConstructor) {
    module.BackgroundProcessor = (options) => {
      counts.constructors++;
      return makeProcessor(options);
    };
  }
  if (!missingLegacy) {
    module.VirtualBackground = (imagePath, segmenter, onFrame, options) => {
      assert.equal(segmenter, undefined);
      assert.equal(onFrame, undefined);
      counts.legacyConstructors++;
      return makeProcessor({ mode: 'virtual-background', imagePath, ...options });
    };
  }
  module.BackgroundBlur = () => assert.fail('Separate blur constructor was used');
  const localModule = {
    ...module,
    localSetupState: () => ({ ...localState }),
    openSetup: async (options) => { setupOptions = options; },
    BackgroundProcessor: (options) => {
      counts.constructors++;
      const processor = makeProcessor(options);
      const init = processor.init;
      processor.init = async function (input) {
        if (!localState.prepared) throw new Error('local_not_prepared');
        return init.call(this, input);
      };
      return processor;
    },
  };

  class HTMLVideoElement {}
  class HTMLCanvasElement {
    captureStream() {}
  }
  class MediaStream {
    constructor(tracks) {
      this.tracks = tracks;
    }
  }
  const context = vm.createContext({
    window: { location: { search: query } },
    URLSearchParams,
    document: {
      readyState: 'loading',
      addEventListener() {},
      getElementById: () => null,
      body: { appendChild() {} },
      createElement(kind) {
        assert.equal(kind, 'video');
        counts.hiddenSourceCreated++;
        const video = new HTMLVideoElement();
        return Object.assign(video, {
          style: {},
          async play() { if (playBarrier) await playBarrier; },
          pause() {},
          remove() {
            counts.hiddenSourceDisposed++;
          },
        });
      },
    },
    HTMLVideoElement,
    HTMLCanvasElement,
    MediaStream,
    MediaStreamTrackProcessor: class {},
    MediaStreamTrackGenerator: class {},
    VideoFrame: class {},
    WebAssembly: {},
    WebSocket: class {},
    AbortController,
    setTimeout: (callback, milliseconds) => setTimeout(callback, shortenStartDeadline && milliseconds === 15000 ? 15 : milliseconds),
    clearTimeout,
    createImageBitmap: async () => {
      if (failBitmap()) throw new Error('fixture decode failed');
      counts.bitmapsCreated++;
      const bitmap = { close() { counts.bitmapsClosed++; } };
      if (bitmapBarrier) await bitmapBarrier;
      return bitmap;
    },
    fetch,
    performance: { now: () => ++time },
    __testLoadModule: async (url) => {
      counts.moduleLoads++;
      importedUrls.push(url);
      if (url === '/video-mask-local/processor.js') {
        if (localImportBarrier) await localImportBarrier;
        return localModule;
      }
      if (importBarrier) await importBarrier;
      if (importError) throw importError;
      return module;
    },
  });
  vm.runInContext(
    bridgeSource.replace('import(url)', 'globalThis.__testLoadModule(url)'),
    context,
    { filename: 'aveli_livekit_background_blur.js' },
  );
  return {
    bridge: context.window.AveliLiveKitBackgroundBlur,
    publishedDiagnostics: () => context.window.__AveliLiveKitBackgroundBlurDiagnostics,
    counts,
    processors,
    constructorOptions,
    preflightRequests,
    importedUrls,
    localState,
    prepareLocal() {
      assert.ok(setupOptions, 'setup must be open before preparation');
      localState.prepared = true;
      localState.device = 'apple-vision-selected';
      setupOptions.onPrepared();
    },
    closeSetup() {
      assert.ok(setupOptions, 'setup must be open before closing');
      setupOptions.onClose();
      setupOptions = null;
    },
    track: { kind: 'video', id: 'camera' },
  };
}

const quality = { blurRadius: 10, maxFramesPerSecond: 24 };
const imageOptions = { ...quality, imageUrl: '/background.png' };
const assetPaths = {
  tasksVisionFileSet: '/vendor/mediapipe/tasks-vision-0.10.14/wasm',
  modelAssetPath:
    '/vendor/mediapipe/selfie_segmenter/selfie_segmenter_float16_191ac9529ae5.tflite',
};
let passed = 0;
async function check(name, run) {
  await run();
  passed++;
  console.log('PASS ' + name);
}

await check('one constructor, initialization and track across blur/image/disabled', async () => {
  const f = fixture();
  assert.equal(f.counts.moduleLoads, 0);
  const handle = await f.bridge.create(f.track, quality);
  const track = handle.processedTrack;
  assert.equal(handle.mode, 'background-blur');
  assert.deepEqual(f.constructorOptions[0], {
    mode: 'background-blur', blurRadius: 10, maxFps: 24, assetPaths, observationGeneration: 1,
  });
  await handle.switchTo({ ...imageOptions, mode: 'virtual-background' });
  assert.equal(handle.mode, 'virtual-background');
  assert.equal(handle.processedTrack, track);
  await handle.switchTo({ ...quality, mode: 'background-blur' });
  assert.equal(handle.mode, 'background-blur');
  assert.equal(handle.processedTrack, track);
  await handle.switchTo({ ...quality, mode: 'disabled' });
  assert.equal(handle.mode, 'disabled');
  await handle.switchTo({ ...imageOptions, mode: 'virtual-background' });
  assert.equal(handle.processedTrack, track);
  assert.equal(f.counts.constructors, 1);
  assert.equal(f.counts.init, 1);
  assert.equal(f.counts.hiddenSourceCreated, 1);
  assert.equal(f.counts.hiddenSourceDisposed, 0);
  assert.equal(f.counts.destroy, 0);
  assert.equal(f.counts.legacyConstructors, 0);
  assert.deepEqual(f.processors[0].switchOptions[0], {
    mode: 'virtual-background', imagePath: '/background.png', maxFps: 24,
  });
  const firstDestroy = handle.destroy();
  assert.equal(handle.destroy(), firstDestroy);
  await firstDestroy;
  assert.equal(f.counts.destroy, 1);
  assert.equal(f.counts.hiddenSourceDisposed, 1);
  await assert.rejects(handle.switchTo({ ...quality, mode: 'disabled' }), /destroyed/);
});

await check('image uses BackgroundProcessor and can switch to blur', async () => {
  const f = fixture();
  const handle = await f.bridge.createImageReplacement(f.track, imageOptions);
  const track = handle.processedTrack;
  assert.equal(handle.mode, 'virtual-background');
  assert.deepEqual(f.constructorOptions[0], {
    mode: 'virtual-background', imagePath: '/background.png', maxFps: 24, assetPaths, observationGeneration: 1,
  });
  await handle.switchTo({ ...quality, mode: 'background-blur' });
  assert.equal(handle.processedTrack, track);
  assert.equal(f.counts.constructors, 1);
  assert.equal(f.counts.legacyConstructors, 0);
  assert.equal(f.bridge.diagnostics().lastCreate.legacyConstructorUsed, false);
  await handle.destroy();
});

await check('camera restart in disabled mode initializes without an effect', async () => {
  const f = fixture();
  const handle = await f.bridge.create(f.track, { ...quality, mode: 'disabled' });
  assert.equal(handle.mode, 'disabled');
  assert.deepEqual(f.constructorOptions[0], { mode: 'disabled', maxFps: 24, assetPaths });
  assert.equal(f.counts.switches, 0);
  const track = handle.processedTrack;
  await handle.switchTo({ ...quality, mode: 'background-blur' });
  assert.equal(handle.processedTrack, track);
  await handle.destroy();
});

await check('rejected switch keeps last successful mode and permits recovery', async () => {
  const f = fixture();
  const handle = await f.bridge.create(f.track, quality);
  const track = handle.processedTrack;
  f.processors[0].failSwitch = true;
  await assert.rejects(
    handle.switchTo({ ...imageOptions, mode: 'virtual-background' }), /Image load failed/,
  );
  assert.equal(handle.mode, 'background-blur');
  assert.equal(handle.processedTrack, track);
  assert.equal(f.counts.destroy, 0);
  f.processors[0].failSwitch = false;
  await handle.switchTo({ ...quality, mode: 'background-blur' });
  await handle.destroy();
});

await check('switch waits for transformer application and serializes transitions', async () => {
  const f = fixture();
  const handle = await f.bridge.create(f.track, quality);
  let release;
  f.processors[0].switchBarrier = new Promise((resolve) => { release = resolve; });
  const imageSwitch = handle.switchTo({ ...imageOptions, mode: 'virtual-background' });
  const blurSwitch = handle.switchTo({ ...quality, mode: 'background-blur' });
  await Promise.resolve();
  assert.equal(handle.mode, 'background-blur');
  assert.equal(f.counts.switches, 1);
  release();
  await imageSwitch;
  assert.equal(handle.mode, 'virtual-background');
  await blurSwitch;
  assert.equal(handle.mode, 'background-blur');
  assert.equal(f.counts.switches, 2);
  await handle.destroy();
});

await check('unexpected processor track replacement rejects the transition', async () => {
  const f = fixture();
  const handle = await f.bridge.create(f.track, quality);
  const track = handle.processedTrack;
  f.processors[0].changeIdentity = true;
  await assert.rejects(
    handle.switchTo({ ...imageOptions, mode: 'virtual-background' }), /track identity/,
  );
  assert.equal(handle.mode, 'background-blur');
  assert.equal(handle.processedTrack, track);
  assert.equal(f.counts.destroy, 0);
  await handle.destroy();
});

await check('unsupported modes, missing images and changed frame rate are rejected', async () => {
  const f = fixture();
  const handle = await f.bridge.create(f.track, quality);
  await assert.rejects(handle.switchTo({ mode: 'unsupported' }), /Unsupported/);
  await assert.rejects(handle.switchTo({ mode: 'virtual-background' }), /loadable image/);
  await assert.rejects(
    handle.switchTo({ ...quality, mode: 'disabled', maxFramesPerSecond: 25 }), /frame rate/,
  );
  assert.equal(f.counts.switches, 0);
  assert.equal(handle.mode, 'background-blur');
  await handle.destroy();
});

await check('captured module requires BackgroundProcessor without legacy opt-in', async () => {
  const f = fixture({ missingConstructor: true });
  await assert.rejects(f.bridge.create(f.track, quality), /expected captured.*0\.8\.2/);
  await assert.rejects(
    f.bridge.createImageReplacement(f.track, imageOptions), /BackgroundProcessor is unavailable/,
  );
  assert.equal(f.counts.legacyConstructors, 0);
  assert.equal(f.counts.hiddenSourceCreated, 0);
  assert.equal(f.bridge.diagnostics().lastCreate.outcome, 'failure');
});

await check('guarded explicit legacy image constructor emits diagnostic', async () => {
  const f = fixture({ missingConstructor: true });
  const handle = await f.bridge.createImageReplacement(f.track, {
    ...imageOptions, allowLegacyConstructor: true,
  });
  assert.equal(f.counts.legacyConstructors, 1);
  assert.equal(f.bridge.diagnostics().lastCreate.legacyConstructorUsed, true);
  assert.equal(handle.mode, 'virtual-background');
  await handle.destroy();
  const missing = fixture({ missingConstructor: true, missingLegacy: true });
  await assert.rejects(missing.bridge.createImageReplacement(missing.track, {
    ...imageOptions, allowLegacyConstructor: true,
  }), /BackgroundProcessor is unavailable/);
});

await check('fallback constants and explicit prewarm retain diagnostics', async () => {
  const f = fixture();
  await f.bridge.prewarm();
  assert.equal(f.counts.moduleLoads, 1);
  assert.equal(f.counts.constructors, 0);
  const handle = await f.bridge.create(f.track);
  assert.deepEqual(f.constructorOptions[0], {
    mode: 'background-blur', blurRadius: 10, maxFps: 24, assetPaths, observationGeneration: 1,
  });
  const diagnostics = f.bridge.diagnostics().lastCreate;
  for (const field of [
    'moduleWasAlreadyLoaded', 'hiddenVideoReadyDurationMs',
    'processorInitDurationMs', 'moduleLoadDurationMs', 'canvasFallbackUsed',
  ]) assert.notEqual(diagnostics[field], undefined);
  assert.equal(diagnostics.moduleWasAlreadyLoaded, true);
  assert.equal(diagnostics.rawFirstFramePolicy, 'composite_before_return');
  assert.equal(diagnostics.firstCompositeState, 'enqueued');
  await handle.destroy();
});

await check('failed initialization destroys processor and hidden source once', async () => {
  const f = fixture({ failInit: true });
  await assert.rejects(f.bridge.create(f.track, quality), /Processor init failed/);
  assert.equal(f.counts.destroy, 1);
  assert.equal(f.counts.hiddenSourceDisposed, 1);
  assert.equal(f.bridge.diagnostics().lastCreate.outcome, 'failure');
});

await check('failed disposal retains an explicit cleanup retry and removes hidden source once', async () => {
  const f = fixture({ failDestroy: true });
  const handle = await f.bridge.create(f.track, quality);
  await assert.rejects(handle.destroy(), /Processor destroy failed/);
  await assert.rejects(handle.destroy(), /Processor destroy failed/);
  assert.equal(f.counts.destroy, 2);
  assert.equal(f.counts.hiddenSourceDisposed, 1);
});

await check('self-hosted assetPaths reach every BackgroundProcessor construction', async () => {
  const blur = fixture();
  const blurHandle = await blur.bridge.create(blur.track, quality);
  const image = fixture();
  const imageHandle = await image.bridge.createImageReplacement(image.track, imageOptions);
  const off = fixture();
  const offHandle = await off.bridge.create(off.track, { ...quality, mode: 'disabled' });
  for (const f of [blur, image, off]) {
    assert.equal(f.counts.constructors, 1);
    const given = f.constructorOptions[0].assetPaths;
    assert.deepEqual(Object.keys(given).sort(), ['modelAssetPath', 'tasksVisionFileSet']);
    assert.deepEqual(given, assetPaths);
    for (const value of Object.values(given)) assert.match(value, /^\/vendor\/mediapipe\//);
    assert.equal(f.bridge.diagnostics().assetPathsSelfHosted, true);
    assert.equal(f.bridge.diagnostics().lastCreate.assetPathsSelfHosted, true);
  }
  await blurHandle.switchTo({ ...imageOptions, mode: 'virtual-background' });
  assert.equal('assetPaths' in blur.processors[0].switchOptions[0], false);
  await Promise.all([blurHandle.destroy(), imageHandle.destroy(), offHandle.destroy()]);
});

await check('asset preflight fails closed before construction when an asset answers HTML', async () => {
  const good = fixture();
  const handle = await good.bridge.create(good.track, quality);
  assert.deepEqual(good.preflightRequests.map((r) => r.method + ' ' + r.url).sort(), [
    'HEAD ' + good.bridge.moduleUrl,
    'HEAD ' + assetPaths.modelAssetPath,
    'HEAD ' + assetPaths.tasksVisionFileSet + '/vision_wasm_internal.js',
  ].sort());
  assert.equal(good.bridge.diagnostics().lastCreate.assetPreflight.state, 'passed');
  await handle.destroy();
  const html = fixture({ htmlAssets: true });
  await assert.rejects(html.bridge.create(html.track, quality), (error) => {
    assert.equal(error.name, 'self_hosted_asset_unavailable');
    assert.match(error.message, /text\/html/);
    return true;
  });
  assert.equal(html.counts.preflightFetches, 3);
  assert.equal(html.counts.constructors, 0);
  assert.equal(html.counts.init, 0);
  assert.equal(html.counts.hiddenSourceCreated, 0);
  const last = html.bridge.diagnostics().lastCreate;
  assert.equal(last.outcome, 'failure');
  assert.equal(last.failureName, 'self_hosted_asset_unavailable');
  assert.equal(last.assetPreflight.state, 'failed');
  assert.equal(last.assetPreflight.model.ok, false);
  assert.equal(last.assetPreflight.fileset.ok, false);
});

await check('module HTML fallback fails before import and processor construction', async () => {
  const html = fixture({ htmlModule: true });
  const prewarm = await html.bridge.prewarm();
  assert.equal(prewarm.state, 'failed');
  assert.equal(prewarm.failureName, 'self_hosted_asset_unavailable');
  let moduleError;
  await assert.rejects(html.bridge.create(html.track, quality), (error) => {
    moduleError = error;
    assert.equal(error.name, 'self_hosted_asset_unavailable');
    assert.match(error.message, /text\/html/);
    return true;
  });
  assert.equal(html.counts.moduleLoads, 0);
  assert.equal(html.counts.preflightFetches, 2);
  assert.equal(html.counts.constructors, 0);
  assert.equal(html.counts.hiddenSourceCreated, 0);
  const diagnostics = html.bridge.diagnostics();
  assert.equal(diagnostics.moduleLoad.assetPreflight.url, html.bridge.moduleUrl);
  assert.equal(diagnostics.moduleLoad.assetPreflight.status, 200);
  assert.equal(diagnostics.moduleLoad.assetPreflight.ok, false);
  assert.equal(diagnostics.lastCreate.assetPreflight.module.ok, false);
  const last = assertModuleAssetFailure(html, 2);
  assert.equal(last.assetPreflight, moduleError.assetPreflight);
  assert.deepEqual(JSON.parse(html.bridge.diagnosticsJson()), plain(diagnostics));
  assert.deepEqual(plain(html.publishedDiagnostics()), plain(diagnostics));
});

function assertModuleAssetFailure(f, attempts = 1) {
  const diagnostics = f.bridge.diagnostics();
  const last = diagnostics.lastCreate;
  assert.equal(last.outcome, 'failure');
  assert.equal(last.failureName, 'self_hosted_asset_unavailable');
  assert.equal(last.assetPreflight.state, 'failed');
  assert.equal(last.assetPreflight.module.ok, false);
  assert.equal(last.assetPreflight.module.url, f.bridge.moduleUrl);
  assert.equal(last.assetPreflight.module.status, 200);
  assert.match(last.assetPreflight.module.contentType, /^text\/html\b/);
  assert.equal(diagnostics.moduleLoad.state, 'failed');
  assert.equal(last.assetPreflight.module, diagnostics.moduleLoad.assetPreflight);
  assert.deepEqual(f.preflightRequests, Array.from({length: attempts}, () => ({ url: f.bridge.moduleUrl, method: 'HEAD' })));
  assert.equal(f.counts.preflightFetches, attempts);
  assert.equal(f.counts.moduleLoads, 0);
  assert.equal(f.counts.constructors, 0);
  assert.equal(f.counts.hiddenSourceCreated, 0);
  return last;
}

await check('direct create propagates module HTML failure without prewarm', async () => {
  const f = fixture({ htmlModule: true });
  await assert.rejects(f.bridge.create(f.track, quality), {
    name: 'self_hosted_asset_unavailable',
  });
  assertModuleAssetFailure(f);
  assert.equal(f.bridge.diagnostics().prewarm.state, 'not_requested');
});

await check('second create rechecks failed preflight with a fresh failure record', async () => {
  const f = fixture({ htmlModule: true });
  let firstError;
  await assert.rejects(f.bridge.create(f.track, quality), (error) => {
    firstError = error;
    return error.name === 'self_hosted_asset_unavailable';
  });
  const first = assertModuleAssetFailure(f);
  await assert.rejects(f.bridge.create(f.track, quality), (error) => {
    assert.notEqual(error, firstError);
    return true;
  });
  const second = assertModuleAssetFailure(f, 2);
  assert.notEqual(second, first);
  assert.notEqual(second.assetPreflight, firstError.assetPreflight);
  assert.equal(first.assetPreflight.state, 'failed');
  assert.equal(f.bridge.diagnostics().moduleLoad.recovery, 'retry');
});

await check('repaired module preflight recovers and retains successful import', async () => {
  let html = true;
  const f = fixture({ htmlModule: () => html });
  await assert.rejects(f.bridge.create(f.track, quality), {name: 'self_hosted_asset_unavailable'});
  html = false;
  const handle = await f.bridge.create(f.track, quality);
  await f.bridge.prewarm(); await f.bridge.prewarm();
  assert.equal(f.bridge.diagnostics().moduleLoad.state, 'loaded');
  assert.equal(f.counts.moduleLoads, 1);
  assert.equal(f.counts.preflightFetches, 4); // two module attempts and two MediaPipe assets
  await handle.destroy();
});

await check('concurrent module callers retain one in-flight import', async () => {
  let release;
  const barrier = new Promise(resolve => { release = resolve; });
  const f = fixture({importBarrier: barrier});
  const first = f.bridge.prewarm(); const second = f.bridge.prewarm();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.counts.moduleLoads, 1); assert.equal(f.counts.preflightFetches, 1);
  release();
  assert.equal((await first).state, 'ready'); assert.equal((await second).state, 'ready');
  await f.bridge.prewarm(); assert.equal(f.counts.moduleLoads, 1);
});

await check('new bridge instance has no module or create failure from another instance', async () => {
  const failed = fixture({ htmlModule: true });
  await assert.rejects(failed.bridge.create(failed.track, quality));
  assertModuleAssetFailure(failed);
  const fresh = fixture();
  const initial = fresh.bridge.diagnostics();
  assert.deepEqual(plain(initial.moduleLoad), { state: 'not_requested', durationMs: null });
  assert.equal(initial.prewarm.state, 'not_requested');
  assert.equal(initial.lastCreate, null);
  assert.equal(fresh.counts.preflightFetches, 0);
  assert.equal(fresh.counts.moduleLoads, 0);
  const handle = await fresh.bridge.create(fresh.track, quality);
  assert.equal(fresh.bridge.diagnostics().lastCreate.assetPreflight.state, 'passed');
  assert.equal(fresh.bridge.diagnostics().lastCreate.assetPreflight.module, undefined);
  assert.equal(fresh.bridge.diagnostics().moduleLoad.assetPreflight.ok, true);
  assertModuleAssetFailure(failed);
  await handle.destroy();
});

await check('MediaPipe partial failure preserves both results and a later create starts fresh', async () => {
  const htmlAssetUrls = new Set([assetPaths.modelAssetPath]);
  const f = fixture({ htmlAssetUrls });
  let preflightError;
  await assert.rejects(f.bridge.create(f.track, quality), (error) => {
    preflightError = error;
    return error.name === 'self_hosted_asset_unavailable';
  });
  const failed = f.bridge.diagnostics().lastCreate.assetPreflight;
  assert.equal(failed, preflightError.assetPreflight);
  assert.equal(failed.state, 'failed');
  assert.equal(failed.model.url, assetPaths.modelAssetPath);
  assert.equal(failed.model.status, 200);
  assert.match(failed.model.contentType, /^text\/html\b/);
  assert.equal(failed.model.ok, false);
  assert.equal(failed.fileset.url, assetPaths.tasksVisionFileSet + '/vision_wasm_internal.js');
  assert.equal(failed.fileset.status, 200);
  assert.equal(failed.fileset.ok, true);
  assert.equal(f.counts.constructors, 0);
  assert.equal(f.counts.hiddenSourceCreated, 0);
  htmlAssetUrls.clear();
  const handle = await f.bridge.create(f.track, quality);
  const passed = f.bridge.diagnostics().lastCreate.assetPreflight;
  assert.notEqual(passed, failed);
  assert.equal(passed.state, 'passed');
  assert.equal(passed.model.ok, true);
  assert.equal(passed.fileset.ok, true);
  assert.equal(failed.model.ok, false);
  assert.equal(f.counts.moduleLoads, 1);
  assert.equal(f.counts.preflightFetches, 5);
  assert.equal(f.counts.constructors, 1);
  await handle.destroy();
});

await check('later init error cannot replace a passed MediaPipe preflight', async () => {
  const initError = Object.assign(new Error('Processor init failed after preflight'), {
    name: 'InitializationFailure',
    assetPreflight: { state: 'failed', source: 'later-init-error' },
  });
  const f = fixture({ initError });
  await assert.rejects(f.bridge.create(f.track, quality), (error) => {
    assert.equal(error, initError);
    return true;
  });
  const last = f.bridge.diagnostics().lastCreate;
  assert.equal(last.outcome, 'failure');
  assert.equal(last.failureName, 'InitializationFailure');
  assert.equal(last.assetPreflight.state, 'passed');
  assert.equal(last.assetPreflight.model.ok, true);
  assert.equal(last.assetPreflight.fileset.ok, true);
  assert.notEqual(last.assetPreflight, initError.assetPreflight);
  assert.equal(f.counts.destroy, 1);
  assert.equal(f.counts.hiddenSourceDisposed, 1);
});

await check('early validation after module failure retains only a fresh not_run state', async () => {
  const f = fixture({ htmlModule: true });
  await assert.rejects(f.bridge.create(f.track, quality));
  const previous = assertModuleAssetFailure(f);
  await assert.rejects(f.bridge.create({ kind: 'audio' }, quality), /requires a video/);
  const last = f.bridge.diagnostics().lastCreate;
  assert.notEqual(last, previous);
  assert.deepEqual(plain(last.assetPreflight), { state: 'not_run' });
  assert.equal(last.failureName, 'Error');
  assert.equal(previous.assetPreflight.state, 'failed');
  assert.equal(f.counts.preflightFetches, 1);
  assert.equal(f.counts.moduleLoads, 0);
  assert.equal(f.counts.constructors, 0);
  assert.equal(f.counts.hiddenSourceCreated, 0);
});

await check('import failure after a successful module HEAD is not an asset failure', async () => {
  const importError = new SyntaxError('Module import failed');
  const f = fixture({ importError });
  await assert.rejects(f.bridge.create(f.track, quality), (error) => {
    assert.equal(error.name, 'module_reload_required');
    return true;
  });
  const diagnostics = f.bridge.diagnostics();
  assert.equal(diagnostics.moduleLoad.state, 'failed');
  assert.equal(diagnostics.moduleLoad.failureName, 'module_reload_required');
  assert.equal(diagnostics.moduleLoad.importFailureName, 'SyntaxError');
  assert.equal(diagnostics.moduleLoad.recovery, 'reload');
  assert.equal(diagnostics.moduleLoad.assetPreflight.ok, true);
  assert.equal(diagnostics.lastCreate.failureName, 'module_reload_required');
  assert.deepEqual(plain(diagnostics.lastCreate.assetPreflight), { state: 'not_run' });
  assert.equal(f.counts.preflightFetches, 1);
  assert.equal(f.counts.moduleLoads, 1);
  assert.equal(f.counts.constructors, 0);
  assert.equal(f.counts.hiddenSourceCreated, 0);
  await assert.rejects(f.bridge.create(f.track, quality), {name: 'module_reload_required'});
  assert.equal(f.counts.moduleLoads, 1); assert.equal(f.counts.preflightFetches, 1);
});

await check('resource preparation shares one key and creates no media processor', async () => {
  const f = fixture(); const owner = f.bridge.createResourcePreparation();
  assert.equal(f.counts.preflightFetches, 0); assert.equal(f.counts.constructors, 0);
  const first = owner.prepare({key: 'session/image/v1', imageUrl: '/selected.jpg'});
  assert.equal(owner.prepare({key: 'session/image/v1', imageUrl: '/selected.jpg'}), first);
  const result = await first;
  assert.deepEqual(plain(result), {phase: 'ready', reasonCode: 'video_effects_preparation.ready', moduleReady: true, imageDecoded: true});
  assert.equal(owner.prepare({key: 'session/image/v1', imageUrl: '/selected.jpg'}), first);
  assert.equal(f.counts.moduleLoads, 1); assert.equal(f.counts.preflightFetches, 2);
  assert.equal(f.counts.bitmapsCreated, 1); assert.equal(f.counts.bitmapsClosed, 1);
  assert.equal(f.counts.constructors, 0); assert.equal(f.counts.init, 0); assert.equal(f.counts.hiddenSourceCreated, 0);
  owner.dispose(); owner.dispose();
  assert.equal((await owner.prepare({key: 'next', imageUrl: '/next.jpg'})).phase, 'cancelled');
  assert.equal(f.counts.preflightFetches, 2);
});

await check('cancelled preparation leaves late shared import inert', async () => {
  let release; const barrier = new Promise(resolve => {release = resolve;});
  const f = fixture({importBarrier: barrier}); const owner = f.bridge.createResourcePreparation();
  const pending = owner.prepare({key: 'old-session', imageUrl: '/private.jpg'});
  await new Promise(resolve => setImmediate(resolve)); owner.dispose();
  assert.equal((await pending).phase, 'cancelled'); release();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.counts.preflightFetches, 1); assert.equal(f.counts.bitmapsCreated, 0);
  assert.equal(f.counts.constructors, 0); assert.equal(f.counts.hiddenSourceCreated, 0);
});

await check('cancelled preparation closes a late decoded bitmap', async () => {
  let release; const barrier = new Promise(resolve => {release = resolve;});
  const f = fixture({bitmapBarrier: barrier}); const owner = f.bridge.createResourcePreparation();
  const pending = owner.prepare({key: 'old-image', imageUrl: '/old.jpg'});
  await new Promise(resolve => setImmediate(resolve)); assert.equal(f.counts.bitmapsCreated, 1);
  owner.cancel(); assert.equal((await pending).phase, 'cancelled'); release();
  await new Promise(resolve => setImmediate(resolve)); assert.equal(f.counts.bitmapsClosed, 1);
  assert.equal(f.counts.constructors, 0);
});

await check('failed preparation retries only on another explicit call', async () => {
  let bad = true; const f = fixture({failBitmap: () => bad}); const owner = f.bridge.createResourcePreparation();
  const request = {key: 'same', imageUrl: '/same.jpg'};
  assert.equal((await owner.prepare(request)).reasonCode, 'aveli_background_image_decode_failed');
  await new Promise(resolve => setImmediate(resolve)); assert.equal(f.counts.preflightFetches, 2);
  bad = false; assert.equal((await owner.prepare(request)).phase, 'ready');
  assert.equal(f.counts.moduleLoads, 1); assert.equal(f.counts.preflightFetches, 3);
  assert.equal(f.counts.bitmapsClosed, 1); owner.dispose();
});


await check('local observations match current generation and isolate observer errors', async () => {
  const f = fixture(); const events = [];
  const onObservation = event => { events.push(plain(event)); if (event.kind === 'frame') throw new Error('observer only'); };
  const handle = await f.bridge.create(f.track, {...quality, mode:'background-blur', observationGeneration: 11, onObservation});
  const observe = f.processors[0].observationOptions.onProcessingObservation;
  assert.equal(events[0].kind, 'starting');
  observe({kind:'frame', mode:'background-blur', configurationGeneration:11, occurredAtMs:0, frameSequence:2, maskSequence:1});
  assert.equal(events.at(-1).kind, 'frame'); assert.ok(events.at(-1).ageMs > 0);
  await handle.switchTo({...imageOptions, mode:'virtual-background', observationGeneration:12});
  const count = events.length;
  observe({kind:'frame', mode:'background-blur', configurationGeneration:11, occurredAtMs:0, frameSequence:3, maskSequence:2});
  assert.equal(events.length, count);
  observe({kind:'frame', mode:'virtual-background', configurationGeneration:12, occurredAtMs:0, frameSequence:4, maskSequence:3});
  assert.equal(events.at(-1).configurationGeneration, 12);
  await handle.destroy(); const ended = events.length;
  observe({kind:'frame', mode:'virtual-background', configurationGeneration:12, occurredAtMs:0, frameSequence:5, maskSequence:4});
  assert.equal(events.length, ended); assert.equal(events.at(-1).kind, 'invalidated');
});

await check('startup waits for its actual composite even without an app observer', async () => {
  const f = fixture({holdFirstComposite:true});
  const pending = f.bridge.create(f.track, quality);
  let resolved = false; pending.then(() => {resolved = true;});
  await new Promise(resolve => setImmediate(resolve));
  const processor = f.processors[0];
  assert.ok(processor.processedTrack);
  for (const event of [{configurationGeneration:2}, {mode:'virtual-background'},
    {stage:'segmentation'}, {maskSequence:0}, {frameSequence:0}]) {
    processor.emitFirstComposite(event);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(resolved, false);
  }
  processor.emitFirstComposite();
  const handle = await pending;
  assert.equal(f.bridge.diagnostics().lastCreate.firstCompositeState, 'enqueued');
  assert.equal(handle.processedTrack, processor.processedTrack);
  await handle.destroy();
});

await check('cancellation releases an initialized processor waiting for its first composite', async () => {
  const f = fixture({holdFirstComposite:true});
  const pending = f.bridge.create(f.track, quality);
  await new Promise(resolve => setImmediate(resolve));
  pending.cancel();
  await assert.rejects(pending, {name:'AbortError'}); await pending.cleanup;
  f.processors[0].emitFirstComposite();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(f.counts.destroy, 1); assert.equal(f.counts.hiddenSourceDisposed, 1);
});

await check('startup deadline also bounds first composite wait', async () => {
  const f = fixture({holdFirstComposite:true, shortenStartDeadline:true});
  const pending = f.bridge.create(f.track, quality);
  await assert.rejects(pending, {name:'effect_start_timeout'}); await pending.cleanup;
  assert.equal(f.counts.destroy, 1); assert.equal(f.counts.hiddenSourceDisposed, 1);
});

await check('first composite failure rejects promptly and cleans its owned resources', async () => {
  const f = fixture({holdFirstComposite:true});
  const pending = f.bridge.create(f.track, quality);
  await new Promise(resolve => setImmediate(resolve));
  f.processors[0].emitFirstComposite({kind:'error',stage:'segmentation',reasonCode:'segmentation_failed'});
  await assert.rejects(pending, {name:'effect_first_composite_failed'}); await pending.cleanup;
  assert.equal(f.counts.destroy, 1); assert.equal(f.counts.hiddenSourceDisposed, 1);
});

await check('disabled startup does not wait for segmentation', async () => {
  const f = fixture({holdFirstComposite:true});
  const handle = await f.bridge.create(f.track, {...quality,mode:'disabled'});
  assert.equal(f.bridge.diagnostics().lastCreate.rawFirstFramePolicy, 'disabled_passthrough');
  await handle.destroy();
});

await check('first error and diagnostics precede cleanup and retain the actual stage', async () => {
  const f = fixture({failInit:true}); const events=[];
  const pending=f.bridge.create(f.track,{...quality, observationGeneration:1,onObservation:event=>{
    events.push(plain(event));
    if(event.kind==='error') { assert.equal(f.counts.destroy,0); assert.equal(f.bridge.diagnostics().lastCreate.outcome,'failure'); }
  }});
  await assert.rejects(pending,/Processor init failed/); await pending.cleanup;
  assert.equal(events.at(-1).reasonCode,'processor_init_failed');
  assert.equal(events.at(-1).stage,'processorInit');
});

await check('cancelled module import is inert and owns no media cleanup', async () => {
  let release; const barrier=new Promise(resolve=>release=resolve);
  const f=fixture({importBarrier:barrier}); const pending=f.bridge.create(f.track,quality);
  await new Promise(resolve=>setImmediate(resolve)); pending.cancel();
  await assert.rejects(pending,{name:'AbortError'}); await pending.cleanup;
  assert.equal(f.counts.constructors,0); release();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(f.counts.constructors,0); assert.equal(f.counts.hiddenSourceCreated,0);
});

await check('cancelled hidden play settles cleanup without waiting for an inert play promise', async () => {
  let release; const barrier=new Promise(resolve=>release=resolve);
  const f=fixture({playBarrier:barrier}); const pending=f.bridge.create(f.track,quality);
  await new Promise(resolve=>setImmediate(resolve)); assert.equal(f.counts.hiddenSourceCreated,1); pending.cancel();
  await assert.rejects(pending,{name:'AbortError'}); await pending.cleanup;
  assert.equal(f.counts.destroy,1); assert.equal(f.counts.hiddenSourceDisposed,1); assert.equal(f.counts.init,0);
  release(); await new Promise(resolve=>setImmediate(resolve)); assert.equal(f.counts.init,0);
});

await check('cancelled native init retains cleanup until its late continuation settles', async () => {
  let release; const barrier=new Promise(resolve=>release=resolve);
  const f=fixture({initBarrier:barrier}); const pending=f.bridge.create(f.track,quality);
  await new Promise(resolve=>setImmediate(resolve)); assert.equal(f.counts.init,1); pending.cancel();
  await assert.rejects(pending,{name:'AbortError'}); let cleaned=false; pending.cleanup.then(()=>cleaned=true);
  await new Promise(resolve=>setImmediate(resolve)); assert.equal(cleaned,false);
  assert.equal(f.counts.destroy,1); release(); await pending.cleanup;
  assert.equal(f.counts.destroy,1); assert.equal(f.counts.hiddenSourceDisposed,1);
});

await check('rejected init cleanup is retained and can be explicitly retried', async () => {
  let bad=true; const f=fixture({failInit:true,failDestroy:()=>bad});
  const pending=f.bridge.create(f.track,quality);
  await assert.rejects(pending,/Processor init failed/);
  await assert.rejects(pending.cleanup,/Processor destroy failed/);
  assert.equal(f.counts.destroy,1); bad=false; await pending.retryCleanup();
  assert.equal(f.counts.destroy,2); assert.equal(f.counts.hiddenSourceDisposed,1);
});

await check('controlled deadline reports timeout before cleanup while native init stays owned', async () => {
  let release; const barrier=new Promise(resolve=>release=resolve); const events=[];
  const f=fixture({initBarrier:barrier,shortenStartDeadline:true});
  const pending=f.bridge.create(f.track,{...quality,observationGeneration:1,onObservation:event=>events.push(plain(event))});
  await assert.rejects(pending,{name:'effect_start_timeout'});
  assert.equal(events.at(-1).reasonCode,'effect_start_timeout'); assert.equal(events.at(-1).stage,'processorInit');
  let cleaned=false; pending.cleanup.then(()=>cleaned=true); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(cleaned,false); release(); await pending.cleanup;
  assert.equal(f.counts.hiddenSourceDisposed,1);
});

const localUrl = '/video-mask-local/processor.js';
const normalUrl = '/vendor/livekit_track_processors_0.8.2.aveli.9afe06c1.js';
const stableTrialUrl = '/vendor/livekit_track_processors_0.8.2.aveli.9afe06c1.js';
const tick = () => new Promise(resolve => setImmediate(resolve));

await check('ordinary page keeps web effects until a successful explicit local preparation', async () => {
  const f = fixture();
  assert.equal(f.bridge.moduleUrl, normalUrl);
  assert.equal(f.bridge.localSetupStatus().selected, false);
  assert.equal(f.counts.moduleLoads, 0);
  await f.bridge.prewarm();
  const setup = f.bridge.openLocalSetup();
  await tick();
  assert.equal(f.bridge.moduleUrl, normalUrl);
  assert.equal(f.bridge.localSetupStatus().busy, true);
  assert.deepEqual(f.importedUrls, [normalUrl, localUrl]);
  f.prepareLocal();
  assert.equal(f.bridge.moduleUrl, localUrl);
  let closed = false;
  setup.then(() => { closed = true; });
  await tick();
  assert.equal(closed, false, 'preparation must not release the still-open dialog');
  f.closeSetup();
  await setup;
  assert.deepEqual(plain(f.bridge.localSetupStatus()), {
    supported: true, prepared: true, selected: true, busy: false,
    device: 'apple-vision-selected', reasonCode: 'local_setup_ready',
  });
  const requestsBefore = f.preflightRequests.length;
  const handle = await f.bridge.createImageReplacement(f.track, imageOptions);
  assert.equal(f.bridge.diagnostics().lastCreate.moduleUrl, localUrl);
  assert.equal(f.bridge.diagnostics().lastCreate.assetPreflight.state, 'local_motor');
  assert.equal(f.preflightRequests.length, requestsBefore, 'local route must not fetch web model assets');
  assert.equal(f.counts.moduleLoads, 2, 'local and web modules have separate reusable cache entries');
  await handle.switchTo({ ...quality, mode: 'disabled' });
  assert.equal(f.bridge.localSetupStatus().busy, true, 'disabled mode still owns its processor');
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  await handle.destroy();
  assert.equal(f.bridge.localSetupStatus().busy, false);
});

await check('closing unprepared local setup preserves standard route and cached module', async () => {
  const f = fixture();
  await f.bridge.prewarm();
  const setup = f.bridge.openLocalSetup();
  await tick();
  f.closeSetup();
  await setup;
  assert.equal(f.bridge.moduleUrl, normalUrl);
  assert.equal(f.bridge.localSetupStatus().selected, false);
  const handle = await f.bridge.create(f.track, quality);
  assert.equal(f.bridge.diagnostics().lastCreate.moduleUrl, normalUrl);
  assert.equal(f.counts.moduleLoads, 2);
  await handle.destroy();
});

await check('local setup import and dialog block concurrent setup and processor starts', async () => {
  let release;
  const f = fixture({ localImportBarrier: new Promise(resolve => { release = resolve; }) });
  const setup = f.bridge.openLocalSetup();
  await tick();
  assert.equal(f.bridge.localSetupStatus().busy, true);
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  const duringImport = f.bridge.create(f.track, quality);
  await assert.rejects(duringImport, { name: 'local_setup_busy' });
  await duringImport.cleanup;
  release();
  await tick();
  const duringDialog = f.bridge.create(f.track, quality);
  await assert.rejects(duringDialog, { name: 'local_setup_busy' });
  await duringDialog.cleanup;
  assert.equal(f.counts.constructors, 0);
  f.closeSetup();
  await setup;
  assert.equal(f.bridge.localSetupStatus().busy, false);
});

await check('timed-out setup import releases the lock and cannot open a late dialog', async () => {
  let release;
  const f = fixture({
    localImportBarrier: new Promise(resolve => { release = resolve; }),
    shortenStartDeadline: true,
  });
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_timeout' });
  assert.equal(f.bridge.localSetupStatus().busy, false);
  release();
  await tick();
  assert.throws(() => f.closeSetup(), /setup must be open/);
  assert.equal(f.bridge.localSetupStatus().selected, false);
  const retry = f.bridge.openLocalSetup();
  await tick();
  f.closeSetup();
  await retry;
  assert.equal(f.counts.moduleLoads, 1);
});

await check('cancelled native start keeps setup locked until real initialization settles', async () => {
  let release;
  const f = fixture({ initBarrier: new Promise(resolve => { release = resolve; }) });
  const pending = f.bridge.create(f.track, quality);
  await tick();
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  pending.cancel();
  await assert.rejects(pending, { name: 'AbortError' });
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  release();
  await pending.cleanup;
  assert.equal(f.bridge.localSetupStatus().busy, false);
});

await check('failed destruction cannot unlock pairing until cleanup succeeds', async () => {
  let bad = true;
  const f = fixture({ failDestroy: () => bad });
  const handle = await f.bridge.create(f.track, quality);
  await assert.rejects(handle.destroy(), /Processor destroy failed/);
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  bad = false;
  await handle.destroy();
  assert.equal(f.bridge.localSetupStatus().busy, false);
});

await check('failed start cleanup keeps pairing locked through explicit cleanup retry', async () => {
  let bad = true;
  const f = fixture({ failInit: true, failDestroy: () => bad });
  const pending = f.bridge.create(f.track, quality);
  await assert.rejects(pending, /Processor init failed/);
  await assert.rejects(pending.cleanup, /Processor destroy failed/);
  await assert.rejects(f.bridge.openLocalSetup(), { name: 'local_setup_busy' });
  bad = false;
  await pending.retryCleanup();
  assert.equal(f.bridge.localSetupStatus().busy, false);
});

await check('lost local preparation stays local and fails closed until prepared again', async () => {
  const f = fixture();
  const setup = f.bridge.openLocalSetup();
  await tick();
  f.prepareLocal();
  f.closeSetup();
  await setup;
  f.localState.prepared = false;
  assert.equal(f.bridge.localSetupStatus().reasonCode, 'local_setup_reprepare_required');
  assert.equal(f.bridge.moduleUrl, localUrl);
  const pending = f.bridge.create(f.track, quality);
  await assert.rejects(pending, /local_not_prepared/);
  await pending.cleanup;
  assert.deepEqual(f.importedUrls, [localUrl], 'disconnect must never silently load the web processor');
  const again = f.bridge.openLocalSetup();
  await tick();
  f.prepareLocal();
  f.closeSetup();
  await again;
  const handle = await f.bridge.create(f.track, quality);
  await handle.destroy();
});

await check('local preference is page-local and the removed browser trial selects production', async () => {
  const localTrial = fixture({ query: '?videoMaskTest=local-2026-10-19' });
  assert.equal(localTrial.bridge.moduleUrl, localUrl);
  for (const query of ['', '?videoMaskTest=2026-10-19', '?videoMaskTest=true', '?videoMaskTest=local-2026-10-19&videoMaskTest=off', '?videoMaskTest=009&videoMaskTest=009']) {
    const fresh = fixture({ query });
    assert.equal(fresh.bridge.moduleUrl, normalUrl);
    assert.equal(fresh.bridge.localSetupStatus().selected, false);
    assert.equal(fresh.counts.moduleLoads, 0);
  }
});

await check('opt-in 009 trial selects the standard 009 bundle, is exclusive and leaves the ordinary URL unchanged', async () => {
  const trial = fixture({ query: '?videoMaskTest=009' });
  assert.equal(trial.bridge.moduleUrl, stableTrialUrl);
  assert.equal(trial.bridge.localSetupStatus().reasonCode, 'local_setup_trial_active');
  await assert.rejects(trial.bridge.openLocalSetup(), { name: 'local_setup_trial_active' });
  const handle = await trial.bridge.create(trial.track, quality);
  assert.deepEqual(trial.importedUrls, [stableTrialUrl]);
  await handle.destroy();
  assert.equal(fixture().bridge.moduleUrl, normalUrl);
});

const landscapePath = '/vendor/mediapipe/selfie_segmenter/selfie_segmenter_landscape_float16_490e9ea73431.tflite';
const calibrations = { schema: 'aveli-background-calibrations/1', presets: {
  liggande: { model: 'landscape', temporalMs: 50, alphaCurveLo: 0.3, alphaCurveHi: 0.7, maskBlurRadius: 4 },
  'kvadrat-tid80': { model: 'square', temporalMs: 80, alphaCurveLo: 0.3, alphaCurveHi: 0.7, maskBlurRadius: 4 },
  trasig: { model: 'landscape', temporalMs: 5000, alphaCurveLo: 0.3, alphaCurveHi: 0.7, maskBlurRadius: 4 },
} };

await check('named calibration reaches the constructor, swaps in the landscape model and preflights it', async () => {
  const f = fixture({ query: '?videoMaskCal=liggande', calibrations });
  assert.equal(f.bridge.moduleUrl, normalUrl);
  assert.deepEqual(plain(f.bridge.diagnostics().calibration), { name: 'liggande', state: 'pending', model: null, preset: null });
  const handle = await f.bridge.create(f.track, quality);
  assert.equal(f.counts.calibrationFetches, 1);
  const options = f.constructorOptions[0];
  assert.deepEqual(options.calibration, { temporalMs: 50, alphaCurveLo: 0.3, alphaCurveHi: 0.7, maskBlurRadius: 4 });
  assert.equal(options.assetPaths.tasksVisionFileSet, assetPaths.tasksVisionFileSet);
  assert.equal(options.assetPaths.modelAssetPath, landscapePath);
  assert.ok(f.preflightRequests.some((r) => r.url === landscapePath));
  assert.ok(!f.preflightRequests.some((r) => r.url === assetPaths.modelAssetPath));
  assert.deepEqual(plain(f.bridge.diagnostics().calibration),
    { name: 'liggande', state: 'selected', model: 'landscape', preset: options.calibration });
  await handle.destroy();
  const again = await f.bridge.create(f.track, imageOptions);
  assert.equal(f.counts.calibrationFetches, 1);
  assert.equal(f.constructorOptions[1].assetPaths.modelAssetPath, landscapePath);
  assert.deepEqual(f.constructorOptions[1].calibration, options.calibration);
  await again.destroy();
});

await check('a square calibration keeps the production model and only changes the constants', async () => {
  const f = fixture({ query: '?videoMaskCal=kvadrat-tid80', calibrations });
  const handle = await f.bridge.create(f.track, quality);
  assert.equal(f.constructorOptions[0].assetPaths.modelAssetPath, assetPaths.modelAssetPath);
  assert.equal(f.constructorOptions[0].calibration.temporalMs, 80);
  assert.equal(f.bridge.diagnostics().calibration.model, 'square');
  await handle.destroy();
});

await check('unknown name, invalid values and a missing document all run production without an error', async () => {
  for (const [query, options, state] of [
    ['?videoMaskCal=finns-inte', { calibrations }, 'unknown'],
    ['?videoMaskCal=trasig', { calibrations }, 'invalid'],
    ['?videoMaskCal=liggande', {}, 'unavailable'],
    ['?videoMaskCal=liggande', { calibrations: { schema: 'other', presets: calibrations.presets } }, 'unavailable'],
  ]) {
    const f = fixture({ query, ...options });
    const handle = await f.bridge.create(f.track, quality);
    assert.equal(f.counts.calibrationFetches, 1, query);
    assert.equal('calibration' in f.constructorOptions[0], false, query);
    assert.equal(f.constructorOptions[0].assetPaths.modelAssetPath, assetPaths.modelAssetPath, query);
    assert.equal(f.bridge.diagnostics().calibration.state, state, query);
    assert.equal(f.bridge.diagnostics().calibration.preset, null, query);
    await handle.destroy();
  }
});

await check('malformed or repeated videoMaskCal is ignored and the ordinary page never reads the document', async () => {
  for (const query of ['', '?videoMaskCal=liggande&videoMaskCal=liggande', '?videoMaskCal=Liggande', '?videoMaskCal=../x', '?videoMaskCal=']) {
    const f = fixture({ query, calibrations });
    const handle = await f.bridge.create(f.track, quality);
    assert.equal(f.counts.calibrationFetches, 0, query);
    assert.equal('calibration' in f.constructorOptions[0], false, query);
    assert.deepEqual(plain(f.bridge.diagnostics().calibration), { name: null, state: 'not_requested', model: null, preset: null }, query);
    await handle.destroy();
  }
});

await check('the local trial ignores a calibration; the 009 route accepts one', async () => {
  const local = fixture({ query: '?videoMaskTest=local-2026-10-19&videoMaskCal=liggande', calibrations });
  assert.equal(local.bridge.moduleUrl, localUrl);
  const setup = local.bridge.openLocalSetup();
  await tick();
  local.prepareLocal();
  local.closeSetup();
  await setup;
  const handle = await local.bridge.create(local.track, quality);
  assert.equal(local.counts.calibrationFetches, 0);
  assert.equal('calibration' in local.constructorOptions[0], false);
  await handle.destroy();
  const stable = fixture({ query: '?videoMaskTest=009&videoMaskCal=liggande', calibrations });
  assert.equal(stable.bridge.moduleUrl, stableTrialUrl);
  const trial = await stable.bridge.create(stable.track, quality);
  assert.equal(stable.constructorOptions[0].assetPaths.modelAssetPath, landscapePath);
  await trial.destroy();
});

console.log(JSON.stringify({ passed, failed: 0,
  switchOperationCounts: { constructor: 0, init: 0, destroy: 0, hiddenSourceDispose: 0 },
  numericProductionTiming: 'VE4: requires runtime measurement',
}));
