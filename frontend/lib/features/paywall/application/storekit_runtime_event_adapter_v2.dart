import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_event_plugin_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeEventAdapterV2 {
  const StoreKitRuntimeEventAdapterV2({
    this.adapter = const StoreKitRuntimeEventPluginAdapter(),
  });

  final StoreKitRuntimeEventPluginAdapter adapter;

  StoreKitEvidenceWrapperResult captureRuntimeEvent(
    MockTransactionEvent event,
  ) {
    return adapter.captureRuntimeEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> captureRuntimeEvents(
    Iterable<MockTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureRuntimeEvent(event);
    }
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return adapter.capturePluginEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }
}
