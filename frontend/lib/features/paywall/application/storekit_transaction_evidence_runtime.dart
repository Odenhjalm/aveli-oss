import 'package:flutter/foundation.dart';

import 'storekit_evidence_wrapper.dart';
import 'storekit_transaction_evidence_adapter.dart';

@immutable
class StoreKitTransactionEvidenceRuntimeResult {
  const StoreKitTransactionEvidenceRuntimeResult({required this.results});

  factory StoreKitTransactionEvidenceRuntimeResult.empty() {
    return const StoreKitTransactionEvidenceRuntimeResult(results: []);
  }

  final List<StoreKitEvidenceWrapperResult> results;

  bool get hasEvidence => results.isNotEmpty;
  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

class StoreKitTransactionEvidenceRuntime {
  const StoreKitTransactionEvidenceRuntime({
    this.adapter = const StoreKitTransactionEvidenceAdapter(),
  });

  final StoreKitTransactionEvidenceAdapter adapter;

  StoreKitTransactionEvidenceRuntimeResult capture(
    StoreKitTransactionEvent event,
  ) {
    return StoreKitTransactionEvidenceRuntimeResult(
      results: [adapter.capture(event)],
    );
  }

  StoreKitTransactionEvidenceRuntimeResult captureAll(
    Iterable<StoreKitTransactionEvent> events,
  ) {
    final results = adapter.captureAll(events).toList(growable: false);
    if (results.isEmpty) {
      return StoreKitTransactionEvidenceRuntimeResult.empty();
    }
    return StoreKitTransactionEvidenceRuntimeResult(results: results);
  }
}
