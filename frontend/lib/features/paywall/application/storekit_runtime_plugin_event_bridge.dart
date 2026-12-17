import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_event_handler.dart';
import 'storekit_runtime_reconciliation_adapter.dart';

class StoreKitRuntimePluginEventBridge {
  const StoreKitRuntimePluginEventBridge({
    this.handler = const StoreKitRuntimeEventHandler(),
  });

  final StoreKitRuntimeEventHandler handler;

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return handler.capturePluginEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }
}
