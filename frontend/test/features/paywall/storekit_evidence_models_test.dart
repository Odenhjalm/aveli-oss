import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';

void main() {
  group('StoreKit evidence models', () {
    test(
      'purchase attempt captures product provider correlation evidence only',
      () {
        final attempt = _attempt();

        expect(attempt.localCorrelationId, 'corr-1');
        expect(attempt.productKey, 'membership:month');
        expect(attempt.providerProductId, 'ios.membership.month');
        expect(attempt.purchaseRequested, isTrue);
        expect(attempt.entitlementMutated, isFalse);
        expect(attempt.settlementAttempted, isFalse);
      },
    );

    test('success observation keeps authority flags false', () {
      final observation = StoreKitEvidenceObservation.purchaseObserved(
        attempt: _attempt(),
        status: StoreKitPurchaseStatus.success,
        observedAt: _observedAt,
        providerTransactionId: 'tx-1',
        providerOriginalTransactionId: 'original-tx-1',
        verificationPayload: 'signed-payload',
        transactionEnvironment: StoreKitTransactionEnvironment.sandbox,
      );
      final envelope = NativePurchaseEvidenceEnvelope(
        attempt: _attempt(),
        observation: observation,
      );

      expect(observation.entitlementMutated, isFalse);
      expect(observation.settlementAttempted, isFalse);
      expect(envelope.entitlementMutated, isFalse);
      expect(envelope.settlementAttempted, isFalse);
      expect(envelope.canSubmitToBackend, isFalse);
      expect(envelope.safeDisplayStatus, 'pending_backend_verification');
    });

    test('restored observation is evidence only and cannot submit', () {
      final observation = StoreKitEvidenceObservation.restored(
        localCorrelationId: 'restore-corr-1',
        productKey: 'course:course-1:purchase',
        providerProductId: 'ios.course.1',
        observedAt: _observedAt,
        providerTransactionId: 'restore-tx-1',
      );
      final envelope = NativePurchaseEvidenceEnvelope(
        attempt: _attempt(localCorrelationId: 'restore-corr-1'),
        observation: observation,
      );

      expect(observation.source, StoreKitEvidenceSource.restore);
      expect(observation.status, StoreKitPurchaseStatus.restored);
      expect(observation.entitlementMutated, isFalse);
      expect(observation.settlementAttempted, isFalse);
      expect(envelope.canSubmitToBackend, isFalse);
      expect(
        envelope.safeDisplayStatus,
        'restore_pending_backend_verification',
      );
    });

    test('observer observation is evidence only and cannot submit', () {
      final observation = StoreKitEvidenceObservation.observer(
        status: StoreKitPurchaseStatus.pending,
        localCorrelationId: 'observer-corr-1',
        productKey: 'membership:year',
        providerProductId: 'ios.membership.year',
        observedAt: _observedAt,
      );
      final envelope = NativePurchaseEvidenceEnvelope(
        attempt: _attempt(localCorrelationId: 'observer-corr-1'),
        observation: observation,
      );

      expect(observation.source, StoreKitEvidenceSource.observer);
      expect(observation.entitlementMutated, isFalse);
      expect(observation.settlementAttempted, isFalse);
      expect(envelope.canSubmitToBackend, isFalse);
    });

    test(
      'deferred pending canceled and failed states do not imply authority',
      () {
        for (final status in const [
          StoreKitPurchaseStatus.deferred,
          StoreKitPurchaseStatus.pending,
          StoreKitPurchaseStatus.canceled,
          StoreKitPurchaseStatus.failed,
        ]) {
          final observation = StoreKitEvidenceObservation.purchaseObserved(
            attempt: _attempt(localCorrelationId: 'corr-${status.name}'),
            status: status,
            observedAt: _observedAt,
            errorCode: status == StoreKitPurchaseStatus.failed
                ? 'provider_failed'
                : null,
          );
          final envelope = NativePurchaseEvidenceEnvelope(
            attempt: _attempt(localCorrelationId: 'corr-${status.name}'),
            observation: observation,
          );

          expect(observation.entitlementMutated, isFalse);
          expect(observation.settlementAttempted, isFalse);
          expect(envelope.canSubmitToBackend, isFalse);
          expect(envelope.safeDisplayStatus, isNot(contains('access')));
          expect(envelope.safeDisplayStatus, isNot(contains('granted')));
        }
      },
    );

    test(
      'deduplication prefers transaction then original then correlation',
      () {
        expect(
          storeKitLocalDeduplicationKey(
            localCorrelationId: 'corr',
            providerTransactionId: 'tx',
            providerOriginalTransactionId: 'original',
          ),
          'tx',
        );
        expect(
          storeKitLocalDeduplicationKey(
            localCorrelationId: 'corr',
            providerOriginalTransactionId: 'original',
          ),
          'original',
        );
        expect(
          storeKitLocalDeduplicationKey(localCorrelationId: 'corr'),
          'corr',
        );
      },
    );

    test('blank transaction ids fall back to correlation id', () {
      expect(
        storeKitLocalDeduplicationKey(
          localCorrelationId: 'corr',
          providerTransactionId: '   ',
          providerOriginalTransactionId: '',
        ),
        'corr',
      );
    });

    test(
      'sandbox production and unknown environments are represented safely',
      () {
        for (final environment in StoreKitTransactionEnvironment.values) {
          final observation = StoreKitEvidenceObservation.purchaseObserved(
            attempt: _attempt(localCorrelationId: 'corr-${environment.name}'),
            status: StoreKitPurchaseStatus.success,
            observedAt: _observedAt,
            transactionEnvironment: environment,
          );

          expect(observation.transactionEnvironment, environment);
          expect(observation.entitlementMutated, isFalse);
          expect(observation.settlementAttempted, isFalse);
        }
      },
    );

    test('recovery record preserves evidence without authority flags', () {
      final observation = StoreKitEvidenceObservation.observer(
        status: StoreKitPurchaseStatus.success,
        localCorrelationId: 'recovery-corr-1',
        productKey: 'membership:month',
        providerProductId: 'ios.membership.month',
        providerTransactionId: 'recovery-tx-1',
        observedAt: _observedAt,
      );
      final record = NativePurchaseRecoveryRecord(
        observation: observation,
        createdAt: _observedAt,
        lastObservedAt: _observedAt.add(const Duration(minutes: 1)),
        retryCount: 1,
      );

      expect(record.localCorrelationId, 'recovery-corr-1');
      expect(record.localDeduplicationKey, 'recovery-tx-1');
      expect(record.entitlementMutated, isFalse);
      expect(record.settlementAttempted, isFalse);
    });

    test('safe display status never says access granted', () {
      for (final status in StoreKitPurchaseStatus.values) {
        final observation = StoreKitEvidenceObservation.purchaseObserved(
          attempt: _attempt(localCorrelationId: 'display-${status.name}'),
          status: status,
          observedAt: _observedAt,
        );
        final envelope = NativePurchaseEvidenceEnvelope(
          attempt: _attempt(localCorrelationId: 'display-${status.name}'),
          observation: observation,
        );

        expect(envelope.safeDisplayStatus, isNot(contains('access')));
        expect(envelope.safeDisplayStatus, isNot(contains('grant')));
        expect(envelope.safeDisplayStatus, isNot(contains('unlock')));
      }
    });
  });

  group('StoreKit evidence implementation guards', () {
    test('implementation source has no runtime or route handoff imports', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_models.dart',
      );
      final importLines = source
          .split('\n')
          .where((line) => line.trimLeft().startsWith('import '))
          .join('\n');

      expect(importLines, isNot(contains('in_app_purchase')));
      expect(importLines, isNot(contains('MethodChannel')));
      expect(importLines, isNot(contains('platform_channel')));
      expect(source, isNot(contains('/api/native-payments/apple/verify')));
      expect(source, isNot(contains('/api/native-payments/apple/restore')));
      expect(
        source,
        isNot(contains('/api/native-payments/apple/observer-events')),
      );
    });

    test('implementation source has no forbidden access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_models.dart',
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
      ];

      for (final token in forbiddenTokens) {
        expect(source, isNot(contains(token)), reason: 'contains $token');
      }
    });
  });
}

final _observedAt = DateTime.utc(2026, 5, 14, 12);

NativePurchaseAttempt _attempt({String localCorrelationId = 'corr-1'}) {
  return NativePurchaseAttempt(
    localCorrelationId: localCorrelationId,
    productKey: 'membership:month',
    providerProductId: 'ios.membership.month',
    purchaseContextId: 'purchase-context-1',
    appAccountToken: '00000000-0000-0000-0000-000000000001',
    requestedAt: _observedAt,
    appVersion: '0.1.1',
    buildChannel: 'testflight_beta',
  );
}

String _readFrontendSource(String frontendRelativePath) {
  return _readRepoSource('frontend/$frontendRelativePath');
}

String _readRepoSource(String repoRelativePath) {
  final candidates = [File(repoRelativePath), File('../$repoRelativePath')];
  for (final file in candidates) {
    if (file.existsSync()) {
      return file.readAsStringSync();
    }
  }
  fail('Source file not found: $repoRelativePath');
}
