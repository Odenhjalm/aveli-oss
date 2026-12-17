import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_plugin_event_bridge.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';
import 'storekit_runtime_transaction_product_normalizer.dart';

class StoreKitRuntimeProductTransactionPluginBridgingAdapter {
  const StoreKitRuntimeProductTransactionPluginBridgingAdapter({
    this.pluginBridge = const StoreKitRuntimePluginEventBridge(),
  });

  final StoreKitRuntimePluginEventBridge pluginBridge;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return pluginBridge.capturePluginEvent(_pluginEventFromTransaction(event));
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return captureTransactionEvent(_transactionEventFromProduct(event));
  }

  StoreKitEvidenceWrapperResult captureEvent(
    StoreKitRuntimeTransactionProductNormalizationEvent event,
  ) {
    final transactionEvent = event.transactionEvent;
    if (transactionEvent != null) {
      return captureTransactionEvent(transactionEvent);
    }

    return captureProductEvent(event.productEvent!);
  }

  Iterable<StoreKitEvidenceWrapperResult> captureEvents(
    Iterable<StoreKitRuntimeTransactionProductNormalizationEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureTransactionEvents(
    Iterable<MockTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureTransactionEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }

  MockTransactionEvent _transactionEventFromProduct(MockProductEvent event) {
    return MockTransactionEvent(
      source: StoreKitEvidenceSource.purchase,
      status: StoreKitPurchaseStatus.purchaseRequested,
      localCorrelationId: event.localCorrelationId,
      productKey: event.productKey,
      providerProductId: event.providerProductId,
      observedAt: event.observedAt,
      requestedAt: event.requestedAt,
      transactionEnvironment: StoreKitTransactionEnvironment.unknown,
      purchaseContextId: event.purchaseContextId,
      appAccountToken: event.appAccountToken,
      appVersion: event.appVersion,
      buildChannel: event.buildChannel,
    );
  }

  MockPluginEvent _pluginEventFromTransaction(MockTransactionEvent event) {
    return MockPluginEvent(
      source: event.source,
      status: event.status,
      localCorrelationId: event.localCorrelationId,
      productKey: event.productKey,
      providerProductId: event.providerProductId,
      observedAt: event.observedAt,
      requestedAt: event.requestedAt,
      providerTransactionId: event.providerTransactionId,
      providerOriginalTransactionId: event.providerOriginalTransactionId,
      verificationPayload: event.verificationPayload,
      rawPayloadReference: event.rawPayloadReference,
      transactionEnvironment: event.transactionEnvironment,
      purchaseContextId: event.purchaseContextId,
      appAccountToken: event.appAccountToken,
      appVersion: event.appVersion,
      buildChannel: event.buildChannel,
      errorCode: event.errorCode,
    );
  }
}
