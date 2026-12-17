import 'package:flutter/foundation.dart';

import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_evidence_wrapper_runtime.dart';
import 'storekit_evidence_wrapper_runtime_plugin.dart';
import 'storekit_runtime_event_adapter.dart';
import 'storekit_runtime_listener_adapter.dart';

@immutable
class MockPurchaseEvent {
  const MockPurchaseEvent({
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

  StoreKitRuntimeEvent toRuntimeEvent() {
    return StoreKitRuntimeEvent(
      source: StoreKitEvidenceSource.purchase,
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
class MockRestoreEvent {
  const MockRestoreEvent({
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

  StoreKitPluginEvent toPluginEvent() {
    return StoreKitPluginEvent(
      source: StoreKitEvidenceSource.restore,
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

class StoreKitRuntimePurchaseRestoreAdapter {
  const StoreKitRuntimePurchaseRestoreAdapter({
    this.runtimeAdapter = const StoreKitRuntimeEventAdapter(),
    this.pluginBridge = const StoreKitPluginEventBridge(),
  });

  final StoreKitRuntimeEventAdapter runtimeAdapter;
  final StoreKitPluginEventBridge pluginBridge;

  StoreKitEvidenceWrapperResult capturePurchaseEvent(MockPurchaseEvent event) {
    return runtimeAdapter.captureRuntimeEvent(event.toRuntimeEvent());
  }

  StoreKitEvidenceWrapperResult captureRestoreEvent(MockRestoreEvent event) {
    return pluginBridge.capturePluginEvent(event.toPluginEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePurchaseEvents(
    Iterable<MockPurchaseEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePurchaseEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureRestoreEvents(
    Iterable<MockRestoreEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureRestoreEvent(event);
    }
  }
}
