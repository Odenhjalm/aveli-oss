import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_observability_providers.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_repository.dart';

import '../helpers/teacher_operations_fixtures.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  test('teacherOperationsProvider returns projection', () async {
    final projection = TeacherOperationsProjection.fromJson(
      sampleTeacherOperationsPayload(),
    );
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(_authScope),
        teacherOperationsRepositoryProvider.overrideWithValue(
          _FakeTeacherOperationsRepository(projection),
        ),
      ],
    );
    addTearDown(container.dispose);

    final value = await container.read(teacherOperationsProvider.future);

    expect(value.sourceAuthority, 'teacher_operations_projection');
    expect(value.learners.single.learner.displayName, 'Alex');
  });

  test(
    'teacherOperationsProvider emits data after delayed repository success',
    () async {
      final projection = TeacherOperationsProjection.fromJson(
        sampleTeacherOperationsPayload(),
      );
      final pending = Completer<TeacherOperationsProjection>();
      final states = <AsyncValue<TeacherOperationsProjection>>[];
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(_authScope),
          teacherOperationsRepositoryProvider.overrideWithValue(
            _FakeTeacherOperationsRepository(
              projection,
              operationsFuture: pending.future,
            ),
          ),
        ],
      );
      addTearDown(container.dispose);
      final subscription = container
          .listen<AsyncValue<TeacherOperationsProjection>>(
            teacherOperationsProvider,
            (previous, next) => states.add(next),
            fireImmediately: true,
          );
      addTearDown(subscription.close);

      expect(states, hasLength(1));
      expect(states.single.isLoading, isTrue);

      pending.complete(projection);
      final value = await container.read(teacherOperationsProvider.future);

      expect(value.sourceAuthority, 'teacher_operations_projection');
      expect(states.any((state) => state.hasValue), isTrue);
      expect(states.last.valueOrNull, same(projection));
    },
  );

  test(
    'teacherOperationsProvider emits error after repository failure',
    () async {
      final projection = TeacherOperationsProjection.fromJson(
        sampleTeacherOperationsPayload(),
      );
      final states = <AsyncValue<TeacherOperationsProjection>>[];
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(_authScope),
          teacherOperationsRepositoryProvider.overrideWithValue(
            _FakeTeacherOperationsRepository(
              projection,
              operationsError: StateError('operations failed'),
            ),
          ),
        ],
      );
      addTearDown(container.dispose);
      final subscription = container
          .listen<AsyncValue<TeacherOperationsProjection>>(
            teacherOperationsProvider,
            (previous, next) => states.add(next),
            fireImmediately: true,
          );
      addTearDown(subscription.close);

      await expectLater(
        container.read(teacherOperationsProvider.future),
        throwsA(isA<AppFailure>()),
      );

      expect(states.first.isLoading, isTrue);
      expect(states.any((state) => state.hasError), isTrue);
      expect(states.last.error, isA<AppFailure>());
    },
  );

  test('teacherOperationsProvider emits Slice A provider boundary', () async {
    TeacherOperationsObservabilityContext? forwardedContext;
    final projection = TeacherOperationsProjection.fromJson(
      sampleTeacherOperationsPayload(),
    );
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(_authScope),
        teacherOperationsObservabilityContextProvider.overrideWithValue(
          _observabilityContext,
        ),
        teacherOperationsRepositoryProvider.overrideWithValue(
          _FakeTeacherOperationsRepository(
            projection,
            onFetchOperations: (context) => forwardedContext = context,
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    final value = await container.read(teacherOperationsProvider.future);

    expect(value.sourceAuthority, 'teacher_operations_projection');
    expect(forwardedContext, same(_observabilityContext));
    final events =
        AveliObservability.eventsSnapshot(category: ObservabilityCategory.api)
            .where(
              (event) => event['event_name'].toString().startsWith(
                'teacher_operations.provider_resolution_',
              ),
            )
            .toList(growable: false);
    expect(events, hasLength(2));
    expect(
      events.first['event_name'],
      'teacher_operations.provider_resolution_start',
    );
    expect(
      events.last['event_name'],
      'teacher_operations.provider_resolution_complete',
    );
    final completeData = Map<String, Object?>.from(events.last['data']! as Map);
    expect(completeData['feature_id'], 'teacher_communication_central');
    expect(completeData['feature_attempt_id'], 'feature_attempt_test');
    expect(completeData['provider_id'], 'teacher_operations_provider');
    expect(completeData['dependency_state'], 'ready');
  });

  test(
    'teacherLearnerDetailProvider returns keyed detail projection',
    () async {
      final detail = TeacherLearnerDetailProjection.fromJson(
        sampleTeacherLearnerDetailPayload(),
      );
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(_authScope),
          teacherOperationsRepositoryProvider.overrideWithValue(
            _FakeTeacherOperationsRepository(
              TeacherOperationsProjection.fromJson(
                sampleTeacherOperationsPayload(),
              ),
              details: {'learner-a:course-a': detail},
            ),
          ),
        ],
      );
      addTearDown(container.dispose);

      final value = await container.read(
        teacherLearnerDetailProvider(
          const TeacherLearnerDetailKey(
            learnerId: ' learner-a ',
            courseId: ' course-a ',
          ),
        ).future,
      );

      expect(value.learner.displayName, 'Alex');
      expect(value.lessonTimeline, hasLength(3));
    },
  );

  test('teacherLearnerDetailProvider separates learner/course pairs', () async {
    final firstPayload = sampleTeacherLearnerDetailPayload();
    final secondPayload = sampleTeacherLearnerDetailPayload();
    secondPayload['learner'] = <String, Object?>{
      'user_id': '99999999-9999-4999-8999-999999999999',
      'display_name': 'Blair',
    };
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(_authScope),
        teacherOperationsRepositoryProvider.overrideWithValue(
          _FakeTeacherOperationsRepository(
            TeacherOperationsProjection.fromJson(
              sampleTeacherOperationsPayload(),
            ),
            details: {
              'learner-a:course-a': TeacherLearnerDetailProjection.fromJson(
                firstPayload,
              ),
              'learner-b:course-a': TeacherLearnerDetailProjection.fromJson(
                secondPayload,
              ),
            },
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    final first = await container.read(
      teacherLearnerDetailProvider(
        const TeacherLearnerDetailKey(
          learnerId: 'learner-a',
          courseId: 'course-a',
        ),
      ).future,
    );
    final second = await container.read(
      teacherLearnerDetailProvider(
        const TeacherLearnerDetailKey(
          learnerId: 'learner-b',
          courseId: 'course-a',
        ),
      ).future,
    );

    expect(first.learner.displayName, 'Alex');
    expect(second.learner.displayName, 'Blair');
  });

  test('teacherLearnerDetailProvider surfaces repository errors', () async {
    final container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(_authScope),
        teacherOperationsRepositoryProvider.overrideWithValue(
          _FakeTeacherOperationsRepository(
            TeacherOperationsProjection.fromJson(
              sampleTeacherOperationsPayload(),
            ),
            detailError: StateError('detail failed'),
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    expect(
      container.read(
        teacherLearnerDetailProvider(
          const TeacherLearnerDetailKey(
            learnerId: 'learner-a',
            courseId: 'course-a',
          ),
        ).future,
      ),
      throwsA(isA<Object>()),
    );
  });
}

class _FakeTeacherOperationsRepository implements TeacherOperationsRepository {
  const _FakeTeacherOperationsRepository(
    this.projection, {
    this.details = const <String, TeacherLearnerDetailProjection>{},
    this.detailError,
    this.operationsFuture,
    this.operationsError,
    this.onFetchOperations,
  });

  final TeacherOperationsProjection projection;
  final Map<String, TeacherLearnerDetailProjection> details;
  final Object? detailError;
  final Future<TeacherOperationsProjection>? operationsFuture;
  final Object? operationsError;
  final void Function(TeacherOperationsObservabilityContext? context)?
  onFetchOperations;

  @override
  Future<TeacherOperationsProjection> fetchTeacherOperations({
    TeacherOperationsObservabilityContext? observability,
  }) async {
    onFetchOperations?.call(observability);
    final error = operationsError;
    if (error != null) throw error;
    final future = operationsFuture;
    if (future != null) return future;
    return projection;
  }

  @override
  Future<TeacherLearnerDetailProjection> fetchTeacherLearnerDetail({
    required String learnerId,
    required String courseId,
  }) async {
    final error = detailError;
    if (error != null) throw error;
    return details['$learnerId:$courseId'] ??
        TeacherLearnerDetailProjection.fromJson(
          sampleTeacherLearnerDetailPayload(),
        );
  }
}

const _observabilityContext = TeacherOperationsObservabilityContext(
  featureId: 'teacher_communication_central',
  featureAttemptId: 'feature_attempt_test',
  routeId: 'teacher-communication',
  routeClass: 'teacher_authenticated_workspace',
);

const _authScope = AuthSessionScope.authenticated(
  userId: 'teacher-test',
  generation: 1,
);
