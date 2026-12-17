import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_aggregation_bridging_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeListenerTransactionAggregationAdapter {
  const StoreKitRuntimeListenerTransactionAggregationAdapter({
    this.aggregationBridge = const StoreKitRuntimeAggregationBridgingAdapter(),
  });

  final StoreKitRuntimeAggregationBridgingAdapter aggregationBridge;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return aggregationBridge.captureTransactionEvent(event);
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return aggregationBridge.capturePluginEvent(event);
  }

  StoreKitEvidenceWrapperResult captureListenerEvent(MockListenerEvent event) {
    return aggregationBridge.captureListenerEvent(event);
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return aggregationBridge.captureProductEvent(event);
  }

  StoreKitEvidenceWrapperResult captureEvent(
    StoreKitRuntimeAggregationBridgeEvent event,
  ) {
    return aggregationBridge.captureEvent(event);
  }

  StoreKitEvidenceWrapperResult captureDynamicEvent(dynamic event) {
    if (event is MockTransactionEvent) {
      return captureTransactionEvent(event);
    } else if (event is MockPluginEvent) {
      return capturePluginEvent(event);
    } else if (event is MockListenerEvent) {
      return captureListenerEvent(event);
    } else if (event is MockProductEvent) {
      return captureProductEvent(event);
    } else if (event is StoreKitRuntimeAggregationBridgeEvent) {
      return captureEvent(event);
    } else {
      throw ArgumentError('Unsupported event type: ${event.runtimeType}');
    }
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
      yield captureDynamicEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureDynamicEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureListenerEvents(
    Iterable<MockListenerEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureDynamicEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureDynamicEvent(event);
    }
  }
}
