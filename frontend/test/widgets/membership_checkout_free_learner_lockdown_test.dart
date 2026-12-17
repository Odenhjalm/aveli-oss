import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/payments/presentation/embedded_membership_checkout_surface.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

const _freeLearnerIosReleaseConfig = AppConfig(
  apiBaseUrl: 'https://studio.example.invalid',
  subscriptionsEnabled: false,
  releasePosture: 'free_learner',
  iosRuntime: true,
);

void main() {
  testWidgets(
    'free learner iOS membership screen does not touch StoreKit or expose purchase actions',
    (tester) async {
      final previousDebugPrint = debugPrint;
      debugPrint = (String? message, {int? wrapWidth}) {};
      try {
        final iap = _RecordingStoreKitIapClient();
        addTearDown(iap.dispose);

        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              ..._fallbackAppShellRenderInputOverrides(),
              appConfigProvider.overrideWithValue(_freeLearnerIosReleaseConfig),
              storeKitIapClientProvider.overrideWithValue(iap),
            ],
            child: const MaterialApp(home: MembershipCheckoutScreen()),
          ),
        );
        await tester.pump();

        expect(
          find.byKey(
            const ValueKey<String>('free-learner-ios-membership-lockdown'),
          ),
          findsOneWidget,
        );
        expect(find.byType(EmbeddedMembershipCheckoutSurface), findsNothing);
        expect(find.textContaining('Månadsmedlemskap'), findsNothing);
        expect(find.textContaining('Årsmedlemskap'), findsNothing);
        expect(find.textContaining('Återställ köp'), findsNothing);
        expect(find.textContaining('Köp'), findsNothing);
        expect(find.textContaining('checkout'), findsNothing);
        expect(iap.purchaseStreamReads, 0);
        expect(iap.isAvailableCalls, 0);
        expect(iap.queryProductDetailsCalls, 0);
        expect(iap.buyNonConsumableCalls, 0);
        expect(iap.restorePurchasesCalls, 0);
        expect(tester.takeException(), isNull);
      } finally {
        debugPrint = previousDebugPrint;
      }
    },
  );

  test('free learner iOS Stripe checkout initiation fails closed', () async {
    final adapter = _RecordingAdapter();
    final api = CheckoutApi(
      _apiClient(adapter),
      purchasesEnabled:
          _freeLearnerIosReleaseConfig.stripePurchaseInitiationEnabled,
    );

    expect(_freeLearnerIosReleaseConfig.stripePurchaseInitiationEnabled, false);
    await expectLater(
      api.createMembershipCheckout(interval: 'month'),
      throwsA(
        isA<ConfigurationFailure>().having(
          (failure) => failure.code,
          'code',
          'beta_purchases_disabled',
        ),
      ),
    );
    expect(adapter.requests, isEmpty);
  });

  test('free learner iOS native purchase initiation fails closed', () async {
    final adapter = _RecordingAdapter();
    final api = NativePaymentApi(
      _apiClient(adapter),
      purchasesEnabled: _freeLearnerIosReleaseConfig.purchasesEnabled,
    );

    expect(_freeLearnerIosReleaseConfig.purchasesEnabled, false);
    await expectLater(
      api.prepareMembershipPurchase(
        interval: 'month',
        platform: NativePaymentPlatform.ios,
      ),
      throwsA(
        isA<ConfigurationFailure>().having(
          (failure) => failure.code,
          'code',
          'beta_purchases_disabled',
        ),
      ),
    );
    await expectLater(
      api.verifyApplePurchase(
        NativeApplePurchaseEvidence(
          productId: storeKitMembershipMonthlyProductId,
          transactionId: 'tx-test',
          appAccountToken: 'app-account-token',
          receiptData: 'receipt-data',
          rawPayloadReference: 'raw-payload-reference',
          eventType: NativeApplePurchaseEventType.purchase,
        ),
      ),
      throwsA(
        isA<ConfigurationFailure>().having(
          (failure) => failure.code,
          'code',
          'beta_purchases_disabled',
        ),
      ),
    );
    expect(adapter.requests, isEmpty);
  });
}

List<Override> _fallbackAppShellRenderInputOverrides() {
  return [
    brandLogoRenderInputProvider.overrideWith((ref) async {
      throw StateError('test logo unavailable');
    }),
    uiBackgroundRenderInputProvider.overrideWith((ref, key) async {
      throw StateError('test background unavailable');
    }),
  ];
}

ApiClient _apiClient(_RecordingAdapter adapter) {
  final client = ApiClient(
    baseUrl: 'https://api.test',
    tokenStorage: _FakeTokenStorage(),
  );
  client.raw.httpClientAdapter = adapter;
  return client;
}

class _RecordingStoreKitIapClient implements StoreKitIapClient {
  final StreamController<List<PurchaseDetails>> _controller =
      StreamController<List<PurchaseDetails>>.broadcast();

  int purchaseStreamReads = 0;
  int isAvailableCalls = 0;
  int queryProductDetailsCalls = 0;
  int buyNonConsumableCalls = 0;
  int restorePurchasesCalls = 0;

  @override
  Stream<List<PurchaseDetails>> get purchaseStream {
    purchaseStreamReads += 1;
    return _controller.stream;
  }

  @override
  Future<bool> isAvailable() async {
    isAvailableCalls += 1;
    return true;
  }

  @override
  Future<ProductDetailsResponse> queryProductDetails(
    Set<String> productIds,
  ) async {
    queryProductDetailsCalls += 1;
    return ProductDetailsResponse(
      productDetails: const <ProductDetails>[],
      notFoundIDs: productIds.toList(),
    );
  }

  @override
  Future<bool> buyNonConsumable({required PurchaseParam purchaseParam}) async {
    buyNonConsumableCalls += 1;
    return false;
  }

  @override
  Future<void> completePurchase(PurchaseDetails purchase) async {}

  @override
  Future<void> restorePurchases({String? applicationUserName}) async {
    restorePurchasesCalls += 1;
  }

  Future<void> dispose() {
    return _controller.close();
  }
}

class _RecordingAdapter implements HttpClientAdapter {
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    throw StateError(
      'HTTP should not be called by free learner purchase tests',
    );
  }
}

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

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
