import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper_runtime.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_event_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_listener_adapter.dart';

void main() {
  group('StoreKit runtime event adapter', () {
    test('captures runtime event as evidence only', () {
      final result = const StoreKitRuntimeEventAdapter().captureRuntimeEvent(
        _runtimeEvent(),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.observation.providerTransactionId, 'tx-1');
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
      _expectEvidenceOnly(result);
    });

    test('captures plugin-shaped event as evidence only', () {
      final result = const StoreKitRuntimeEventAdapter().capturePluginEvent(
        _pluginEvent(
          source: StoreKitEvidenceSource.observer,
          status: StoreKitPurchaseStatus.pending,
          providerTransactionId: null,
          providerOriginalTransactionId: 'plugin-original',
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
      expect(result.envelope.localDeduplicationKey, 'plugin-original');
      expect(result.envelope.safeDisplayStatus, 'purchase_pending');
      _expectEvidenceOnly(result);
    });

    test('captures runtime event batches without authority', () {
      final results = const StoreKitRuntimeEventAdapter().captureRuntimeEvents([
        _runtimeEvent(
          localCorrelationId: 'runtime-a',
          providerTransactionId: 'tx-a',
        ),
        _runtimeEvent(
          localCorrelationId: 'runtime-b',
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

    test('captures plugin event batches without backend handoff', () {
      final results = const StoreKitRuntimeEventAdapter().capturePluginEvents([
        _pluginEvent(
          localCorrelationId: 'plugin-a',
          providerTransactionId: 'tx-a',
        ),
        _pluginEvent(
          localCorrelationId: 'plugin-b',
          providerTransactionId: 'tx-b',
          status: StoreKitPurchaseStatus.failed,
          errorCode: 'provider_failed',
        ),
      ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'tx-a');
      expect(results.last.envelope.safeDisplayStatus, 'purchase_failed');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime event adapter guards', () {
    test('implementation has no plugin runtime or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_adapter.dart',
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
        'lib/features/paywall/application/storekit_runtime_event_adapter.dart',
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

    test('legacy duplicate plugin adapter identifiers remain absent', () {
      final canonicalSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_adapter.dart',
      );
      final bridgeSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart',
      );

      for (final source in [canonicalSource, bridgeSource]) {
        expect(source, isNot(contains('StoreKitRuntimeEvidencePluginAdapter')));
        expect(source, isNot(contains('StoreKitRuntimePluginEvent')));
      }
    });
  });
}

final _observedAt = DateTime.utc(2026, 5, 15, 20);

StoreKitRuntimeEvent _runtimeEvent({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'runtime-corr',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
  String? errorCode,
}) {
  return StoreKitRuntimeEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'runtime-evidence',
    rawPayloadReference: 'runtime-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
    errorCode: errorCode,
  );
}

StoreKitPluginEvent _pluginEvent({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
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
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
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
