import 'dart:async';
import 'dart:convert';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:dart_webrtc/dart_webrtc.dart' as dart_webrtc;
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:livekit_client/livekit_client.dart' as livekit;
import 'package:web/web.dart' as web;

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_blur_runtime_support.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

Future<void> prepareAutomaticMaskTrial(
  AutomaticMaskTrialSelection selection,
) async {
  if (!selection.isCurrent()) throw StateError('automatic_mask_trial_expired');
  final bridge = _requireBridge();
  final prepare = bridge.getProperty<JSAny?>('prepareAutomaticMaskTrial'.toJS);
  if (prepare == null || !prepare.typeofEquals('function')) {
    throw UnsupportedError('automatic_mask_trial_unavailable');
  }
  await bridge
      .callMethod<JSPromise<JSAny?>>(
        'prepareAutomaticMaskTrial'.toJS,
        _trialOptions(selection),
      )
      .toDart;
  if (!selection.isCurrent()) throw StateError('automatic_mask_trial_expired');
}

void cancelAutomaticMaskPreparation() =>
    _callOptionalTrialMethod('cancelAutomaticMaskPreparation');
void revokeAutomaticMaskTrial() =>
    _callOptionalTrialMethod('revokeAutomaticMaskTrial');

void _callOptionalTrialMethod(String name) {
  try {
    final bridge = _requireBridge();
    final method = bridge.getProperty<JSAny?>(name.toJS);
    if (method != null && method.typeofEquals('function')) {
      bridge.callMethod<JSAny?>(name.toJS);
    }
  } catch (_) {
    /* A disposed or absent bridge owns no new candidate. */
  }
}

VideoEffectsTrackDriver<livekit.LocalVideoTrack>
createLiveKitVideoEffectsTrackDriver({
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  VideoEffectsObservationSink? observationSink,
}) {
  return LiveKitWebVideoEffectsTrackDriver(
    diagnosticsSink: diagnosticsSink,
    observationSink: observationSink,
  );
}

final class LiveKitWebVideoEffectsTrackDriver
    implements
        VideoEffectsTrackDriver<livekit.LocalVideoTrack>,
        VideoEffectsDriverCleanupStatus {
  LiveKitWebVideoEffectsTrackDriver({
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
    VideoEffectsObservationSink? observationSink,
  }) : _diagnosticsSink = diagnosticsSink,
       _observationSink = observationSink;

  _ProcessedEffectsTrackBinding? _binding;
  VideoEffectsConfiguration? _configuration;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  final VideoEffectsObservationSink? _observationSink;
  final _operations = _EffectsOperationQueue();
  bool _initialized = false;
  bool _disposed = false;
  bool _disposeRequested = false;

  @override
  bool get hasPendingCleanup {
    final binding = _binding;
    return binding != null &&
        (LiveKitVideoTrackBinding.forTrack(binding.track).hasPendingOperation ||
            binding.processor.hasPendingCleanup);
  }

  @override
  bool get isSupported => isBackgroundBlurRuntimeAvailable();

  @override
  Future<void> initialize(VideoEffectsConfiguration configuration) =>
      _operations.run(() => _initialize(configuration));

  Future<void> _initialize(VideoEffectsConfiguration configuration) async {
    _throwIfDisposed();
    final stopwatch = Stopwatch()..start();
    try {
      if (!isSupported) {
        throw UnsupportedError(
          'LiveKit video effects are unsupported in this browser.',
        );
      }
      _bridgeMode(configuration.mode);
      _configuration = configuration;
      _initialized = true;
      _emit(
        'teacher_presence_processor_driver_initialized',
        boundary: 'processor_init',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: _configurationData(configuration),
      );
    } catch (error) {
      _emit(
        'teacher_presence_processor_driver_initialization_failed',
        boundary: 'processor_init',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          ..._configurationData(configuration),
          'failure_class': error.runtimeType.toString(),
        },
      );
      rethrow;
    }
  }

  @override
  Future<livekit.LocalVideoTrack> processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) => _operations.run(() => _processTrack(rawTrack));

  Future<livekit.LocalVideoTrack> _processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) async {
    _throwIfDisposed();
    final configuration = _configuration;
    if (!_initialized || configuration == null) {
      throw StateError(
        'LiveKitWebVideoEffectsTrackDriver must be initialized.',
      );
    }
    final binding = _binding;
    if (binding != null &&
        identical(binding.track, rawTrack) &&
        identical(
          rawTrack.mediaStreamTrack,
          binding.processor.processedTrack,
        )) {
      await LiveKitVideoTrackBinding.forTrack(rawTrack).bind(
        rawTrack.mediaStreamTrack,
        isCurrent: () => !_disposeRequested && identical(_binding, binding),
      );
      return rawTrack;
    }

    await _disposeCurrentBinding();
    _throwIfDisposed();
    final stopwatch = Stopwatch()..start();
    final originalMediaTrack = rawTrack.mediaStreamTrack;
    late final _ProcessedEffectsTrackBinding nextBinding;
    final processor = _AveliLiveKitVideoEffectsTrackProcessor(
      configuration,
      inputGeneration: videoEffectsObservationInputGeneration(rawTrack),
      observationSink: (event) {
        if (!identical(_binding, nextBinding) || _disposeRequested) return;
        try {
          _observationSink?.call(event);
        } catch (_) {}
      },
    );
    nextBinding = _ProcessedEffectsTrackBinding(
      track: rawTrack,
      originalMediaTrack: originalMediaTrack,
      processor: processor,
    );
    _binding = nextBinding;
    try {
      await rawTrack.setProcessor(processor);
      await LiveKitVideoTrackBinding.forTrack(rawTrack).bind(
        rawTrack.mediaStreamTrack,
        isCurrent: () => !_disposeRequested && identical(_binding, nextBinding),
      );
      _emit(
        'teacher_presence_web_processor_track_bound',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          ..._configurationData(configuration),
          'processor_name': processor.name,
          'frame_stats_source': 'media_stream_track_settings',
          ...processor.runtimeDiagnostics,
          ...teacherPresenceTrackSettingsData(
            originalMediaTrack.getSettings(),
            prefix: 'capture',
          ),
          ...teacherPresenceTrackSettingsData(
            processor.processedTrack?.getSettings(),
            prefix: 'processed',
          ),
        },
      );
      return rawTrack;
    } catch (error) {
      try {
        await _disposeCurrentBinding();
      } catch (_) {
      }
      _emit(
        'teacher_presence_web_processor_track_bind_failed',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          ..._configurationData(configuration),
          'processor_name': processor.name,
          'failure_class': error.runtimeType.toString(),
          ...processor.runtimeDiagnostics,
        },
      );
      rethrow;
    }
  }

  @override
  Future<void> switchTo(VideoEffectsConfiguration configuration) =>
      _operations.run(() => _switchTo(configuration));

  Future<void> _switchTo(VideoEffectsConfiguration configuration) async {
    _throwIfDisposed();
    if (!_initialized) {
      throw StateError(
        'LiveKitWebVideoEffectsTrackDriver must be initialized.',
      );
    }
    _bridgeMode(configuration.mode);
    final binding = _binding;
    final stopwatch = Stopwatch()..start();
    try {
      if (binding != null) {
        final publishedMediaTrack = binding.track.mediaStreamTrack;
        await binding.processor.switchTo(configuration);
        if (!identical(publishedMediaTrack, binding.track.mediaStreamTrack)) {
          throw StateError('Video effects switch changed the published track.');
        }
        await LiveKitVideoTrackBinding.forTrack(binding.track).bind(
          publishedMediaTrack,
          isCurrent: () => !_disposeRequested && identical(_binding, binding),
        );
      }
      _configuration = configuration;
      _emit(
        'teacher_presence_web_processor_mode_switched',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          ..._configurationData(configuration),
          'processor_reused': binding != null,
          'processed_track_identity_unchanged': true,
        },
      );
    } catch (error) {
      _emit(
        'teacher_presence_web_processor_mode_switch_failed',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          ..._configurationData(configuration),
          'failure_class': error.runtimeType.toString(),
        },
      );
      rethrow;
    }
  }

  @override
  Future<void> disposeProcessedTrack(livekit.LocalVideoTrack track) =>
      _operations.run(() => _disposeProcessedTrack(track));

  Future<void> _disposeProcessedTrack(livekit.LocalVideoTrack track) async {
    if (identical(_binding?.track, track)) {
      await _disposeCurrentBinding(waitForPending: true);
    }
  }

  @override
  Future<void> dispose() {
    _disposeRequested = true;
    _binding?.processor.cancelPendingStart();
    return _operations.run(_dispose);
  }

  Future<void> _dispose() async {
    if (_disposed) return;
    await _disposeCurrentBinding(waitForPending: true);
    _disposed = true;
    _initialized = false;
  }

  Future<void> _disposeCurrentBinding({bool waitForPending = false}) async {
    final binding = _binding;
    if (binding == null) return;
    if (!waitForPending && binding.processor.hasPendingCleanup) {
      throw StateError(
        'Video effects native initialization still owns cleanup.',
      );
    }
    Future<void> release() async {
      await _stopLiveKitProcessor(binding.track, binding.processor);
      _restoreOriginalMediaTrack(binding.track, binding.originalMediaTrack);
      if (identical(_binding, binding)) _binding = null;
    }

    if (!binding.track.isDisposed) {
      try {
        await LiveKitVideoTrackBinding.forTrack(binding.track).bind(
          binding.originalMediaTrack,
          onAccepted: release,
          waitForOwnership: waitForPending,
          deadline: waitForPending ? null : const Duration(seconds: 5),
        );
      } catch (_) {
        if (waitForPending && binding.track.isDisposed) {
          await release();
        } else {
          rethrow;
        }
      }
    } else {
      await release();
    }
  }

  void _throwIfDisposed() {
    if (_disposed || _disposeRequested) {
      throw StateError('LiveKitWebVideoEffectsTrackDriver has been disposed.');
    }
  }

  void _emit(
    String eventName, {
    required String boundary,
    required Map<String, Object?> data,
    int? durationMs,
    String outcome = 'mark',
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: eventName,
        boundary: boundary,
        durationMs: durationMs,
        outcome: outcome,
        data: data,
      ),
    );
  }
}

final class _ProcessedEffectsTrackBinding {
  const _ProcessedEffectsTrackBinding({
    required this.track,
    required this.originalMediaTrack,
    required this.processor,
  });

  final livekit.LocalVideoTrack track;
  final rtc.MediaStreamTrack originalMediaTrack;
  final _AveliLiveKitVideoEffectsTrackProcessor processor;
}

final class _AveliLiveKitVideoEffectsTrackProcessor
    implements livekit.TrackProcessor<livekit.ProcessorOptions> {
  _AveliLiveKitVideoEffectsTrackProcessor(
    this._configuration, {
    required this.inputGeneration,
    required this.observationSink,
  });

  final int inputGeneration;
  final VideoEffectsObservationSink observationSink;
  VideoEffectsObservationIdentity? _observationIdentity;
  JSObject? _createOwner;
  Future<void>? _createCleanup;
  Object? _cleanupFailure;
  bool _cleanupPending = false;
  bool _cancelRequested = false;
  bool get hasPendingCleanup => _cleanupPending;

  void cancelPendingStart() {
    _cancelRequested = true;
    final owner = _createOwner;
    if (owner == null) return;
    final cancel = owner.getProperty<JSAny?>('cancel'.toJS);
    if (cancel != null && cancel.typeofEquals('function')) {
      owner.callMethod<JSAny?>('cancel'.toJS);
    }
  }

  void _beginObservation(
    VideoEffectsConfiguration configuration, {
    bool restart = false,
  }) {
    _observationIdentity = VideoEffectsObservationIdentity(
      inputGeneration: inputGeneration,
      processorGeneration: restart || _observationIdentity == null
          ? nextVideoEffectsObservationGeneration()
          : _observationIdentity!.processorGeneration,
      configurationGeneration: nextVideoEffectsObservationGeneration(),
      mode: configuration.mode,
    );
  }

  void _observe(JSAny? rawEvent) {
    if (rawEvent == null) return;
    final identity = _observationIdentity;
    if (identity == null) return;
    try {
      final data = rawEvent.dartify();
      if (data is! Map ||
          data['configurationGeneration'] != identity.configurationGeneration ||
          data['mode'] != _bridgeMode(identity.mode)) {
        return;
      }
      final kind = VideoEffectsObservationKind.values
          .where((item) => item.name == data['kind'])
          .firstOrNull;
      final stage = VideoEffectsObservationStage.values
          .where((item) => item.name == data['stage'])
          .firstOrNull;
      final age = data['ageMs'];
      if (kind == null ||
          stage == null ||
          age is! num ||
          !age.isFinite ||
          age < 0) {
        return;
      }
      final reason = data['reasonCode'];
      if (reason != null &&
          (reason is! String ||
              !VideoEffectsObservationReasons.values.contains(reason))) {
        return;
      }
      final frame = data['frameSequence'], mask = data['maskSequence'];
      if (kind == VideoEffectsObservationKind.frame &&
          (frame is! num ||
              frame <= 0 ||
              frame != frame.round() ||
              mask is! num ||
              mask <= 0 ||
              mask != mask.round())) {
        return;
      }
      observationSink(
        VideoEffectsObservation(
          identity: identity,
          kind: kind,
          stage: stage,
          occurredAt:
              videoEffectsObservationNow() -
              Duration(microseconds: (age * 1000).round()),
          reasonCode: reason as String?,
          frameSequence: frame is num ? frame.toInt() : null,
          maskSequence: mask is num ? mask.toInt() : null,
        ),
      );
    } catch (_) {
      /* Observers cannot fail the media pipeline. */
    }
  }

  VideoEffectsConfiguration _configuration;
  JSObject? _handle;
  rtc.MediaStreamTrack? _processedTrack;
  Map<String, Object?> _runtimeDiagnostics = const <String, Object?>{};
  final _operations = _EffectsOperationQueue();

  @override
  String get name => 'aveli-video-effects';

  @override
  rtc.MediaStreamTrack? get processedTrack => _processedTrack;

  Map<String, Object?> get runtimeDiagnostics => _runtimeDiagnostics;

  @override
  Future<void> init(livekit.ProcessorOptions options) =>
      _operations.run(() => _start(options.track));

  @override
  Future<void> restart(livekit.ProcessorOptions options) =>
      _operations.run(() async {
        await _destroy();
        _cancelRequested = false;
        await _start(options.track);
      });

  @override
  Future<void> destroy() {
    cancelPendingStart();
    return _operations.run(_destroy);
  }

  Future<void> _destroy() async {
    cancelPendingStart();
    final owner = _createOwner;
    final handle = _handle;
    if (handle == null && owner != null) {
      final retry = owner.getProperty<JSAny?>('retryCleanup'.toJS);
      if (retry != null && retry.typeofEquals('function')) {
        await (owner.callMethod<JSAny?>('retryCleanup'.toJS)
                as JSPromise<JSAny?>)
            .toDart;
      } else {
        await _createCleanup;
        final failure = _cleanupFailure;
        if (failure != null) throw failure;
      }
      _cleanupPending = false;
      _createOwner = null;
      _createCleanup = null;
      _cleanupFailure = null;
    }
    if (handle == null) return;
    await _destroyHandle(handle);
    if (identical(_handle, handle)) {
      _handle = null;
      _processedTrack = null;
      _createOwner = null;
      _createCleanup = null;
      _cleanupPending = false;
      _observationIdentity = null;
    }
  }

  @override
  Future<void> onPublish(livekit.Room room) async {}

  @override
  Future<void> onUnpublish() async {}

  Future<void> switchTo(VideoEffectsConfiguration configuration) =>
      _operations.run(() => _switchTo(configuration));

  Future<void> _switchTo(VideoEffectsConfiguration configuration) async {
    final handle = _handle;
    if (handle == null) {
      throw StateError('Video effects bridge has no live handle.');
    }
    final originalJsTrack = handle.getProperty<JSAny?>('processedTrack'.toJS);
    final originalDartTrack = _processedTrack;
    _beginObservation(configuration);
    final switchResult = handle.callMethod<JSAny?>(
      'switchTo'.toJS,
      _bridgeOptions(
        configuration,
        identity: _observationIdentity,
        onObservation: _observe.toJS,
      ),
    );
    await (switchResult as JSPromise<JSAny?>).toDart;
    if (!_sameJavaScriptObject(
          originalJsTrack,
          handle.getProperty<JSAny?>('processedTrack'.toJS),
        ) ||
        !identical(originalDartTrack, _processedTrack)) {
      throw StateError('Video effects switch changed the processed track.');
    }
    _configuration = configuration;
    _runtimeDiagnostics = <String, Object?>{
      ..._runtimeDiagnostics,
      ..._configurationData(configuration),
    };
  }

  Future<void> _start(rtc.MediaStreamTrack track) async {
    if (_cancelRequested) {
      throw StateError('Video effects start was cancelled.');
    }
    if (track is! dart_webrtc.MediaStreamTrackWeb) {
      throw UnsupportedError(
        'LiveKit video effects require a web MediaStreamTrack.',
      );
    }
    final bridge = _requireBridge();
    final bridgeDiagnostics = _bridgeDiagnosticsData(bridge);
    final createMethod = _configuration.mode == VirtualBackgroundMode.image
        ? 'createImageReplacement'
        : 'create';
    _beginObservation(_configuration, restart: true);
    final createResult = bridge.callMethod<JSAny?>(
      createMethod.toJS,
      track.jsTrack,
      _bridgeOptions(
        _configuration,
        identity: _observationIdentity,
        onObservation: _observe.toJS,
      ),
    );
    if (createResult != null) {
      final owner = createResult as JSObject;
      _createOwner = owner;
      final cleanup = owner.getProperty<JSAny?>('cleanup'.toJS);
      if (cleanup != null) {
        _cleanupPending = true;
        _createCleanup = (cleanup as JSPromise<JSAny?>).toDart.then<void>(
          (_) {
            if (identical(_createOwner, owner)) _cleanupPending = false;
          },
          onError: (Object error, StackTrace stack) {
            if (identical(_createOwner, owner)) {
              _cleanupPending = true;
              _cleanupFailure = error;
            }
          },
        );
      }
    }
    JSAny? handle;
    try {
      handle = await (createResult as JSPromise<JSAny?>).toDart;
    } catch (_) {
      _runtimeDiagnostics = <String, Object?>{
        ...bridgeDiagnostics,
        ..._bridgeDiagnosticsData(bridge),
        ..._configurationData(_configuration),
      };
      rethrow;
    }
    if (handle == null) {
      throw StateError('Video effects bridge returned no handle.');
    }
    final handleObject = handle as JSObject;
    _handle = handleObject;
    final processedTrack = handleObject.getProperty<JSAny?>(
      'processedTrack'.toJS,
    );
    if (processedTrack == null) {
      await _destroy();
      throw StateError('Video effects bridge returned no processed track.');
    }
    final completedBridgeDiagnostics = _bridgeDiagnosticsData(bridge);
    _handle = handleObject;
    _processedTrack = dart_webrtc.MediaStreamTrackWeb(
      processedTrack as web.MediaStreamTrack,
    );
    _runtimeDiagnostics = <String, Object?>{
      ...bridgeDiagnostics,
      ...completedBridgeDiagnostics,
      ..._configurationData(_configuration),
      'processor_name': name,
    };
  }
}

final class _EffectsOperationQueue {
  Future<void>? _tail;

  Future<T> run<T>(Future<T> Function() operation) {
    final result = (_tail ?? Future<void>.value()).then((_) => operation());
    late final Future<void> pending;
    void clearPending() {
      if (identical(_tail, pending)) _tail = null;
    }

    pending = result.then<void>(
      (_) => clearPending(),
      onError: (Object _, StackTrace _) => clearPending(),
    );
    _tail = pending;
    return result;
  }
}

@JS('Object.is')
external bool _sameJavaScriptObject(JSAny? first, JSAny? second);

extension type _AveliVideoEffectsOptions._(JSObject _) implements JSObject {
  external factory _AveliVideoEffectsOptions({
    required String mode,
    required int blurRadius,
    required int maxFramesPerSecond,
    String? imageUrl,
    int? observationGeneration,
    JSFunction? onObservation,
    JSObject? automaticMaskTrial,
  });
}

extension type _AutomaticMaskTrialOptions._(JSObject _) implements JSObject {
  external factory _AutomaticMaskTrialOptions({
    required String candidateVersion,
    required String classroomId,
    required int expiresAtMs,
  });
}

_AutomaticMaskTrialOptions _trialOptions(
  AutomaticMaskTrialSelection selection,
) => _AutomaticMaskTrialOptions(
  candidateVersion: selection.candidateVersion,
  classroomId: selection.classroomId,
  expiresAtMs: selection.expiresAtMs,
);

_AveliVideoEffectsOptions _bridgeOptions(
  VideoEffectsConfiguration configuration, {
  VideoEffectsObservationIdentity? identity,
  JSFunction? onObservation,
}) {
  return _AveliVideoEffectsOptions(
    mode: _bridgeMode(configuration.mode),
    blurRadius: configuration.blurRadius,
    maxFramesPerSecond: configuration.maxFramesPerSecond,
    imageUrl: configuration.imageUrl,
    observationGeneration: identity?.configurationGeneration,
    onObservation: onObservation,
    automaticMaskTrial: configuration.automaticMaskTrial == null
        ? null
        : _trialOptions(configuration.automaticMaskTrial!),
  );
}

String _bridgeMode(VirtualBackgroundMode mode) => switch (mode) {
  VirtualBackgroundMode.blur => 'background-blur',
  VirtualBackgroundMode.image => 'virtual-background',
  VirtualBackgroundMode.none => 'disabled',
  VirtualBackgroundMode.unsupported => throw UnsupportedError(
    'Unsupported is not a video effects processor mode.',
  ),
};

Map<String, Object?> _configurationData(
  VideoEffectsConfiguration configuration,
) => <String, Object?>{
  'processor_mode': configuration.mode.name,
  'requested_blur_radius': configuration.blurRadius,
  'requested_max_frames_per_second': configuration.maxFramesPerSecond,
  if (configuration.backgroundAssetId != null)
    'background_asset_id': configuration.backgroundAssetId,
  if (configuration.mode == VirtualBackgroundMode.image)
    'background_image_url_present':
        configuration.imageUrl?.trim().isNotEmpty ?? false,
};

JSObject _requireBridge() {
  final bridge = globalContext.getProperty<JSAny?>(
    'AveliLiveKitBackgroundBlur'.toJS,
  );
  if (bridge == null) {
    throw UnsupportedError('AveliLiveKitBackgroundBlur bridge is unavailable.');
  }
  return bridge as JSObject;
}

Map<String, Object?> _bridgeDiagnosticsData(JSObject bridge) {
  try {
    final diagnostics = bridge.callMethod<JSString?>('diagnosticsJson'.toJS);
    if (diagnostics == null) {
      return const <String, Object?>{
        'processor_path': 'unknown',
        'bridge_diagnostics_available': false,
      };
    }
    final decoded = jsonDecode(diagnostics.toDart);
    if (decoded is! Map<String, Object?>) {
      return const <String, Object?>{
        'processor_path': 'unknown',
        'bridge_diagnostics_available': false,
      };
    }
    final checks = decoded['checks'];
    final moduleLoad = decoded['moduleLoad'];
    final prewarm = decoded['prewarm'];
    final lastCreate = decoded['lastCreate'];
    return <String, Object?>{
      'bridge_diagnostics_available': true,
      'bridge_supported': decoded['supported'],
      'bridge_reason_code': decoded['reasonCode'],
      'processor_path': decoded['processorPath'] ?? 'unknown',
      if (decoded['moduleUrl'] != null)
        'bridge_module_url': decoded['moduleUrl'],
      if (checks is Map)
        for (final entry in checks.entries)
          'bridge_check_${entry.key}': entry.value,
      if (moduleLoad is Map) ..._bridgeModuleLoadDiagnostics(moduleLoad),
      if (prewarm is Map) ..._bridgePrewarmDiagnostics(prewarm),
      if (lastCreate is Map) ..._bridgeLastCreateDiagnostics(lastCreate),
    };
  } catch (error) {
    return <String, Object?>{
      'processor_path': 'unknown',
      'bridge_diagnostics_available': false,
      'bridge_diagnostics_failure_class': error.runtimeType.toString(),
    };
  }
}

Map<String, Object?> _bridgePrewarmDiagnostics(Map data) {
  return <String, Object?>{
    'bridge_prewarm_state': data['state'],
    if (data['durationMs'] != null)
      'bridge_prewarm_duration_ms': data['durationMs'],
    if (data['reasonCode'] != null)
      'bridge_prewarm_reason_code': data['reasonCode'],
    if (data['processorPath'] != null)
      'bridge_prewarm_processor_path': data['processorPath'],
    if (data['moduleLoadState'] != null)
      'bridge_prewarm_module_load_state': data['moduleLoadState'],
    if (data['moduleLoadDurationMs'] != null)
      'bridge_prewarm_module_load_duration_ms': data['moduleLoadDurationMs'],
    if (data['failureName'] != null)
      'bridge_prewarm_failure_name': data['failureName'],
  };
}

Map<String, Object?> _bridgeModuleLoadDiagnostics(Map data) {
  return <String, Object?>{
    'bridge_module_load_state': data['state'],
    if (data['durationMs'] != null)
      'bridge_module_load_duration_ms': data['durationMs'],
    if (data['failureName'] != null)
      'bridge_module_load_failure_name': data['failureName'],
    if (data['recovery'] != null)
      'bridge_module_load_recovery': data['recovery'],
    if (data['importFailureName'] != null)
      'bridge_module_load_import_failure_name': data['importFailureName'],
  };
}

Map<String, Object?> _bridgeLastCreateDiagnostics(Map data) {
  return <String, Object?>{
    'bridge_last_create_mode': data['mode'],
    'bridge_last_create_outcome': data['outcome'],
    if (data['durationMs'] != null)
      'bridge_last_create_duration_ms': data['durationMs'],
    'bridge_last_create_module_load_state': data['moduleLoadState'],
    if (data['moduleLoadDurationMs'] != null)
      'bridge_last_create_module_load_duration_ms':
          data['moduleLoadDurationMs'],
    'bridge_module_was_already_loaded': data['moduleWasAlreadyLoaded'],
    if (data['hiddenVideoReadyDurationMs'] != null)
      'bridge_hidden_video_ready_duration_ms':
          data['hiddenVideoReadyDurationMs'],
    if (data['processorInitDurationMs'] != null)
      'bridge_processor_init_duration_ms': data['processorInitDurationMs'],
    if (data['processorPath'] != null)
      'bridge_last_create_processor_path': data['processorPath'],
    if (data['canvasFallbackUsed'] != null)
      'bridge_canvas_fallback_used': data['canvasFallbackUsed'],
    if (data['legacyConstructorUsed'] != null)
      'bridge_legacy_constructor_used': data['legacyConstructorUsed'],
    if (data['rawFirstFramePolicy'] != null)
      'bridge_raw_first_frame_policy': data['rawFirstFramePolicy'],
    if (data['rawFirstFrameReason'] != null)
      'bridge_raw_first_frame_reason': data['rawFirstFrameReason'],
    if (data['readinessReason'] != null)
      'bridge_readiness_reason': data['readinessReason'],
    if (data['failureName'] != null)
      'bridge_last_create_failure_name': data['failureName'],
  };
}

Future<void> _destroyHandle(JSObject handle) async {
  await (handle.callMethod<JSAny?>('destroy'.toJS) as JSPromise<JSAny?>).toDart;
}

Future<void> _stopLiveKitProcessor(
  livekit.LocalVideoTrack track,
  _AveliLiveKitVideoEffectsTrackProcessor processor,
) async {
  if (identical(track.processor, processor)) {
    final dynamic dynamicTrack = track;
    await dynamicTrack.stopProcessor();
  } else {
    await processor.destroy();
  }
}

void _restoreOriginalMediaTrack(
  livekit.LocalVideoTrack track,
  rtc.MediaStreamTrack originalTrack,
) {
  final dynamic dynamicTrack = track;
  dynamicTrack.setProcessedTrack(originalTrack);
}
