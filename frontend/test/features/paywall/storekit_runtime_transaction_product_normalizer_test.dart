import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_normalizer.dart';

void main() {
  group('StoreKit runtime transaction/product normalizer', () {
    test('captures transaction event through aggregation path', () {
      final result = const StoreKitRuntimeTransactionProductNormalizer()
          .captureTransactionEvent(_transactionEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.localDeduplicationKey, 'transaction-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures product event as transaction-shaped request evidence', () {
      final result = const StoreKitRuntimeTransactionProductNormalizer()
          .captureProductEvent(_productEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.purchaseRequested,
      );
      expect(result.envelope.localDeduplicationKey, 'product-corr');
      _expectEvidenceOnly(result);
    });

    test('captures mixed normalization events without authority', () {
      final results =
          const StoreKitRuntimeTransactionProductNormalizer().captureEvents([
            StoreKitRuntimeTransactionProductNormalizationEvent.transaction(
              _transactionEvent(),
            ),
            StoreKitRuntimeTransactionProductNormalizationEvent.product(
              _productEvent(localCorrelationId: 'product-b'),
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'transaction-tx-1');
      expect(results.last.envelope.localDeduplicationKey, 'product-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('captures transaction and product batches', () {
      final normalizer = const StoreKitRuntimeTransactionProductNormalizer();
      final transactionResults = normalizer.captureTransactionEvents([
        _transactionEvent(providerTransactionId: 'transaction-a'),
        _transactionEvent(providerTransactionId: 'transaction-b'),
      ]).toList();
      final productResults = normalizer.captureProductEvents([
        _productEvent(localCorrelationId: 'product-a'),
        _productEvent(localCorrelationId: 'product-b'),
      ]).toList();

      expect(transactionResults, hasLength(2));
      expect(productResults, hasLength(2));
      expect(
        transactionResults.last.envelope.localDeduplicationKey,
        'transaction-b',
      );
      expect(productResults.first.envelope.localDeduplicationKey, 'product-a');
      for (final result in [...transactionResults, ...productResults]) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime transaction/product normalizer guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_transaction_product_normalizer.dart',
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
        'lib/features/paywall/application/storekit_runtime_transaction_product_normalizer.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16, 5);

MockTransactionEvent _transactionEvent({
  String localCorrelationId = 'transaction-corr',
  String? providerTransactionId = 'transaction-tx-1',
}) {
  return MockTransactionEvent(
    source: StoreKitEvidenceSource.purchase,
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: 'transaction-original-1',
    verificationPayload: 'transaction-evidence',
    rawPayloadReference: 'transaction-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'transaction-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockProductEvent _productEvent({String localCorrelationId = 'product-corr'}) {
  return MockProductEvent(
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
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
