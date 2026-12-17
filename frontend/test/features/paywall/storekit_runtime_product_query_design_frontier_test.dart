import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'package:aveli/features/paywall/application/storekit_evidence_models.dart';
import 'package:aveli/features/paywall/application/storekit_evidence_wrapper_runtime.dart';
import 'package:aveli/features/paywall/application/storekit_runtime_product_query_design_frontier.dart';

void main() {
  group('StoreKit read-only product query boundary', () {
    test('maps product metadata as display evidence only', () async {
      final result = await _boundary(
        response: ProductDetailsResponse(
          productDetails: [_product()],
          notFoundIDs: const [],
        ),
      ).queryProducts(_request({'ios.membership.month'}));

      expect(result.products, hasLength(1));
      expect(result.products.single.providerProductId, 'ios.membership.month');
      expect(result.products.single.localizedTitle, 'Monthly Membership');
      expect(result.products.single.localizedDescription, 'Aveli monthly plan');
      expect(result.products.single.displayPrice, r'$9.99');
      expect(result.products.single.currencyCode, 'USD');
      expect(result.products.single.rawPrice, 9.99);
      expect(result.hasDisplayEvidence, isTrue);
      _expectEvidenceOnly(result);
      _expectMetadataEvidenceOnly(result.products.single);
    });

    test('provider identifiers remain metadata only', () async {
      final result = await _boundary(
        response: ProductDetailsResponse(
          productDetails: [_product(id: 'ios.course.course1')],
          notFoundIDs: const [],
        ),
      ).queryProducts(_request({'ios.course.course1'}));

      expect(result.requestedProviderProductIds, {'ios.course.course1'});
      expect(result.products.single.providerProductId, 'ios.course.course1');
      _expectEvidenceOnly(result);
    });

    test('empty metadata request fails closed', () async {
      var called = false;
      final boundary = StoreKitReadOnlyProductQueryBoundary(
        queryProductDetails: (_) async {
          called = true;
          return ProductDetailsResponse(
            productDetails: const [],
            notFoundIDs: const [],
          );
        },
        now: () => _observedAt,
      );

      final result = await boundary.queryProducts(_request({'', '  '}));

      expect(called, isFalse);
      expect(result.products, isEmpty);
      expect(result.notFoundProviderProductIds, isEmpty);
      expect(result.errorMessage, 'empty_provider_product_ids');
      expect(result.hasDisplayEvidence, isFalse);
      _expectEvidenceOnly(result);
    });

    test('missing product metadata fails closed for requested id', () async {
      final result = await _boundary(
        response: ProductDetailsResponse(
          productDetails: const [],
          notFoundIDs: const ['ios.unknown'],
        ),
      ).queryProducts(_request({'ios.unknown'}));

      expect(result.products, isEmpty);
      expect(result.notFoundProviderProductIds, {'ios.unknown'});
      expect(result.hasDisplayEvidence, isFalse);
      _expectEvidenceOnly(result);
    });

    test('query exception fails closed without backend handoff', () async {
      final boundary = StoreKitReadOnlyProductQueryBoundary(
        queryProductDetails: (_) => Future<ProductDetailsResponse>.error(
          StateError('metadata unavailable'),
        ),
        now: () => _observedAt,
      );

      final result = await boundary.queryProducts(
        _request({'ios.membership.month'}),
      );

      expect(result.products, isEmpty);
      expect(result.notFoundProviderProductIds, {'ios.membership.month'});
      expect(result.errorMessage, 'product_metadata_unavailable');
      _expectEvidenceOnly(result);
    });

    test('canonical runtime adapter invariants remain unchanged', () {
      final result = const StoreKitRuntimeEvidenceAdapter().captureEvent(
        StoreKitRuntimeEvent(
          source: StoreKitEvidenceSource.purchase,
          status: StoreKitPurchaseStatus.success,
          localCorrelationId: 'corr-1',
          productKey: 'membership:month',
          providerProductId: 'ios.membership.month',
          observedAt: _observedAt,
          providerTransactionId: 'tx-1',
        ),
      );

      expect(result.canSubmitToBackend, isFalse);
      expect(result.entitlementMutated, isFalse);
      expect(result.settlementAttempted, isFalse);
      expect(result.envelope.safeDisplayStatus, 'pending_backend_verification');
    });
  });

  group('StoreKit read-only product query guards', () {
    test('approved file only uses plugin for read-only product metadata', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_design_frontier.dart',
      );

      expect(source, contains('package:in_app_purchase/in_app_purchase.dart'));
      expect(source, contains('queryProductDetails'));
      expect(source, contains('ProductDetails'));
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

    test('approved file has no access authority tokens', () {
      final source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_design_frontier.dart',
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

final _observedAt = DateTime.utc(2026, 5, 15, 15);

StoreKitReadOnlyProductQueryBoundary _boundary({
  required ProductDetailsResponse response,
}) {
  return StoreKitReadOnlyProductQueryBoundary(
    queryProductDetails: (_) async => response,
    now: () => _observedAt,
  );
}

StoreKitReadOnlyProductQueryRequest _request(Set<String> providerProductIds) {
  return StoreKitReadOnlyProductQueryRequest(
    providerProductIds: providerProductIds,
    requestedAt: _observedAt,
  );
}

ProductDetails _product({String id = 'ios.membership.month'}) {
  return ProductDetails(
    id: id,
    title: 'Monthly Membership',
    description: 'Aveli monthly plan',
    price: r'$9.99',
    rawPrice: 9.99,
    currencyCode: 'USD',
  );
}

void _expectEvidenceOnly(StoreKitReadOnlyProductQueryResult result) {
  expect(result.canSubmitToBackend, isFalse);
  expect(result.entitlementMutated, isFalse);
  expect(result.settlementAttempted, isFalse);
}

void _expectMetadataEvidenceOnly(StoreKitReadOnlyProductMetadata metadata) {
  expect(metadata.canSubmitToBackend, isFalse);
  expect(metadata.entitlementMutated, isFalse);
  expect(metadata.settlementAttempted, isFalse);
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
