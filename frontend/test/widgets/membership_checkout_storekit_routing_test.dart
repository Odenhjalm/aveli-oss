// ignore_for_file: depend_on_referenced_packages

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:in_app_purchase/in_app_purchase.dart';
import 'package:in_app_purchase_storekit/in_app_purchase_storekit.dart';
import 'package:in_app_purchase_storekit/store_kit_wrappers.dart';
import 'package:in_app_purchase_storekit/store_kit_2_wrappers.dart';
import 'package:aveli/features/paywall/application/storekit_trial_authority.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

const _storeKitValidationConfig = AppConfig(
  apiBaseUrl: 'https://studio.example.invalid',
  subscriptionsEnabled: true,
  releasePosture: 'storekit_membership_validation',
  iosRuntime: true,
  betaFlags: AveliBetaFlags(
    buildChannel: '',
    iosBeta: false,
    purchasesEnabled: true,
    premiumContentEnabled: false,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
  ),
);

const _paymentNeeded = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: false,
  needsOnboarding: false,
  needsPayment: true,
  role: 'learner',
);

const _activeIncompleteProfile = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.incomplete,
  onboardingCompleted: false,
  membershipActive: true,
  needsOnboarding: true,
  needsPayment: false,
  role: 'learner',
);

const _activeWelcomePending = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.welcomePending,
  onboardingCompleted: false,
  membershipActive: true,
  needsOnboarding: true,
  needsPayment: false,
  role: 'learner',
);

const _activeCompletedOnboarding = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

void main() {
  for (final sk2 in [false, true]) {
    for (final interval in ['month', 'year']) {
      testWidgets('ordinary signup admits known no-intro SK${sk2 ? 2 : 1} $interval', (tester) async {
        final entry = EntryState.fromJson({
          ..._paymentNeeded.toJson(),
          'onboarding_state': 'incomplete', 'onboarding_completed': false,
          'needs_onboarding': true,
          'membership': {'is_active': false, 'lifecycle_state': 'none', 'can_purchase': true},
        });
        final products = [
          _ordinaryProduct(storeKitMembershipMonthlyProductId, sk2: sk2),
          _ordinaryProduct(storeKitMembershipAnnualProductId, sk2: sk2),
        ];
        final harness = await _pumpCheckout(tester, initialEntryState: entry,
          refreshStates: [entry], products: products);
        await _pumpStoreKitReconciliation(tester);
        final container = ProviderScope.containerOf(tester.element(find.byType(MembershipCheckoutScreen)));
        await container.read(storeKitMembershipControllerProvider.notifier).startPurchase(interval);
        expect(harness.iap.buyCalls, 1);
        expect(find.textContaining('Provperiod:'), findsNothing);
      });
    }
    test('ordinary SK${sk2 ? 2 : 1} separates intro presence from unknown eligibility', () {
      const authority = StoreKitTrialAuthority();
      final result = authority.ordinaryOfferForProduct(_ordinaryProduct(storeKitMembershipMonthlyProductId, sk2: sk2, intro: true));
      expect(result.configuration, StoreKitOrdinaryOfferState.introOfferPresent);
      expect(result.eligibility, StoreKitOrdinaryOfferState.introOfferEligibilityUnknown);
      expect(result.permitsOrdinaryPurchase, isFalse);
      expect(authority.ordinaryOfferForProduct(_ordinaryProduct(storeKitMembershipMonthlyProductId, sk2: sk2)).configuration,
        StoreKitOrdinaryOfferState.noIntroOffer);
      expect(authority.ordinaryOfferForProduct(_product(storeKitMembershipMonthlyProductId)).configuration,
        StoreKitOrdinaryOfferState.productMetadataUnknown);
    });
  }

  for (final intro in [true, false]) {
    testWidgets('ordinary signup blocks ${intro ? "intro" : "unknown"} metadata before direct purchase', (tester) async {
      final entry = EntryState.fromJson({
        ..._paymentNeeded.toJson(),
        'onboarding_state': 'incomplete',
        'onboarding_completed': false,
        'needs_onboarding': true,
        'membership': {
          'is_active': false, 'lifecycle_state': 'none',
          'can_purchase': true, 'can_reactivate': false,
        },
      });
      final harness = await _pumpCheckout(tester,
        initialEntryState: entry, refreshStates: [entry],
        products: [
          _product(storeKitMembershipMonthlyProductId, appleConfirmedTrialDays: intro ? 30 : null),
          _product(storeKitMembershipAnnualProductId),
        ]);
      await _pumpStoreKitReconciliation(tester);
      final container = ProviderScope.containerOf(tester.element(find.byType(MembershipCheckoutScreen)));
      await container.read(storeKitMembershipControllerProvider.notifier).startPurchase('month');
      expect(harness.iap.buyCalls, 0);
      expect(find.text('Provperiod: 30 dagar kostnadsfritt'), findsNothing);
    });
  }

  final freeEntry = EntryState.fromJson({
    ..._activeCompletedOnboarding.toJson(),
    'membership': {
      'is_active': true, 'lifecycle_state': 'active',
      'source': 'free', 'can_purchase': true,
    },
  });

  testWidgets('A free member can reach App Store upgrade before acquiring paid status', (tester) async {
    final harness = await _pumpCheckout(tester,
      initialEntryState: freeEntry, refreshStates: [freeEntry]);
    await _pumpStoreKitReconciliation(tester);
    expect(harness.router.routeInformationProvider.value.uri.path, RoutePath.checkoutMembership);
    final container = ProviderScope.containerOf(tester.element(find.byType(MembershipCheckoutScreen)));
    await container.read(storeKitMembershipControllerProvider.notifier).startPurchase('month');
    expect(harness.iap.buyCalls, 1);
    expect(find.textContaining('testa appen'), findsNothing);
  });

  testWidgets('An upgrade starts no App Store trial', (tester) async {
    final harness = await _pumpCheckout(tester,
      initialEntryState: freeEntry, refreshStates: [freeEntry],
      products: [
        _product(storeKitMembershipMonthlyProductId, appleConfirmedTrialDays: 30),
        _product(storeKitMembershipAnnualProductId),
      ]);
    await _pumpStoreKitReconciliation(tester);
    final container = ProviderScope.containerOf(tester.element(find.byType(MembershipCheckoutScreen)));
    await container.read(storeKitMembershipControllerProvider.notifier).startPurchase('month');
    expect(harness.iap.buyCalls, 0);
    expect(find.text('Provperiod: 30 dagar kostnadsfritt'), findsNothing);
  });

  testWidgets('StoreKit checkout displays App Store subscription disclosure', (
    tester,
  ) async {
    await _pumpCheckout(
      tester,
      initialEntryState: _paymentNeeded,
      refreshStates: [_paymentNeeded],
    );
    await tester.pump();
    await tester.pump();

    expect(find.text('Aveli Medlemskap - månadsabonnemang'), findsOneWidget);
    expect(find.text('Aveli Medlemskap - årsabonnemang'), findsOneWidget);
    expect(find.text('Varaktighet: 1 månad'), findsOneWidget);
    expect(find.text('Varaktighet: 1 år'), findsOneWidget);
    expect(find.text('Pris: SEK 111 per månad'), findsOneWidget);
    expect(find.text('Pris: SEK 222 per år'), findsOneWidget);
    expect(
      find.textContaining('Abonnemanget förnyas automatiskt'),
      findsOneWidget,
    );
    expect(
      find.textContaining('App Store-kontots abonnemangsinställningar'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Har du redan ett App Store-abonnemang?'),
      findsOneWidget,
    );
    expect(find.text('Integritetspolicy'), findsOneWidget);
    expect(find.text('Användarvillkor'), findsOneWidget);
    expect(find.text('Återställ köp'), findsOneWidget);
    expect(find.textContaining('30 dagar'), findsNothing);
    expect(find.textContaining('Provperiod'), findsNothing);
    expect(find.textContaining('provperiod'), findsNothing);
    expect(find.textContaining('testa appen'), findsNothing);
    expect(find.textContaining('debiteras inte'), findsNothing);
    expect(find.textContaining('Stripe'), findsNothing);
    expect(find.textContaining('WebCommerce'), findsNothing);

    await _pumpStoreKitReconciliation(tester);
  });

  testWidgets(
    'StoreKit checkout displays trial copy only with Apple-confirmed metadata',
    (tester) async {
      await _pumpCheckout(
        tester,
        initialEntryState: _paymentNeeded,
        refreshStates: [_paymentNeeded],
        products: [
          _product(
            storeKitMembershipMonthlyProductId,
            appleConfirmedTrialDays: 30,
          ),
          _product(storeKitMembershipAnnualProductId),
        ],
      );
      await tester.pump();
      await tester.pump();

      expect(find.text('Aveli Medlemskap - månadsabonnemang'), findsOneWidget);
      expect(find.text('Aveli Medlemskap - årsabonnemang'), findsOneWidget);
      expect(find.text('Pris: SEK 111 per månad'), findsOneWidget);
      expect(find.text('Pris: SEK 222 per år'), findsOneWidget);
      expect(find.text('Provperiod: 30 dagar kostnadsfritt'), findsOneWidget);
      expect(find.textContaining('30 dagar'), findsOneWidget);
      expect(find.textContaining('testa appen'), findsNothing);
      expect(find.textContaining('debiteras inte'), findsNothing);

      await _pumpStoreKitReconciliation(tester);
    },
  );

  testWidgets(
    'current entitlement settled status routes through refreshed entry-state',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _paymentNeeded,
        refreshStates: [_activeIncompleteProfile],
        restoreEmissions: [_purchase(status: PurchaseStatus.restored)],
      );

      await _pumpStoreKitReconciliation(tester);

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.nativeApi.verifiedEvidence.single.eventType,
        NativeApplePurchaseEventType.restore,
      );
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.createProfile,
      );
    },
  );

  testWidgets(
    'current entitlement replayed status routes through refreshed entry-state',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _paymentNeeded,
        refreshStates: [_activeCompletedOnboarding],
        restoreEmissions: [_purchase(status: PurchaseStatus.restored)],
        nativeVerificationStatus: 'replayed',
      );

      await _pumpStoreKitReconciliation(tester);

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.nativeApi.verifiedEvidence.single.eventType,
        NativeApplePurchaseEventType.restore,
      );
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.home,
      );
    },
  );

  testWidgets('backend rejected current entitlement leaves checkout', (
    tester,
  ) async {
    final harness = await _pumpCheckout(
      tester,
      initialEntryState: _paymentNeeded,
      refreshStates: [_activeIncompleteProfile],
      restoreEmissions: [_purchase(status: PurchaseStatus.restored)],
      nativeVerificationStatus: 'expired',
    );

    await _pumpStoreKitReconciliation(tester);

    expect(harness.auth.refreshEntryStateCalls, 0);
    expect(harness.nativeApi.verifiedEvidence, hasLength(1));
    expect(
      harness.router.routeInformationProvider.value.uri.path,
      RoutePath.checkoutMembership,
    );
  });

  testWidgets('no restored current entitlement leaves checkout', (
    tester,
  ) async {
    final harness = await _pumpCheckout(
      tester,
      initialEntryState: _paymentNeeded,
      refreshStates: [_activeIncompleteProfile],
    );

    await _pumpStoreKitReconciliation(tester);

    expect(harness.auth.refreshEntryStateCalls, 0);
    expect(harness.nativeApi.verifiedEvidence, isEmpty);
    expect(
      harness.router.routeInformationProvider.value.uri.path,
      RoutePath.checkoutMembership,
    );
  });

  testWidgets(
    'current entitlement refresh routes active incomplete profiles to create profile',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _activeIncompleteProfile,
        refreshStates: [_activeIncompleteProfile],
      );

      await tester.pump();
      await tester.pump();

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.createProfile,
      );
    },
  );

  testWidgets(
    'current entitlement refresh routes active welcome-pending profiles to welcome',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _activeWelcomePending,
        refreshStates: [_activeWelcomePending],
      );

      await tester.pump();
      await tester.pump();

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.welcome,
      );
    },
  );

  testWidgets(
    'current entitlement refresh routes active completed onboarding to home',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _activeCompletedOnboarding,
        refreshStates: [_activeCompletedOnboarding],
      );

      await tester.pump();
      await tester.pump();

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.home,
      );
    },
  );

  testWidgets(
    'current entitlement refresh does not bypass checkout for inactive membership',
    (tester) async {
      final harness = await _pumpCheckout(
        tester,
        initialEntryState: _activeIncompleteProfile,
        refreshStates: [_paymentNeeded],
      );

      await tester.pump();
      await tester.pump();

      expect(harness.auth.refreshEntryStateCalls, 1);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      await _pumpStoreKitReconciliation(tester);
    },
  );
}

Future<_CheckoutHarness> _pumpCheckout(
  WidgetTester tester, {
  required EntryState initialEntryState,
  required List<EntryState> refreshStates,
  List<PurchaseDetails> restoreEmissions = const <PurchaseDetails>[],
  String nativeVerificationStatus = 'settled',
  List<ProductDetails>? products,
}) async {
  final iap = _FakeStoreKitIapClient(
    restoreEmissions: restoreEmissions,
    products: products,
  );
  final nativeApi = _FakeNativePaymentApi(status: nativeVerificationStatus);
  final auth = _RoutingAuthController(
    initialState: AuthState(
      entryState: initialEntryState,
      hasStoredToken: true,
    ),
    refreshStates: refreshStates,
  );
  final router = _checkoutRouter();
  addTearDown(iap.dispose);
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        envInfoProvider.overrideWith((ref) => envInfoOk),
        appConfigProvider.overrideWithValue(_storeKitValidationConfig),
        ..._fallbackAppShellRenderInputOverrides(),
        authControllerProvider.overrideWith((ref) => auth),
        storeKitIapClientProvider.overrideWithValue(iap),
        nativePaymentApiProvider.overrideWithValue(nativeApi),
        acquisitionRepositoryProvider.overrideWithValue(
          _FakeAcquisitionRepository(),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();

  return _CheckoutHarness(
    router: router,
    iap: iap,
    nativeApi: nativeApi,
    auth: auth,
  );
}

Future<void> _pumpStoreKitReconciliation(WidgetTester tester) async {
  await tester.pump();
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 700));
  await tester.pump();
}

GoRouter _checkoutRouter() {
  return GoRouter(
    initialLocation: RoutePath.checkoutMembership,
    routes: [
      GoRoute(
        path: RoutePath.checkoutMembership,
        name: AppRoute.checkoutMembership,
        builder: (context, state) => const MembershipCheckoutScreen(),
      ),
      GoRoute(
        path: RoutePath.createProfile,
        name: AppRoute.createProfile,
        builder: (context, state) => const Text('create-profile'),
      ),
      GoRoute(
        path: RoutePath.welcome,
        name: AppRoute.welcome,
        builder: (context, state) => const Text('welcome'),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const Text('home'),
      ),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, state) => const Text('login'),
      ),
    ],
  );
}

List<Override> _fallbackAppShellRenderInputOverrides() {
  return [
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
  ];
}

PurchaseDetails _purchase({required PurchaseStatus status}) {
  final productId = status == PurchaseStatus.restored
      ? storeKitMembershipAnnualProductId
      : storeKitMembershipMonthlyProductId;
  return PurchaseDetails(
    purchaseID: status == PurchaseStatus.restored
        ? 'tx-restored-year'
        : 'tx-purchased-month',
    productID: productId,
    verificationData: PurchaseVerificationData(
      localVerificationData: 'local-verification-data',
      serverVerificationData: 'signed-transaction-jws',
      source: 'app_store',
    ),
    transactionDate: DateTime.utc(
      2026,
      6,
      11,
    ).millisecondsSinceEpoch.toString(),
    status: status,
  )..pendingCompletePurchase = true;
}

ProductDetails _product(String id, {int? appleConfirmedTrialDays}) {
  final isMonthly = id == storeKitMembershipMonthlyProductId;
  if (appleConfirmedTrialDays != null) {
    return AppStoreProductDetails.fromSKProduct(
      SKProductWrapper(
        productIdentifier: id,
        localizedTitle: id,
        localizedDescription: id,
        priceLocale: _sekLocale(),
        subscriptionGroupIdentifier: 'org.example.membership',
        price: isMonthly ? '111' : '222',
        subscriptionPeriod: SKProductSubscriptionPeriodWrapper(
          numberOfUnits: 1,
          unit: isMonthly
              ? SKSubscriptionPeriodUnit.month
              : SKSubscriptionPeriodUnit.year,
        ),
        introductoryPrice: _freeTrialDiscount(appleConfirmedTrialDays),
        discounts: [_freeTrialDiscount(appleConfirmedTrialDays)],
      ),
    );
  }
  return ProductDetails(
    id: id,
    title: id,
    description: id,
    price: isMonthly ? 'SEK 111' : 'SEK 222',
    rawPrice: isMonthly ? 111 : 222,
    currencyCode: 'SEK',
  );
}

SKProductDiscountWrapper _freeTrialDiscount(int trialDays) {
  return SKProductDiscountWrapper(
    price: '0',
    priceLocale: _sekLocale(),
    numberOfPeriods: 1,
    paymentMode: SKProductDiscountPaymentMode.freeTrail,
    subscriptionPeriod: SKProductSubscriptionPeriodWrapper(
      numberOfUnits: trialDays,
      unit: SKSubscriptionPeriodUnit.day,
    ),
    identifier: 'intro-free-trial',
    type: SKProductDiscountType.introductory,
  );
}

SKPriceLocaleWrapper _sekLocale() {
  return SKPriceLocaleWrapper(
    currencySymbol: 'SEK ',
    currencyCode: 'SEK',
    countryCode: 'SE',
  );
}

ApiClient _apiClient() {
  return ApiClient(
    baseUrl: 'https://api.test',
    tokenStorage: _FakeTokenStorage(),
  );
}

class _CheckoutHarness {
  const _CheckoutHarness({
    required this.router,
    required this.iap,
    required this.nativeApi,
    required this.auth,
  });

  final GoRouter router;
  final _FakeStoreKitIapClient iap;
  final _FakeNativePaymentApi nativeApi;
  final _RoutingAuthController auth;
}

class _RoutingAuthController extends AuthController {
  _RoutingAuthController({
    required AuthState initialState,
    required List<EntryState> refreshStates,
  }) : this._(
         AuthHttpObserver(),
         initialState: initialState,
         refreshStates: refreshStates,
       );

  _RoutingAuthController._(
    this._observer, {
    required AuthState initialState,
    required List<EntryState> refreshStates,
  }) : _refreshStates = [...refreshStates],
       super(AuthRepository(_apiClient(), _FakeTokenStorage()), _observer) {
    state = initialState;
  }

  final AuthHttpObserver _observer;
  final List<EntryState> _refreshStates;
  int refreshEntryStateCalls = 0;

  @override
  Future<EntryState?> refreshEntryState() async {
    refreshEntryStateCalls += 1;
    final next = _refreshStates.isNotEmpty
        ? _refreshStates.removeAt(0)
        : state.entryState;
    if (next != null) {
      state = state.copyWith(
        entryState: next,
        hasStoredToken: true,
        isLoading: false,
        error: null,
      );
    }
    return next;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}

  @override
  void dispose() {
    _observer.dispose();
    super.dispose();
  }
}

class _FakeStoreKitIapClient implements StoreKitIapClient {
  _FakeStoreKitIapClient({
    this.restoreEmissions = const <PurchaseDetails>[],
    List<ProductDetails>? products,
  }) : products =
           products ??
           [
             _product(storeKitMembershipMonthlyProductId),
             _product(storeKitMembershipAnnualProductId),
           ];

  final StreamController<List<PurchaseDetails>> _controller =
      StreamController<List<PurchaseDetails>>.broadcast();
  final List<PurchaseDetails> completedPurchases = <PurchaseDetails>[];
  final List<PurchaseDetails> restoreEmissions;
  final List<ProductDetails> products;
  int buyCalls = 0;

  @override
  Stream<List<PurchaseDetails>> get purchaseStream => _controller.stream;

  @override
  Future<bool> isAvailable() async => true;

  @override
  Future<ProductDetailsResponse> queryProductDetails(
    Set<String> productIds,
  ) async {
    return ProductDetailsResponse(
      productDetails: products,
      notFoundIDs: const <String>[],
    );
  }

  @override
  Future<bool> buyNonConsumable({required PurchaseParam purchaseParam}) async {
    buyCalls += 1;
    return true;
  }

  @override
  Future<void> completePurchase(PurchaseDetails purchase) async {
    completedPurchases.add(purchase);
  }

  @override
  Future<void> restorePurchases({String? applicationUserName}) async {
    if (restoreEmissions.isNotEmpty) {
      _controller.add(restoreEmissions);
    }
  }

  void emit(PurchaseDetails purchase) {
    _controller.add([purchase]);
  }

  Future<void> dispose() {
    return _controller.close();
  }
}

class _FakeNativePaymentApi extends NativePaymentApi {
  _FakeNativePaymentApi({this.status = 'settled'})
    : super(_apiClient(), purchasesEnabled: true);

  final String status;
  final List<NativeApplePurchaseEvidence> verifiedEvidence =
      <NativeApplePurchaseEvidence>[];

  @override
  Future<NativePurchasePrepareResponse> preparePurchase(
    NativePurchasePrepareRequest request,
  ) async {
    final interval = request.membershipInterval ?? 'month';
    return NativePurchasePrepareResponse(
      productKey: storeKitMembershipProductKeyForInterval(interval),
      providerProductId: storeKitMembershipProductIdForInterval(interval),
      appAccountToken: 'app-account-token-$interval',
    );
  }

  @override
  Future<NativePurchaseVerificationResponse> verifyApplePurchase(
    NativeApplePurchaseEvidence evidence,
  ) async {
    verifiedEvidence.add(evidence);
    return NativePurchaseVerificationResponse(
      provider: 'apple_iap',
      status: status,
      detail: status == 'settled' || status == 'replayed'
          ? 'membership_settled'
          : 'membership_not_settled',
      settleable: false,
      membershipId: 'membership-1',
    );
  }
}

class _FakeAcquisitionRepository extends AcquisitionRepository {
  _FakeAcquisitionRepository() : super(client: _apiClient());

  @override
  Future<AcquisitionContinuation> resolveNext() async {
    return const AcquisitionContinuation(status: 'none');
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

ProductDetails _ordinaryProduct(String id, {required bool sk2, bool intro = false}) {
  final monthly = id == storeKitMembershipMonthlyProductId;
  if (!sk2) {
    return AppStoreProductDetails.fromSKProduct(SKProductWrapper(
      productIdentifier: id, localizedTitle: id, localizedDescription: id,
      priceLocale: _sekLocale(), price: monthly ? '111' : '222',
      subscriptionGroupIdentifier: 'org.example.membership',
      subscriptionPeriod: SKProductSubscriptionPeriodWrapper(numberOfUnits: 1,
        unit: monthly ? SKSubscriptionPeriodUnit.month : SKSubscriptionPeriodUnit.year),
      introductoryPrice: intro ? _freeTrialDiscount(30) : null,
    ));
  }
  return AppStoreProduct2Details.fromSK2Product(SK2Product(
    id: id, displayName: id, displayPrice: monthly ? 'SEK 111' : 'SEK 222',
    description: id, price: monthly ? 111 : 222,
    type: SK2ProductType.autoRenewable,
    priceLocale: SK2PriceLocale(currencyCode: 'SEK', currencySymbol: 'kr'),
    subscription: SK2SubscriptionInfo(subscriptionGroupID: 'org.example.membership',
      subscriptionPeriod: SK2SubscriptionPeriod(value: 1,
        unit: monthly ? SK2SubscriptionPeriodUnit.month : SK2SubscriptionPeriodUnit.year),
      promotionalOffers: intro ? [SK2SubscriptionOffer(
        id: 'intro', price: 0, type: SK2SubscriptionOfferType.introductory,
        period: SK2SubscriptionPeriod(value: 30, unit: SK2SubscriptionPeriodUnit.day),
        periodCount: 1, paymentMode: SK2SubscriptionOfferPaymentMode.freeTrial,
      )] : [],
    ),
  ));
}
