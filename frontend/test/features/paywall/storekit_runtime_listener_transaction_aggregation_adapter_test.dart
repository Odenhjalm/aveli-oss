import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_aggregation_bridging_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_listener_transaction_aggregation_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_reconciliation_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit listener/transaction aggregation adapter', () {
    test('captures transaction events through canonical aggregation path', () {
      final result =
          const StoreKitRuntimeListenerTransactionAggregationAdapter()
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

    test('captures plugin events without runtime authority', () {
      final result =
          const StoreKitRuntimeListenerTransactionAggregationAdapter()
              .capturePluginEvent(_pluginEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.pending,
      );
      expect(result.envelope.localDeduplicationKey, 'plugin-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures listener events as observer evidence only', () {
      final result =
          const StoreKitRuntimeListenerTransactionAggregationAdapter()
              .captureListenerEvent(_listenerEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.restored,
      );
      expect(result.envelope.localDeduplicationKey, 'listener-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures product events as purchase-request evidence only', () {
      final result =
          const StoreKitRuntimeListenerTransactionAggregationAdapter()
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

    test('dispatches mixed aggregation events and typed batches', () {
      final adapter =
          const StoreKitRuntimeListenerTransactionAggregationAdapter();
      final mixedResults = adapter.captureEvents([
        StoreKitRuntimeAggregationBridgeEvent.transaction(
          _transactionEvent(providerTransactionId: 'transaction-a'),
        ),
        StoreKitRuntimeAggregationBridgeEvent.plugin(
          _pluginEvent(providerTransactionId: 'plugin-a'),
        ),
        StoreKitRuntimeAggregationBridgeEvent.listener(
          _listenerEvent(providerTransactionId: 'listener-a'),
        ),
        StoreKitRuntimeAggregationBridgeEvent.product(
          _productEvent(localCorrelationId: 'product-a'),
        ),
      ]).toList();
      final transactionResults = adapter.captureTransactionEvents([
        _transactionEvent(providerTransactionId: 'transaction-b'),
      ]).toList();
      final pluginResults = adapter.capturePluginEvents([
        _pluginEvent(providerTransactionId: 'plugin-b'),
      ]).toList();
      final listenerResults = adapter.captureListenerEvents([
        _listenerEvent(providerTransactionId: 'listener-b'),
      ]).toList();
      final productResults = adapter.captureProductEvents([
        _productEvent(localCorrelationId: 'product-b'),
      ]).toList();

      expect(mixedResults, hasLength(4));
      expect(mixedResults[0].envelope.localDeduplicationKey, 'transaction-a');
      expect(mixedResults[1].envelope.localDeduplicationKey, 'plugin-a');
      expect(mixedResults[2].envelope.localDeduplicationKey, 'listener-a');
      expect(mixedResults[3].envelope.localDeduplicationKey, 'product-a');
      expect(
        transactionResults.single.envelope.localDeduplicationKey,
        'transaction-b',
      );
      expect(pluginResults.single.envelope.localDeduplicationKey, 'plugin-b');
      expect(
        listenerResults.single.envelope.localDeduplicationKey,
        'listener-b',
      );
      expect(productResults.single.envelope.localDeduplicationKey, 'product-b');
      for (final result in [
        ...mixedResults,
        ...transactionResults,
        ...pluginResults,
        ...listenerResults,
        ...productResults,
      ]) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit listener/transaction aggregation adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_listener_transaction_aggregation_adapter.dart',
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
        'lib/features/paywall/application/storekit_runtime_listener_transaction_aggregation_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16, 18);

MockTransactionEvent _transactionEvent({
  String providerTransactionId = 'transaction-tx-1',
}) {
  return MockTransactionEvent(
    source: StoreKitEvidenceSource.purchase,
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: 'transaction-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.product.month',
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

MockPluginEvent _pluginEvent({String providerTransactionId = 'plugin-tx-1'}) {
  return MockPluginEvent(
    source: StoreKitEvidenceSource.purchase,
    status: StoreKitPurchaseStatus.pending,
    localCorrelationId: 'plugin-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.product.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 3)),
    providerTransactionId: providerTransactionId,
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

MockListenerEvent _listenerEvent({
  String providerTransactionId = 'listener-tx-1',
}) {
  return MockListenerEvent(
    status: StoreKitPurchaseStatus.restored,
    localCorrelationId: 'listener-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.product.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 4)),
    providerTransactionId: providerTransactionId,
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

MockProductEvent _productEvent({String localCorrelationId = 'product-corr'}) {
  return MockProductEvent(
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.product.month',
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
