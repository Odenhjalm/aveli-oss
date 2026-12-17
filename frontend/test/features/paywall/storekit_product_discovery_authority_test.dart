import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/features/paywall/application/storekit_product_discovery_authority.dart';

void main() {
  group('StoreKit product discovery authority', () {
    const authority = StoreKitProductDiscoveryAuthority();

    test(
      'free learner review produces an empty non-queryable discovery set',
      () {
        final policy = authority.resolve(
          releasePosture: 'free_learner_review',
          membershipProductIds: approvedStoreKitMembershipProductIds,
        );

        expect(policy.mode, StoreKitProductDiscoveryMode.disabled);
        expect(policy.canQueryProductDetails, isFalse);
        expect(policy.productIds, isEmpty);
        expect(
          policy.failureReason,
          'storekit_discovery_disabled_for_free_learner_review',
        );
      },
    );

    test('membership review queries only the approved membership products', () {
      final policy = authority.resolve(
        releasePosture: 'storekit_membership_review',
        membershipProductIds: approvedStoreKitMembershipProductIds,
      );

      expect(policy.mode, StoreKitProductDiscoveryMode.membershipOnly);
      expect(policy.canQueryProductDetails, isTrue);
      expect(
        policy.productIds,
        equals({
          storeKitMembershipMonthlyProductId,
          storeKitMembershipAnnualProductId,
        }),
      );
    });

    test('full review fails closed without backend-authoritative products', () {
      final policy = authority.resolve(
        releasePosture: 'storekit_full_review',
        membershipProductIds: approvedStoreKitMembershipProductIds,
      );

      expect(policy.mode, StoreKitProductDiscoveryMode.failClosed);
      expect(policy.canQueryProductDetails, isFalse);
      expect(policy.productIds, isEmpty);
      expect(
        policy.failureReason,
        'storekit_full_review_product_matrix_unavailable',
      );
    });

    test(
      'full open production validation fails closed without backend authority',
      () {
        final policy = authority.resolve(
          releasePosture: 'storekit_full_open_production_validation',
          membershipProductIds: approvedStoreKitMembershipProductIds,
        );

        expect(policy.mode, StoreKitProductDiscoveryMode.failClosed);
        expect(policy.canQueryProductDetails, isFalse);
        expect(policy.productIds, isEmpty);
        expect(
          policy.failureReason,
          'storekit_full_review_product_matrix_unavailable',
        );
      },
    );

    test(
      'full review includes every backend-authoritative Apple product id',
      () {
        final policy = authority.resolve(
          releasePosture: 'storekit_full_review',
          membershipProductIds: approvedStoreKitMembershipProductIds,
          fullReviewProductMatrix: const StoreKitFullReviewProductMatrix(
            courseProductIds: {'org.example.course.one'},
            specialOfferProductIds: {'org.example.offer.one'},
            packageProductIds: {'org.example.package.one'},
          ),
        );

        expect(policy.mode, StoreKitProductDiscoveryMode.fullReview);
        expect(policy.canQueryProductDetails, isTrue);
        expect(
          policy.productIds,
          equals({
            storeKitMembershipMonthlyProductId,
            storeKitMembershipAnnualProductId,
            'org.example.course.one',
            'org.example.offer.one',
            'org.example.package.one',
          }),
        );
      },
    );

    test('legacy premium UI validation remains membership-only', () {
      final policy = authority.resolve(
        releasePosture: 'storekit_premium_ui_validation',
        membershipProductIds: approvedStoreKitMembershipProductIds,
      );

      expect(policy.mode, StoreKitProductDiscoveryMode.membershipOnly);
      expect(policy.canQueryProductDetails, isTrue);
      expect(
        policy.productIds,
        equals({
          storeKitMembershipMonthlyProductId,
          storeKitMembershipAnnualProductId,
        }),
      );
    });

    test('unknown postures fail closed instead of querying products', () {
      final policy = authority.resolve(
        releasePosture: 'storekit_partial_review',
        membershipProductIds: approvedStoreKitMembershipProductIds,
      );

      expect(policy.mode, StoreKitProductDiscoveryMode.failClosed);
      expect(policy.canQueryProductDetails, isFalse);
      expect(policy.productIds, isEmpty);
      expect(
        policy.failureReason,
        'storekit_discovery_unknown_release_posture',
      );
    });
  });
}
