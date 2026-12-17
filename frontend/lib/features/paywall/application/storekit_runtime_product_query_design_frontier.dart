import 'package:flutter/foundation.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

typedef StoreKitProductDetailsQuery =
    Future<ProductDetailsResponse> Function(Set<String> providerProductIds);

@immutable
class StoreKitReadOnlyProductQueryRequest {
  const StoreKitReadOnlyProductQueryRequest({
    required this.providerProductIds,
    required this.requestedAt,
  });

  final Set<String> providerProductIds;
  final DateTime requestedAt;

  Set<String> get sanitizedProviderProductIds {
    return providerProductIds
        .map((id) => id.trim())
        .where((id) => id.isNotEmpty)
        .toSet();
  }
}

@immutable
class StoreKitReadOnlyProductMetadata {
  const StoreKitReadOnlyProductMetadata({
    required this.providerProductId,
    required this.localizedTitle,
    required this.localizedDescription,
    required this.displayPrice,
    required this.currencyCode,
    required this.rawPrice,
    required this.observedAt,
  });

  factory StoreKitReadOnlyProductMetadata.fromProductDetails({
    required ProductDetails productDetails,
    required DateTime observedAt,
  }) {
    return StoreKitReadOnlyProductMetadata(
      providerProductId: productDetails.id,
      localizedTitle: productDetails.title,
      localizedDescription: productDetails.description,
      displayPrice: productDetails.price,
      currencyCode: productDetails.currencyCode,
      rawPrice: productDetails.rawPrice,
      observedAt: observedAt,
    );
  }

  final String providerProductId;
  final String localizedTitle;
  final String localizedDescription;
  final String displayPrice;
  final String currencyCode;
  final double rawPrice;
  final DateTime observedAt;

  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

@immutable
class StoreKitReadOnlyProductQueryResult {
  const StoreKitReadOnlyProductQueryResult({
    required this.requestedProviderProductIds,
    required this.products,
    required this.notFoundProviderProductIds,
    required this.observedAt,
    this.errorMessage,
  });

  factory StoreKitReadOnlyProductQueryResult.fromResponse({
    required Set<String> requestedProviderProductIds,
    required ProductDetailsResponse response,
    required DateTime observedAt,
  }) {
    return StoreKitReadOnlyProductQueryResult(
      requestedProviderProductIds: requestedProviderProductIds,
      products: response.productDetails
          .map(
            (productDetails) =>
                StoreKitReadOnlyProductMetadata.fromProductDetails(
                  productDetails: productDetails,
                  observedAt: observedAt,
                ),
          )
          .toList(growable: false),
      notFoundProviderProductIds: response.notFoundIDs.toSet(),
      observedAt: observedAt,
      errorMessage: response.error?.message,
    );
  }

  factory StoreKitReadOnlyProductQueryResult.failClosed({
    required Set<String> requestedProviderProductIds,
    required DateTime observedAt,
    String? errorMessage,
  }) {
    return StoreKitReadOnlyProductQueryResult(
      requestedProviderProductIds: requestedProviderProductIds,
      products: const [],
      notFoundProviderProductIds: requestedProviderProductIds,
      observedAt: observedAt,
      errorMessage: errorMessage,
    );
  }

  final Set<String> requestedProviderProductIds;
  final List<StoreKitReadOnlyProductMetadata> products;
  final Set<String> notFoundProviderProductIds;
  final DateTime observedAt;
  final String? errorMessage;

  bool get hasDisplayEvidence => products.isNotEmpty && errorMessage == null;
  bool get canSubmitToBackend => false;
  bool get entitlementMutated => false;
  bool get settlementAttempted => false;
}

class StoreKitReadOnlyProductQueryBoundary {
  const StoreKitReadOnlyProductQueryBoundary({
    required StoreKitProductDetailsQuery queryProductDetails,
    required DateTime Function() now,
  }) : _queryProductDetails = queryProductDetails,
       _now = now;

  final StoreKitProductDetailsQuery _queryProductDetails;
  final DateTime Function() _now;

  Future<StoreKitReadOnlyProductQueryResult> queryProducts(
    StoreKitReadOnlyProductQueryRequest request,
  ) async {
    final providerProductIds = request.sanitizedProviderProductIds;
    final observedAt = _now();

    if (providerProductIds.isEmpty) {
      return StoreKitReadOnlyProductQueryResult.failClosed(
        requestedProviderProductIds: providerProductIds,
        observedAt: observedAt,
        errorMessage: 'empty_provider_product_ids',
      );
    }

    try {
      final response = await _queryProductDetails(providerProductIds);
      return StoreKitReadOnlyProductQueryResult.fromResponse(
        requestedProviderProductIds: providerProductIds,
        response: response,
        observedAt: observedAt,
      );
    } catch (_) {
      return StoreKitReadOnlyProductQueryResult.failClosed(
        requestedProviderProductIds: providerProductIds,
        observedAt: observedAt,
        errorMessage: 'product_metadata_unavailable',
      );
    }
  }
}
