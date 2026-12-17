import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';


final class _RecordedFunnelEvent {
  _RecordedFunnelEvent({
    required this.event,
    required this.classroomId,
    required this.audience,
    required this.attemptId,
    this.gatheringId,
    this.liveState,
    this.canJoinLive,
    this.failureReasonCode,
    this.failureKind,
    this.httpStatusClass,
    this.durationMs,
  });

  final LiveClassroomJoinFunnelEvent event;
  final String classroomId;
  final String audience;
  final String? attemptId;
  final String? gatheringId;
  final String? liveState;
  final bool? canJoinLive;
  final String? failureReasonCode;
  final String? failureKind;
  final String? httpStatusClass;
  final int? durationMs;
}

final class _RecordingFunnelSink implements LiveClassroomJoinFunnelSink {
  final List<_RecordedFunnelEvent> events = [];
  int attempts = 0;
  String? _attemptId;

  @override
  String beginAttempt() {
    attempts += 1;
    _attemptId = 'attempt-$attempts';
    return _attemptId!;
  }

  @override
  String? get currentAttemptId => _attemptId;

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    events.add(
      _RecordedFunnelEvent(
        event: event,
        classroomId: classroomId,
        audience: audience,
        attemptId: _attemptId,
        gatheringId: gatheringId,
        liveState: liveState,
        canJoinLive: canJoinLive,
        failureReasonCode: failureReasonCode,
        failureKind: failureKind,
        httpStatusClass: httpStatusClass,
        durationMs: durationMs,
      ),
    );
  }
}

final class _ExplodingFunnelSink implements LiveClassroomJoinFunnelSink {
  @override
  String beginAttempt() => throw StateError('sink exploded on begin');

  @override
  String? get currentAttemptId => null;

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    throw StateError('sink exploded on report');
  }
}

final class _AuthoritySource implements LiveClassroomTransportAuthoritySource {
  _AuthoritySource({this.failure});

  final Object? failure;
  int calls = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    calls += 1;
    final error = failure;
    if (error != null) throw error;
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://livekit.test',
      authorization: 'provider-token-$calls',
      expiresAt: DateTime.utc(2026, 7, 30, 20, 30),
      role: LiveClassroomTransportAuthorityRole.host,
    );
  }
}

final class _RoomBoundary implements LiveClassroomTransportRoomBoundary {
  _RoomBoundary({this.connectError});

  final Object? connectError;
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    final error = connectError;
    if (error != null) throw error;
  }

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() async {
    await _events.close();
  }
}

final class _TransportRuntime implements LiveClassroomRuntimeController {
  _TransportRuntime(this._transport, {this.startError});

  final LiveClassroomTransportController _transport;
  final Object? startError;

  @override
  Future<void> start() async {
    final error = startError;
    if (error != null) throw error;
    await _transport.connect();
  }

  @override
  Future<void> stop() async {}
}

final class _ManualTimer implements Timer {
  @override
  void cancel() {}
  @override
  bool get isActive => false;
  @override
  int get tick => 0;
}

({
  LiveClassroomJoinController join,
  LiveClassroomTransportController transport,
  _AuthoritySource authority,
})
_build({
  required LiveClassroomJoinFunnelSink sink,
  Object? authorityFailure,
  Object? connectError,
  Object? runtimeStartError,
  String audience = 'teacher',
}) {
  final authority = _AuthoritySource(failure: authorityFailure);
  final transport = LiveClassroomTransportController(
    classroomId: 'classroom-1',
    authoritySource: authority,
    roomBoundary: _RoomBoundary(connectError: connectError),
    enabled: true,
    clock: () => DateTime.utc(2026, 7, 30, 19, 27),
    timerFactory: (_, _) => _ManualTimer(),
    delay: (_) async {},
  );
  final join = LiveClassroomJoinController(
    gatheringId: 'gathering-1',
    runtimeController: _TransportRuntime(
      transport,
      startError: runtimeStartError,
    ),
    transportController: transport,
    funnelSink: sink,
    audience: audience,
  );
  return (join: join, transport: transport, authority: authority);
}

void main() {
  test('a successful join reports both edges', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(sink: sink);
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.attempts, 1);
    expect(sink.events.map((e) => e.event), [
      LiveClassroomJoinFunnelEvent.joinRequested,
      LiveClassroomJoinFunnelEvent.transportConnected,
    ]);
    final opening = sink.events.first;
    expect(opening.classroomId, 'classroom-1');
    expect(opening.audience, 'teacher');
    expect(opening.gatheringId, 'gathering-1');
    expect(sink.events.map((e) => e.attemptId).toSet(), hasLength(1));
    expect(sink.events.last.durationMs, isNotNull);
  });

  test('a press the surface refuses is still reported', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(sink: sink);
    addTearDown(harness.transport.disposeTransport);

    harness.join.reportBlockedAttempt(
      reasonCode: 'live_classroom_join.live_state_not_eligible:scheduled',
    );

    expect(sink.attempts, 1);
    expect(sink.events.map((e) => e.event), [
      LiveClassroomJoinFunnelEvent.joinBlocked,
    ]);
    expect(
      sink.events.single.failureReasonCode,
      'live_classroom_join.live_state_not_eligible:scheduled',
    );
    expect(harness.join.state.phase, LiveClassroomJoinPhase.idle);
  });

  test('the blocked edge has its own wire name', () {
    expect(LiveClassroomJoinFunnelEvent.joinBlocked.wireName, 'join_blocked');
    for (final event in LiveClassroomJoinFunnelEvent.values) {
      if (event == LiveClassroomJoinFunnelEvent.joinBlocked) continue;
      expect(
        event.wireName,
        isNot(LiveClassroomJoinFunnelEvent.joinBlocked.wireName),
      );
    }
  });

  test('a refused token reports token_denied with its status class', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(
      sink: sink,
      authorityFailure: const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_denied',
      ),
    );
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.events.map((e) => e.event), [
      LiveClassroomJoinFunnelEvent.joinRequested,
      LiveClassroomJoinFunnelEvent.tokenDenied,
    ]);
    final terminal = sink.events.last;
    expect(
      terminal.failureReasonCode,
      'live_classroom_transport.authority_denied',
    );
    expect(terminal.httpStatusClass, '4xx');
  });

  test('a 401 against the token endpoint is a visible 4xx denial', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(
      sink: sink,
      authorityFailure: const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_request_failed',
        httpStatusClass: '4xx',
      ),
    );
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.events.last.event, LiveClassroomJoinFunnelEvent.tokenDenied);
    expect(
      sink.events.last.failureReasonCode,
      'live_classroom_transport.authority_request_failed',
    );
    expect(sink.events.last.httpStatusClass, '4xx');
  });

  test('the wire status maps onto the funnel status-class vocabulary', () {
    expect(liveClassroomTransportHttpStatusClass(401), '4xx');
    expect(liveClassroomTransportHttpStatusClass(403), '4xx');
    expect(liveClassroomTransportHttpStatusClass(200), '2xx');
    expect(liveClassroomTransportHttpStatusClass(307), '3xx');
    expect(liveClassroomTransportHttpStatusClass(503), '5xx');
    expect(liveClassroomTransportHttpStatusClass(null), isNull);
    expect(liveClassroomTransportHttpStatusClass(100), isNull);
    expect(liveClassroomTransportHttpStatusClass(999), isNull);
  });

  test('the attempt context rides every edge of the attempt', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(sink: sink);
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join(liveState: 'live', canJoinLive: true);

    expect(sink.events, hasLength(2));
    for (final event in sink.events) {
      expect(event.liveState, 'live');
      expect(event.canJoinLive, true);
    }
  });

  test('an unavailable authority is reported as a 5xx denial', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(
      sink: sink,
      authorityFailure: const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_unavailable',
      ),
    );
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.events.last.event, LiveClassroomJoinFunnelEvent.tokenDenied);
    expect(sink.events.last.httpStatusClass, '5xx');
  });

  test(
    'a failure after the token stage is reported as runtime_failed, not a denial',
    () async {
      final sink = _RecordingFunnelSink();
      final harness = _build(
        sink: sink,
        connectError: StateError('room refused the connection'),
      );
      addTearDown(harness.transport.disposeTransport);

      await harness.join.join();

      expect(harness.authority.calls, 1);
      expect(
        sink.events.last.event,
        LiveClassroomJoinFunnelEvent.runtimeFailed,
      );
      expect(
        sink.events.last.failureReasonCode,
        startsWith('live_classroom_transport.connect_failed'),
      );
      expect(sink.events.last.httpStatusClass, isNull);
    },
  );

  test('a thrown runtime reports runtime_failed with the recovery kind', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(
      sink: sink,
      runtimeStartError: StateError('runtime died before the token request'),
    );
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.events.map((e) => e.event), [
      LiveClassroomJoinFunnelEvent.joinRequested,
      LiveClassroomJoinFunnelEvent.runtimeFailed,
    ]);
    expect(
      sink.events.last.failureKind,
      LiveClassroomFailureKind.runtimeException.name,
    );
    expect(harness.authority.calls, 0);
  });

  test('the learner path reports its own audience', () async {
    final sink = _RecordingFunnelSink();
    final harness = _build(sink: sink, audience: 'learner');
    addTearDown(harness.transport.disposeTransport);

    await harness.join.join();

    expect(sink.events.every((e) => e.audience == 'learner'), true);
  });

  group('fail-open: a telemetry defect never becomes a teaching defect', () {
    test('a throwing sink does not break a successful join', () async {
      final harness = _build(sink: _ExplodingFunnelSink());
      addTearDown(harness.transport.disposeTransport);

      await harness.join.join();

      expect(harness.authority.calls, 1);
      expect(harness.transport.state.isConnected, true);
      expect(harness.join.state.phase, LiveClassroomJoinPhase.joined);
    });

    test('a throwing sink does not mask a real join failure', () async {
      final harness = _build(
        sink: _ExplodingFunnelSink(),
        authorityFailure: const LiveClassroomTransportAuthorityException(
          'live_classroom_transport.authority_denied',
        ),
      );
      addTearDown(harness.transport.disposeTransport);

      await harness.join.join();

      expect(harness.join.state.phase, LiveClassroomJoinPhase.failed);
      expect(
        harness.join.state.failureReasonCode,
        'live_classroom_transport.authority_denied',
      );
    });
  });

  test('the default sink is inert and changes nothing', () async {
    final authority = _AuthoritySource();
    final transport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authority,
      roomBoundary: _RoomBoundary(),
      enabled: true,
      clock: () => DateTime.utc(2026, 7, 30, 19, 27),
      timerFactory: (_, _) => _ManualTimer(),
      delay: (_) async {},
    );
    addTearDown(transport.disposeTransport);
    final join = LiveClassroomJoinController(
      gatheringId: 'gathering-1',
      runtimeController: _TransportRuntime(transport),
      transportController: transport,
    );

    await join.join();

    expect(join.state.phase, LiveClassroomJoinPhase.joined);
    expect(authority.calls, 1);
  });
}
