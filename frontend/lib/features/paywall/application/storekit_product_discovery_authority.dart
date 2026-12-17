import 'package:flutter/foundation.dart';

import 'package:aveli/core/release/release_posture.dart';

@immutable
class StoreKitFullReviewProductMatrix {
  const StoreKitFullReviewProductMatrix({
    this.courseProductIds = const <String>{},
    this.specialOfferProductIds = const <String>{},
    this.packageProductIds = const <String>{},
  });

  final Set<String> courseProductIds;
  final Set<String> specialOfferProductIds;
  final Set<String> packageProductIds;

  Set<String> get nonMembershipProductIds {
    return _sanitizeProductIds({
      ...courseProductIds,
      ...specialOfferProductIds,
      ...packageProductIds,
    });
  }
}

enum StoreKitProductDiscoveryMode {
  disabled,
  membershipOnly,
  fullReview,
  failClosed,
}

@immutable
class StoreKitProductDiscoveryPolicy {
  const StoreKitProductDiscoveryPolicy._({
    required this.mode,
    required this.productIds,
    required this.failureReason,
    required this.operatorMessage,
  });

  factory StoreKitProductDiscoveryPolicy.disabled({
    required String failureReason,
    required String operatorMessage,
  }) {
    return StoreKitProductDiscoveryPolicy._(
      mode: StoreKitProductDiscoveryMode.disabled,
      productIds: const <String>{},
      failureReason: failureReason,
      operatorMessage: operatorMessage,
    );
  }

  factory StoreKitProductDiscoveryPolicy.failClosed({
    required String failureReason,
    required String operatorMessage,
  }) {
    return StoreKitProductDiscoveryPolicy._(
      mode: StoreKitProductDiscoveryMode.failClosed,
      productIds: const <String>{},
      failureReason: failureReason,
      operatorMessage: operatorMessage,
    );
  }

  factory StoreKitProductDiscoveryPolicy.membershipOnly({
    required Set<String> membershipProductIds,
  }) {
    return StoreKitProductDiscoveryPolicy._(
      mode: StoreKitProductDiscoveryMode.membershipOnly,
      productIds: _sanitizeProductIds(membershipProductIds),
      failureReason: null,
      operatorMessage: null,
    );
  }

  factory StoreKitProductDiscoveryPolicy.fullReview({
    required Set<String> membershipProductIds,
    required StoreKitFullReviewProductMatrix fullReviewProductMatrix,
  }) {
    return StoreKitProductDiscoveryPolicy._(
      mode: StoreKitProductDiscoveryMode.fullReview,
      productIds: _sanitizeProductIds({
        ...membershipProductIds,
        ...fullReviewProductMatrix.nonMembershipProductIds,
      }),
      failureReason: null,
      operatorMessage: null,
    );
  }

  final StoreKitProductDiscoveryMode mode;
  final Set<String> productIds;
  final String? failureReason;
  final String? operatorMessage;

  bool get canQueryProductDetails =>
      mode == StoreKitProductDiscoveryMode.membershipOnly ||
      mode == StoreKitProductDiscoveryMode.fullReview;
}

class StoreKitProductDiscoveryAuthority {
  const StoreKitProductDiscoveryAuthority();

  static const legacyFreeLearnerPosture = 'free_learner';
  static const legacyStoreKitMembershipValidationPosture =
      'storekit_membership_validation';
  static const legacyStoreKitPremiumUiValidationPosture =
      'storekit_premium_ui_validation';

  StoreKitProductDiscoveryPolicy resolve({
    required String releasePosture,
    required Set<String> membershipProductIds,
    StoreKitFullReviewProductMatrix? fullReviewProductMatrix,
  }) {
    final normalized = AveliReleasePosture.normalize(releasePosture);

    if (normalized.isEmpty ||
        normalized == legacyStoreKitMembershipValidationPosture ||
        normalized == legacyStoreKitPremiumUiValidationPosture) {
      return StoreKitProductDiscoveryPolicy.membershipOnly(
        membershipProductIds: membershipProductIds,
      );
    }

    if (normalized == legacyFreeLearnerPosture) {
      return StoreKitProductDiscoveryPolicy.disabled(
        failureReason: 'storekit_discovery_disabled_for_free_learner_review',
        operatorMessage:
            'StoreKit product discovery is disabled for free learner review.',
      );
    }

    final posture = AveliReleasePosture.tryParse(
      normalized,
      allowLegacyAliases: false,
    );

    return switch (posture) {
      AveliReleasePosture.freeLearnerReview =>
        StoreKitProductDiscoveryPolicy.disabled(
          failureReason: 'storekit_discovery_disabled_for_free_learner_review',
          operatorMessage:
              'StoreKit product discovery is disabled for free learner review.',
        ),
      AveliReleasePosture.storeKitMembershipReview =>
        StoreKitProductDiscoveryPolicy.membershipOnly(
          membershipProductIds: membershipProductIds,
        ),
      AveliReleasePosture.storeKitFullReview ||
      AveliReleasePosture.storeKitFullOpenProductionValidation =>
        _resolveFullReviewPolicy(
          membershipProductIds: membershipProductIds,
          fullReviewProductMatrix: fullReviewProductMatrix,
        ),
      null => StoreKitProductDiscoveryPolicy.failClosed(
        failureReason: 'storekit_discovery_unknown_release_posture',
        operatorMessage:
            'StoreKit product discovery is disabled for an unknown release posture.',
      ),
    };
  }

  StoreKitProductDiscoveryPolicy _resolveFullReviewPolicy({
    required Set<String> membershipProductIds,
    required StoreKitFullReviewProductMatrix? fullReviewProductMatrix,
  }) {
    if (fullReviewProductMatrix == null) {
      return StoreKitProductDiscoveryPolicy.failClosed(
        failureReason: 'storekit_full_review_product_matrix_unavailable',
        operatorMessage:
            'Full StoreKit review requires backend-authoritative Apple product IDs.',
      );
    }
    return StoreKitProductDiscoveryPolicy.fullReview(
      membershipProductIds: membershipProductIds,
      fullReviewProductMatrix: fullReviewProductMatrix,
    );
  }
}

Set<String> _sanitizeProductIds(Iterable<String> productIds) {
  return productIds
      .map((productId) => productId.trim())
      .where((productId) => productId.isNotEmpty)
      .toSet();
}
