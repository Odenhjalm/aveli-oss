import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/utils/slug_validator.dart';

String? publicCourseOverview(Uri? uri) {
  if (uri == null ||
      uri.hasScheme ||
      uri.hasAuthority ||
      !uri.path.startsWith('/')) {
    return null;
  }
  final parts = uri.pathSegments;
  if (parts.length != 2 || parts.first != 'course') return null;
  final slug = parts.last;
  if (!isValidSlug(slug) ||
      slug == '.' ||
      slug == '..' ||
      RegExp(r'[/\\\x00-\x1f]').hasMatch(slug)) {
    return null;
  }
  return Uri(pathSegments: ['', 'course', slug]).toString();
}

const _offerFields = {
  'special_offer_id',
  'acquisition_intent_id',
  'acquisition_intent_token',
  'expected_quote_id',
  'eligibility_id',
  'source_authority',
  'course_group_id',
  'premium_offer_family_binding_id',
};

const _receiptFields = {
  'session_id',
  'order_id',
  'purchase_order_id',
  'special_offer_order_id',
};
const _giftFields = {'kind', 'product_id', 'request_id', 'quantity'};
Set<String>? _fieldsFor(String path) {
  if (path == RoutePath.giftCardPurchase) return _giftFields;
  if (path == RoutePath.checkoutSpecialOfferAcquisition) return _offerFields;
  if (const {
    RoutePath.checkoutReturn,
    RoutePath.checkoutHostedCancel,
    RoutePath.checkoutSuccess,
    RoutePath.checkoutCancel,
  }.contains(path)) {
    return _receiptFields;
  }
  return null;
}

String? safeInternalRedirect(String? raw) {
  if (raw == null ||
      !raw.startsWith('/') ||
      raw.startsWith('//') ||
      raw.startsWith(r'/\')) {
    return null;
  }
  final uri = Uri.tryParse(raw);
  if (uri == null || uri.hasScheme || uri.hasAuthority) return null;
  return raw;
}

Map<String, String> authRedirectParameters(String? destination) {
  final safe = safeInternalRedirect(destination);
  if (safe == null) return {};
  final uri = Uri.parse(safe);
  final allowed = _fieldsFor(uri.path);
  if (allowed == null) {
    return {'redirect': safe};
  }
  final fields = _continuationFields(uri, allowed);
  if (fields == null) return {};
  return {'redirect': uri.path, ...fields};
}

bool hasConsistentReceiptReferences(Uri target) =>
    _continuationFields(target, _receiptFields) != null;

Map<String, String>? _continuationFields(
  Uri target,
  Set<String> allowed, [
  Uri? entry,
]) {
  if (target.hasFragment) return null;
  final fields = <String, String>{};
  for (final key in allowed) {
    final values = [
      ...?target.queryParametersAll[key],
      ...?entry?.queryParametersAll[key],
    ];
    if (values.isEmpty) continue;
    if (values.toSet().length != 1 || values.first.trim().isEmpty) return null;
    fields[key] = values.first;
  }
  if (allowed == _receiptFields) {
    if (fields.containsKey('special_offer_order_id') &&
        fields.containsKey('purchase_order_id')) {
      return null;
    }
    final orderIds = {
      fields['order_id'],
      fields['purchase_order_id'],
      fields['special_offer_order_id'],
    }..remove(null);
    if (orderIds.length > 1) return null;
  } else if (allowed == _giftFields) {
    if ((fields.containsKey('quantity') && fields['quantity'] != '3') || !{'course', 'special_offer'}.contains(fields['kind']) ||
        !fields.containsKey('product_id') ||
        !RegExp(r'^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$').hasMatch(fields['request_id'] ?? '')) {
      return null;
    }
  } else if (!fields.containsKey('special_offer_id') ||
      !fields.containsKey('acquisition_intent_id') ||
      !fields.containsKey('acquisition_intent_token')) {
    return null;
  }
  return fields;
}

String? readAuthRedirect(Uri entry) {
  final destinations = entry.queryParametersAll['redirect'];
  if (destinations == null || destinations.length != 1) return null;
  final safe = safeInternalRedirect(destinations.single);
  if (safe == null) return null;
  final target = Uri.parse(safe);
  final allowed = _fieldsFor(target.path);
  if (allowed == null) return safe;
  final fields = _continuationFields(target, allowed, entry);
  if (fields == null) return null;
  if (fields.isEmpty) return target.path;
  return Uri(path: target.path, queryParameters: fields).toString();
}
