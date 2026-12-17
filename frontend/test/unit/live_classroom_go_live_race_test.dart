import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';


final class _LiveGate {
  _LiveGate({this.deniesBeforeLive = 2});

  int deniesBeforeLive;
  int denials = 0;
  int issued = 0;

  bool get isLive => denials >= deniesBeforeLive;
}

final class _RacingAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  _RacingAuthoritySource(this.gate, {this.permanentReason});

  final _LiveGate gate;
  final String? permanentReason;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    final permanent = permanentReason;
    if (permanent != null) {
      gate.denials += 1;
      throw LiveClassroomTransportAuthorityException(permanent);
    }
    if (!gate.isLive) {
      gate.denials += 1;
      throw const LiveClassroomTransportAuthorityException(
        liveClassroomTransportLiveNotReadyReason,
      );
    }
    gate.issued += 1;
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://livekit.test',
      authorization: 'host-token-${gate.issued}',
      expiresAt: DateTime.utc(2026, 7, 31, 7),
      role: LiveClassroomTransportAuthorityRole.host,
    );
  }
}

final class _RoomBoundary implements LiveClassroomTransportRoomBoundary {
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {}

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() async {
    await _events.close();
  }
}

final class _TeacherRuntime implements LiveClassroomRuntimeController {
  _TeacherRuntime(this._transport, {this.mediaStartError});

  final LiveClassroomTransportController _transport;
  final Object? mediaStartError;

  int mediaStarts = 0;
  int mediaDisposals = 0;

  @override
  Future<void> start() async {
    mediaStarts += 1;
    final error = mediaStartError;
    if (error == null) {
    }
    await _transport.connect();
  }

  @override
  Future<void> stop() async {
    mediaDisposals += 1;
  }
}

final class _RecordingRecovery implements LiveClassroomFailureRecoveryCommands {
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
    return LiveClassroomFailureRecoveryRecord(
      plan: LiveClassroomFailureRecoveryPolicy.planFor(kind),
      outcome: LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy,
      reasonCode: reasonCode,
    );
  }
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
  _TeacherRuntime runtime,
  _RecordingRecovery recovery,
  _LiveGate gate,
  List<Duration> delays,
})
_build({int deniesBeforeLive = 2, String? permanentReason, Object? mediaError}) {
  final gate = _LiveGate(deniesBeforeLive: deniesBeforeLive);
  final transport = LiveClassroomTransportController(
    classroomId: 'classroom-1',
    authoritySource: _RacingAuthoritySource(
      gate,
      permanentReason: permanentReason,
    ),
    roomBoundary: _RoomBoundary(),
    enabled: true,
    clock: () => DateTime.utc(2026, 7, 31, 6, 9),
    timerFactory: (_, _) => _ManualTimer(),
    delay: (_) async {},
  );
  final runtime = _TeacherRuntime(transport, mediaStartError: mediaError);
  final recovery = _RecordingRecovery();
  final delays = <Duration>[];
  final join = LiveClassroomJoinController(
    gatheringId: 'gathering-1',
    runtimeController: runtime,
    transportController: transport,
    failureRecoveryResolver: () => recovery,
    delay: (duration) async => delays.add(duration),
  );
  return (
    join: join,
    transport: transport,
    runtime: runtime,
    recovery: recovery,
    gate: gate,
    delays: delays,
  );
}

void main() {
  test(
    '(a) a token requested before live auto-retries and succeeds without a re-press',
    () async {
      final h = _build(deniesBeforeLive: 2);
      addTearDown(h.transport.disposeTransport);

      await h.join.join();

      expect(h.gate.denials, 2);
      expect(h.gate.issued, 1);
      expect(h.transport.state.hasHostAuthority, true);
      expect(h.transport.state.isConnected, true);
      expect(h.join.state.phase, LiveClassroomJoinPhase.joined);
    },
  );

  test('(b) the transient is routed to PR.4 recovery, not a fatal teardown', () async {
    final h = _build(deniesBeforeLive: 2);
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.recovery.kinds, [
      LiveClassroomFailureKind.providerTransientError,
      LiveClassroomFailureKind.providerTransientError,
    ]);
    expect(
      h.recovery.reasonCodes,
      everyElement(liveClassroomTransportLiveNotReadyReason),
    );
    expect(
      h.recovery.kinds.contains(LiveClassroomFailureKind.runtimeException),
      false,
    );
    for (final kind in h.recovery.kinds) {
      expect(LiveClassroomFailureRecoveryPolicy.planFor(kind).roomRemainsAlive,
          true);
    }
  });

  test('(c) the media session is never torn down over the transient', () async {
    final h = _build(deniesBeforeLive: 3);
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.runtime.mediaDisposals, 0);
    expect(h.runtime.mediaStarts, greaterThan(1));
    expect(h.join.state.phase, LiveClassroomJoinPhase.joined);
  });

  test('(c2) the retry path is reached even when local media failed', () async {
    final h = _build(
      deniesBeforeLive: 2,
      mediaError: StateError('camera in use'),
    );
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.gate.issued, 1);
    expect(h.runtime.mediaDisposals, 0);
    expect(h.join.state.phase, LiveClassroomJoinPhase.joined);
  });

  test('(d) a permanent denial fails honestly and does not loop', () async {
    final h = _build(
      permanentReason: 'live_classroom_transport.authority_denied',
    );
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.join.state.phase, LiveClassroomJoinPhase.failed);
    expect(
      h.join.state.failureReasonCode,
      'live_classroom_transport.authority_denied',
    );
    expect(h.gate.denials, 1);
    expect(h.recovery.kinds, isEmpty);
    expect(h.delays, isEmpty);
  });

  test('(d2) a session that never goes live stops at the bounded window', () async {
    final h = _build(deniesBeforeLive: 1000);
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.join.state.phase, LiveClassroomJoinPhase.failed);
    expect(
      h.join.state.failureReasonCode,
      liveClassroomTransportLiveNotReadyReason,
    );
    expect(h.delays, hasLength(10));
    expect(h.delays.first, const Duration(seconds: 1));
    expect(h.delays.last, const Duration(seconds: 8));
    expect(
      h.delays.fold(Duration.zero, (a, b) => a + b),
      const Duration(seconds: 59),
    );
  });

  test('(f) a session being closed by the sweep stops instead of racing it', () async {
    final h = _build(permanentReason: liveClassroomTransportLiveClosingReason);
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.join.state.phase, LiveClassroomJoinPhase.failed);
    expect(
      h.join.state.failureReasonCode,
      liveClassroomTransportLiveClosingReason,
    );
    expect(h.gate.denials, 1);
    expect(h.delays, isEmpty);
  });

  test('(e) a finished session fails immediately instead of spinning', () async {
    final h = _build(permanentReason: liveClassroomTransportLiveEndedReason);
    addTearDown(h.transport.disposeTransport);

    await h.join.join();

    expect(h.join.state.phase, LiveClassroomJoinPhase.failed);
    expect(
      h.join.state.failureReasonCode,
      liveClassroomTransportLiveEndedReason,
    );
    expect(h.gate.denials, 1);
    expect(h.delays, isEmpty);
    expect(h.recovery.kinds, isEmpty);
  });

  group('the 403 that self-heals stays distinguishable from one that does not', () {
    test('live_lifecycle_terminal_not_token_eligible maps to the ended reason', () {
      expect(
        authorityReasonForResponseForTest(
          statusCode: 403,
          detail: 'live_lifecycle_terminal_not_token_eligible',
        ),
        liveClassroomTransportLiveEndedReason,
      );
    });

    test('the terminal reason is never the retryable one', () {
      expect(
        liveClassroomTransportLiveEndedReason,
        isNot(liveClassroomTransportLiveNotReadyReason),
      );
      expect(
        liveClassroomTransportLiveClosingReason,
        isNot(liveClassroomTransportLiveNotReadyReason),
      );
      expect(
        liveClassroomTransportLiveClosingReason,
        isNot(liveClassroomTransportLiveEndedReason),
      );
    });

    test('the closure sweep denial is terminal, not retryable', () {
      expect(
        authorityReasonForResponseForTest(
          statusCode: 403,
          detail: 'live_lifecycle_closing_not_token_eligible',
        ),
        liveClassroomTransportLiveClosingReason,
      );
    });

    test('a missing room at `opening` is retryable, at `live` it is not', () {
      expect(
        authorityReasonForResponseForTest(
          statusCode: 403,
          detail: 'provider_room_mapping_missing',
        ),
        liveClassroomTransportLiveNotReadyReason,
      );
      expect(
        authorityReasonForResponseForTest(
          statusCode: 503,
          detail: 'provider_room_mapping_missing',
        ),
        'live_classroom_transport.authority_unavailable',
      );
    });

    test('live_lifecycle_not_token_eligible maps to the retryable reason', () {
      expect(
        authorityReasonForResponseForTest(
          statusCode: 403,
          detail: 'live_lifecycle_not_token_eligible',
        ),
        liveClassroomTransportLiveNotReadyReason,
      );
    });

    test('any other 403 stays a permanent denial', () {
      expect(
        authorityReasonForResponseForTest(
          statusCode: 403,
          detail: 'classroom_access_denied',
        ),
        'live_classroom_transport.authority_denied',
      );
      expect(
        authorityReasonForResponseForTest(statusCode: 403, detail: null),
        'live_classroom_transport.authority_denied',
      );
    });

    test('non-403 statuses are unchanged', () {
      expect(
        authorityReasonForResponseForTest(statusCode: 404, detail: null),
        'live_classroom_transport.classroom_not_found',
      );
      expect(
        authorityReasonForResponseForTest(statusCode: 503, detail: null),
        'live_classroom_transport.authority_unavailable',
      );
      expect(
        authorityReasonForResponseForTest(
          statusCode: 503,
          detail: 'live_lifecycle_not_token_eligible',
        ),
        'live_classroom_transport.authority_unavailable',
      );
    });
  });
}
