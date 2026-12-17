import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_event_plugin_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_reconciliation_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_transaction_product_adapter.dart';

void main() {
  group('StoreKit runtime event plugin adapter', () {
    test('captures runtime event through plugin bridge path', () {
      final result = const StoreKitRuntimeEventPluginAdapter()
          .captureRuntimeEvent(_runtimeEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.localDeduplicationKey, 'runtime-tx-1');
      _expectEvidenceOnly(result);
    });

    test('captures runtime event batches without authority', () {
      final results =
          const StoreKitRuntimeEventPluginAdapter().captureRuntimeEvents([
            _runtimeEvent(
              localCorrelationId: 'runtime-a',
              providerTransactionId: 'runtime-tx-a',
            ),
            _runtimeEvent(
              localCorrelationId: 'runtime-b',
              providerTransactionId: null,
              providerOriginalTransactionId: 'runtime-original-b',
              status: StoreKitPurchaseStatus.pending,
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'runtime-tx-a');
      expect(results.last.envelope.localDeduplicationKey, 'runtime-original-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('captures plugin event through plugin bridge path', () {
      final result = const StoreKitRuntimeEventPluginAdapter()
          .capturePluginEvent(_pluginEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.pending,
      );
      expect(result.envelope.localDeduplicationKey, 'plugin-original-1');
      _expectEvidenceOnly(result);
    });

    test('captures plugin event batches without authority', () {
      final results =
          const StoreKitRuntimeEventPluginAdapter().capturePluginEvents([
            _pluginEvent(
              localCorrelationId: 'plugin-a',
              providerTransactionId: 'plugin-tx-a',
              providerOriginalTransactionId: null,
            ),
            _pluginEvent(
              localCorrelationId: 'plugin-b',
              providerTransactionId: null,
              providerOriginalTransactionId: null,
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'plugin-tx-a');
      expect(results.last.envelope.localDeduplicationKey, 'plugin-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime event plugin adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_plugin_adapter.dart',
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
        'lib/features/paywall/application/storekit_runtime_event_plugin_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 16, 2);

MockTransactionEvent _runtimeEvent({
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'runtime-corr',
  String? providerTransactionId = 'runtime-tx-1',
  String? providerOriginalTransactionId = 'runtime-original-1',
}) {
  return MockTransactionEvent(
    source: StoreKitEvidenceSource.purchase,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'runtime-evidence',
    rawPayloadReference: 'runtime-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'runtime-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

MockPluginEvent _pluginEvent({
  String localCorrelationId = 'plugin-corr',
  String? providerTransactionId,
  String? providerOriginalTransactionId = 'plugin-original-1',
}) {
  return MockPluginEvent(
    source: StoreKitEvidenceSource.observer,
    status: StoreKitPurchaseStatus.pending,
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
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
