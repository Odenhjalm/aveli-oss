import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_purchase_restore_adapter.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

class StoreKitRuntimeEventHandler {
  const StoreKitRuntimeEventHandler({
    this.transactionProductAdapter =
        const StoreKitRuntimeTransactionProductAdapter(),
    this.reconciliationAdapter = const StoreKitRuntimeReconciliationAdapter(),
  });

  final StoreKitRuntimeTransactionProductAdapter transactionProductAdapter;
  final StoreKitRuntimeReconciliationAdapter reconciliationAdapter;

  StoreKitEvidenceWrapperResult captureRuntimeProductEvent(
    MockProductEvent event,
  ) {
    return transactionProductAdapter.captureProductEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimeTransactionEvent(
    MockTransactionEvent event,
  ) {
    return transactionProductAdapter.captureTransactionEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimePurchaseEvent(
    MockPurchaseEvent event,
  ) {
    return reconciliationAdapter.captureRuntimePurchaseEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimeRestoreEvent(
    MockRestoreEvent event,
  ) {
    return reconciliationAdapter.captureRuntimeRestoreEvent(event);
  }

  StoreKitEvidenceWrapperResult captureRuntimeListenerEvent(
    MockListenerEvent event,
  ) {
    return reconciliationAdapter.captureRuntimeListenerEvent(event);
  }

  StoreKitEvidenceWrapperResult capturePluginEvent(MockPluginEvent event) {
    return reconciliationAdapter.captureRuntimePluginEvent(event);
  }
}
