import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_aggregation_bridging_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_reconciliation_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit runtime aggregation bridging adapter', () {
    test('captures transaction events through canonical bridge path', () {
      final result = const StoreKitRuntimeAggregationBridgingAdapter()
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

    test('captures plugin events through canonical bridge path', () {
      final result = const StoreKitRuntimeAggregationBridgingAdapter()
          .capturePluginEvent(_pluginEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.restore,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.restored,
      );
      expect(result.envelope.localDeduplicationKey, 'plugin-tx-1');
      _expectEvidenceOnly(result);
    });

    test(
      'captures listener events as observer transaction-shaped evidence',
      () {
        final result = const StoreKitRuntimeAggregationBridgingAdapter()
            .captureListenerEvent(_listenerEvent());

        expect(
          result.envelope.observation.source,
          StoreKitEvidenceSource.observer,
        );
        expect(
          result.envelope.observation.status,
          StoreKitPurchaseStatus.pending,
        );
        expect(result.envelope.localDeduplicationKey, 'listener-tx-1');
        _expectEvidenceOnly(result);
      },
    );

    test(
      'captures product events as purchase-requested transaction evidence',
      () {
        final result = const StoreKitRuntimeAggregationBridgingAdapter()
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
      },
    );

    test('captures mixed aggregation events without authority', () {
      final results =
          const StoreKitRuntimeAggregationBridgingAdapter().captureEvents([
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

      expect(results, hasLength(4));
      expect(results[0].envelope.localDeduplicationKey, 'transaction-a');
      expect(results[1].envelope.localDeduplicationKey, 'plugin-a');
      expect(results[2].envelope.localDeduplicationKey, 'listener-a');
      expect(results[3].envelope.localDeduplicationKey, 'product-a');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('captures typed batches without authority', () {
      final adapter = const StoreKitRuntimeAggregationBridgingAdapter();
      final results = [
        ...adapter.captureTransactionEvents([
          _transactionEvent(providerTransactionId: 'transaction-b'),
        ]),
        ...adapter.capturePluginEvents([
          _pluginEvent(providerTransactionId: 'plugin-b'),
        ]),
        ...adapter.captureListenerEvents([
          _listenerEvent(providerTransactionId: 'listener-b'),
        ]),
        ...adapter.captureProductEvents([
          _productEvent(localCorrelationId: 'product-b'),
        ]),
      ];

      expect(results, hasLength(4));
      expect(results[0].envelope.localDeduplicationKey, 'transaction-b');
      expect(results[1].envelope.localDeduplicationKey, 'plugin-b');
      expect(results[2].envelope.localDeduplicationKey, 'listener-b');
      expect(results[3].envelope.localDeduplicationKey, 'product-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime aggregation bridging adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_aggregation_bridging_adapter.dart',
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
        'lib/features/paywall/application/storekit_runtime_aggregation_bridging_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16, 8);

MockTransactionEvent _transactionEvent({
  String providerTransactionId = 'transaction-tx-1',
}) {
  return MockTransactionEvent(
    source: StoreKitEvidenceSource.purchase,
    status: StoreKitPurchaseStatus.success,
    localCorrelationId: 'transaction-corr',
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

MockPluginEvent _pluginEvent({String providerTransactionId = 'plugin-tx-1'}) {
  return MockPluginEvent(
    source: StoreKitEvidenceSource.restore,
    status: StoreKitPurchaseStatus.restored,
    localCorrelationId: 'plugin-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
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
    status: StoreKitPurchaseStatus.pending,
    localCorrelationId: 'listener-corr',
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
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
