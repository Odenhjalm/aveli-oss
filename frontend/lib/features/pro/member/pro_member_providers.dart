import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'pro_member_repository.dart';

final proMemberRepositoryProvider = Provider<ProMemberRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
  return ProMemberRepository(ref.watch(apiClientProvider).raw);
});

final proMemberOnWebProvider = Provider<bool>((ref) => kIsWeb);
