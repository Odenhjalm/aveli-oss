import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_observability_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_repository.dart';

final teacherOperationsRepositoryProvider =
    Provider<TeacherOperationsRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final client = ref.watch(apiClientProvider);
      return TeacherOperationsRepository(client: client);
    });

final teacherOperationsProvider =
    AutoDisposeFutureProvider<TeacherOperationsProjection>(
      (ref) async {
        final keepAlive = ref.keepAlive();
        final observability = ref.watch(
          teacherOperationsObservabilityContextProvider,
        );
        try {
          emitTeacherOperationsStartupEvent(
            context: observability,
            eventName: 'teacher_operations.provider_resolution_start',
            boundaryId: 'teacher_operations_provider_resolution',
            stage: 'provider_resolution',
            owner: 'teacher_operations_provider',
            result: 'start',
            outcome: 'start',
            data: const <String, Object?>{
              'provider_id': 'teacher_operations_provider',
              'dependency_owner': 'teacher_operations',
            },
          );
          try {
            ref.watch(authSessionScopeProvider).requireAuthenticated();
          } catch (error) {
            emitTeacherOperationsStartupEvent(
              context: observability,
              eventName: 'teacher_operations.provider_resolution_complete',
              boundaryId: 'teacher_operations_provider_resolution',
              stage: 'provider_resolution',
              owner: 'teacher_operations_provider',
              result: 'failed',
              outcome: 'failed',
              severity: ObservabilitySeverity.error,
              level: 900,
              data: <String, Object?>{
                'provider_id': 'teacher_operations_provider',
                'dependency_owner': 'auth_session_scope',
                'dependency_state': 'failed',
                'failure_class': AveliObservability.failureClass(error),
              },
            );
            rethrow;
          }
          late final TeacherOperationsRepository repository;
          try {
            repository = ref.watch(teacherOperationsRepositoryProvider);
          } catch (error) {
            emitTeacherOperationsStartupEvent(
              context: observability,
              eventName: 'teacher_operations.provider_resolution_complete',
              boundaryId: 'teacher_operations_provider_resolution',
              stage: 'provider_resolution',
              owner: 'teacher_operations_provider',
              result: 'failed',
              outcome: 'failed',
              severity: ObservabilitySeverity.error,
              level: 900,
              data: <String, Object?>{
                'provider_id': 'teacher_operations_provider',
                'dependency_owner': 'teacher_operations_repository_provider',
                'dependency_state': 'failed',
                'failure_class': AveliObservability.failureClass(error),
              },
            );
            rethrow;
          }
          final projection = await repository.fetchTeacherOperations(
            observability: observability,
          );
          emitTeacherOperationsStartupEvent(
            context: observability,
            eventName: 'teacher_operations.provider_resolution_complete',
            boundaryId: 'teacher_operations_provider_resolution',
            stage: 'provider_resolution',
            owner: 'teacher_operations_provider',
            result: 'ready',
            outcome: 'complete',
            data: const <String, Object?>{
              'provider_id': 'teacher_operations_provider',
              'dependency_owner': 'teacher_operations_repository',
              'dependency_state': 'ready',
            },
          );
          return projection;
        } catch (error, stackTrace) {
          emitTeacherOperationsStartupEvent(
            context: observability,
            eventName: 'teacher_operations.provider_resolution_complete',
            boundaryId: 'teacher_operations_provider_resolution',
            stage: 'provider_resolution',
            owner: 'teacher_operations_provider',
            result: 'failed',
            outcome: 'failed',
            severity: ObservabilitySeverity.error,
            level: 900,
            data: <String, Object?>{
              'provider_id': 'teacher_operations_provider',
              'dependency_owner': 'teacher_operations_repository',
              'dependency_state': 'failed',
              'failure_class': AveliObservability.failureClass(error),
            },
          );
          throw AppFailure.from(error, stackTrace);
        } finally {
          keepAlive.close();
        }
      },
      dependencies: [
        authSessionScopeProvider,
        teacherOperationsObservabilityContextProvider,
        teacherOperationsRepositoryProvider,
      ],
    );

class TeacherLearnerDetailKey {
  const TeacherLearnerDetailKey({
    required this.learnerId,
    required this.courseId,
  });

  final String learnerId;
  final String courseId;

  TeacherLearnerDetailKey get normalized => TeacherLearnerDetailKey(
    learnerId: learnerId.trim(),
    courseId: courseId.trim(),
  );

  @override
  bool operator ==(Object other) {
    return other is TeacherLearnerDetailKey &&
        other.learnerId.trim() == learnerId.trim() &&
        other.courseId.trim() == courseId.trim();
  }

  @override
  int get hashCode => Object.hash(learnerId.trim(), courseId.trim());
}

final teacherLearnerDetailProvider =
    AutoDisposeFutureProvider.family<
      TeacherLearnerDetailProjection,
      TeacherLearnerDetailKey
    >((ref, key) async {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repository = ref.watch(teacherOperationsRepositoryProvider);
      final normalized = key.normalized;
      try {
        return await repository.fetchTeacherLearnerDetail(
          learnerId: normalized.learnerId,
          courseId: normalized.courseId,
        );
      } catch (error, stackTrace) {
        throw AppFailure.from(error, stackTrace);
      }
    });
