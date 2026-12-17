import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_product_transaction_normalization_bridging_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';
import 'storekit_runtime_transaction_product_normalizer.dart';

class StoreKitRuntimeProductTransactionNormalizationPluginBridgingAdapter {
  const StoreKitRuntimeProductTransactionNormalizationPluginBridgingAdapter({
    this.normalizationBridge =
        const StoreKitRuntimeProductTransactionNormalizationBridgingAdapter(),
  });

  final StoreKitRuntimeProductTransactionNormalizationBridgingAdapter
  normalizationBridge;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return normalizationBridge.captureTransactionEvent(event);
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return normalizationBridge.captureProductEvent(event);
  }

  StoreKitEvidenceWrapperResult captureEvent(
    StoreKitRuntimeTransactionProductNormalizationEvent event,
  ) {
    return normalizationBridge.captureEvent(event);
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
}
