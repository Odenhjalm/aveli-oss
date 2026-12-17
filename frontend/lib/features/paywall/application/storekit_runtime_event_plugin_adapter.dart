import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_plugin_event_bridge.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeEventPluginAdapter {
  const StoreKitRuntimeEventPluginAdapter({
    this.bridge = const StoreKitRuntimePluginEventBridge(),
  });

  final StoreKitRuntimePluginEventBridge bridge;

  StoreKitEvidenceWrapperResult captureRuntimeEvent(
    MockTransactionEvent event,
  ) {
    return bridge.capturePluginEvent(_pluginEventFromRuntimeEvent(event));
  }

  Iterable<StoreKitEvidenceWrapperResult> captureRuntimeEvents(
    Iterable<MockTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureRuntimeEvent(event);
    }
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return bridge.capturePluginEvent(event);
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }

  MockPluginEvent _pluginEventFromRuntimeEvent(MockTransactionEvent event) {
    return MockPluginEvent(
      source: event.source,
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
}
