import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'operator_assessment_models.dart';
import 'operator_assessment_repository.dart';

typedef OperatorInventoryQuery = ({String q, String? after});
typedef OperatorReviewKey = ({String assessmentId, int version});
const initialOperatorQuery = (q: '', after: null);

final operatorAssessmentRepositoryProvider =
    Provider<OperatorAssessmentRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      return OperatorAssessmentRepository(ref.watch(apiClientProvider));
    });
final operatorAssessmentInventoryProvider =
    AutoDisposeFutureProvider.family<OperatorInventory, OperatorInventoryQuery>(
      (ref, query) => ref
          .watch(operatorAssessmentRepositoryProvider)
          .inventory(q: query.q, after: query.after),
    );
final operatorAssessmentReviewProvider =
    AutoDisposeFutureProvider.family<OperatorReview, OperatorReviewKey>(
      (ref, key) => ref
          .watch(operatorAssessmentRepositoryProvider)
          .review(key.assessmentId, key.version),
    );
final operatorAssessmentBankProvider = AutoDisposeFutureProvider<OperatorBank>(
  (ref) => ref.watch(operatorAssessmentRepositoryProvider).bank(),
);
