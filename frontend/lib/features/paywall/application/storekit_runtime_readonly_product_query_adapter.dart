import 'storekit_evidence_wrapper.dart';
import 'storekit_readonly_plugin_adapter.dart';
import 'storekit_runtime_product_query_normalized_adapter.dart';

class StoreKitRuntimeReadOnlyProductQueryAdapter {
  const StoreKitRuntimeReadOnlyProductQueryAdapter({
    this.normalizedAdapter =
        const StoreKitRuntimeProductQueryNormalizedAdapter(),
  });

  final StoreKitRuntimeProductQueryNormalizedAdapter normalizedAdapter;

  StoreKitEvidenceWrapperResult captureProductInput(
    StoreKitReadOnlyPluginProductInput input,
  ) {
    return normalizedAdapter.captureProductEvent(input.toProductEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductInputs(
    Iterable<StoreKitReadOnlyPluginProductInput> inputs,
  ) sync* {
    for (final input in inputs) {
      yield captureProductInput(input);
    }
  }
}
