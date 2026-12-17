import 'package:flutter/foundation.dart';

import 'storekit_runtime_product_query_design_frontier.dart';

@immutable
class StoreKitProductMetadataDisplayItem {
  const StoreKitProductMetadataDisplayItem({
    required this.providerProductId,
    required this.title,
    required this.description,
    required this.displayPrice,
    required this.currencyCode,
    required this.rawPrice,
    required this.observedAt,
  });

  final String providerProductId;
  final String title;
  final String description;
  final String displayPrice;
  final String currencyCode;
  final double rawPrice;
  final DateTime observedAt;

  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

@immutable
class StoreKitProductMetadataDisplayResult {
  const StoreKitProductMetadataDisplayResult({
    required this.items,
    this.reason,
  });

  factory StoreKitProductMetadataDisplayResult.failClosed(String reason) {
    return StoreKitProductMetadataDisplayResult(
      items: const [],
      reason: reason,
    );
  }

  final List<StoreKitProductMetadataDisplayItem> items;
  final String? reason;

  bool get hasDisplayItems => items.isNotEmpty && reason == null;
  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

class StoreKitProductMetadataUiAdapter {
  const StoreKitProductMetadataUiAdapter();

  StoreKitProductMetadataDisplayResult adapt(
    Iterable<StoreKitReadOnlyProductMetadata> metadata,
  ) {
    final items = metadata
        .where(_isRenderable)
        .map(_toDisplayItem)
        .toList(growable: false);

    if (items.isEmpty) {
      return StoreKitProductMetadataDisplayResult.failClosed(
        'metadata_unavailable',
      );
    }

    return StoreKitProductMetadataDisplayResult(items: items);
  }

  bool _isRenderable(StoreKitReadOnlyProductMetadata metadata) {
    return metadata.providerProductId.trim().isNotEmpty &&
        metadata.localizedTitle.trim().isNotEmpty &&
        metadata.displayPrice.trim().isNotEmpty &&
        metadata.currencyCode.trim().isNotEmpty;
  }

  StoreKitProductMetadataDisplayItem _toDisplayItem(
    StoreKitReadOnlyProductMetadata metadata,
  ) {
    return StoreKitProductMetadataDisplayItem(
      providerProductId: metadata.providerProductId,
      title: metadata.localizedTitle,
      description: metadata.localizedDescription,
      displayPrice: metadata.displayPrice,
      currencyCode: metadata.currencyCode,
      rawPrice: metadata.rawPrice,
      observedAt: metadata.observedAt,
    );
  }
}
