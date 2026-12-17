import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';

final profileWindowApiProvider = Provider<ProfileWindowApi>((ref) {
  final client = ref.watch(apiClientProvider);
  return ProfileWindowApi(client);
});

final profileWindowProvider =
    AutoDisposeFutureProvider.family<ProfileWindow, String>((
      ref,
      userId,
    ) async {
      final session = ref.watch(authSessionScopeProvider);
      if (!session.isAuthenticated) {
        throw const ProfileWindowUnavailable();
      }
      final api = ref.watch(profileWindowApiProvider);
      var active = true;
      ref.onDispose(() => active = false);
      await ref.watch(assessmentPresentationTextsProvider.future);
      if (!active ||
          ref.read(authSessionScopeProvider).cacheKey != session.cacheKey) {
        throw const ProfileWindowUnavailable();
      }
      return api.fetch(userId);
    });

final profileWindowLitProvider = FutureProvider<bool>((ref) async {
  final session = ref.watch(authSessionScopeProvider);
  if (!session.isAuthenticated) {
    return false;
  }
  try {
    return await ref.watch(badgesApiProvider).fetch() != null;
  } catch (_) {
    return false;
  }
});

final profileWindowAvailableProvider = Provider<bool>((ref) {
  return ref
      .watch(profileWindowLitProvider)
      .when(
        skipLoadingOnRefresh: false,
        skipLoadingOnReload: false,
        data: (lit) => lit,
        error: (_, _) => false,
        loading: () => false,
      );
});
