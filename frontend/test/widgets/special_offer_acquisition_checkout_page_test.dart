import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart'
    show AuthRepository, apiClientProvider;
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/presentation/special_offer_acquisition_checkout_page.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';

import '../helpers/app_shell_test_overrides.dart';
import '../helpers/discovery_feed_test_utils.dart';
import '../helpers/special_offer_price_quote_test_utils.dart';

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

class _FakeCheckoutApi extends CheckoutApi {
  _FakeCheckoutApi()
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: _FakeTokenStorage(),
        ),
      );

  int calls = 0;
  String? specialOfferId;
  String? acquisitionIntentId;
  String? acquisitionIntentToken;
  SpecialOfferAuthorityContext? authorityContext;
  String? expectedQuoteId;
  bool quoteChanges = false;
  String quoteFailureCode = 'special_offer_quote_changed';
  final failures = <int, AppFailure>{};
  Future<void> Function(int call)? beforeLaunch;
  bool sameIntentOnEveryCall = true;
  String? resultPath;

  @override
  Future<CheckoutLaunch> createSpecialOfferAcquisitionCheckout({
    required String specialOfferId,
    required String acquisitionIntentId,
    required String acquisitionIntentToken,
    SpecialOfferAuthorityContext? authorityContext,
    String? expectedQuoteId,
  }) async {
    calls += 1;
    if (calls > 1) {
      sameIntentOnEveryCall =
          sameIntentOnEveryCall &&
          this.acquisitionIntentId == acquisitionIntentId &&
          this.acquisitionIntentToken == acquisitionIntentToken;
    }
    this.specialOfferId = specialOfferId;
    this.acquisitionIntentId = acquisitionIntentId;
    this.acquisitionIntentToken = acquisitionIntentToken;
    this.authorityContext = authorityContext;
    this.expectedQuoteId = expectedQuoteId;
    await beforeLaunch?.call(calls);
    if (failures[calls] case final failure?) throw failure;
    if (quoteChanges && calls == 1) {
      throw ValidationFailure(
        message: 'Priset har ändrats.',
        code: quoteFailureCode,
      );
    }
    return CheckoutLaunch(
      url: 'https://checkout.test/acquisition',
      sessionId: 'cs_acquisition',
      orderId: 'order_acquisition',
      resultPath: resultPath,
    );
  }
}

const _purchasesEnabledConfig = AppConfig(
  apiBaseUrl: 'https://api.test',
  subscriptionsEnabled: true,
  betaFlags: AveliBetaFlags(
    buildChannel: '',
    iosBeta: false,
    purchasesEnabled: true,
    premiumContentEnabled: true,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
  ),
);

const _iosStoreKitPremiumUiValidationConfig = AppConfig(
  apiBaseUrl: 'https://api.test',
  subscriptionsEnabled: true,
  releasePosture: 'storekit_premium_ui_validation',
  iosRuntime: true,
  betaFlags: AveliBetaFlags(
    buildChannel: '',
    iosBeta: false,
    purchasesEnabled: true,
    premiumContentEnabled: true,
    teacherToolsEnabled: false,
    adminToolsEnabled: false,
  ),
);

void main() {
  for (final failure in [
    NetworkFailure(message: 'Kunde inte nå servern. Försök igen.'),
    TimeoutFailure(message: 'Anropet tog för lång tid.'),
    ServerFailure(message: 'Servern kunde inte svara.'),
  ]) {
    testWidgets('${failure.kind.name} retries the same purchase intent', (
      tester,
    ) async {
      final api = _FakeCheckoutApi()..failures[1] = failure;
      final redirects = <String>[];
      await _pumpRecoveryCheckout(tester, api, redirects: redirects);
      await tester.pumpAndSettle();
      expect(api.calls, 1);
      expect(find.text(failure.message), findsOneWidget);
      expect(redirects.length, 0);
      await tester.tap(find.text('Försök igen med samma köp'));
      await tester.pump();
      expect(api.calls, 2);
      expect(api.sameIntentOnEveryCall, isTrue);
      expect(redirects.length, 1);
    });
  }

  testWidgets('double retry cannot start parallel checkout requests', (
    tester,
  ) async {
    final pending = Completer<void>();
    final api = _FakeCheckoutApi()
      ..failures[1] = NetworkFailure(message: 'Nätfel')
      ..beforeLaunch = (call) async {
        if (call == 2) await pending.future;
      };
    final redirects = <String>[];
    await _pumpRecoveryCheckout(tester, api, redirects: redirects);
    await tester.pumpAndSettle();
    final retry = find.text('Försök igen med samma köp');
    await tester.tap(retry);
    await tester.tap(retry);
    await tester.pump();
    expect(api.calls, 2);
    expect(redirects.length, 0);
    pending.complete();
    await tester.pump();
    expect(api.calls, 2);
    expect(redirects.length, 1);
  });

  testWidgets(
    'transport failure after quote confirmation keeps retry enabled',
    (tester) async {
      final api = _FakeCheckoutApi()
        ..quoteChanges = true
        ..failures[2] = NetworkFailure(message: 'Nätfel efter nytt pris');
      final redirects = <String>[];
      await _pumpRecoveryCheckout(tester, api, redirects: redirects);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Fortsätt till betalning'));
      await tester.pumpAndSettle();
      expect(api.calls, 2);
      expect(find.text('Nätfel efter nytt pris'), findsOneWidget);
      final button = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Fortsätt till betalning'),
      );
      expect(button.onPressed, isNotNull);
      await tester.tap(find.text('Fortsätt till betalning'));
      await tester.pump();
      expect(api.calls, 3);
      expect(api.expectedQuoteId, 'quote-new');
      expect(api.sameIntentOnEveryCall, isTrue);
      expect(redirects.length, 1);
    },
  );

  testWidgets(
    'redirect failure reuses the received checkout without API replay',
    (tester) async {
      final api = _FakeCheckoutApi()
        ..resultPath =
            '/checkout/return?special_offer_order_id=order_acquisition';
      final redirects = <String>[];
      await _pumpRecoveryCheckout(
        tester,
        api,
        redirects: redirects,
        redirect: (url) async {
          redirects.add(url);
          if (redirects.length == 1) throw StateError('Navigation unavailable');
        },
      );
      await tester.pumpAndSettle();
      expect(find.text('Kontrollera mitt köp'), findsOneWidget);
      await tester.tap(find.text('Öppna samma kassa'));
      await tester.pump();
      expect(api.calls, 1);
      expect(redirects.length, 2);
      expect(redirects.first == redirects.last, isTrue);
    },
  );

  testWidgets('an account change discards an in-flight launch', (tester) async {
    final pending = Completer<void>();
    final api = _FakeCheckoutApi()..beforeLaunch = (_) => pending.future;
    final redirects = <String>[];
    final controller = await _pumpRecoveryCheckout(
      tester,
      api,
      redirects: redirects,
    );
    await tester.pump();
    controller.switchIdentity();
    pending.complete();
    await tester.pumpAndSettle();
    expect(api.calls, 1);
    expect(redirects.length, 0);
    expect(find.textContaining('Inloggningen har ändrats'), findsOneWidget);
    expect(find.text('Försök igen med samma köp'), findsNothing);
    expect(find.text('Öppna samma kassa'), findsNothing);
  });

  testWidgets('an account change cannot open a cached order result', (
    tester,
  ) async {
    final api = _FakeCheckoutApi()
      ..resultPath =
          '/checkout/return?special_offer_order_id=order_acquisition';
    final redirects = <String>[];
    final controller = await _pumpRecoveryCheckout(
      tester,
      api,
      redirects: redirects,
      redirect: (_) async => throw StateError('Navigation unavailable'),
    );
    await tester.pumpAndSettle();
    final openResult = tester.widget<OutlinedButton>(
      find.widgetWithText(OutlinedButton, 'Kontrollera mitt köp'),
    );
    controller.switchIdentity();
    openResult.onPressed!();
    await tester.pumpAndSettle();
    expect(api.calls, 1);
    expect(find.textContaining('Inloggningen har ändrats'), findsOneWidget);
    expect(find.text('Kontrollera mitt köp'), findsNothing);
    expect(find.text('Öppna samma kassa'), findsNothing);
  });

  testWidgets(
    'unknown domain rejection has an exit without an automatic retry',
    (tester) async {
      final api = _FakeCheckoutApi()
        ..failures[1] = ValidationFailure(
          message: 'Köpet behöver kontrolleras.',
          code: 'new_domain_failure',
        );
      final redirects = <String>[];
      await _pumpRecoveryCheckout(tester, api, redirects: redirects);
      await tester.pumpAndSettle();
      expect(find.text('Köpet behöver kontrolleras.'), findsOneWidget);
      expect(find.text('Tillbaka till erbjudandet'), findsOneWidget);
      expect(find.text('Försök igen med samma köp'), findsNothing);
      expect(api.calls, 1);
      expect(redirects.length, 0);
    },
  );

  testWidgets('newly owned package replaces checkout with ownership button', (
    tester,
  ) async {
    final api = _FakeCheckoutApi()
      ..quoteChanges = true
      ..quoteFailureCode = 'special_offer_already_owned';
    final redirects = <String>[];
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          checkoutApiProvider.overrideWithValue(api),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              priceQuote: specialOfferPriceQuote(allCoursesOwned: true),
              cta: const DiscoveryCtaData(
                type: 'continue_package',
                textId: 'special_offer.continue',
                enabled: true,
                action: {
                  'description': 'Du har redan alla kurser i paketet.',
                  'destination_path': '/owned-course',
                },
                reasonCode: null,
              ),
            ),
          ),
          specialOfferAcquisitionHostedCheckoutRedirectProvider
              .overrideWithValue((url) async => redirects.add(url)),
        ],
        child: const MaterialApp(
          home: SpecialOfferAcquisitionCheckoutPage(
            specialOfferId: 'offer-1',
            acquisitionIntentId: 'intent-1',
            acquisitionIntentToken: 'token-1',
            expectedQuoteId: 'quote-old',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Du äger redan alla kurser'), findsOneWidget);
    expect(find.textContaining('Priset eller villkoren'), findsNothing);
    expect(find.text('Att betala'), findsNothing);
    expect(api.calls, 1);
    expect(redirects, isEmpty);
  });

  testWidgets('new authenticated buyer proceeds directly to package checkout', (
    tester,
  ) async {
    final observer = AuthHttpObserver();
    addTearDown(observer.dispose);
    final tokens = _FakeTokenStorage();
    final client = ApiClient(baseUrl: 'https://api.test', tokenStorage: tokens);
    final requests = <RequestOptions>[];
    client.raw.httpClientAdapter = _Step1CheckoutAdapter(requests);
    final checkoutApi = _FakeCheckoutApi();
    final controller = _EligibleNyfikenAuthController(
      AuthRepository(client, tokens),
      observer,
    );
    final redirects = <String>[];
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          authControllerProvider.overrideWith((ref) => controller),
          apiClientProvider.overrideWithValue(client),
          checkoutApiProvider.overrideWithValue(checkoutApi),
          specialOfferAcquisitionHostedCheckoutRedirectProvider
              .overrideWithValue((url) async {
                redirects.add(url);
              }),
        ],
        child: const MaterialApp(
          home: SpecialOfferAcquisitionCheckoutPage(
            specialOfferId: 'offer-1',
            acquisitionIntentId: 'intent-1',
            acquisitionIntentToken: 'token-1',
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(checkoutApi.calls, 1);
    expect(find.textContaining('Börja gratis som Nyfiken'), findsNothing);
    expect(requests, isEmpty);
    expect(redirects.length, 1);
  });
  testWidgets('changed quote needs confirmation of the refreshed price', (
    tester,
  ) async {
    final checkoutApi = _FakeCheckoutApi()..quoteChanges = true;
    final redirects = <String>[];
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          checkoutApiProvider.overrideWithValue(checkoutApi),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              checkoutAvailable: true,
              priceQuote: specialOfferPriceQuote(quoteId: 'quote-new'),
            ),
          ),
          specialOfferAcquisitionHostedCheckoutRedirectProvider
              .overrideWithValue((url) async => redirects.add(url)),
        ],
        child: const MaterialApp(
          home: SpecialOfferAcquisitionCheckoutPage(
            specialOfferId: 'offer-1',
            acquisitionIntentId: 'intent-1',
            acquisitionIntentToken: 'token-1',
            expectedQuoteId: 'quote-old',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(checkoutApi.calls, 1);
    expect(checkoutApi.expectedQuoteId, 'quote-old');
    expect(redirects, isEmpty);
    expect(
      find.text(
        'Priset eller villkoren skiljer sig från det du såg. '
        'Kontrollera dem innan du fortsätter.',
      ),
      findsOneWidget,
    );
    expect(find.text('3 000 kr'), findsOneWidget);
    expect(find.text('−990 kr'), findsOneWidget);
    await tester.tap(find.text('Fortsätt till betalning'));
    await tester.pump();
    expect(checkoutApi.calls, 2);
    expect(checkoutApi.expectedQuoteId, 'quote-new');
    expect(redirects, ['https://checkout.test/acquisition']);
    final spinner = tester.getSize(find.byType(CircularProgressIndicator));
    expect(spinner.width, spinner.height);
  });
  testWidgets(
    'launcher passes opaque acquisition values to Special Offer acquisition API',
    (tester) async {
      final checkoutApi = _FakeCheckoutApi();
      final redirects = <String>[];

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            checkoutApiProvider.overrideWithValue(checkoutApi),
            specialOfferAcquisitionHostedCheckoutRedirectProvider
                .overrideWithValue((url) async {
                  redirects.add(url);
                }),
          ],
          child: const MaterialApp(
            home: SpecialOfferAcquisitionCheckoutPage(
              specialOfferId: 'offer-1',
              acquisitionIntentId: 'intent-1',
              acquisitionIntentToken: 'token-1',
            ),
          ),
        ),
      );

      await tester.pump();
      await tester.pump();

      expect(checkoutApi.calls, 1);
      expect(checkoutApi.specialOfferId, 'offer-1');
      expect(checkoutApi.acquisitionIntentId, 'intent-1');
      expect(checkoutApi.acquisitionIntentToken, 'token-1');
      expect(checkoutApi.authorityContext, isNull);
      expect(redirects, ['https://checkout.test/acquisition']);
    },
  );

  testWidgets(
    'launcher passes preserved authority context to Special Offer acquisition API',
    (tester) async {
      final checkoutApi = _FakeCheckoutApi();
      final redirects = <String>[];
      const authorityContext = SpecialOfferAuthorityContext(
        eligibilityId: 'eligibility-1',
        sourceAuthority: 'intro_transition_milestone',
        courseGroupId: 'family-1',
        premiumOfferFamilyBindingId: 'binding-1',
        specialOfferId: 'offer-1',
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            checkoutApiProvider.overrideWithValue(checkoutApi),
            specialOfferAcquisitionHostedCheckoutRedirectProvider
                .overrideWithValue((url) async {
                  redirects.add(url);
                }),
          ],
          child: const MaterialApp(
            home: SpecialOfferAcquisitionCheckoutPage(
              specialOfferId: 'offer-1',
              acquisitionIntentId: 'intent-1',
              acquisitionIntentToken: 'token-1',
              authorityContext: authorityContext,
            ),
          ),
        ),
      );

      await tester.pump();
      await tester.pump();

      expect(checkoutApi.calls, 1);
      expect(checkoutApi.authorityContext, authorityContext);
      expect(redirects, ['https://checkout.test/acquisition']);
    },
  );

  testWidgets('launcher fails closed when authority context is incomplete', (
    tester,
  ) async {
    final checkoutApi = _FakeCheckoutApi();
    final redirects = <String>[];

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          checkoutApiProvider.overrideWithValue(checkoutApi),
          specialOfferAcquisitionHostedCheckoutRedirectProvider
              .overrideWithValue((url) async {
                redirects.add(url);
              }),
        ],
        child: const MaterialApp(
          home: SpecialOfferAcquisitionCheckoutPage(
            specialOfferId: 'offer-1',
            acquisitionIntentId: 'intent-1',
            acquisitionIntentToken: 'token-1',
            incompleteAuthorityContext: true,
          ),
        ),
      ),
    );

    await tester.pump();
    await tester.pump();

    expect(checkoutApi.calls, 0);
    expect(redirects, isEmpty);
    expect(
      find.text('Erbjudandets behörighet kunde inte verifieras.'),
      findsOneWidget,
    );
  });

  testWidgets(
    'iOS StoreKit premium UI validation blocks Special Offer hosted checkout execution',
    (tester) async {
      final checkoutApi = _FakeCheckoutApi();
      final redirects = <String>[];

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              _iosStoreKitPremiumUiValidationConfig,
            ),
            checkoutApiProvider.overrideWithValue(checkoutApi),
            specialOfferAcquisitionHostedCheckoutRedirectProvider
                .overrideWithValue((url) async {
                  redirects.add(url);
                }),
          ],
          child: const MaterialApp(
            home: SpecialOfferAcquisitionCheckoutPage(
              specialOfferId: 'offer-1',
              acquisitionIntentId: 'intent-1',
              acquisitionIntentToken: 'token-1',
            ),
          ),
        ),
      );

      await tester.pump();
      await tester.pump();

      expect(checkoutApi.calls, 0);
      expect(redirects, isEmpty);
    },
  );
}

class _EligibleNyfikenAuthController extends AuthController {
  _EligibleNyfikenAuthController(super.repo, super.observer) {
    state = const AuthState(
      hasStoredToken: true,
      sessionUserId: 'step1-authenticated-new-buyer',
      recoveryStatus: AuthRecoveryStatus.authenticated,
      entryState: EntryState(
        canEnterApp: false,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: false,
        needsOnboarding: false,
        needsPayment: false,
        needsTierElection: true,
        role: 'learner',
      ),
    );
  }

  void switchIdentity() {
    state = state.copyWith(
      sessionUserId: 'different-buyer',
      sessionGeneration: state.sessionGeneration + 1,
    );
  }

  @override
  Future<EntryState?> refreshEntryState() async {
    const entry = EntryState(
      canEnterApp: true,
      onboardingState: 'completed',
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      needsTierElection: false,
      role: 'learner',
      membership: EntryMembership(
        isActive: true,
        lifecycleState: 'active',
        status: 'active',
        source: 'free',
      ),
    );
    state = state.copyWith(entryState: entry);
    return entry;
  }
}

Future<_EligibleNyfikenAuthController> _pumpRecoveryCheckout(
  WidgetTester tester,
  _FakeCheckoutApi api, {
  required List<String> redirects,
  AcquisitionHostedCheckoutRedirect? redirect,
}) async {
  final observer = AuthHttpObserver();
  addTearDown(observer.dispose);
  final tokens = _FakeTokenStorage();
  final client = ApiClient(baseUrl: 'https://api.test', tokenStorage: tokens);
  final controller = _EligibleNyfikenAuthController(
    AuthRepository(client, tokens),
    observer,
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
        authControllerProvider.overrideWith((ref) => controller),
        checkoutApiProvider.overrideWithValue(api),
        specialOfferPackageViewProvider('offer-1').overrideWith(
          (ref) async => specialOfferPackageView(
            checkoutAvailable: true,
            priceQuote: specialOfferPriceQuote(quoteId: 'quote-new'),
          ),
        ),
        specialOfferAcquisitionHostedCheckoutRedirectProvider.overrideWithValue(
          redirect ?? (url) async => redirects.add(url),
        ),
      ],
      child: const MaterialApp(
        home: SpecialOfferAcquisitionCheckoutPage(
          specialOfferId: 'offer-1',
          acquisitionIntentId: 'intent-1',
          acquisitionIntentToken: 'token-1',
          expectedQuoteId: 'quote-old',
        ),
      ),
    ),
  );
  return controller;
}

class _Step1CheckoutAdapter implements HttpClientAdapter {
  _Step1CheckoutAdapter(this.requests);
  final List<RequestOptions> requests;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) async {
    requests.add(options);
    return ResponseBody.fromString(
      jsonEncode({
        'url': 'https://checkout.test/acquisition',
        'session_id': 'cs_acquisition',
        'order_id': 'order_acquisition',
      }),
      200,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );
  }
}
