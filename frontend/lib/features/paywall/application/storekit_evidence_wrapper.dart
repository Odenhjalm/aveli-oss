import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';

@immutable
class StoreKitEvidenceEvent {
  const StoreKitEvidenceEvent({
    required this.source,
    required this.status,
    required this.localCorrelationId,
    required this.productKey,
    required this.providerProductId,
    required this.observedAt,
    this.requestedAt,
    this.providerTransactionId,
    this.providerOriginalTransactionId,
    this.verificationPayload,
    this.rawPayloadReference,
    this.transactionEnvironment = StoreKitTransactionEnvironment.unknown,
    this.purchaseContextId,
    this.appAccountToken,
    this.appVersion,
    this.buildChannel,
    this.errorCode,
  }) : assert(localCorrelationId != ''),
       assert(productKey != ''),
       assert(providerProductId != '');

  final StoreKitEvidenceSource source;
  final StoreKitPurchaseStatus status;
  final String localCorrelationId;
  final String productKey;
  final String providerProductId;
  final DateTime observedAt;
  final DateTime? requestedAt;
  final String? providerTransactionId;
  final String? providerOriginalTransactionId;
  final String? verificationPayload;
  final String? rawPayloadReference;
  final StoreKitTransactionEnvironment transactionEnvironment;
  final String? purchaseContextId;
  final String? appAccountToken;
  final String? appVersion;
  final String? buildChannel;
  final String? errorCode;
}

@immutable
class StoreKitEvidenceWrapperResult {
  const StoreKitEvidenceWrapperResult({
    required this.envelope,
    required this.recoveryRecord,
  });

  final NativePurchaseEvidenceEnvelope envelope;
  final NativePurchaseRecoveryRecord recoveryRecord;

  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

class StoreKitEvidenceWrapper {
  const StoreKitEvidenceWrapper();

  StoreKitEvidenceWrapperResult capture(StoreKitEvidenceEvent event) {
    final attempt = _attemptFrom(event);
    final observation = _observationFrom(event, attempt);
    return StoreKitEvidenceWrapperResult(
      envelope: NativePurchaseEvidenceEnvelope(
        attempt: attempt,
        observation: observation,
      ),
      recoveryRecord: NativePurchaseRecoveryRecord(
        observation: observation,
        createdAt: event.observedAt,
        lastObservedAt: event.observedAt,
      ),
    );
  }

  Iterable<StoreKitEvidenceWrapperResult> captureAll(
    Iterable<StoreKitEvidenceEvent> events,
  ) sync* {
    for (final event in events) {
      yield capture(event);
    }
  }

  NativePurchaseAttempt _attemptFrom(StoreKitEvidenceEvent event) {
    return NativePurchaseAttempt(
      localCorrelationId: event.localCorrelationId,
      productKey: event.productKey,
      providerProductId: event.providerProductId,
      requestedAt: event.requestedAt ?? event.observedAt,
      purchaseContextId: event.purchaseContextId,
      appAccountToken: event.appAccountToken,
      appVersion: event.appVersion,
      buildChannel: event.buildChannel,
    );
  }

  StoreKitEvidenceObservation _observationFrom(
    StoreKitEvidenceEvent event,
    NativePurchaseAttempt attempt,
  ) {
    switch (event.source) {
      case StoreKitEvidenceSource.purchase:
      case StoreKitEvidenceSource.appRestartRecovery:
        return StoreKitEvidenceObservation.purchaseObserved(
          attempt: attempt,
          status: event.status,
          observedAt: event.observedAt,
          providerTransactionId: event.providerTransactionId,
          providerOriginalTransactionId: event.providerOriginalTransactionId,
          verificationPayload: event.verificationPayload,
          rawPayloadReference: event.rawPayloadReference,
          transactionEnvironment: event.transactionEnvironment,
          errorCode: event.errorCode,
        );
      case StoreKitEvidenceSource.restore:
        return StoreKitEvidenceObservation.restored(
          localCorrelationId: event.localCorrelationId,
          productKey: event.productKey,
          providerProductId: event.providerProductId,
          observedAt: event.observedAt,
          providerTransactionId: event.providerTransactionId,
          providerOriginalTransactionId: event.providerOriginalTransactionId,
          verificationPayload: event.verificationPayload,
          rawPayloadReference: event.rawPayloadReference,
          transactionEnvironment: event.transactionEnvironment,
          appVersion: event.appVersion,
          buildChannel: event.buildChannel,
        );
      case StoreKitEvidenceSource.observer:
        return StoreKitEvidenceObservation.observer(
          status: event.status,
          localCorrelationId: event.localCorrelationId,
          productKey: event.productKey,
          providerProductId: event.providerProductId,
          observedAt: event.observedAt,
          providerTransactionId: event.providerTransactionId,
          providerOriginalTransactionId: event.providerOriginalTransactionId,
          verificationPayload: event.verificationPayload,
          rawPayloadReference: event.rawPayloadReference,
          transactionEnvironment: event.transactionEnvironment,
          appVersion: event.appVersion,
          buildChannel: event.buildChannel,
          errorCode: event.errorCode,
        );
    }
  }
}
