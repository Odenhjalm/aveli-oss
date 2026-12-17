import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'pro_operator_models.dart';
import 'pro_operator_repository.dart';

typedef ProAccountsQuery = ({String? status, String query, String? cursor});

final proOperatorRepositoryProvider = Provider<ProOperatorRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
  return ProOperatorRepository(ref.watch(apiClientProvider).raw);
});

final proOperatorQueueProvider =
    AutoDisposeFutureProvider.family<ProQueue?, String?>((ref, cursor) async {
      try {
        return await ref
            .watch(proOperatorRepositoryProvider)
            .queue(cursor: cursor);
      } on ProSurfaceDark {
        return null;
      }
    });
final proOperatorReviewProvider =
    AutoDisposeFutureProvider.family<ProReview, String>(
      (ref, applicationRef) =>
          ref.watch(proOperatorRepositoryProvider).review(applicationRef),
    );
final proOperatorAccountProvider =
    AutoDisposeFutureProvider.family<ProAccount, String>(
      (ref, subjectRef) =>
          ref.watch(proOperatorRepositoryProvider).account(subjectRef),
    );
final proOperatorAccountsProvider =
    AutoDisposeFutureProvider.family<ProAccountList, ProAccountsQuery>(
      (ref, q) => ref
          .watch(proOperatorRepositoryProvider)
          .accounts(
            status: q.status,
            displayNameQuery: q.query,
            cursor: q.cursor,
          ),
    );
