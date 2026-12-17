import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';

final class _FakeAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  _FakeAuthoritySource(List<Object> responses)
    : _responses = List<Object>.from(responses);

  final List<Object> _responses;
  int calls = 0;

  Completer<void>? gate;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    calls += 1;
    final response = _responses.length > 1
        ? _responses.removeAt(0)
        : _responses.single;
    await gate?.future;
    if (response is LiveClassroomTransportAuthorityException) {
      throw response;
    }
    return response as LiveClassroomTransportCredentials;
  }
}

final class _FakeRoomBoundary implements LiveClassroomTransportRoomBoundary {
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();

  final List<LiveClassroomTransportConnectRequest> connectRequests = [];
  int disconnectCalls = 0;
  int disposeCalls = 0;
  Object? connectError;

  final List<Object?> connectScript = [];

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    connectRequests.add(request);
    final error = connectScript.isNotEmpty
        ? connectScript.removeAt(0)
        : connectError;
    if (error != null) {
      throw error;
    }
  }

  @override
  Future<void> disconnect() async {
    disconnectCalls += 1;
  }

  @override
  Future<void> dispose() async {
    disposeCalls += 1;
    await _events.close();
  }

  void emit(LiveClassroomTransportRoomEvent event) {
    _events.add(event);
  }

  void emitError(Object error) {
    _events.addError(error, StackTrace.current);
  }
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

void main() {
  group('LiveClassroomTransportController', () {
    late DateTime now;
    late List<_ManualTimer> timers;

    setUp(() {
      now = DateTime.utc(2026, 7, 3, 12);
      timers = <_ManualTimer>[];
    });

    LiveClassroomTransportController controller({
      required _FakeAuthoritySource authoritySource,
      required _FakeRoomBoundary roomBoundary,
      bool enabled = true,
      LiveClassroomLessonStillLive? lessonStillLive,
    }) {
      return LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authoritySource,
        roomBoundary: roomBoundary,
        enabled: enabled,
        lessonStillLive: lessonStillLive,
        clock: () => now,
        timerFactory: (duration, callback) {
          final timer = _ManualTimer(duration, callback);
          timers.add(timer);
          return timer;
        },
        delay: (_) async {},
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration.zero,
        ),
      );
    }

    test('fails closed when the VP.2 feature flag is disabled', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
        enabled: false,
      );

      await subject.connect();

      expect(subject.state.phase, LiveClassroomTransportPhase.disabled);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.feature_disabled',
      );
      expect(authority.calls, 0);
      expect(boundary.connectRequests, isEmpty);
      await subject.disposeTransport();
    });

    test('connects with backend-issued authority only', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.isConnected, true);
      expect(subject.state.hasHostAuthority, true);
      expect(authority.calls, 1);
      expect(boundary.connectRequests, hasLength(1));
      expect(boundary.connectRequests.single.endpoint, 'wss://livekit.test');
      expect(boundary.connectRequests.single.authorization, 'provider-token');
      expect(
        timers.map((timer) => timer.duration),
        containsAll(const [Duration(minutes: 8), Duration(minutes: 10)]),
      );
      await subject.disposeTransport();
    });

    test('disconnects cleanly and clears authority state', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      await subject.disconnect();

      expect(subject.state.phase, LiveClassroomTransportPhase.disconnected);
      expect(subject.state.authorityExpiresAt, isNull);
      expect(boundary.disconnectCalls, 1);
      expect(timers.every((timer) => !timer.isActive), true);
      await subject.disposeTransport();
    });

    test('manual reconnect requests fresh authority', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'first-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
        _credentials(
          authorization: 'second-authority',
          expiresAt: now.add(const Duration(minutes: 6)),
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      await subject.reconnect();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.reconnectAttempt, 1);
      expect(authority.calls, 2);
      expect(boundary.disconnectCalls, 1);
      expect(boundary.connectRequests, hasLength(2));
      expect(boundary.connectRequests.last.authorization, 'second-authority');
      await subject.disposeTransport();
    });

    test('steps aside instead of reconnecting when displaced', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'initial-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      boundary.emit(LiveClassroomTransportRoomEvent.displaced);
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.displaced);
      expect(subject.state.isDisplaced, true);
      expect(
        subject.state.failureReasonCode,
        liveClassroomTransportDisplacedReason,
      );
      expect(authority.calls, 1);
      expect(boundary.connectRequests, hasLength(1));
      expect(subject.state.reconnectAttempt, 0);
      expect(subject.state.hasActiveLifecycle, false);
      expect(timers.every((timer) => !timer.isActive), true);
      await subject.disposeTransport();
    });

    test('a displaced surface can be taken back by a fresh connect', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'initial-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
        _credentials(
          authorization: 'reclaimed-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      boundary.emit(LiveClassroomTransportRoomEvent.displaced);
      await _flushAsync();
      await subject.connect();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(
        boundary.connectRequests.last.authorization,
        'reclaimed-authority',
      );
      await subject.disposeTransport();
    });

    test('reconnects after an unexpected transport disconnect', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'initial-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
        _credentials(
          authorization: 'recovered-authority',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.reconnectAttempt, 1);
      expect(authority.calls, 2);
      expect(
        boundary.connectRequests.last.authorization,
        'recovered-authority',
      );
      await subject.disposeTransport();
    });

    test(
      'contains a room-event stream error in the bounded reconnect ladder',
      () async {
        AveliObservability.resetForTesting();
        final authority = _FakeAuthoritySource([
          _credentials(
            authorization: 'initial-authority',
            expiresAt: now.add(const Duration(minutes: 5)),
          ),
          _credentials(
            authorization: 'recovered-authority',
            expiresAt: now.add(const Duration(minutes: 5)),
          ),
        ]);
        final boundary = _FakeRoomBoundary();
        final subject = controller(
          authoritySource: authority,
          roomBoundary: boundary,
        );

        await subject.connect();
        boundary.emitError(StateError('room event stream exploded'));
        await _flushAsync();

        expect(subject.state.phase, LiveClassroomTransportPhase.connected);
        expect(subject.state.reconnectAttempt, 1);
        expect(authority.calls, 2);
        expect(
          boundary.connectRequests.last.authorization,
          'recovered-authority',
        );

        final runtimeEvents = AveliObservability.eventsSnapshot(
          category: ObservabilityCategory.runtime,
        );
        expect(runtimeEvents, hasLength(1));
        expect(
          (runtimeEvents.single['data']! as Map<String, Object?>)['source'],
          'live_classroom_transport.room_event_stream',
        );
        await subject.disposeTransport();
      },
    );

    test('observes provider reconnecting and reconnected events', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      boundary.emit(LiveClassroomTransportRoomEvent.reconnecting);
      await _flushAsync();
      expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);

      boundary.emit(LiveClassroomTransportRoomEvent.reconnected);
      await _flushAsync();
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(authority.calls, 1);
      await subject.disposeTransport();
    });

    test(
      'renews authority before expiry without reconnecting the room',
      () async {
        final authority = _FakeAuthoritySource([
          _credentials(
            authorization: 'initial-authority',
            expiresAt: now.add(const Duration(minutes: 10)),
          ),
          _credentials(
            authorization: 'renewed-authority',
            expiresAt: now.add(const Duration(minutes: 20)),
          ),
        ]);
        final boundary = _FakeRoomBoundary();
        final subject = controller(
          authoritySource: authority,
          roomBoundary: boundary,
        );

        await subject.connect();
        _timerWithDuration(timers, const Duration(minutes: 8)).fire();
        await _flushAsync();

        expect(subject.state.phase, LiveClassroomTransportPhase.connected);
        expect(
          subject.state.authorityExpiresAt,
          now.add(const Duration(minutes: 20)),
        );
        expect(subject.state.failureReasonCode, isNull);
        expect(authority.calls, 2);
        expect(boundary.connectRequests, hasLength(1));
        expect(boundary.disconnectCalls, 0);
        expect(
          timers.map((timer) => timer.duration),
          containsAll(const [Duration(minutes: 18), Duration(minutes: 20)]),
        );
        await subject.disposeTransport();
      },
    );

    test('retries renewal failure while authority remains valid', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'initial-authority',
          expiresAt: now.add(const Duration(minutes: 10)),
        ),
        const LiveClassroomTransportAuthorityException(
          'live_classroom_transport.authority_unavailable',
        ),
        _credentials(
          authorization: 'renewed-authority',
          expiresAt: now.add(const Duration(minutes: 20)),
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      _timerWithDuration(timers, const Duration(minutes: 8)).fire();
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.authority_unavailable',
      );
      expect(boundary.disconnectCalls, 0);

      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.failureReasonCode, isNull);
      expect(
        subject.state.authorityExpiresAt,
        now.add(const Duration(minutes: 20)),
      );
      expect(authority.calls, 3);
      expect(boundary.connectRequests, hasLength(1));
      expect(boundary.disconnectCalls, 0);
      await subject.disposeTransport();
    });

    test(
      'keeps the room connected after renewal exhaustion until authority expiry',
      () async {
        final authority = _FakeAuthoritySource([
          _credentials(
            authorization: 'initial-authority',
            expiresAt: now.add(const Duration(minutes: 10)),
          ),
          const LiveClassroomTransportAuthorityException(
            'live_classroom_transport.authority_unavailable',
          ),
        ]);
        final boundary = _FakeRoomBoundary();
        final subject = controller(
          authoritySource: authority,
          roomBoundary: boundary,
        );

        await subject.connect();
        _timerWithDuration(timers, const Duration(minutes: 8)).fire();
        await _flushAsync();
        _activeTimerWithDuration(timers, Duration.zero).fire();
        await _flushAsync();
        _activeTimerWithDuration(timers, Duration.zero).fire();
        await _flushAsync();

        expect(subject.state.phase, LiveClassroomTransportPhase.connected);
        expect(
          subject.state.failureReasonCode,
          'live_classroom_transport.authority_unavailable',
        );
        expect(boundary.disconnectCalls, 0);
        expect(authority.calls, 4);

        _activeTimerWithDuration(timers, const Duration(minutes: 10)).fire();
        await _flushAsync();

        expect(
          subject.state.phase,
          LiveClassroomTransportPhase.authorityExpired,
        );
        expect(
          subject.state.failureReasonCode,
          'live_classroom_transport.authority_expired',
        );
        expect(boundary.disconnectCalls, 1);
        await subject.disposeTransport();
      },
    );

    test('a renewal due while the provider reconnects is still made', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
        _credentials(expiresAt: now.add(const Duration(minutes: 20))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );
      await subject.connect();

      boundary.emit(LiveClassroomTransportRoomEvent.reconnecting);
      await _flushAsync();
      _timerWithDuration(timers, const Duration(minutes: 8)).fire();
      await _flushAsync();

      expect(authority.calls, 2);
      expect(
        subject.state.authorityExpiresAt,
        now.add(const Duration(minutes: 20)),
      );
      expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);

      boundary.emit(LiveClassroomTransportRoomEvent.reconnected);
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(authority.calls, 2, reason: 'nothing was owed any more');
      expect(
        timers.where((timer) => timer.isActive).map((timer) => timer.duration),
        unorderedEquals(const [Duration(minutes: 18), Duration(minutes: 20)]),
      );
      await subject.disposeTransport();
    });

    test('renewal tries spent on a lost network do not decide the lesson', () async {
      const unreachable = LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_request_failed',
      );
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
        unreachable,
        unreachable,
        unreachable,
        _credentials(expiresAt: now.add(const Duration(minutes: 20))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );
      await subject.connect();

      boundary.emit(LiveClassroomTransportRoomEvent.reconnecting);
      await _flushAsync();
      _timerWithDuration(timers, const Duration(minutes: 8)).fire();
      await _flushAsync();
      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();
      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();

      expect(authority.calls, 4);
      expect(
        timers.where((timer) => timer.isActive).map((timer) => timer.duration),
        const [Duration(minutes: 10)],
      );
      expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);

      boundary.emit(LiveClassroomTransportRoomEvent.reconnected);
      await _flushAsync();

      expect(authority.calls, 5);
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.failureReasonCode, isNull);
      expect(
        subject.state.authorityExpiresAt,
        now.add(const Duration(minutes: 20)),
      );
      expect(boundary.disconnectCalls, 0);
      await subject.disposeTransport();
    });

    test('a try that fails as the connection returns gets its retries', () async {
      const unreachable = LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_request_failed',
      );
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
        unreachable,
        unreachable,
        unreachable,
        _credentials(expiresAt: now.add(const Duration(minutes: 20))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );
      await subject.connect();
      boundary.emit(LiveClassroomTransportRoomEvent.reconnecting);
      await _flushAsync();
      _timerWithDuration(timers, const Duration(minutes: 8)).fire();
      await _flushAsync();
      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();

      authority.gate = Completer<void>();
      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();
      expect(authority.calls, 4);
      boundary.emit(LiveClassroomTransportRoomEvent.reconnected);
      await _flushAsync();
      expect(authority.calls, 4, reason: 'one renewal at a time');

      authority.gate!.complete();
      authority.gate = null;
      await _flushAsync();
      _activeTimerWithDuration(timers, Duration.zero).fire();
      await _flushAsync();

      expect(authority.calls, 5);
      expect(
        subject.state.authorityExpiresAt,
        now.add(const Duration(minutes: 20)),
      );
      await subject.disposeTransport();
    });

    test('a renewal under way never claims a lost connection is up', () async {
      for (final answer in <Object>[
        _credentials(expiresAt: now.add(const Duration(minutes: 20))),
        const LiveClassroomTransportAuthorityException(
          'live_classroom_transport.authority_request_failed',
        ),
      ]) {
        timers.clear();
        final authority = _FakeAuthoritySource([
          _credentials(expiresAt: now.add(const Duration(minutes: 10))),
          answer,
        ]);
        final boundary = _FakeRoomBoundary();
        final subject = controller(
          authoritySource: authority,
          roomBoundary: boundary,
        );
        await subject.connect();
        authority.gate = Completer<void>();
        _timerWithDuration(timers, const Duration(minutes: 8)).fire();
        await _flushAsync();
        expect(authority.calls, 2);

        boundary.emit(LiveClassroomTransportRoomEvent.reconnecting);
        await _flushAsync();
        final phases = <LiveClassroomTransportPhase>[];
        final stop = subject.addListener(
          (state) => phases.add(state.phase),
          fireImmediately: false,
        );
        authority.gate!.complete();
        await _flushAsync();

        expect(phases, everyElement(LiveClassroomTransportPhase.reconnecting));
        expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);
        stop();
        await subject.disposeTransport();
      }
    });

    test('a renewal that lands in the app\'s own ladder is dropped', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 10))),
        _credentials(expiresAt: now.add(const Duration(minutes: 20))),
        _credentials(expiresAt: now.add(const Duration(minutes: 30))),
      ]);
      final boundary = _FakeRoomBoundary();
      final pause = Completer<void>();
      final subject = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authority,
        roomBoundary: boundary,
        enabled: true,
        clock: () => now,
        timerFactory: (duration, callback) {
          final timer = _ManualTimer(duration, callback);
          timers.add(timer);
          return timer;
        },
        delay: (_) => pause.future,
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration(seconds: 2),
        ),
      );
      await subject.connect();
      final gate = authority.gate = Completer<void>();
      _timerWithDuration(timers, const Duration(minutes: 8)).fire();
      await _flushAsync();

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();
      expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);
      expect(subject.state.reconnectAttempt, 1);

      authority.gate = null;
      gate.complete();
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.reconnecting);
      expect(subject.state.authorityRole, isNull);
      expect(timers.where((timer) => timer.isActive), isEmpty);

      pause.complete();
      await _flushAsync();
      await _flushAsync();
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(
        subject.state.authorityExpiresAt,
        now.add(const Duration(minutes: 30)),
      );
      await subject.disposeTransport();
    });

    test('expires authority and disconnects the room', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      _timerWithDuration(timers, const Duration(minutes: 5)).fire();
      await _flushAsync();

      expect(subject.state.phase, LiveClassroomTransportPhase.authorityExpired);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.authority_expired',
      );
      expect(boundary.disconnectCalls, 1);
      await subject.disposeTransport();
    });

    test('can recover after a connect failure', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
        _credentials(expiresAt: now.add(const Duration(minutes: 6))),
      ]);
      final boundary = _FakeRoomBoundary()..connectError = StateError('closed');
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      expect(subject.state.phase, LiveClassroomTransportPhase.failed);
      expect(
        subject.state.failureReasonCode,
        startsWith(liveClassroomTransportConnectFailedReasonPrefix),
      );
      expect(
        subject.state.failureReasonCode,
        isNot('live_classroom_transport.connect_failed'),
      );

      boundary.connectError = null;
      await subject.connect();

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(authority.calls, 2);
      await subject.disposeTransport();
    });

    test('disposes transport resources', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      await subject.disposeTransport();

      expect(subject.state.phase, LiveClassroomTransportPhase.disposed);
      expect(boundary.disconnectCalls, 1);
      expect(boundary.disposeCalls, 1);
      expect(timers.every((timer) => !timer.isActive), true);
    });

    test('transport controller and authority remain media-agnostic', () {
      final source = [
        File(
          'lib/features/classrooms/data/live_classroom_transport_authority_repository.dart',
        ),
        File(
          'lib/features/classrooms/application/live_classroom_transport_controller.dart',
        ),
      ].map((file) => file.readAsStringSync()).join('\n');

      expect(source, isNot(contains('LocalVideoTrack')));
      expect(source, isNot(contains('VideoTrackRenderer')));
      expect(source, isNot(contains('createCameraTrack')));
      expect(source, isNot(contains('publishVideoTrack')));
      expect(source, isNot(contains('publishTrack')));
      expect(source, isNot(contains('RemoteParticipant')));
    });

    test('room transport boundary keeps render APIs out of transport', () {
      final source = File(
        'lib/features/classrooms/data/livekit_room_transport_boundary.dart',
      ).readAsStringSync();

      expect(source, contains('autoSubscribe: false'));
      expect(source, contains('publishProcessedVideoTrack'));
      expect(source, contains('publishMicrophoneTrack'));
      expect(source, contains('beginLearnerSubscription'));
      expect(source, contains('endLearnerSubscription'));
      expect(source, isNot(contains('VideoTrackRenderer')));
    });


    Future<LiveClassroomTransportController> connectedSubject({
      required _FakeRoomBoundary boundary,
      LiveClassroomLessonStillLive? lessonStillLive,
    }) async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
        lessonStillLive: lessonStillLive,
      );
      await subject.connect();
      return subject;
    }

    test('a transport death asks immediately, not after the poll cadence', () async {
      final boundary = _FakeRoomBoundary();
      var asked = 0;
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async {
          asked += 1;
          return true;
        },
      );
      final connectsBefore = boundary.connectRequests.length;

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await Future<void>.delayed(Duration.zero);

      expect(asked, 1);
      expect(boundary.connectRequests.length, greaterThan(connectsBefore));

      subject.dispose();
    });

    test('a lesson that has ended stops the ladder at zero rungs', () async {
      final boundary = _FakeRoomBoundary();
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async => false,
      );
      final connectsBefore = boundary.connectRequests.length;

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await Future<void>.delayed(Duration.zero);

      expect(
        boundary.connectRequests.length - connectsBefore,
        0,
        reason: 'an ended lesson must cost no reconnect attempts',
      );
      expect(subject.state.reconnectAttempt, 0);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.lesson_ended',
      );

      subject.dispose();
    });

    test('a lesson still running climbs exactly as it did before', () async {
      final withCheck = _FakeRoomBoundary();
      final checked = await connectedSubject(
        boundary: withCheck,
        lessonStillLive: () async => true,
      );
      final checkedBefore = withCheck.connectRequests.length;

      final without = _FakeRoomBoundary();
      final unwired = await connectedSubject(boundary: without);
      final unwiredBefore = without.connectRequests.length;

      withCheck.emit(LiveClassroomTransportRoomEvent.disconnected);
      without.emit(LiveClassroomTransportRoomEvent.disconnected);
      await Future<void>.delayed(Duration.zero);

      expect(
        withCheck.connectRequests.length - checkedBefore,
        without.connectRequests.length - unwiredBefore,
      );
      expect(checked.state.reconnectAttempt, unwired.state.reconnectAttempt);
      expect(checked.state.failureReasonCode, unwired.state.failureReasonCode);

      checked.dispose();
      unwired.dispose();
    });

    test('a check that throws leaves the ladder alone', () async {
      final boundary = _FakeRoomBoundary();
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async => throw StateError('check unavailable'),
      );
      final connectsBefore = boundary.connectRequests.length;

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await Future<void>.delayed(Duration.zero);

      expect(boundary.connectRequests.length, greaterThan(connectsBefore));

      subject.dispose();
    });


    test('a lost connection announced twice starts one ladder', () async {
      final boundary = _FakeRoomBoundary();
      final asked = Completer<bool>();
      var checks = 0;
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () {
          checks += 1;
          return asked.future;
        },
      );
      final connectsBefore = boundary.connectRequests.length;

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();
      asked.complete(true);
      await _flushAsync();

      expect(checks, 1);
      expect(boundary.connectRequests.length - connectsBefore, 1);
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.reconnectAttempt, 1);

      subject.dispose();
    });

    test('a rung that fails to connect climbs to the next by itself', () async {
      final boundary = _FakeRoomBoundary();
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async => true,
      );
      final connectsBefore = boundary.connectRequests.length;
      boundary.connectScript.addAll([StateError('rung one failed'), null]);

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();
      await _flushAsync();

      expect(boundary.connectRequests.length - connectsBefore, 2);
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(subject.state.reconnectAttempt, 2);

      subject.dispose();
    });

    test('a ladder whose every rung fails ends as exhausted', () async {
      final boundary = _FakeRoomBoundary();
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async => true,
      );
      final connectsBefore = boundary.connectRequests.length;
      boundary.connectError = StateError('provider unreachable');

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();
      await _flushAsync();
      await _flushAsync();

      expect(boundary.connectRequests.length - connectsBefore, 2);
      expect(subject.state.phase, LiveClassroomTransportPhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.reconnect_exhausted',
      );

      subject.dispose();
    });

    test('a lesson that ended stops the ladder between rungs', () async {
      final boundary = _FakeRoomBoundary();
      var checks = 0;
      final subject = await connectedSubject(
        boundary: boundary,
        lessonStillLive: () async => ++checks == 1,
      );
      final connectsBefore = boundary.connectRequests.length;
      boundary.connectError = StateError('provider unreachable');

      boundary.emit(LiveClassroomTransportRoomEvent.disconnected);
      await _flushAsync();
      await _flushAsync();

      expect(checks, 2);
      expect(boundary.connectRequests.length - connectsBefore, 1);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.lesson_ended',
      );

      subject.dispose();
    });

    test('a single connect stays a single attempt', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectError = StateError('provider unreachable');
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect();
      await _flushAsync();

      expect(authority.calls, 1);
      expect(boundary.connectRequests, hasLength(1));
      expect(subject.state.phase, LiveClassroomTransportPhase.failed);
      await subject.disposeTransport();
    });

    test('a retried connect returns only when the transport is up', () async {
      final authority = _FakeAuthoritySource([
        _credentials(
          authorization: 'first',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
        _credentials(
          authorization: 'second',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
        _credentials(
          authorization: 'third',
          expiresAt: now.add(const Duration(minutes: 5)),
        ),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectScript.addAll([
          StateError('join timed out'),
          StateError('join timed out'),
          null,
        ]);
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect(retryConnectFailure: true);

      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      expect(authority.calls, 3);
      expect(boundary.connectRequests.map((request) => request.authorization), [
        'first',
        'second',
        'third',
      ]);
      expect(subject.state.reconnectAttempt, 0);
      expect(subject.state.failureReasonCode, isNull);
      await subject.disposeTransport();
    });

    test('a retried connect that never comes up fails honestly', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectError = StateError('provider unreachable');
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect(retryConnectFailure: true);

      expect(boundary.connectRequests, hasLength(3));
      expect(authority.calls, 3);
      expect(subject.state.phase, LiveClassroomTransportPhase.failed);
      expect(
        subject.state.failureReasonCode,
        startsWith('$liveClassroomTransportConnectFailedReasonPrefix.'),
      );
      expect(subject.state.reconnectAttempt, 0);
      await subject.disposeTransport();
    });

    test('an authority answer is final for a retried connect', () async {
      final authority = _FakeAuthoritySource([
        const LiveClassroomTransportAuthorityException(
          'live_classroom_transport.authority_denied',
        ),
      ]);
      final boundary = _FakeRoomBoundary();
      final subject = controller(
        authoritySource: authority,
        roomBoundary: boundary,
      );

      await subject.connect(retryConnectFailure: true);

      expect(authority.calls, 1);
      expect(boundary.connectRequests, isEmpty);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_transport.authority_denied',
      );
      await subject.disposeTransport();
    });

    test('leaving during the pause stops a retried connect', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectError = StateError('provider unreachable');
      final pause = Completer<void>();
      final subject = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authority,
        roomBoundary: boundary,
        enabled: true,
        clock: () => now,
        delay: (_) => pause.future,
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration(seconds: 2),
        ),
      );

      final connecting = subject.connect(retryConnectFailure: true);
      await _flushAsync();
      expect(boundary.connectRequests, hasLength(1));
      expect(subject.state.hasActiveLifecycle, isTrue);

      await subject.disconnect();
      pause.complete();
      await connecting;

      expect(boundary.connectRequests, hasLength(1));
      expect(subject.state.phase, LiveClassroomTransportPhase.disconnected);
      await subject.disposeTransport();
    });

    test('a connect after leaving waits for the old ladder to unwind', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectScript.addAll([StateError('join timed out'), null]);
      final pause = Completer<void>();
      final subject = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authority,
        roomBoundary: boundary,
        enabled: true,
        clock: () => now,
        delay: (_) => pause.future,
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration(seconds: 2),
        ),
      );

      final first = subject.connect(retryConnectFailure: true);
      await _flushAsync();
      await subject.disconnect();
      final again = subject.connect();
      await _flushAsync();
      expect(boundary.connectRequests, hasLength(1));

      pause.complete();
      await first;
      await again;

      expect(boundary.connectRequests, hasLength(2));
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      await subject.disposeTransport();
    });

    test('a second connect during a retried connect starts nothing', () async {
      final authority = _FakeAuthoritySource([
        _credentials(expiresAt: now.add(const Duration(minutes: 5))),
      ]);
      final boundary = _FakeRoomBoundary()
        ..connectScript.addAll([StateError('join timed out'), null]);
      final pause = Completer<void>();
      final subject = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authority,
        roomBoundary: boundary,
        enabled: true,
        clock: () => now,
        delay: (_) => pause.future,
        reconnectPolicy: const LiveClassroomTransportReconnectPolicy(
          maxAttempts: 2,
          delay: Duration(seconds: 2),
        ),
      );

      final connecting = subject.connect(retryConnectFailure: true);
      await _flushAsync();
      await subject.connect();
      await subject.connect(retryConnectFailure: true);
      expect(boundary.connectRequests, hasLength(1));

      pause.complete();
      await connecting;

      expect(boundary.connectRequests, hasLength(2));
      expect(subject.state.phase, LiveClassroomTransportPhase.connected);
      await subject.disposeTransport();
    });
  });
}

Future<void> _flushAsync() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

_ManualTimer _timerWithDuration(List<_ManualTimer> timers, Duration duration) {
  return timers.firstWhere((timer) => timer.duration == duration);
}

_ManualTimer _activeTimerWithDuration(
  List<_ManualTimer> timers,
  Duration duration,
) {
  return timers.firstWhere(
    (timer) => timer.isActive && timer.duration == duration,
  );
}

LiveClassroomTransportCredentials _credentials({
  String endpoint = 'wss://livekit.test',
  String authorization = 'provider-token',
  LiveClassroomTransportAuthorityRole role =
      LiveClassroomTransportAuthorityRole.host,
  required DateTime expiresAt,
}) {
  return LiveClassroomTransportCredentials(
    endpoint: endpoint,
    authorization: authorization,
    expiresAt: expiresAt,
    role: role,
  );
}
