import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_resolver.dart';
import 'package:aveli/core/release/release_posture.dart';

void main() {
  group('AveliReleasePosture', () {
    test('parses canonical review posture strings', () {
      expect(
        AveliReleasePosture.parse(' free_learner_review '),
        AveliReleasePosture.freeLearnerReview,
      );
      expect(
        AveliReleasePosture.parse('STOREKIT_MEMBERSHIP_REVIEW'),
        AveliReleasePosture.storeKitMembershipReview,
      );
      expect(
        AveliReleasePosture.parse('storekit_full_review'),
        AveliReleasePosture.storeKitFullReview,
      );
      expect(
        AveliReleasePosture.parse('storekit_full_open_production_validation'),
        AveliReleasePosture.storeKitFullOpenProductionValidation,
      );
    });

    test('maps current legacy posture strings to typed review postures', () {
      expect(
        AveliReleasePosture.parse('free_learner'),
        AveliReleasePosture.freeLearnerReview,
      );
      expect(
        AveliReleasePosture.parse('storekit_membership_validation'),
        AveliReleasePosture.storeKitMembershipReview,
      );
      expect(
        AveliReleasePosture.parse('storekit_premium_ui_validation'),
        AveliReleasePosture.storeKitFullReview,
      );
    });

    test('keeps strict canonical parsing available without legacy aliases', () {
      expect(
        AveliReleasePosture.tryParse(
          'free_learner_review',
          allowLegacyAliases: false,
        ),
        AveliReleasePosture.freeLearnerReview,
      );
      expect(
        AveliReleasePosture.tryParse('free_learner', allowLegacyAliases: false),
        isNull,
      );
    });

    test('fails closed for unknown non-empty posture strings', () {
      expect(
        () => AveliReleasePosture.parse('storekit_partial_review'),
        throwsA(isA<FormatException>()),
      );
      expect(AveliReleasePosture.tryParse('storekit_partial_review'), isNull);
    });

    test('treats blank posture as absent for optional parsing', () {
      expect(AveliReleasePosture.tryParse('  '), isNull);
    });
  });

  group('AppConfig release posture model', () {
    test('exposes typed derived booleans without changing legacy booleans', () {
      const config = AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: true,
        releasePosture: 'storekit_premium_ui_validation',
        iosRuntime: true,
      );

      expect(
        config.releasePostureModel,
        AveliReleasePosture.storeKitFullReview,
      );
      expect(config.isStoreKitFullReviewReleasePosture, isTrue);
      expect(config.isStoreKitPremiumUiValidationReleasePosture, isTrue);
      expect(config.isStoreKitPremiumUiValidationIosRelease, isTrue);
      expect(config.isStoreKitMembershipValidationIosRelease, isFalse);
      expect(config.isFreeLearnerIosRelease, isFalse);
    });

    test('supports new canonical free learner review posture separately', () {
      const config = AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner_review',
        iosRuntime: true,
      );

      expect(config.releasePostureModel, AveliReleasePosture.freeLearnerReview);
      expect(config.isFreeLearnerReviewReleasePosture, isTrue);
      expect(config.isFreeLearnerReleasePosture, isFalse);
      expect(config.isFreeLearnerIosRelease, isFalse);
    });
  });

  group('EnvResolver release posture model', () {
    test('parses AVELI_RELEASE_POSTURE through the shared model', () {
      expect(
        EnvResolver.releasePostureModelWithReaderForTest(
          (key) => key == 'AVELI_RELEASE_POSTURE'
              ? ' storekit_membership_review '
              : '',
        ),
        AveliReleasePosture.storeKitMembershipReview,
      );
      expect(
        EnvResolver.releasePostureModelWithReaderForTest(
          (key) => key == 'AVELI_RELEASE_POSTURE'
              ? 'storekit_membership_validation'
              : '',
        ),
        AveliReleasePosture.storeKitMembershipReview,
      );
    });
  });
}
