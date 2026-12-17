import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/auth/auth_controller.dart'
    show authSessionScopeProvider;
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/observability/teacher_course_family_operational_index_observability.dart';

final teacherCourseFamilyOperationalIndexRepositoryProvider =
    Provider<TeacherCourseFamilyOperationalIndexRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      return TeacherCourseFamilyOperationalIndexRepository(
        client: ref.watch(apiClientProvider),
      );
    });

final teacherCourseFamilyOperationalIndexProvider =
    FutureProvider.autoDispose<TeacherCourseFamilyOperationalIndexPayload>((
      ref,
    ) async {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final observability = ref.watch(
        teacherCourseFamilyOperationalIndexObservabilityContextProvider,
      );
      observability.beginRequest();
      observability.emitBoundary(
        eventName: 'tcrm.provider_resolution_started',
        boundaryId: 'provider_resolution',
        stage: 'provider_resolution',
        owner: 'teacher_course_family_operational_index_provider',
        result: 'waiting',
        outcome: 'start',
      );
      final repository = ref.watch(
        teacherCourseFamilyOperationalIndexRepositoryProvider,
      );
      try {
        final payload = await repository.fetch(observability: observability);
        observability.emitBoundary(
          eventName: 'tcrm.provider_resolution_completed',
          boundaryId: 'provider_resolution',
          stage: 'provider_resolution',
          owner: 'teacher_course_family_operational_index_provider',
          result: 'data_available',
          outcome: 'complete',
          data: <String, Object?>{'received_item_count': payload.items.length},
        );
        return payload;
      } catch (error) {
        observability.recordFailure('provider_resolution');
        observability.emitBoundary(
          eventName: 'tcrm.provider_resolution_failed',
          boundaryId: 'provider_resolution',
          stage: 'provider_resolution',
          owner: 'teacher_course_family_operational_index_provider',
          result: 'failed',
          outcome: 'failed',
          severity: ObservabilitySeverity.error,
          data: <String, Object?>{
            'failure_class': error is FormatException
                ? 'invalid_projection_contract'
                : 'source_failure',
            'earliest_failure_boundary': observability.earliestFailureBoundary,
          },
        );
        rethrow;
      }
    });
