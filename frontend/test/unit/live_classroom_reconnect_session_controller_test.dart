import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';

final class _RecordingReconnectObserver
    implements LiveClassroomReconnectSessionObserver {
  final List<LiveClassroomReconnectPhase> phases = [];
  final List<String?> reasonCodes = [];

  @override
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {
    phases.add(phase);
    reasonCodes.add(reasonCode);
  }
}

void main() {
  group('LiveClassroomReconnectSessionController', () {
    late _RecordingReconnectObserver observer;
    late int restoreCalls;
    late List<String> failureRecoveries;

    setUp(() {
      observer = _RecordingReconnectObserver();
      restoreCalls = 0;
      failureRecoveries = <String>[];
    });

    LiveClassroomReconnectSessionController subject({
      LiveClassroomReconnectRole role = LiveClassroomReconnectRole.teacher,
      Object? restoreError,
      Object? firstRestoreError,
      Future<void>? restoring,
      Future<void> Function()? settleSession,
    }) {
      return LiveClassroomReconnectSessionController(
        role: role,
        restoreSession: () async {
          restoreCalls += 1;
          await restoring;
          if (restoreError != null) throw restoreError;
          if (firstRestoreError != null && restoreCalls == 1) {
            throw firstRestoreError;
          }
        },
        settleSession: settleSession,
        failureRecovery: (reasonCode) async {
          failureRecoveries.add(reasonCode);
        },
        observer: observer,
      );
    }

    test(
      'restores session once when transport reconnect attempt succeeds',
      () async {
        final controller = subject();

        await controller.observeTransportState(
          previous: _transportState(LiveClassroomTransportPhase.connected),
          next: _transportState(
            LiveClassroomTransportPhase.reconnecting,
            reconnectAttempt: 1,
          ),
        );
        await controller.observeTransportState(
          previous: _transportState(
            LiveClassroomTransportPhase.reconnecting,
            reconnectAttempt: 1,
          ),
          next: _transportState(
            LiveClassroomTransportPhase.connected,
            reconnectAttempt: 1,
          ),
        );
        await controller.observeTransportState(
          previous: _transportState(
            LiveClassroomTransportPhase.connected,
            reconnectAttempt: 1,
          ),
          next: _transportState(
            LiveClassroomTransportPhase.connected,
            reconnectAttempt: 1,
          ),
        );

        expect(restoreCalls, 1);
        expect(failureRecoveries, isEmpty);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        expect(controller.state.reconnectAttempt, 1);
        expect(observer.phases, [
          LiveClassroomReconnectPhase.reconnecting,
          LiveClassroomReconnectPhase.restoring,
          LiveClassroomReconnectPhase.restored,
        ]);
      },
    );

    test(
      'provider-level reconnect state is observed without republishing restore',
      () async {
        final controller = subject();

        await controller.observeTransportState(
          previous: _transportState(LiveClassroomTransportPhase.connected),
          next: _transportState(LiveClassroomTransportPhase.reconnecting),
        );
        await controller.observeTransportState(
          previous: _transportState(LiveClassroomTransportPhase.reconnecting),
          next: _transportState(LiveClassroomTransportPhase.connected),
        );

        expect(restoreCalls, 0);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        expect(controller.state.reconnectAttempt, 0);
      },
    );

    group('a provider-level reconnect', () {
      Future<void> goesDown(LiveClassroomReconnectSessionController c, int n) =>
          c.observeTransportState(
            previous: _transportState(
              LiveClassroomTransportPhase.connected,
              reconnectAttempt: n,
            ),
            next: _transportState(
              LiveClassroomTransportPhase.reconnecting,
              reconnectAttempt: n,
            ),
          );
      Future<void> comesBack(
        LiveClassroomReconnectSessionController c,
        int n,
      ) => c.observeTransportState(
        previous: _transportState(
          LiveClassroomTransportPhase.reconnecting,
          reconnectAttempt: n,
        ),
        next: _transportState(
          LiveClassroomTransportPhase.connected,
          reconnectAttempt: n,
        ),
      );

      test('is restored when the media has been settled', () async {
        final settling = Completer<void>();
        var settleCalls = 0;
        final controller = subject(
          settleSession: () {
            settleCalls += 1;
            return settling.future;
          },
        );

        await goesDown(controller, 0);
        final back = comesBack(controller, 0);
        await Future<void>.delayed(Duration.zero);
        expect(settleCalls, 1);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restoring);

        settling.complete();
        await back;
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        expect(restoreCalls, 0);
        expect(failureRecoveries, isEmpty);
      });

      test('is back even if settling the media fails', () async {
        final controller = subject(
          settleSession: () async => throw StateError('settle failed'),
        );

        await goesDown(controller, 0);
        await comesBack(controller, 0);

        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        expect(failureRecoveries, isEmpty);
      });

      test('is not called restored if it went down again meanwhile', () async {
        final settling = Completer<void>();
        final controller = subject(settleSession: () => settling.future);

        await goesDown(controller, 0);
        final back = comesBack(controller, 0);
        await Future<void>.delayed(Duration.zero);
        await goesDown(controller, 0);
        settling.complete();
        await back;

        expect(
          controller.state.phase,
          LiveClassroomReconnectPhase.reconnecting,
        );
        await comesBack(controller, 0);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
      });

      for (final (name, attempt) in [
        ('a second one of its own', 0),
        ('a restore by the app', 1),
      ]) {
        test('is not called restored while $name is under way', () async {
          final settles = [Completer<void>(), Completer<void>()];
          final restoring = Completer<void>();
          var settleCalls = 0;
          final controller = subject(
            restoring: restoring.future,
            settleSession: () => settles[settleCalls++].future,
          );

          await goesDown(controller, 0);
          final first = comesBack(controller, 0);
          await Future<void>.delayed(Duration.zero);
          await goesDown(controller, attempt);
          final second = comesBack(controller, attempt);
          await Future<void>.delayed(Duration.zero);

          settles.first.complete();
          await first;
          expect(controller.state.phase, LiveClassroomReconnectPhase.restoring);

          (attempt == 0 ? settles.last : restoring).complete();
          await second;
          expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
          expect(controller.state.reconnectAttempt, attempt);
        });
      }

      test('under a restore is settled when the restore is done', () async {
        final restoring = Completer<void>();
        final order = <String>[];
        final controller = subject(
          restoring: restoring.future.then((_) => order.add('restored')),
          settleSession: () async => order.add('settled'),
        );

        final restore = comesBack(controller, 1);
        await Future<void>.delayed(Duration.zero);
        await goesDown(controller, 1);
        await comesBack(controller, 1);
        expect(order, isEmpty);

        restoring.complete();
        await restore;
        expect(restoreCalls, 1);
        expect(order, ['restored', 'settled']);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);

        await goesDown(controller, 1);
        await comesBack(controller, 1);
        expect(restoreCalls, 1);
        expect(order, ['restored', 'settled', 'settled']);
      });
    });

    group('while a restore is under way', () {
      late Completer<void> restoring;
      late List<String> order;
      late LiveClassroomReconnectSessionController controller;
      late Future<void> restore;

      Future<void> observe(
        (LiveClassroomTransportPhase, int) previous,
        (LiveClassroomTransportPhase, int) next,
      ) => controller.observeTransportState(
        previous: _transportState(previous.$1, reconnectAttempt: previous.$2),
        next: _transportState(next.$1, reconnectAttempt: next.$2),
      );
      const up = LiveClassroomTransportPhase.connected;
      const down = LiveClassroomTransportPhase.reconnecting;

      setUp(() async {
        restoring = Completer<void>();
        order = <String>[];
        controller = subject(
          restoring: restoring.future,
          settleSession: () async => order.add('settled'),
        );
        restore = observe((down, 1), (up, 1));
        await Future<void>.delayed(Duration.zero);
        expect(restoreCalls, 1);
      });

      test('a renewed authority is not a connection that came back', () async {
        await observe((up, 1), (up, 1));
        restoring.complete();
        await restore;

        expect(order, isEmpty);
        expect(restoreCalls, 1);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
      });

      test('a connection the app made anew is restored as well', () async {
        await observe((up, 1), (down, 2));
        await observe((down, 2), (up, 2));
        restoring.complete();
        await restore;

        expect(restoreCalls, 2);
        expect(order, isEmpty);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
        expect(controller.state.reconnectAttempt, 2);
      });

      test('joining anew is not the connection coming back', () async {
        await observe((up, 1), (LiveClassroomTransportPhase.disconnected, 0));
        await observe((LiveClassroomTransportPhase.connecting, 0), (up, 0));
        restoring.complete();
        await restore;

        expect(restoreCalls, 1);
        expect(order, isEmpty);
      });

      test('a connection that is over is not called restored', () async {
        await observe((up, 1), (LiveClassroomTransportPhase.disconnected, 0));
        restoring.complete();
        await restore;

        expect(controller.state.phase, LiveClassroomReconnectPhase.monitoring);
      });
    });

    test('a restore that died with its connection is done again', () async {
      final restoring = Completer<void>();
      final controller = subject(
        restoring: restoring.future,
        firstRestoreError: StateError('the connection was gone'),
      );
      Future<void> to(LiveClassroomTransportPhase phase, int attempt) =>
          controller.observeTransportState(
            previous: _transportState(
              phase == LiveClassroomTransportPhase.connected
                  ? LiveClassroomTransportPhase.reconnecting
                  : LiveClassroomTransportPhase.connected,
              reconnectAttempt: attempt,
            ),
            next: _transportState(phase, reconnectAttempt: attempt),
          );

      final restore = to(LiveClassroomTransportPhase.connected, 1);
      await Future<void>.delayed(Duration.zero);
      await to(LiveClassroomTransportPhase.reconnecting, 2);
      await to(LiveClassroomTransportPhase.connected, 2);
      restoring.complete();
      await restore;

      expect(restoreCalls, 2);
      expect(failureRecoveries, isEmpty);
      expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
    });

    for (final role in LiveClassroomReconnectRole.values) {
      test('a ${role.name} who has joined anew is restored again', () async {
        final controller = subject(
          role: role,
          settleSession: role == LiveClassroomReconnectRole.teacher
              ? () async {}
              : null,
        );
        Future<void> to(LiveClassroomTransportPhase phase, int attempt) =>
            controller.observeTransportState(
              previous:
                  controller.state.phase ==
                      LiveClassroomReconnectPhase.reconnecting
                  ? _transportState(
                      LiveClassroomTransportPhase.reconnecting,
                      reconnectAttempt: attempt,
                    )
                  : _transportState(LiveClassroomTransportPhase.connecting),
              next: _transportState(phase, reconnectAttempt: attempt),
            );

        await to(LiveClassroomTransportPhase.connected, 0);
        await to(LiveClassroomTransportPhase.reconnecting, 1);
        await to(LiveClassroomTransportPhase.connected, 1);
        expect(restoreCalls, 1);

        await to(LiveClassroomTransportPhase.disconnected, 0);
        await to(LiveClassroomTransportPhase.connected, 0);
        await to(LiveClassroomTransportPhase.reconnecting, 1);
        await to(LiveClassroomTransportPhase.connected, 1);

        expect(restoreCalls, 2);
        expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
      });
    }

    for (final (what, left) in [
      ('gave up', LiveClassroomTransportPhase.failed),
      ('was still trying', LiveClassroomTransportPhase.disconnected),
      ('was moved to another window', LiveClassroomTransportPhase.displaced),
    ]) {
      test('a new join says nothing of a connection that $what', () async {
        final controller = subject();
        await controller.observeTransportState(
          previous: _transportState(LiveClassroomTransportPhase.connected),
          next: _transportState(
            LiveClassroomTransportPhase.reconnecting,
            reconnectAttempt: 1,
          ),
        );
        await controller.observeTransportState(
          previous: _transportState(
            LiveClassroomTransportPhase.reconnecting,
            reconnectAttempt: 1,
          ),
          next: _transportState(left, reconnectAttempt: 1),
        );
        expect(
          controller.state.phase,
          isNot(LiveClassroomReconnectPhase.monitoring),
        );

        await controller.observeTransportState(
          previous: _transportState(LiveClassroomTransportPhase.connecting),
          next: _transportState(LiveClassroomTransportPhase.connected),
        );

        expect(controller.state.phase, LiveClassroomReconnectPhase.monitoring);
        expect(controller.state.failureReasonCode, isNull);
        expect(restoreCalls, 0);
      });
    }

    test('a new join after an outage the provider never ended', () async {
      var settleCalls = 0;
      final controller = subject(settleSession: () async => settleCalls += 1);
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.connected),
        next: _transportState(LiveClassroomTransportPhase.reconnecting),
      );
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.reconnecting),
        next: _transportState(LiveClassroomTransportPhase.authorityExpired),
      );
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.connecting),
        next: _transportState(LiveClassroomTransportPhase.connected),
      );

      expect(controller.state.phase, LiveClassroomReconnectPhase.monitoring);
      expect(settleCalls, 0);
    });

    test('a renewed authority leaves what is said alone', () async {
      final controller = subject();
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.reconnecting),
        next: _transportState(LiveClassroomTransportPhase.connected),
      );
      expect(controller.state.phase, LiveClassroomReconnectPhase.restored);

      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.connected),
        next: _transportState(LiveClassroomTransportPhase.connected),
      );

      expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
    });

    test('also if the first restore ends after the new join', () async {
      final restoring = Completer<void>();
      final controller = subject(
        restoring: restoring.future,
        settleSession: () async {},
      );
      Future<void> observe(
        (LiveClassroomTransportPhase, int) previous,
        (LiveClassroomTransportPhase, int) next,
      ) => controller.observeTransportState(
        previous: _transportState(previous.$1, reconnectAttempt: previous.$2),
        next: _transportState(next.$1, reconnectAttempt: next.$2),
      );
      const up = LiveClassroomTransportPhase.connected;
      const down = LiveClassroomTransportPhase.reconnecting;

      final first = observe((down, 1), (up, 1));
      await Future<void>.delayed(Duration.zero);
      await observe((up, 1), (LiveClassroomTransportPhase.disconnected, 0));
      await observe((LiveClassroomTransportPhase.connecting, 0), (up, 0));
      restoring.complete();
      await first;
      await observe((up, 0), (down, 1));
      await observe((down, 1), (up, 1));

      expect(restoreCalls, 2);
    });

    test('a connection that ends under a settle is not called back', () async {
      final settling = Completer<void>();
      final controller = subject(settleSession: () => settling.future);
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.connected),
        next: _transportState(LiveClassroomTransportPhase.reconnecting),
      );
      final back = controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.reconnecting),
        next: _transportState(LiveClassroomTransportPhase.connected),
      );
      await Future<void>.delayed(Duration.zero);
      await controller.observeTransportState(
        previous: _transportState(LiveClassroomTransportPhase.connected),
        next: _transportState(LiveClassroomTransportPhase.authorityExpired),
      );
      settling.complete();
      await back;

      expect(controller.state.phase, LiveClassroomReconnectPhase.monitoring);
    });

    test('a restore does not claim a connection that is down again', () async {
      final restoring = Completer<void>();
      var settleCalls = 0;
      final controller = subject(
        restoring: restoring.future,
        settleSession: () async => settleCalls += 1,
      );
      LiveClassroomTransportState at(LiveClassroomTransportPhase phase) =>
          _transportState(phase, reconnectAttempt: 1);

      final restore = controller.observeTransportState(
        previous: at(LiveClassroomTransportPhase.reconnecting),
        next: at(LiveClassroomTransportPhase.connected),
      );
      await Future<void>.delayed(Duration.zero);
      await controller.observeTransportState(
        previous: at(LiveClassroomTransportPhase.connected),
        next: at(LiveClassroomTransportPhase.reconnecting),
      );
      restoring.complete();
      await restore;
      expect(controller.state.phase, LiveClassroomReconnectPhase.reconnecting);
      expect(settleCalls, 0);

      await controller.observeTransportState(
        previous: at(LiveClassroomTransportPhase.reconnecting),
        next: at(LiveClassroomTransportPhase.connected),
      );
      expect(controller.state.phase, LiveClassroomReconnectPhase.restored);
      expect(settleCalls, 1);
      expect(restoreCalls, 1);
    });

    test('failed transport reconnect delegates to failure recovery', () async {
      final controller = subject(role: LiveClassroomReconnectRole.learner);

      await controller.observeTransportState(
        previous: _transportState(
          LiveClassroomTransportPhase.reconnecting,
          reconnectAttempt: 2,
        ),
        next: _transportState(
          LiveClassroomTransportPhase.failed,
          reconnectAttempt: 2,
          failureReasonCode: 'live_classroom_transport.reconnect_exhausted',
        ),
      );

      expect(restoreCalls, 0);
      expect(failureRecoveries, [
        'live_classroom_transport.reconnect_exhausted',
      ]);
      expect(controller.state.phase, LiveClassroomReconnectPhase.failed);
      expect(
        controller.state.failureReasonCode,
        'live_classroom_transport.reconnect_exhausted',
      );
    });

    test('restore failure delegates to failure recovery', () async {
      final controller = subject(restoreError: StateError('restore failed'));

      await controller.observeTransportState(
        previous: _transportState(
          LiveClassroomTransportPhase.reconnecting,
          reconnectAttempt: 1,
        ),
        next: _transportState(
          LiveClassroomTransportPhase.connected,
          reconnectAttempt: 1,
        ),
      );

      expect(restoreCalls, 1);
      expect(failureRecoveries, ['live_classroom_reconnect.restore_failed']);
      expect(controller.state.phase, LiveClassroomReconnectPhase.failed);
    });
  });
}

LiveClassroomTransportState _transportState(
  LiveClassroomTransportPhase phase, {
  int reconnectAttempt = 0,
  String? failureReasonCode,
}) {
  return LiveClassroomTransportState(
    classroomId: 'classroom-1',
    phase: phase,
    reconnectAttempt: reconnectAttempt,
    failureReasonCode: failureReasonCode,
  );
}
