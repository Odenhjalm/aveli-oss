import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/paywall/application/native_purchase_coordinator.dart';
import 'package:aveli/features/paywall/application/payment_path_resolver.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';

void main() {
  group('Phase N1 payment path resolver', () {
    test('web resolves to Stripe checkout path', () {
      final decision = const PaymentPathResolver().resolve(
        platform: PaymentRuntimePlatform.web,
        target: PaymentPurchaseTarget.membership(interval: 'month'),
      );

      expect(decision.kind, PaymentPathKind.stripeCheckout);
      expect(decision.usesStripeCheckout, isTrue);
      expect(decision.usesNativePrepare, isFalse);
    });

    test('iOS resolves to native prepare path', () {
      final decision = const PaymentPathResolver().resolve(
        platform: PaymentRuntimePlatform.ios,
        target: PaymentPurchaseTarget.course(courseId: 'course-1'),
      );

      expect(decision.kind, PaymentPathKind.nativePrepare);
      expect(decision.usesNativePrepare, isTrue);
      expect(decision.usesStripeCheckout, isFalse);
    });

    test('Android resolves to native prepare path', () {
      final decision = const PaymentPathResolver().resolve(
        platform: PaymentRuntimePlatform.android,
        target: PaymentPurchaseTarget.membership(interval: 'year'),
      );

      expect(decision.kind, PaymentPathKind.nativePrepare);
      expect(decision.usesNativePrepare, isTrue);
      expect(decision.usesStripeCheckout, isFalse);
    });

    test('native disabled fails closed without Stripe fallback', () {
      final decision = const PaymentPathResolver().resolve(
        platform: PaymentRuntimePlatform.ios,
        target: PaymentPurchaseTarget.membership(interval: 'month'),
        nativePaymentsEnabled: false,
      );

      expect(decision.kind, PaymentPathKind.unavailable);
      expect(decision.reason, 'native_payments_disabled');
      expect(decision.usesStripeCheckout, isFalse);
    });
  });

  group('Phase N1 native prepare API', () {
    test('posts prepare request and parses iOS response', () async {
      final requests = <RequestOptions>[];
      final api = NativePaymentApi(
        _recordingClient((options) async {
          requests.add(options);
          return _jsonResponse({
            'product_key': 'membership:month',
            'provider_product_id': 'ios.product.month',
            'app_account_token': '00000000-0000-0000-0000-000000000001',
          });
        }),
      );

      final response = await api.preparePurchase(
        NativePurchasePrepareRequest.membership(
          interval: 'month',
          platform: NativePaymentPlatform.ios,
        ),
      );

      expect(requests, hasLength(1));
      expect(requests.single.path, ApiPaths.nativePaymentsPrepare);
      expect(requests.single.data, {
        'membership_interval': 'month',
        'platform': 'ios',
      });
      expect(response.productKey, 'membership:month');
      expect(response.providerProductId, 'ios.product.month');
      expect(response.appAccountToken, '00000000-0000-0000-0000-000000000001');
      expect(response.obfuscatedExternalAccountId, isNull);
    });

    test('posts course prepare request and parses Android response', () async {
      final requests = <RequestOptions>[];
      final api = NativePaymentApi(
        _recordingClient((options) async {
          requests.add(options);
          return _jsonResponse({
            'product_key': 'course:course-1:purchase',
            'provider_product_id': 'android.product.course1',
            'obfuscated_external_account_id': 'binding-1',
          });
        }),
      );

      final response = await api.preparePurchase(
        NativePurchasePrepareRequest.course(
          courseId: 'course-1',
          platform: NativePaymentPlatform.android,
        ),
      );

      expect(requests, hasLength(1));
      expect(requests.single.path, ApiPaths.nativePaymentsPrepare);
      expect(requests.single.data, {
        'course_id': 'course-1',
        'platform': 'android',
      });
      expect(response.productKey, 'course:course-1:purchase');
      expect(response.providerProductId, 'android.product.course1');
      expect(response.obfuscatedExternalAccountId, 'binding-1');
      expect(response.appAccountToken, isNull);
    });
  });

  group('Phase N1 native Apple verification API', () {
    test('serializes signed StoreKit transaction JWS without receipt data', () {
      final evidence = NativeApplePurchaseEvidence(
        productId: 'org.example.membership.monthly',
        transactionId: '100000000000001',
        originalTransactionId: '100000000000000',
        appAccountToken: '00000000-0000-0000-0000-000000000001',
        signedTransactionJws: 'signed-transaction-jws',
        rawPayloadReference: 'storekit:100000000000001',
        eventType: NativeApplePurchaseEventType.purchase,
      );

      expect(evidence.toJson(), {
        'product_id': 'org.example.membership.monthly',
        'transaction_id': '100000000000001',
        'original_transaction_id': '100000000000000',
        'app_account_token': '00000000-0000-0000-0000-000000000001',
        'signed_transaction_jws': 'signed-transaction-jws',
        'raw_payload_reference': 'storekit:100000000000001',
        'event_type': 'purchase',
      });
    });

    test('serializes signed StoreKit transaction JWS without client hints', () {
      final evidence = NativeApplePurchaseEvidence(
        signedTransactionJws: 'signed-transaction-jws',
        eventType: NativeApplePurchaseEventType.restore,
      );

      expect(evidence.toJson(), {
        'signed_transaction_jws': 'signed-transaction-jws',
        'event_type': 'restore',
      });
    });

    test('keeps receipt data as temporary fallback evidence', () {
      final evidence = NativeApplePurchaseEvidence(
        productId: 'org.example.membership.monthly',
        transactionId: '100000000000001',
        appAccountToken: '00000000-0000-0000-0000-000000000001',
        receiptData: 'legacy-receipt-data',
        rawPayloadReference: 'storekit:100000000000001',
        eventType: NativeApplePurchaseEventType.restore,
      );

      expect(evidence.toJson(), {
        'product_id': 'org.example.membership.monthly',
        'transaction_id': '100000000000001',
        'app_account_token': '00000000-0000-0000-0000-000000000001',
        'receipt_data': 'legacy-receipt-data',
        'raw_payload_reference': 'storekit:100000000000001',
        'event_type': 'restore',
      });
    });

    test('rejects evidence without JWS or receipt fallback', () {
      expect(
        () => NativeApplePurchaseEvidence(
          productId: 'org.example.membership.monthly',
          transactionId: '100000000000001',
          appAccountToken: '00000000-0000-0000-0000-000000000001',
          rawPayloadReference: 'storekit:100000000000001',
          eventType: NativeApplePurchaseEventType.purchase,
        ),
        throwsA(isA<ArgumentError>()),
      );
    });

    test('rejects receipt fallback evidence without transaction ID', () {
      expect(
        () => NativeApplePurchaseEvidence(
          productId: 'org.example.membership.monthly',
          appAccountToken: '00000000-0000-0000-0000-000000000001',
          receiptData: 'legacy-receipt-data',
          rawPayloadReference: 'storekit:missing-transaction',
          eventType: NativeApplePurchaseEventType.restore,
        ),
        throwsA(isA<ArgumentError>()),
      );
    });

    test('posts signed transaction JWS to Apple verify endpoint', () async {
      final requests = <RequestOptions>[];
      final api = NativePaymentApi(
        _recordingClient((options) async {
          requests.add(options);
          return _jsonResponse({
            'provider': 'apple_iap',
            'status': 'settled',
            'detail': 'apple_membership_settled',
            'settleable': false,
          });
        }),
      );

      final response = await api.verifyApplePurchase(
        NativeApplePurchaseEvidence(
          productId: 'org.example.membership.monthly',
          transactionId: '100000000000001',
          appAccountToken: '00000000-0000-0000-0000-000000000001',
          signedTransactionJws: 'signed-transaction-jws',
          rawPayloadReference: 'storekit:100000000000001',
          eventType: NativeApplePurchaseEventType.purchase,
        ),
      );

      expect(response.accepted, isTrue);
      expect(requests, hasLength(1));
      expect(requests.single.path, ApiPaths.nativePaymentsAppleVerify);
      expect(requests.single.data, {
        'product_id': 'org.example.membership.monthly',
        'transaction_id': '100000000000001',
        'app_account_token': '00000000-0000-0000-0000-000000000001',
        'signed_transaction_jws': 'signed-transaction-jws',
        'raw_payload_reference': 'storekit:100000000000001',
        'event_type': 'purchase',
      });
    });

    test('extracts safe diagnostics from Apple verify 422 response', () {
      final requestOptions = RequestOptions(
        path: ApiPaths.nativePaymentsAppleVerify,
      );
      final error = DioException(
        requestOptions: requestOptions,
        response: Response<dynamic>(
          requestOptions: requestOptions,
          statusCode: 422,
          data: const {'detail': 'apple_jws_invalid_signature'},
          headers: Headers.fromMap({
            'x-request-id': ['req-apple-verify-422'],
            nativeAppleVerifyFlowIdHeader: [
              '096336bd-d958-5c37-b032-80f0a2ed9563',
            ],
            nativeAppleVerifyStageHeader: ['VERIFY_FAILURE'],
          }),
        ),
        type: DioExceptionType.badResponse,
      );

      final diagnostics = nativeAppleVerifyFailureDiagnosticsFrom(
        AppFailure.from(error),
      );

      expect(diagnostics, isNotNull);
      expect(diagnostics!.httpStatusCode, 422);
      expect(diagnostics.detail, 'apple_jws_invalid_signature');
      expect(diagnostics.flowId, '096336bd-d958-5c37-b032-80f0a2ed9563');
      expect(diagnostics.verificationStage, 'VERIFY_FAILURE');
      expect(diagnostics.requestId, 'req-apple-verify-422');
    });

    test('extracts diagnostics from nested Apple verify error payload', () {
      final requestOptions = RequestOptions(
        path: ApiPaths.nativePaymentsAppleVerify,
      );
      final error = DioException(
        requestOptions: requestOptions,
        response: Response<dynamic>(
          requestOptions: requestOptions,
          statusCode: 422,
          data: const {
            'detail': {
              'detail': 'apple_jws_chain_invalid',
              'flow_id': '22222222-3333-4333-8444-555555555555',
              'verification_stage': 'VERIFY_FAILURE',
            },
          },
        ),
        type: DioExceptionType.badResponse,
      );

      final diagnostics = nativeAppleVerifyFailureDiagnosticsFrom(error);

      expect(diagnostics, isNotNull);
      expect(diagnostics!.httpStatusCode, 422);
      expect(diagnostics.detail, 'apple_jws_chain_invalid');
      expect(diagnostics.flowId, '22222222-3333-4333-8444-555555555555');
      expect(diagnostics.verificationStage, 'VERIFY_FAILURE');
    });

    test('redacts unsafe Apple verify response detail diagnostics', () {
      final requestOptions = RequestOptions(
        path: ApiPaths.nativePaymentsAppleVerify,
      );
      final error = DioException(
        requestOptions: requestOptions,
        response: Response<dynamic>(
          requestOptions: requestOptions,
          statusCode: 422,
          data: const {'detail': 'header.payload.signature'},
        ),
        type: DioExceptionType.badResponse,
      );

      final diagnostics = nativeAppleVerifyFailureDiagnosticsFrom(error);

      expect(diagnostics, isNotNull);
      expect(diagnostics!.httpStatusCode, 422);
      expect(diagnostics.detail, 'redacted_signed_payload');
    });
  });

  group('Phase N1 native purchase coordinator', () {
    test('native prepare success does not unlock content', () async {
      final client = _FakeNativePrepareClient(
        response: const NativePurchasePrepareResponse(
          productKey: 'membership:month',
          providerProductId: 'ios.product.month',
          appAccountToken: '00000000-0000-0000-0000-000000000001',
        ),
      );
      final coordinator = NativePurchaseCoordinator(api: client);

      final result = await coordinator.prepare(
        target: PaymentPurchaseTarget.membership(interval: 'month'),
        platform: NativePaymentPlatform.ios,
      );

      expect(
        result.status,
        NativePurchaseCoordinatorStatus.nativePurchasePreparedButSdkUnavailable,
      );
      expect(result.entitlementMutated, isFalse);
      expect(result.settlementAttempted, isFalse);
      expect(result.prepareResponse?.productKey, 'membership:month');
      expect(client.requests.single.toJson(), {
        'membership_interval': 'month',
        'platform': 'ios',
      });
    });

    test('native prepare failure fails closed', () async {
      final coordinator = NativePurchaseCoordinator(
        api: _FakeNativePrepareClient(
          failure: UnexpectedFailure(message: 'native prepare failed'),
        ),
      );

      final result = await coordinator.prepare(
        target: PaymentPurchaseTarget.course(courseId: 'course-1'),
        platform: NativePaymentPlatform.android,
      );

      expect(result.status, NativePurchaseCoordinatorStatus.failedClosed);
      expect(result.entitlementMutated, isFalse);
      expect(result.settlementAttempted, isFalse);
      expect(result.prepareResponse, isNull);
      expect(result.failure, isA<UnexpectedFailure>());
    });
  });

  group('Phase N1 regression guards', () {
    test('native store plugin substrate does not activate runtime behavior', () {
      final substrateSource = _readRepoSource('frontend/pubspec.yaml');
      expect(substrateSource, contains('in_app_purchase'));

      final nativePaymentRuntimeSource = [
        _readFrontendSource(
          'lib/features/paywall/data/native_payment_api.dart',
        ),
        _readFrontendSource(
          'lib/features/paywall/application/payment_path_resolver.dart',
        ),
        _readFrontendSource(
          'lib/features/paywall/application/native_purchase_coordinator.dart',
        ),
      ].join('\n');
      final storeKitRuntimeAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime.dart',
      );
      final storeKitProductQuerySource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_design_frontier.dart',
      );
      final storeKitProductMetadataUiSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_product_metadata_ui_adapter.dart',
      );
      final storeKitTransactionEvidenceSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_transaction_evidence_adapter.dart',
      );
      final storeKitTransactionEvidenceRuntimeSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_transaction_evidence_runtime.dart',
      );
      final storeKitRuntimeListenerAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_listener_adapter.dart',
      );
      final storeKitRuntimeEventAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_adapter.dart',
      );
      final storeKitRuntimePluginEventBridgeSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_evidence_wrapper_runtime_plugin.dart',
      );
      final storeKitRuntimePurchaseRestoreAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_purchase_restore_adapter.dart',
      );
      final storeKitRuntimeReconciliationAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_reconciliation_adapter.dart',
      );
      final storeKitRuntimeTransactionProductAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_transaction_product_adapter.dart',
      );
      final storeKitReadOnlyPluginAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_readonly_plugin_adapter.dart',
      );
      final storeKitRuntimeEventHandlerSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_handler.dart',
      );
      final storeKitRuntimePluginEventHandlerBridgeSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_plugin_event_bridge.dart',
      );
      final storeKitRuntimeEventPluginAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_plugin_adapter.dart',
      );
      final storeKitRuntimeEventAdapterV2Source = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_adapter_v2.dart',
      );
      final storeKitRuntimeAggregationAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_aggregation_adapter.dart',
      );
      final storeKitRuntimeTransactionProductNormalizerSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_transaction_product_normalizer.dart',
      );
      final storeKitRuntimePluginBridgingAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_plugin_bridging_adapter.dart',
      );
      final storeKitRuntimeEventPluginBridgingAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_event_plugin_bridging_adapter.dart',
      );
      final storeKitRuntimeAggregationBridgingAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_aggregation_bridging_adapter.dart',
      );
      final storeKitRuntimeProductQueryBridgingAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_product_query_bridging_adapter.dart',
      );
      final storeKitRuntimeProductTransactionNormalizationBridgingAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_product_transaction_normalization_bridging_adapter.dart',
          );
      final storeKitRuntimeProductTransactionNormalizationPluginBridgingAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_product_transaction_normalization_plugin_bridging_adapter.dart',
          );
      final storeKitRuntimeProductQueryNormalizedAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_product_query_normalized_adapter.dart',
          );
      final storeKitRuntimeProductTransactionPluginBridgingAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_product_transaction_plugin_bridging_adapter.dart',
          );
      final storeKitRuntimeReadOnlyProductQueryAdapterSource = _readFrontendSource(
        'lib/features/paywall/application/storekit_runtime_readonly_product_query_adapter.dart',
      );
      final storeKitRuntimeProductTransactionAggregationAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_product_transaction_aggregation_adapter.dart',
          );
      final storeKitRuntimeListenerTransactionAggregationAdapterSource =
          _readFrontendSource(
            'lib/features/paywall/application/storekit_runtime_listener_transaction_aggregation_adapter.dart',
          );

      const forbiddenNativePaymentRuntimeTokens = [
        'package:in_app_purchase',
        'InAppPurchase.instance',
        'queryProductDetails',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'ProductDetails',
        'StoreKit',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenNativePaymentRuntimeTokens) {
        expect(
          nativePaymentRuntimeSource,
          isNot(contains(token)),
          reason: 'contains $token',
        );
      }

      const forbiddenStoreKitRuntimeAdapterTokens = [
        'package:in_app_purchase',
        'InAppPurchase.instance',
        'queryProductDetails',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'ProductDetails',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenStoreKitRuntimeAdapterTokens) {
        expect(
          storeKitRuntimeAdapterSource,
          isNot(contains(token)),
          reason: 'canonical StoreKit runtime adapter contains $token',
        );
      }

      expect(
        storeKitProductQuerySource,
        contains('package:in_app_purchase/in_app_purchase.dart'),
      );
      expect(storeKitProductQuerySource, contains('queryProductDetails'));
      expect(storeKitProductQuerySource, contains('ProductDetails'));
      expect(
        storeKitReadOnlyPluginAdapterSource,
        contains('package:in_app_purchase/in_app_purchase.dart'),
      );
      expect(storeKitReadOnlyPluginAdapterSource, contains('ProductDetails'));

      const forbiddenStoreKitProductQueryTokens = [
        'InAppPurchase.instance',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenStoreKitProductQueryTokens) {
        expect(
          storeKitProductQuerySource,
          isNot(contains(token)),
          reason: 'read-only StoreKit product query contains $token',
        );
      }

      const forbiddenStoreKitReadOnlyPluginAdapterTokens = [
        'queryProductDetails',
        'InAppPurchase.instance',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenStoreKitReadOnlyPluginAdapterTokens) {
        expect(
          storeKitReadOnlyPluginAdapterSource,
          isNot(contains(token)),
          reason: 'read-only StoreKit plugin adapter contains $token',
        );
      }

      const forbiddenStoreKitProductMetadataUiTokens = [
        'package:in_app_purchase',
        'queryProductDetails',
        'ProductDetails',
        'InAppPurchase.instance',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenStoreKitProductMetadataUiTokens) {
        expect(
          storeKitProductMetadataUiSource,
          isNot(contains(token)),
          reason: 'StoreKit product metadata UI adapter contains $token',
        );
      }

      const forbiddenStoreKitTransactionEvidenceTokens = [
        'package:in_app_purchase',
        'queryProductDetails',
        'ProductDetails',
        'InAppPurchase.instance',
        'buyConsumable',
        'buyNonConsumable',
        'restorePurchases',
        'purchaseStream',
        'PurchaseDetails',
        'BillingClient',
        'SKPayment',
        'MethodChannel',
        'EventChannel',
        'flutter_stripe',
        '/api/native-payments/apple/verify',
        '/api/native-payments/apple/restore',
        '/api/native-payments/google/verify',
        '/api/native-payments/google/restore',
        '/api/native-payments/status',
        '/api/native-payments/reconcile',
        'grantAccess',
        'courseAccessGranted',
        'membershipActive',
        'canEnterApp',
        'projectMembership',
        'projectEnrollment',
        'paymentRecorded',
        'isSettled',
      ];

      for (final token in forbiddenStoreKitTransactionEvidenceTokens) {
        expect(
          storeKitTransactionEvidenceSource,
          isNot(contains(token)),
          reason: 'StoreKit transaction evidence adapter contains $token',
        );
        expect(
          storeKitTransactionEvidenceRuntimeSource,
          isNot(contains(token)),
          reason: 'StoreKit transaction evidence runtime contains $token',
        );
        expect(
          storeKitRuntimeListenerAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime listener adapter contains $token',
        );
        expect(
          storeKitRuntimeEventAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime event adapter contains $token',
        );
        expect(
          storeKitRuntimePluginEventBridgeSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime plugin event bridge contains $token',
        );
        expect(
          storeKitRuntimePurchaseRestoreAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime purchase/restore adapter contains $token',
        );
        expect(
          storeKitRuntimeReconciliationAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime reconciliation adapter contains $token',
        );
        expect(
          storeKitRuntimeTransactionProductAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime transaction/product adapter contains $token',
        );
        expect(
          storeKitRuntimeEventHandlerSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime event handler contains $token',
        );
        expect(
          storeKitRuntimePluginEventHandlerBridgeSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime plugin event handler bridge contains $token',
        );
        expect(
          storeKitRuntimeEventPluginAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime event plugin adapter contains $token',
        );
        expect(
          storeKitRuntimeEventAdapterV2Source,
          isNot(contains(token)),
          reason: 'StoreKit runtime event adapter V2 contains $token',
        );
        expect(
          storeKitRuntimeAggregationAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime aggregation adapter contains $token',
        );
        expect(
          storeKitRuntimeTransactionProductNormalizerSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime transaction/product normalizer contains $token',
        );
        expect(
          storeKitRuntimePluginBridgingAdapterSource,
          isNot(contains(token)),
          reason: 'StoreKit runtime plugin bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeEventPluginBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime event/plugin bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeAggregationBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime aggregation bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeProductQueryBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product query bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeProductTransactionNormalizationBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product/transaction normalization bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeProductTransactionNormalizationPluginBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product/transaction normalization plugin bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeProductQueryNormalizedAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product query normalized adapter contains $token',
        );
        expect(
          storeKitRuntimeProductTransactionPluginBridgingAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product/transaction plugin bridging adapter contains $token',
        );
        expect(
          storeKitRuntimeReadOnlyProductQueryAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime read-only product query adapter contains $token',
        );
        expect(
          storeKitRuntimeProductTransactionAggregationAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime product/transaction aggregation adapter contains $token',
        );
        expect(
          storeKitRuntimeListenerTransactionAggregationAdapterSource,
          isNot(contains(token)),
          reason:
              'StoreKit runtime listener/transaction aggregation adapter contains $token',
        );
      }
    });

    test('Stripe web checkout APIs remain unchanged', () async {
      final requests = <RequestOptions>[];
      final checkout = CheckoutApi(
        _recordingClient((options) async {
          requests.add(options);
          if (options.path == ApiPaths.checkoutCreate) {
            return _jsonResponse({
              'url': 'https://checkout.test/course',
              'session_id': 'cs_course',
              'order_id': 'order_course',
            });
          }
          if (options.path == ApiPaths.billingCreateSubscription) {
            return _jsonResponse({
              'client_secret': 'cs_secret_membership',
              'session_id': 'cs_membership',
              'order_id': 'order_membership',
            });
          }
          fail('Unexpected request path: ${options.path}');
        }),
      );

      await checkout.createCourseCheckout(slug: 'course-slug');
      await checkout.createMembershipCheckout(interval: 'month');

      expect(requests.map((request) => request.path), [
        ApiPaths.checkoutCreate,
        ApiPaths.billingCreateSubscription,
      ]);
      expect(requests.first.data, {'slug': 'course-slug'});
      expect(requests.last.data, {'interval': 'month'});
    });
  });
}

class _FakeNativePrepareClient implements NativePurchasePrepareClient {
  _FakeNativePrepareClient({this.response, this.failure});

  final NativePurchasePrepareResponse? response;
  final AppFailure? failure;
  final List<NativePurchasePrepareRequest> requests = [];

  @override
  Future<NativePurchasePrepareResponse> preparePurchase(
    NativePurchasePrepareRequest request,
  ) async {
    requests.add(request);
    final failure = this.failure;
    if (failure != null) {
      throw failure;
    }
    return response!;
  }
}

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

ApiClient _recordingClient(
  Future<ResponseBody> Function(RequestOptions options) handler,
) {
  final client = ApiClient(
    baseUrl: 'http://localhost',
    tokenStorage: _FakeTokenStorage(),
  );
  client.raw.httpClientAdapter = _RecordingAdapter(handler);
  return client;
}

ResponseBody _jsonResponse(Map<String, Object?> payload) {
  return ResponseBody.fromString(
    jsonEncode(payload),
    200,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

String _readFrontendSource(String frontendRelativePath) {
  return _readRepoSource('frontend/$frontendRelativePath');
}

String _readRepoSource(String repoRelativePath) {
  final candidates = [File(repoRelativePath), File('../$repoRelativePath')];
  for (final file in candidates) {
    if (file.existsSync()) {
      return file.readAsStringSync();
    }
  }
  fail('Source file not found: $repoRelativePath');
}
