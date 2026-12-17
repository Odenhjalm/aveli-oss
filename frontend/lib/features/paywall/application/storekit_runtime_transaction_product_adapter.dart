import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_purchase_restore_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';

@immutable
class MockProductEvent {
  const MockProductEvent({
    required this.localCorrelationId,
    required this.productKey,
    required this.providerProductId,
    required this.observedAt,
    this.requestedAt,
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
  final DateTime observedAt;
  final DateTime? requestedAt;
  final String? purchaseContextId;
  final String? appAccountToken;
  final String? appVersion;
  final String? buildChannel;

  MockPurchaseEvent toPurchaseEvent() {
    return MockPurchaseEvent(
      status: StoreKitPurchaseStatus.purchaseRequested,
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: providerProductId,
      observedAt: observedAt,
      requestedAt: requestedAt,
      transactionEnvironment: StoreKitTransactionEnvironment.unknown,
      purchaseContextId: purchaseContextId,
      appAccountToken: appAccountToken,
      appVersion: appVersion,
      buildChannel: buildChannel,
    );
  }
}

@immutable
class MockTransactionEvent {
  const MockTransactionEvent({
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

  MockPurchaseEvent toPurchaseEvent() {
    return MockPurchaseEvent(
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

  MockRestoreEvent toRestoreEvent() {
    return MockRestoreEvent(
      status: StoreKitPurchaseStatus.restored,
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

  MockListenerEvent toListenerEvent() {
    return MockListenerEvent(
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

class StoreKitRuntimeTransactionProductAdapter {
  const StoreKitRuntimeTransactionProductAdapter({
    this.reconciliationAdapter = const StoreKitRuntimeReconciliationAdapter(),
  });

  final StoreKitRuntimeReconciliationAdapter reconciliationAdapter;

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return reconciliationAdapter.captureRuntimePurchaseEvent(
      event.toPurchaseEvent(),
    );
  }

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    switch (event.source) {
      case StoreKitEvidenceSource.purchase:
      case StoreKitEvidenceSource.appRestartRecovery:
        return reconciliationAdapter.captureRuntimePurchaseEvent(
          event.toPurchaseEvent(),
        );
      case StoreKitEvidenceSource.restore:
        return reconciliationAdapter.captureRuntimeRestoreEvent(
          event.toRestoreEvent(),
        );
      case StoreKitEvidenceSource.observer:
        return reconciliationAdapter.captureRuntimeListenerEvent(
          event.toListenerEvent(),
        );
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureTransactionEvents(
    Iterable<MockTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureTransactionEvent(event);
    }
  }
}
