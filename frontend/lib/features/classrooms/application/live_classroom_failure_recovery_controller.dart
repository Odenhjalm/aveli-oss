import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';

typedef LiveClassroomRecoveryAction = Future<void> Function();
typedef LiveClassroomLocalMediaStateReader<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
> = LocalMediaSessionState<CameraTrack, MicrophoneTrack> Function();

enum LiveClassroomFailureKind {
  cameraDeviceLost,
  cameraInitializationFailure,
  microphoneLost,
  microphoneInitializationFailure,
  videoProcessorFailure,
  backgroundBlurRuntimeFailure,
  backgroundImageRuntimeFailure,
  transportInterruption,
  providerTransientError,
  rendererTrackLoss,
  permissionRevokedDuringSession,
  unexpectedLocalMediaSessionDisposal,
  unexpectedPublishFailure,
  unexpectedSubscribeFailure,
  runtimeException,
}

enum LiveClassroomFailureRecoveryPhase {
  idle,
  recovering,
  recovered,
  fallbackApplied,
  delegatedToExistingPolicy,
  failedClosed,
}

enum LiveClassroomFailureRecoveryOutcome {
  recovered,
  fallbackApplied,
  delegatedToExistingPolicy,
  failedClosed,
}

enum LiveClassroomFailureRecoveryScope {
  capture,
  processing,
  transport,
  provider,
  rendering,
  publish,
  subscribe,
  runtime,
}

final class LiveClassroomFailureRecoveryPlan extends Equatable {
  const LiveClassroomFailureRecoveryPlan({
    required this.kind,
    required this.scope,
    required this.classification,
    required this.recovery,
    required this.fallback,
    required this.teacherVisibleState,
    required this.learnerVisibleState,
    required this.roomRemainsAlive,
  });

  final LiveClassroomFailureKind kind;
  final LiveClassroomFailureRecoveryScope scope;
  final String classification;
  final String recovery;
  final String fallback;
  final String teacherVisibleState;
  final String learnerVisibleState;
  final bool roomRemainsAlive;

  @override
  List<Object?> get props => [
    kind,
    scope,
    classification,
    recovery,
    fallback,
    teacherVisibleState,
    learnerVisibleState,
    roomRemainsAlive,
  ];
}

final class LiveClassroomFailureRecoveryPolicy {
  const LiveClassroomFailureRecoveryPolicy._();

  static LiveClassroomFailureRecoveryPlan planFor(
    LiveClassroomFailureKind kind,
  ) {
    return _plans[kind]!;
  }

  static List<LiveClassroomFailureRecoveryPlan> get matrix {
    return List<LiveClassroomFailureRecoveryPlan>.unmodifiable(_plans.values);
  }

  static const Map<LiveClassroomFailureKind, LiveClassroomFailureRecoveryPlan>
  _plans = {
    LiveClassroomFailureKind.cameraDeviceLost: LiveClassroomFailureRecoveryPlan(
      kind: LiveClassroomFailureKind.cameraDeviceLost,
      scope: LiveClassroomFailureRecoveryScope.capture,
      classification: 'capture.camera_device_lost',
      recovery: 'refresh_devices_and_reselect_camera',
      fallback: 'camera_disabled_publish_sync',
      teacherVisibleState: 'camera_unavailable_or_camera_off',
      learnerVisibleState: 'teacher_camera_off',
      roomRemainsAlive: true,
    ),
    LiveClassroomFailureKind.cameraInitializationFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.cameraInitializationFailure,
          scope: LiveClassroomFailureRecoveryScope.capture,
          classification: 'capture.camera_initialization_failure',
          recovery: 'retry_selected_camera',
          fallback: 'camera_disabled_publish_sync',
          teacherVisibleState: 'camera_unavailable_or_camera_off',
          learnerVisibleState: 'teacher_camera_off',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.microphoneLost: LiveClassroomFailureRecoveryPlan(
      kind: LiveClassroomFailureKind.microphoneLost,
      scope: LiveClassroomFailureRecoveryScope.capture,
      classification: 'capture.microphone_lost',
      recovery: 'refresh_devices_and_reselect_microphone',
      fallback: 'microphone_disabled_publish_sync',
      teacherVisibleState: 'microphone_unavailable_or_muted',
      learnerVisibleState: 'teacher_microphone_off',
      roomRemainsAlive: true,
    ),
    LiveClassroomFailureKind.microphoneInitializationFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.microphoneInitializationFailure,
          scope: LiveClassroomFailureRecoveryScope.capture,
          classification: 'capture.microphone_initialization_failure',
          recovery: 'retry_selected_microphone',
          fallback: 'microphone_disabled_publish_sync',
          teacherVisibleState: 'microphone_unavailable_or_muted',
          learnerVisibleState: 'teacher_microphone_off',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.videoProcessorFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.videoProcessorFailure,
          scope: LiveClassroomFailureRecoveryScope.processing,
          classification: 'processing.processor_failure',
          recovery: 'restore_none_processor',
          fallback: 'continue_publishing_raw_video',
          teacherVisibleState: 'processor_disabled',
          learnerVisibleState: 'teacher_video_continues_without_effect',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.backgroundBlurRuntimeFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.backgroundBlurRuntimeFailure,
          scope: LiveClassroomFailureRecoveryScope.processing,
          classification: 'processing.background_blur_runtime_failure',
          recovery: 'restore_none_processor',
          fallback: 'continue_publishing_raw_video',
          teacherVisibleState: 'blur_disabled',
          learnerVisibleState: 'teacher_video_continues_without_blur',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.backgroundImageRuntimeFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.backgroundImageRuntimeFailure,
          scope: LiveClassroomFailureRecoveryScope.processing,
          classification: 'processing.background_image_runtime_failure',
          recovery: 'restore_none_processor',
          fallback: 'continue_publishing_raw_video',
          teacherVisibleState: 'background_image_disabled',
          learnerVisibleState: 'teacher_video_continues_without_background',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.transportInterruption:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.transportInterruption,
          scope: LiveClassroomFailureRecoveryScope.transport,
          classification: 'transport.interruption',
          recovery: 'delegate_to_existing_transport_policy',
          fallback: 'waiting_for_transport_state',
          teacherVisibleState: 'transport_recovering',
          learnerVisibleState: 'transport_recovering',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.providerTransientError:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.providerTransientError,
          scope: LiveClassroomFailureRecoveryScope.provider,
          classification: 'provider.transient_error',
          recovery: 'delegate_to_existing_transport_policy',
          fallback: 'provider_failure_state',
          teacherVisibleState: 'transport_recovering',
          learnerVisibleState: 'transport_recovering',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.rendererTrackLoss:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.rendererTrackLoss,
          scope: LiveClassroomFailureRecoveryScope.rendering,
          classification: 'rendering.track_loss',
          recovery: 'delegate_to_existing_surface_state',
          fallback: 'waiting_or_camera_off_placeholder',
          teacherVisibleState: 'video_surface_placeholder',
          learnerVisibleState: 'video_surface_placeholder',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.permissionRevokedDuringSession:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.permissionRevokedDuringSession,
          scope: LiveClassroomFailureRecoveryScope.capture,
          classification: 'capture.permission_revoked_during_session',
          recovery: 'disable_local_tracks_and_sync_publish',
          fallback: 'session_continues_without_denied_media',
          teacherVisibleState: 'permission_denied_or_media_off',
          learnerVisibleState: 'teacher_media_off',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.unexpectedLocalMediaSessionDisposal:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.unexpectedLocalMediaSessionDisposal,
          scope: LiveClassroomFailureRecoveryScope.runtime,
          classification: 'runtime.local_media_disposed',
          recovery: 'deterministic_runtime_cleanup',
          fallback: 'fail_closed_runtime_unavailable',
          teacherVisibleState: 'video_unavailable',
          learnerVisibleState: 'teacher_disconnected_or_waiting',
          roomRemainsAlive: false,
        ),
    LiveClassroomFailureKind.unexpectedPublishFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.unexpectedPublishFailure,
          scope: LiveClassroomFailureRecoveryScope.publish,
          classification: 'publish.unexpected_failure',
          recovery: 'sync_current_processed_media',
          fallback: 'publish_failure_state',
          teacherVisibleState: 'publish_failed_or_waiting_transport',
          learnerVisibleState: 'waiting_for_teacher_media',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.unexpectedSubscribeFailure:
        LiveClassroomFailureRecoveryPlan(
          kind: LiveClassroomFailureKind.unexpectedSubscribeFailure,
          scope: LiveClassroomFailureRecoveryScope.subscribe,
          classification: 'subscribe.unexpected_failure',
          recovery: 'sync_subscription_with_transport',
          fallback: 'subscribe_failure_state',
          teacherVisibleState: 'teacher_runtime_unchanged',
          learnerVisibleState: 'waiting_for_teacher_or_subscribe_failed',
          roomRemainsAlive: true,
        ),
    LiveClassroomFailureKind.runtimeException: LiveClassroomFailureRecoveryPlan(
      kind: LiveClassroomFailureKind.runtimeException,
      scope: LiveClassroomFailureRecoveryScope.runtime,
      classification: 'runtime.unexpected_exception',
      recovery: 'deterministic_runtime_cleanup',
      fallback: 'fail_closed_runtime_unavailable',
      teacherVisibleState: 'session_ended_or_unavailable',
      learnerVisibleState: 'teacher_disconnected_or_waiting',
      roomRemainsAlive: false,
    ),
  };
}

final class LiveClassroomFailureRecoveryRecord extends Equatable {
  const LiveClassroomFailureRecoveryRecord({
    required this.plan,
    required this.outcome,
    this.reasonCode,
  });

  final LiveClassroomFailureRecoveryPlan plan;
  final LiveClassroomFailureRecoveryOutcome outcome;
  final String? reasonCode;

  LiveClassroomFailureKind get kind => plan.kind;

  bool get roomRemainsAlive {
    return outcome == LiveClassroomFailureRecoveryOutcome.failedClosed
        ? false
        : plan.roomRemainsAlive;
  }

  @override
  List<Object?> get props => [plan, outcome, reasonCode, roomRemainsAlive];
}

final class LiveClassroomFailureRecoveryState extends Equatable {
  const LiveClassroomFailureRecoveryState({
    required this.phase,
    this.latestRecord,
  });

  const LiveClassroomFailureRecoveryState.initial()
    : phase = LiveClassroomFailureRecoveryPhase.idle,
      latestRecord = null;

  final LiveClassroomFailureRecoveryPhase phase;
  final LiveClassroomFailureRecoveryRecord? latestRecord;

  @override
  List<Object?> get props => [phase, latestRecord];
}

abstract interface class LiveClassroomFailureRecoveryObserver {
  void record(
    LiveClassroomFailureRecoveryRecord record, {
    Object? error,
    StackTrace? stackTrace,
  });
}

abstract interface class LiveClassroomFailureRecoveryCommands {
  Future<LiveClassroomFailureRecoveryRecord> recover(
    LiveClassroomFailureKind kind, {
    String? reasonCode,
    Object? error,
    StackTrace? stackTrace,
  });
}

final class AveliLiveClassroomFailureRecoveryObserver
    implements LiveClassroomFailureRecoveryObserver {
  const AveliLiveClassroomFailureRecoveryObserver();

  @override
  void record(
    LiveClassroomFailureRecoveryRecord record, {
    Object? error,
    StackTrace? stackTrace,
  }) {
    AveliObservability.emit(
      eventName: 'live_classroom_failure_recovery',
      category: ObservabilityCategory.media,
      phase: record.plan.classification,
      owner: 'live_classroom_failure_recovery',
      outcome: record.outcome.name,
      severity:
          record.outcome == LiveClassroomFailureRecoveryOutcome.failedClosed
          ? ObservabilitySeverity.error
          : ObservabilitySeverity.warning,
      data: <String, Object?>{
        'failure_kind': record.kind.name,
        'scope': record.plan.scope.name,
        'recovery': record.plan.recovery,
        'fallback': record.plan.fallback,
        'teacher_visible_state': record.plan.teacherVisibleState,
        'learner_visible_state': record.plan.learnerVisibleState,
        'room_remains_alive': record.roomRemainsAlive,
        if (record.reasonCode != null) 'reason_code': record.reasonCode,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }
}

final liveClassroomTeacherFailureRecoveryControllerProvider =
    StateNotifierProvider.autoDispose.family<
      LiveClassroomFailureRecoveryController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >,
      LiveClassroomFailureRecoveryState,
      String
    >((ref, classroomId) {
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      final videoEffectsController = ref.watch(
        liveClassroomVideoEffectsControllerProvider(classroomId),
      );
      return LiveClassroomFailureRecoveryController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        localMediaSession: localMediaSession,
        localMediaStateReader: () {
          return ref.read(liveKitLocalMediaSessionProvider);
        },
        syncPublishedMedia: publishController.syncWithCurrentMedia,
        disableProcessing: videoEffectsController.disableProcessing,
        cleanupRuntime: () async {
          await publishController.disconnect();
          await localMediaSession.disposeSession();
        },
      );
    });

final liveClassroomLearnerFailureRecoveryControllerProvider =
    StateNotifierProvider.autoDispose.family<
      LiveClassroomFailureRecoveryController<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >,
      LiveClassroomFailureRecoveryState,
      String
    >((ref, classroomId) {
      final subscribeController = ref.watch(
        liveClassroomLearnerSubscribeControllerProvider(classroomId).notifier,
      );
      return LiveClassroomFailureRecoveryController<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >(
        syncSubscribe: subscribeController.syncWithTransport,
        cleanupRuntime: subscribeController.disconnect,
      );
    });

class LiveClassroomFailureRecoveryController<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    extends StateNotifier<LiveClassroomFailureRecoveryState>
    implements LiveClassroomFailureRecoveryCommands {
  LiveClassroomFailureRecoveryController({
    LocalMediaSession<CameraTrack, MicrophoneTrack>? localMediaSession,
    LiveClassroomLocalMediaStateReader<CameraTrack, MicrophoneTrack>?
    localMediaStateReader,
    LiveClassroomRecoveryAction? syncPublishedMedia,
    LiveClassroomRecoveryAction? disableProcessing,
    LiveClassroomRecoveryAction? syncSubscribe,
    LiveClassroomRecoveryAction? cleanupRuntime,
    LiveClassroomFailureRecoveryObserver observer =
        const AveliLiveClassroomFailureRecoveryObserver(),
  }) : _localMediaSession = localMediaSession,
       _localMediaStateReader = localMediaStateReader,
       _syncPublishedMedia = syncPublishedMedia,
       _disableProcessing = disableProcessing,
       _syncSubscribe = syncSubscribe,
       _cleanupRuntime = cleanupRuntime,
       _observer = observer,
       super(const LiveClassroomFailureRecoveryState.initial());

  final LocalMediaSession<CameraTrack, MicrophoneTrack>? _localMediaSession;
  final LiveClassroomLocalMediaStateReader<CameraTrack, MicrophoneTrack>?
  _localMediaStateReader;
  final LiveClassroomRecoveryAction? _syncPublishedMedia;
  final LiveClassroomRecoveryAction? _disableProcessing;
  final LiveClassroomRecoveryAction? _syncSubscribe;
  final LiveClassroomRecoveryAction? _cleanupRuntime;
  final LiveClassroomFailureRecoveryObserver _observer;

  @override
  Future<LiveClassroomFailureRecoveryRecord> recover(
    LiveClassroomFailureKind kind, {
    String? reasonCode,
    Object? error,
    StackTrace? stackTrace,
  }) async {
    final plan = LiveClassroomFailureRecoveryPolicy.planFor(kind);
    _setPhase(LiveClassroomFailureRecoveryPhase.recovering);
    try {
      final outcome = await _execute(plan);
      return _record(
        plan: plan,
        outcome: outcome,
        reasonCode: reasonCode,
        error: error,
        stackTrace: stackTrace,
      );
    } catch (recoveryError, recoveryStackTrace) {
      return _record(
        plan: plan,
        outcome: LiveClassroomFailureRecoveryOutcome.failedClosed,
        reasonCode: reasonCode ?? 'live_classroom_failure_recovery.failed',
        error: error ?? recoveryError,
        stackTrace: stackTrace ?? recoveryStackTrace,
      );
    }
  }

  Future<LiveClassroomFailureRecoveryOutcome> _execute(
    LiveClassroomFailureRecoveryPlan plan,
  ) {
    switch (plan.kind) {
      case LiveClassroomFailureKind.cameraDeviceLost:
      case LiveClassroomFailureKind.cameraInitializationFailure:
        return _recoverCamera();
      case LiveClassroomFailureKind.microphoneLost:
      case LiveClassroomFailureKind.microphoneInitializationFailure:
        return _recoverMicrophone();
      case LiveClassroomFailureKind.videoProcessorFailure:
      case LiveClassroomFailureKind.backgroundBlurRuntimeFailure:
      case LiveClassroomFailureKind.backgroundImageRuntimeFailure:
        return _recoverProcessor();
      case LiveClassroomFailureKind.permissionRevokedDuringSession:
        return _recoverPermissionRevoked();
      case LiveClassroomFailureKind.unexpectedPublishFailure:
        return _recoverPublish();
      case LiveClassroomFailureKind.unexpectedSubscribeFailure:
        return _recoverSubscribe();
      case LiveClassroomFailureKind.unexpectedLocalMediaSessionDisposal:
      case LiveClassroomFailureKind.runtimeException:
        return _cleanupRuntimeFailure();
      case LiveClassroomFailureKind.transportInterruption:
      case LiveClassroomFailureKind.providerTransientError:
      case LiveClassroomFailureKind.rendererTrackLoss:
        return Future.value(
          LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy,
        );
    }
  }

  Future<LiveClassroomFailureRecoveryOutcome> _recoverCamera() async {
    final session = _localMediaSession;
    final readState = _localMediaStateReader;
    if (session == null || readState == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await session.refreshDevices();
    final selectedCameraId = readState().selectedCameraId;
    if (selectedCameraId == null) {
      await session.setCameraEnabled(false);
      await _syncPublishedMedia?.call();
      return LiveClassroomFailureRecoveryOutcome.fallbackApplied;
    }
    await session.selectCamera(selectedCameraId);
    final recovered = readState().hasCameraTrack;
    if (!recovered) {
      await session.setCameraEnabled(false);
    }
    await _syncPublishedMedia?.call();
    return recovered
        ? LiveClassroomFailureRecoveryOutcome.recovered
        : LiveClassroomFailureRecoveryOutcome.fallbackApplied;
  }

  Future<LiveClassroomFailureRecoveryOutcome> _recoverMicrophone() async {
    final session = _localMediaSession;
    final readState = _localMediaStateReader;
    if (session == null || readState == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await session.refreshDevices();
    final selectedMicrophoneId = readState().selectedMicrophoneId;
    if (selectedMicrophoneId == null) {
      await session.setMicrophoneEnabled(false);
      await _syncPublishedMedia?.call();
      return LiveClassroomFailureRecoveryOutcome.fallbackApplied;
    }
    await session.selectMicrophone(selectedMicrophoneId);
    final recovered = readState().hasMicrophoneTrack;
    if (!recovered) {
      await session.setMicrophoneEnabled(false);
    }
    await _syncPublishedMedia?.call();
    return recovered
        ? LiveClassroomFailureRecoveryOutcome.recovered
        : LiveClassroomFailureRecoveryOutcome.fallbackApplied;
  }

  Future<LiveClassroomFailureRecoveryOutcome> _recoverProcessor() async {
    final disableProcessing = _disableProcessing;
    if (disableProcessing == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await disableProcessing();
    return LiveClassroomFailureRecoveryOutcome.fallbackApplied;
  }

  Future<LiveClassroomFailureRecoveryOutcome>
  _recoverPermissionRevoked() async {
    final session = _localMediaSession;
    if (session == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await session.setCameraEnabled(false);
    await session.setMicrophoneEnabled(false);
    await _syncPublishedMedia?.call();
    return LiveClassroomFailureRecoveryOutcome.fallbackApplied;
  }

  Future<LiveClassroomFailureRecoveryOutcome> _recoverPublish() async {
    final syncPublishedMedia = _syncPublishedMedia;
    if (syncPublishedMedia == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await syncPublishedMedia();
    return LiveClassroomFailureRecoveryOutcome.recovered;
  }

  Future<LiveClassroomFailureRecoveryOutcome> _recoverSubscribe() async {
    final syncSubscribe = _syncSubscribe;
    if (syncSubscribe == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await syncSubscribe();
    return LiveClassroomFailureRecoveryOutcome.recovered;
  }

  Future<LiveClassroomFailureRecoveryOutcome> _cleanupRuntimeFailure() async {
    final cleanupRuntime = _cleanupRuntime;
    if (cleanupRuntime == null) {
      return LiveClassroomFailureRecoveryOutcome.failedClosed;
    }
    await cleanupRuntime();
    return LiveClassroomFailureRecoveryOutcome.failedClosed;
  }

  LiveClassroomFailureRecoveryRecord _record({
    required LiveClassroomFailureRecoveryPlan plan,
    required LiveClassroomFailureRecoveryOutcome outcome,
    required String? reasonCode,
    required Object? error,
    required StackTrace? stackTrace,
  }) {
    final record = LiveClassroomFailureRecoveryRecord(
      plan: plan,
      outcome: outcome,
      reasonCode: reasonCode,
    );
    _observer.record(record, error: error, stackTrace: stackTrace);
    _setState(
      LiveClassroomFailureRecoveryState(
        phase: _phaseForOutcome(outcome),
        latestRecord: record,
      ),
    );
    return record;
  }

  void _setPhase(LiveClassroomFailureRecoveryPhase phase) {
    _setState(
      LiveClassroomFailureRecoveryState(
        phase: phase,
        latestRecord: state.latestRecord,
      ),
    );
  }

  void _setState(LiveClassroomFailureRecoveryState nextState) {
    if (!mounted) return;
    state = nextState;
  }

  static LiveClassroomFailureRecoveryPhase _phaseForOutcome(
    LiveClassroomFailureRecoveryOutcome outcome,
  ) {
    switch (outcome) {
      case LiveClassroomFailureRecoveryOutcome.recovered:
        return LiveClassroomFailureRecoveryPhase.recovered;
      case LiveClassroomFailureRecoveryOutcome.fallbackApplied:
        return LiveClassroomFailureRecoveryPhase.fallbackApplied;
      case LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy:
        return LiveClassroomFailureRecoveryPhase.delegatedToExistingPolicy;
      case LiveClassroomFailureRecoveryOutcome.failedClosed:
        return LiveClassroomFailureRecoveryPhase.failedClosed;
    }
  }
}
