import 'package:flutter/foundation.dart';

enum StoreKitEvidenceProvider { appleIap }

enum StoreKitEvidencePlatform { ios }

enum StoreKitTransactionEnvironment { sandbox, production, unknown }

enum StoreKitEvidenceSource { purchase, restore, observer, appRestartRecovery }

enum StoreKitPurchaseStatus {
  purchaseRequested,
  pending,
  success,
  canceled,
  failed,
  restored,
  deferred,
}

enum StoreKitEvidenceHandoffStatus { notAuthorized, notAttempted }

@immutable
class NativePurchaseAttempt {
  const NativePurchaseAttempt({
    required this.localCorrelationId,
    required this.productKey,
    required this.providerProductId,
    required this.requestedAt,
    this.purchaseContextId,
    this.appAccountToken,
    this.appVersion,
    this.buildChannel,
  }) : assert(localCorrelationId != ''),
       assert(productKey != ''),
       assert(providerProductId != '');

  final String localCorrelationId;
  final String productKey;
  final String providerProductId;
  final String? purchaseContextId;
  final String? appAccountToken;
  final DateTime requestedAt;
  final String? appVersion;
  final String? buildChannel;

  bool get purchaseRequested => true;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

@immutable
class StoreKitEvidenceObservation {
  const StoreKitEvidenceObservation({
    required this.source,
    required this.status,
    required this.localCorrelationId,
    required this.productKey,
    required this.providerProductId,
    required this.observedAt,
    this.provider = StoreKitEvidenceProvider.appleIap,
    this.platform = StoreKitEvidencePlatform.ios,
    this.providerTransactionId,
    this.providerOriginalTransactionId,
    this.verificationPayload,
    this.rawPayloadReference,
    this.transactionEnvironment = StoreKitTransactionEnvironment.unknown,
    this.appVersion,
    this.buildChannel,
    this.errorCode,
  }) : assert(localCorrelationId != ''),
       assert(productKey != ''),
       assert(providerProductId != '');

  factory StoreKitEvidenceObservation.purchaseRequested({
    required NativePurchaseAttempt attempt,
    required DateTime observedAt,
  }) {
    return StoreKitEvidenceObservation(
      source: StoreKitEvidenceSource.purchase,
      status: StoreKitPurchaseStatus.purchaseRequested,
      localCorrelationId: attempt.localCorrelationId,
      productKey: attempt.productKey,
      providerProductId: attempt.providerProductId,
      observedAt: observedAt,
      appVersion: attempt.appVersion,
      buildChannel: attempt.buildChannel,
    );
  }

  factory StoreKitEvidenceObservation.purchaseObserved({
    required NativePurchaseAttempt attempt,
    required StoreKitPurchaseStatus status,
    required DateTime observedAt,
    String? providerTransactionId,
    String? providerOriginalTransactionId,
    String? verificationPayload,
    String? rawPayloadReference,
    StoreKitTransactionEnvironment transactionEnvironment =
        StoreKitTransactionEnvironment.unknown,
    String? errorCode,
  }) {
    return StoreKitEvidenceObservation(
      source: StoreKitEvidenceSource.purchase,
      status: status,
      localCorrelationId: attempt.localCorrelationId,
      productKey: attempt.productKey,
      providerProductId: attempt.providerProductId,
      providerTransactionId: providerTransactionId,
      providerOriginalTransactionId: providerOriginalTransactionId,
      verificationPayload: verificationPayload,
      rawPayloadReference: rawPayloadReference,
      transactionEnvironment: transactionEnvironment,
      observedAt: observedAt,
      appVersion: attempt.appVersion,
      buildChannel: attempt.buildChannel,
      errorCode: errorCode,
    );
  }

  factory StoreKitEvidenceObservation.restored({
    required String localCorrelationId,
    required String productKey,
    required String providerProductId,
    required DateTime observedAt,
    String? providerTransactionId,
    String? providerOriginalTransactionId,
    String? verificationPayload,
    String? rawPayloadReference,
    StoreKitTransactionEnvironment transactionEnvironment =
        StoreKitTransactionEnvironment.unknown,
    String? appVersion,
    String? buildChannel,
  }) {
    return StoreKitEvidenceObservation(
      source: StoreKitEvidenceSource.restore,
      status: StoreKitPurchaseStatus.restored,
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: providerProductId,
      providerTransactionId: providerTransactionId,
      providerOriginalTransactionId: providerOriginalTransactionId,
      verificationPayload: verificationPayload,
      rawPayloadReference: rawPayloadReference,
      transactionEnvironment: transactionEnvironment,
      observedAt: observedAt,
      appVersion: appVersion,
      buildChannel: buildChannel,
    );
  }

  factory StoreKitEvidenceObservation.observer({
    required StoreKitPurchaseStatus status,
    required String localCorrelationId,
    required String productKey,
    required String providerProductId,
    required DateTime observedAt,
    String? providerTransactionId,
    String? providerOriginalTransactionId,
    String? verificationPayload,
    String? rawPayloadReference,
    StoreKitTransactionEnvironment transactionEnvironment =
        StoreKitTransactionEnvironment.unknown,
    String? appVersion,
    String? buildChannel,
    String? errorCode,
  }) {
    return StoreKitEvidenceObservation(
      source: StoreKitEvidenceSource.observer,
      status: status,
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: providerProductId,
      providerTransactionId: providerTransactionId,
      providerOriginalTransactionId: providerOriginalTransactionId,
      verificationPayload: verificationPayload,
      rawPayloadReference: rawPayloadReference,
      transactionEnvironment: transactionEnvironment,
      observedAt: observedAt,
      appVersion: appVersion,
      buildChannel: buildChannel,
      errorCode: errorCode,
    );
  }

  final StoreKitEvidenceProvider provider;
  final StoreKitEvidencePlatform platform;
  final StoreKitEvidenceSource source;
  final StoreKitPurchaseStatus status;
  final String localCorrelationId;
  final String productKey;
  final String providerProductId;
  final String? providerTransactionId;
  final String? providerOriginalTransactionId;
  final String? verificationPayload;
  final String? rawPayloadReference;
  final StoreKitTransactionEnvironment transactionEnvironment;
  final DateTime observedAt;
  final String? appVersion;
  final String? buildChannel;
  final String? errorCode;

  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

@immutable
class NativePurchaseEvidenceEnvelope {
  const NativePurchaseEvidenceEnvelope({
    required this.attempt,
    required this.observation,
    this.handoffStatus = StoreKitEvidenceHandoffStatus.notAuthorized,
  });

  final NativePurchaseAttempt attempt;
  final StoreKitEvidenceObservation observation;
  final StoreKitEvidenceHandoffStatus handoffStatus;

  String get localDeduplicationKey => storeKitLocalDeduplicationKey(
    localCorrelationId: observation.localCorrelationId,
    providerTransactionId: observation.providerTransactionId,
    providerOriginalTransactionId: observation.providerOriginalTransactionId,
  );

  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;

  String get safeDisplayStatus {
    switch (observation.status) {
      case StoreKitPurchaseStatus.purchaseRequested:
        return 'purchase_requested';
      case StoreKitPurchaseStatus.pending:
        return 'purchase_pending';
      case StoreKitPurchaseStatus.success:
        return 'pending_backend_verification';
      case StoreKitPurchaseStatus.canceled:
        return 'purchase_canceled';
      case StoreKitPurchaseStatus.failed:
        return 'purchase_failed';
      case StoreKitPurchaseStatus.restored:
        return 'restore_pending_backend_verification';
      case StoreKitPurchaseStatus.deferred:
        return 'purchase_deferred';
    }
  }
}

@immutable
class NativePurchaseRecoveryRecord {
  const NativePurchaseRecoveryRecord({
    required this.observation,
    required this.createdAt,
    required this.lastObservedAt,
    this.retryCount = 0,
  }) : assert(retryCount >= 0);

  final StoreKitEvidenceObservation observation;
  final DateTime createdAt;
  final DateTime lastObservedAt;
  final int retryCount;

  String get localCorrelationId => observation.localCorrelationId;

  String get localDeduplicationKey => storeKitLocalDeduplicationKey(
    localCorrelationId: observation.localCorrelationId,
    providerTransactionId: observation.providerTransactionId,
    providerOriginalTransactionId: observation.providerOriginalTransactionId,
  );

  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

String storeKitLocalDeduplicationKey({
  required String localCorrelationId,
  String? providerTransactionId,
  String? providerOriginalTransactionId,
}) {
  final transactionId = providerTransactionId?.trim();
  if (transactionId != null && transactionId.isNotEmpty) {
    return transactionId;
  }

  final originalTransactionId = providerOriginalTransactionId?.trim();
  if (originalTransactionId != null && originalTransactionId.isNotEmpty) {
    return originalTransactionId;
  }

  return localCorrelationId;
}
