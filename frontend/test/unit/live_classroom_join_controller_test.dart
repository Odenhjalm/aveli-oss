import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';

void main() {
  for (final role in LiveClassroomTransportAuthorityRole.values) {
    test(
      '${role.name} Join owns one initial token and one connection',
      () async {
        final authority = _RecordingAuthoritySource(role: role);
        final room = _RecordingRoomBoundary();
        final transport = LiveClassroomTransportController(
          classroomId: 'classroom-1',
          authoritySource: authority,
          roomBoundary: room,
          enabled: true,
        );
        addTearDown(transport.disposeTransport);
        final runtime = _RecordingRuntimeController(transport);
        final join = LiveClassroomJoinController(
          gatheringId: 'gathering-1',
          runtimeController: runtime,
          transportController: transport,
        );

        expect(join.state.phase, LiveClassroomJoinPhase.idle);
        expect(authority.requestCount, 0);
        expect(room.connectCount, 0);
        expect(transport.state.phase, LiveClassroomTransportPhase.idle);

        await join.join();

        expect(runtime.startCount, 1);
        expect(authority.requestCount, 1);
        expect(room.connectCount, 1);
        expect(room.lastRequest?.authorization, 'canonical-join-token');
        expect(transport.state.phase, LiveClassroomTransportPhase.connected);
        expect(join.state.phase, LiveClassroomJoinPhase.joined);
        expect(join.state.gatheringId, 'gathering-1');

        await join.join();

        expect(runtime.startCount, 1);
        expect(authority.requestCount, 1);
        expect(room.connectCount, 1);
      },
    );
  }

  test('token or transport failure never becomes Joined', () async {
    final authority = _RecordingAuthoritySource(
      role: LiveClassroomTransportAuthorityRole.participant,
      failure: const LiveClassroomTransportAuthorityException(
        'live_classroom_transport.authority_denied',
      ),
    );
    final room = _RecordingRoomBoundary();
    final transport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authority,
      roomBoundary: room,
      enabled: true,
    );
    addTearDown(transport.disposeTransport);
    final join = LiveClassroomJoinController(
      gatheringId: 'gathering-1',
      runtimeController: _RecordingRuntimeController(transport),
      transportController: transport,
    );

    await join.join();

    expect(authority.requestCount, 1);
    expect(room.connectCount, 0);
    expect(transport.state.phase, LiveClassroomTransportPhase.failed);
    expect(join.state.phase, LiveClassroomJoinPhase.failed);
    expect(join.state.isJoined, isFalse);
    expect(
      join.state.failureReasonCode,
      'live_classroom_transport.authority_denied',
    );
  });

  test('duplicate Join while entry is in flight remains one attempt', () async {
    final startGate = Completer<void>();
    final authority = _RecordingAuthoritySource(
      role: LiveClassroomTransportAuthorityRole.participant,
    );
    final room = _RecordingRoomBoundary();
    final transport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authority,
      roomBoundary: room,
      enabled: true,
    );
    addTearDown(transport.disposeTransport);
    final runtime = _RecordingRuntimeController(
      transport,
      startGate: startGate.future,
    );
    final join = LiveClassroomJoinController(
      gatheringId: 'gathering-1',
      runtimeController: runtime,
      transportController: transport,
    );

    final firstJoin = join.join();
    final duplicateJoin = join.join();

    expect(join.state.phase, LiveClassroomJoinPhase.joining);
    expect(runtime.startCount, 1);
    expect(authority.requestCount, 0);
    expect(room.connectCount, 0);

    startGate.complete();
    await Future.wait([firstJoin, duplicateJoin]);

    expect(runtime.startCount, 1);
    expect(authority.requestCount, 1);
    expect(room.connectCount, 1);
    expect(join.state.phase, LiveClassroomJoinPhase.joined);
  });

  test(
    'runtime failure never requests transport authority or becomes Joined',
    () async {
      final authority = _RecordingAuthoritySource(
        role: LiveClassroomTransportAuthorityRole.participant,
      );
      final room = _RecordingRoomBoundary();
      final transport = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authority,
        roomBoundary: room,
        enabled: true,
      );
      addTearDown(transport.disposeTransport);
      final join = LiveClassroomJoinController(
        gatheringId: 'gathering-1',
        runtimeController: _RecordingRuntimeController(
          transport,
          startError: StateError('runtime failed'),
        ),
        transportController: transport,
      );

      await join.join();

      expect(authority.requestCount, 0);
      expect(room.connectCount, 0);
      expect(join.state.phase, LiveClassroomJoinPhase.failed);
      expect(
        join.state.failureReasonCode,
        'live_classroom_join.runtime_failed',
      );
    },
  );

  test('runtime failure routes PR.4 runtimeException recovery', () async {
    final authority = _RecordingAuthoritySource(
      role: LiveClassroomTransportAuthorityRole.participant,
    );
    final room = _RecordingRoomBoundary();
    final transport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authority,
      roomBoundary: room,
      enabled: true,
    );
    addTearDown(transport.disposeTransport);
    final recovery = _RecordingFailureRecovery();
    final join = LiveClassroomJoinController(
      gatheringId: 'gathering-1',
      runtimeController: _RecordingRuntimeController(
        transport,
        startError: StateError('runtime start failed'),
      ),
      transportController: transport,
      failureRecoveryResolver: () => recovery,
    );

    await join.join();

    expect(join.state.phase, LiveClassroomJoinPhase.failed);
    expect(recovery.kinds, [LiveClassroomFailureKind.runtimeException]);
    expect(recovery.reasonCodes, ['live_classroom_join.runtime_failed']);

    final happyAuthority = _RecordingAuthoritySource(
      role: LiveClassroomTransportAuthorityRole.participant,
    );
    final happyRoom = _RecordingRoomBoundary();
    final happyTransport = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: happyAuthority,
      roomBoundary: happyRoom,
      enabled: true,
    );
    addTearDown(happyTransport.disposeTransport);
    final happyRecovery = _RecordingFailureRecovery();
    final happyJoin = LiveClassroomJoinController(
      gatheringId: 'gathering-2',
      runtimeController: _RecordingRuntimeController(happyTransport),
      transportController: happyTransport,
      failureRecoveryResolver: () => happyRecovery,
    );

    await happyJoin.join();

    expect(happyJoin.state.phase, LiveClassroomJoinPhase.joined);
    expect(happyRecovery.kinds, isEmpty);
  });
}

final class _RecordingFailureRecovery
    implements LiveClassroomFailureRecoveryCommands {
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
      outcome: LiveClassroomFailureRecoveryOutcome.fallbackApplied,
      reasonCode: reasonCode,
    );
  }
}

class _RecordingAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  _RecordingAuthoritySource({required this.role, this.failure});

  final LiveClassroomTransportAuthorityRole role;
  final LiveClassroomTransportAuthorityException? failure;
  int requestCount = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    requestCount += 1;
    final error = failure;
    if (error != null) throw error;
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://media.test',
      authorization: 'canonical-join-token',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      role: role,
    );
  }
}

class _RecordingRoomBoundary implements LiveClassroomTransportRoomBoundary {
  final _events = StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  int connectCount = 0;
  LiveClassroomTransportConnectRequest? lastRequest;

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    connectCount += 1;
    lastRequest = request;
  }

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() => _events.close();
}

class _RecordingRuntimeController implements LiveClassroomRuntimeController {
  _RecordingRuntimeController(
    this.transportController, {
    this.startError,
    this.startGate,
  });

  final LiveClassroomTransportController transportController;
  final Object? startError;
  final Future<void>? startGate;
  int startCount = 0;

  @override
  Future<void> start() async {
    startCount += 1;
    final error = startError;
    if (error != null) throw error;
    final gate = startGate;
    if (gate != null) await gate;
    await transportController.connect();
  }

  @override
  Future<void> stop() => transportController.disconnect();
}
