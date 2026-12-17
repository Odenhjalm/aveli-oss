import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_runtime_hosts.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';

void main() {
  test('runtime activation drives the live classroom feature gates', () {
    final container = ProviderContainer(
      overrides: [
        liveClassroomRuntimeActivationProvider.overrideWithValue(true),
      ],
    );
    addTearDown(container.dispose);

    expect(container.read(liveClassroomTransportFeatureFlagProvider), isTrue);
    expect(
      container.read(liveClassroomTeacherPublishFeatureFlagProvider),
      isTrue,
    );
    expect(
      container.read(liveClassroomLearnerSubscribeFeatureFlagProvider),
      isTrue,
    );
    expect(
      container.read(videoProcessingRuntimeEffectsFeatureFlagProvider),
      isFalse,
    );
  });

  test('video effects gate defaults to disabled', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    expect(
      container.read(videoProcessingRuntimeEffectsFeatureFlagProvider),
      isFalse,
    );
  });

  testWidgets('runtime hosts are passive without explicit Join ownership', (
    tester,
  ) async {
    final teacherReconnect = _reconnectController(
      role: LiveClassroomReconnectRole.teacher,
    );
    final learnerReconnect = _reconnectController(
      role: LiveClassroomReconnectRole.learner,
    );

    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomRuntimeActivationProvider.overrideWithValue(true),
          liveClassroomTeacherReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => teacherReconnect),
          liveClassroomLearnerReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => learnerReconnect),
        ],
        child: const Column(
          children: [
            TeacherLiveClassroomRuntimeHost(
              classroomId: 'classroom-1',
              child: SizedBox.shrink(),
            ),
            LearnerLiveClassroomRuntimeHost(
              classroomId: 'classroom-1',
              child: SizedBox.shrink(),
            ),
          ],
        ),
      ),
    );
    await tester.pump();

    expect(find.byType(TeacherLiveClassroomRuntimeHost), findsOneWidget);
    expect(find.byType(LearnerLiveClassroomRuntimeHost), findsOneWidget);
  });

  testWidgets('runtime hosts remain passive while activation is disabled', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        child: const Column(
          children: [
            TeacherLiveClassroomRuntimeHost(
              classroomId: 'classroom-1',
              child: SizedBox.shrink(),
            ),
            LearnerLiveClassroomRuntimeHost(
              classroomId: 'classroom-1',
              child: SizedBox.shrink(),
            ),
          ],
        ),
      ),
    );
    await tester.pump();

    expect(find.byType(TeacherLiveClassroomRuntimeHost), findsOneWidget);
    expect(find.byType(LearnerLiveClassroomRuntimeHost), findsOneWidget);
  });

  testWidgets('teacher reconnect rechecks canonical classroom delivery', (
    tester,
  ) async {
    var deliveryChecks = 0;
    const projection = ClassroomLiveStateProjection(
      state: 'live',
      visibility: 'visible',
      reasonCode: 'live_active',
      gatheringId: 'gathering-1',
      startsAt: null,
      endsAt: null,
      allowedActions: <String>['end_live'],
    );
    final delivery =
        ClassroomStateDeliveryController(
            classroomId: 'classroom-1',
            fetchLiveState: () async {
              deliveryChecks += 1;
              return projection;
            },
            reconcileEntryView: () async => projection.deliverySignature,
            policy: ClassroomStateDeliveryPolicy(
              pollInterval: const Duration(days: 1),
              retryBaseDelay: const Duration(days: 1),
              maxRetryDelay: const Duration(days: 1),
              freshnessTimeout: const Duration(days: 1),
            ),
            observer: const _NoopClassroomStateDeliveryObserver(),
          )
          ..setAuthenticated(true)
          ..setNetworkEligible(true)
          ..setRouteActive(true)
          ..setPageVisible(true)
          ..setForeground(true)
          ..acceptCanonicalSignature(projection.deliverySignature);
    final reconnect = _reconnectController(
      role: LiveClassroomReconnectRole.teacher,
    );

    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomRuntimeActivationProvider.overrideWithValue(true),
          liveClassroomTeacherReconnectSessionControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => reconnect),
          classroomStateDeliveryControllerProvider.overrideWith(
            (ref, classroomId) => delivery,
          ),
        ],
        child: const TeacherLiveClassroomRuntimeHost(
          classroomId: 'classroom-1',
          child: SizedBox.shrink(),
        ),
      ),
    );
    await tester.pump();
    final beforeReconnect = deliveryChecks;

    const reconnecting = LiveClassroomTransportState(
      classroomId: 'classroom-1',
      phase: LiveClassroomTransportPhase.reconnecting,
      reconnectAttempt: 0,
    );
    const connected = LiveClassroomTransportState(
      classroomId: 'classroom-1',
      phase: LiveClassroomTransportPhase.connected,
      reconnectAttempt: 0,
    );
    await reconnect.observeTransportState(previous: null, next: reconnecting);
    await reconnect.observeTransportState(
      previous: reconnecting,
      next: connected,
    );
    await tester.pump();

    expect(deliveryChecks, greaterThan(beforeReconnect));
  });
}

Widget _host({required Widget child, List<Override> overrides = const []}) {
  return ProviderScope(
    overrides: overrides,
    child: Directionality(textDirection: TextDirection.ltr, child: child),
  );
}

LiveClassroomReconnectSessionController _reconnectController({
  required LiveClassroomReconnectRole role,
}) {
  return LiveClassroomReconnectSessionController(
    role: role,
    restoreSession: () async {},
    failureRecovery: (_) async {},
    observer: _NoopReconnectObserver(),
  );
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

final class _NoopClassroomStateDeliveryObserver
    implements ClassroomStateDeliveryObserver {
  const _NoopClassroomStateDeliveryObserver();

  @override
  void record({
    required String classroomId,
    required ClassroomStateDeliveryPhase phase,
    required int requestCount,
    required int failureCount,
    String? reasonCode,
    Object? error,
  }) {}
}
