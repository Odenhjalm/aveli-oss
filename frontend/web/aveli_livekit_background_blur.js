(function () {
  'use strict';

  var MODULE_URL = '/vendor/livekit_track_processors_0.8.2.aveli.9afe06c1.js';
  var localMaskTrialEnabled = false;
  var LOCAL_MASK_MODULE_URL = '/video-mask-local/processor.js';
  var STABLE_TRIAL_MODULE_URL = '/vendor/livekit_track_processors_0.8.2.aveli.9afe06c1.js';
  var stableTrialEnabled = false;
  try {
    var maskTrialValues = new URLSearchParams(window.location.search).getAll('videoMaskTest');
    localMaskTrialEnabled = maskTrialValues.length === 1 && maskTrialValues[0] === 'local-2026-10-19';
    stableTrialEnabled = maskTrialValues.length === 1 && maskTrialValues[0] === '009';
  } catch (_) {}
  var CALIBRATIONS_URL = '/video-effects/calibrations.json';
  var CALIBRATIONS_SCHEMA = 'aveli-background-calibrations/1';
  var calibrationName = null;
  try {
    var calibrationValues = new URLSearchParams(window.location.search).getAll('videoMaskCal');
    if (calibrationValues.length === 1 && /^[a-z0-9-]{1,40}$/.test(calibrationValues[0])) calibrationName = calibrationValues[0];
  } catch (_) {}
  var calibrationState = { name: calibrationName, state: calibrationName ? 'pending' : 'not_requested', model: null, preset: null };
  var calibrationPromise = null;
  var localModule = null, localPreferred = false, localSetupOpening = false;
  var AUTOMATIC_MASK_MODULE_URL = '/video-mask-auto/processor.js';
  var AUTOMATIC_MASK_VERSION = 'rf-memory-web-v1';
  var automaticModule = null, automaticGrant = null, automaticPreparation = 0;
  var processorLeases = 0;
  var moduleEntries = Object.create(null);

  function validAutomaticGrant(grant) {
    return !!grant && grant.candidateVersion === AUTOMATIC_MASK_VERSION &&
      typeof grant.classroomId === 'string' && grant.classroomId.length > 0 &&
      Number.isSafeInteger(grant.expiresAtMs) && grant.expiresAtMs > Date.now() &&
      grant.expiresAtMs <= Date.now() + 300000;
  }

  function matchesAutomaticGrant(grant) {
    return validAutomaticGrant(grant) && automaticGrant &&
      automaticGrant.candidateVersion === grant.candidateVersion &&
      automaticGrant.classroomId === grant.classroomId &&
      automaticGrant.expiresAtMs === grant.expiresAtMs;
  }

  async function prepareAutomaticMaskTrial(grant) {
    if (!validAutomaticGrant(grant)) throw new Error('automatic_mask_authority_expired');
    var operation = ++automaticPreparation;
    automaticGrant = null;
    automaticModule = await loadModule(AUTOMATIC_MASK_MODULE_URL);
    if (operation !== automaticPreparation) throw new Error('automatic_mask_cancelled');
    await automaticModule.prepare(grant);
    if (operation !== automaticPreparation) throw new Error('automatic_mask_cancelled');
    if (!validAutomaticGrant(grant)) {
      automaticModule.cancelPreparation();
      throw new Error('automatic_mask_cancelled');
    }
    automaticGrant = Object.freeze({ candidateVersion: grant.candidateVersion,
      classroomId: grant.classroomId, expiresAtMs: grant.expiresAtMs });
  }

  function cancelAutomaticMaskPreparation() {
    automaticPreparation++; automaticGrant = null;
    if (automaticModule) automaticModule.cancelPreparation();
  }

  function revokeAutomaticMaskTrial() {
    cancelAutomaticMaskPreparation();
    if (automaticModule) automaticModule.revoke();
  }

  function processorRoute(options) {
    if (options && options.automaticMaskTrial != null) {
      if (!matchesAutomaticGrant(options.automaticMaskTrial)) {
        throw new Error('automatic_mask_preparation_required');
      }
      return { local: false, automatic: true, url: AUTOMATIC_MASK_MODULE_URL };
    }
    var local = localMaskTrialEnabled || (!stableTrialEnabled && localPreferred);
    return { local: local, url: local ? LOCAL_MASK_MODULE_URL : stableTrialEnabled ? STABLE_TRIAL_MODULE_URL : MODULE_URL };
  }

  function localSetupIsOpen() {
    return localSetupOpening || !!document.getElementById('local-mask-setup');
  }

  function localSetupStatus() {
    var surface = browserSupportDiagnostics();
    var state = localModule && typeof localModule.localSetupState === 'function'
      ? localModule.localSetupState() : { prepared: false, device: null };
    var supported = !stableTrialEnabled && surface.supported &&
      surface.checks.canvasFallback && typeof WebSocket !== 'undefined';
    var busy = processorLeases > 0 || localSetupIsOpen();
    return {
      supported: !!supported,
      prepared: !!state.prepared,
      selected: processorRoute().local,
      busy: busy,
      device: state.device || null,
      reasonCode: stableTrialEnabled ? 'local_setup_trial_active'
        : !supported ? 'local_setup_unsupported'
        : busy ? 'local_setup_busy'
        : state.prepared ? 'local_setup_ready'
        : processorRoute().local ? 'local_setup_reprepare_required' : 'local_setup_not_prepared',
    };
  }

  async function openLocalSetup() {
    var status = localSetupStatus();
    if (!status.supported || status.busy) {
      var error = new Error(status.busy
        ? 'Stäng av kameran innan du förbereder den lokala bakgrundseffekten.'
        : 'Lokal bakgrundseffekt kan inte förberedas i den här vyn.');
      error.name = status.busy ? 'local_setup_busy' : status.reasonCode;
      throw error;
    }
    localSetupOpening = true;
    var importTimer;
    try {
      localModule = await Promise.race([
        loadModule(LOCAL_MASK_MODULE_URL),
        new Promise(function (_, reject) {
          importTimer = setTimeout(function () {
            reject(Object.assign(new Error('Förberedelsen svarade inte i tid. Försök igen.'), { name: 'local_setup_timeout' }));
          }, 15000);
        }),
      ]);
      clearTimeout(importTimer);
      await new Promise(function (resolve, reject) {
        Promise.resolve(localModule.openSetup({
          production: !localMaskTrialEnabled,
          onClose: resolve,
          onPrepared: function () {
            if (localModule.localSetupState().prepared) {
              localPreferred = true;
              updateDiagnostics();
            }
          },
        })).catch(reject);
      });
    } finally {
      clearTimeout(importTimer);
      localSetupOpening = false;
      updateDiagnostics();
    }
  }

  function calibrationNoticeText() {
    var label = 'Kalibrering för bakgrund · ' + calibrationState.name;
    switch (calibrationState.state) {
      case 'selected': return label + (calibrationState.model === 'landscape' ? ' · liggande modell' : ' · kvadratisk modell');
      case 'pending': return label + ' · läser in';
      case 'unknown': return label + ' · okänt namn, produktion körs';
      case 'invalid': return label + ' · ogiltiga värden, produktion körs';
      default: return label + ' · filen saknas, produktion körs';
    }
  }
  function updateMaskTrialNotice() {
    try {
      var notice = typeof document !== 'undefined' && document.getElementById ? document.getElementById('aveli-mask-trial') : null;
      if (notice && calibrationName && !localMaskTrialEnabled) notice.textContent = calibrationNoticeText();
    } catch (_) {}
  }
  function showMaskTrialNotice() {
    if ((!localMaskTrialEnabled && !stableTrialEnabled && !calibrationName) || !document.body || document.getElementById('aveli-mask-trial')) return;
    var notice = document.createElement('div');
    notice.id = 'aveli-mask-trial';
    notice.setAttribute('role', 'status');
    notice.textContent = calibrationName && !localMaskTrialEnabled ? calibrationNoticeText()
      : stableTrialEnabled ? 'Testläge för bakgrund · stabilare kant (009)' : 'Testläge för bakgrund · experimentell';
    notice.style.cssText = 'position:fixed;top:8px;left:50%;transform:translateX(-50%);' +
      'z-index:2147483647;max-width:90vw;padding:6px 12px;border-radius:8px;' +
      'background:#332600;color:#fff0bd;font:13px/1.4 system-ui,sans-serif;' +
      'text-align:center;pointer-events:none;';
    document.body.appendChild(notice);
    if (localMaskTrialEnabled) {
      notice.style.pointerEvents = 'auto';
      notice.textContent = 'Lokalt liveprov · ';
      var prepare = document.createElement('button');
      prepare.textContent = 'Förbered liveprov';
      prepare.type = 'button';
      prepare.onclick = function () {
        openLocalSetup()
          .catch(function (error) { prepare.textContent = error.message || 'Kunde inte öppna förberedelsen'; });
      };
      notice.appendChild(prepare);
      document.addEventListener('aveli-local-mask-ready', function () { prepare.textContent = 'Markering klar · förbered igen'; });
    }
  }
  if (localMaskTrialEnabled || stableTrialEnabled || calibrationName) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', showMaskTrialNotice, { once: true });
    } else {
      showMaskTrialNotice();
    }
  }
  var MEDIAPIPE_ASSET_PATHS = {
    tasksVisionFileSet: '/vendor/mediapipe/tasks-vision-0.10.14/wasm',
    modelAssetPath:
      '/vendor/mediapipe/selfie_segmenter/selfie_segmenter_float16_191ac9529ae5.tflite',
  };
  var MEDIAPIPE_LANDSCAPE_MODEL_PATH =
    '/vendor/mediapipe/selfie_segmenter/selfie_segmenter_landscape_float16_490e9ea73431.tflite';
  function validCalibrationPreset(preset) {
    if (!preset || typeof preset !== 'object') return false;
    var within = function (value, low, high) {
      return typeof value === 'number' && isFinite(value) && value >= low && value <= high;
    };
    return (preset.model === 'square' || preset.model === 'landscape') &&
      within(preset.temporalMs, 0, 1000) &&
      within(preset.alphaCurveLo, 0, 1) && within(preset.alphaCurveHi, 0, 1) &&
      preset.alphaCurveLo < preset.alphaCurveHi &&
      Number.isInteger(preset.maskBlurRadius) && within(preset.maskBlurRadius, 0, 32);
  }
  function loadCalibration() {
    if (!calibrationName) return Promise.resolve(null);
    if (calibrationPromise) return calibrationPromise;
    calibrationPromise = (async function () {
      try {
        var response = await fetch(CALIBRATIONS_URL, { cache: 'no-store' });
        if (!response || !response.ok) throw new Error('unavailable');
        var document = await response.json();
        if (!document || document.schema !== CALIBRATIONS_SCHEMA || !document.presets) throw new Error('unavailable');
        var preset = Object.prototype.hasOwnProperty.call(document.presets, calibrationName) ? document.presets[calibrationName] : null;
        if (!preset) { calibrationState.state = 'unknown'; return null; }
        if (!validCalibrationPreset(preset)) { calibrationState.state = 'invalid'; return null; }
        calibrationState.state = 'selected';
        calibrationState.model = preset.model;
        calibrationState.preset = {
          temporalMs: preset.temporalMs, alphaCurveLo: preset.alphaCurveLo,
          alphaCurveHi: preset.alphaCurveHi, maskBlurRadius: preset.maskBlurRadius,
        };
        return { model: preset.model, calibration: calibrationState.preset };
      } catch (_) {
        calibrationState.state = 'unavailable';
        return null;
      } finally {
        updateMaskTrialNotice();
      }
    })();
    return calibrationPromise;
  }
  function calibrationDiagnostics() {
    return { name: calibrationState.name, state: calibrationState.state, model: calibrationState.model,
      preset: calibrationState.preset ? Object.assign({}, calibrationState.preset) : null };
  }
  var DEFAULT_BLUR_RADIUS = 10;
  var DEFAULT_MAX_FRAMES_PER_SECOND = 24;
  function moduleDiagnostics(url) {
    return moduleEntries[url] ? moduleEntries[url].diagnostics : { state: 'not_requested', durationMs: null };
  }
  var lastPrewarmDiagnostics = {
    state: 'not_requested',
    durationMs: null,
    reasonCode: 'teacher_presence_prewarm.not_requested',
  };
  var lastCreateDiagnostics = null;

  function nowMs() {
    try {
      if (typeof performance !== 'undefined' && performance.now) {
        return performance.now();
      }
    } catch (_) {}
    return Date.now();
  }

  function elapsedMs(startedAt) {
    return Math.max(0, Math.round(nowMs() - startedAt));
  }

  function failureName(error) {
    try {
      if (error && error.name) return String(error.name);
      if (error && error.constructor && error.constructor.name) {
        return String(error.constructor.name);
      }
    } catch (_) {}
    return 'Error';
  }

  function browserSupportDiagnostics(route) {
    route = route || processorRoute();
    try {
      var hasModernTrackProcessor =
        typeof MediaStreamTrackProcessor !== 'undefined' &&
        typeof MediaStreamTrackGenerator !== 'undefined';
      var hasCanvasFallback =
        typeof HTMLCanvasElement !== 'undefined' &&
        typeof VideoFrame !== 'undefined' &&
        !!HTMLCanvasElement.prototype.captureStream;
      var processorPath = hasModernTrackProcessor
        ? 'media_stream_track_processor'
        : hasCanvasFallback
        ? 'canvas_capture_stream'
        : 'unsupported';
      if (route.local && hasCanvasFallback) processorPath = 'local_canvas_capture_stream';
      var checks = {
        window: typeof window !== 'undefined',
        document: typeof document !== 'undefined',
        mediaStream: typeof MediaStream !== 'undefined',
        htmlVideoElement: typeof HTMLVideoElement !== 'undefined',
        webAssembly: typeof WebAssembly !== 'undefined',
        modernTrackProcessor: hasModernTrackProcessor,
        canvasFallback: hasCanvasFallback,
      };
      var supported =
        checks.window &&
        checks.document &&
        checks.mediaStream &&
        checks.htmlVideoElement &&
        checks.webAssembly &&
        (route.local ? checks.canvasFallback : checks.modernTrackProcessor || checks.canvasFallback);
      return {
        supported: supported,
        reasonCode: supported
          ? 'video_processing_capability.web_bridge_supported'
          : 'video_processing_capability.web_browser_surface_unsupported',
        processorPath: processorPath,
        moduleUrl: route.url,
        maskTrial: localMaskTrialEnabled ? 'local-2026-10-19' : stableTrialEnabled ? '009' : null,
        calibration: calibrationDiagnostics(),
        assetPathsSelfHosted: true,
        assetPaths: route.local ? null : MEDIAPIPE_ASSET_PATHS,
        moduleLoad: moduleDiagnostics(route.url),
        prewarm: lastPrewarmDiagnostics,
        lastCreate: lastCreateDiagnostics,
        checks: checks,
      };
    } catch (_) {
      return {
        supported: false,
        reasonCode:
          'video_processing_capability.web_browser_surface_probe_failed',
        checks: {},
      };
    }
  }

  function supportsBrowserSurface() {
    return browserSupportDiagnostics().supported;
  }

  function updateDiagnostics() {
    try {
      window.__AveliLiveKitBackgroundBlurDiagnostics =
        browserSupportDiagnostics();
    } catch (_) {}
  }

  function diagnosticsJson() {
    try {
      return JSON.stringify(browserSupportDiagnostics());
    } catch (_) {
      return JSON.stringify({
        supported: false,
        reasonCode: 'video_processing_capability.web_diagnostics_failed',
        processorPath: 'unknown',
        checks: {},
      });
    }
  }

  function loadModule(url) {
    var entry = moduleEntries[url];
    if (!entry || !entry.promise) {
      var startedAt = nowMs();
      var moduleAssetPreflight = null;
      entry = moduleEntries[url] = {
        diagnostics: { state: 'loading', durationMs: null },
        promise: null,
      };
      entry.promise = preflightAsset(url).then(function (result) {
        moduleAssetPreflight = result;
        if (!result.ok) {
          var error = new Error(
            'Self-hosted processor module unavailable: ' + result.url +
            ' -> ' + result.status + ' ' +
            (result.contentType || result.transportFailure || 'no response')
          );
          error.name = ASSET_PREFLIGHT_FAILURE_NAME;
          error.assetPreflight = {
            state: 'failed', durationMs: result.durationMs, module: result,
          };
          throw error;
        }
        return import(url);
      }).then(
        function (module) {
          entry.diagnostics = {
            state: 'loaded',
            durationMs: elapsedMs(startedAt),
            assetPreflight: moduleAssetPreflight,
          };
          return module;
        },
        function (error) {
          var canRetry = !!moduleAssetPreflight && !moduleAssetPreflight.ok;
          var importFailureName = canRetry ? null : failureName(error);
          if (canRetry) {
            entry.promise = null;
          } else {
            error = new Error('module_reload_required');
            error.name = 'module_reload_required';
          }
          entry.diagnostics = {
            state: 'failed',
            durationMs: elapsedMs(startedAt),
            failureName: failureName(error),
            recovery: canRetry ? 'retry' : 'reload',
            importFailureName: importFailureName,
            assetPreflight: moduleAssetPreflight,
          };
          throw error;
        }
      );
    }
    return entry.promise;
  }

  async function prewarmModule() {
    var startedAt = nowMs();
    var route = processorRoute();
    var supportDiagnostics = browserSupportDiagnostics(route);
    if (!supportDiagnostics.supported) {
      lastPrewarmDiagnostics = {
        state: 'unsupported',
        durationMs: elapsedMs(startedAt),
        reasonCode: supportDiagnostics.reasonCode,
        processorPath: supportDiagnostics.processorPath,
      };
      updateDiagnostics();
      return lastPrewarmDiagnostics;
    }
    try {
      await loadModule(route.url);
      lastPrewarmDiagnostics = {
        state: 'ready',
        durationMs: elapsedMs(startedAt),
        reasonCode: 'teacher_presence_prewarm.module_ready',
        processorPath: supportDiagnostics.processorPath,
        moduleLoadState: moduleDiagnostics(route.url).state,
        moduleLoadDurationMs: moduleDiagnostics(route.url).durationMs,
      };
      updateDiagnostics();
      return lastPrewarmDiagnostics;
    } catch (error) {
      lastPrewarmDiagnostics = {
        state: 'failed',
        durationMs: elapsedMs(startedAt),
        reasonCode: 'teacher_presence_prewarm.module_failed',
        processorPath: supportDiagnostics.processorPath,
        moduleLoadState: moduleDiagnostics(route.url).state,
        moduleLoadDurationMs: moduleDiagnostics(route.url).durationMs,
        failureName: failureName(error),
      };
      updateDiagnostics();
      return lastPrewarmDiagnostics;
    }
  }

  function createSourceElement(track) {
    var stream = new MediaStream([track]);
    var video = document.createElement('video');
    video.muted = true;
    video.autoplay = true;
    video.playsInline = true;
    video.style.position = 'fixed';
    video.style.left = '-10000px';
    video.style.top = '-10000px';
    video.style.width = '1px';
    video.style.height = '1px';
    video.style.opacity = '0';
    video.srcObject = stream;
    document.body.appendChild(video);
    var ready = Promise.resolve()
      .then(function () {
        return video.play();
      })
      .catch(function () {});
    return {
      video: video,
      ready: ready,
      dispose: function () {
        try {
          video.pause();
        } catch (_) {}
        try {
          video.srcObject = null;
        } catch (_) {}
        try {
          video.remove();
        } catch (_) {}
      },
    };
  }

  var ASSET_PREFLIGHT_FAILURE_NAME = 'self_hosted_asset_unavailable';

  async function preflightAsset(url, signal) {
    var startedAt = nowMs();
    var response = null;
    var transportError = null;
    try {
      response = await fetch(url, { method: 'HEAD', signal: signal });
    } catch (error) {
      transportError = error;
    }
    if ((!signal || !signal.aborted) && (!response || response.status === 405 || response.status === 501)) {
      try {
        response = await fetch(url, { headers: { Range: 'bytes=0-0' }, signal: signal });
        transportError = null;
      } catch (error) {
        transportError = error;
        response = null;
      }
    }
    var status = response ? Number(response.status) : 0;
    var contentType = '';
    try {
      contentType = String(
        (response && response.headers && response.headers.get('content-type')) || ''
      ).toLowerCase();
    } catch (_) {}
    var ok =
      !!response &&
      status >= 200 &&
      status <= 299 &&
      contentType.indexOf('text/html') !== 0;
    return {
      url: url,
      status: status,
      contentType: contentType,
      ok: ok,
      durationMs: elapsedMs(startedAt),
      transportFailure: transportError ? failureName(transportError) : null,
    };
  }

  async function assetPreflight(paths, signal) {
    var startedAt = nowMs();
    if (typeof fetch !== 'function') {
      var noFetch = new Error('Asset preflight is impossible without fetch.');
      noFetch.name = ASSET_PREFLIGHT_FAILURE_NAME;
      throw noFetch;
    }
    var results = await Promise.all([
      preflightAsset(paths.modelAssetPath, signal),
      preflightAsset(paths.tasksVisionFileSet + '/vision_wasm_internal.js', signal),
    ]);
    var summary = {
      state: results[0].ok && results[1].ok ? 'passed' : 'failed',
      durationMs: elapsedMs(startedAt),
      model: results[0],
      fileset: results[1],
    };
    if (summary.state !== 'passed') {
      var failed = results.filter(function (r) { return !r.ok; });
      var error = new Error(
        'Self-hosted MediaPipe asset unavailable: ' +
        failed.map(function (r) {
          return r.url + ' -> ' + r.status + ' ' + (r.contentType || r.transportFailure || 'no response');
        }).join('; ')
      );
      error.name = ASSET_PREFLIGHT_FAILURE_NAME;
      error.assetPreflight = summary;
      throw error;
    }
    return summary;
  }

  function effectOptions(options, defaultMode) {
    options = options || {};
    var mode = options.mode || defaultMode;
    var result = {
      mode: mode,
      maxFps: Number(
        options.maxFramesPerSecond || DEFAULT_MAX_FRAMES_PER_SECOND
      ),
    };
    if (validAutomaticGrant(options.automaticMaskTrial)) {
      result.automaticMaskTrial = options.automaticMaskTrial;
    }
    switch (mode) {
      case 'background-blur':
        result.blurRadius = Number(options.blurRadius || DEFAULT_BLUR_RADIUS);
        break;
      case 'virtual-background':
        result.imagePath = String(options.imageUrl || '').trim();
        if (!result.imagePath) {
          throw new Error(
            'Background image replacement requires a loadable image URL.'
          );
        }
        break;
      case 'disabled':
        break;
      default:
        throw new Error('Unsupported background processor mode: ' + mode);
    }
    return result;
  }

  function createObservationOwner(options, defaultMode) {
    var callback = options && options.onObservation;
    var generation = null, mode = defaultMode, closed = false, failed = false;
    function emit(kind, stage, reasonCode, snapshot) {
      if (closed || !generation || typeof callback !== 'function') return;
      if (kind === 'frame' && failed) return;
      if (kind === 'error') { if (failed) return; failed = true; }
      var occurredAt = snapshot && snapshot.occurredAtMs;
      var event = Object.freeze({ kind: kind, stage: stage, reasonCode: reasonCode || null,
        configurationGeneration: generation, mode: mode,
        ageMs: typeof occurredAt === 'number' ? Math.max(0, nowMs() - occurredAt) : 0,
        frameSequence: snapshot ? snapshot.frameSequence : null,
        maskSequence: snapshot ? snapshot.maskSequence : null });
      try { callback(event); } catch (_) {}
    }
    return {
      begin: function (next, stage) {
        generation = Number.isSafeInteger(next && next.observationGeneration) && next.observationGeneration > 0
          ? next.observationGeneration : null;
        mode = next && next.mode || defaultMode; failed = false;
        emit('starting', stage, null);
      },
      attach: function (next) {
        if (!generation || typeof callback !== 'function') return;
        next.observationGeneration = generation;
        next.onProcessingObservation = function (event) {
          if (!event || event.configurationGeneration !== generation || event.mode !== mode) return;
          if (event.kind === 'frame') emit('frame', 'output', null, event);
          else if (event.kind === 'error' && ['segmentation', 'composite', 'output'].includes(event.stage) &&
            ['segmentation_failed', 'composite_failed', 'output_failed'].includes(event.reasonCode)) {
            emit('error', event.stage, event.reasonCode, event);
          }
        };
      },
      error: function (stage, error) {
        var name = failureName(error);
        var reason = name === 'effect_start_timeout' ? name : name === 'module_reload_required' ? name
          : name === 'AbortError' ? 'cancelled'
          : name.indexOf('aveli_background_image_') === 0 ? 'image_load_failed'
          : stage === 'module' ? 'module_load_failed' : stage === 'assets' ? 'assets_unavailable'
          : stage === 'source' ? 'source_unavailable' : 'processor_init_failed';
        emit('error', stage, reason);
      },
      ended: function (reason) { emit('ended', 'lifecycle', reason); },
      close: function () { if (closed) return; emit('invalidated', 'lifecycle', 'disposed'); closed = true; },
      silence: function () { closed = true; },
    };
  }

  function createEffectsHandle(processor, source, initialOptions, observation, rawTrack, releaseLease) {
    var processedTrack = processor.processedTrack;
    var currentMode = initialOptions.mode;
    var switchQueue = Promise.resolve();
    var destroyed = false;
    var destroyPromise = null, sourceDisposed = false;
    var sourceEnded = function () { observation.ended('source_ended'); };
    var outputEnded = function () { observation.ended('output_ended'); };
    if (rawTrack.addEventListener) rawTrack.addEventListener('ended', sourceEnded);
    if (processedTrack.addEventListener) processedTrack.addEventListener('ended', outputEnded);
    return {
      processedTrack: processedTrack,
      get mode() { return currentMode; },
      switchTo: function (options) {
        if (destroyed) return Promise.reject(new Error('Background processor is destroyed.'));
        var operation = switchQueue.then(async function () {
          if (destroyed) throw new Error('Background processor is destroyed.');
          var nextOptions = effectOptions(options, currentMode);
          observation.begin(options, 'processorInit');
          observation.attach(nextOptions);
          try {
            if (nextOptions.maxFps !== initialOptions.maxFps) throw new Error('Background processor frame rate cannot change.');
            if (typeof processor.switchTo !== 'function') throw new Error('LiveKit background processor cannot switch modes.');
            await processor.switchTo(nextOptions);
            if (processor.processedTrack !== processedTrack) throw new Error('Background processor changed processed track identity.');
            currentMode = nextOptions.mode;
          } catch (error) { observation.error('processorInit', error); throw error; }
        });
        switchQueue = operation.catch(function () {});
        return operation;
      },
      destroy: function () {
        if (!destroyPromise) {
          destroyed = true;
          observation.close();
          if (rawTrack.removeEventListener) rawTrack.removeEventListener('ended', sourceEnded);
          if (processedTrack.removeEventListener) processedTrack.removeEventListener('ended', outputEnded);
          if (processor.transformer && processor.transformer.cancelImageLoad) processor.transformer.cancelImageLoad();
          if (processor.transformer && processor.transformer.cancelObservationWaits) processor.transformer.cancelObservationWaits();
          destroyPromise = switchQueue.then(async function () {
            try {
              await processor.destroy();
              releaseLease();
            } finally { if (!sourceDisposed) { sourceDisposed = true; source.dispose(); } }
          });
          destroyPromise.catch(function () { destroyPromise = null; });
        }
        return destroyPromise;
      },
    };
  }

  function createEffectsProcessor(track, options, defaultMode) {
    var createStartedAt = nowMs();
    var route = processorRoute(options);
    var setupBlocked = localSetupIsOpen();
    var leaseHeld = !setupBlocked;
    if (leaseHeld) processorLeases++;
    function releaseLease() {
      if (!leaseHeld) return;
      leaseHeld = false;
      processorLeases--;
    }
    var moduleWasAlreadyLoaded = moduleDiagnostics(route.url).state === 'loaded';
    var hiddenVideoReadyDurationMs = null;
    var processorInitDurationMs = null;
    var legacyConstructorUsed = false;
    var supportDiagnostics = browserSupportDiagnostics(route);
    var source = null;
    var processor = null;
    var processorOptions = null;
    var assetPreflightDiagnostics = { state: 'not_run' };
    var firstCompositeState = 'not_required';
    var resolveFirstComposite, rejectFirstComposite;
    var firstComposite = new Promise(function (resolve, reject) {
      resolveFirstComposite = resolve; rejectFirstComposite = reject;
    });
    firstComposite.catch(function () {});

    var stage = 'module';
    var observation = createObservationOwner(options, defaultMode);
    observation.begin(options, stage);
    var controller = new AbortController();
    var settled = false, cancelled = false, nativeInitPending = false;
    var sourceDisposed = false, cleanupFailure = null;
    var resolveCreate, rejectCreate, resolveCleanup, rejectCleanup, cleanupPromise = null;
    var resolveNativeInit;
    var nativeInitSettled = new Promise(function (resolve) { resolveNativeInit = resolve; });
    var result = new Promise(function (resolve, reject) { resolveCreate = resolve; rejectCreate = reject; });
    result.cleanup = new Promise(function (resolve, reject) { resolveCleanup = resolve; rejectCleanup = reject; });
    result.cleanup.catch(function () {});
    function cleanupNative() {
      controller.abort();
      if (source && !sourceDisposed) { sourceDisposed = true; source.dispose(); }
      if (!cleanupPromise) {
        cleanupPromise = Promise.resolve().then(function () { return processor ? processor.destroy() : undefined; });
        cleanupPromise.catch(function (error) { cleanupFailure = error; });
      }
      return cleanupPromise;
    }
    function cleanup() {
      var pendingNative = nativeInitPending ? nativeInitSettled : Promise.resolve();
      var destruction = cleanupNative();
      Promise.all([destruction, pendingNative]).then(function () {
        releaseLease();
        resolveCleanup();
      }, rejectCleanup);
    }
    result.retryCleanup = function () {
      return (nativeInitPending ? nativeInitSettled : Promise.resolve()).then(function () {
        if (cleanupFailure) { cleanupPromise = null; cleanupFailure = null; }
        return cleanupNative().then(releaseLease);
      });
    };
    function fail(error) {
      if (settled) return;
      settled = true; cancelled = true; clearTimeout(timer);
      if (firstCompositeState === 'waiting') firstCompositeState = 'failed';
      rejectFirstComposite(error);
      recordCreate('failure', error);
      observation.error(stage, error); // synchronously BEFORE cleanup
      observation.silence();
      cleanup(); rejectCreate(error);
    }
    function requireCurrent() {
      if (cancelled) throw Object.assign(new Error('Cancelled effect start'), { name: 'AbortError' });
      if (nowMs() - createStartedAt >= 15000) {
        throw Object.assign(new Error('Effect start deadline exceeded'), { name: 'effect_start_timeout' });
      }
    }
    result.cancel = function () { fail(Object.assign(new Error('Cancelled effect start'), { name: 'AbortError' })); };
    var timer = setTimeout(function () {
      fail(Object.assign(new Error('Effect start deadline exceeded'), { name: 'effect_start_timeout' }));
    }, 15000);

    function recordCreate(outcome, error) {
      var requestedMode = processorOptions ? processorOptions.mode : defaultMode;
      lastCreateDiagnostics = {
        mode: requestedMode === 'background-blur'
          ? 'blur'
          : requestedMode === 'virtual-background' ? 'image' : 'disabled',
        outcome: outcome,
        durationMs: elapsedMs(createStartedAt),
        moduleUrl: route.url,
        moduleLoadState: moduleDiagnostics(route.url).state,
        moduleLoadDurationMs: moduleDiagnostics(route.url).durationMs,
        moduleWasAlreadyLoaded: moduleWasAlreadyLoaded,
        hiddenVideoReadyDurationMs: hiddenVideoReadyDurationMs,
        processorInitDurationMs: processorInitDurationMs,
        processorPath: supportDiagnostics.processorPath,
        canvasFallbackUsed:
          supportDiagnostics.processorPath === 'canvas_capture_stream',
        legacyConstructorUsed: legacyConstructorUsed,
        assetPathsSelfHosted: true,
        assetPreflight: assetPreflightDiagnostics,
        rawFirstFramePolicy: route.local ? 'processed_before_return'
          : legacyConstructorUsed ? 'legacy_unverified'
          : requestedMode === 'disabled' ? 'disabled_passthrough' : 'composite_before_return',
        rawFirstFrameReason: route.local ? 'local_canvas_first_processed_frame'
          : legacyConstructorUsed ? 'legacy_constructor_has_no_output_observation'
          : requestedMode === 'disabled' ? 'effect_not_requested' : 'generation_bound_composite_enqueued',
        firstCompositeState: firstCompositeState,
      };
      if (error) { lastCreateDiagnostics.failureName = failureName(error); lastCreateDiagnostics.failureStage = stage; }
      updateDiagnostics();
    }

    (async function () {
    try {
      requireCurrent();
      if (setupBlocked) {
        throw Object.assign(new Error('Stäng förberedelsen innan du startar kamerans bakgrundseffekt.'), { name: 'local_setup_busy' });
      }
      if (!supportDiagnostics.supported) {
        throw new Error('Background processing is unsupported in this browser.');
      }
      if (!track || track.kind !== 'video') {
        throw new Error('Background processing requires a video MediaStreamTrack.');
      }
      processorOptions = effectOptions(options, defaultMode);
      var module = await loadModule(route.url);
      requireCurrent();
      if (
        typeof module.supportsBackgroundProcessors === 'function' &&
        !module.supportsBackgroundProcessors()
      ) {
        throw new Error('LiveKit background processors are unsupported.');
      }
      processorOptions.assetPaths = {
        tasksVisionFileSet: MEDIAPIPE_ASSET_PATHS.tasksVisionFileSet,
        modelAssetPath: MEDIAPIPE_ASSET_PATHS.modelAssetPath,
      };
      if (!route.local && !route.automatic) {
        var selectedCalibration = await loadCalibration();
        requireCurrent();
        if (selectedCalibration) {
          processorOptions.calibration = Object.assign({}, selectedCalibration.calibration);
          if (selectedCalibration.model === 'landscape') {
            processorOptions.assetPaths.modelAssetPath = MEDIAPIPE_LANDSCAPE_MODEL_PATH;
          }
        }
      }
      try {
        stage = 'assets';
        assetPreflightDiagnostics = route.automatic
          ? { state: 'prepared_hash_verified', module: route.url }
          : route.local
          ? { state: 'local_motor', module: route.url }
          : await assetPreflight(processorOptions.assetPaths, controller.signal);
        requireCurrent();
      } catch (preflightError) {
        if (preflightError && preflightError.assetPreflight) {
          assetPreflightDiagnostics = preflightError.assetPreflight;
        } else {
          assetPreflightDiagnostics = { state: 'failed', durationMs: null };
        }
        throw preflightError;
      }
      observation.attach(processorOptions);
      stage = 'processorInit';
      if (typeof module.BackgroundProcessor === 'function') {
        if (!route.local && processorOptions.mode !== 'disabled') {
          firstCompositeState = 'waiting';
          var firstGeneration = processorOptions.observationGeneration || 1;
          var firstMode = processorOptions.mode;
          var forwardObservation = processorOptions.onProcessingObservation;
          processorOptions.observationGeneration = firstGeneration;
          processorOptions.onProcessingObservation = function (event) {
            if (typeof forwardObservation === 'function') forwardObservation(event);
            if (cancelled || firstCompositeState !== 'waiting' || !event ||
                event.configurationGeneration !== firstGeneration || event.mode !== firstMode) return;
            if (event.kind === 'frame' && event.stage === 'output' &&
                Number.isSafeInteger(event.frameSequence) && event.frameSequence > 0 &&
                Number.isSafeInteger(event.maskSequence) && event.maskSequence > 0) {
              firstCompositeState = 'enqueued'; resolveFirstComposite();
            } else if (event.kind === 'error' &&
                ['segmentation', 'composite', 'output'].includes(event.stage)) {
              firstCompositeState = 'failed';
              rejectFirstComposite(Object.assign(new Error('Bakgrundseffektens första bild kunde inte skapas.'),
                { name: 'effect_first_composite_failed' }));
            }
          };
        }
        processor = module.BackgroundProcessor(processorOptions);
      } else if (
        options && options.allowLegacyConstructor === true &&
        processorOptions.mode === 'virtual-background' &&
        typeof module.VirtualBackground === 'function'
      ) {
        legacyConstructorUsed = true;
        processor = module.VirtualBackground(
          processorOptions.imagePath,
          undefined,
          undefined,
          { maxFps: processorOptions.maxFps }
        );
      } else {
        throw new Error(
          'LiveKit BackgroundProcessor is unavailable; expected captured ' +
          '@livekit/track-processors@0.8.2 (rebuilt) at ' + route.url +
          '; module version: ' + String(module.version || 'unknown')
        );
      }
      stage = 'source';
      source = createSourceElement(track);
      var hiddenVideoStartedAt = nowMs();
      await source.ready;
      requireCurrent();
      hiddenVideoReadyDurationMs = elapsedMs(hiddenVideoStartedAt);
      stage = 'processorInit';
      var processorInitStartedAt = nowMs();
      nativeInitPending = true;
      try { await processor.init({ track: track, element: source.video }); }
      finally { nativeInitPending = false; resolveNativeInit(); }
      requireCurrent();
      processorInitDurationMs = elapsedMs(processorInitStartedAt);
      if (!processor.processedTrack) {
        throw new Error('Background processor did not create a processed track.');
      }
      if (firstCompositeState !== 'not_required') await firstComposite;
      requireCurrent();
      recordCreate('success');
      settled = true; clearTimeout(timer);
      resolveCreate(createEffectsHandle(processor, source, processorOptions, observation, track, releaseLease));
      resolveCleanup();
    } catch (error) {
      if (assetPreflightDiagnostics.state === 'not_run' && error && error.assetPreflight) assetPreflightDiagnostics = error.assetPreflight;
      fail(error);
    } finally {
      if (cancelled) cleanup();
    }
    })();
    return result;
  }

  function create(track, options) {
    return createEffectsProcessor(track, options, 'background-blur');
  }

  function createImageReplacement(track, options) {
    return createEffectsProcessor(track, options, 'virtual-background');
  }

  function createResourcePreparation() {
    var current = null;
    var disposed = false;

    function result(phase, reasonCode, moduleReady, imageDecoded) {
      return { phase: phase, reasonCode: reasonCode,
        moduleReady: !!moduleReady, imageDecoded: !!imageDecoded };
    }

    function cancel() {
      var previous = current;
      current = null;
      if (previous) previous.cancel();
    }

    function prepare(options) {
      options = options || {};
      if (disposed) return Promise.resolve(result('cancelled', 'video_effects_preparation.cancelled'));
      if (!supportsBrowserSurface() || typeof fetch !== 'function' || typeof createImageBitmap !== 'function') {
        return Promise.resolve(result('unsupported', 'video_effects_preparation.unsupported'));
      }
      if (typeof options.key !== 'string' || !options.key ||
          typeof options.imageUrl !== 'string' || !options.imageUrl.trim()) {
        return Promise.resolve(result('failed', 'video_effects_preparation.invalid_request'));
      }
      if (current && current.key === options.key && current.imageUrl === options.imageUrl) return current.promise;
      cancel();
      var controller = new AbortController();
      var settled = false, moduleReady = false, timer, resolve;
      var promise = new Promise(function (yes) { resolve = yes; });
      var operation = { key: options.key, imageUrl: options.imageUrl, promise: promise,
        cancel: function () { finish('cancelled', 'video_effects_preparation.cancelled'); } };
      current = operation;

      function finish(phase, reason) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        if (phase !== 'ready') {
          controller.abort();
          if (current === operation) current = null;
        }
        resolve(result(phase, reason, moduleReady, phase === 'ready'));
      }

      timer = setTimeout(function () { finish('failed', 'video_effects_preparation.timeout'); }, 10000);
      (async function () {
        var bitmap = null;
        try {
          var moduleResult = await prewarmModule();
          if (settled) return;
          if (moduleResult.state !== 'ready') {
            finish('failed', moduleResult.failureName === 'module_reload_required'
              ? 'module_reload_required' : 'video_effects_preparation.module_failed');
            return;
          }
          moduleReady = true;
          var response;
          try { response = await fetch(options.imageUrl, { signal: controller.signal, credentials: 'same-origin' }); }
          catch (_) { finish('failed', 'aveli_background_image_load_failed'); return; }
          if (settled) return;
          if (!response.ok) { finish('failed', 'aveli_background_image_load_failed'); return; }
          if ((response.headers.get('content-type') || '').toLowerCase().indexOf('text/html') === 0) {
            finish('failed', 'aveli_background_image_invalid_response'); return;
          }
          var blob = await response.blob();
          if (settled) return;
          try { bitmap = await createImageBitmap(blob); }
          catch (_) { finish('failed', 'aveli_background_image_decode_failed'); return; }
          if (settled) return;
          bitmap.close(); bitmap = null;
          finish('ready', 'video_effects_preparation.ready');
        } catch (_) {
          finish('failed', 'video_effects_preparation.resource_failed');
        } finally {
          if (bitmap) bitmap.close();
        }
      })();
      return promise;
    }

    return { prepare: prepare, cancel: cancel, dispose: function () {
      if (disposed) return;
      disposed = true; cancel();
    } };
  }

  window.AveliLiveKitBackgroundBlur = {
    version: 'vp10-livekit-track-processors-0.8.2-composite-start',
    get moduleUrl() { return processorRoute().url; },
    isSupported: supportsBrowserSurface,
    isImageReplacementSupported: supportsBrowserSurface,
    diagnostics: browserSupportDiagnostics,
    diagnosticsJson: diagnosticsJson,
    prewarm: prewarmModule,
    openLocalSetup: openLocalSetup,
    prepareAutomaticMaskTrial: prepareAutomaticMaskTrial,
    cancelAutomaticMaskPreparation: cancelAutomaticMaskPreparation,
    revokeAutomaticMaskTrial: revokeAutomaticMaskTrial,
    localSetupStatus: localSetupStatus,
    createResourcePreparation: createResourcePreparation,
    create: create,
    createImageReplacement: createImageReplacement,
  };
  updateDiagnostics();
})();
