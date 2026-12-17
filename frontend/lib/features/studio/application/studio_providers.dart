import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';

import '../data/offer_campaign_models.dart';
import '../data/offer_campaign_repository.dart';
import '../data/studio_repository.dart';
import '../data/studio_sessions_repository.dart';
import '../data/studio_models.dart';
import 'studio_upload_queue.dart';

final studioRepositoryProvider = Provider<StudioRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  final client = ref.watch(apiClientProvider);
  emitLessonEditorTrace(
    eventName: 'lesson_editor.provider.created',
    phase: 'provider_lifecycle',
    owner: 'studioRepositoryProvider',
    data: const <String, Object?>{
      'provider_id': 'studioRepositoryProvider',
      'dependency_category': 'auth_session_scope',
    },
  );
  ref.onDispose(() {
    emitLessonEditorTrace(
      eventName: 'lesson_editor.provider.disposed',
      phase: 'provider_lifecycle',
      owner: 'studioRepositoryProvider',
      data: const <String, Object?>{'provider_id': 'studioRepositoryProvider'},
    );
  });
  return StudioRepository(client: client);
});

final offerCampaignRepositoryProvider = Provider<OfferCampaignRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  final client = ref.watch(apiClientProvider);
  return OfferCampaignRepository(client: client);
});

final offerCampaignsProvider = FutureProvider.autoDispose<List<OfferCampaign>>((
  ref,
) async {
  final repo = ref.watch(offerCampaignRepositoryProvider);
  return repo.listCampaigns();
});

final sessionsRepositoryProvider = Provider<SessionsRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  final client = ref.watch(apiClientProvider);
  return SessionsRepository(client);
});

final teacherSessionsProvider = FutureProvider.autoDispose<List<StudioSession>>(
  (ref) async {
    final repo = ref.watch(sessionsRepositoryProvider);
    return repo.listTeacherSessions();
  },
);

final publishedSessionProvider = FutureProvider.autoDispose
    .family<StudioSession, String>((ref, sessionId) async {
      final repo = ref.watch(sessionsRepositoryProvider);
      return repo.fetchPublishedSession(sessionId);
    });

final publicSessionSlotsProvider = FutureProvider.autoDispose
    .family<List<StudioSessionSlot>, String>((ref, sessionId) async {
      final repo = ref.watch(sessionsRepositoryProvider);
      return repo.listPublicSlots(sessionId);
    });

final studioCoursesProvider = FutureProvider.autoDispose<List<CourseStudio>>((
  ref,
) async {
  ref.watch(authSessionScopeProvider).requireAuthenticated();
  final repo = ref.watch(studioRepositoryProvider);
  return repo.myCourses();
});

final studioCourseFamiliesProvider =
    FutureProvider.autoDispose<List<CourseFamilyStudio>>((ref) async {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repo = ref.watch(studioRepositoryProvider);
      return repo.myCourseFamilies();
    });

final gatheringAudienceOptionsProvider = FutureProvider.autoDispose
    .family<StudioGatheringAudienceOptions, String>((ref, classroomId) async {
      final repo = ref.watch(studioRepositoryProvider);
      return repo.fetchGatheringAudienceOptions(classroomId: classroomId);
    });

final myCoursesProvider = FutureProvider.autoDispose<List<CourseStudio>>((
  ref,
) async {
  ref.watch(authSessionScopeProvider).requireAuthenticated();
  final repo = ref.watch(studioRepositoryProvider);
  return repo.myCourses();
});

final studioStatusProvider = FutureProvider.autoDispose<StudioStatus>((
  ref,
) async {
  final auth = ref.watch(authControllerProvider);
  if (!auth.canEnterApp) {
    return const StudioStatus(isTeacher: false, hasApplication: false);
  }
  final repo = ref.watch(studioRepositoryProvider);
  return repo.fetchStatus();
});

final studioUploadQueueProvider =
    StateNotifierProvider.autoDispose<UploadQueueNotifier, List<UploadJob>>((
      ref,
    ) {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repo = ref.watch(studioRepositoryProvider);
      final notifier = UploadQueueNotifier(repo);
      emitLessonEditorTrace(
        eventName: 'lesson_editor.provider.created',
        phase: 'provider_lifecycle',
        owner: 'studioUploadQueueProvider',
        data: const <String, Object?>{
          'provider_id': 'studioUploadQueueProvider',
          'dependency_category': 'auth_session_scope',
        },
      );
      ref.onDispose(() {
        emitLessonEditorTrace(
          eventName: 'lesson_editor.provider.disposed',
          phase: 'provider_lifecycle',
          owner: 'studioUploadQueueProvider',
          data: const <String, Object?>{
            'provider_id': 'studioUploadQueueProvider',
          },
        );
        notifier.dispose();
      });
      return notifier;
    });

final teacherSpecialOfferExecutionProvider =
    FutureProvider.autoDispose<SpecialOfferExecutionState?>((ref) async {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repo = ref.watch(studioRepositoryProvider);
      return repo.fetchCurrentSpecialOfferExecutionState();
    });

final teacherActiveOfferLinksProvider =
    FutureProvider.autoDispose<TeacherActiveOfferLinks>((ref) async {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repo = ref.watch(studioRepositoryProvider);
      return repo.fetchTeacherActiveOfferLinks();
    });
