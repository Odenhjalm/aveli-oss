import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';

final teacherIdentityRepositoryProvider = Provider<TeacherIdentityRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  final client = ref.watch(apiClientProvider);
  return TeacherIdentityRepository(client: client);
});

final publicTeacherIdentityRepositoryProvider =
    Provider<TeacherIdentityRepository>((ref) {
      final client = ref.watch(publicContentApiClientProvider);
      return TeacherIdentityRepository(client: client);
    });

final teacherIdentityProvider =
    FutureProvider.family<TeacherIdentityPublicProfile, String>((
      ref,
      teacherId,
    ) {
      final repository = ref.watch(publicTeacherIdentityRepositoryProvider);
      return repository.fetchPublicTeacherIdentity(teacherId);
    });

final teacherIdentityEditorProvider =
    FutureProvider.autoDispose<TeacherIdentityEditorProfile>((ref) {
      ref.watch(authSessionScopeProvider).requireAuthenticated();
      final repository = ref.watch(teacherIdentityRepositoryProvider);
      return repository.fetchEditorIdentity();
    });
