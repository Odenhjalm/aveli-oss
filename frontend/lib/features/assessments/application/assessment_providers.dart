import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';

final assessmentsRepositoryProvider = Provider<AssessmentsRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return AssessmentsRepository(client: client);
});

final assessmentContextProvider =
    AutoDisposeFutureProvider.family<AssessmentContext, String>((
      ref,
      assessmentId,
    ) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      await ref.watch(assessmentPresentationTextsProvider.future);
      return ref
          .watch(assessmentsRepositoryProvider)
          .fetchContext(assessmentId);
    });

final courseAssessmentsProvider =
    AutoDisposeFutureProvider.family<CourseAssessmentsPayload, String>((
      ref,
      courseId,
    ) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final repo = ref.watch(assessmentsRepositoryProvider);
      return repo.fetchCourseAssessments(courseId);
    });

final diplomaGateProvider =
    AutoDisposeFutureProvider.family<DiplomaGatePayload, String>((
      ref,
      courseFamilyId,
    ) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      await ref.watch(assessmentPresentationTextsProvider.future);
      final repo = ref.watch(assessmentsRepositoryProvider);
      return repo.fetchDiplomaGate(courseFamilyId);
    });

void refreshLearnerAssessmentGates(WidgetRef ref) {
  ref.invalidate(courseAssessmentsProvider);
  ref.invalidate(diplomaGateProvider);
}

final assessmentAttemptResultProvider =
    AutoDisposeFutureProvider.family<AssessmentResult, String>((
      ref,
      attemptId,
    ) async {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      await ref.watch(assessmentPresentationTextsProvider.future);
      final repo = ref.watch(assessmentsRepositoryProvider);
      return repo.fetchAttemptResult(attemptId);
    });
