import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';

final homeEntryViewRepositoryProvider =
    Provider.autoDispose<HomeEntryViewRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final client = ref.watch(apiClientProvider);
      return HomeEntryViewRepository(client);
    });

typedef HomeEntryViewRefreshClock = DateTime Function();

final homeEntryViewRefreshClockProvider = Provider<HomeEntryViewRefreshClock>(
  (ref) => DateTime.now,
);

final invitedHomeProvider = FutureProvider.autoDispose<HomeEntryViewPayload>((
  ref,
) {
  final session = ref.watch(
    authControllerProvider.select(
      (state) => (
        hasToken: state.hasStoredToken,
        userId: state.sessionUserId,
        generation: state.sessionGeneration,
      ),
    ),
  );
  if (!session.hasToken) return HomeEntryViewPayload.empty;
  return ref
      .watch(apiClientProvider)
      .get(
        '/classrooms/live-invitations/mine',
        queryParameters: {'home': true},
        parser: HomeEntryViewPayload.fromJson,
      );
});

final homeEntryViewProvider = FutureProvider.autoDispose<HomeEntryViewPayload>((
  ref,
) async {
  final sessionScope = ref.watch(authSessionScopeProvider);
  final authSessionCacheKey = sessionScope.cacheKey;
  HomeEntryViewStartupTrace.providerFirstWatch(
    authSessionCacheKey: authSessionCacheKey,
  );
  HomeEntryViewStartupTrace.providerCreated(
    authSessionCacheKey: authSessionCacheKey,
  );
  sessionScope.requireAuthenticated();
  try {
    final repository = ref.watch(homeEntryViewRepositoryProvider);
    HomeEntryViewStartupTrace.fetchStarted(
      authSessionCacheKey: authSessionCacheKey,
    );
    final payload = await repository.fetchHomeEntryView();
    HomeEntryViewStartupTrace.providerCompleted(
      authSessionCacheKey: authSessionCacheKey,
      outcome: 'success',
      celestialEventCount: payload.celestialTimeline.events.length,
      visibleClassroomCount: payload.classrooms
          .where((classroom) => classroom.isVisible)
          .length,
    );
    return payload;
  } catch (error, stackTrace) {
    HomeEntryViewStartupTrace.providerCompleted(
      authSessionCacheKey: authSessionCacheKey,
      outcome: 'error',
      error: error,
    );
    throw AppFailure.from(error, stackTrace);
  }
});
