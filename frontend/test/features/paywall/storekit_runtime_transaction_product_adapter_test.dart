import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit runtime transaction/product adapter', () {
    test('captures product event as request evidence only', () {
      final result = const StoreKitRuntimeTransactionProductAdapter()
          .captureProductEvent(_productEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.purchaseRequested,
      );
      expect(result.envelope.attempt, isA<NativePurchaseAttempt>());
      expect(result.envelope, isA<NativePurchaseEvidenceEnvelope>());
      expect(result.recoveryRecord, isA<NativePurchaseRecoveryRecord>());
      expect(result.envelope.localDeduplicationKey, 'product-corr');
      _expectEvidenceOnly(result);
    });

    test('captures purchase transaction through reconciliation adapter', () {
      final result = const StoreKitRuntimeTransactionProductAdapter()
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

    test('captures restore transaction through reconciliation adapter', () {
      final result = const StoreKitRuntimeTransactionProductAdapter()
          .captureTransactionEvent(
            _transactionEvent(
              source: StoreKitEvidenceSource.restore,
              status: StoreKitPurchaseStatus.success,
              providerTransactionId: null,
              providerOriginalTransactionId: 'restore-original-1',
            ),
          );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.restore,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.restored,
      );
      expect(result.envelope.localDeduplicationKey, 'restore-original-1');
      _expectEvidenceOnly(result);
    });

    test('captures observer transaction through reconciliation adapter', () {
      final result = const StoreKitRuntimeTransactionProductAdapter()
          .captureTransactionEvent(
            _transactionEvent(
              source: StoreKitEvidenceSource.observer,
              status: StoreKitPurchaseStatus.pending,
              providerTransactionId: null,
              providerOriginalTransactionId: 'observer-original-1',
            ),
          );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.pending,
      );
      expect(result.envelope.localDeduplicationKey, 'observer-original-1');
      _expectEvidenceOnly(result);
    });

    test('captures product and transaction batches as evidence only', () {
      final adapter = const StoreKitRuntimeTransactionProductAdapter();

      final products = adapter.captureProductEvents([
        _productEvent(localCorrelationId: 'product-a'),
        _productEvent(localCorrelationId: 'product-b'),
      ]).toList();
      final transactions = adapter.captureTransactionEvents([
        _transactionEvent(providerTransactionId: 'transaction-a'),
        _transactionEvent(providerTransactionId: 'transaction-b'),
      ]).toList();

      expect(products, hasLength(2));
      expect(transactions, hasLength(2));
      expect(products.first.envelope.localDeduplicationKey, 'product-a');
      expect(transactions.last.envelope.localDeduplicationKey, 'transaction-b');
      for (final result in [...products, ...transactions]) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime transaction/product adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_transaction_product_adapter.dart',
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

    test('implementation has no authority or duplicate adapter tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_transaction_product_adapter.dart',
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
        'StoreKitRuntimeEvidencePluginAdapter',
        'StoreKitRuntimePluginEvent',
      ];

      for (final token in forbiddenTokens) {
        expect(source, isNot(contains(token)), reason: 'contains $token');
      }
    });
  });
}

final _observedAt = DateTime.utc(2026, 5, 15, 23, 30);

MockProductEvent _productEvent({
  String localCorrelationId = 'product-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
}) {
  return MockProductEvent(
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    purchaseContextId: 'product-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockTransactionEvent _transactionEvent({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'transaction-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'transaction-tx-1',
  String? providerOriginalTransactionId = 'transaction-original-1',
}) {
  return MockTransactionEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'transaction-evidence',
    rawPayloadReference: 'transaction-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'transaction-context-1',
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
