import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/release/release_posture.dart';

void main() {
  group('LearnerReleaseUiPolicy', () {
    test('free learner review blocks all checkout and payment surfaces', () {
      for (final releasePosture in <String>[
        'free_learner_review',
        'free_learner',
      ]) {
        final config = _iosConfig(
          releasePosture,
          purchasesEnabled: true,
          premiumContentEnabled: true,
          teacherToolsEnabled: true,
          adminToolsEnabled: true,
        );
        final policy = LearnerReleaseUiPolicy.fromConfig(config);

        expect(
          config.releasePostureModel,
          AveliReleasePosture.freeLearnerReview,
        );
        expect(policy.freeLearnerIosRelease, isTrue);
        expect(policy.hidePrices, isTrue);
        expect(policy.hideCheckout, isTrue);
        expect(policy.hideSubscriptionEconomy, isTrue);
        expect(policy.hideTeacherStudioAdminEconomy, isTrue);
        expect(policy.hideProServiceEconomy, isTrue);
        expect(policy.hideSpecialOfferAcquisitionSurfaces, isTrue);
        for (final path in _freeLearnerRestrictedPaths) {
          expect(
            policy.blocksRestrictedPath(path),
            isTrue,
            reason: '$releasePosture should block $path',
          );
        }
        expect(policy.blocksRestrictedPath('/course/intro'), isFalse);
        expect(
          policy.isCommerceAction(
            type: 'locked',
            textId: 'course.cta.buy',
            action: {'type': 'checkout'},
          ),
          isTrue,
        );
      }
    });

    test('free_learner plus iOS beta runtime enables deny-only policy', () {
      const config = AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: true,
        releasePosture: 'free_learner',
        betaFlags: AveliBetaFlags(
          buildChannel: AveliBetaFlags.testFlightBetaChannel,
          iosBeta: true,
          purchasesEnabled: false,
          premiumContentEnabled: false,
          teacherToolsEnabled: false,
          adminToolsEnabled: false,
          betaApiBaseUrl: 'https://studio.example.invalid',
        ),
      );

      final policy = LearnerReleaseUiPolicy.fromConfig(config);

      expect(config.isFreeLearnerIosRelease, isTrue);
      expect(policy.freeLearnerIosRelease, isTrue);
      expect(policy.hideCheckout, isTrue);
      expect(policy.blocksRestrictedPath('/checkout/membership'), isTrue);
    });

    test('membership review allows membership checkout only', () {
      for (final releasePosture in <String>[
        'storekit_membership_review',
        'storekit_membership_validation',
      ]) {
        final config = _iosConfig(releasePosture, premiumContentEnabled: false);
        final policy = LearnerReleaseUiPolicy.fromConfig(config);

        expect(
          config.releasePostureModel,
          AveliReleasePosture.storeKitMembershipReview,
        );
        expect(policy.storeKitMembershipReviewIosRelease, isTrue);
        expect(policy.storeKitMembershipValidationIosRelease, isTrue);
        expect(policy.hideCheckout, isFalse);
        expect(policy.hideSubscriptionEconomy, isFalse);
        expect(policy.hidePrices, isTrue);
        expect(policy.hideTeacherStudioAdminEconomy, isTrue);
        expect(policy.hideProServiceEconomy, isTrue);
        expect(policy.hideSpecialOfferAcquisitionSurfaces, isTrue);
        expect(policy.blocksRestrictedPath('/checkout/membership'), isFalse);
        expect(policy.blocksRestrictedPath('/subscribe'), isFalse);
        expect(policy.blocksRestrictedPath('/profile/subscription'), isFalse);
        for (final path in _hostedStripeCheckoutPaths) {
          expect(
            policy.blocksRestrictedPath(path),
            isTrue,
            reason: '$releasePosture should block hosted Stripe path $path',
          );
        }
        expect(
          policy.blocksRestrictedPath('/checkout/special-offer-acquisition'),
          isTrue,
        );
        expect(policy.blocksRestrictedPath('/offers/offer-1'), isTrue);
        expect(policy.blocksRestrictedPath('/booking'), isTrue);
        expect(
          policy.isCommerceAction(
            type: 'buy',
            textId: 'course.cta.buy',
            action: {'type': 'checkout'},
          ),
          isTrue,
        );
      }
    });

    test(
      'legacy premium UI validation keeps old package acquisition restrictions',
      () {
        final config = _iosConfig('storekit_premium_ui_validation');
        final policy = LearnerReleaseUiPolicy.fromConfig(config);

        expect(
          config.releasePostureModel,
          AveliReleasePosture.storeKitFullReview,
        );
        expect(config.isStoreKitPremiumUiValidationIosRelease, isTrue);
        expect(policy.storeKitPremiumUiValidationIosRelease, isTrue);
        expect(policy.storeKitFullReviewIosRelease, isFalse);
        expect(policy.storeKitFullNativeCommerceIosRelease, isFalse);
        expect(policy.hideCheckout, isFalse);
        expect(policy.hideSubscriptionEconomy, isFalse);
        expect(policy.hidePrices, isFalse);
        expect(policy.hideTeacherStudioAdminEconomy, isTrue);
        expect(policy.hideProServiceEconomy, isTrue);
        expect(policy.hideSpecialOfferAcquisitionSurfaces, isTrue);
        expect(policy.blocksRestrictedPath('/checkout/membership'), isFalse);
        expect(policy.blocksRestrictedPath('/subscribe'), isFalse);
        expect(policy.blocksRestrictedPath('/offers/offer-1'), isTrue);
        expect(policy.blocksRestrictedPath('/offers/offer-1/details'), isTrue);
        expect(policy.blocksRestrictedPath('/checkout/web'), isTrue);
        expect(policy.blocksRestrictedPath('/checkout/return'), isTrue);
        expect(
          policy.blocksRestrictedPath('/checkout/special-offer-acquisition'),
          isTrue,
        );
        expect(policy.blocksRestrictedPath('/teacher/editor'), isTrue);
        expect(
          policy.isCommerceAction(
            type: 'buy',
            textId: 'course.cta.buy',
            action: {'type': 'checkout'},
          ),
          isFalse,
        );
      },
    );

    test(
      'full StoreKit review allows native commerce but blocks hosted Stripe checkout',
      () {
        final config = _iosConfig('storekit_full_review');
        final policy = LearnerReleaseUiPolicy.fromConfig(config);

        expect(
          config.releasePostureModel,
          AveliReleasePosture.storeKitFullReview,
        );
        expect(policy.storeKitFullReviewIosRelease, isTrue);
        expect(policy.storeKitFullNativeCommerceIosRelease, isTrue);
        _expectFullNativeCommercePolicy(policy);
      },
    );

    test(
      'full open production validation allows full native commerce only under its explicit posture',
      () {
        final config = _iosConfig('storekit_full_open_production_validation');
        final policy = LearnerReleaseUiPolicy.fromConfig(config);

        expect(
          config.releasePostureModel,
          AveliReleasePosture.storeKitFullOpenProductionValidation,
        );
        expect(policy.storeKitFullOpenProductionValidationIosRelease, isTrue);
        expect(policy.storeKitFullNativeCommerceIosRelease, isTrue);
        _expectFullNativeCommercePolicy(policy);

        final inactivePolicy = LearnerReleaseUiPolicy.fromConfig(
          _iosConfig('storekit_full_open_validation'),
        );
        expect(inactivePolicy.storeKitFullNativeCommerceIosRelease, isFalse);
        expect(inactivePolicy.hideSpecialOfferAcquisitionSurfaces, isFalse);
        expect(inactivePolicy.blocksRestrictedPath('/checkout/web'), isFalse);
      },
    );

    test(
      'missing, unknown, or non-iOS release posture leaves policy inactive',
      () {
        final defaultConfig = _iosConfig('');
        final unknownIosConfig = _iosConfig('unknown_review_posture');
        const webFreeLearnerConfig = AppConfig(
          apiBaseUrl: 'https://api.test',
          subscriptionsEnabled: true,
          releasePosture: 'free_learner_review',
        );

        for (final config in <AppConfig>[
          defaultConfig,
          unknownIosConfig,
          webFreeLearnerConfig,
        ]) {
          final policy = LearnerReleaseUiPolicy.fromConfig(config);

          expect(policy.freeLearnerIosRelease, isFalse);
          expect(policy.storeKitMembershipReviewIosRelease, isFalse);
          expect(policy.storeKitPremiumUiValidationIosRelease, isFalse);
          expect(policy.storeKitFullNativeCommerceIosRelease, isFalse);
          expect(policy.hideCheckout, isFalse);
          expect(policy.hidePrices, isFalse);
          expect(policy.hideSpecialOfferAcquisitionSurfaces, isFalse);
          expect(policy.blocksRestrictedPath('/checkout/membership'), isFalse);
        }
      },
    );
  });
}

AppConfig _iosConfig(
  String releasePosture, {
  bool purchasesEnabled = true,
  bool premiumContentEnabled = true,
  bool teacherToolsEnabled = false,
  bool adminToolsEnabled = false,
}) {
  return AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: true,
    releasePosture: releasePosture,
    iosRuntime: true,
    betaFlags: AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: purchasesEnabled,
      premiumContentEnabled: premiumContentEnabled,
      teacherToolsEnabled: teacherToolsEnabled,
      adminToolsEnabled: adminToolsEnabled,
    ),
  );
}

void _expectFullNativeCommercePolicy(LearnerReleaseUiPolicy policy) {
  expect(policy.hideCheckout, isFalse);
  expect(policy.hideSubscriptionEconomy, isFalse);
  expect(policy.hidePrices, isFalse);
  expect(policy.hideTeacherStudioAdminEconomy, isTrue);
  expect(policy.hideProServiceEconomy, isTrue);
  expect(policy.hideSpecialOfferAcquisitionSurfaces, isFalse);
  expect(policy.blocksRestrictedPath('/checkout/membership'), isFalse);
  expect(policy.blocksRestrictedPath('/subscribe'), isFalse);
  expect(policy.blocksRestrictedPath('/profile/subscription'), isFalse);
  expect(
    policy.blocksRestrictedPath('/checkout/special-offer-acquisition'),
    isFalse,
  );
  expect(policy.blocksRestrictedPath('/offers/offer-1'), isFalse);
  expect(policy.blocksRestrictedPath('/offers/offer-1/details'), isFalse);
  for (final path in _hostedStripeCheckoutPaths) {
    expect(
      policy.blocksRestrictedPath(path),
      isTrue,
      reason: 'full StoreKit posture should block hosted Stripe path $path',
    );
  }
  expect(policy.blocksRestrictedPath('/teacher/editor'), isTrue);
  expect(policy.blocksRestrictedPath('/admin/users'), isTrue);
  expect(policy.blocksRestrictedPath('/service/session-1'), isTrue);
  expect(policy.blocksRestrictedPath('/booking'), isTrue);
  expect(
    policy.isCommerceAction(
      type: 'buy',
      textId: 'course.cta.buy',
      action: {'type': 'checkout'},
    ),
    isFalse,
  );
}

const _hostedStripeCheckoutPaths = <String>{
  '/checkout',
  '/checkout/web',
  '/checkout/return',
  '/checkout/cancel',
  '/success',
  '/cancel',
};

const _freeLearnerRestrictedPaths = <String>{
  '/checkout',
  '/checkout/web',
  '/checkout/membership',
  '/checkout/special-offer-acquisition',
  '/checkout/return',
  '/checkout/cancel',
  '/success',
  '/cancel',
  '/subscribe',
  '/profile/subscription',
  '/booking',
  '/offers/offer-1',
  '/teacher/editor',
  '/studio/profile',
  '/admin/users',
  '/service/session-1',
};
