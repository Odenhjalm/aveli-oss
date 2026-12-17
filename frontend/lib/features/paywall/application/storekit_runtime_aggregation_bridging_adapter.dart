import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_event_plugin_bridging_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeAggregationBridgeEvent {
  const StoreKitRuntimeAggregationBridgeEvent._({
    this.transactionEvent,
    this.pluginEvent,
    this.listenerEvent,
    this.productEvent,
  }) : assert(
         transactionEvent != null ||
             pluginEvent != null ||
             listenerEvent != null ||
             productEvent != null,
         'An aggregation bridge event must include evidence.',
       );

  const StoreKitRuntimeAggregationBridgeEvent.transaction(
    MockTransactionEvent event,
  ) : this._(transactionEvent: event);

  const StoreKitRuntimeAggregationBridgeEvent.plugin(MockPluginEvent event)
    : this._(pluginEvent: event);

  const StoreKitRuntimeAggregationBridgeEvent.listener(MockListenerEvent event)
    : this._(listenerEvent: event);

  const StoreKitRuntimeAggregationBridgeEvent.product(MockProductEvent event)
    : this._(productEvent: event);

  final MockTransactionEvent? transactionEvent;
  final MockPluginEvent? pluginEvent;
  final MockListenerEvent? listenerEvent;
  final MockProductEvent? productEvent;
}

class StoreKitRuntimeAggregationBridgingAdapter {
  const StoreKitRuntimeAggregationBridgingAdapter({
    this.bridge = const StoreKitRuntimeEventPluginBridgingAdapter(),
  });

  final StoreKitRuntimeEventPluginBridgingAdapter bridge;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return bridge.captureTransactionEvent(event);
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return bridge.capturePluginEvent(event);
  }

  StoreKitEvidenceWrapperResult captureListenerEvent(MockListenerEvent event) {
    return bridge.captureTransactionEvent(_transactionEventFromListener(event));
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return bridge.captureTransactionEvent(_transactionEventFromProduct(event));
  }

  StoreKitEvidenceWrapperResult captureEvent(
    StoreKitRuntimeAggregationBridgeEvent event,
  ) {
    final transactionEvent = event.transactionEvent;
    if (transactionEvent != null) {
      return captureTransactionEvent(transactionEvent);
    }

    final pluginEvent = event.pluginEvent;
    if (pluginEvent != null) {
      return capturePluginEvent(pluginEvent);
    }

    final listenerEvent = event.listenerEvent;
    if (listenerEvent != null) {
      return captureListenerEvent(listenerEvent);
    }

    return captureProductEvent(event.productEvent!);
  }

  Iterable<StoreKitEvidenceWrapperResult> captureEvents(
    Iterable<StoreKitRuntimeAggregationBridgeEvent> events,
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

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureListenerEvents(
    Iterable<MockListenerEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureListenerEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }

  MockTransactionEvent _transactionEventFromListener(MockListenerEvent event) {
    return MockTransactionEvent(
      source: StoreKitEvidenceSource.observer,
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
}
