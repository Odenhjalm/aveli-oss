import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_product_query_normalized_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit runtime product query normalized adapter', () {
    test('captures normalized product evidence through canonical bridge', () {
      final result = const StoreKitRuntimeProductQueryNormalizedAdapter()
          .captureProductEvent(_productEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.purchaseRequested,
      );
      expect(
        result.envelope.observation.providerProductId,
        'ios.product.month',
      );
      expect(result.envelope.attempt.providerProductId, 'ios.product.month');
      expect(result.envelope.localDeduplicationKey, 'product-corr');
      _expectEvidenceOnly(result);
    });

    test('captures multiple normalized product events without authority', () {
      final results = const StoreKitRuntimeProductQueryNormalizedAdapter()
          .captureProductEvents([
            _productEvent(localCorrelationId: 'product-a'),
            _productEvent(localCorrelationId: 'product-b'),
          ])
          .toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'product-a');
      expect(results.last.envelope.localDeduplicationKey, 'product-b');
      for (final result in results) {
        expect(
          result.envelope.observation.status,
          StoreKitPurchaseStatus.purchaseRequested,
        );
        _expectEvidenceOnly(result);
      }
    });

    test('normalization preserves product metadata as evidence only', () {
      final result = const StoreKitRuntimeProductQueryNormalizedAdapter()
          .captureProductEvent(
            _productEvent(
              localCorrelationId: 'product-normalized',
              providerProductId: 'ios.product.year',
            ),
          );

      expect(result.envelope.attempt.productKey, 'membership:month');
      expect(result.envelope.observation.productKey, 'membership:month');
      expect(result.envelope.observation.providerProductId, 'ios.product.year');
      expect(result.recoveryRecord.observation.productKey, 'membership:month');
      expect(result.envelope.localDeduplicationKey, 'product-normalized');
      _expectEvidenceOnly(result);
    });
  });

  group('StoreKit runtime product query normalized adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_normalized_adapter.dart',
      );

      const forbiddenTokens = [
        'package:in_app_purchase',
        'queryProductDetails',
        'ProductDetails',
        'InAppPurchase.instance',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'MethodChannel',
        'EventChannel',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
      ];

      for (final token in forbiddenTokens) {
        expect(source, isNot(contains(token)), reason: 'contains $token');
      }
    });

    test('implementation has no access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_normalized_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16, 14);

MockProductEvent _productEvent({
  String localCorrelationId = 'product-corr',
  String providerProductId = 'ios.product.month',
}) {
  return MockProductEvent(
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    purchaseContextId: 'product-context-1',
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
