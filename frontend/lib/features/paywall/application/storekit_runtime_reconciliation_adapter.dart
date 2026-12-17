import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_evidence_wrapper_runtime_plugin.dart';
import 'storekit_runtime_listener_adapter.dart';
import 'storekit_runtime_purchase_restore_adapter.dart';

@immutable
class MockListenerEvent {
  const MockListenerEvent({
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

  StoreKitListenerEvent toListenerEvent() {
    return StoreKitListenerEvent(
      source: StoreKitEvidenceSource.observer,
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
class MockPluginEvent {
  const MockPluginEvent({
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

  StoreKitPluginEvent toPluginEvent() {
    return StoreKitPluginEvent(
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

class StoreKitRuntimeReconciliationAdapter {
  const StoreKitRuntimeReconciliationAdapter({
    this.purchaseRestoreAdapter = const StoreKitRuntimePurchaseRestoreAdapter(),
    this.listenerAdapter = const StoreKitRuntimeListenerAdapter(),
    this.pluginBridge = const StoreKitPluginEventBridge(),
  });

  final StoreKitRuntimePurchaseRestoreAdapter purchaseRestoreAdapter;
  final StoreKitRuntimeListenerAdapter listenerAdapter;
  final StoreKitPluginEventBridge pluginBridge;

  StoreKitEvidenceWrapperResult captureRuntimePurchaseEvent(
    MockPurchaseEvent event,
  ) {
    return purchaseRestoreAdapter.capturePurchaseEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimeRestoreEvent(
    MockRestoreEvent event,
  ) {
    return purchaseRestoreAdapter.captureRestoreEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimeListenerEvent(
    MockListenerEvent event,
  ) {
    return listenerAdapter.captureListenerEvent(event.toListenerEvent());
  }

  StoreKitEvidenceWrapperResult captureRuntimePluginEvent(
    MockPluginEvent event,
  ) {
    return pluginBridge.capturePluginEvent(event.toPluginEvent());
  }
}
