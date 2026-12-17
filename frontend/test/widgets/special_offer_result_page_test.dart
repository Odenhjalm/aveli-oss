import 'dart:async';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/offers/presentation/special_offer_result_page.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestAuthController;

import '../helpers/app_shell_test_overrides.dart';
import '../helpers/special_offer_price_quote_test_utils.dart';

const _one = '45149cd3-1cd6-5c24-a19e-a72393699b0a';
const _two = '293a3119-49c1-5dba-9249-6ce32d74d435';
const _three = 'c3ed6652-d0b5-5ab8-8a00-1e8a6e91df59';
const _purchased = [
  {'course_id': _one, 'title': 'Första kursen'},
  {'course_id': _two, 'title': 'Andra kursen'},
  {'course_id': _three, 'title': 'Tredje kursen'},
];

CourseEntryViewData _entry(String id, String slug, {bool enrolled = true}) =>
    CourseEntryViewData(
      course: CourseEntryCourseData(
        id: id,
        slug: slug,
        title: 'Min köpta kurs',
        description: null,
        cover: null,
        requiredEnrollmentSource: 'purchase',
        premium: true,
        priceAmountCents: null,
        priceCurrency: null,
        formattedPrice: null,
        sellable: false,
      ),
      lessons: const [],
      access: CourseEntryAccessData(
        isEnrolled: enrolled,
        isInDrip: false,
        isInAnyIntroDrip: false,
        enrollAllowed: false,
        purchaseAllowed: false,
      ),
      cta: const CourseEntryCtaData(
        type: 'continue',
        enabled: false,
        reasonCode: null,
        reasonText: null,
        price: null,
        action: null,
      ),
      pricing: null,
      assessmentRowsAvailable: false,
    );

class _ResultApi extends CheckoutApi {
  _ResultApi(this.result)
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: const TokenStorage(),
        ),
      );
  final Map<String, dynamic> result;
  int reads = 0;
  int rechecks = 0;

  @override
  Future<Map<String, dynamic>> specialOfferResult(String orderId) async {
    expect(orderId, 'order-1');
    reads++;
    return Map<String, dynamic>.of(result);
  }

  @override
  Future<Map<String, dynamic>> recheckSpecialOffer(
    String orderId,
    int revision,
  ) async {
    expect(orderId, 'order-1');
    expect(revision, 2);
    rechecks++;
    return {
      ...result,
      'status': 'fulfilled',
      'can_recheck': false,
      'message': 'Betalningen och leveransen av paketet är klara.',
    };
  }
}

class _DelayedReceiptApi extends _ResultApi {
  _DelayedReceiptApi() : super({});
  final calls = <(String, Completer<Map<String, dynamic>>)>[];
  @override
  Future<Map<String, dynamic>> specialOfferResult(String orderId) {
    final c = Completer<Map<String, dynamic>>();
    calls.add((orderId, c));
    return c.future;
  }

  void finish(int i) {
    final (id, c) = calls[i];
    c.complete({
      'order_id': id,
      'status': 'pending',
      'can_recheck': false,
      'message': 'Köpstatus $i',
    });
  }
}

class _PurchaseBridge implements MetaPixelBridge {
  bool _loaded = false;
  final purchases = <({String? eventId, Map<String, Object?> params})>[];

  @override
  void load(String pixelId) => _loaded = true;

  @override
  bool get isLoaded => _loaded;

  @override
  void revoke() => _loaded = false;

  @override
  void flush() {}

  @override
  Map<String, String?>? clickIds() => null;

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    if (!_loaded) return MetaPixelDispatch.dropped;
    if (eventName == 'Purchase') {
      purchases.add((eventId: eventId, params: Map.of(params)));
    }
    return MetaPixelDispatch.sent;
  }
}

Future<ConsentService> _purchaseConsent(
  _PurchaseBridge bridge, {
  MarketingConsentChoice choice = MarketingConsentChoice.granted,
}) async {
  final service = ConsentService(bridge: bridge, pixelId: 'purchase-test');
  await service.hydrate();
  if (choice == MarketingConsentChoice.granted) {
    await service.grantMarketing();
  } else if (choice == MarketingConsentChoice.declined) {
    await service.declineMarketing();
  }
  return service;
}

Map<String, dynamic> _settledPurchase({
  String orderId = 'order-1',
  int amountCents = 300000,
}) {
  final quote = <String, Object?>{
    ...specialOfferPriceQuotePayload(),
    'terms_version': 'education_package_v3',
    'education_duration_months': 12,
    'included_membership_months': 12,
    'calendar_policy': 'utc_clamp_v1',
    'membership_extension_policy': 'append_paid_coverage_v1',
    'course_access_policy': 'retained_purchase_access_v1',
    'payable_amount_cents': amountCents,
    if (amountCents == 0) ...{
      'deduction_amount_cents': 398980,
      'small_balance_credit_amount_cents': 20,
      'formatted_deduction': '3 989,80 kr',
      'formatted_small_balance_credit': '0,20 kr',
      'formatted_payable_price': '0 kr',
    },
  }..remove('included_membership_days');
  return {
    'order_id': orderId,
    'status': 'fulfilled',
    'payment_status': 'settled',
    'can_recheck': false,
    'revision': 2,
    'message': 'Betalningen och leveransen av paketet är klara.',
    'price_quote': quote,
  };
}

Future<void> _pumpPurchaseResult(
  WidgetTester tester, {
  required CheckoutApi api,
  required ConsentService consent,
  bool authenticated = true,
  bool cancelled = false,
}) => tester.pumpWidget(
  ProviderScope(
    key: UniqueKey(),
    overrides: [
      ...appShellRenderInputOverrides(),
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'https://api.test',
          subscriptionsEnabled: true,
        ),
      ),
      authControllerProvider.overrideWith(
        (ref) => TestAuthController(hasStoredToken: false),
      ),
      authSessionScopeProvider.overrideWithValue(
        authenticated
            ? const AuthSessionScope.authenticated(
                userId: 'buyer',
                generation: 1,
              )
            : const AuthSessionScope.anonymous(),
      ),
      checkoutApiProvider.overrideWithValue(api),
      consentServiceProvider.overrideWith((ref) => consent),
    ],
    child: MaterialApp(
      home: SpecialOfferResultPage(orderId: 'order-1', cancelled: cancelled),
    ),
  ),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets(
    'settled package reports the frozen payable quote once across refresh and reload',
    (tester) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge);
      final api = _ResultApi(_settledPurchase());
      await _pumpPurchaseResult(tester, api: api, consent: consent);
      await tester.pumpAndSettle();
      expect(bridge.purchases.length, 1);
      expect(bridge.purchases.single.eventId, 'order-1');
      expect(bridge.purchases.single.params['value'], 3000.0);
      expect(bridge.purchases.single.params['currency'], 'sek');

      await tester.tap(find.text('Hämta kurslänkar igen'));
      await tester.pumpAndSettle();
      expect(api.reads, 2);
      expect(bridge.purchases.length, 1);

      final reloadBridge = _PurchaseBridge();
      final reloadConsent = await _purchaseConsent(reloadBridge);
      await _pumpPurchaseResult(tester, api: api, consent: reloadConsent);
      await tester.pumpAndSettle();
      expect(api.reads, 3);
      expect(reloadBridge.purchases, isEmpty);
    },
  );

  testWidgets(
    'verified zero-value package keeps its actual amount on a cancel return',
    (tester) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge);
      await _pumpPurchaseResult(
        tester,
        api: _ResultApi(_settledPurchase(amountCents: 0)),
        consent: consent,
        cancelled: true,
      );
      await tester.pumpAndSettle();
      expect(bridge.purchases.length, 1);
      expect(bridge.purchases.single.eventId, 'order-1');
      expect(bridge.purchases.single.params['value'], 0.0);
      expect(bridge.purchases.single.params['currency'], 'sek');
    },
  );

  for (final (status, payment) in <(String, String?)>[
    ('pending', 'settled'),
    ('blocked', 'settled'),
    ('canceled', 'settled'),
    ('refunded', 'settled'),
    ('fulfilled', 'pending'),
    ('fulfilled', 'unknown'),
    ('fulfilled', 'not_paid'),
    ('fulfilled', 'refunded'),
    ('fulfilled', null),
  ]) {
    testWidgets(
      'package $status with payment $payment does not report Purchase',
      (tester) async {
        final bridge = _PurchaseBridge();
        final consent = await _purchaseConsent(bridge);
        await _pumpPurchaseResult(
          tester,
          api: _ResultApi({
            ..._settledPurchase(),
            'status': status,
            'payment_status': payment,
          }),
          consent: consent,
        );
        await tester.pumpAndSettle();
        expect(bridge.purchases, isEmpty);
      },
    );
  }

  for (final scenario in [
    'wrong order',
    'missing quote',
    'invalid quote',
    'anonymous',
  ]) {
    testWidgets('$scenario cannot report a package Purchase', (tester) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge);
      final result = _settledPurchase();
      if (scenario == 'wrong order') result['order_id'] = 'another-order';
      if (scenario == 'missing quote') result.remove('price_quote');
      if (scenario == 'invalid quote') {
        (result['price_quote'] as Map)['payable_amount_cents'] = -1;
      }
      await _pumpPurchaseResult(
        tester,
        api: _ResultApi(result),
        consent: consent,
        authenticated: scenario != 'anonymous',
      );
      await tester.pumpAndSettle();
      expect(bridge.purchases, isEmpty);
    });
  }

  for (final choice in [
    MarketingConsentChoice.unset,
    MarketingConsentChoice.declined,
  ]) {
    testWidgets('package Purchase respects consent ${choice.name}', (
      tester,
    ) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge, choice: choice);
      await _pumpPurchaseResult(
        tester,
        api: _ResultApi(_settledPurchase()),
        consent: consent,
      );
      await tester.pumpAndSettle();
      expect(bridge.purchases, isEmpty);
    });
  }

  testWidgets(
    'withdrawal while the package result is pending prevents Purchase',
    (tester) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge);
      final api = _DelayedReceiptApi();
      await _pumpPurchaseResult(tester, api: api, consent: consent);
      await tester.pump();
      await consent.declineMarketing();
      api.calls.single.$2.complete(_settledPurchase());
      await tester.pumpAndSettle();
      expect(bridge.purchases, isEmpty);
    },
  );

  testWidgets(
    'an explicit exact-order recheck reports only the settled result',
    (tester) async {
      final bridge = _PurchaseBridge();
      final consent = await _purchaseConsent(bridge);
      final api = _ResultApi({
        ..._settledPurchase(),
        'status': 'blocked',
        'can_recheck': true,
      });
      await _pumpPurchaseResult(tester, api: api, consent: consent);
      await tester.pumpAndSettle();
      expect(bridge.purchases, isEmpty);
      await tester.tap(find.text('Kontrollera igen'));
      await tester.pumpAndSettle();
      expect(api.rechecks, 1);
      expect(bridge.purchases.length, 1);
      expect(bridge.purchases.single.eventId, 'order-1');
    },
  );

  for (final change in ['order', 'account', 'logout', 'navigation']) {
    testWidgets(
      'late package settlement after $change cannot report Purchase',
      (tester) async {
        final bridge = _PurchaseBridge();
        final consent = await _purchaseConsent(bridge);
        final api = _DelayedReceiptApi();
        final identity = StateProvider<AuthSessionScope>(
          (ref) => const AuthSessionScope.authenticated(
            userId: 'buyer',
            generation: 1,
          ),
        );
        final container = ProviderContainer(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            authControllerProvider.overrideWith(
              (ref) => TestAuthController(hasStoredToken: false),
            ),
            authSessionScopeProvider.overrideWith((ref) => ref.watch(identity)),
            checkoutApiProvider.overrideWithValue(api),
            consentServiceProvider.overrideWith((ref) => consent),
          ],
        );
        addTearDown(container.dispose);
        final router = GoRouter(
          initialLocation: '/result/order-1',
          routes: [
            GoRoute(
              path: '/result/:order',
              builder: (_, state) => SpecialOfferResultPage(
                orderId: state.pathParameters['order']!,
              ),
            ),
            GoRoute(
              path: '/away',
              builder: (_, state) => const Scaffold(body: Text('Annan sida')),
            ),
          ],
        );
        addTearDown(router.dispose);
        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pump();
        if (change == 'navigation') {
          unawaited(router.push<void>('/away'));
        } else if (change == 'order') {
          router.go('/result/order-2');
        } else {
          container.read(identity.notifier).state = change == 'logout'
              ? const AuthSessionScope.anonymous()
              : const AuthSessionScope.authenticated(
                  userId: 'another-buyer',
                  generation: 2,
                );
        }
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 400));
        api.calls.first.$2.complete(_settledPurchase());
        if (change != 'navigation') api.finish(1);
        await tester.pumpAndSettle();
        expect(bridge.purchases, isEmpty);
        expect(
          find.text('Betalningen och leveransen av paketet är klara.'),
          findsNothing,
        );
      },
    );
  }

  testWidgets(
    'changing order or account discards stale package status, including a late response',
    (tester) async {
      final api = _DelayedReceiptApi();
      final identity = StateProvider<AuthSessionScope>(
        (ref) =>
            const AuthSessionScope.authenticated(userId: 'x', generation: 1),
      );
      final container = ProviderContainer(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
            ),
          ),
          checkoutApiProvider.overrideWithValue(api),
          authSessionScopeProvider.overrideWith((ref) => ref.watch(identity)),
        ],
      );
      addTearDown(container.dispose);
      final router = GoRouter(
        initialLocation: '/result?order_id=A',
        routes: [
          GoRoute(
            path: '/result',
            builder: (ctx, state) => SpecialOfferResultPage(
              orderId: state.uri.queryParameters['order_id']!,
            ),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();
      expect(api.calls.map((e) => e.$1), ['A']);
      router.go('/result?order_id=B');
      await tester.pump();
      await tester.pump();
      expect(api.calls.map((e) => e.$1), ['A', 'B']);
      api.finish(1);
      await tester.pump();
      api.finish(0);
      await tester.pump();
      expect(find.text('Köpstatus 0'), findsNothing);
      expect(find.text('Köpstatus 1'), findsOneWidget);
      container.read(identity.notifier).state =
          const AuthSessionScope.authenticated(userId: 'y', generation: 2);
      await tester.pump();
      await tester.pump();
      expect(find.text('Köpstatus 1'), findsNothing);
      expect(api.calls.map((e) => e.$1), ['A', 'B', 'B']);
      api.finish(2);
      await tester.pump();
      expect(find.text('Köpstatus 2'), findsOneWidget);
    },
  );
  for (final billing in ['pending', 'requires_review']) {
    testWidgets('fulfilled with $billing billing keeps education primary', (
      tester,
    ) async {
      final api = _ResultApi({
        'order_id': 'order-1',
        'status': 'fulfilled',
        'can_recheck': false,
        'message':
            'Utbildningen är tillgänglig. Medlemsbetalningen kontrolleras.',
        'billing_status': billing,
        'purchased_courses': [_purchased.first],
        'display_dates': {'next_billing_at': '13 november 2027'},
      });
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
          ],
          child: const MaterialApp(
            home: SpecialOfferResultPage(orderId: 'order-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.widgetWithText(FilledButton, 'Öppna utbildningen'),
        findsOneWidget,
      );
      expect(find.text('Visa mitt medlemskap'), findsOneWidget);
      expect(find.textContaining('Nästa debitering:'), findsNothing);
      expect(find.text('Kontrollera igen'), findsNothing);
      api.result['billing_status'] = 'confirmed';
      api.result['message'] = 'Nästa medlemsbetalning är bekräftad.';
      await tester.tap(find.text('Hämta medlemsstatus'));
      await tester.pumpAndSettle();
      expect(api.reads, 2);
      expect(api.rechecks, 0);
      expect(find.text('Nästa debitering: 13 november 2027'), findsOneWidget);
      expect(find.text('Hämta medlemsstatus'), findsNothing);
      expect(
        find.widgetWithText(FilledButton, 'Öppna utbildningen'),
        findsOneWidget,
      );
    });
  }

  for (final multiple in [false, true]) {
    testWidgets('opens the purchased course page (multiple=$multiple)', (
      tester,
    ) async {
      final id = multiple ? _two : _one;
      final slug = multiple ? 'andra-kursen' : 'forsta-kursen';
      final api = _ResultApi({
        'order_id': 'order-1',
        'status': 'fulfilled',
        'can_recheck': false,
        'message': 'Köpet är klart.',
        'billing_status': 'requires_review',
        'purchased_courses': multiple ? _purchased : [_purchased.first],
      });
      final router = GoRouter(
        initialLocation: '/result',
        routes: [
          GoRoute(
            path: '/result',
            builder: (_, state) =>
                const SpecialOfferResultPage(orderId: 'order-1'),
          ),
          GoRoute(
            path: RoutePath.course,
            builder: (_, state) =>
                CoursePage(slug: state.pathParameters['slug']!),
          ),
        ],
      );
      addTearDown(router.dispose);
      final lookups = <String>[];
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            authControllerProvider.overrideWith(
              (ref) => TestAuthController(hasStoredToken: false),
            ),
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.authenticated(
                userId: 'buyer',
                generation: 1,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
            courseEntryViewProvider.overrideWith((ref, key) async {
              lookups.add(key);
              expect(key, anyOf(id, slug));
              return _entry(id, slug);
            }),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      if (multiple) {
        final titles = tester
            .widgetList<FilledButton>(find.byType(FilledButton))
            .map((button) => (button.child! as Text).data);
        expect(titles, _purchased.map((row) => row['title']));
      }
      await tester.tap(
        find.text(multiple ? 'Andra kursen' : 'Öppna utbildningen'),
      );
      await tester.pumpAndSettle();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.courseWithSlug(slug),
      );
      expect(tester.widget<CoursePage>(find.byType(CoursePage)).slug, slug);
      expect(lookups, [id, slug]);
      expect(api.reads, 1);
      expect(api.rechecks, 0);
    });
  }

  testWidgets(
    'a failed course lookup keeps the receipt and retries the same course',
    (tester) async {
      final api = _ResultApi({
        'order_id': 'order-1',
        'status': 'fulfilled',
        'can_recheck': false,
        'message': 'Köpet är klart.',
        'purchased_courses': [_purchased.first],
      });
      final entries = [
        _entry(_two, 'annan-kurs'),
        _entry(_one, _one),
        _entry(_one, 'kurs', enrolled: false),
        _entry(_one, 'kurs'),
      ];
      var attempts = 0;
      final router = GoRouter(
        initialLocation: '/result',
        routes: [
          GoRoute(
            path: '/result',
            builder: (_, state) =>
                const SpecialOfferResultPage(orderId: 'order-1'),
          ),
          GoRoute(
            path: RoutePath.course,
            builder: (_, state) => Text(state.pathParameters['slug']!),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.authenticated(
                userId: 'buyer',
                generation: 1,
              ),
            ),
            courseEntryViewProvider.overrideWith((ref, id) async {
              expect(id, _one);
              if (attempts++ == 0) throw StateError('unavailable');
              return entries[attempts - 2];
            }),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      for (var i = 0; i < 4; i++) {
        await tester.tap(find.text('Öppna utbildningen'));
        await tester.pumpAndSettle();
        expect(
          find.text('Kursen kunde inte öppnas. Försök igen.'),
          findsOneWidget,
        );
        expect(find.text('Köpet är klart.'), findsOneWidget);
      }
      await tester.tap(find.text('Öppna utbildningen'));
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/course/kurs');
      expect(api.reads, 1);
      expect(api.rechecks, 0);
    },
  );

  for (final changeOrder in [false, true]) {
    testWidgets(
      'course lookup is discarded on change of ${changeOrder ? "order" : "account"}',
      (tester) async {
        final identity = StateProvider<AuthSessionScope>(
          (ref) => const AuthSessionScope.authenticated(
            userId: 'original',
            generation: 1,
          ),
        );
        final api = _DelayedReceiptApi();
        final lookup = Completer<CourseEntryViewData>();
        final container = ProviderContainer(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
            authSessionScopeProvider.overrideWith((ref) => ref.watch(identity)),
            courseEntryViewProvider.overrideWith((ref, id) {
              expect(id, _one);
              return lookup.future;
            }),
          ],
        );
        addTearDown(container.dispose);
        final router = GoRouter(
          initialLocation: '/result/first',
          routes: [
            GoRoute(
              path: '/result/:order',
              builder: (_, state) => SpecialOfferResultPage(
                orderId: state.pathParameters['order']!,
              ),
            ),
            GoRoute(
              path: RoutePath.course,
              builder: (_, state) => const Text('Kursen öppnades'),
            ),
          ],
        );
        addTearDown(router.dispose);
        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pump();
        api.calls.single.$2.complete({
          'order_id': 'first',
          'status': 'fulfilled',
          'message': 'Köpet är klart.',
          'can_recheck': false,
          'purchased_courses': [_purchased.first],
        });
        await tester.pumpAndSettle();
        await tester.tap(find.text('Öppna utbildningen'));
        await tester.pump();
        if (changeOrder) {
          router.go('/result/second');
        } else {
          container
              .read(identity.notifier)
              .state = const AuthSessionScope.authenticated(
            userId: 'new',
            generation: 2,
          );
        }
        await tester.pump();
        await tester.pump();
        lookup.complete(_entry(_one, 'gammal-kurs'));
        api.finish(1);
        await tester.pumpAndSettle();
        expect(find.text('Köpstatus 1'), findsOneWidget);
        expect(find.text('Kursen öppnades'), findsNothing);
      },
    );
  }

  testWidgets(
    'a malformed or missing course list can be refreshed without losing payment status',
    (tester) async {
      final api = _DelayedReceiptApi();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
          ],
          child: const MaterialApp(
            home: SpecialOfferResultPage(orderId: 'order-1'),
          ),
        ),
      );
      await tester.pump();
      final receipt = {
        'order_id': 'order-1',
        'status': 'fulfilled',
        'message': 'Betalt och levererat.',
        'can_recheck': false,
      };
      api.calls.first.$2.complete({
        ...receipt,
        'purchased_courses': [_purchased.first, _purchased.first],
      });
      await tester.pumpAndSettle();
      expect(find.text('Öppna utbildningen'), findsNothing);
      await tester.tap(find.text('Hämta kurslänkar igen'));
      api.calls[1].$2.completeError(StateError('unavailable'));
      await tester.pumpAndSettle();
      expect(find.text('Betalt och levererat.'), findsOneWidget);
      expect(
        find.text('Kurslänkarna kunde inte uppdateras. Försök igen.'),
        findsOneWidget,
      );
      await tester.tap(find.text('Hämta kurslänkar igen'));
      api.calls[2].$2.complete({
        ...receipt,
        'purchased_courses': [_purchased.first],
      });
      await tester.pumpAndSettle();
      expect(find.text('Öppna utbildningen'), findsOneWidget);
      expect(api.calls.map((call) => call.$1), [
        'order-1',
        'order-1',
        'order-1',
      ]);
      expect(api.rechecks, 0);
    },
  );

  testWidgets('cancel returns to the offer from the authenticated order', (
    tester,
  ) async {
    const offerId = 'e09ef2b4-863b-5fe2-841e-b9db0387be91';
    final api = _ResultApi({
      'order_id': 'order-1',
      'special_offer_id': offerId,
      'status': 'pending',
      'payment_status': 'pending',
      'can_recheck': false,
      'message': 'Väntar på betalning.',
    });
    final router = GoRouter(
      initialLocation: '/checkout/cancel',
      routes: [
        GoRoute(
          path: '/checkout/cancel',
          builder: (context, state) =>
              const SpecialOfferResultPage(orderId: 'order-1', cancelled: true),
        ),
        GoRoute(
          path: '/offers/:id',
          builder: (context, state) =>
              Text('Erbjudande ${state.pathParameters['id']}'),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
            ),
          ),
          checkoutApiProvider.overrideWithValue(api),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Erbjudande $offerId'), findsOneWidget);
    expect(api.reads, 1);
    expect(api.rechecks, 0);
  });
  testWidgets('purchase result displays the stored price and deduction', (
    tester,
  ) async {
    final api = _ResultApi({
      'order_id': 'order-1',
      'status': 'fulfilled',
      'can_recheck': false,
      'revision': 2,
      'message': 'Paketet är klart.',
      'price_quote': specialOfferPriceQuotePayload(),
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
            ),
          ),
          checkoutApiProvider.overrideWithValue(api),
        ],
        child: const MaterialApp(
          home: SpecialOfferResultPage(orderId: 'order-1'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Köpbelopp'), findsOneWidget);
    expect(find.text('3 000 kr'), findsOneWidget);
    expect(find.text('−990 kr'), findsOneWidget);
  });
  for (final state in [
    'pending',
    'blocked',
    'fulfilled',
    'refunded',
    'canceled',
  ]) {
    testWidgets(
      'canonical $state has no implicit recheck or redirect success',
      (tester) async {
        final api = _ResultApi({
          'order_id': 'order-1',
          'status': state,
          if (state != 'fulfilled') 'purchased_courses': _purchased,
          'can_recheck': false,
          'revision': 2,
          'message': 'Kanoniskt köpresultat',
        });
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              ...appShellRenderInputOverrides(),
              appConfigProvider.overrideWithValue(
                const AppConfig(
                  apiBaseUrl: 'https://api.test',
                  subscriptionsEnabled: true,
                ),
              ),
              checkoutApiProvider.overrideWithValue(api),
            ],
            child: const MaterialApp(
              home: SpecialOfferResultPage(orderId: 'order-1'),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Kanoniskt köpresultat'), findsOneWidget);
        expect(find.text('Öppna utbildningen'), findsNothing);
        expect(find.text('Andra kursen'), findsNothing);
        expect(
          find.text('Hämta kurslänkar igen'),
          state == 'fulfilled' ? findsOneWidget : findsNothing,
        );
        expect(find.text('Kontrollera igen'), findsNothing);
        expect(api.reads, 1);
        expect(api.rechecks, 0);
      },
    );
  }

  testWidgets(
    'only explicit permitted exact-order recheck can complete delivery',
    (tester) async {
      final api = _ResultApi({
        'order_id': 'order-1',
        'status': 'blocked',
        'can_recheck': true,
        'revision': 2,
        'message': 'Betalningen är registrerad.',
      });
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellRenderInputOverrides(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://api.test',
                subscriptionsEnabled: true,
              ),
            ),
            checkoutApiProvider.overrideWithValue(api),
          ],
          child: const MaterialApp(
            home: SpecialOfferResultPage(orderId: 'order-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(api.rechecks, 0);
      await tester.tap(find.text('Kontrollera igen'));
      await tester.pumpAndSettle();
      expect(api.rechecks, 1);
      expect(
        find.text('Betalningen och leveransen av paketet är klara.'),
        findsOneWidget,
      );
      expect(find.text('Kontrollera igen'), findsNothing);
    },
  );

  testWidgets('wrong order response cannot become success', (tester) async {
    final api = _ResultApi({
      'order_id': 'different',
      'status': 'fulfilled',
      'can_recheck': false,
      'message': 'Falsk framgång',
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
            ),
          ),
          checkoutApiProvider.overrideWithValue(api),
        ],
        child: const MaterialApp(
          home: SpecialOfferResultPage(orderId: 'order-1'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Falsk framgång'), findsNothing);
    expect(
      find.text('Köpets status kunde inte hämtas. Försök igen.'),
      findsOneWidget,
    );
    expect(api.rechecks, 0);
  });
}
