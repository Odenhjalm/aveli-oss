import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';

void main() {
  group('StoreKit evidence wrapper', () {
    test('captures a provider event as evidence only', () {
      final result = const StoreKitEvidenceWrapper().capture(_event());
      final envelope = result.envelope;
      final observation = envelope.observation;

      expect(envelope.attempt.localCorrelationId, 'corr-1');
      expect(envelope.attempt.productKey, 'membership:month');
      expect(envelope.attempt.providerProductId, 'ios.membership.month');
      expect(observation.provider, StoreKitEvidenceProvider.appleIap);
      expect(observation.platform, StoreKitEvidencePlatform.ios);
      expect(observation.source, StoreKitEvidenceSource.purchase);
      expect(observation.status, StoreKitPurchaseStatus.success);
      expect(observation.providerTransactionId, 'tx-1');
      expect(observation.providerOriginalTransactionId, 'original-tx-1');
      expect(observation.verificationPayload, 'signed-evidence');
      expect(
        observation.transactionEnvironment,
        StoreKitTransactionEnvironment.sandbox,
      );
      expect(envelope.localDeduplicationKey, 'tx-1');
      expect(envelope.safeDisplayStatus, 'pending_backend_verification');
    });

    test('keeps authority flags false on success', () {
      final result = const StoreKitEvidenceWrapper().capture(_event());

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
    });

    test('restore event is captured as restore evidence only', () {
      final result = const StoreKitEvidenceWrapper().capture(
        _event(
          source: StoreKitEvidenceSource.restore,
          status: StoreKitPurchaseStatus.restored,
          localCorrelationId: 'restore-corr',
          providerTransactionId: 'restore-tx',
        ),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.restore,
      );
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.restored,
      );
      expect(
        result.envelope.safeDisplayStatus,
        'restore_pending_backend_verification',
      );
      expect(result.envelope.canSubmitToBackend, isFalse);
    });

    test('observer event is captured without side effects', () {
      final result = const StoreKitEvidenceWrapper().capture(
        _event(
          source: StoreKitEvidenceSource.observer,
          status: StoreKitPurchaseStatus.pending,
          localCorrelationId: 'observer-corr',
          providerTransactionId: null,
          providerOriginalTransactionId: 'original-observer-tx',
        ),
      );

      expect(
        result.envelope.observation.source,
        StoreKitEvidenceSource.observer,
      );
      expect(result.envelope.safeDisplayStatus, 'purchase_pending');
      expect(result.envelope.localDeduplicationKey, 'original-observer-tx');
      expect(result.canSubmitToBackend, isFalse);
      expect(result.entitlementMutated, isFalse);
      expect(result.settlementAttempted, isFalse);
    });

    test(
      'captures batches without activating listeners or backend handoff',
      () {
        final results = const StoreKitEvidenceWrapper().captureAll([
          _event(localCorrelationId: 'corr-a', providerTransactionId: 'tx-a'),
          _event(
            localCorrelationId: 'corr-b',
            providerTransactionId: 'tx-b',
            status: StoreKitPurchaseStatus.canceled,
          ),
        ]).toList();

        expect(results, hasLength(2));
        expect(results[0].envelope.localDeduplicationKey, 'tx-a');
        expect(results[1].envelope.safeDisplayStatus, 'purchase_canceled');
        for (final result in results) {
          expect(result.canSubmitToBackend, isFalse);
          expect(result.entitlementMutated, isFalse);
          expect(result.settlementAttempted, isFalse);
        }
      },
    );
  });

  group('StoreKit evidence wrapper guards', () {
    test(
      'implementation source has no plugin runtime imports or route calls',
      () {
        final source = _readFrontendSource(
          'lib/features/paywall/application/storekit_evidence_wrapper.dart',
        );
        final importLines = source
            .split('\n')
            .where((line) => line.trimLeft().startsWith('import '))
            .join('\n');

        expect(importLines, isNot(contains('in_app_purchase')));
        expect(importLines, isNot(contains('MethodChannel')));
        expect(importLines, isNot(contains('EventChannel')));
        expect(source, isNot(contains('InAppPurchase.instance')));
        expect(source, isNot(contains('queryProductDetails')));
        expect(source, isNot(contains('buyConsumable')));
        expect(source, isNot(contains('buyNonConsumable')));
        expect(source, isNot(contains('restorePurchases')));
        expect(source, isNot(contains('purchaseStream')));
        expect(source, isNot(contains('/api/native-payments/apple/verify')));
        expect(source, isNot(contains('/api/native-payments/apple/restore')));
        expect(source, isNot(contains('/api/native-payments/status')));
        expect(source, isNot(contains('/api/native-payments/reconcile')));
      },
    );

    test('implementation source has no access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 12);

StoreKitEvidenceEvent _event({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'corr-1',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
}) {
  return StoreKitEvidenceEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 4)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'signed-evidence',
    rawPayloadReference: 'local-ref',
    transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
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
