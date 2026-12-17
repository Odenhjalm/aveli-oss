import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'connect_operator_models.dart';
import 'connect_operator_repository.dart';

typedef ConnectListQuery = ({String? queue, String name, String? cursor});

final connectOperatorRepositoryProvider = Provider<ConnectOperatorRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  return ConnectOperatorRepository(ref.watch(apiClientProvider).raw);
});

final connectOperatorNavigationProvider = FutureProvider.autoDispose<String?>((ref) async {
  try {
    return await ref.watch(connectOperatorRepositoryProvider).navigationLabel();
  } on ConnectSurfaceDark {
    return null;
  } on ConnectRefusal catch (refusal) {
    if (refusal.code == 'connect_decision_not_authorized') return null;
    rethrow;
  }
});

final connectOperatorQueueProvider =
    AutoDisposeFutureProvider.family<ConnectOperatorList?, ConnectListQuery>((
      ref,
      q,
    ) async {
      try {
        return await ref
            .watch(connectOperatorRepositoryProvider)
            .list(queue: q.queue, name: q.name, cursor: q.cursor);
      } on ConnectSurfaceDark {
        return null;
      }
    });
final connectOperatorAccountProvider =
    AutoDisposeFutureProvider.family<ConnectOperatorAccount, String>(
      (ref, subjectRef) =>
          ref.watch(connectOperatorRepositoryProvider).account(subjectRef),
    );
