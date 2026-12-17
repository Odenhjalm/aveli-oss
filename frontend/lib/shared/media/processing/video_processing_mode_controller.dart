import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

enum VideoProcessingModePhase {
  none,
  prepared,
  enablingBlur,
  blurEnabled,
  enablingImageReplacement,
  imageReplacementEnabled,
  disabling,
  unsupported,
  failed,
  disposed,
}

final class VideoProcessingModeState extends Equatable {
  const VideoProcessingModeState({
    required this.phase,
    required this.activeMode,
    this.activeBackgroundImageAsset,
    this.failureReasonCode,
    this.requestedMode = VirtualBackgroundMode.none,
    this.requestedBackgroundImageAsset,
  });

  const VideoProcessingModeState.initial()
    : phase = VideoProcessingModePhase.none,
      activeMode = VirtualBackgroundMode.none,
      activeBackgroundImageAsset = null,
      failureReasonCode = null,
      requestedMode = VirtualBackgroundMode.none,
      requestedBackgroundImageAsset = null;

  final VideoProcessingModePhase phase;
  final VirtualBackgroundMode activeMode;
  final BackgroundImageAsset? activeBackgroundImageAsset;
  final String? failureReasonCode;
  final VirtualBackgroundMode requestedMode;
  final BackgroundImageAsset? requestedBackgroundImageAsset;

  bool get isBlurEnabled => activeMode == VirtualBackgroundMode.blur;

  bool get isImageReplacementEnabled =>
      activeMode == VirtualBackgroundMode.image;

  bool hasActiveBackgroundImageAsset(BackgroundImageAsset asset) {
    return isImageReplacementEnabled &&
        backgroundImageAssetRequestMatches(activeBackgroundImageAsset, asset);
  }

  @override
  List<Object?> get props => [
    phase,
    activeMode,
    activeBackgroundImageAsset,
    failureReasonCode,
    requestedMode,
    requestedBackgroundImageAsset,
  ];
}

typedef BackgroundBlurProcessorFactory<Track extends Object> =
    VideoProcessor<Track, Track> Function();

typedef BackgroundImageReplacementProcessorFactory<Track extends Object> =
    VideoProcessor<Track, Track> Function(BackgroundImageAsset asset);

typedef VideoProcessingRuntimeFailureReporter =
    void Function(VirtualBackgroundMode mode, String? reasonCode);

class VideoProcessingModeController<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    extends StateNotifier<VideoProcessingModeState> {
  VideoProcessingModeController({
    required LocalMediaSession<CameraTrack, MicrophoneTrack> localMediaSession,
    required VideoProcessingPipeline<CameraTrack, CameraTrack>
    videoProcessingPipeline,
    required VideoProcessingCapability capability,
    required BackgroundBlurProcessorFactory<CameraTrack>
    backgroundBlurProcessorFactory,
    required BackgroundImageReplacementProcessorFactory<CameraTrack>
    backgroundImageReplacementProcessorFactory,
    VideoProcessingRuntimeFailureReporter? runtimeFailureReporter,
    Future<void> Function()? beforeFailureFallback,
    VideoProcessingCapability Function()? capabilityReader,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) : _localMediaSession = localMediaSession,
       _videoProcessingPipeline = videoProcessingPipeline,
       _capability = capability,
       _backgroundBlurProcessorFactory = backgroundBlurProcessorFactory,
       _backgroundImageReplacementProcessorFactory =
           backgroundImageReplacementProcessorFactory,
       _runtimeFailureReporter = runtimeFailureReporter,
       _beforeFailureFallback = beforeFailureFallback,
       _capabilityReader = capabilityReader,
       _diagnosticsSink = diagnosticsSink,
       super(const VideoProcessingModeState.initial()) {
    _removeMediaListener = _localMediaSession.addListener(
      (_) => _reflectCameraState(),
      fireImmediately: false,
    );
  }

  final LocalMediaSession<CameraTrack, MicrophoneTrack> _localMediaSession;
  final VideoProcessingPipeline<CameraTrack, CameraTrack>
  _videoProcessingPipeline;
  VideoProcessingCapability _capability;
  final BackgroundBlurProcessorFactory<CameraTrack>
  _backgroundBlurProcessorFactory;
  final BackgroundImageReplacementProcessorFactory<CameraTrack>
  _backgroundImageReplacementProcessorFactory;
  final VideoProcessingRuntimeFailureReporter? _runtimeFailureReporter;
  final Future<void> Function()? _beforeFailureFallback;
  final VideoProcessingCapability Function()? _capabilityReader;
  late final void Function() _removeMediaListener;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;

  bool _closed = false;
  bool _operationRunning = false;
  VirtualBackgroundMode _requestedMode = VirtualBackgroundMode.none;
  BackgroundImageAsset? _requestedAsset;

  VideoProcessingModeState get currentState => state;

  bool get hasPendingCleanup =>
      _pendingFallbackCleanup != null ||
      _videoProcessingPipeline.hasPendingCleanup;

  bool get hasRestoredNone {
    final camera = _localMediaSession.state.cameraTrack;
    return !hasPendingCleanup &&
        _videoProcessingPipeline.activeMode == VirtualBackgroundMode.none &&
        (camera == null ||
            (camera.processingMode == VirtualBackgroundMode.none &&
                identical(camera.rawTrack, camera.processedTrack)));
  }

  bool get canRetryLastRequest {
    if (_closed ||
        state.phase != VideoProcessingModePhase.failed ||
        state.failureReasonCode ==
            'video_processing_capability.module_reload_required' ||
        _requestedMode == VirtualBackgroundMode.none) {
      return false;
    }
    return (_capabilityReader?.call() ?? _capability).canAttemptMode(
      _requestedMode,
    );
  }

  Future<void> retryLastRequest({BackgroundImageAsset? imageAsset}) =>
      _enqueueSwitch(() async {
        if (!canRetryLastRequest) return;
        final mode = _requestedMode;
        final asset = imageAsset ?? _requestedAsset;
        if (mode == VirtualBackgroundMode.image && asset != null) {
          await _enableBackgroundImageReplacement(asset);
        } else if (mode == VirtualBackgroundMode.blur) {
          await _enableBackgroundBlur();
        }
      });
  Future<void>? _pendingSwitch;
  Future<void>? _pendingFallbackCleanup;

  static final Object _failureObserverKey = Object();

  Future<void> withFailureObserver(
    void Function(Object error) observer,
    Future<void> Function() operation,
  ) => runZoned(operation, zoneValues: {_failureObserverKey: observer});

  void _observeFailure(Object error) {
    try {
      final observer = Zone.current[_failureObserverKey];
      if (observer is void Function(Object)) observer(error);
    } catch (_) {}
  }

  Future<bool> reportObservedFailure({
    required VirtualBackgroundMode mode,
    required String reasonCode,
    required bool Function() isCurrent,
    void Function()? beforeFallback,
  }) async {
    var recovered = false;
    await _enqueueSwitch(() async {
      if (!isCurrent() ||
          _requestedMode != mode ||
          mode == VirtualBackgroundMode.none ||
          state.activeMode != mode) {
        return;
      }
      recovered = true;
      try {
        beforeFallback?.call();
      } catch (_) {}
      _reportRuntimeFailure(mode, reasonCode);
      await _restoreAfterFailure();
      if (_closed || !mounted || !isCurrent()) return;
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: reasonCode,
      );
    });
    return recovered;
  }

  Future<void> enableBackgroundBlur() => _enqueueSwitch(_enableBackgroundBlur);

  Future<void> _enableBackgroundBlur() async {
    if (_closed) return;
    _capability = _capabilityReader?.call() ?? _capability;
    final stopwatch = Stopwatch()..start();
    final previousMode = state.activeMode;
    _requestedMode = VirtualBackgroundMode.blur;
    _requestedAsset = null;
    final blurCapability = _capability.capabilityFor(
      VirtualBackgroundMode.blur,
    );
    if (!_capability.canAttemptMode(VirtualBackgroundMode.blur)) {
      await _restoreAfterFailure();
      if (_closed) return;
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase:
            blurCapability.supportLevel ==
                VideoProcessingSupportLevel.failedRuntimeInitialization
            ? VideoProcessingModePhase.failed
            : VideoProcessingModePhase.unsupported,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: blurCapability.reasonCode,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.blur,
        stopwatch: stopwatch,
        outcome: 'unsupported',
        reasonCode: blurCapability.reasonCode,
      );
      return;
    }

    state = VideoProcessingModeState(
      requestedMode: _requestedMode,
      phase: VideoProcessingModePhase.enablingBlur,
      activeMode: VirtualBackgroundMode.none,
    );

    try {
      await _selectProcessor(
        VirtualBackgroundMode.blur,
        _backgroundBlurProcessorFactory,
      );
      if (_closed) return;
      _reportRuntimeFailure(VirtualBackgroundMode.blur, null);
      state = _stateForCamera();
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.blur,
        previousMode: previousMode,
        stopwatch: stopwatch,
        outcome: state.phase == VideoProcessingModePhase.prepared
            ? 'prepared'
            : 'success',
      );
    } catch (error) {
      _observeFailure(error);
      final reasonCode = _processorFailureReason(
        error,
        VirtualBackgroundMode.blur,
      );
      _reportRuntimeFailure(VirtualBackgroundMode.blur, reasonCode);
      await _restoreAfterFailure();
      if (_closed) return;
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: reasonCode,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.blur,
        stopwatch: stopwatch,
        outcome: 'failure',
        reasonCode: reasonCode,
        error: error,
      );
    }
  }

  Future<void> enableBackgroundImageReplacement(BackgroundImageAsset asset) =>
      _enqueueSwitch(() => _enableBackgroundImageReplacement(asset));

  Future<void> _enableBackgroundImageReplacement(
    BackgroundImageAsset asset,
  ) async {
    if (_closed) return;
    _capability = _capabilityReader?.call() ?? _capability;
    if (_capability.supportsMode(VirtualBackgroundMode.image) &&
        state.hasActiveBackgroundImageAsset(asset)) {
      return;
    }
    final stopwatch = Stopwatch()..start();
    final previousMode = state.activeMode;
    _requestedMode = VirtualBackgroundMode.image;
    _requestedAsset = asset;
    final imageCapability = _capability.capabilityFor(
      VirtualBackgroundMode.image,
    );
    if (!_capability.canAttemptMode(VirtualBackgroundMode.image)) {
      await _restoreAfterFailure();
      if (_closed) return;
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase:
            imageCapability.supportLevel ==
                VideoProcessingSupportLevel.failedRuntimeInitialization
            ? VideoProcessingModePhase.failed
            : VideoProcessingModePhase.unsupported,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: imageCapability.reasonCode,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.image,
        stopwatch: stopwatch,
        outcome: 'unsupported',
        reasonCode: imageCapability.reasonCode,
      );
      return;
    }

    state = VideoProcessingModeState(
      requestedMode: _requestedMode,
      requestedBackgroundImageAsset: _requestedAsset,
      phase: VideoProcessingModePhase.enablingImageReplacement,
      activeMode: VirtualBackgroundMode.none,
    );

    try {
      await _selectProcessor(
        VirtualBackgroundMode.image,
        () => _backgroundImageReplacementProcessorFactory(asset),
        asset: asset,
      );
      if (_closed) return;
      _reportRuntimeFailure(VirtualBackgroundMode.image, null);
      state = _stateForCamera();
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.image,
        previousMode: previousMode,
        stopwatch: stopwatch,
        outcome: state.phase == VideoProcessingModePhase.prepared
            ? 'prepared'
            : 'success',
      );
    } catch (error) {
      _observeFailure(error);
      final reasonCode = _processorFailureReason(
        error,
        VirtualBackgroundMode.image,
      );
      _reportRuntimeFailure(VirtualBackgroundMode.image, reasonCode);
      await _restoreAfterFailure();
      if (_closed) return;
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: reasonCode,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.image,
        stopwatch: stopwatch,
        outcome: 'failure',
        reasonCode: reasonCode,
        error: error,
      );
    }
  }

  Future<void> switchBackgroundImage(BackgroundImageAsset asset) async {
    await enableBackgroundImageReplacement(asset);
  }

  Future<void> disableBackgroundBlur() async {
    await _enqueueSwitch(() => _disableProcessor(VirtualBackgroundMode.blur));
  }

  Future<void> disableBackgroundImageReplacement() async {
    await _enqueueSwitch(() => _disableProcessor(VirtualBackgroundMode.image));
  }

  Future<bool> releaseProcessorForSetup() async {
    var released = false;
    await _enqueueSwitch(() async {
      if (_localMediaSession.state.cameraTrack != null) {
        throw StateError('local_setup_camera_active');
      }
      try {
        await _restoreNoneProcessor();
        if (_closed) return;
        _requestedMode = VirtualBackgroundMode.none;
        _requestedAsset = null;
        state = const VideoProcessingModeState.initial();
        released = true;
      } catch (_) {
        if (!_closed) {
          state = VideoProcessingModeState(
            phase: VideoProcessingModePhase.failed,
            activeMode: VirtualBackgroundMode.none,
            requestedMode: _requestedMode,
            requestedBackgroundImageAsset: _requestedAsset,
            failureReasonCode: 'video_processing.pipeline_failed',
          );
        }
        rethrow;
      }
    });
    return released;
  }

  Future<void> _disableProcessor(VirtualBackgroundMode mode) async {
    if (_closed) return;
    final stopwatch = Stopwatch()..start();
    _requestedMode = VirtualBackgroundMode.none;
    _requestedAsset = null;
    state = VideoProcessingModeState(
      phase: VideoProcessingModePhase.disabling,
      activeMode: state.activeMode,
      failureReasonCode: null,
    );
    try {
      if (!hasRestoredNone) {
        await _restoreNoneProcessor();
      }
      if (_closed) return;
      _reportRuntimeFailure(mode, null);
      state = const VideoProcessingModeState(
        phase: VideoProcessingModePhase.none,
        activeMode: VirtualBackgroundMode.none,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.none,
        previousMode: mode,
        stopwatch: stopwatch,
      );
    } catch (error) {
      _observeFailure(error);
      await _restoreAfterFailure();
      if (_closed) return;
      final reasonCode = _processorFailureReason(error, mode);
      _reportRuntimeFailure(mode, reasonCode);
      state = VideoProcessingModeState(
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        failureReasonCode: reasonCode,
      );
      _emitModeSwitchCompleted(
        requestedMode: VirtualBackgroundMode.none,
        previousMode: mode,
        stopwatch: stopwatch,
        outcome: 'failure',
        reasonCode: reasonCode,
        error: error,
      );
    }
  }

  void updateCapability(VideoProcessingCapability capability) {
    if (_closed) return;
    _capability = capability;
  }

  Future<void> disposeController() async {
    if (_closed) return;
    _closed = true;
    _removeMediaListener();
    final pendingSwitch = _pendingSwitch;
    if (pendingSwitch != null) await pendingSwitch;
    await _restoreNoneProcessorBestEffort();
    if (!mounted) return;
    state = const VideoProcessingModeState(
      phase: VideoProcessingModePhase.disposed,
      activeMode: VirtualBackgroundMode.none,
    );
  }

  @override
  void dispose() {
    unawaited(disposeController());
    super.dispose();
  }

  Future<void> _enqueueSwitch(Future<void> Function() operation) {
    if (_closed || _rejectPendingCleanup()) return Future<void>.value();
    final result = (_pendingSwitch ?? Future<void>.value()).then((_) async {
      if (_closed || _rejectPendingCleanup()) return;
      _operationRunning = true;
      try {
        await operation();
      } finally {
        _operationRunning = false;
      }
    });
    late final Future<void> pending;
    void clearPending() {
      if (identical(_pendingSwitch, pending)) _pendingSwitch = null;
    }

    pending = result.then<void>(
      (_) => clearPending(),
      onError: (Object _, StackTrace _) => clearPending(),
    );
    _pendingSwitch = pending;
    return result;
  }

  bool _rejectPendingCleanup() {
    if (_pendingFallbackCleanup == null &&
        (_operationRunning || !_videoProcessingPipeline.hasPendingCleanup)) {
      return false;
    }
    state = VideoProcessingModeState(
      phase: VideoProcessingModePhase.failed,
      activeMode: VirtualBackgroundMode.none,
      requestedMode: _requestedMode,
      requestedBackgroundImageAsset: _requestedAsset,
      failureReasonCode:
          state.failureReasonCode ?? 'video_processing.pipeline_failed',
    );
    return true;
  }

  VideoProcessingModeState _stateForCamera({bool bindingObserved = false}) {
    final media = _localMediaSession.state;
    final active =
        media.cameraEnabled &&
        media.cameraTrack?.processingMode == _requestedMode;
    final binding =
        bindingObserved &&
        media.cameraEnabled &&
        media.cameraTrack == null &&
        (media.phase == LocalMediaSessionPhase.requestingPermissions ||
            media.phase == LocalMediaSessionPhase.enumeratingDevices ||
            media.phase == LocalMediaSessionPhase.ready);
    return VideoProcessingModeState(
      phase: active
          ? (_requestedMode == VirtualBackgroundMode.blur
                ? VideoProcessingModePhase.blurEnabled
                : VideoProcessingModePhase.imageReplacementEnabled)
          : binding
          ? (_requestedMode == VirtualBackgroundMode.image
                ? VideoProcessingModePhase.enablingImageReplacement
                : VideoProcessingModePhase.enablingBlur)
          : VideoProcessingModePhase.prepared,
      activeMode: active ? _requestedMode : VirtualBackgroundMode.none,
      activeBackgroundImageAsset: active ? _requestedAsset : null,
      requestedMode: _requestedMode,
      requestedBackgroundImageAsset: _requestedAsset,
    );
  }

  void _reflectCameraState() {
    if (_closed ||
        !mounted ||
        _operationRunning ||
        _requestedMode == VirtualBackgroundMode.none ||
        state.phase == VideoProcessingModePhase.failed ||
        state.phase == VideoProcessingModePhase.unsupported) {
      return;
    }
    final mediaFailure = _localMediaSession.state.failureReasonCode;
    if (mediaFailure == 'video_processing.pipeline_failed' ||
        mediaFailure == 'video_processing.module_reload_required') {
      final reason = mediaFailure == 'video_processing.module_reload_required'
          ? 'video_processing_capability.module_reload_required'
          : _requestedMode == VirtualBackgroundMode.image
          ? 'video_processing_capability.background_image_replacement_runtime_failed'
          : 'video_processing_capability.background_blur_runtime_failed';
      _reportRuntimeFailure(_requestedMode, reason);
      state = VideoProcessingModeState(
        phase: VideoProcessingModePhase.failed,
        activeMode: VirtualBackgroundMode.none,
        requestedMode: _requestedMode,
        requestedBackgroundImageAsset: _requestedAsset,
        failureReasonCode: reason,
      );
      return;
    }
    state = _stateForCamera(bindingObserved: true);
  }

  Future<void> _selectProcessor(
    VirtualBackgroundMode mode,
    VideoProcessor<CameraTrack, CameraTrack> Function() createProcessor, {
    BackgroundImageAsset? asset,
  }) async {
    if (await _videoProcessingPipeline.switchTo(
      mode,
      imageUrl: asset?.imageUrl,
      backgroundAssetId: asset?.id,
    )) {
      _localMediaSession.refreshCameraProcessingMode();
      return;
    }
    await _videoProcessingPipeline.replaceProcessor(createProcessor());
    await _localMediaSession.reprocessCameraTrack();
  }

  Future<void> _restoreNoneProcessor() async {
    await _videoProcessingPipeline.replaceProcessor(
      NoneProcessor<CameraTrack>(),
    );
    await _localMediaSession.reprocessCameraTrack();
  }

  Future<void> _restoreAfterFailure() async {
    if (!_closed) await _beforeFailureFallback?.call();
    await _restoreNoneProcessorBestEffort();
  }

  Future<void> _restoreNoneProcessorBestEffort() async {
    final pending = _pendingFallbackCleanup;
    if (pending != null) return;
    final nativeCleanupPending = _videoProcessingPipeline.hasPendingCleanup;
    final operation = _restoreNoneProcessor();
    late final Future<void> cleanup;
    cleanup = operation.whenComplete(() {
      if (identical(_pendingFallbackCleanup, cleanup)) {
        _pendingFallbackCleanup = null;
      }
    });
    _pendingFallbackCleanup = cleanup;
    unawaited(cleanup.catchError((Object _) {}));
    if (nativeCleanupPending) return;
    try {
      await cleanup.timeout(const Duration(seconds: 5));
    } catch (_) {}
  }

  void _reportRuntimeFailure(VirtualBackgroundMode mode, String? reasonCode) {
    if (_closed || !mounted) return;
    _runtimeFailureReporter?.call(mode, reasonCode);
  }

  void _emitModeSwitchCompleted({
    required VirtualBackgroundMode requestedMode,
    required Stopwatch stopwatch,
    VirtualBackgroundMode? previousMode,
    String outcome = 'success',
    String? reasonCode,
    Object? error,
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_mode_switch_completed',
        boundary: 'presence_mode_state_transition',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: outcome,
        data: <String, Object?>{
          'requested_mode': _modeName(requestedMode),
          if (previousMode != null) 'previous_mode': _modeName(previousMode),
          'active_mode': _modeName(state.activeMode),
          'controller_phase': state.phase.name,
          if (reasonCode != null) 'reason_code': reasonCode,
          if (error != null) 'failure_class': error.runtimeType.toString(),
        },
      ),
    );
  }

  static String _processorFailureReason(
    Object error,
    VirtualBackgroundMode mode,
  ) {
    final value = error.toString().toLowerCase();
    if (value.contains('module_reload_required')) {
      return 'video_processing_capability.module_reload_required';
    }
    final prefix = mode == VirtualBackgroundMode.image
        ? 'background_image_replacement'
        : 'background_blur';
    if (value.contains('unsupported')) {
      return 'video_processing_capability.${prefix}_unsupported';
    }
    if (mode == VirtualBackgroundMode.image &&
        (value.contains('load') ||
            value.contains('url') ||
            value.contains('cors') ||
            value.contains('not found'))) {
      return 'video_processing_capability.background_image_replacement_image_load_failed';
    }
    if (value.contains('permission')) {
      return 'video_processing_capability.${prefix}_permission_failed';
    }
    return 'video_processing_capability.${prefix}_runtime_failed';
  }
}

String _modeName(VirtualBackgroundMode mode) {
  return switch (mode) {
    VirtualBackgroundMode.none => 'none',
    VirtualBackgroundMode.blur => 'blur',
    VirtualBackgroundMode.image => 'image',
    VirtualBackgroundMode.unsupported => 'unsupported',
  };
}
