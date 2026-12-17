import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';

@immutable
class StoreKitListenerEvent {
  const StoreKitListenerEvent({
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

  StoreKitEvidenceEvent toEvidenceEvent() {
    return StoreKitEvidenceEvent(
      source: source,
      status: status,
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: providerProductId,
      observedAt: observedAt,
      requestedAt: requestedAt,
      providerTransactionId: providerTransactionId,
      providerOriginalTransactionId: providerOriginalTransactionId,
      verificationPayload: verificationPayload,
      rawPayloadReference: rawPayloadReference,
      transactionEnvironment: transactionEnvironment,
      purchaseContextId: purchaseContextId,
      appAccountToken: appAccountToken,
      appVersion: appVersion,
      buildChannel: buildChannel,
      errorCode: errorCode,
    );
  }
}

@immutable
class StoreKitPluginEvent {
  const StoreKitPluginEvent({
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

  StoreKitEvidenceEvent toEvidenceEvent() {
    return StoreKitEvidenceEvent(
      source: source,
      status: status,
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: providerProductId,
      observedAt: observedAt,
      requestedAt: requestedAt,
      providerTransactionId: providerTransactionId,
      providerOriginalTransactionId: providerOriginalTransactionId,
      verificationPayload: verificationPayload,
      rawPayloadReference: rawPayloadReference,
      transactionEnvironment: transactionEnvironment,
      purchaseContextId: purchaseContextId,
      appAccountToken: appAccountToken,
      appVersion: appVersion,
      buildChannel: buildChannel,
      errorCode: errorCode,
    );
  }
}

class StoreKitRuntimeListenerAdapter {
  const StoreKitRuntimeListenerAdapter({
    this.wrapper = const StoreKitEvidenceWrapper(),
  });

  final StoreKitEvidenceWrapper wrapper;

  StoreKitEvidenceWrapperResult captureListenerEvent(
    StoreKitListenerEvent event,
  ) {
    return wrapper.capture(event.toEvidenceEvent());
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(StoreKitPluginEvent event) {
    return wrapper.capture(event.toEvidenceEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> captureListenerEvents(
    Iterable<StoreKitListenerEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureListenerEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<StoreKitPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }
}
