import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_event_adapter.dart';
import 'storekit_runtime_listener_adapter.dart';

class StoreKitPluginEventBridge {
  const StoreKitPluginEventBridge({
    this.adapter = const StoreKitRuntimeEventAdapter(),
  });

  final StoreKitRuntimeEventAdapter adapter;

  StoreKitEvidenceWrapperResult capturePluginEvent(StoreKitPluginEvent event) {
    return adapter.capturePluginEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<StoreKitPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }
}
