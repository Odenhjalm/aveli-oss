import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_listener_adapter.dart';

void main() {
  group('StoreKit runtime listener adapter', () {
    test('maps injected listener event into evidence only', () {
      final result = const StoreKitRuntimeListenerAdapter()
          .captureListenerEvent(_listenerEvent());

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.observation.providerTransactionId, 'tx-1');
      expect(result.envelope.localDeduplicationKey, 'tx-1');
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
      _expectEvidenceOnly(result);
    });

    test('maps injected plugin-shaped event into evidence only', () {
      final result = const StoreKitRuntimeListenerAdapter().capturePluginEvent(
        _pluginEvent(
          source: StoreKitEvidenceSource.purchase,
          status: StoreKitPurchaseStatus.pending,
          providerTransactionId: null,
          providerOriginalTransactionId: 'plugin-original',
        ),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.pending,
      );
      expect(result.envelope.localDeduplicationKey, 'plugin-original');
      expect(result.envelope.safeDisplayStatus, 'purchase_pending');
      _expectEvidenceOnly(result);
    });

    test('maps listener batches without subscription authority', () {
      final results =
          const StoreKitRuntimeListenerAdapter().captureListenerEvents([
            _listenerEvent(
              localCorrelationId: 'listener-a',
              providerTransactionId: 'listener-tx-a',
            ),
            _listenerEvent(
              localCorrelationId: 'listener-b',
              providerTransactionId: 'listener-tx-b',
              status: StoreKitPurchaseStatus.failed,
              errorCode: 'provider_failed',
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'listener-tx-a');
      expect(results.last.envelope.safeDisplayStatus, 'purchase_failed');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });

    test('maps plugin batches without backend handoff', () {
      final results =
          const StoreKitRuntimeListenerAdapter().capturePluginEvents([
            _pluginEvent(
              localCorrelationId: 'plugin-a',
              providerTransactionId: 'tx-a',
            ),
            _pluginEvent(
              localCorrelationId: 'plugin-b',
              providerTransactionId: 'tx-b',
              status: StoreKitPurchaseStatus.canceled,
            ),
          ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'tx-a');
      expect(results.last.envelope.safeDisplayStatus, 'purchase_canceled');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime listener adapter guards', () {
    test('implementation has no plugin runtime or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_listener_adapter.dart',
      );

      expect(source, isNot(contains('package:in_app_purchase')));
      expect(source, isNot(contains('queryProductDetails')));
      expect(source, isNot(contains('ProductDetails')));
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

    test('implementation has no authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_listener_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 19);

StoreKitListenerEvent _listenerEvent({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.observer,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'listener-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
  String? errorCode,
}) {
  return StoreKitListenerEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 3)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'listener-evidence',
    rawPayloadReference: 'listener-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
    errorCode: errorCode,
  );
}

StoreKitPluginEvent _pluginEvent({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.observer,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'plugin-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'plugin-tx-1',
  String? providerOriginalTransactionId = 'plugin-original-tx-1',
  String? errorCode,
}) {
  return StoreKitPluginEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 3)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'plugin-evidence',
    rawPayloadReference: 'plugin-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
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
