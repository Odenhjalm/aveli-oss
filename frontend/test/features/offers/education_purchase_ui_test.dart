import 'package:flutter/material.dart';
import 'dart:io';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/data/education_offer_facts.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';
import 'package:aveli/features/offers/presentation/special_offer_package_page.dart';
import 'package:aveli/features/offers/presentation/special_offer_result_page.dart';
import 'package:aveli/features/offers/presentation/special_offer_acquisition_checkout_page.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import '../../helpers/app_shell_test_overrides.dart';
import '../../helpers/discovery_feed_test_utils.dart';
import '../../helpers/special_offer_price_quote_test_utils.dart';

const orderId = 'eb609ccc-a67c-5ae3-8288-4597b56c0954';
Map<String, dynamic> quote(int months) => {
  ...specialOfferPriceQuotePayload()..remove('included_membership_days'),
  'terms_version': 'education_package_v3',
  'education_duration_months': months,
  'included_membership_months': months,
  'calendar_policy': 'utc_clamp_v1',
  'membership_extension_policy': 'append_paid_coverage_v1',
  'course_access_policy': 'retained_purchase_access_v1',
};
Map<String, dynamic> launch(String kind) => {
  'response_version': 'education_checkout_v1',
  'kind': kind,
  'order_id': orderId,
  'attempt_id': 'attempt',
  'session_id': kind == 'hosted' ? 'cs_test' : null,
  'checkout_url': kind == 'hosted'
      ? 'https://checkout.stripe.com/c/pay/cs_test'
      : null,
  'result_url':
      'https://app.example.invalid/#/checkout/return?special_offer_order_id=$orderId',
  'price_quote': quote(12),
};
EducationOfferFacts facts(int months) => EducationOfferFacts(
  months: months,
  educationText: months == 12
      ? 'Ettårig utbildning. Medlemskap i Aveli ingår under hela utbildningsåret.'
      : 'Utbildning i 9 månader. Medlemskap i Aveli ingår under hela utbildningen.',
  existingMemberText:
      '$months månader läggs till efter din befintliga medlemstid.',
  newMemberText: 'Engångsköp. Inget löpande abonnemang startas.',
);

class TestApi extends CheckoutApi {
  TestApi(this.data, {this.launchKind = 'pending', this.legacyPending = false})
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: const TokenStorage(),
        ),
      );
  Map<String, dynamic> data;
  final String launchKind;
  final bool legacyPending;
  int reads = 0, rechecks = 0, checkoutCalls = 0;
  @override
  Future<Map<String, dynamic>> specialOfferResult(String id) async {
    expect(id, orderId);
    reads++;
    return data;
  }

  @override
  Future<Map<String, dynamic>> recheckSpecialOffer(
    String id,
    int revision,
  ) async {
    expect(id, orderId);
    expect(revision, 1);
    rechecks++;
    return data;
  }

  @override
  Future<CheckoutLaunch> createSpecialOfferAcquisitionCheckout({
    required String specialOfferId,
    required String acquisitionIntentId,
    required String acquisitionIntentToken,
    SpecialOfferAuthorityContext? authorityContext,
    String? expectedQuoteId,
  }) async {
    checkoutCalls++;
    return CheckoutLaunch.fromJson({
      ...launch(launchKind),
      if (legacyPending) 'attempt_id': null,
      if (legacyPending) 'price_quote': null,
    });
  }
}

void main() {
  setUpAll(() async {
    if (const String.fromEnvironment('EDUCATION_SCREENSHOT_DIR').isEmpty) {
      return;
    }
    final icons = FontLoader('MaterialIcons');
    icons.addFont(
      File(
        '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
      ).readAsBytes().then((bytes) => ByteData.view(bytes.buffer)),
    );
    await icons.load();
  });
  for (final months in [9, 12]) {
    test(
      'v3 uses $months calendar months without legacy day approximation',
      () {
        final parsed = SpecialOfferPriceQuote.fromResponse(quote(months));
        expect(parsed.educationDurationMonths, months);
        expect(parsed.includedMembershipDays, isNull);
        for (final bad in [
          {...quote(months), 'included_membership_days': 30},
          {...quote(months), 'included_membership_months': 6},
          {...quote(months), 'terms_version': 'future'},
        ]) {
          expect(
            () => SpecialOfferPriceQuote.fromResponse(bad),
            throwsFormatException,
          );
        }
      },
    );
    testWidgets(
      'offer visibly includes server $months month facts near purchase',
      (tester) async {
        final captureKey = GlobalKey();
        tester.view.physicalSize = months == 9
            ? const Size(390, 844)
            : const Size(1100, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        const capture = String.fromEnvironment('EDUCATION_SCREENSHOT_DIR');
        if (capture.isNotEmpty) {
          final recorder = ui.PictureRecorder();
          Canvas(recorder).drawRect(
            const Rect.fromLTWH(0, 0, 1600, 1000),
            Paint()..color = const Color(0xfff5f1ec),
          );
          final picture = recorder.endRecording();
          final background = await tester.runAsync(
            () => picture.toImage(1600, 1000),
          );
          picture.dispose();
          PaintingBinding.instance.imageCache.putIfAbsent(
            const NetworkImage('https://fixture.test/background'),
            () => OneFrameImageStreamCompleter(
              Future.value(ImageInfo(image: background!)),
            ),
          );
        }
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
              if (capture.isNotEmpty)
                uiBackgroundRenderInputProvider.overrideWith(
                  (ref, key) async => const UiBackgroundRenderInput(
                    resolvedUrl: 'https://fixture.test/background',
                  ),
                ),
              specialOfferPackageViewProvider('offer-1').overrideWith(
                (ref) async => specialOfferPackageView(
                  checkoutAvailable: true,
                  cta: const DiscoveryCtaData(
                    type: 'buy_package',
                    textId: 'special_offer.buy_package',
                    enabled: true,
                    action: {
                      'type': 'special_offer_checkout',
                      'label': 'Köp utbildningspaketet',
                    },
                    reasonCode: null,
                  ),
                  educationFacts: facts(months),
                  priceQuote: SpecialOfferPriceQuote.fromResponse(
                    quote(months),
                  ),
                ),
              ),
            ],
            child: RepaintBoundary(
              key: captureKey,
              child: ColoredBox(
                color: Colors.white,
                child: MaterialApp(
                  debugShowCheckedModeBanner: false,
                  theme: ThemeData(useMaterial3: true, fontFamily: 'NotoSans'),
                  home: const SpecialOfferPackagePage(
                    specialOfferId: 'offer-1',
                  ),
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.byKey(const ValueKey('education-membership-terms')),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text(facts(months).educationText), findsOneWidget);
        expect(find.text(facts(months).existingMemberText), findsOneWidget);
        expect(
          find.byKey(const ValueKey('special-offer-upper-cta')),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        const directory = String.fromEnvironment('EDUCATION_SCREENSHOT_DIR');
        if (directory.isNotEmpty) {
          await tester.ensureVisible(
            find.byKey(const ValueKey('special-offer-package-summary-price')),
          );
          await tester.pumpAndSettle();
          final boundary =
              captureKey.currentContext!.findRenderObject()!
                  as RenderRepaintBoundary;
          final bytes = await tester.runAsync(() async {
            final image = await boundary.toImage(pixelRatio: 1);
            final data = await image.toByteData(format: ui.ImageByteFormat.png);
            image.dispose();
            return data!.buffer.asUint8List();
          });
          File(
            '$directory/offer-$months-months.png',
          ).writeAsBytesSync(bytes!, flush: true);
        }
      },
    );
  }
  test('v3 surfaces are exclusive and foreign checkout URLs are rejected', () {
    for (final kind in ['hosted', 'pending', 'completed']) {
      final parsed = CheckoutLaunch.fromJson(launch(kind));
      expect(parsed.kind, kind);
      expect(
        parsed.resultPath,
        '/checkout/return?special_offer_order_id=$orderId',
      );
    }
    for (final bad in [
      {
        ...launch('hosted'),
        'checkout_url': 'https://checkout.stripe.com.evil.test/pay',
      },
      {...launch('hosted'), 'checkout_url': 'javascript:alert(1)'},
      {
        ...launch('completed'),
        'checkout_url': 'https://checkout.stripe.com/pay',
      },
      {
        ...launch('pending'),
        'result_url':
            'https://app.example.invalid/#/checkout/return?special_offer_order_id=other',
      },
      {...launch('pending'), 'kind': 'embedded'},
    ]) {
      expect(() => CheckoutLaunch.fromJson(bad), throwsFormatException);
    }
  });
  test('legacy pending without v3 terms retains a status-only surface', () {
    final payload = {
      ...launch('pending'),
      'attempt_id': null,
      'price_quote': null,
    };
    final parsed = CheckoutLaunch.fromJson(payload);
    expect(parsed.kind, 'pending');
    expect(parsed.priceQuote, isNull);
    expect(parsed.url.isEmpty, isTrue);
    expect(
      parsed.resultPath,
      '/checkout/return?special_offer_order_id=$orderId',
    );
    for (final bad in [
      {...payload, 'order_id': 'not-an-order-uuid'},
      {...payload, 'checkout_url': 'https://checkout.stripe.com/c/pay/cs_test'},
      {...payload, 'client_secret': 'unexpected-surface'},
      {
        ...payload,
        'price_quote': quote(12)..remove('education_duration_months'),
      },
      {
        ...payload,
        'result_url':
            'https://app.example.invalid/#/checkout/return?special_offer_order_id=$orderId&other=1',
      },
      {
        ...payload,
        'result_url':
            'https://app.example.invalid/#/checkout/return?special_offer_order_id=other',
      },
    ]) {
      expect(() => CheckoutLaunch.fromJson(bad), throwsFormatException);
    }
  });
  for (final kind in ['hosted', 'completed']) {
    test('$kind still requires v3 quote and attempt', () {
      for (final bad in [
        {...launch(kind), 'price_quote': null},
        {...launch(kind), 'attempt_id': null},
        {...launch(kind), 'attempt_id': ''},
      ]) {
        expect(() => CheckoutLaunch.fromJson(bad), throwsFormatException);
      }
    });
  }
  for (final (kind, legacyPending) in [
    ('completed', false),
    ('pending', false),
    ('pending', true),
  ]) {
    testWidgets(
      '$kind (legacy=$legacyPending) opens own result without hosted redirect',
      (tester) async {
        final api = TestApi(
          {
            'order_id': orderId,
            'status': kind == 'completed' ? 'fulfilled' : 'pending',
            'can_recheck': false,
            'message': 'Status $orderId',
          },
          launchKind: kind,
          legacyPending: legacyPending,
        );
        final redirects = <String>[];
        final router = GoRouter(
          initialLocation: '/buy',
          routes: [
            GoRoute(
              path: '/buy',
              builder: (c, s) => const SpecialOfferAcquisitionCheckoutPage(
                specialOfferId: 'offer-1',
                acquisitionIntentId: 'intent',
                acquisitionIntentToken: 'token',
                expectedQuoteId: 'quote',
              ),
            ),
            GoRoute(
              path: '/checkout/return',
              builder: (c, s) => SpecialOfferResultPage(
                orderId: s.uri.queryParameters['special_offer_order_id']!,
              ),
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
              specialOfferAcquisitionHostedCheckoutRedirectProvider
                  .overrideWithValue((url) async {
                    redirects.add(url);
                  }),
            ],
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Status $orderId'), findsOneWidget);
        expect(redirects, isEmpty);
        expect(api.checkoutCalls, 1);
        expect(api.reads, 1);
        expect(api.rechecks, 0);
        if (kind == 'pending') {
          expect(find.text('Hämta köpstatus'), findsOneWidget);
          expect(find.text('Fortsätt i samma kassa'), findsNothing);
        }
      },
    );
  }
  testWidgets(
    'pending can be rechecked then resumes the same verified checkout',
    (tester) async {
      final api = TestApi({
        'order_id': orderId,
        'terms_version': 'education_package_v3',
        'status': 'pending',
        'revision': 1,
        'can_recheck': true,
        'message': 'Vi kontrollerar betalningen.',
        'price_quote': quote(9),
      });
      final redirects = <String>[];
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
            educationResultCheckoutRedirectProvider.overrideWithValue((
              url,
            ) async {
              redirects.add(url);
            }),
          ],
          child: const MaterialApp(
            home: SpecialOfferResultPage(orderId: orderId),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(api.rechecks, 0);
      api.data = {
        ...api.data,
        'recovery_action': 'resume_checkout',
        'checkout_url': 'https://checkout.stripe.com/c/pay/cs_original',
      };
      await tester.tap(find.text('Kontrollera igen'));
      await tester.pumpAndSettle();
      expect(api.rechecks, 1);
      await tester.tap(find.text('Fortsätt i samma kassa'));
      await tester.pumpAndSettle();
      expect(redirects, ['https://checkout.stripe.com/c/pay/cs_original']);
    },
  );
  for (final billing in ['pending', 'confirmed', 'canceled']) {
    testWidgets(
      'paid result shows education separately from $billing billing',
      (tester) async {
        final api = TestApi({
          'order_id': orderId,
          'terms_version': 'education_package_v3',
          'status': 'fulfilled',
          'revision': 1,
          'can_recheck': false,
          'message': 'Utbildningen är tillgänglig.',
          'billing_status': billing,
          'price_quote': quote(12),
          'display_dates': {
            'education_start': '25 oktober 2026',
            'education_end': '25 oktober 2027',
            'access_ends_at': '25 november 2027',
            'next_billing_at': '25 november 2027',
          },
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
              home: SpecialOfferResultPage(orderId: orderId),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.text('Utbildningen slutar: 25 oktober 2027'),
          findsOneWidget,
        );
        expect(
          find.text('Din medlemstid gäller till: 25 november 2027'),
          findsOneWidget,
        );
        expect(
          find.text('Nästa debitering: 25 november 2027'),
          billing == 'confirmed' ? findsOneWidget : findsNothing,
        );
      },
    );
  }
  testWidgets('iOS result is read only until the native phase', (tester) async {
    final api = TestApi({
      'order_id': orderId,
      'status': 'pending',
      'revision': 1,
      'can_recheck': true,
      'message': 'Väntar på betalning.',
      'recovery_action': 'resume_checkout',
      'checkout_url': 'https://checkout.stripe.com/c/pay/cs_existing',
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
              iosRuntime: true,
            ),
          ),
          checkoutApiProvider.overrideWithValue(api),
        ],
        child: const MaterialApp(
          home: SpecialOfferResultPage(orderId: orderId),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(api.reads, 1);
    expect(api.rechecks, 0);
    expect(find.text('Fortsätt i samma kassa'), findsNothing);
    expect(find.text('Kontrollera igen'), findsNothing);
  });
  testWidgets(
    'return from checkout keeps offer and links to own status without claiming failure',
    (tester) async {
      final router = GoRouter(
        initialLocation: '/offers/offer-1',
        routes: [
          GoRoute(
            path: '/offers/:id',
            builder: (c, s) => const SpecialOfferPackagePage(
              specialOfferId: 'offer-1',
              returnedOrderId: orderId,
            ),
          ),
          GoRoute(
            path: '/checkout/return',
            builder: (c, s) => Text(
              'Status ${s.uri.queryParameters['special_offer_order_id']}',
            ),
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
            specialOfferPackageViewProvider('offer-1').overrideWith(
              (ref) async => specialOfferPackageView(
                checkoutAvailable: true,
                educationFacts: facts(12),
              ),
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.path, '/offers/offer-1');
      await tester.tap(find.text('Kontrollera mitt köp'));
      await tester.pumpAndSettle();
      expect(find.text('Status $orderId'), findsOneWidget);
    },
  );
}
