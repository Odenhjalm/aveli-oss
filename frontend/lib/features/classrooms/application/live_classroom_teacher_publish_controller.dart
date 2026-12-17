import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';

final liveClassroomTeacherPublishFeatureFlagProvider = Provider<bool>((ref) {
  return ref.watch(liveClassroomRuntimeActivationProvider);
});

final AutoDisposeStateNotifierProviderFamily<
  LiveClassroomTeacherPublishController<
    livekit.LocalVideoTrack,
    livekit.LocalAudioTrack
  >,
  LiveClassroomTeacherPublishState,
  String
>
liveClassroomTeacherPublishControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomTeacherPublishController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >,
      LiveClassroomTeacherPublishState,
      String
    >((ref, classroomId) {
      final transportSession = ref.watch(
        liveClassroomTransportSessionProvider(classroomId),
      );
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final videoProcessingPipeline = ref.watch(
        liveKitVideoProcessingPipelineProvider,
      );
      final publishBoundary =
          transportSession.roomBoundary
              as LiveClassroomTeacherPublishRoomBoundary<
                livekit.LocalVideoTrack,
                livekit.LocalAudioTrack
              >;
      final enabled = ref.watch(liveClassroomTeacherPublishFeatureFlagProvider);
      return LiveClassroomTeacherPublishController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        transportController: transportSession.controller,
        localMediaSession: localMediaSession,
        videoProcessingPipeline: videoProcessingPipeline,
        publishBoundary: publishBoundary,
        enabled: enabled,
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
        failureRecoveryResolver: () => ref.read(
          liveClassroomTeacherFailureRecoveryControllerProvider(
            classroomId,
          ).notifier,
        ),
      );
    });

enum LiveClassroomTeacherPublishPhase {
  idle,
  disabled,
  waitingForTransport,
  publishing,
  republishing,
  published,
  unpublishing,
  unpublished,
  failed,
  disposed,
}

final class LiveClassroomTeacherPublishState extends Equatable {
  const LiveClassroomTeacherPublishState({
    required this.phase,
    this.videoPublicationId,
    this.audioPublicationId,
    this.publishedVideoTrackId,
    this.publishedAudioTrackId,
    this.microphoneMuted,
    this.failureReasonCode,
  });

  const LiveClassroomTeacherPublishState.initial()
    : phase = LiveClassroomTeacherPublishPhase.idle,
      videoPublicationId = null,
      audioPublicationId = null,
      publishedVideoTrackId = null,
      publishedAudioTrackId = null,
      microphoneMuted = null,
      failureReasonCode = null;

  static const Object _unset = Object();

  final LiveClassroomTeacherPublishPhase phase;
  final String? videoPublicationId;
  final String? audioPublicationId;
  final String? publishedVideoTrackId;
  final String? publishedAudioTrackId;
  final bool? microphoneMuted;
  final String? failureReasonCode;

  bool get hasPublishedVideo => videoPublicationId != null;

  bool get hasPublishedAudio => audioPublicationId != null;

  bool get hasAnyPublication => hasPublishedVideo || hasPublishedAudio;

  LiveClassroomTeacherPublishState copyWith({
    LiveClassroomTeacherPublishPhase? phase,
    Object? videoPublicationId = _unset,
    Object? audioPublicationId = _unset,
    Object? publishedVideoTrackId = _unset,
    Object? publishedAudioTrackId = _unset,
    Object? microphoneMuted = _unset,
    Object? failureReasonCode = _unset,
  }) {
    return LiveClassroomTeacherPublishState(
      phase: phase ?? this.phase,
      videoPublicationId: videoPublicationId == _unset
          ? this.videoPublicationId
          : videoPublicationId as String?,
      audioPublicationId: audioPublicationId == _unset
          ? this.audioPublicationId
          : audioPublicationId as String?,
      publishedVideoTrackId: publishedVideoTrackId == _unset
          ? this.publishedVideoTrackId
          : publishedVideoTrackId as String?,
      publishedAudioTrackId: publishedAudioTrackId == _unset
          ? this.publishedAudioTrackId
          : publishedAudioTrackId as String?,
      microphoneMuted: microphoneMuted == _unset
          ? this.microphoneMuted
          : microphoneMuted as bool?,
      failureReasonCode: failureReasonCode == _unset
          ? this.failureReasonCode
          : failureReasonCode as String?,
    );
  }

  @override
  List<Object?> get props => [
    phase,
    videoPublicationId,
    audioPublicationId,
    publishedVideoTrackId,
    publishedAudioTrackId,
    microphoneMuted,
    failureReasonCode,
  ];
}

class LiveClassroomTeacherPublishController<
  VideoTrack extends Object,
  AudioTrack extends Object
>
    extends StateNotifier<LiveClassroomTeacherPublishState> {
  LiveClassroomTeacherPublishController({
    required LiveClassroomTransportController transportController,
    required LocalMediaSession<VideoTrack, AudioTrack> localMediaSession,
    required VideoProcessingPipeline<VideoTrack, VideoTrack>
    videoProcessingPipeline,
    required LiveClassroomTeacherPublishRoomBoundary<VideoTrack, AudioTrack>
    publishBoundary,
    required bool enabled,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
    LiveClassroomFailureRecoveryCommands Function()? failureRecoveryResolver,
  }) : _transportController = transportController,
       _localMediaSession = localMediaSession,
       _videoProcessingPipeline = videoProcessingPipeline,
       _publishBoundary = publishBoundary,
       _enabled = enabled,
       _diagnosticsSink = diagnosticsSink,
       _failureRecoveryResolver = failureRecoveryResolver,
       super(const LiveClassroomTeacherPublishState.initial());

  final LiveClassroomTransportController _transportController;
  final LocalMediaSession<VideoTrack, AudioTrack> _localMediaSession;
  final VideoProcessingPipeline<VideoTrack, VideoTrack>
  _videoProcessingPipeline;
  final LiveClassroomTeacherPublishRoomBoundary<VideoTrack, AudioTrack>
  _publishBoundary;
  final bool _enabled;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  final LiveClassroomFailureRecoveryCommands Function()?
  _failureRecoveryResolver;
  bool _failureRecoveryInFlight = false;

  bool _closed = false;
  int _generation = 0;

  int _providerReconnects = 0;
  Future<void>? _pendingOperation;
  Future<void>? _pendingDispose;
  VideoTrack? _publishedVideoTrack;
  LiveClassroomTeacherPublishState _ownedState =
      const LiveClassroomTeacherPublishState.initial();

  bool _isCurrent(int generation) =>
      !_closed && mounted && generation == _generation;

  bool get _hasAuthority =>
      _transportController.mounted &&
      _transportController.state.isConnected &&
      _transportController.state.hasHostAuthority;

  bool get _connectionIsComingBack =>
      _transportController.mounted &&
      _transportController.state.isProviderReconnecting &&
      _transportController.state.hasHostAuthority;

  Future<T> _serialize<T>(Future<T> Function() operation) {
    final result = (_pendingOperation ?? Future<void>.value()).then(
      (_) => operation(),
    );
    late final Future<void> pending;
    void settled() {
      if (identical(_pendingOperation, pending)) _pendingOperation = null;
    }

    pending = result.then<void>(
      (_) => settled(),
      onError: (Object _, StackTrace _) => settled(),
    );
    _pendingOperation = pending;
    return result;
  }

  Future<void> _runSync(
    Future<({Object error, StackTrace stackTrace})?> Function(int) operation,
  ) async {
    if (_closed) return;
    final generation = _generation;
    final failure = await _serialize(() async {
      if (!_isCurrent(generation)) return null;
      return operation(generation);
    });
    if (failure != null && _isCurrent(generation)) {
      await _requestFailureRecovery(
        error: failure.error,
        stackTrace: failure.stackTrace,
      );
    }
  }

  Future<void> start() => _runSync((generation) async {
    if (!_enabled) {
      _setDisabled();
      return null;
    }
    await _transportController.connect(retryConnectFailure: true);
    if (!_isCurrent(generation)) return null;
    return _syncWithCurrentMedia(generation);
  });

  Future<void> syncWithCurrentMedia() => _runSync(_syncWithCurrentMedia);

  Future<void> settleAfterProviderReconnect() {
    _providerReconnects += 1;
    return _runSync(_syncWithCurrentMedia);
  }

  Future<bool> _checkAuthority(int generation) async {
    if (!_isCurrent(generation)) return false;
    if (_hasAuthority) return true;
    if (_connectionIsComingBack) {
      await _waitForConnection(generation);
      return false;
    }
    final connected =
        _transportController.mounted && _transportController.state.isConnected;
    await _failAndCleanup(
      connected
          ? 'live_classroom_teacher_publish.host_required'
          : 'live_classroom_teacher_publish.transport_unavailable',
    );
    if (_isCurrent(generation) && !connected) _setWaitingForTransport();
    return false;
  }

  Future<void> _waitForConnection(int generation) async {
    final media = _localMediaSession.mounted ? _localMediaSession.state : null;
    if (!identical(_publishedVideoTrack, media?.cameraTrack?.processedTrack)) {
      try {
        await _unpublishVideo();
        if (_isCurrent(generation) &&
            media?.failureReasonCode ==
                'local_media_capture.camera_dispose_failed') {
          await _localMediaSession.recaptureCameraTrack();
        }
      } catch (_) {
      }
    }
    if (_ownedState.publishedAudioTrackId != media?.microphoneTrack?.id) {
      try {
        await _unpublishAudio();
      } catch (_) {
      }
    }
    if (_isCurrent(generation)) _setWaitingForTransport();
  }

  void _setWaitingForTransport() => _setState(
    _ownedState.copyWith(
      phase: LiveClassroomTeacherPublishPhase.waitingForTransport,
      failureReasonCode: null,
    ),
  );

  void _forgetLostPublications() {
    final boundary = _publishBoundary;
    if (boundary is! LiveClassroomTeacherPublicationPresenceBoundary) return;
    final provider =
        boundary as LiveClassroomTeacherPublicationPresenceBoundary;
    final media = _localMediaSession.mounted ? _localMediaSession.state : null;
    final video = _ownedState.videoPublicationId;
    if (video != null &&
        !provider.isPublished(video) &&
        identical(_publishedVideoTrack, media?.cameraTrack?.processedTrack)) {
      _publishedVideoTrack = null;
      _setState(
        _ownedState.copyWith(
          videoPublicationId: null,
          publishedVideoTrackId: null,
        ),
      );
    }
    final audio = _ownedState.audioPublicationId;
    if (audio != null &&
        !provider.isPublished(audio) &&
        _ownedState.publishedAudioTrackId == media?.microphoneTrack?.id) {
      _setState(
        _ownedState.copyWith(
          audioPublicationId: null,
          publishedAudioTrackId: null,
          microphoneMuted: null,
        ),
      );
    }
  }

  Future<({Object error, StackTrace stackTrace})?> _syncWithCurrentMedia(
    int generation,
  ) async {
    if (!_isCurrent(generation)) return null;
    final stopwatch = Stopwatch()..start();
    if (!_enabled) {
      _setDisabled();
      _emitPublishSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'disabled',
        videoAction: 'skipped',
        audioAction: 'skipped',
      );
      return null;
    }
    if (!await _checkAuthority(generation)) return null;
    await _localMediaSession.reopenStoppedMicrophone();
    if (!_isCurrent(generation)) return null;
    await _localMediaSession.reopenStoppedCamera();
    if (!_localMediaSession.mounted) return null;
    final reconnects = _providerReconnects;
    bool wasCutOff() =>
        _connectionIsComingBack || reconnects != _providerReconnects;
    _forgetLostPublications();
    _setState(
      _ownedState.copyWith(
        phase: _ownedState.hasAnyPublication
            ? LiveClassroomTeacherPublishPhase.republishing
            : LiveClassroomTeacherPublishPhase.publishing,
        failureReasonCode: null,
      ),
    );

    Object? videoFailure;
    var videoAction = 'failed';
    try {
      if (_videoProcessingPipeline.activeProcessorCount != 1) {
        throw const LiveKitVideoTrackBindingFailure('processor_invalid');
      }
      videoAction = await _syncVideo(
        _localMediaSession.state.cameraTrack,
        generation,
      );
    } catch (error) {
      videoFailure = error;
    }
    if (!await _checkAuthority(generation)) return null;
    if (!_localMediaSession.mounted) return null;

    String audioAction;
    try {
      final currentMedia = _localMediaSession.state;
      audioAction = await _syncAudio(
        currentMedia.microphoneTrack,
        microphoneMuted: currentMedia.microphoneMuted,
        generation: generation,
      );
    } catch (error, stackTrace) {
      if (!_isCurrent(generation)) return null;
      if (wasCutOff()) {
        _setWaitingForTransport();
        return null;
      }
      await _failAndCleanup('live_classroom_teacher_publish.publish_failed');
      _emitPublishSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'failure',
        videoAction: videoAction,
        audioAction: 'failed',
        reasonCode: 'live_classroom_teacher_publish.publish_failed',
        error: videoFailure ?? error,
      );
      return (error: error, stackTrace: stackTrace);
    }
    if (!await _checkAuthority(generation)) return null;
    if (videoFailure != null && wasCutOff()) {
      _setWaitingForTransport();
      return null;
    }
    if (videoFailure != null) {
      final reason = videoFailure is LiveKitVideoTrackBindingFailure
          ? 'live_classroom_teacher_publish.video_binding_failed'
          : 'live_classroom_teacher_publish.publish_failed';
      _setFailure(reason);
      _emitPublishSyncCompleted(
        stopwatch: stopwatch,
        outcome: 'failure',
        videoAction: 'failed',
        audioAction: audioAction,
        reasonCode: reason,
        error: videoFailure,
      );
      return null;
    }
    _setState(
      _ownedState.copyWith(
        phase: _ownedState.hasAnyPublication
            ? LiveClassroomTeacherPublishPhase.published
            : LiveClassroomTeacherPublishPhase.unpublished,
        failureReasonCode: null,
      ),
    );
    _emitPublishSyncCompleted(
      stopwatch: stopwatch,
      outcome: 'success',
      videoAction: videoAction,
      audioAction: audioAction,
    );
    return null;
  }

  Future<void> _requestFailureRecovery({
    required Object error,
    required StackTrace stackTrace,
  }) async {
    final resolve = _failureRecoveryResolver;
    if (_closed || !mounted || resolve == null || _failureRecoveryInFlight) {
      return;
    }
    _failureRecoveryInFlight = true;
    try {
      await resolve().recover(
        LiveClassroomFailureKind.unexpectedPublishFailure,
        reasonCode: 'live_classroom_teacher_publish.publish_failed',
        error: error,
        stackTrace: stackTrace,
      );
    } catch (_) {
    } finally {
      _failureRecoveryInFlight = false;
    }
  }

  Future<void> unpublish() {
    if (_closed) return Future<void>.value();
    final generation = ++_generation;
    return _serialize(() => _unpublish(generation));
  }

  Future<void> _unpublish(int generation) async {
    if (!_isCurrent(generation)) return;
    _setState(
      _ownedState.copyWith(
        phase: LiveClassroomTeacherPublishPhase.unpublishing,
        failureReasonCode: null,
      ),
    );
    try {
      await _unpublishAll();
      if (!_isCurrent(generation)) return;
      _setState(
        _ownedState.copyWith(
          phase: LiveClassroomTeacherPublishPhase.unpublished,
          failureReasonCode: null,
        ),
      );
    } catch (_) {
      if (_isCurrent(generation)) {
        _setFailure('live_classroom_teacher_publish.unpublish_failed');
      }
    }
  }

  Future<void> disconnect() {
    if (_closed) return Future<void>.value();
    final generation = ++_generation;
    return _serialize(() async {
      await _unpublish(generation);
      if (_isCurrent(generation)) await _transportController.disconnect();
    });
  }

  Future<void> reconnect() {
    if (_closed) return Future<void>.value();
    ++_generation;
    return _runSync((generation) async {
      await _unpublishAll();
      if (!_isCurrent(generation)) return null;
      await _transportController.reconnect();
      if (!_isCurrent(generation)) return null;
      return _syncWithCurrentMedia(generation);
    });
  }

  Future<void> restoreAfterTransportReconnect() {
    if (_closed) return Future<void>.value();
    ++_generation;
    return _runSync((generation) async {
      _publishedVideoTrack = null;
      _setState(
        _ownedState.copyWith(
          phase: LiveClassroomTeacherPublishPhase.republishing,
          videoPublicationId: null,
          audioPublicationId: null,
          publishedVideoTrackId: null,
          publishedAudioTrackId: null,
          microphoneMuted: null,
          failureReasonCode: null,
        ),
      );
      await _localMediaSession.recaptureCameraTrack();
      if (!_isCurrent(generation)) return null;
      return _syncWithCurrentMedia(generation);
    });
  }

  Future<void> disposePublish() {
    final pending = _pendingDispose;
    if (pending != null) return pending;
    _closed = true;
    ++_generation;
    final operation = _serialize(() async {
      await _unpublishAll();
      _setState(
        _ownedState.copyWith(
          phase: LiveClassroomTeacherPublishPhase.disposed,
          failureReasonCode: null,
        ),
      );
    });
    _pendingDispose = operation;
    return operation.whenComplete(() => _pendingDispose = null);
  }

  @override
  void dispose() {
    unawaited(disposePublish().catchError((Object _) {}));
    super.dispose();
  }

  bool _videoIsCurrent(
    LocalVideoTrackSlot<VideoTrack, VideoTrack> slot,
    int generation,
  ) =>
      _isCurrent(generation) &&
      (_hasAuthority || _connectionIsComingBack) &&
      _localMediaSession.mounted &&
      _localMediaSession.state.cameraEnabled &&
      identical(
        _localMediaSession.state.cameraTrack?.processedTrack,
        slot.processedTrack,
      );

  bool _audioIsCurrent(LocalMediaTrackSlot<AudioTrack> slot, int generation) =>
      _isCurrent(generation) &&
      (_hasAuthority || _connectionIsComingBack) &&
      _localMediaSession.mounted &&
      _localMediaSession.state.microphoneEnabled &&
      identical(
        _localMediaSession.state.microphoneTrack?.rawTrack,
        slot.rawTrack,
      );

  Future<String> _syncVideo(
    LocalVideoTrackSlot<VideoTrack, VideoTrack>? slot,
    int generation,
  ) async {
    final stopwatch = Stopwatch()..start();
    if (slot == null) {
      await _unpublishVideo();
      return 'unpublished';
    }
    if (!_videoIsCurrent(slot, generation)) return 'superseded';
    final publicationId = _ownedState.videoPublicationId;
    if (publicationId != null &&
        identical(_publishedVideoTrack, slot.processedTrack)) {
      final boundary = _publishBoundary;
      if (boundary is LiveClassroomTeacherVideoBindingBoundary<VideoTrack>) {
        await (boundary as LiveClassroomTeacherVideoBindingBoundary<VideoTrack>)
            .syncPublishedVideoTrack(publicationId, slot.processedTrack);
      }
      if (!_videoIsCurrent(slot, generation)) {
        await _unpublishVideo();
        return 'superseded';
      }
      _setState(_ownedState.copyWith(publishedVideoTrackId: slot.id));
      _emitVideoPublishSyncCompleted(
        stopwatch: stopwatch,
        action: 'unchanged',
        slot: slot,
      );
      return 'unchanged';
    }
    await _unpublishVideo();
    if (!_videoIsCurrent(slot, generation)) return 'superseded';
    if (!_hasAuthority) return 'waiting_for_transport';
    final publication = await _publishBoundary.publishProcessedVideoTrack(
      slot.processedTrack,
    );
    _publishedVideoTrack = slot.processedTrack;
    _setState(
      _ownedState.copyWith(
        videoPublicationId: publication.publicationId,
        publishedVideoTrackId: slot.id,
      ),
    );
    if (!_videoIsCurrent(slot, generation)) {
      await _unpublishVideo();
      return 'superseded';
    }
    _emitVideoPublishSyncCompleted(
      stopwatch: stopwatch,
      action: 'published',
      slot: slot,
    );
    return 'published';
  }

  Future<String> _syncAudio(
    LocalMediaTrackSlot<AudioTrack>? slot, {
    required bool microphoneMuted,
    required int generation,
  }) async {
    if (slot == null) {
      await _unpublishAudio();
      return 'unpublished';
    }
    if (!_audioIsCurrent(slot, generation)) return 'superseded';
    final publicationId = _ownedState.audioPublicationId;
    if (publicationId != null && _ownedState.publishedAudioTrackId == slot.id) {
      if (_ownedState.microphoneMuted != microphoneMuted) {
        await _publishBoundary.setPublishedMicrophoneMuted(
          publicationId,
          muted: microphoneMuted,
        );
        if (!_audioIsCurrent(slot, generation)) {
          await _unpublishAudio();
          return 'superseded';
        }
        _setState(_ownedState.copyWith(microphoneMuted: microphoneMuted));
        return 'mute_updated';
      }
      return 'unchanged';
    }
    await _unpublishAudio();
    if (!_audioIsCurrent(slot, generation)) return 'superseded';
    if (!_hasAuthority) return 'waiting_for_transport';
    final publication = await _publishBoundary.publishMicrophoneTrack(
      slot.rawTrack,
    );
    _setState(
      _ownedState.copyWith(
        audioPublicationId: publication.publicationId,
        publishedAudioTrackId: slot.id,
        microphoneMuted: microphoneMuted,
      ),
    );
    if (!_audioIsCurrent(slot, generation)) {
      await _unpublishAudio();
      return 'superseded';
    }
    final currentMuted = _localMediaSession.state.microphoneMuted;
    await _publishBoundary.setPublishedMicrophoneMuted(
      publication.publicationId,
      muted: currentMuted,
    );
    if (!_audioIsCurrent(slot, generation)) {
      await _unpublishAudio();
      return 'superseded';
    }
    _setState(_ownedState.copyWith(microphoneMuted: currentMuted));
    return 'published';
  }

  Future<void> _unpublishAll() async {
    Object? failure;
    StackTrace? failureStack;
    try {
      await _unpublishVideo();
    } catch (error, stack) {
      failure = error;
      failureStack = stack;
    }
    try {
      await _unpublishAudio();
    } catch (error, stack) {
      failure ??= error;
      failureStack ??= stack;
    }
    if (failure != null) Error.throwWithStackTrace(failure, failureStack!);
  }

  Future<void> _unpublishVideo() async {
    final id = _ownedState.videoPublicationId;
    if (id == null) return;
    await _publishBoundary.unpublishVideoTrack(id);
    if (_ownedState.videoPublicationId == id) {
      _publishedVideoTrack = null;
      _setState(
        _ownedState.copyWith(
          videoPublicationId: null,
          publishedVideoTrackId: null,
        ),
      );
    }
  }

  Future<void> _unpublishAudio() async {
    final id = _ownedState.audioPublicationId;
    if (id == null) return;
    await _publishBoundary.unpublishMicrophoneTrack(id);
    if (_ownedState.audioPublicationId == id) {
      _setState(
        _ownedState.copyWith(
          audioPublicationId: null,
          publishedAudioTrackId: null,
          microphoneMuted: null,
        ),
      );
    }
  }

  Future<void> _failAndCleanup(String reasonCode) async {
    _forgetLostPublications();
    try {
      await _unpublishAll();
    } catch (_) {
    }
    _setFailure(reasonCode);
  }

  void _setDisabled() => _setState(
    _ownedState.copyWith(
      phase: LiveClassroomTeacherPublishPhase.disabled,
      failureReasonCode: 'live_classroom_teacher_publish.feature_disabled',
    ),
  );

  void _setFailure(String reasonCode) => _setState(
    _ownedState.copyWith(
      phase: LiveClassroomTeacherPublishPhase.failed,
      failureReasonCode: reasonCode,
    ),
  );

  void _setState(LiveClassroomTeacherPublishState nextState) {
    _ownedState = nextState;
    if (!mounted ||
        (_closed &&
            nextState.phase != LiveClassroomTeacherPublishPhase.disposed)) {
      return;
    }
    state = nextState;
  }

  void _emitPublishSyncCompleted({
    required Stopwatch stopwatch,
    required String outcome,
    required String videoAction,
    required String audioAction,
    String? reasonCode,
    Object? error,
  }) {
    if (_closed || !mounted) return;
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_publish_sync_completed',
        boundary: 'teacher_publish_pipeline',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: outcome,
        data: <String, Object?>{
          'phase': _ownedState.phase.name,
          'video_action': videoAction,
          'audio_action': audioAction,
          'has_video_publication': _ownedState.videoPublicationId != null,
          'has_audio_publication': _ownedState.audioPublicationId != null,
          'active_processor_count':
              _videoProcessingPipeline.activeProcessorCount,
          'active_processing_mode': _modeName(
            _videoProcessingPipeline.activeMode,
          ),
          if (reasonCode != null) 'reason_code': reasonCode,
          if (error != null) 'failure_class': error.runtimeType.toString(),
        },
      ),
    );
  }

  void _emitVideoPublishSyncCompleted({
    required Stopwatch stopwatch,
    required String action,
    required LocalVideoTrackSlot<VideoTrack, VideoTrack>? slot,
  }) {
    if (_closed || !mounted) return;
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_publish_video_sync_completed',
        boundary: 'livekit_publish',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'video_action': action,
          'slot_present': slot != null,
          if (slot != null) 'track_slot_id': slot.id,
          if (slot != null) 'processing_mode': _modeName(slot.processingMode),
          if (slot != null)
            'preserves_raw_track_identity': slot.preservesRawTrackIdentity,
        },
      ),
    );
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
