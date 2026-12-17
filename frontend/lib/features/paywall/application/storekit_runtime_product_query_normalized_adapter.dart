import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_product_transaction_normalization_bridging_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';
import 'storekit_runtime_transaction_product_normalizer.dart';

class StoreKitRuntimeProductQueryNormalizedAdapter {
  const StoreKitRuntimeProductQueryNormalizedAdapter({
    this.normalizationBridge =
        const StoreKitRuntimeProductTransactionNormalizationBridgingAdapter(),
  });

  final StoreKitRuntimeProductTransactionNormalizationBridgingAdapter
  normalizationBridge;

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return normalizationBridge.captureEvent(
      StoreKitRuntimeTransactionProductNormalizationEvent.product(event),
    );
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }
}
