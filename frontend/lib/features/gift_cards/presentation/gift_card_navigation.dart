import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';

String? giftCardLocation(String? location) {
  if (location == null) return null;
  final uri = Uri.tryParse(location);
  if (uri == null || uri.hasScheme || uri.hasAuthority || uri.hasFragment) {
    return null;
  }
  if ({
    RoutePath.giftCards,
    RoutePath.giftCardRedeem,
    RoutePath.giftPackages,
  }.contains(uri.path)) {
    return uri.hasQuery ? null : uri.path;
  }
  if (uri.path == RoutePath.giftCardPurchase) {
    final kind = GiftProductKind.parse(uri.queryParameters['kind']);
    final product = uri.queryParameters['product_id'];
    final requestId = uri.queryParameters['request_id'];
    if (kind == null ||
        product == null ||
        product.trim().isEmpty ||
        product.length > 200 ||
        product.contains(RegExp(r'[/\\\x00-\x1f]')) ||
        (kind == GiftProductKind.specialOffer && !isGiftRequestId(product)) ||
        (uri.queryParameters.containsKey('quantity') &&
            uri.queryParameters['quantity'] != '3') ||
        (requestId != null && !isGiftRequestId(requestId)) ||
        uri.queryParametersAll.values.any((values) => values.length != 1) ||
        uri.queryParameters.keys.any(
          (key) =>
              !{'kind', 'product_id', 'request_id', 'quantity'}.contains(key),
        )) {
      return null;
    }
    return uri.toString();
  }
  final parts = uri.pathSegments;
  if (parts.length == 3 &&
      parts[0] == 'presentkort' &&
      parts[1] == 'order' &&
      isGiftRequestId(parts[2])) {
    if (uri.queryParameters.keys.any(
      (key) => !{'cancelled', 'canceled'}.contains(key),
    )) {
      return null;
    }
    return uri.toString();
  }
  return null;
}

String? initialGiftCardLocation({
  required bool isWeb,
  required String platformRouteName,
  required Uri baseUri,
}) {
  final platform = giftCardLocation(platformRouteName);
  if (platform != null) return platform;
  if (!isWeb) return null;
  return giftCardLocation(
    baseUri.fragment.startsWith('/')
        ? baseUri.fragment
        : Uri(
            path: baseUri.path,
            query: baseUri.hasQuery ? baseUri.query : null,
          ).toString(),
  );
}
