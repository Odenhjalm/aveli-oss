import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper_runtime.dart';

void main() {
  group('StoreKit runtime evidence adapter', () {
    test('maps purchase success into evidence only', () {
      final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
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
        'signed-evidence',
      );
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
      _expectEvidenceOnly(result);
    });

    test('maps restore as restore evidence only', () {
      final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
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
      _expectEvidenceOnly(result);
    });

    test('maps observer event without listener or backend side effects', () {
      final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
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
      expect(
        result.envelope.observation.status,
        StoreKitPurchaseStatus.pending,
      );
      expect(result.envelope.localDeduplicationKey, 'observer-original');
      expect(result.envelope.safeDisplayStatus, 'purchase_pending');
      _expectEvidenceOnly(result);
    });

    test('maps every purchase status without authority', () {
      for (final status in StoreKitPurchaseStatus.values) {
        final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
          _event(
            status: status,
            localCorrelationId: 'corr-${status.name}',
            providerTransactionId: 'tx-${status.name}',
            errorCode: status == StoreKitPurchaseStatus.failed
                ? 'provider_failed'
                : null,
          ),
        );

        expect(result.envelope.observation.status, status);
        expect(result.envelope.safeDisplayStatus, isNot(contains('access')));
        expect(result.envelope.safeDisplayStatus, isNot(contains('grant')));
        expect(result.envelope.safeDisplayStatus, isNot(contains('unlock')));
        _expectEvidenceOnly(result);
      }
    });

    test('deduplicates by transaction then original then correlation', () {
      final adapter = const StoreKitRuntimeEvidenceAdapter();

      expect(
        adapter.captureEvent(_event()).envelope.localDeduplicationKey,
        'tx-1',
      );
      expect(
        adapter
            .captureEvent(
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
            .captureEvent(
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

    test('preserves sandbox production and unknown environments safely', () {
      for (final environment in StoreKitTransactionEnvironment.values) {
        final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
          _event(
            localCorrelationId: 'env-${environment.name}',
            transactionEnvironment: environment,
          ),
        );

        expect(result.envelope.observation.transactionEnvironment, environment);
        _expectEvidenceOnly(result);
      }
    });

    test('maps batches without retaining mutable authority state', () {
      final results = const StoreKitRuntimeEvidenceAdapter().captureEvents([
        _event(localCorrelationId: 'batch-a', providerTransactionId: 'tx-a'),
        _event(
          localCorrelationId: 'batch-b',
          providerTransactionId: 'tx-b',
          status: StoreKitPurchaseStatus.canceled,
        ),
      ]).toList();

      expect(results, hasLength(2));
      expect(results[0].envelope.localDeduplicationKey, 'tx-a');
      expect(results[1].envelope.safeDisplayStatus, 'purchase_canceled');
      for (final result in results) {
        _expectEvidenceOnly(result);
      }
    });
  });

  group('StoreKit runtime evidence adapter guards', () {
    test('canonical plugin bridge path remains evidence-only', () {
      final pluginAdapter = File(
        '../frontend/lib/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart',
      );
      final pluginAdapterTest = File(
        '../frontend/test/features/paywall/storekit_evidence_wrapper_runtime_plugin_test.dart',
      );

      expect(pluginAdapter.existsSync(), isTrue);
      expect(pluginAdapterTest.existsSync(), isTrue);

      final source = pluginAdapter.readAsStringSync();
      expect(source, contains('StoreKitPluginEventBridge'));
      expect(source, isNot(contains('StoreKitRuntimeEvidencePluginAdapter')));
      expect(source, isNot(contains('InAppPurchase.instance')));
    });

    test('implementation has no plugin runtime calls or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime.dart',
      );
      final importLines = source
          .split('\n')
          .where((line) => line.trimLeft().startsWith('import '))
          .join('\n');

      expect(importLines, isNot(contains('in_app_purchase')));
      expect(source, isNot(contains('InAppPurchase.instance')));
      expect(source, isNot(contains('queryProductDetails')));
      expect(source, isNot(contains('buyConsumable')));
      expect(source, isNot(contains('buyNonConsumable')));
      expect(source, isNot(contains('restorePurchases')));
      expect(source, isNot(contains('purchaseStream')));
      expect(source, isNot(contains('MethodChannel')));
      expect(source, isNot(contains('EventChannel')));
      expect(source, isNot(contains('/api/native-payments/apple/verify')));
      expect(source, isNot(contains('/api/native-payments/apple/restore')));
      expect(source, isNot(contains('/api/native-payments/google/verify')));
      expect(source, isNot(contains('/api/native-payments/google/restore')));
      expect(source, isNot(contains('/api/native-payments/status')));
      expect(source, isNot(contains('/api/native-payments/reconcile')));
    });

    test('implementation has no access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 13);

StoreKitRuntimeEvent _event({
  StoreKitEvidenceSource source = StoreKitEvidenceSource.purchase,
  StoreKitPurchaseStatus status = StoreKitPurchaseStatus.success,
  String localCorrelationId = 'corr-1',
  String productKey = 'membership:month',
  String providerProductId = 'ios.membership.month',
  String? providerTransactionId = 'tx-1',
  String? providerOriginalTransactionId = 'original-tx-1',
  StoreKitTransactionEnvironment transactionEnvironment =
      StoreKitTransactionEnvironment.sandbox,
  String? errorCode,
}) {
  return StoreKitRuntimeEvent(
    source: source,
    status: status,
    localCorrelationId: localCorrelationId,
    productKey: productKey,
    providerProductId: providerProductId,
    observedAt: _observedAt,
    requestedAt: _observedAt.subtract(const Duration(seconds: 3)),
    providerTransactionId: providerTransactionId,
    providerOriginalTransactionId: providerOriginalTransactionId,
    verificationPayload: 'signed-evidence',
    rawPayloadReference: 'runtime-ref',
    transactionEnvironment: transactionEnvironment,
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
