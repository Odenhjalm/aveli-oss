import 'storekit_evidence_models.dart';
import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_aggregation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeTransactionProductNormalizationEvent {
  const StoreKitRuntimeTransactionProductNormalizationEvent._({
    this.transactionEvent,
    this.productEvent,
  }) : assert(
         transactionEvent != null || productEvent != null,
         'A normalization event must include transaction or product evidence.',
       );

  const StoreKitRuntimeTransactionProductNormalizationEvent.transaction(
    MockTransactionEvent event,
  ) : this._(transactionEvent: event);

  const StoreKitRuntimeTransactionProductNormalizationEvent.product(
    MockProductEvent event,
  ) : this._(productEvent: event);

  final MockTransactionEvent? transactionEvent;
  final MockProductEvent? productEvent;
}

class StoreKitRuntimeTransactionProductNormalizer {
  const StoreKitRuntimeTransactionProductNormalizer({
    this.aggregationAdapter = const StoreKitRuntimeAggregationAdapter(),
  });

  final StoreKitRuntimeAggregationAdapter aggregationAdapter;

  StoreKitEvidenceWrapperResult captureTransactionEvent(
    MockTransactionEvent event,
  ) {
    return aggregationAdapter.captureRuntimeEvent(event);
  }

  StoreKitEvidenceWrapperResult captureProductEvent(MockProductEvent event) {
    return aggregationAdapter.captureRuntimeEvent(
      _transactionEventFromProduct(event),
    );
  }

  StoreKitEvidenceWrapperResult captureEvent(
    StoreKitRuntimeTransactionProductNormalizationEvent event,
  ) {
    final transactionEvent = event.transactionEvent;
    if (transactionEvent != null) {
      return captureTransactionEvent(transactionEvent);
    }
    return captureProductEvent(event.productEvent!);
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
