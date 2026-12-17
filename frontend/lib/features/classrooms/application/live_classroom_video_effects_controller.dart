import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/local_background_setup.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

typedef LiveClassroomPublishedMediaSync = Future<void> Function();
typedef LiveClassroomActiveVideoProcessingModeReader =
    VirtualBackgroundMode Function();
typedef LiveClassroomActiveBackgroundImageAssetReader =
    BackgroundImageAsset? Function();

final liveClassroomDefaultBackgroundImageAssetProvider =
    Provider<BackgroundImageAsset>((ref) {
      return const BackgroundImageAsset(
        id: 'aveli-live-classroom-default-background',
        imageUrl: '/backgrounds/aveli-live-classroom-default.jpg',
        description: 'Aveli live classroom default background',
      );
    });

final liveClassroomVideoEffectsControllerProvider = Provider.autoDispose
    .family<
      LiveClassroomVideoEffectsController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >,
      String
    >((ref, classroomId) {
      final scopeKey = ref.watch(
        authSessionScopeProvider.select((scope) => scope.cacheKey),
      );
      var closed = false;
      bool isCurrent() =>
          !closed && ref.read(authSessionScopeProvider).cacheKey == scopeKey;
      final modeController = ref.watch(
        liveKitVideoProcessingModeControllerProvider.notifier,
      );
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      final defaultBackgroundImageAsset = ref.watch(
        liveClassroomDefaultBackgroundImageAssetProvider,
      );
      final diagnosticsSink = ref.watch(
        teacherPresenceQualityDiagnosticsSinkProvider,
      );
      final controller =
          LiveClassroomVideoEffectsController<
            livekit.LocalVideoTrack,
            livekit.LocalAudioTrack
          >(
            modeController: modeController,
            isCurrent: isCurrent,
            activeModeReader: () => ref
                .read(liveKitVideoProcessingModeControllerProvider)
                .activeMode,
            activeBackgroundImageAssetReader: () => ref
                .read(liveKitVideoProcessingModeControllerProvider)
                .activeBackgroundImageAsset,
            localBackgroundSelected: () =>
                ref.read(localBackgroundSetupProvider).status.selected,
            pauseCamera: () async {
              if (!isCurrent()) {
                throw const TeacherPresenceAssetRequestSuperseded();
              }
              final media = ref.read(liveKitLocalMediaSessionProvider.notifier);
              await media.setCameraEnabled(false);
              if (!isCurrent()) {
                throw const TeacherPresenceAssetRequestSuperseded();
              }
              final mediaState = ref.read(liveKitLocalMediaSessionProvider);
              if (mediaState.cameraEnabled ||
                  mediaState.hasCameraTrack ||
                  mediaState.failureReasonCode ==
                      'local_media_capture.camera_dispose_failed') {
                throw const LiveBackgroundEffectFailure(
                  LiveBackgroundFailure.cleanupFailed,
                );
              }
            },
            syncPublishedMedia: () async {
              if (!isCurrent()) {
                throw const TeacherPresenceAssetRequestSuperseded();
              }
              await publishController.syncWithCurrentMedia();
              if (!isCurrent()) {
                throw const TeacherPresenceAssetRequestSuperseded();
              }
              if (ref
                      .read(
                        liveClassroomTeacherPublishControllerProvider(
                          classroomId,
                        ),
                      )
                      .phase ==
                  LiveClassroomTeacherPublishPhase.failed) {
                throw const LiveBackgroundEffectFailure(
                  LiveBackgroundFailure.publishSync,
                );
              }
            },
            defaultBackgroundImageAsset: defaultBackgroundImageAsset,
            diagnosticsSink: diagnosticsSink,
          );
      final repository = ref.watch(liveBackgroundRuntimeRepositoryProvider);
      final rebind = LiveBackgroundRebindDiagnostics(
        repository,
        isCurrent: isCurrent,
        explicitAttemptPending: () =>
            controller.hasPendingActivation ||
            ref.read(liveClassroomEffectRequestProvider(classroomId)).busy,
      );
      ref.listen(
        liveKitVideoProcessingModeControllerProvider,
        (previous, next) => rebind.observe(next),
      );
      ref.watch(liveBackgroundLibraryDiagnosticsProvider);
      ref.onDispose(() {
        rebind.dispose();
        closed = true;
        controller.dispose();
      });
      return controller;
    });

final class LiveClassroomVideoEffectsController<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
> {
  LiveClassroomVideoEffectsController({
    required VideoProcessingModeController<CameraTrack, MicrophoneTrack>
    modeController,
    required LiveClassroomActiveVideoProcessingModeReader activeModeReader,
    LiveClassroomActiveBackgroundImageAssetReader?
    activeBackgroundImageAssetReader,
    required LiveClassroomPublishedMediaSync syncPublishedMedia,
    required BackgroundImageAsset defaultBackgroundImageAsset,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
    bool Function()? isCurrent,
    bool Function()? localBackgroundSelected,
    Future<void> Function()? pauseCamera,
  }) : _modeController = modeController,
       _activeModeReader = activeModeReader,
       _activeBackgroundImageAssetReader =
           activeBackgroundImageAssetReader ?? _noActiveBackgroundImageAsset,
       _syncPublishedMedia = syncPublishedMedia,
       _defaultBackgroundImageAsset = defaultBackgroundImageAsset,
       _diagnosticsSink = diagnosticsSink,
       _localBackgroundSelected = localBackgroundSelected ?? _neverSelected,
       _pauseCamera = pauseCamera,
       _isCurrent = isCurrent ?? _alwaysCurrent;

  final VideoProcessingModeController<CameraTrack, MicrophoneTrack>
  _modeController;
  final LiveClassroomActiveVideoProcessingModeReader _activeModeReader;
  final LiveClassroomActiveBackgroundImageAssetReader
  _activeBackgroundImageAssetReader;
  final LiveClassroomPublishedMediaSync _syncPublishedMedia;
  final BackgroundImageAsset _defaultBackgroundImageAsset;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  final bool Function() _localBackgroundSelected;
  final Future<void> Function()? _pauseCamera;

  final bool Function() _isCurrent;
  static bool _alwaysCurrent() => true;
  static bool _neverSelected() => false;
  bool _closed = false;
  void dispose() => _closed = true;
  void _checkCurrent() {
    if (_closed || !_isCurrent()) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
  }

  bool get hasPendingActivation => _pendingActivation != null;

  Future<void>? _pendingActivation;
  bool _publishFailed = false;
  static final Object _attemptKey = Object();

  Future<void> withDiagnosticAttempt(
    LiveBackgroundDiagnosticAttempt attempt,
    Future<void> Function() operation,
  ) => runZoned(operation, zoneValues: {_attemptKey: attempt});

  Future<void> recoverObservedFailure({
    required VirtualBackgroundMode mode,
    required LiveBackgroundFailure failure,
    required bool Function() isCurrent,
    LiveBackgroundDiagnosticAttempt? attempt,
  }) async {
    _checkCurrent();
    if (!isCurrent()) return;
    if (_localBackgroundSelected()) {
      if (mode == VirtualBackgroundMode.none ||
          currentState.requestedMode != mode ||
          currentState.activeMode != mode) {
        return;
      }
      attempt?.record(
        'failed',
        stage: 'output',
        mode: mode.name,
        failure: failure,
      );
      try {
        final pause = _pauseCamera;
        if (pause == null) {
          throw const LiveBackgroundEffectFailure(
            LiveBackgroundFailure.cleanupFailed,
          );
        }
        await pause();
        _checkCurrent();
      } catch (error, stackTrace) {
        if (_closed || !_isCurrent()) return;
        attempt?.record(
          'failed',
          stage: 'cleanup',
          mode: mode.name,
          failure: LiveBackgroundFailure.cleanupFailed,
        );
        Error.throwWithStackTrace(
          const LiveBackgroundEffectFailure(
            LiveBackgroundFailure.cleanupFailed,
          ),
          stackTrace,
        );
      }
      try {
        await _syncPublishedMedia();
        _checkCurrent();
        _publishFailed = false;
        attempt?.record('succeeded', stage: 'cleanup', mode: mode.name);
      } catch (error, stackTrace) {
        if (_closed || !_isCurrent()) return;
        _publishFailed = true;
        attempt?.record(
          'failed',
          stage: 'publish',
          mode: mode.name,
          failure: LiveBackgroundFailure.publishSync,
        );
        Error.throwWithStackTrace(
          const LiveBackgroundEffectFailure(LiveBackgroundFailure.publishSync),
          stackTrace,
        );
      }
      return;
    }
    final restored = await _modeController.reportObservedFailure(
      mode: mode,
      reasonCode: mode == VirtualBackgroundMode.image
          ? 'video_processing_capability.background_image_replacement_runtime_failed'
          : 'video_processing_capability.background_blur_runtime_failed',
      isCurrent: () => !_closed && _isCurrent() && isCurrent(),
      beforeFallback: () => attempt?.record(
        'failed',
        stage: 'output',
        mode: mode.name,
        failure: failure,
      ),
    );
    _checkCurrent();
    if (!restored || !isCurrent()) return;
    if (_modeController.hasPendingCleanup) {
      attempt?.record('deferred', stage: 'cleanup', mode: mode.name);
      return;
    }
    if (!_modeController.hasRestoredNone) {
      attempt?.record(
        'failed',
        stage: 'cleanup',
        mode: mode.name,
        failure: LiveBackgroundFailure.cleanupFailed,
      );
      throw const LiveBackgroundEffectFailure(
        LiveBackgroundFailure.cleanupFailed,
      );
    }
    try {
      await _syncPublishedMedia();
      _checkCurrent();
      if (!isCurrent()) return;
      _publishFailed = false;
      attempt?.record('succeeded', stage: 'fallback', mode: 'none');
    } catch (error, stackTrace) {
      if (_closed || !_isCurrent() || !isCurrent()) return;
      _publishFailed = true;
      attempt?.record(
        'failed',
        stage: 'publish',
        mode: mode.name,
        failure: LiveBackgroundFailure.publishSync,
      );
      Error.throwWithStackTrace(
        const LiveBackgroundEffectFailure(LiveBackgroundFailure.publishSync),
        stackTrace,
      );
    }
  }

  VideoProcessingModeState get currentState => _modeController.currentState;
  bool get canRetry => _publishFailed || _modeController.canRetryLastRequest;

  BackgroundImageAsset get defaultBackgroundImageAsset {
    return _defaultBackgroundImageAsset;
  }

  Future<void> enableBackgroundBlur() {
    return _activate(
      requestedMode: VirtualBackgroundMode.blur,
      requestedAsset: null,
      activation: _modeController.enableBackgroundBlur,
    );
  }

  Future<void> enableBackgroundImageReplacement([BackgroundImageAsset? asset]) {
    final effectiveAsset = asset ?? _defaultBackgroundImageAsset;
    if (!effectiveAsset.hasLoadableUrl) {
      throw ArgumentError.value(
        effectiveAsset.imageUrl,
        'asset.imageUrl',
        'Background image replacement requires a loadable image URL.',
      );
    }
    return _activate(
      requestedMode: VirtualBackgroundMode.image,
      requestedAsset: effectiveAsset,
      activation: () {
        return _modeController.enableBackgroundImageReplacement(effectiveAsset);
      },
    );
  }

  Future<void> retryBackgroundBlur() {
    return _activate(
      requestedMode: VirtualBackgroundMode.blur,
      requestedAsset: null,
      retry: true,
      activation: () =>
          currentState.phase == VideoProcessingModePhase.failed &&
              currentState.requestedMode == VirtualBackgroundMode.blur
          ? _modeController.retryLastRequest()
          : _modeController.enableBackgroundBlur(),
    );
  }

  Future<void> retryBackgroundImageReplacement([BackgroundImageAsset? asset]) {
    final effectiveAsset = asset ?? _defaultBackgroundImageAsset;
    if (!effectiveAsset.hasLoadableUrl) {
      throw ArgumentError('Image URL required');
    }
    return _activate(
      requestedMode: VirtualBackgroundMode.image,
      requestedAsset: effectiveAsset,
      retry: true,
      activation: () =>
          currentState.phase == VideoProcessingModePhase.failed &&
              currentState.requestedMode == VirtualBackgroundMode.image
          ? _modeController.retryLastRequest(imageAsset: effectiveAsset)
          : _modeController.enableBackgroundImageReplacement(effectiveAsset),
    );
  }

  Future<void> disableProcessing() {
    return _activate(
      requestedMode: VirtualBackgroundMode.none,
      requestedAsset: null,
      activation: () async {
        if (currentState.requestedMode == VirtualBackgroundMode.image ||
            _activeModeReader() == VirtualBackgroundMode.image) {
          await _modeController.disableBackgroundImageReplacement();
        } else {
          await _modeController.disableBackgroundBlur();
        }
      },
    );
  }

  Future<void> _activate({
    required VirtualBackgroundMode requestedMode,
    required BackgroundImageAsset? requestedAsset,
    required Future<void> Function() activation,
    bool retry = false,
  }) {
    _checkCurrent();
    final pending = _pendingActivation;
    if (pending != null) return pending;
    final operation = _performActivation(
      requestedMode: requestedMode,
      requestedAsset: requestedAsset,
      activation: activation,
      retry: retry,
      attempt: Zone.current[_attemptKey] as LiveBackgroundDiagnosticAttempt?,
    );
    _pendingActivation = operation;
    return operation.whenComplete(() => _pendingActivation = null);
  }

  Future<void> _performActivation({
    required VirtualBackgroundMode requestedMode,
    required BackgroundImageAsset? requestedAsset,
    required Future<void> Function() activation,
    required bool retry,
    LiveBackgroundDiagnosticAttempt? attempt,
  }) async {
    final stopwatch = Stopwatch()..start();
    final previousActiveMode = _activeModeReader();
    final activeBackgroundImageAsset = _activeBackgroundImageAssetReader();
    final stable =
        currentState.phase == VideoProcessingModePhase.none ||
        currentState.phase == VideoProcessingModePhase.blurEnabled ||
        currentState.phase == VideoProcessingModePhase.imageReplacementEnabled;
    final noopReason = !retry && !_publishFailed && stable
        ? _sameRequestNoopReason(
            requestedMode: requestedMode,
            previousActiveMode: previousActiveMode,
            requestedAsset: requestedAsset,
            activeBackgroundImageAsset: activeBackgroundImageAsset,
          )
        : null;
    if (noopReason != null) {
      _emitActivationCompleted(
        requestedMode: requestedMode,
        previousActiveMode: previousActiveMode,
        requestedAsset: requestedAsset,
        activeBackgroundImageAsset: activeBackgroundImageAsset,
        stopwatch: stopwatch,
        outcome: 'noop',
        noopReason: noopReason,
      );
      return;
    }
    Object? activationError;
    StackTrace? activationStackTrace;
    try {
      await _modeController.withFailureObserver((error) {
        attempt?.record(
          'failed',
          stage: 'processor',
          failure: classifyLiveBackgroundFailure(error),
        );
      }, activation);
      _checkCurrent();
      requireLiveBackgroundOutcome(currentState, requestedMode, requestedAsset);
    } catch (error, stackTrace) {
      activationError = error;
      activationStackTrace = stackTrace;
      attempt?.record(
        'failed',
        stage: 'processor',
        failure: classifyLiveBackgroundFailure(error),
      );
    }
    _checkCurrent();
    var safeToSynchronize = true;
    if (activationError != null &&
        requestedMode != VirtualBackgroundMode.none &&
        _localBackgroundSelected()) {
      try {
        final pause = _pauseCamera;
        if (pause == null) {
          throw const LiveBackgroundEffectFailure(
            LiveBackgroundFailure.cleanupFailed,
          );
        }
        await pause();
      } catch (error, stackTrace) {
        safeToSynchronize = false;
        attempt?.record(
          'failed',
          stage: 'cleanup',
          mode: requestedMode.name,
          failure: LiveBackgroundFailure.cleanupFailed,
        );
        activationError = const LiveBackgroundEffectFailure(
          LiveBackgroundFailure.cleanupFailed,
        );
        activationStackTrace = stackTrace;
      }
      _checkCurrent();
    }
    if (safeToSynchronize &&
        (activationError == null || !_modeController.hasPendingCleanup)) {
      try {
        await _syncPublishedMedia();
        _checkCurrent();
        _publishFailed = false;
      } catch (_, stackTrace) {
        _publishFailed = true;
        attempt?.record(
          'failed',
          stage: 'publish',
          failure: LiveBackgroundFailure.publishSync,
        );
        activationError ??= const LiveBackgroundEffectFailure(
          LiveBackgroundFailure.publishSync,
        );
        activationStackTrace ??= stackTrace;
      }
    }
    _checkCurrent();
    if (activationError == null) {
      try {
        requireLiveBackgroundOutcome(
          currentState,
          requestedMode,
          requestedAsset,
        );
      } catch (error, stackTrace) {
        activationError = error;
        activationStackTrace = stackTrace;
      }
    }
    if (activationError != null) {
      _emitActivationCompleted(
        requestedMode: requestedMode,
        previousActiveMode: previousActiveMode,
        requestedAsset: requestedAsset,
        activeBackgroundImageAsset: activeBackgroundImageAsset,
        stopwatch: stopwatch,
        outcome: 'failure',
        error: activationError,
      );
      Error.throwWithStackTrace(activationError, activationStackTrace!);
    }
    _emitActivationCompleted(
      requestedMode: requestedMode,
      previousActiveMode: previousActiveMode,
      requestedAsset: requestedAsset,
      activeBackgroundImageAsset: activeBackgroundImageAsset,
      stopwatch: stopwatch,
      outcome: currentState.phase == VideoProcessingModePhase.prepared
          ? 'prepared'
          : 'success',
    );
  }

  void _emitActivationCompleted({
    required VirtualBackgroundMode requestedMode,
    required VirtualBackgroundMode previousActiveMode,
    required BackgroundImageAsset? requestedAsset,
    required BackgroundImageAsset? activeBackgroundImageAsset,
    required Stopwatch stopwatch,
    required String outcome,
    String? noopReason,
    Object? error,
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_effect_activation_completed',
        boundary: 'presence_workspace_callback',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: outcome,
        data: <String, Object?>{
          'requested_mode': _modeName(requestedMode),
          'previous_active_mode': _modeName(previousActiveMode),
          'active_mode': _modeName(_activeModeReader()),
          'same_mode_request': previousActiveMode == requestedMode,
          if (requestedAsset != null) 'background_asset_id': requestedAsset.id,
          if (requestedAsset != null)
            'background_image_url_present': requestedAsset.hasLoadableUrl,
          if (requestedAsset != null)
            'same_background_asset_request': backgroundImageAssetRequestMatches(
              activeBackgroundImageAsset,
              requestedAsset,
            ),
          if (activeBackgroundImageAsset != null)
            'active_background_asset_id': activeBackgroundImageAsset.id,
          if (noopReason != null) 'noop_reason': noopReason,
          if (error != null) 'failure_class': error.runtimeType.toString(),
        },
      ),
    );
  }
}

String? _sameRequestNoopReason({
  required VirtualBackgroundMode requestedMode,
  required VirtualBackgroundMode previousActiveMode,
  required BackgroundImageAsset? requestedAsset,
  required BackgroundImageAsset? activeBackgroundImageAsset,
}) {
  if (requestedMode != previousActiveMode) return null;
  return switch (requestedMode) {
    VirtualBackgroundMode.blur ||
    VirtualBackgroundMode.none => 'same_active_mode',
    VirtualBackgroundMode.image =>
      requestedAsset != null &&
              backgroundImageAssetRequestMatches(
                activeBackgroundImageAsset,
                requestedAsset,
              )
          ? 'same_active_background_asset'
          : null,
    VirtualBackgroundMode.unsupported => null,
  };
}

BackgroundImageAsset? _noActiveBackgroundImageAsset() {
  return null;
}

String _modeName(VirtualBackgroundMode mode) {
  return switch (mode) {
    VirtualBackgroundMode.none => 'none',
    VirtualBackgroundMode.blur => 'blur',
    VirtualBackgroundMode.image => 'image',
    VirtualBackgroundMode.unsupported => 'unsupported',
  };
}

enum LiveClassroomEffectRequestPhase {
  idle,
  libraryLoading,
  activating,
  failed,
}

class LiveClassroomEffectRequest {
  const LiveClassroomEffectRequest({
    this.mode = VirtualBackgroundMode.none,
    this.presenceAssetId,
    this.phase = LiveClassroomEffectRequestPhase.idle,
    this.failure,
    this.libraryFailure = false,
  });
  final VirtualBackgroundMode mode;
  final String? presenceAssetId;
  final LiveClassroomEffectRequestPhase phase;
  final LiveBackgroundFailure? failure;
  final bool libraryFailure;
  bool get busy =>
      phase == LiveClassroomEffectRequestPhase.libraryLoading ||
      phase == LiveClassroomEffectRequestPhase.activating;
}

final liveClassroomEffectRequestProvider = StateProvider.autoDispose
    .family<LiveClassroomEffectRequest, String>((ref, classroomId) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      return const LiveClassroomEffectRequest();
    });

LiveBackgroundFailure liveBackgroundModeFailure(
  VideoProcessingModeState state,
) => state.failureReasonCode?.contains('module_reload_required') == true
    ? LiveBackgroundFailure.moduleReloadRequired
    : state.phase == VideoProcessingModePhase.unsupported
    ? LiveBackgroundFailure.unavailable
    : LiveBackgroundFailure.processorInit;

void requireLiveBackgroundOutcome(
  VideoProcessingModeState state,
  VirtualBackgroundMode requestedMode, [
  BackgroundImageAsset? requestedAsset,
]) {
  if (state.phase == VideoProcessingModePhase.failed ||
      state.phase == VideoProcessingModePhase.unsupported ||
      state.phase == VideoProcessingModePhase.disposed) {
    throw LiveBackgroundEffectFailure(liveBackgroundModeFailure(state));
  }
  final prepared = state.phase == VideoProcessingModePhase.prepared;
  final mode = prepared ? state.requestedMode : state.activeMode;
  final asset = prepared
      ? state.requestedBackgroundImageAsset
      : state.activeBackgroundImageAsset;
  if (mode != requestedMode ||
      (requestedMode == VirtualBackgroundMode.image &&
          requestedAsset != null &&
          !backgroundImageAssetRequestMatches(asset, requestedAsset))) {
    throw const LiveBackgroundEffectFailure(
      LiveBackgroundFailure.processorInit,
    );
  }
}

final liveBackgroundLibraryDiagnosticsProvider = Provider.autoDispose<void>((
  ref,
) {
  final scopeKey = ref.watch(
    authSessionScopeProvider.select((scope) => scope.cacheKey),
  );
  final repository = ref.watch(liveBackgroundRuntimeRepositoryProvider);
  var closed = false;
  bool isCurrent() =>
      !closed && ref.read(authSessionScopeProvider).cacheKey == scopeKey;
  LiveBackgroundDiagnosticAttempt? attempt;
  ref.listen(teacherPresenceAssetsControllerProvider, (previous, next) {
    if (!isCurrent()) return;
    if ((next.isLoading || previous == null) && attempt == null) {
      attempt = repository.beginAttempt(
        mode: 'image',
        stage: 'library',
        retry: previous != null,
        isCurrent: isCurrent,
      );
    }
    if (next.isLoading) return;
    final current = attempt;
    attempt = null;
    if (current == null) return;
    if (next.hasError) {
      current.finish(
        'failed',
        failure: classifyLiveBackgroundFailure(next.error!),
      );
    } else {
      current.finish('succeeded');
    }
  }, fireImmediately: true);
  ref.onDispose(() {
    attempt?.finish('view_left');
    closed = true;
  });
});

class LiveBackgroundRebindDiagnostics {
  LiveBackgroundRebindDiagnostics(
    this.repository, {
    required this.isCurrent,
    required this.explicitAttemptPending,
  });
  final LiveBackgroundRuntimeRepository repository;
  final bool Function() isCurrent;
  final bool Function() explicitAttemptPending;
  LiveBackgroundDiagnosticAttempt? _attempt;
  void observe(VideoProcessingModeState next) {
    if (!isCurrent()) return;
    if (explicitAttemptPending()) {
      _attempt?.finish('superseded');
      _attempt = null;
      return;
    }
    final loading =
        next.phase == VideoProcessingModePhase.enablingBlur ||
        next.phase == VideoProcessingModePhase.enablingImageReplacement;
    if (loading && _attempt == null) {
      _attempt = repository.beginAttempt(
        mode: next.requestedMode.name,
        stage: 'processor',
        isCurrent: isCurrent,
      );
    }
    final attempt = _attempt;
    if (attempt == null || loading) return;
    _attempt = null;
    if (next.phase == VideoProcessingModePhase.failed ||
        next.phase == VideoProcessingModePhase.unsupported) {
      attempt.finish('failed', failure: liveBackgroundModeFailure(next));
    } else if (next.phase == VideoProcessingModePhase.prepared) {
      attempt.finish('prepared');
    } else if (next.activeMode == VirtualBackgroundMode.blur ||
        next.activeMode == VirtualBackgroundMode.image) {
      attempt.finish(attempt.usesV2 ? 'prepared' : 'succeeded');
    } else {
      attempt.finish('superseded');
    }
  }

  void dispose() {
    _attempt?.finish('view_left');
    _attempt = null;
  }
}
