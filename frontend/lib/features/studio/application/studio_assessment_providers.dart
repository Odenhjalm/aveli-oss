import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';

final studioAssessmentsRepositoryProvider =
    Provider<StudioAssessmentsRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final client = ref.watch(apiClientProvider);
      return StudioAssessmentsRepository(client: client);
    });

final studioCourseAssessmentsProvider =
    AutoDisposeFutureProvider.family<StudioCourseAssessmentsPayload, String>((
      ref,
      courseId,
    ) async {
      final repo = ref.watch(studioAssessmentsRepositoryProvider);
      return repo.fetchCourseAssessments(courseId);
    });

final studioDraftBankProvider =
    AutoDisposeFutureProvider.family<StudioDraftBankPayload, String>((
      ref,
      assessmentId,
    ) async {
      final repo = ref.watch(studioAssessmentsRepositoryProvider);
      return repo.fetchDraftQuestions(assessmentId);
    });

final studioCourseDraftBankProvider =
    AutoDisposeFutureProvider.family<
      StudioDraftBankPayload,
      ({String assessmentId, String courseId})
    >((ref, key) async {
      final repo = ref.watch(studioAssessmentsRepositoryProvider);
      return repo.fetchDraftQuestions(key.assessmentId, courseId: key.courseId);
    });

final studioGenerationRunProvider =
    AutoDisposeFutureProvider.family<StudioGenerationRun, String>((
      ref,
      runId,
    ) async {
      final repo = ref.watch(studioAssessmentsRepositoryProvider);
      return repo.fetchGenerationRun(runId);
    });

final studioCredentialResultsProvider =
    AutoDisposeFutureProvider.family<StudioCredentialResults, String>((
      ref,
      courseFamilyId,
    ) async {
      final repo = ref.watch(studioAssessmentsRepositoryProvider);
      return repo.fetchCredentialResults(courseFamilyId);
    });

final studioDiplomaOverviewProvider = FutureProvider.autoDispose
    .family<StudioDiplomaOverview, String>(
      (ref, id) => ref
          .watch(studioAssessmentsRepositoryProvider)
          .fetchDiplomaOverview(id),
    );
