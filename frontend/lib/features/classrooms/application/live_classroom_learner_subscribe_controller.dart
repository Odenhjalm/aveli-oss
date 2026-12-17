import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/observability/unhandled_error_reporter.dart';
import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';

final liveClassroomLearnerSubscribeFeatureFlagProvider = Provider<bool>((ref) {
  return ref.watch(liveClassroomRuntimeActivationProvider);
});

final AutoDisposeStateNotifierProviderFamily<
  LiveClassroomLearnerSubscribeController<
    livekit.RemoteVideoTrack,
    livekit.RemoteAudioTrack
  >,
  LiveClassroomLearnerSubscribeState<
    livekit.RemoteVideoTrack,
    livekit.RemoteAudioTrack
  >,
  String
>
liveClassroomLearnerSubscribeControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomLearnerSubscribeController<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >,
      LiveClassroomLearnerSubscribeState<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >,
      String
    >((ref, classroomId) {
      final transportSession = ref.watch(
        liveClassroomTransportSessionProvider(classroomId),
      );
      final subscribeBoundary =
          transportSession.roomBoundary
              as LiveClassroomLearnerSubscribeRoomBoundary<
                livekit.RemoteVideoTrack,
                livekit.RemoteAudioTrack
              >;
      final enabled = ref.watch(
        liveClassroomLearnerSubscribeFeatureFlagProvider,
      );
      return LiveClassroomLearnerSubscribeController<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >(
        transportController: transportSession.controller,
        subscribeBoundary: subscribeBoundary,
        enabled: enabled,
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
        failureRecoveryResolver: () => ref.read(
          liveClassroomLearnerFailureRecoveryControllerProvider(
            classroomId,
          ).notifier,
        ),
      );
    });

enum LiveClassroomLearnerSubscribePhase {
  idle,
  disabled,
  waitingForTransport,
  waitingForTeacher,
  subscribing,
  subscribed,
  unsubscribing,
  unsubscribed,
  failed,
  disposed,
}

final class LiveClassroomLearnerSubscribeState<
  VideoTrack extends Object,
  AudioTrack extends Object
>
    extends Equatable {
  const LiveClassroomLearnerSubscribeState({
    required this.phase,
    required this.teacherDisconnected,
    this.teacherParticipantId,
    this.remoteVideoTrack,
    this.remoteAudioTrack,
    this.failureReasonCode,
    this.teacherVideoOverdue = false,
    this.audioPlaybackBlocked = false,
    this.audioPlaybackGestureGiven = false,
  });

  const LiveClassroomLearnerSubscribeState.initial()
    : phase = LiveClassroomLearnerSubscribePhase.idle,
      teacherDisconnected = false,
      teacherParticipantId = null,
      remoteVideoTrack = null,
      remoteAudioTrack = null,
      failureReasonCode = null,
      teacherVideoOverdue = false,
      audioPlaybackBlocked = false,
      audioPlaybackGestureGiven = false;

  static const Object _unset = Object();

  final LiveClassroomLearnerSubscribePhase phase;
  final String? teacherParticipantId;
  final LiveClassroomRemoteTrackSnapshot<VideoTrack>? remoteVideoTrack;
  final LiveClassroomRemoteTrackSnapshot<AudioTrack>? remoteAudioTrack;
  final bool teacherDisconnected;
  final String? failureReasonCode;

  final bool teacherVideoOverdue;

  final bool audioPlaybackBlocked;

  final bool audioPlaybackGestureGiven;

  bool get audioPlaybackPromptVisible =>
      audioPlaybackBlocked && !audioPlaybackGestureGiven;

  bool get hasRemoteVideo => remoteVideoTrack != null;

  bool get hasRemoteAudio => remoteAudioTrack != null;

  bool get hasAnyRemoteTrack => hasRemoteVideo || hasRemoteAudio;

  bool get teacherCameraOff {
    final video = remoteVideoTrack;
    return video == null || video.muted;
  }

  bool get teacherMicrophoneOff {
    final audio = remoteAudioTrack;
    return audio == null || audio.muted;
  }

  LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack> copyWith({
    LiveClassroomLearnerSubscribePhase? phase,
    Object? teacherParticipantId = _unset,
    Object? remoteVideoTrack = _unset,
    Object? remoteAudioTrack = _unset,
    bool? teacherDisconnected,
    Object? failureReasonCode = _unset,
    bool? teacherVideoOverdue,
    bool? audioPlaybackBlocked,
    bool? audioPlaybackGestureGiven,
  }) {
    return LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack>(
      teacherVideoOverdue: teacherVideoOverdue ?? this.teacherVideoOverdue,
      audioPlaybackBlocked: audioPlaybackBlocked ?? this.audioPlaybackBlocked,
      audioPlaybackGestureGiven:
          audioPlaybackGestureGiven ?? this.audioPlaybackGestureGiven,
      phase: phase ?? this.phase,
      teacherParticipantId: teacherParticipantId == _unset
          ? this.teacherParticipantId
          : teacherParticipantId as String?,
      remoteVideoTrack: remoteVideoTrack == _unset
          ? this.remoteVideoTrack
          : remoteVideoTrack as LiveClassroomRemoteTrackSnapshot<VideoTrack>?,
      remoteAudioTrack: remoteAudioTrack == _unset
          ? this.remoteAudioTrack
          : remoteAudioTrack as LiveClassroomRemoteTrackSnapshot<AudioTrack>?,
      teacherDisconnected: teacherDisconnected ?? this.teacherDisconnected,
      failureReasonCode: failureReasonCode == _unset
          ? this.failureReasonCode
          : failureReasonCode as String?,
    );
  }

  @override
  List<Object?> get props => [
    phase,
    teacherParticipantId,
    remoteVideoTrack?.publicationId,
    remoteVideoTrack?.trackId,
    remoteVideoTrack?.muted,
    remoteAudioTrack?.publicationId,
    remoteAudioTrack?.trackId,
    remoteAudioTrack?.muted,
    teacherDisconnected,
    failureReasonCode,
    teacherVideoOverdue,
    audioPlaybackBlocked,
    audioPlaybackGestureGiven,
  ];
}

class LiveClassroomLearnerSubscribeController<
  VideoTrack extends Object,
  AudioTrack extends Object
>
    extends
        StateNotifier<
          LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack>
        > {
  LiveClassroomLearnerSubscribeController({
    required LiveClassroomTransportController transportController,
    required LiveClassroomLearnerSubscribeRoomBoundary<VideoTrack, AudioTrack>
    subscribeBoundary,
    required bool enabled,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
    LiveClassroomFailureRecoveryCommands Function()? failureRecoveryResolver,
    Duration teacherVideoWaitTimeout = const Duration(seconds: 30),
    Timer Function(Duration, void Function())? timerFactory,
  }) : _transportController = transportController,
       _subscribeBoundary = subscribeBoundary,
       _enabled = enabled,
       _diagnosticsSink = diagnosticsSink,
       _failureRecoveryResolver = failureRecoveryResolver,
       _teacherVideoWaitTimeout = teacherVideoWaitTimeout,
       _timerFactory = timerFactory ?? Timer.new,
       super(
         LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack>.initial(),
       );

  final LiveClassroomTransportController _transportController;
  final LiveClassroomLearnerSubscribeRoomBoundary<VideoTrack, AudioTrack>
  _subscribeBoundary;
  final bool _enabled;
  final Duration _teacherVideoWaitTimeout;
  final Timer Function(Duration, void Function()) _timerFactory;
  Timer? _teacherVideoWaitTimer;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  final LiveClassroomFailureRecoveryCommands Function()?
  _failureRecoveryResolver;
  bool _failureRecoveryInFlight = false;

  StreamSubscription<
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>
  >?
  _subscribeEvents;
  bool _closed = false;
  bool _syncInFlight = false;

  Future<void> start() async {
    if (_closed) return;
    if (!_enabled) {
      _setDisabled();
      return;
    }
    _attachSubscribeEvents();
    await _transportController.connect();
    await syncWithTransport();
  }

  Future<void> syncWithTransport() async {
    if (_closed) return;
    _syncInFlight = true;
    try {
      await _syncWithTransportUnguarded();
    } finally {
      _syncInFlight = false;
    }
  }

  Future<void> _syncWithTransportUnguarded() async {
    final stopwatch = Stopwatch()..start();
    if (!_enabled) {
      _setDisabled();
      _emitSubscribeSyncCompleted(stopwatch: stopwatch, outcome: 'disabled');
      return;
    }
    if (!_transportController.state.isConnected) {
      await _clearSubscription(
        phase: LiveClassroomLearnerSubscribePhase.waitingForTransport,
      );
      _emitSubscribeSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'waiting_for_transport',
      );
      return;
    }
    if (!_transportController.state.hasParticipantAuthority) {
      await _failAndCleanup(
        'live_classroom_learner_subscribe.participant_required',
      );
      _emitSubscribeSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'failure',
        reasonCode: 'live_classroom_learner_subscribe.participant_required',
      );
      return;
    }

    _attachSubscribeEvents();
    _setState(
      state.copyWith(
        phase: LiveClassroomLearnerSubscribePhase.subscribing,
        failureReasonCode: null,
      ),
    );
    try {
      await _subscribeBoundary.beginLearnerSubscription();
      _setState(
        state.copyWith(
          phase: state.hasAnyRemoteTrack
              ? LiveClassroomLearnerSubscribePhase.subscribed
              : LiveClassroomLearnerSubscribePhase.waitingForTeacher,
          failureReasonCode: null,
        ),
      );
      _emitSubscribeSyncCompleted(stopwatch: stopwatch, outcome: 'success');
    } catch (error, stackTrace) {
      await _failAndCleanup(
        'live_classroom_learner_subscribe.subscribe_failed',
      );
      _emitSubscribeSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'failure',
        reasonCode: 'live_classroom_learner_subscribe.subscribe_failed',
        error: error,
      );
      await _requestFailureRecovery(error: error, stackTrace: stackTrace);
    }
  }

  Future<void> _requestFailureRecovery({
    required Object error,
    required StackTrace stackTrace,
    String reasonCode = 'live_classroom_learner_subscribe.subscribe_failed',
  }) async {
    final resolve = _failureRecoveryResolver;
    if (resolve == null || _failureRecoveryInFlight) return;
    _failureRecoveryInFlight = true;
    try {
      await resolve().recover(
        LiveClassroomFailureKind.unexpectedSubscribeFailure,
        reasonCode: reasonCode,
        error: error,
        stackTrace: stackTrace,
      );
    } catch (_) {
    } finally {
      _failureRecoveryInFlight = false;
    }
  }

  Future<void> reconnect() async {
    if (_closed) return;
    await _clearSubscription(
      phase: LiveClassroomLearnerSubscribePhase.waitingForTransport,
    );
    await _transportController.reconnect();
    await syncWithTransport();
  }

  Future<void> restoreAfterTransportReconnect() async {
    if (_closed) return;
    await _clearSubscription(
      phase: LiveClassroomLearnerSubscribePhase.waitingForTransport,
    );
    await syncWithTransport();
  }

  Future<void> disconnect() async {
    if (_closed) return;
    await _clearSubscription(
      phase: LiveClassroomLearnerSubscribePhase.unsubscribed,
    );
    await _transportController.disconnect();
  }

  Future<void> disposeSubscribe() async {
    if (_closed) return;
    await _clearSubscription(
      phase: LiveClassroomLearnerSubscribePhase.unsubscribed,
    );
    _closed = true;
    await _subscribeEvents?.cancel();
    _setState(
      state.copyWith(
        phase: LiveClassroomLearnerSubscribePhase.disposed,
        failureReasonCode: null,
      ),
    );
  }

  @override
  void dispose() {
    _cancelTeacherVideoWaitTimer();
    unawaited(disposeSubscribe());
    super.dispose();
  }

  void _attachSubscribeEvents() {
    _subscribeEvents ??= _subscribeBoundary.learnerEvents.listen(
      _handleSubscribeEvent,
      onError: _handleSubscribeStreamError,
    );
  }

  void _handleSubscribeStreamError(Object error, StackTrace stackTrace) {
    reportUnhandledError(
      source: 'live_classroom_learner_subscribe.event_stream',
      error: error,
      stackTrace: stackTrace,
    );
    if (_closed) return;
    unawaited(_containSubscribeStreamError(error, stackTrace));
  }

  Future<void> _containSubscribeStreamError(
    Object error,
    StackTrace stackTrace,
  ) async {
    if (_failureRecoveryInFlight || _syncInFlight) return;
    try {
      await _failAndCleanup(
        'live_classroom_learner_subscribe.event_stream_error',
      );
      await _requestFailureRecovery(
        error: error,
        stackTrace: stackTrace,
        reasonCode: 'live_classroom_learner_subscribe.event_stream_error',
      );
    } catch (_) {
    }
  }

  void _handleSubscribeEvent(
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack> event,
  ) {
    if (_closed) return;
    switch (event.type) {
      case LiveClassroomLearnerSubscribeBoundaryEventType.participantConnected:
        _handleParticipantConnected(event.participantId);
      case LiveClassroomLearnerSubscribeBoundaryEventType
          .participantDisconnected:
        _handleParticipantDisconnected(event.participantId);
      case LiveClassroomLearnerSubscribeBoundaryEventType.trackSubscribed:
        _handleTrackSubscribed(event);
      case LiveClassroomLearnerSubscribeBoundaryEventType.trackUnsubscribed:
        _handleTrackRemoved(event);
      case LiveClassroomLearnerSubscribeBoundaryEventType.trackMuted:
        _handleTrackMuted(event, muted: true);
      case LiveClassroomLearnerSubscribeBoundaryEventType.trackUnmuted:
        _handleTrackMuted(event, muted: false);
      case LiveClassroomLearnerSubscribeBoundaryEventType
          .audioPlaybackStatusChanged:
        _handleAudioPlaybackStatus(event.canPlaybackAudio ?? true);
    }
  }

  void _handleAudioPlaybackStatus(bool canPlayback) {
    _setState(state.copyWith(audioPlaybackBlocked: !canPlayback));
  }

  Future<void> startAudioPlayback() async {
    if (_closed) return;
    _setState(state.copyWith(audioPlaybackGestureGiven: true));
    try {
      await _subscribeBoundary.startRemoteAudioPlayback();
    } catch (error, stackTrace) {
      reportUnhandledError(
        source: 'live_classroom_learner_subscribe.start_audio_playback',
        error: error,
        stackTrace: stackTrace,
      );
    }
  }

  void _handleParticipantConnected(String participantId) {
    if (!_acceptsParticipant(participantId)) return;
    _setState(
      state.copyWith(
        teacherParticipantId: participantId,
        teacherDisconnected: false,
        phase: state.hasAnyRemoteTrack
            ? LiveClassroomLearnerSubscribePhase.subscribed
            : LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        failureReasonCode: null,
      ),
    );
  }

  void _handleParticipantDisconnected(String participantId) {
    final currentParticipantId = state.teacherParticipantId;
    if (currentParticipantId != null && currentParticipantId != participantId) {
      return;
    }
    _setState(
      state.copyWith(
        teacherParticipantId: participantId,
        remoteVideoTrack: null,
        remoteAudioTrack: null,
        teacherDisconnected: true,
        phase: LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        failureReasonCode: null,
        audioPlaybackBlocked: false,
      ),
    );
  }

  void _handleTrackSubscribed(
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack> event,
  ) {
    if (!_acceptsParticipant(event.participantId)) return;
    if (event.kind == LiveClassroomRemoteTrackKind.video) {
      _setState(
        state.copyWith(
          teacherParticipantId: event.participantId,
          remoteVideoTrack: event.videoTrack,
          teacherDisconnected: false,
          phase: LiveClassroomLearnerSubscribePhase.subscribed,
          failureReasonCode: null,
        ),
      );
      _emitRemoteTrackReceived(event, trackKind: 'video');
      return;
    }
    if (event.kind == LiveClassroomRemoteTrackKind.audio) {
      _setState(
        state.copyWith(
          teacherParticipantId: event.participantId,
          remoteAudioTrack: event.audioTrack,
          teacherDisconnected: false,
          phase: LiveClassroomLearnerSubscribePhase.subscribed,
          failureReasonCode: null,
          audioPlaybackBlocked: false,
        ),
      );
      _emitRemoteTrackReceived(event, trackKind: 'audio');
    }
  }

  void _handleTrackRemoved(
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack> event,
  ) {
    if (!_matchesParticipant(event.participantId)) return;
    var next = state;
    if (event.kind == LiveClassroomRemoteTrackKind.video &&
        state.remoteVideoTrack?.publicationId == event.publicationId) {
      next = next.copyWith(remoteVideoTrack: null);
    }
    if (event.kind == LiveClassroomRemoteTrackKind.audio &&
        state.remoteAudioTrack?.publicationId == event.publicationId) {
      next = next.copyWith(
        remoteAudioTrack: null,
        audioPlaybackBlocked: false,
      );
    }
    _setState(
      next.copyWith(
        phase: next.hasAnyRemoteTrack
            ? LiveClassroomLearnerSubscribePhase.subscribed
            : LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        failureReasonCode: null,
      ),
    );
  }

  void _handleTrackMuted(
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack> event, {
    required bool muted,
  }) {
    if (!_matchesParticipant(event.participantId)) return;
    if (event.kind == LiveClassroomRemoteTrackKind.video &&
        state.remoteVideoTrack?.publicationId == event.publicationId) {
      _setState(
        state.copyWith(
          remoteVideoTrack: state.remoteVideoTrack!.copyWith(muted: muted),
          failureReasonCode: null,
        ),
      );
      return;
    }
    if (event.kind == LiveClassroomRemoteTrackKind.audio &&
        state.remoteAudioTrack?.publicationId == event.publicationId) {
      _setState(
        state.copyWith(
          remoteAudioTrack: state.remoteAudioTrack!.copyWith(muted: muted),
          failureReasonCode: null,
        ),
      );
    }
  }

  Future<void> _clearSubscription({
    required LiveClassroomLearnerSubscribePhase phase,
  }) async {
    _setState(
      state.copyWith(
        phase: LiveClassroomLearnerSubscribePhase.unsubscribing,
        failureReasonCode: null,
      ),
    );
    try {
      await _subscribeBoundary.endLearnerSubscription();
    } finally {
      _setState(
        state.copyWith(
          phase: phase,
          teacherParticipantId: null,
          remoteVideoTrack: null,
          remoteAudioTrack: null,
          teacherDisconnected: false,
          failureReasonCode: null,
          audioPlaybackBlocked: false,
        ),
      );
    }
  }

  Future<void> _failAndCleanup(String reasonCode) async {
    try {
      await _subscribeBoundary.endLearnerSubscription();
    } catch (_) {
    }
    _setFailure(reasonCode);
  }

  bool _acceptsParticipant(String participantId) {
    final current = state.teacherParticipantId;
    return current == null ||
        current == participantId ||
        !state.hasAnyRemoteTrack;
  }

  bool _matchesParticipant(String participantId) {
    final current = state.teacherParticipantId;
    return current == null || current == participantId;
  }

  void _setDisabled() {
    _setState(
      state.copyWith(
        phase: LiveClassroomLearnerSubscribePhase.disabled,
        failureReasonCode: 'live_classroom_learner_subscribe.feature_disabled',
      ),
    );
  }

  void _setFailure(String reasonCode) {
    _setState(
      state.copyWith(
        phase: LiveClassroomLearnerSubscribePhase.failed,
        failureReasonCode: reasonCode,
        teacherParticipantId: null,
        remoteVideoTrack: null,
        remoteAudioTrack: null,
        teacherDisconnected: false,
        audioPlaybackBlocked: false,
      ),
    );
  }

  void _setState(
    LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack> nextState,
  ) {
    if (_closed &&
        nextState.phase != LiveClassroomLearnerSubscribePhase.disposed) {
      return;
    }
    if (!mounted) return;
    state = _trackTeacherVideoWait(nextState);
  }

  LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack>
  _trackTeacherVideoWait(
    LiveClassroomLearnerSubscribeState<VideoTrack, AudioTrack> nextState,
  ) {
    final waiting =
        nextState.phase == LiveClassroomLearnerSubscribePhase.waitingForTeacher;
    if (!waiting) {
      _cancelTeacherVideoWaitTimer();
      return nextState.teacherVideoOverdue
          ? nextState.copyWith(teacherVideoOverdue: false)
          : nextState;
    }
    final wasWaiting =
        state.phase == LiveClassroomLearnerSubscribePhase.waitingForTeacher;
    if (!wasWaiting || _teacherVideoWaitTimer == null) {
      _cancelTeacherVideoWaitTimer();
      _teacherVideoWaitTimer = _timerFactory(
        _teacherVideoWaitTimeout,
        _markTeacherVideoOverdue,
      );
    }
    return nextState;
  }

  void _markTeacherVideoOverdue() {
    _teacherVideoWaitTimer = null;
    if (_closed || !mounted) return;
    if (state.phase != LiveClassroomLearnerSubscribePhase.waitingForTeacher) {
      return;
    }
    _setState(state.copyWith(teacherVideoOverdue: true));
  }

  void _cancelTeacherVideoWaitTimer() {
    _teacherVideoWaitTimer?.cancel();
    _teacherVideoWaitTimer = null;
  }

  void _emitSubscribeSyncCompleted({
    required Stopwatch stopwatch,
    required String outcome,
    String? reasonCode,
    Object? error,
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_learner_subscribe_sync_completed',
        boundary: 'learner_subscribe',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: outcome,
        data: <String, Object?>{
          'phase': state.phase.name,
          'has_remote_video': state.remoteVideoTrack != null,
          'has_remote_audio': state.remoteAudioTrack != null,
          'teacher_disconnected': state.teacherDisconnected,
          if (reasonCode != null) 'reason_code': reasonCode,
          if (error != null) 'failure_class': error.runtimeType.toString(),
        },
      ),
    );
  }

  void _emitRemoteTrackReceived(
    LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack> event, {
    required String trackKind,
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_learner_remote_track_received',
        boundary: 'learner_render',
        outcome: 'success',
        data: <String, Object?>{
          'track_kind': trackKind,
          'participant_id_present': event.participantId.trim().isNotEmpty,
          'track_muted': switch (trackKind) {
            'video' => event.videoTrack?.muted,
            'audio' => event.audioTrack?.muted,
            _ => null,
          },
        },
      ),
    );
  }
}
