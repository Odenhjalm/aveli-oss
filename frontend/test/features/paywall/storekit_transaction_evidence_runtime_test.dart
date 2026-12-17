import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_transaction_evidence_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_transaction_evidence_runtime.dart';

void main() {
  group('StoreKit transaction evidence runtime', () {
    test('captures one injected transaction event as evidence only', () {
      final result = const StoreKitTransactionEvidenceRuntime().capture(
        _event(),
      );

      expect(result.hasEvidence, isTrue);
      expect(result.results, hasLength(1));
      expect(
        result.results.single.envelope.attempt.productKey,
        'membership:month',
      );
      expect(
        result.results.single.envelope.observation.providerTransactionId,
        'tx-1',
      );
      expect(
        result.results.single.envelope.safeDisplayStatus,
        'pending_backend_verification',
      );
      _expectRuntimeEvidenceOnly(result);
      _expectWrapperEvidenceOnly(result.results.single);
    });

    test('captures injected observer event without subscription authority', () {
      final result = const StoreKitTransactionEvidenceRuntime().capture(
        _event(
          source: StoreKitEvidenceSource.observer,
          status: StoreKitPurchaseStatus.pending,
          providerTransactionId: null,
          providerOriginalTransactionId: 'observer-original',
        ),
      );

      expect(
        result.results.single.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(
        result.results.single.envelope.localDeduplicationKey,
        'observer-original',
      );
      _expectRuntimeEvidenceOnly(result);
      _expectWrapperEvidenceOnly(result.results.single);
    });

    test('captures batches and empty batches without backend handoff', () {
      const runtime = StoreKitTransactionEvidenceRuntime();

      final populated = runtime.captureAll([
        _event(localCorrelationId: 'corr-a', providerTransactionId: 'tx-a'),
        _event(
          localCorrelationId: 'corr-b',
          providerTransactionId: 'tx-b',
          status: StoreKitPurchaseStatus.canceled,
        ),
      ]);
      final empty = runtime.captureAll(const []);

      expect(populated.results, hasLength(2));
      expect(populated.results.first.envelope.localDeduplicationKey, 'tx-a');
      expect(
        populated.results.last.envelope.safeDisplayStatus,
        'purchase_canceled',
      );
      expect(empty.results, isEmpty);
      expect(empty.hasEvidence, isFalse);
      _expectRuntimeEvidenceOnly(populated);
      _expectRuntimeEvidenceOnly(empty);
    });
  });

  group('StoreKit transaction evidence runtime guards', () {
    test('implementation has no plugin runtime or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_transaction_evidence_runtime.dart',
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
        'lib/features/paywall/application/storekit_transaction_evidence_runtime.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 18);

StoreKitTransactionEvent _event({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'corr-1',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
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
  );
}

void _expectRuntimeEvidenceOnly(
  StoreKitTransactionEvidenceRuntimeResult result,
) {
  expect(result.canSubmitToBackend, isFalse);
  expect(result.entitlementMutated, isFalse);
  expect(result.settlementAttempted, isFalse);
}

void _expectWrapperEvidenceOnly(StoreKitEvidenceWrapperResult result) {
  expect(result.canSubmitToBackend, isFalse);
  expect(result.entitlementMutated, isFalse);
  expect(result.settlementAttempted, isFalse);
  expect(result.envelope.canSubmitToBackend, isFalse);
  expect(result.envelope.entitlementMutated, isFalse);
  expect(result.envelope.settlementAttempted, isFalse);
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
