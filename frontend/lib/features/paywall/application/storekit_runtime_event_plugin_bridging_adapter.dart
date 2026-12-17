import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_event_plugin_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeEventPluginBridgingAdapter {
  const StoreKitRuntimeEventPluginBridgingAdapter({
    this.adapter = const StoreKitRuntimeEventPluginAdapter(),
  });

  final StoreKitRuntimeEventPluginAdapter adapter;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return adapter.captureRuntimeEvent(event);
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return adapter.capturePluginEvent(event);
  }

  StoreKitEvidenceWrapperResult captureListenerEvent(MockListenerEvent event) {
    return adapter.captureRuntimeEvent(_transactionEventFromListener(event));
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return adapter.captureRuntimeEvent(_transactionEventFromProduct(event));
  }

  Iterable<StoreKitEvidenceWrapperResult> captureTransactionEvents(
    Iterable<MockTransactionEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureTransactionEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> capturePluginEvents(
    Iterable<MockPluginEvent> events,
  ) sync* {
    for (final event in events) {
      yield capturePluginEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureListenerEvents(
    Iterable<MockListenerEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureListenerEvent(event);
    }
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductEvents(
    Iterable<MockProductEvent> events,
  ) sync* {
    for (final event in events) {
      yield captureProductEvent(event);
    }
  }

  MockTransactionEvent _transactionEventFromListener(MockListenerEvent event) {
    return MockTransactionEvent(
      source: StoreKitEvidenceSource.observer,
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

  MockTransactionEvent _transactionEventFromProduct(MockProductEvent event) {
    return MockTransactionEvent(
      source: StoreKitEvidenceSource.purchase,
      status: StoreKitPurchaseStatus.purchaseRequested,
      localCorrelationId: event.localCorrelationId,
      productKey: event.productKey,
      providerProductId: event.providerProductId,
      observedAt: event.observedAt,
      requestedAt: event.requestedAt,
      transactionEnvironment: StoreKitTransactionEnvironment.unknown,
      purchaseContextId: event.purchaseContextId,
      appAccountToken: event.appAccountToken,
      appVersion: event.appVersion,
      buildChannel: event.buildChannel,
    );
  }
}
