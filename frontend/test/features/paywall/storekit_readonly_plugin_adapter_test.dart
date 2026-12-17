import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_readonly_plugin_adapter.dart';

void main() {
  group('StoreKit read-only plugin adapter', () {
    test('maps injected product details into canonical evidence objects', () {
      final result = const StoreKitReadOnlyPluginAdapter()
          .captureProductDetails(_input());

      expect(result.envelope.attempt, isA<NativePurchaseAttempt>());
      expect(result.envelope, isA<NativePurchaseEvidenceEnvelope>());
      expect(result.recoveryRecord, isA<NativePurchaseRecoveryRecord>());
      expect(result.envelope.attempt.productKey, 'membership:month');
      expect(result.envelope.attempt.providerProductId, 'ios.membership.month');
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.purchaseRequested,
      );
      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(result.envelope.localDeduplicationKey, 'readonly-product-corr');
      _expectEvidenceOnly(result);
    });

    test('maps injected product detail lists without authority', () {
      final results =
          const StoreKitReadOnlyPluginAdapter().captureProductDetailsList([
            _input(
              productKey: 'membership:month',
              localCorrelationId: 'readonly-a',
              productId: 'ios.membership.month',
            ),
            _input(
              productKey: 'course:course-1:purchase',
              localCorrelationId: 'readonly-b',
              productId: 'ios.course.course1',
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'readonly-a');
      expect(
        results.last.envelope.attempt.productKey,
        'course:course-1:purchase',
      );
      expect(
        results.last.envelope.attempt.providerProductId,
        'ios.course.course1',
      );
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('plugin product identifiers remain evidence only', () {
      final result = const StoreKitReadOnlyPluginAdapter()
          .captureProductDetails(
            _input(
              productKey: 'membership:year',
              productId: 'ios.membership.year',
            ),
          );

      expect(result.envelope.attempt.providerProductId, 'ios.membership.year');
      expect(
        result.envelope.observation.providerProductId,
        'ios.membership.year',
      );
      expect(result.canSubmitToBackend, isFalse);
      expect(result.entitlementMutated, isFalse);
      expect(result.settlementAttempted, isFalse);
    });
  });

  group('StoreKit read-only plugin adapter guards', () {
    test('implementation uses plugin metadata type without runtime calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_readonly_plugin_adapter.dart',
      );

      expect(source, contains('package:in_app_purchase/in_app_purchase.dart'));
      expect(source, contains('ProductDetails'));
      expect(source, isNot(contains('queryProductDetails')));
      expect(source, isNot(contains('InAppPurchase.instance')));
      expect(source, isNot(contains('buyConsumable')));
      expect(source, isNot(contains('buyNonConsumable')));
      expect(source, isNot(contains('restorePurchases')));
      expect(source, isNot(contains('purchaseStream')));
      expect(source, isNot(contains('PurchaseDetails')));
      expect(source, isNot(contains('MethodChannel')));
      expect(source, isNot(contains('EventChannel')));
      expect(source, isNot(contains('/api/native-payments/apple/verify')));
      expect(source, isNot(contains('/api/native-payments/apple/restore')));
      expect(source, isNot(contains('/api/native-payments/google/verify')));
      expect(source, isNot(contains('/api/native-payments/google/restore')));
      expect(source, isNot(contains('/api/native-payments/status')));
      expect(source, isNot(contains('/api/native-payments/reconcile')));
    });

    test('implementation has no access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_readonly_plugin_adapter.dart',
      );

      const forbiddenTokens = [
        'hasAccess',
        'isEntitled',
        'membershipActive',
        'courseAccessGranted',
        'canEnterApp',
        'isSettled',
        'paymentRecorded',
        'grantAccess',
        'grantCourseAccess',
        'createCourseEnrollment',
        'upsertMembership',
        'projectMembership',
        'projectEnrollment',
      ];

      for (final token in forbiddenTokens) {
        expect(source, isNot(contains(token)), reason: 'contains $token');
      }
    });
  });
}

final _observedAt = DateTime.utc(2026, 5, 15, 23, 45);

StoreKitReadOnlyPluginProductInput _input({
  String productKey = 'membership:month',
  String localCorrelationId = 'readonly-product-corr',
  String productId = 'ios.membership.month',
}) {
  return StoreKitReadOnlyPluginProductInput(
    productDetails: ProductDetails(
      id: productId,
      title: 'Monthly Membership',
      description: 'Aveli monthly plan',
      price: r'$9.99',
      rawPrice: 9.99,
      currencyCode: 'USD',
    ),
    productKey: productKey,
    localCorrelationId: localCorrelationId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    purchaseContextId: 'readonly-product-context',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

void _expectEvidenceOnly(StoreKitEvidenceWrapperResult result) {
  expect(result.canSubmitToBackend, isFalse);
  expect(result.entitlementMutated, isFalse);
  expect(result.settlementAttempted, isFalse);
  expect(result.envelope.canSubmitToBackend, isFalse);
  expect(result.envelope.entitlementMutated, isFalse);
  expect(result.envelope.settlementAttempted, isFalse);
  expect(result.envelope.observation.entitlementMutated, isFalse);
  expect(result.envelope.observation.settlementAttempted, isFalse);
  expect(result.recoveryRecord.entitlementMutated, isFalse);
  expect(result.recoveryRecord.settlementAttempted, isFalse);
}

String _readFrontendSource(String frontendRelativePath) {
  return _readRepoSource('frontend/$frontendRelativePath');
}

String _readRepoSource(String repoRelativePath) {
  final file = File('../$repoRelativePath');
  if (!file.existsSync()) {
    throw StateError('Missing source file: $repoRelativePath');
  }
  return file.readAsStringSync();
}
