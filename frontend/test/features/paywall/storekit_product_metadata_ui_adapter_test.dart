import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/paywall/application/storekit_product_metadata_ui_adapter.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_product_query_design_frontier.dart';

void main() {
  group('StoreKit product metadata UI adapter', () {
    test('maps metadata into display-only items', () {
      final result = const StoreKitProductMetadataUiAdapter().adapt([
        _metadata(),
      ]);

      expect(result.hasDisplayItems, isTrue);
      expect(result.items, hasLength(1));
      expect(result.items.single.providerProductId, 'ios.membership.month');
      expect(result.items.single.title, 'Monthly Membership');
      expect(result.items.single.description, 'Aveli monthly plan');
      expect(result.items.single.displayPrice, r'$9.99');
      expect(result.items.single.currencyCode, 'USD');
      expect(result.items.single.rawPrice, 9.99);
      _expectResultEvidenceOnly(result);
      _expectItemEvidenceOnly(result.items.single);
    });

    test('provider identifiers remain display metadata only', () {
      final result = const StoreKitProductMetadataUiAdapter().adapt([
        _metadata(providerProductId: 'ios.course.course1'),
      ]);

      expect(result.items.single.providerProductId, 'ios.course.course1');
      _expectResultEvidenceOnly(result);
      _expectItemEvidenceOnly(result.items.single);
    });

    test('empty metadata fails closed', () {
      final result = const StoreKitProductMetadataUiAdapter().adapt(const []);

      expect(result.items, isEmpty);
      expect(result.reason, 'metadata_unavailable');
      expect(result.hasDisplayItems, isFalse);
      _expectResultEvidenceOnly(result);
    });

    test('incomplete metadata is not rendered', () {
      final result = const StoreKitProductMetadataUiAdapter().adapt([
        _metadata(providerProductId: ''),
        _metadata(title: ''),
        _metadata(displayPrice: ''),
        _metadata(currencyCode: ''),
      ]);

      expect(result.items, isEmpty);
      expect(result.reason, 'metadata_unavailable');
      _expectResultEvidenceOnly(result);
    });
  });

  group('StoreKit product metadata UI adapter guards', () {
    test('implementation has no runtime plugin or backend route calls', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_product_metadata_ui_adapter.dart',
      );

      expect(source, isNot(contains('package:in_app_purchase')));
      expect(source, isNot(contains('queryProductDetails')));
      expect(source, isNot(contains('ProductDetails')));
      expect(source, isNot(contains('InAppPurchase.instance')));
      expect(source, isNot(contains('buyConsumable')));
      expect(source, isNot(contains('buyNonConsumable')));
      expect(source, isNot(contains('restorePurchases')));
      expect(source, isNot(contains('purchaseStream')));
      expect(source, isNot(contains('PurchaseDetails')));
      expect(source, isNot(contains('MethodChannel')));
      expect(source, isNot(contains('EventChannel')));
      expect(source, isNot(contains('/api/native-payments/apple/verify')));
      expect(source, isNot(contains('/api/native-payments/apple/restore')));
      expect(source, isNot(contains('/api/native-payments/google/verify')));
      expect(source, isNot(contains('/api/native-payments/google/restore')));
      expect(source, isNot(contains('/api/native-payments/status')));
      expect(source, isNot(contains('/api/native-payments/reconcile')));
    });

    test('implementation has no authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_product_metadata_ui_adapter.dart',
      );

      const forbiddenTokens = [
        'hasAccess',
        'isEntitled',
        'membershipActive',
        'courseAccessGranted',
        'canEnterApp',
        'isSettled',
        'paymentRecorded',
        'grantAccess',
        'grantCourseAccess',
        'createCourseEnrollment',
        'upsertMembership',
        'projectMembership',
        'projectEnrollment',
      ];

      for (final token in forbiddenTokens) {
        expect(source, isNot(contains(token)), reason: 'contains $token');
      }
    });
  });
}

final _observedAt = DateTime.utc(2026, 5, 15, 16);

StoreKitReadOnlyProductMetadata _metadata({
  String providerProductId = 'ios.membership.month',
  String title = 'Monthly Membership',
  String description = 'Aveli monthly plan',
  String displayPrice = r'$9.99',
  String currencyCode = 'USD',
}) {
  return StoreKitReadOnlyProductMetadata(
    providerProductId: providerProductId,
    localizedTitle: title,
    localizedDescription: description,
    displayPrice: displayPrice,
    currencyCode: currencyCode,
    rawPrice: 9.99,
    observedAt: _observedAt,
  );
}

void _expectResultEvidenceOnly(StoreKitProductMetadataDisplayResult result) {
  expect(result.canSubmitToBackend, isFalse);
  expect(result.entitlementMutated, isFalse);
  expect(result.settlementAttempted, isFalse);
}

void _expectItemEvidenceOnly(StoreKitProductMetadataDisplayItem item) {
  expect(item.canSubmitToBackend, isFalse);
  expect(item.entitlementMutated, isFalse);
  expect(item.settlementAttempted, isFalse);
}

String _readFrontendSource(String frontendRelativePath) {
  return _readRepoSource('frontend/$frontendRelativePath');
}

String _readRepoSource(String repoRelativePath) {
  final file = File('../$repoRelativePath');
  if (!file.existsSync()) {
    throw StateError('Missing source file: $repoRelativePath');
  }
  return file.readAsStringSync();
}
