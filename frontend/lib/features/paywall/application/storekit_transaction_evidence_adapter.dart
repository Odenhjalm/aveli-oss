import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';

@immutable
class StoreKitTransactionEvent {
  const StoreKitTransactionEvent({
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

class StoreKitTransactionEvidenceAdapter {
  const StoreKitTransactionEvidenceAdapter({
    this.wrapper = const StoreKitEvidenceWrapper(),
  });

  final StoreKitEvidenceWrapper wrapper;

  StoreKitEvidenceWrapperResult capture(StoreKitTransactionEvent event) {
    return wrapper.capture(event.toEvidenceEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> captureAll(
    Iterable<StoreKitTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield capture(event);
    }
  }
}
