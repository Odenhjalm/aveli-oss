import 'package:flutter/foundation.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'storekit_evidence_wrapper.dart';
import 'storekit_runtime_reconciliation_adapter.dart';
import 'storekit_runtime_transaction_product_adapter.dart';

@immutable
class StoreKitReadOnlyPluginProductInput {
  const StoreKitReadOnlyPluginProductInput({
    required this.productDetails,
    required this.productKey,
    required this.localCorrelationId,
    required this.observedAt,
    this.requestedAt,
    this.purchaseContextId,
    this.appAccountToken,
    this.appVersion,
    this.buildChannel,
  }) : assert(productKey != ''),
       assert(localCorrelationId != '');

  final ProductDetails productDetails;
  final String productKey;
  final String localCorrelationId;
  final DateTime observedAt;
  final DateTime? requestedAt;
  final String? purchaseContextId;
  final String? appAccountToken;
  final String? appVersion;
  final String? buildChannel;

  MockProductEvent toProductEvent() {
    return MockProductEvent(
      localCorrelationId: localCorrelationId,
      productKey: productKey,
      providerProductId: productDetails.id,
      observedAt: observedAt,
      requestedAt: requestedAt,
      purchaseContextId: purchaseContextId,
      appAccountToken: appAccountToken,
      appVersion: appVersion,
      buildChannel: buildChannel,
    );
  }
}

class StoreKitReadOnlyPluginAdapter {
  const StoreKitReadOnlyPluginAdapter({
    this.reconciliationAdapter = const StoreKitRuntimeReconciliationAdapter(),
  });

  final StoreKitRuntimeReconciliationAdapter reconciliationAdapter;

  StoreKitEvidenceWrapperResult captureProductDetails(
    StoreKitReadOnlyPluginProductInput input,
  ) {
    return reconciliationAdapter.captureRuntimePurchaseEvent(
      input.toProductEvent().toPurchaseEvent(),
    );
  }

  Iterable<StoreKitEvidenceWrapperResult> captureProductDetailsList(
    Iterable<StoreKitReadOnlyPluginProductInput> inputs,
  ) sync* {
    for (final input in inputs) {
      yield captureProductDetails(input);
    }
  }
}
