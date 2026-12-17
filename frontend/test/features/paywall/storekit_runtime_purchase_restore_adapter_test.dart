import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_purchase_restore_adapter.dart';

void main() {
  group('StoreKit runtime purchase/restore adapter', () {
    test('captures mock purchase event through canonical runtime adapter', () {
      final result = const StoreKitRuntimePurchaseRestoreAdapter()
          .capturePurchaseEvent(_purchaseEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.localDeduplicationKey, 'purchase-tx-1');
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
      _expectEvidenceOnly(result);
    });

    test('captures mock restore event through canonical plugin bridge', () {
      final result = const StoreKitRuntimePurchaseRestoreAdapter()
          .captureRestoreEvent(_restoreEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.restore,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.restored,
      );
      expect(result.envelope.localDeduplicationKey, 'restore-original-1');
      expect(
        result.envelope.safeDisplayStatus,
        'restore_pending_backend_verification',
      );
      _expectEvidenceOnly(result);
    });

    test('captures purchase batches as evidence only', () {
      final results =
          const StoreKitRuntimePurchaseRestoreAdapter().capturePurchaseEvents([
            _purchaseEvent(
              localCorrelationId: 'purchase-a',
              providerTransactionId: 'purchase-tx-a',
            ),
            _purchaseEvent(
              localCorrelationId: 'purchase-b',
              providerTransactionId: null,
              providerOriginalTransactionId: null,
              status: StoreKitPurchaseStatus.pending,
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'purchase-tx-a');
      expect(results.last.envelope.localDeduplicationKey, 'purchase-b');
      expect(results.last.envelope.safeDisplayStatus, 'purchase_pending');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('captures restore batches as evidence only', () {
      final results =
          const StoreKitRuntimePurchaseRestoreAdapter().captureRestoreEvents([
            _restoreEvent(
              localCorrelationId: 'restore-a',
              providerTransactionId: 'restore-tx-a',
              providerOriginalTransactionId: null,
            ),
            _restoreEvent(
              localCorrelationId: 'restore-b',
              providerTransactionId: null,
              providerOriginalTransactionId: null,
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'restore-tx-a');
      expect(results.last.envelope.localDeduplicationKey, 'restore-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime purchase/restore adapter guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_purchase_restore_adapter.dart',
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
        'lib/features/paywall/application/storekit_runtime_purchase_restore_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 22);

MockPurchaseEvent _purchaseEvent({
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'purchase-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'purchase-tx-1',
  String? providerOriginalTransactionId = 'purchase-original-1',
  String? errorCode,
}) {
  return MockPurchaseEvent(
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'purchase-evidence',
    rawPayloadReference: 'purchase-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
    errorCode: errorCode,
  );
}

MockRestoreEvent _restoreEvent({
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.restored,
  String localCorrelationId = 'restore-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId,
  String? providerOriginalTransactionId = 'restore-original-1',
  String? errorCode,
}) {
  return MockRestoreEvent(
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'restore-evidence',
    rawPayloadReference: 'restore-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'restore-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
    errorCode: errorCode,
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
