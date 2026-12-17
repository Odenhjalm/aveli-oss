import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/studio/data/studio_practice.dart';

final studioPracticeRepositoryProvider = Provider<StudioPracticeRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  return StudioPracticeRepository(client: ref.watch(apiClientProvider).raw);
});
