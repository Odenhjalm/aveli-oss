import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_transaction_evidence_adapter.dart';

void main() {
  group('StoreKit transaction evidence adapter', () {
    test('captures transaction success as evidence only', () {
      final result = const StoreKitTransactionEvidenceAdapter().capture(
        _event(),
      );

      expect(result.envelope.attempt.localCorrelationId, 'corr-1');
      expect(result.envelope.attempt.productKey, 'membership:month');
      expect(result.envelope.attempt.providerProductId, 'ios.membership.month');
      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.purchase,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.success,
      );
      expect(result.envelope.observation.providerTransactionId, 'tx-1');
      expect(
        result.envelope.observation.providerOriginalTransactionId,
        'original-tx-1',
      );
      expect(
        result.envelope.observation.verificationPayload,
        'signed-transaction-evidence',
      );
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
      _expectEvidenceOnly(result);
    });

    test('captures observer-shaped transaction event without authority', () {
      final result = const StoreKitTransactionEvidenceAdapter().capture(
        _event(
          source: StoreKitEvidenceSource.observer,
          status: StoreKitPurchaseStatus.pending,
          localCorrelationId: 'observer-corr',
          providerTransactionId: null,
          providerOriginalTransactionId: 'observer-original',
        ),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(result.envelope.safeDisplayStatus, 'purchase_pending');
      expect(result.envelope.localDeduplicationKey, 'observer-original');
      _expectEvidenceOnly(result);
    });

    test('captures failed transaction evidence without backend handoff', () {
      final result = const StoreKitTransactionEvidenceAdapter().capture(
        _event(
          status: StoreKitPurchaseStatus.failed,
          providerTransactionId: 'failed-tx',
          errorCode: 'provider_failed',
        ),
      );

      expect(result.envelope.observation.status, StoreKitPurchaseStatus.failed);
      expect(result.envelope.observation.errorCode, 'provider_failed');
      expect(result.envelope.safeDisplayStatus, 'purchase_failed');
      _expectEvidenceOnly(result);
    });

    test('deduplicates by transaction then original then correlation', () {
      const adapter = StoreKitTransactionEvidenceAdapter();

      expect(adapter.capture(_event()).envelope.localDeduplicationKey, 'tx-1');
      expect(
        adapter
            .capture(
              _event(
                providerTransactionId: null,
                providerOriginalTransactionId: 'original-only',
              ),
            )
            .envelope
            .localDeduplicationKey,
        'original-only',
      );
      expect(
        adapter
            .capture(
              _event(
                localCorrelationId: 'corr-only',
                providerTransactionId: null,
                providerOriginalTransactionId: null,
              ),
            )
            .envelope
            .localDeduplicationKey,
        'corr-only',
      );
    });

    test('captures batches without mutable authority state', () {
      final results = const StoreKitTransactionEvidenceAdapter().captureAll([
        _event(localCorrelationId: 'batch-a', providerTransactionId: 'tx-a'),
        _event(
          localCorrelationId: 'batch-b',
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

  group('StoreKit transaction evidence adapter guards', () {
    test('implementation has no plugin runtime or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_transaction_evidence_adapter.dart',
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
        'lib/features/paywall/application/storekit_transaction_evidence_adapter.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 17);

StoreKitTransactionEvent _event({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'corr-1',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
  String? errorCode,
}) {
  return StoreKitTransactionEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 2)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'signed-transaction-evidence',
    rawPayloadReference: 'transaction-ref',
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
