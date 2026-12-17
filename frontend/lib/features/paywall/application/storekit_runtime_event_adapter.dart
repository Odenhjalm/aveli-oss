import 'storekit_evidence_wrapper.dart';
import 'storekit_evidence_wrapper_runtime.dart';
import 'storekit_runtime_listener_adapter.dart';

class StoreKitRuntimeEventAdapter {
  const StoreKitRuntimeEventAdapter({
    this.wrapper = const StoreKitEvidenceWrapper(),
  });

  final StoreKitEvidenceWrapper wrapper;

  StoreKitEvidenceWrapperResult captureRuntimeEvent(
    StoreKitRuntimeEvent event,
  ) {
    return wrapper.capture(event.toEvidenceEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> captureRuntimeEvents(
    Iterable<StoreKitRuntimeEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureRuntimeEvent(event);
    }
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(StoreKitPluginEvent event) {
    return wrapper.capture(event.toEvidenceEvent());
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<StoreKitPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }
}
