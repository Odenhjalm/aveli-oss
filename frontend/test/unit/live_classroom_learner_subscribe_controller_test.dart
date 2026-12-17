import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';

final class _FakeVideoTrack {
  const _FakeVideoTrack(this.id);

  final String id;
}

final class _FakeAudioTrack {
  const _FakeAudioTrack(this.id);

  final String id;
}

final class _FakeAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  LiveClassroomTransportAuthorityRole role =
      LiveClassroomTransportAuthorityRole.participant;
  int calls = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    calls += 1;
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://livekit.test',
      authorization: 'provider-token-$calls',
      expiresAt: DateTime.utc(2026, 7, 3, 12, 30 + calls),
      role: role,
    );
  }
}

final class _FakeSubscribeRoomBoundary
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomLearnerSubscribeRoomBoundary<
          _FakeVideoTrack,
          _FakeAudioTrack
        > {
  final StreamController<LiveClassroomTransportRoomEvent> _transportEvents =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  final StreamController<
    LiveClassroomLearnerSubscribeBoundaryEvent<_FakeVideoTrack, _FakeAudioTrack>
  >
  _learnerEvents =
      StreamController<
        LiveClassroomLearnerSubscribeBoundaryEvent<
          _FakeVideoTrack,
          _FakeAudioTrack
        >
      >.broadcast();

  final List<LiveClassroomTransportConnectRequest> connectRequests = [];
  int beginCalls = 0;
  int endCalls = 0;
  int disconnectCalls = 0;
  int disposeCalls = 0;
  int startAudioPlaybackCalls = 0;
  Object? beginError;
  Object? startAudioPlaybackError;

  bool startAudioReportsBlockedWhilePlaying = false;

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _transportEvents.stream;

  @override
  Stream<
    LiveClassroomLearnerSubscribeBoundaryEvent<_FakeVideoTrack, _FakeAudioTrack>
  >
  get learnerEvents => _learnerEvents.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    connectRequests.add(request);
  }

  @override
  Future<void> disconnect() async {
    disconnectCalls += 1;
  }

  @override
  Future<void> beginLearnerSubscription() async {
    beginCalls += 1;
    final error = beginError;
    if (error != null) throw error;
  }

  @override
  Future<void> startRemoteAudioPlayback() async {
    startAudioPlaybackCalls += 1;
    final error = startAudioPlaybackError;
    if (error != null) throw error;
    if (startAudioReportsBlockedWhilePlaying) {
      emitAudioPlaybackStatus(canPlayback: false);
    }
  }

  @override
  Future<void> endLearnerSubscription() async {
    endCalls += 1;
  }

  @override
  Future<void> dispose() async {
    disposeCalls += 1;
    await _transportEvents.close();
    await _learnerEvents.close();
  }

  void emitLearnerStreamError(Object error) {
    _learnerEvents.addError(error, StackTrace.current);
  }

  void emitAudioPlaybackStatus({required bool canPlayback}) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.audioPlaybackStatusChanged(canPlayback: canPlayback),
    );
  }

  void emitParticipantConnected({String participantId = 'teacher-1'}) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.participantConnected(participantId: participantId),
    );
  }

  void emitParticipantDisconnected({String participantId = 'teacher-1'}) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.participantDisconnected(participantId: participantId),
    );
  }

  void emitVideoSubscribed({
    String participantId = 'teacher-1',
    String publicationId = 'video-publication-1',
    _FakeVideoTrack track = const _FakeVideoTrack('remote-video-1'),
    bool muted = false,
  }) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.videoSubscribed(
        track: LiveClassroomRemoteTrackSnapshot<_FakeVideoTrack>(
          participantId: participantId,
          publicationId: publicationId,
          trackId: track.id,
          track: track,
          muted: muted,
        ),
      ),
    );
  }

  void emitAudioSubscribed({
    String participantId = 'teacher-1',
    String publicationId = 'audio-publication-1',
    _FakeAudioTrack track = const _FakeAudioTrack('remote-audio-1'),
    bool muted = false,
  }) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.audioSubscribed(
        track: LiveClassroomRemoteTrackSnapshot<_FakeAudioTrack>(
          participantId: participantId,
          publicationId: publicationId,
          trackId: track.id,
          track: track,
          muted: muted,
        ),
      ),
    );
  }

  void emitTrackRemoved({
    String participantId = 'teacher-1',
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.trackUnsubscribed(
        participantId: participantId,
        publicationId: publicationId,
        kind: kind,
      ),
    );
  }

  void emitTrackMuted({
    String participantId = 'teacher-1',
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.trackMuted(
        participantId: participantId,
        publicationId: publicationId,
        kind: kind,
      ),
    );
  }

  void emitTrackUnmuted({
    String participantId = 'teacher-1',
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    _learnerEvents.add(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        _FakeVideoTrack,
        _FakeAudioTrack
      >.trackUnmuted(
        participantId: participantId,
        publicationId: publicationId,
        kind: kind,
      ),
    );
  }

  void emitTransportEvent(LiveClassroomTransportRoomEvent event) {
    _transportEvents.add(event);
  }
}

void main() {
  group('LiveClassroomLearnerSubscribeController', () {
    late _FakeAuthoritySource authoritySource;
    late _FakeSubscribeRoomBoundary roomBoundary;
    late List<_ManualTimer> transportTimers;
    late LiveClassroomTransportController transportController;
    late List<TeacherPresenceQualityDiagnostic> diagnostics;
    late LiveClassroomLearnerSubscribeController<
      _FakeVideoTrack,
      _FakeAudioTrack
    >
    subject;

    setUp(() {
      authoritySource = _FakeAuthoritySource();
      roomBoundary = _FakeSubscribeRoomBoundary();
      diagnostics = <TeacherPresenceQualityDiagnostic>[];
      transportTimers = <_ManualTimer>[];
      transportController = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authoritySource,
        roomBoundary: roomBoundary,
        enabled: true,
        clock: () => DateTime.utc(2026, 7, 3, 12),
        timerFactory: (duration, callback) {
          final timer = _ManualTimer(duration, callback);
          transportTimers.add(timer);
          return timer;
        },
        delay: (_) async {},
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration.zero,
        ),
      );
      subject =
          LiveClassroomLearnerSubscribeController<
            _FakeVideoTrack,
            _FakeAudioTrack
          >(
            transportController: transportController,
            subscribeBoundary: roomBoundary,
            enabled: true,
            diagnosticsSink: diagnostics.add,
          );
    });

    tearDown(() async {
      await subject.disposeSubscribe();
      await transportController.disposeTransport();
    });

    test('asks about sound only when the provider says it is blocked', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      expect(subject.state.audioPlaybackPromptVisible, false);

      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();

      expect(subject.state.audioPlaybackBlocked, true);
      expect(subject.state.audioPlaybackPromptVisible, true);
      expect(subject.state.remoteVideoTrack, isNotNull);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.subscribed,
      );
    });

    test('sound that plays is never asked about', () async {
      roomBoundary.startAudioReportsBlockedWhilePlaying = true;
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      expect(subject.state.hasRemoteAudio, true);
      expect(subject.state.audioPlaybackBlocked, false);
      expect(subject.state.audioPlaybackPromptVisible, false);

      await subject.restoreAfterTransportReconnect();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      expect(subject.state.hasRemoteAudio, true);
      expect(subject.state.audioPlaybackPromptVisible, false);
    });

    test('sound refused again after a reconnect is asked about again', () async {
      await subject.start();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      await subject.restoreAfterTransportReconnect();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      await subject.startAudioPlayback();
      await _flushAsync();
      expect(roomBoundary.startAudioPlaybackCalls, 1);
      expect(subject.state.audioPlaybackPromptVisible, false);
    });

    test('the question goes away when the next sound plays', () async {
      await subject.start();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      roomBoundary.emitTrackRemoved(
        publicationId: 'audio-publication-1',
        kind: LiveClassroomRemoteTrackKind.audio,
      );
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, false);

      roomBoundary.emitAudioSubscribed(publicationId: 'audio-publication-2');
      await _flushAsync();
      expect(subject.state.hasRemoteAudio, true);
      expect(subject.state.audioPlaybackPromptVisible, false);

      roomBoundary.emitAudioSubscribed(publicationId: 'audio-publication-3');
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      roomBoundary.emitAudioSubscribed(publicationId: 'audio-publication-4');
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, false);
    });

    test('the question leaves with the teacher', () async {
      await subject.start();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      roomBoundary.emitParticipantDisconnected();
      roomBoundary.emitTrackRemoved(
        publicationId: 'audio-publication-1',
        kind: LiveClassroomRemoteTrackKind.audio,
      );
      await _flushAsync();

      expect(subject.state.hasRemoteAudio, false);
      expect(subject.state.audioPlaybackPromptVisible, false);
    });

    test('a new picture does not answer the sound question', () async {
      await subject.start();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      roomBoundary.emitVideoSubscribed();
      await _flushAsync();
      roomBoundary.emitTrackRemoved(
        publicationId: 'video-publication-1',
        kind: LiveClassroomRemoteTrackKind.video,
      );
      await _flushAsync();

      expect(subject.state.audioPlaybackPromptVisible, true);
    });

    test('the sound question is asked once and not asked again', () async {
      await subject.start();
      roomBoundary.emitAudioSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();

      await subject.startAudioPlayback();
      await _flushAsync();

      expect(roomBoundary.startAudioPlaybackCalls, 1);
      expect(subject.state.audioPlaybackGestureGiven, true);
      expect(subject.state.audioPlaybackPromptVisible, false);

      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();

      expect(subject.state.audioPlaybackPromptVisible, false);
    });

    test('entry asks the provider for nothing, and its refusal still shows', () async {
      await subject.start();
      await _flushAsync();

      expect(roomBoundary.startAudioPlaybackCalls, 0);
      expect(subject.state.audioPlaybackGestureGiven, false);
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();
      expect(subject.state.audioPlaybackPromptVisible, true);

      await subject.syncWithTransport();
      await _flushAsync();
      expect(roomBoundary.startAudioPlaybackCalls, 0);
      expect(subject.state.audioPlaybackPromptVisible, true);
    });

    test('a refused playback start never takes the room down', () async {
      roomBoundary.startAudioPlaybackError = StateError('NotAllowedError');
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioPlaybackStatus(canPlayback: false);
      await _flushAsync();

      await subject.startAudioPlayback();
      await _flushAsync();

      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.subscribed,
      );
      expect(subject.state.remoteVideoTrack, isNotNull);
      expect(transportController.state.isConnected, true);
    });

    test('authority renewal keeps remote track subscription alive', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();
      final remoteVideo = subject.state.remoteVideoTrack!.track;
      final remoteAudio = subject.state.remoteAudioTrack!.track;

      _timerWithDuration(transportTimers, const Duration(minutes: 29)).fire();
      await _flushAsync();

      expect(transportController.state.isConnected, true);
      expect(authoritySource.calls, 2);
      expect(roomBoundary.connectRequests, hasLength(1));
      expect(roomBoundary.beginCalls, 1);
      expect(roomBoundary.endCalls, 0);
      expect(roomBoundary.disconnectCalls, 0);
      expect(subject.state.remoteVideoTrack?.track, same(remoteVideo));
      expect(subject.state.remoteAudioTrack?.track, same(remoteAudio));
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.subscribed,
      );
    });

    test(
      'does not connect or subscribe when feature flag is disabled',
      () async {
        final disabled =
            LiveClassroomLearnerSubscribeController<
              _FakeVideoTrack,
              _FakeAudioTrack
            >(
              transportController: transportController,
              subscribeBoundary: roomBoundary,
              enabled: false,
            );

        await disabled.start();

        expect(
          disabled.state.phase,
          LiveClassroomLearnerSubscribePhase.disabled,
        );
        expect(authoritySource.calls, 0);
        expect(roomBoundary.beginCalls, 0);
        await disabled.disposeSubscribe();
      },
    );

    test('emits learner subscribe and remote video diagnostics', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      await _flushAsync();

      final subscribeSync = diagnostics.firstWhere(
        (event) =>
            event.eventName ==
            'teacher_presence_learner_subscribe_sync_completed',
      );
      expect(subscribeSync.outcome, 'success');
      expect(
        subscribeSync.toData(),
        containsPair('boundary', 'learner_subscribe'),
      );
      final remoteTrack = diagnostics.lastWhere(
        (event) =>
            event.eventName == 'teacher_presence_learner_remote_track_received',
      );
      expect(remoteTrack.toData(), containsPair('track_kind', 'video'));
      expect(remoteTrack.toData(), containsPair('boundary', 'learner_render'));
    });

    test(
      'learner connects with participant authority and subscribes',
      () async {
        await subject.start();

        expect(transportController.state.isConnected, true);
        expect(transportController.state.hasParticipantAuthority, true);
        expect(roomBoundary.connectRequests, hasLength(1));
        expect(roomBoundary.beginCalls, 1);
        expect(
          subject.state.phase,
          LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        );
      },
    );

    test('host authority cannot start learner subscription', () async {
      authoritySource.role = LiveClassroomTransportAuthorityRole.host;

      await subject.start();

      expect(transportController.state.isConnected, true);
      expect(transportController.state.hasHostAuthority, true);
      expect(subject.state.phase, LiveClassroomLearnerSubscribePhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_learner_subscribe.participant_required',
      );
      expect(roomBoundary.beginCalls, 0);
    });

    test('remote teacher video and audio tracks are detected', () async {
      await subject.start();

      roomBoundary.emitParticipantConnected();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.subscribed,
      );
      expect(subject.state.teacherParticipantId, 'teacher-1');
      expect(subject.state.remoteVideoTrack?.track.id, 'remote-video-1');
      expect(subject.state.remoteAudioTrack?.track.id, 'remote-audio-1');
      expect(subject.state.teacherCameraOff, false);
      expect(subject.state.teacherMicrophoneOff, false);
    });

    test('remote track removal represents camera and microphone off', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      roomBoundary.emitTrackRemoved(
        publicationId: 'video-publication-1',
        kind: LiveClassroomRemoteTrackKind.video,
      );
      roomBoundary.emitTrackRemoved(
        publicationId: 'audio-publication-1',
        kind: LiveClassroomRemoteTrackKind.audio,
      );
      await _flushAsync();

      expect(subject.state.remoteVideoTrack, isNull);
      expect(subject.state.remoteAudioTrack, isNull);
      expect(subject.state.teacherCameraOff, true);
      expect(subject.state.teacherMicrophoneOff, true);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.waitingForTeacher,
      );
    });

    test(
      'remote track mute state represents camera and microphone off',
      () async {
        await subject.start();
        roomBoundary.emitVideoSubscribed();
        roomBoundary.emitAudioSubscribed();
        await _flushAsync();

        roomBoundary.emitTrackMuted(
          publicationId: 'video-publication-1',
          kind: LiveClassroomRemoteTrackKind.video,
        );
        roomBoundary.emitTrackMuted(
          publicationId: 'audio-publication-1',
          kind: LiveClassroomRemoteTrackKind.audio,
        );
        await _flushAsync();

        expect(subject.state.teacherCameraOff, true);
        expect(subject.state.teacherMicrophoneOff, true);

        roomBoundary.emitTrackUnmuted(
          publicationId: 'video-publication-1',
          kind: LiveClassroomRemoteTrackKind.video,
        );
        roomBoundary.emitTrackUnmuted(
          publicationId: 'audio-publication-1',
          kind: LiveClassroomRemoteTrackKind.audio,
        );
        await _flushAsync();

        expect(subject.state.teacherCameraOff, false);
        expect(subject.state.teacherMicrophoneOff, false);
      },
    );

    test('teacher disconnect clears remote tracks', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      roomBoundary.emitParticipantDisconnected();
      await _flushAsync();

      expect(subject.state.teacherParticipantId, 'teacher-1');
      expect(subject.state.teacherDisconnected, true);
      expect(subject.state.remoteVideoTrack, isNull);
      expect(subject.state.remoteAudioTrack, isNull);
      expect(subject.state.teacherCameraOff, true);
      expect(subject.state.teacherMicrophoneOff, true);
    });

    test('reconnect restores the subscription model', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      await _flushAsync();

      await subject.reconnect();

      expect(authoritySource.calls, 2);
      expect(roomBoundary.endCalls, 1);
      expect(roomBoundary.beginCalls, 2);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.waitingForTeacher,
      );
      expect(subject.state.remoteVideoTrack, isNull);

      roomBoundary.emitVideoSubscribed(
        track: const _FakeVideoTrack('remote-video-2'),
        publicationId: 'video-publication-2',
      );
      await _flushAsync();

      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.subscribed,
      );
      expect(subject.state.remoteVideoTrack?.track.id, 'remote-video-2');
    });

    test(
      'restoreAfterTransportReconnect rebuilds subscription without reconnecting transport',
      () async {
        await subject.start();
        roomBoundary.emitVideoSubscribed();
        roomBoundary.emitAudioSubscribed();
        await _flushAsync();

        await subject.restoreAfterTransportReconnect();

        expect(authoritySource.calls, 1);
        expect(roomBoundary.disconnectCalls, 0);
        expect(roomBoundary.endCalls, 1);
        expect(roomBoundary.beginCalls, 2);
        expect(
          subject.state.phase,
          LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        );
        expect(subject.state.remoteVideoTrack, isNull);
        expect(subject.state.remoteAudioTrack, isNull);

        roomBoundary.emitVideoSubscribed(
          track: const _FakeVideoTrack('remote-video-after-reconnect'),
          publicationId: 'video-publication-after-reconnect',
        );
        await _flushAsync();

        expect(
          subject.state.phase,
          LiveClassroomLearnerSubscribePhase.subscribed,
        );
        expect(
          subject.state.remoteVideoTrack?.track.id,
          'remote-video-after-reconnect',
        );
      },
    );

    test(
      'temporary transport disconnect restores learner subscription',
      () async {
        await subject.start();
        roomBoundary.emitVideoSubscribed();
        await _flushAsync();
        final reconnectController = LiveClassroomReconnectSessionController(
          role: LiveClassroomReconnectRole.learner,
          restoreSession: subject.restoreAfterTransportReconnect,
          failureRecovery: (_) async {},
          observer: _NoopReconnectObserver(),
        );
        var previousTransportState = transportController.state;
        final removeListener = transportController.addListener((nextState) {
          final previous = previousTransportState;
          previousTransportState = nextState;
          unawaited(
            reconnectController.observeTransportState(
              previous: previous,
              next: nextState,
            ),
          );
        }, fireImmediately: false);

        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.disconnected,
        );
        await _flushAsync();
        await _flushAsync();

        expect(authoritySource.calls, 2);
        expect(roomBoundary.connectRequests, hasLength(2));
        expect(roomBoundary.disconnectCalls, 1);
        expect(roomBoundary.endCalls, 1);
        expect(roomBoundary.beginCalls, 2);
        expect(
          subject.state.phase,
          LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        );

        roomBoundary.emitVideoSubscribed(
          track: const _FakeVideoTrack('remote-video-restored'),
          publicationId: 'video-publication-restored',
        );
        await _flushAsync();

        expect(
          subject.state.phase,
          LiveClassroomLearnerSubscribePhase.subscribed,
        );
        expect(
          subject.state.remoteVideoTrack?.track.id,
          'remote-video-restored',
        );
        expect(
          reconnectController.state.phase,
          LiveClassroomReconnectPhase.restored,
        );

        removeListener();
        await reconnectController.disposeController();
      },
    );

    test('disconnect and dispose clean up remote tracks', () async {
      await subject.start();
      roomBoundary.emitVideoSubscribed();
      roomBoundary.emitAudioSubscribed();
      await _flushAsync();

      await subject.disconnect();

      expect(roomBoundary.endCalls, 1);
      expect(roomBoundary.disconnectCalls, 1);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.unsubscribed,
      );
      expect(subject.state.remoteVideoTrack, isNull);
      expect(subject.state.remoteAudioTrack, isNull);

      await subject.disposeSubscribe();

      expect(subject.state.phase, LiveClassroomLearnerSubscribePhase.disposed);
    });

    test('subscribe failure cleans up and can recover', () async {
      roomBoundary.beginError = StateError('subscribe failed');

      await subject.start();

      expect(subject.state.phase, LiveClassroomLearnerSubscribePhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_learner_subscribe.subscribe_failed',
      );
      expect(roomBoundary.endCalls, 1);

      roomBoundary.beginError = null;
      await subject.syncWithTransport();

      expect(roomBoundary.beginCalls, 2);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.waitingForTeacher,
      );
    });

    test(
      'subscribe failure routes PR.4 recovery once and guards recursion',
      () async {
        late LiveClassroomLearnerSubscribeController<
          _FakeVideoTrack,
          _FakeAudioTrack
        >
        recovering;
        final recovery = _RecordingFailureRecovery(
          onRecover: () => recovering.syncWithTransport(),
        );
        recovering =
            LiveClassroomLearnerSubscribeController<
              _FakeVideoTrack,
              _FakeAudioTrack
            >(
              transportController: transportController,
              subscribeBoundary: roomBoundary,
              enabled: true,
              failureRecoveryResolver: () => recovery,
            );
        addTearDown(recovering.disposeSubscribe);

        roomBoundary.beginError = StateError('subscribe failed');
        await recovering.start();

        expect(recovery.kinds, [
          LiveClassroomFailureKind.unexpectedSubscribeFailure,
        ]);
        expect(recovery.reasonCodes, [
          'live_classroom_learner_subscribe.subscribe_failed',
        ]);
        expect(
          recovering.state.phase,
          LiveClassroomLearnerSubscribePhase.failed,
        );

        roomBoundary.beginError = null;
        await recovering.syncWithTransport();

        expect(recovery.kinds, hasLength(1));
        expect(
          recovering.state.phase,
          LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        );
      },
    );

    test(
      'boundary stream error is contained to the failed safe state',
      () async {
        AveliObservability.resetForTesting();
        final recovery = _RecordingFailureRecovery();
        final recovering =
            LiveClassroomLearnerSubscribeController<
              _FakeVideoTrack,
              _FakeAudioTrack
            >(
              transportController: transportController,
              subscribeBoundary: roomBoundary,
              enabled: true,
              failureRecoveryResolver: () => recovery,
            );
        addTearDown(recovering.disposeSubscribe);

        await recovering.start();
        expect(
          recovering.state.phase,
          LiveClassroomLearnerSubscribePhase.waitingForTeacher,
        );

        roomBoundary.emitLearnerStreamError(
          ConcurrentModificationError(<String, Object>{}),
        );
        await _flushAsync();

        expect(
          recovering.state.phase,
          LiveClassroomLearnerSubscribePhase.failed,
        );
        expect(
          recovering.state.failureReasonCode,
          'live_classroom_learner_subscribe.event_stream_error',
        );
        expect(recovery.kinds, [
          LiveClassroomFailureKind.unexpectedSubscribeFailure,
        ]);
        expect(recovery.reasonCodes, [
          'live_classroom_learner_subscribe.event_stream_error',
        ]);

        final runtimeEvents = AveliObservability.eventsSnapshot(
          category: ObservabilityCategory.runtime,
        );
        expect(runtimeEvents, hasLength(1));
        expect(
          (runtimeEvents.single['data']! as Map<String, Object?>)['source'],
          'live_classroom_learner_subscribe.event_stream',
        );
      },
    );

    test('production files do not introduce rendering or processing', () {
      final newVp6Source = [
        File(
          'lib/features/classrooms/application/live_classroom_learner_subscribe_controller.dart',
        ),
        File(
          'lib/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart',
        ),
      ].map((file) => file.readAsStringSync()).join('\n');
      final boundarySource = File(
        'lib/features/classrooms/data/livekit_room_transport_boundary.dart',
      ).readAsStringSync();

      expect(newVp6Source, isNot(contains('publish')));
      expect(newVp6Source, isNot(contains('LocalVideoTrack')));
      expect(newVp6Source, isNot(contains('LocalAudioTrack')));
      expect(newVp6Source, isNot(contains('VideoProcessingPipeline')));
      expect(newVp6Source, isNot(contains('VideoTrackRenderer')));
      expect(newVp6Source, isNot(contains('FullBleed')));
      expect(newVp6Source, isNot(contains('BackgroundBlur')));
      expect(newVp6Source, isNot(contains('BackgroundImage')));
      expect(newVp6Source, isNot(contains('Segmentation')));
      expect(newVp6Source, isNot(contains('MediaPipe')));
      expect(boundarySource, isNot(contains('VideoTrackRenderer')));
      expect(boundarySource, isNot(contains('FullBleed')));
      expect(boundarySource, isNot(contains('BackgroundBlur')));
      expect(boundarySource, isNot(contains('BackgroundImage')));
      expect(boundarySource, isNot(contains('Segmentation')));
      expect(boundarySource, isNot(contains('MediaPipe')));
    });
  });

  group('A5: the wait for the teacher is bounded', () {
    late _FakeAuthoritySource authoritySource;
    late _FakeSubscribeRoomBoundary roomBoundary;
    late LiveClassroomTransportController transportController;
    late List<_ManualTimer> waitTimers;
    late LiveClassroomLearnerSubscribeController<
      _FakeVideoTrack,
      _FakeAudioTrack
    >
    subject;

    setUp(() {
      authoritySource = _FakeAuthoritySource();
      roomBoundary = _FakeSubscribeRoomBoundary();
      waitTimers = <_ManualTimer>[];
      transportController = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authoritySource,
        roomBoundary: roomBoundary,
        enabled: true,
        clock: () => DateTime.utc(2026, 7, 3, 12),
        timerFactory: (duration, callback) => _ManualTimer(duration, callback),
        delay: (_) async {},
      );
      subject =
          LiveClassroomLearnerSubscribeController<
            _FakeVideoTrack,
            _FakeAudioTrack
          >(
            transportController: transportController,
            subscribeBoundary: roomBoundary,
            enabled: true,
            teacherVideoWaitTimeout: const Duration(seconds: 30),
            timerFactory: (duration, callback) {
              final timer = _ManualTimer(duration, callback);
              waitTimers.add(timer);
              return timer;
            },
          );
    });

    tearDown(() async {
      await subject.disposeSubscribe();
      await transportController.disposeTransport();
    });

    test('an overlong wait escalates instead of asking the learner to stay put', () async {
      await subject.start();
      await _flushAsync();

      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.waitingForTeacher,
      );
      expect(subject.state.teacherVideoOverdue, isFalse);
      expect(waitTimers, hasLength(1));
      expect(waitTimers.single.duration, const Duration(seconds: 30));

      waitTimers.single.fire();

      expect(subject.state.teacherVideoOverdue, isTrue);
      expect(
        subject.state.phase,
        LiveClassroomLearnerSubscribePhase.waitingForTeacher,
      );
    });

    test('a track arriving clears the escalation', () async {
      await subject.start();
      await _flushAsync();
      waitTimers.single.fire();
      expect(subject.state.teacherVideoOverdue, isTrue);

      roomBoundary.emitVideoSubscribed();
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomLearnerSubscribePhase.subscribed);
      expect(subject.state.teacherVideoOverdue, isFalse);
    });

    test('staying in the wait does not keep pushing the bound away', () async {
      await subject.start();
      await _flushAsync();
      expect(waitTimers, hasLength(1));

      roomBoundary.emitParticipantConnected();
      await _flushAsync();

      expect(waitTimers, hasLength(1));
    });
  });
}

Future<void> _flushAsync() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

final class _NoopReconnectObserver
    implements LiveClassroomReconnectSessionObserver {
  @override
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {}
}

final class _ManualTimer implements Timer {
  _ManualTimer(this.duration, this._callback);

  final Duration duration;
  final void Function() _callback;
  bool _active = true;

  @override
  bool get isActive => _active;

  @override
  int get tick => 0;

  @override
  void cancel() {
    _active = false;
  }

  void fire() {
    if (!_active) return;
    _active = false;
    _callback();
  }
}

_ManualTimer _timerWithDuration(List<_ManualTimer> timers, Duration duration) {
  return timers.firstWhere((timer) => timer.duration == duration);
}

final class _RecordingFailureRecovery
    implements LiveClassroomFailureRecoveryCommands {
  _RecordingFailureRecovery({this.onRecover});

  final Future<void> Function()? onRecover;
  final List<LiveClassroomFailureKind> kinds = [];
  final List<String?> reasonCodes = [];

  @override
  Future<LiveClassroomFailureRecoveryRecord> recover(
    LiveClassroomFailureKind kind, {
    String? reasonCode,
    Object? error,
    StackTrace? stackTrace,
  }) async {
    kinds.add(kind);
    reasonCodes.add(reasonCode);
    await onRecover?.call();
    return LiveClassroomFailureRecoveryRecord(
      plan: LiveClassroomFailureRecoveryPolicy.planFor(kind),
      outcome: LiveClassroomFailureRecoveryOutcome.fallbackApplied,
      reasonCode: reasonCode,
    );
  }
}
