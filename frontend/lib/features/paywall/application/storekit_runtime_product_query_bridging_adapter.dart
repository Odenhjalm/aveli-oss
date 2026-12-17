import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_aggregation_bridging_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeProductQueryBridgingAdapter {
  const StoreKitRuntimeProductQueryBridgingAdapter({
    this.aggregationBridge = const StoreKitRuntimeAggregationBridgingAdapter(),
  });

  final StoreKitRuntimeAggregationBridgingAdapter aggregationBridge;

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return aggregationBridge.captureProductEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }
}
