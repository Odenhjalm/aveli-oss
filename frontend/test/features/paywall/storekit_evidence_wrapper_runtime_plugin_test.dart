import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_listener_adapter.dart';

void main() {
  group('StoreKit runtime plugin event bridge', () {
    test(
      'captures plugin event through canonical adapter as evidence only',
      () {
        final result = const StoreKitPluginEventBridge().capturePluginEvent(
          _pluginEvent(),
        );

        expect(
          result.envelope.observation.source,
          StoreKitEvidenceSource.purchase,
        );
        expect(
          result.envelope.observation.status,
          StoreKitPurchaseStatus.success,
        );
        expect(result.envelope.localDeduplicationKey, 'plugin-tx-1');
        expect(
          result.envelope.safeDisplayStatus,
          'pending_backend_verification',
        );
        _expectEvidenceOnly(result);
      },
    );

    test('captures plugin batches without creating authority', () {
      final results = const StoreKitPluginEventBridge().capturePluginEvents([
        _pluginEvent(
          localCorrelationId: 'plugin-a',
          providerTransactionId: null,
          providerOriginalTransactionId: 'original-a',
        ),
        _pluginEvent(
          localCorrelationId: 'plugin-b',
          providerTransactionId: null,
          providerOriginalTransactionId: null,
          status: StoreKitPurchaseStatus.restored,
        ),
      ]).toList();

      expect(results, hasLength(2));
      expect(results.first.envelope.localDeduplicationKey, 'original-a');
      expect(results.last.envelope.localDeduplicationKey, 'plugin-b');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime plugin event bridge guards', () {
    test('implementation has no plugin API or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart',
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

    test(
      'implementation has no authority or legacy duplicate adapter tokens',
      () {
        final source = _readFrontendSource(
          'lib/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart',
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
      },
    );
  });
}

final _observedAt = DateTime.utc(2026, 5, 15, 21);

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
