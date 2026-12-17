import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/release_posture.dart';

enum _LearnerReleaseUiPosture {
  inactive,
  freeLearnerReview,
  storeKitMembershipReview,
  storeKitFullReview,
  storeKitFullOpenProductionValidation,
  legacyStoreKitPremiumUiValidation,
}

@immutable
class LearnerReleaseUiPolicy {
  const LearnerReleaseUiPolicy({
    required bool freeLearnerIosRelease,
    bool storeKitMembershipValidationIosRelease = false,
    bool storeKitPremiumUiValidationIosRelease = false,
    bool storeKitFullReviewIosRelease = false,
    bool storeKitFullOpenProductionValidationIosRelease = false,
  }) : assert(
         (freeLearnerIosRelease ? 1 : 0) +
                 (storeKitMembershipValidationIosRelease ? 1 : 0) +
                 (storeKitPremiumUiValidationIosRelease ? 1 : 0) +
                 (storeKitFullReviewIosRelease ? 1 : 0) +
                 (storeKitFullOpenProductionValidationIosRelease ? 1 : 0) <=
             1,
         'Only one learner release UI posture can be active.',
       ),
       _posture = freeLearnerIosRelease
           ? _LearnerReleaseUiPosture.freeLearnerReview
           : storeKitMembershipValidationIosRelease
           ? _LearnerReleaseUiPosture.storeKitMembershipReview
           : storeKitPremiumUiValidationIosRelease
           ? _LearnerReleaseUiPosture.legacyStoreKitPremiumUiValidation
           : storeKitFullReviewIosRelease
           ? _LearnerReleaseUiPosture.storeKitFullReview
           : storeKitFullOpenProductionValidationIosRelease
           ? _LearnerReleaseUiPosture.storeKitFullOpenProductionValidation
           : _LearnerReleaseUiPosture.inactive;

  const LearnerReleaseUiPolicy._(this._posture);

  factory LearnerReleaseUiPolicy.fromConfig(AppConfig config) {
    if (!config.isIosOrientedRuntime) return inactive;

    final rawPosture = AveliReleasePosture.normalize(config.releasePosture);
    if (rawPosture == _legacyStoreKitPremiumUiValidationPosture) {
      return const LearnerReleaseUiPolicy._(
        _LearnerReleaseUiPosture.legacyStoreKitPremiumUiValidation,
      );
    }

    return switch (config.releasePostureModel) {
      AveliReleasePosture.freeLearnerReview => const LearnerReleaseUiPolicy._(
        _LearnerReleaseUiPosture.freeLearnerReview,
      ),
      AveliReleasePosture.storeKitMembershipReview =>
        const LearnerReleaseUiPolicy._(
          _LearnerReleaseUiPosture.storeKitMembershipReview,
        ),
      AveliReleasePosture.storeKitFullReview => const LearnerReleaseUiPolicy._(
        _LearnerReleaseUiPosture.storeKitFullReview,
      ),
      AveliReleasePosture.storeKitFullOpenProductionValidation =>
        const LearnerReleaseUiPolicy._(
          _LearnerReleaseUiPosture.storeKitFullOpenProductionValidation,
        ),
      null => inactive,
    };
  }

  static const inactive = LearnerReleaseUiPolicy._(
    _LearnerReleaseUiPosture.inactive,
  );

  final _LearnerReleaseUiPosture _posture;

  bool get freeLearnerIosRelease =>
      _posture == _LearnerReleaseUiPosture.freeLearnerReview;

  bool get storeKitMembershipValidationIosRelease =>
      storeKitMembershipReviewIosRelease;

  bool get storeKitMembershipReviewIosRelease =>
      _posture == _LearnerReleaseUiPosture.storeKitMembershipReview;

  bool get storeKitPremiumUiValidationIosRelease =>
      _posture == _LearnerReleaseUiPosture.legacyStoreKitPremiumUiValidation;

  bool get storeKitFullReviewIosRelease =>
      _posture == _LearnerReleaseUiPosture.storeKitFullReview;

  bool get storeKitFullOpenProductionValidationIosRelease =>
      _posture == _LearnerReleaseUiPosture.storeKitFullOpenProductionValidation;

  bool get storeKitFullNativeCommerceIosRelease =>
      storeKitFullReviewIosRelease ||
      storeKitFullOpenProductionValidationIosRelease;

  bool get _hideNonMembershipCommerce =>
      freeLearnerIosRelease || storeKitMembershipReviewIosRelease;

  bool get _hidePrivilegedCommerce =>
      _hideNonMembershipCommerce ||
      storeKitPremiumUiValidationIosRelease ||
      storeKitFullNativeCommerceIosRelease;

  bool get hidePrices => _hideNonMembershipCommerce;

  bool get hideCheckout => freeLearnerIosRelease;

  bool get hideSubscriptionEconomy => freeLearnerIosRelease;

  bool get hideTeacherStudioAdminEconomy => _hidePrivilegedCommerce;

  bool get hideProServiceEconomy => _hidePrivilegedCommerce;

  bool get hideSpecialOfferAcquisitionSurfaces =>
      _hideNonMembershipCommerce || storeKitPremiumUiValidationIosRelease;

  bool blocksRestrictedPath(String path) {
    final normalized = path.isEmpty ? '/' : path;
    return switch (_posture) {
      _LearnerReleaseUiPosture.freeLearnerReview =>
        _blocksFreeLearnerReviewPath(normalized),
      _LearnerReleaseUiPosture.storeKitMembershipReview =>
        _blocksMembershipReviewPath(normalized),
      _LearnerReleaseUiPosture.legacyStoreKitPremiumUiValidation =>
        _blocksLegacyStoreKitPremiumUiValidationPath(normalized),
      _LearnerReleaseUiPosture.storeKitFullReview ||
      _LearnerReleaseUiPosture.storeKitFullOpenProductionValidation =>
        _blocksFullStoreKitReviewPath(normalized),
      _LearnerReleaseUiPosture.inactive => false,
    };
  }

  static bool _blocksFreeLearnerReviewPath(String normalized) {
    return _isPathOrDescendant(normalized, '/checkout') ||
        normalized == '/success' ||
        normalized == '/cancel' ||
        normalized == '/subscribe' ||
        normalized == '/profile/subscription' ||
        normalized == '/booking' ||
        _isPathOrDescendant(normalized, '/offers') ||
        _isPathOrDescendant(normalized, '/teacher') ||
        _isPathOrDescendant(normalized, '/studio') ||
        _isPathOrDescendant(normalized, '/admin') ||
        _isPathOrDescendant(normalized, '/service');
  }

  static bool _blocksMembershipReviewPath(String normalized) {
    return _isHostedStripeCheckoutPath(normalized) ||
        normalized == '/checkout/special-offer-acquisition' ||
        normalized == '/booking' ||
        _isPathOrDescendant(normalized, '/offers') ||
        _isPathOrDescendant(normalized, '/teacher') ||
        _isPathOrDescendant(normalized, '/studio') ||
        _isPathOrDescendant(normalized, '/admin') ||
        _isPathOrDescendant(normalized, '/service');
  }

  static bool _blocksLegacyStoreKitPremiumUiValidationPath(String normalized) {
    return _isHostedStripeCheckoutPath(normalized) ||
        normalized == '/checkout/special-offer-acquisition' ||
        normalized == '/booking' ||
        _isPathOrDescendant(normalized, '/offers') ||
        _isPathOrDescendant(normalized, '/teacher') ||
        _isPathOrDescendant(normalized, '/studio') ||
        _isPathOrDescendant(normalized, '/admin') ||
        _isPathOrDescendant(normalized, '/service');
  }

  static bool _blocksFullStoreKitReviewPath(String normalized) {
    return _isHostedStripeCheckoutPath(normalized) ||
        normalized == '/booking' ||
        _isPathOrDescendant(normalized, '/teacher') ||
        _isPathOrDescendant(normalized, '/studio') ||
        _isPathOrDescendant(normalized, '/admin') ||
        _isPathOrDescendant(normalized, '/service');
  }

  String redirectForRestrictedPath(String path) {
    if (path == '/profile/subscription') return '/profile';
    return '/home';
  }

  bool isCommerceAction({
    String? type,
    String? actionType,
    String? textId,
    Map<String, Object?>? action,
  }) {
    if (!_hideNonMembershipCommerce) return false;
    return _isCommerceReference(type) ||
        _isCommerceReference(actionType) ||
        _isCommerceReference(textId) ||
        _isCommerceReference(action?['type']);
  }

  static bool _isPathOrDescendant(String path, String root) {
    return path == root || path.startsWith('$root/');
  }

  static bool _isHostedStripeCheckoutPath(String path) {
    return path == '/checkout' ||
        path == '/checkout/web' ||
        path == '/checkout/return' ||
        path == '/checkout/cancel' ||
        path == '/success' ||
        path == '/cancel';
  }

  static String _normalize(Object? value) {
    if (value is! String) return '';
    return value.trim().toLowerCase();
  }

  static bool _isCommerceReference(Object? value) {
    final normalized = _normalize(value);
    if (normalized.isEmpty) return false;
    return _commerceTokens.contains(normalized) ||
        _commerceTokens.any(normalized.contains);
  }

  static const Set<String> _commerceTokens = {
    'buy',
    'checkout',
    'premium',
    'purchase',
    'payment',
    'pay',
    'subscription',
    'subscribe',
    'membership',
  };

  static const _legacyStoreKitPremiumUiValidationPosture =
      'storekit_premium_ui_validation';
}

final learnerReleaseUiPolicyProvider = Provider<LearnerReleaseUiPolicy>((ref) {
  try {
    return LearnerReleaseUiPolicy.fromConfig(ref.watch(appConfigProvider));
  } catch (_) {
    return LearnerReleaseUiPolicy.inactive;
  }
});
