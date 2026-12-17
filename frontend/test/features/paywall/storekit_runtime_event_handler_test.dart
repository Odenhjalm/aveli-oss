import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_event_handler.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_purchase_restore_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_reconciliation_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit runtime event handler', () {
    test('captures product event through canonical evidence path', () {
      final result = const StoreKitRuntimeEventHandler()
          .captureRuntimeProductEvent(_productEvent());

      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.purchaseRequested,
      );
      expect(result.envelope.localDeduplicationKey, 'product-corr');
      _expectEvidenceOnly(result);
    });

    test('captures transaction event through canonical evidence path', () {
      final result = const StoreKitRuntimeEventHandler()
          .captureRuntimeTransactionEvent(_transactionEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(result.envelope.localDeduplicationKey, 'transaction-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures purchase event through reconciliation adapter', () {
      final result = const StoreKitRuntimeEventHandler()
          .captureRuntimePurchaseEvent(_purchaseEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(result.envelope.localDeduplicationKey, 'purchase-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures restore event through reconciliation adapter', () {
      final result = const StoreKitRuntimeEventHandler()
          .captureRuntimeRestoreEvent(_restoreEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.restore,
      );
      expect(result.envelope.localDeduplicationKey, 'restore-original-1');
      _expectEvidenceOnly(result);
    });

    test('captures listener event through reconciliation adapter', () {
      final result = const StoreKitRuntimeEventHandler()
          .captureRuntimeListenerEvent(_listenerEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(result.envelope.localDeduplicationKey, 'listener-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures plugin event through reconciliation adapter', () {
      final result = const StoreKitRuntimeEventHandler().capturePluginEvent(
        _pluginEvent(),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(result.envelope.localDeduplicationKey, 'plugin-original-1');
      _expectEvidenceOnly(result);
    });
  });

  group('StoreKit runtime event handler guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_handler.dart',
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
        'lib/features/paywall/application/storekit_runtime_event_handler.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16);

MockProductEvent _productEvent() {
  return MockProductEvent(
    localCorrelationId: 'product-corr',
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

MockTransactionEvent _transactionEvent() {
  return MockTransactionEvent(
    source: StoreKitEvidenceSource.purchase,
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: 'transaction-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: 'transaction-tx-1',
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

MockPurchaseEvent _purchaseEvent() {
  return MockPurchaseEvent(
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: 'purchase-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: 'purchase-tx-1',
    providerOriginalTransactionId: 'purchase-original-1',
    verificationPayload: 'purchase-evidence',
    rawPayloadReference: 'purchase-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockRestoreEvent _restoreEvent() {
  return MockRestoreEvent(
    status: StoreKitPurchaseStatus.restored,
    localCorrelationId: 'restore-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerOriginalTransactionId: 'restore-original-1',
    verificationPayload: 'restore-evidence',
    rawPayloadReference: 'restore-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'restore-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockListenerEvent _listenerEvent() {
  return MockListenerEvent(
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: 'listener-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: 'listener-tx-1',
    providerOriginalTransactionId: 'listener-original-1',
    verificationPayload: 'listener-evidence',
    rawPayloadReference: 'listener-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'listener-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockPluginEvent _pluginEvent() {
  return MockPluginEvent(
    source: StoreKitEvidenceSource.observer,
    status: StoreKitPurchaseStatus.pending,
    localCorrelationId: 'plugin-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerOriginalTransactionId: 'plugin-original-1',
    verificationPayload: 'plugin-evidence',
    rawPayloadReference: 'plugin-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'plugin-context-1',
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
