import 'dart:async';
import 'dart:io';

import 'package:aveli/features/offers/data/education_offer_facts.dart';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/offers/presentation/special_offer_package_page.dart';
import 'package:aveli/features/offers/presentation/special_offer_video_hero.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/shared/widgets/payment_method_marks.dart';
import 'package:aveli/widgets/app_logo.dart';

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

typedef _CreateIntentHandler =
    Future<AcquisitionIntentLaunch> Function({
      String? offerId,
      String? campaignId,
      String? packageId,
      String? referrerUserId,
      String? offerLinkToken,
      String? originatingPath,
      String? destinationPath,
    });

class _FakeAcquisitionRepository extends AcquisitionRepository {
  _FakeAcquisitionRepository({this.handler})
    : super(
        client: ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: _FakeTokenStorage(),
        ),
      );

  final _CreateIntentHandler? handler;
  int createCalls = 0;
  final List<String?> offerIds = [];
  final List<String?> campaignIds = [];
  final List<String?> packageIds = [];
  final List<String?> referrerUserIds = [];
  final List<String?> offerLinkTokens = [];
  final List<String?> originatingPaths = [];
  final List<String?> destinationPaths = [];

  @override
  Future<AcquisitionIntentLaunch> createIntent({
    String? offerId,
    String? campaignId,
    String? packageId,
    String? referrerUserId,
    String? offerLinkToken,
    String? originatingPath,
    String? destinationPath,
  }) async {
    createCalls += 1;
    offerIds.add(offerId);
    campaignIds.add(campaignId);
    packageIds.add(packageId);
    referrerUserIds.add(referrerUserId);
    offerLinkTokens.add(offerLinkToken);
    originatingPaths.add(originatingPath);
    destinationPaths.add(destinationPath);
    final customHandler = handler;
    if (customHandler != null) {
      return customHandler(
        offerId: offerId,
        campaignId: campaignId,
        packageId: packageId,
        referrerUserId: referrerUserId,
        offerLinkToken: offerLinkToken,
        originatingPath: originatingPath,
        destinationPath: destinationPath,
      );
    }
    return const AcquisitionIntentLaunch(
      id: '11111111-1111-1111-1111-111111111111',
      token: 'opaque-token',
      status: 'created',
      destinationPath: '/offers/offer-1',
    );
  }
}

class _SilentPixelBridge implements MetaPixelBridge {
  @override
  void load(String pixelId) {}

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.sent;

  @override
  void flush() {}

  @override
  bool get isLoaded => false;

  @override
  void revoke() {}

  @override
  Map<String, String?>? clickIds() => null;
}

const double _packageCtaButtonMaxWidthForTest = 360;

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

const _iosStoreKitValidationConfig = AppConfig(
  apiBaseUrl: 'https://api.test',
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
  group('Payment method badges below purchase buttons', () {
    const upperCta = ValueKey<String>('special-offer-upper-cta');
    const purchasesOffConfig = AppConfig(
      apiBaseUrl: 'https://api.test',
      subscriptionsEnabled: true,
    );

    Future<void> pumpOffer(
      WidgetTester tester, {
      required AppConfig config,
      DiscoveryCtaData? cta,
      bool checkoutAvailable = true,
      bool giftAvailable = false,
      GiftQuote? giftQuote,
      SpecialOfferPackageView? packageView,
    }) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(config),
            giftClockProvider.overrideWithValue(
              () => DateTime.utc(2026, 12, 15),
            ),
            giftQuoteProvider.overrideWith(
              (ref, product) async =>
                  giftQuote ??
                  GiftQuote(
                    available: giftAvailable,
                    title: 'Utbildningspaket',
                    amountCents: 390000,
                    currency: 'sek',
                    termsHash:
                        'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
                  ),
            ),
            specialOfferPackageViewProvider('offer-1').overrideWith(
              (ref) async =>
                  packageView ??
                  specialOfferPackageView(
                    checkoutAvailable: checkoutAvailable,
                    cta: cta,
                    priceQuote: specialOfferPriceQuote(),
                  ),
            ),
          ],
          child: const MaterialApp(
            home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(upperCta),
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
    }

    Finder trays() =>
        find.byKey(PaymentMethodMarks.trayKey, skipOffstage: false);

    testWidgets(
      'December offers the package gift card at both purchase buttons',
      (tester) async {
        await pumpOffer(
          tester,
          config: _purchasesEnabledConfig,
          giftAvailable: true,
        );
        expect(find.text('Köp som presentkort'), findsOneWidget);
        final upperGift = tester.widget<GiftPurchaseButton>(
          find.byType(GiftPurchaseButton),
        );
        expect(upperGift.kind, GiftProductKind.specialOffer);
        expect(upperGift.productId, 'offer-1');

        final lower = find.byKey(
          const ValueKey<String>('special-offer-cta-buy_package'),
        );
        await tester.scrollUntilVisible(
          lower,
          300,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        expect(
          find.descendant(
            of: lower,
            matching: find.text('Köp som presentkort'),
          ),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'The package page shows the full gift value despite a course discount for the buyer',
      (tester) async {
        await pumpOffer(
          tester,
          config: _purchasesEnabledConfig,
          giftQuote: const GiftQuote(
            available: true,
            title: 'Utbildningspaket',
            currency: 'sek',
            amountCents: 399000,
            trioAmountCents: 798000,
            trioTermsHash: 'trio',
            includedMembershipMonths: 9,
          ),
          packageView: specialOfferPackageView(
            checkoutAvailable: true,
            priceQuote: specialOfferPriceQuote(),
            educationFacts: const EducationOfferFacts(
              months: 9,
              educationText: 'Medlemskap ingår',
              existingMemberText: '',
              newMemberText: '',
            ),
            valueSummary: const SpecialOfferValueSummaryData(
              packagePriceText: '3 990 kr',
              calculationText: 'Styckpriser',
              giftTrioSavingText: 'Skillnad för tre personer 9 630 kr',
              membershipValueCents: 117000,
              separateTotalCents: 587000,
              coursePricesCents: {
                'course-1': 150000,
                'course-2': 200000,
                'course-3': 120000,
              },
            ),
          ),
        );
        for (final line in [
          'Tre personer får var sitt presentkort till hela utbildningspaketet.',
          'Hela utbildningspaketet',
          '3 kurser med 12 lektioner och 5 övningar',
          '9 månaders medlemskap i Aveli',
          'Course 1 · 1 500 kr',
          'Course 2 · 2 000 kr',
          'Course 3 · 1 200 kr',
          'Medlemskap · 9 × 130 kr = 1 170 kr',
          'Skillnad för tre personer 9 630 kr',
          'Att betala 7 980 kr',
          'Köp tre presentkort för två',
        ]) {
          expect(find.text(line), findsOneWidget);
        }
      },
    );

    testWidgets('The buy_package action shows the row below both buttons', (
      tester,
    ) async {
      await pumpOffer(tester, config: _purchasesEnabledConfig);

      expect(trays(), findsOneWidget);
      final upperButton = tester.getRect(find.byKey(upperCta));
      final upperTray = tester.getRect(trays().first);
      expect(upperTray.top, greaterThan(upperButton.bottom));
      expect(upperTray.left, closeTo(upperButton.left, 0.01));
      expect(
        upperTray.width,
        lessThanOrEqualTo(_packageCtaButtonMaxWidthForTest),
      );
      expect(
        find.descendant(
          of: trays().first,
          matching: find.byType(Image, skipOffstage: false),
        ),
        findsNWidgets(4),
      );
      expect(
        find.text(PaymentMethodMarks.klarnaCaption, skipOffstage: false),
        findsOneWidget,
      );

      const lowerCard = ValueKey<String>('special-offer-cta-buy_package');
      await tester.scrollUntilVisible(
        find.byKey(lowerCard),
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      expect(
        find.descendant(
          of: find.byKey(lowerCard, skipOffstage: false),
          matching: trays(),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(lowerCard, skipOffstage: false),
          matching: find.text(
            PaymentMethodMarks.klarnaCaption,
            skipOffstage: false,
          ),
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('The continue_package navigation action shows no badges', (
      tester,
    ) async {
      await pumpOffer(
        tester,
        config: _purchasesEnabledConfig,
        checkoutAvailable: false,
        cta: const DiscoveryCtaData(
          type: 'continue_package',
          textId: 'special_offer.continue',
          enabled: true,
          action: {
            'type': 'continue_package',
            'destination_path': '/owned-course',
            'label': 'Du äger redan alla kurser',
            'description': 'Du har redan alla kurser i paketet.',
          },
          reasonCode: null,
        ),
      );
      expect(find.byKey(upperCta), findsOneWidget);
      expect(trays(), findsNothing);
      expect(
        find.text(PaymentMethodMarks.klarnaCaption, skipOffstage: false),
        findsNothing,
      );
    });

    testWidgets('An unavailable action shows no badges', (tester) async {
      await pumpOffer(
        tester,
        config: _purchasesEnabledConfig,
        checkoutAvailable: false,
        cta: const DiscoveryCtaData(
          type: 'unavailable',
          textId: 'discovery.special_offer.cta.unavailable',
          enabled: false,
          action: null,
          reasonCode: 'not_ready',
        ),
      );
      const lowerCard = ValueKey<String>('special-offer-cta-unavailable');
      await tester.scrollUntilVisible(
        find.byKey(lowerCard),
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      expect(find.byKey(lowerCard, skipOffstage: false), findsOneWidget);
      expect(trays(), findsNothing);
    });

    testWidgets('iOS configurations retain the button and hide badges', (
      tester,
    ) async {
      for (final config in [
        _iosStoreKitValidationConfig,
        _iosStoreKitPremiumUiValidationConfig,
      ]) {
        await pumpOffer(tester, config: config);
        expect(find.byKey(upperCta), findsOneWidget);
        expect(trays(), findsNothing);
        expect(
          find.text(PaymentMethodMarks.klarnaCaption, skipOffstage: false),
          findsNothing,
        );
      }
    });

    testWidgets('Disabled purchases retain the button and hide badges', (
      tester,
    ) async {
      await pumpOffer(tester, config: purchasesOffConfig);
      expect(find.byKey(upperCta), findsOneWidget);
      expect(trays(), findsNothing);
    });
  });

  testWidgets(
    'value calculation precedes upper purchase button and preserves personal total',
    (tester) async {
      const summary = SpecialOfferValueSummaryData(
        packagePriceText: 'Paketpris: 3 990 kr.',
        calculationText:
            'Separat kursköp: 4 978 kr. Medlemskap månadsvis: '
            '12 × 130 kr = 1 560 kr. Totalt separat: 6 538 kr.',
        savingText: 'Du sparar 2 548 kr med paketet.',
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            specialOfferPackageViewProvider('offer-1').overrideWith(
              (ref) async => specialOfferPackageView(
                checkoutAvailable: true,
                valueSummary: summary,
                priceQuote: specialOfferPriceQuote(),
              ),
            ),
          ],
          child: const MaterialApp(
            home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final artwork = tester.widget<AspectRatio>(
        find.byKey(const ValueKey('special-offer-hero-artwork')),
      );
      expect(artwork.aspectRatio, closeTo(1600 / 912, 0.00001));
      expect(
        find.byKey(const ValueKey('special-offer-legacy-facts-crop')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('special-offer-live-image-facts')),
        findsOneWidget,
      );
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey('special-offer-upper-cta')),
        250,
        scrollable: find.byType(Scrollable).first,
      );
      expect(
        find.text(summary.packagePriceText, skipOffstage: false),
        findsNWidgets(2),
      );
      expect(
        find.text(summary.savingText!, skipOffstage: false),
        findsNWidgets(2),
      );
      expect(find.text('3 000 kr', skipOffstage: false), findsWidgets);
      expect(
        tester
            .getTopLeft(
              find.byKey(const ValueKey('special-offer-value-saving')),
            )
            .dy,
        lessThan(
          tester
              .getTopLeft(find.byKey(const ValueKey('special-offer-upper-cta')))
              .dy,
        ),
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('fully owned package opens existing courses without checkout', (
    tester,
  ) async {
    final acquisition = _FakeAcquisitionRepository();
    final router = GoRouter(
      initialLocation: '/offers/offer-1',
      routes: [
        GoRoute(
          path: '/offers/:id',
          builder: (context, state) =>
              const SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
        GoRoute(
          path: '/owned-course',
          builder: (context, state) => const Text('Din kurs'),
        ),
      ],
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          acquisitionRepositoryProvider.overrideWithValue(acquisition),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              priceQuote: specialOfferPriceQuote(allCoursesOwned: true),
              cta: const DiscoveryCtaData(
                type: 'continue_package',
                textId: 'special_offer.continue',
                enabled: true,
                action: {
                  'type': 'continue_package',
                  'destination_path': '/owned-course',
                  'label': 'Du äger redan alla kurser',
                  'description': 'Du har redan alla kurser i paketet.',
                },
                reasonCode: null,
              ),
            ),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-upper-cta')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('special-offer-upper-cta')),
    );
    await tester.pumpAndSettle();
    expect(find.text('Att betala'), findsNothing);
    await tester.tap(
      find.byKey(const ValueKey<String>('special-offer-upper-cta')),
    );
    await tester.pumpAndSettle();
    expect(router.routeInformationProvider.value.uri.path, '/owned-course');
    expect(acquisition.createCalls, 0);
  });

  testWidgets('prior course purchases show deduction and the payable price', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              checkoutAvailable: true,
              priceQuote: specialOfferPriceQuote(),
            ),
          ),
        ],
        child: const MaterialApp(
          home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-package-summary-price')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    expect(
      tester
          .widget<Text>(
            find.byKey(
              const ValueKey<String>('special-offer-package-summary-price'),
            ),
          )
          .data,
      '3 000 kr',
    );
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-package-cta-price')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Avdrag för tidigare kursköp'), findsOneWidget);
    expect(find.text('−990 kr'), findsOneWidget);
    expect(find.text('Att betala'), findsOneWidget);
    expect(
      tester
          .widget<Text>(
            find.byKey(
              const ValueKey<String>('special-offer-package-cta-price'),
            ),
          )
          .data,
      '3 000 kr',
    );
    expect(tester.takeException(), isNull);
  });

  for (final buyerClass in ['FREE_NYFIKEN', 'CURRENT_PAID']) {
    testWidgets('fixed model R10 renders membership consequence for $buyerClass', (
      tester,
    ) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            specialOfferPackageViewProvider('offer-1').overrideWith(
              (ref) async => specialOfferPackageView(
                checkoutAvailable: true,
                cta: DiscoveryCtaData(
                  type: 'buy_package',
                  textId: 'special_offer.buy_package',
                  enabled: true,
                  action: {
                    'type': 'special_offer_checkout',
                    'label': 'Köp erbjudandet nu',
                    'buyer_class': buyerClass,
                    'description': buyerClass == 'FREE_NYFIKEN'
                        ? '30 dagars medlemskap ingår i paketpriset. Perioden börjar först vid godkänd leverans efter bekräftad betalning.'
                        : 'Ingen extra medlemsperiod ingår. Paketpriset är detsamma; ditt befintliga medlemskap och din fakturering ändras inte.',
                  },
                  reasonCode: null,
                ),
                structureVisibility:
                    SpecialOfferPackageStructureVisibility.memberNamed,
              ),
            ),
          ],
          child: const MaterialApp(
            home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey<String>('special-offer-package-cta-price')),
        360,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('490.00 kr', skipOffstage: false), findsWidgets);
      expect(
        find.textContaining(
          buyerClass == 'FREE_NYFIKEN'
              ? '30 dagars medlemskap ingår'
              : 'Ingen extra medlemsperiod',
          skipOffstage: false,
        ),
        findsWidgets,
        reason:
            'R10: same package total must expose the actual membership consequence',
      );
    });
  }
  testWidgets('package route parses the special offer id', (tester) async {
    final router = GoRouter(
      initialLocation: RoutePath.specialOfferWithId('offer-1'),
      routes: [
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) =>
              Text('offer-id:${state.pathParameters['id']}'),
        ),
      ],
    );

    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.pumpAndSettle();

    expect(find.text('offer-id:offer-1'), findsOneWidget);
  });

  testWidgets('package page receives preserved authority route context', (
    tester,
  ) async {
    const authorityContext = SpecialOfferAuthorityContext(
      eligibilityId: 'eligibility-1',
      sourceAuthority: 'intro_transition_milestone',
      courseGroupId: 'family-1',
      premiumOfferFamilyBindingId: 'binding-1',
      specialOfferId: 'offer-1',
    );
    final router = GoRouter(
      initialLocation: '/',
      routes: [
        GoRoute(
          path: '/',
          builder: (context, state) => TextButton(
            onPressed: () => context.goNamed(
              AppRoute.specialOffer,
              pathParameters: {'id': authorityContext.specialOfferId},
              extra: const SpecialOfferRouteArgs(
                authorityContext: authorityContext,
              ),
            ),
            child: const Text('open offer'),
          ),
        ),
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) {
            final extra = state.extra;
            final routeArgs = extra is SpecialOfferRouteArgs ? extra : null;
            return SpecialOfferPackagePage(
              specialOfferId: state.pathParameters['id']!,
              authorityContext: routeArgs?.authorityContext,
            );
          },
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          specialOfferPackageViewProvider(
            'offer-1',
          ).overrideWith((ref) async => specialOfferPackageView()),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.tap(find.text('open offer'));
    await tester.pumpAndSettle();

    final page = tester.widget<SpecialOfferPackagePage>(
      find.byType(SpecialOfferPackagePage),
    );
    expect(page.specialOfferId, 'offer-1');
    expect(page.authorityContext, authorityContext);
  });

  testWidgets('package page renders backend-owned package projection', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          specialOfferPackageViewProvider(
            'offer-1',
          ).overrideWith((ref) async => specialOfferPackageView()),
        ],
        child: const MaterialApp(
          home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('special-offer-package-page')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('special-offer-package-hero')),
      findsOneWidget,
    );
    final heroFinder = find.byKey(
      const ValueKey<String>('special-offer-package-hero'),
    );
    final heroImageFinder = find.byKey(
      const ValueKey<String>('special-offer-package-hero-image'),
    );
    expect(heroImageFinder, findsOneWidget);
    expect(tester.widget<Image>(heroImageFinder).fit, BoxFit.contain);
    expect(
      find.descendant(of: heroFinder, matching: find.byType(Text)),
      findsNothing,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-reference-strip'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-reference-image-0'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-reference-image-1'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-reference-image-2'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(find.text('Änglautbildning'), findsWidgets);
    expect(
      find.text(
        'En samlad paketresa med backendstyrd beskrivning.',
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-package-summary-price'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(find.text('490.00 kr', skipOffstage: false), findsWidgets);
    expect(find.text('3 kurser', skipOffstage: false), findsOneWidget);
    expect(find.text('12 lektioner', skipOffstage: false), findsOneWidget);
    expect(find.text('5 övningar', skipOffstage: false), findsOneWidget);
    expect(find.textContaining('ca ', skipOffstage: false), findsNothing);
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-included-courses')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    expect(find.text('Ingår i paketet', skipOffstage: false), findsOneWidget);
    expect(find.text('Course 1', skipOffstage: false), findsWidgets);
    expect(
      find.text('Course 1 public description.', skipOffstage: false),
      findsOneWidget,
    );
    expect(find.text('5 lektioner', skipOffstage: false), findsOneWidget);
    expect(find.text('2 övningar', skipOffstage: false), findsWidgets);
    expect(find.text('4 lektioner', skipOffstage: false), findsOneWidget);
    expect(find.text('3 lektioner', skipOffstage: false), findsOneWidget);
    expect(find.text('Lektion 1', skipOffstage: false), findsWidgets);
    expect(find.text('Lektion 2', skipOffstage: false), findsOneWidget);
    expect(find.text('Övning 1', skipOffstage: false), findsOneWidget);
    expect(find.text('Övning 2', skipOffstage: false), findsOneWidget);
    expect(find.text('Introduktion', skipOffstage: false), findsNothing);
    expect(find.text('Beskyddscirkel', skipOffstage: false), findsNothing);
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-course-card-0'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-lesson-overview'),
        skipOffstage: false,
      ),
      findsNothing,
    );
    expect(find.text('Lesson 1.1', skipOffstage: false), findsNothing);

    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-cta-start_journey')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-cta-start_journey'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(
      find.text('Börja din Aveli-resa', skipOffstage: false),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('special-offer-package-cta-price'),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    expect(find.text('490.00 kr', skipOffstage: false), findsWidgets);
  });

  group('sidavslutet speglar landningen', () {
    const logoKey = ValueKey<String>('special-offer-terminal-logo');
    const footerKey = ValueKey<String>('special-offer-legal-footer');
    const spacerKey = ValueKey<String>('special-offer-bottom-safe-area-spacer');
    const lowerCtaKey = ValueKey<String>('special-offer-cta-start_journey');

    Future<void> pumpToPageEnd(
      WidgetTester tester, {
      ConsentService? consentService,
    }) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            specialOfferPackageViewProvider(
              'offer-1',
            ).overrideWith((ref) async => specialOfferPackageView()),
            if (consentService != null)
              consentServiceProvider.overrideWith((ref) => consentService),
          ],
          child: const MaterialApp(
            home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(spacerKey),
        400,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
    }

    testWidgets('The logo and legal links follow the purchase button', (
      tester,
    ) async {
      await pumpToPageEnd(tester);

      expect(
        find.descendant(
          of: find.byKey(logoKey),
          matching: find.byType(AppLogo),
        ),
        findsOneWidget,
      );
      for (final label in const [
        'Terms of Service',
        'Privacy Policy',
        'Data Deletion',
      ]) {
        expect(
          find.descendant(
            of: find.byKey(footerKey),
            matching: find.text(label),
          ),
          findsOneWidget,
        );
      }

      final ctaBottom = tester.getBottomLeft(find.byKey(lowerCtaKey)).dy;
      final logoRect = tester.getRect(find.byKey(logoKey));
      final footerRect = tester.getRect(find.byKey(footerKey));
      final spacerRect = tester.getRect(find.byKey(spacerKey));
      expect(logoRect.top, greaterThanOrEqualTo(ctaBottom));
      expect(footerRect.top, greaterThanOrEqualTo(logoRect.bottom));
      expect(spacerRect.top, greaterThanOrEqualTo(footerRect.bottom));
      expect(tester.takeException(), isNull);
    });

    testWidgets('Cookie settings use the same pixel ID rule as the landing page', (
      tester,
    ) async {
      await pumpToPageEnd(tester);
      expect(find.text('Cookieinställningar'), findsNothing);

      await tester.pumpWidget(const SizedBox.shrink());
      await pumpToPageEnd(
        tester,
        consentService: ConsentService(
          bridge: _SilentPixelBridge(),
          pixelId: 'px-test',
        ),
      );
      expect(
        find.descendant(
          of: find.byKey(footerKey),
          matching: find.text('Cookieinställningar'),
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('The logo fits the column on a narrow screen', (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      await pumpToPageEnd(tester);

      final logo = tester.widget<AppLogo>(find.byType(AppLogo));
      expect(logo.size * 2.4, lessThanOrEqualTo(390 - 64));
      expect(tester.takeException(), isNull);
    });
  });

  testWidgets('member package structure renders backend named labels', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              structureVisibility:
                  SpecialOfferPackageStructureVisibility.memberNamed,
            ),
          ),
        ],
        child: const MaterialApp(
          home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-included-courses')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    expect(find.text('Introduktion', skipOffstage: false), findsOneWidget);
    expect(find.text('Skyddscirkeln', skipOffstage: false), findsOneWidget);
    expect(find.text('Ritual 1', skipOffstage: false), findsOneWidget);
    expect(find.text('Beskyddscirkel', skipOffstage: false), findsOneWidget);
    expect(find.text('Reflektionsövning', skipOffstage: false), findsOneWidget);
    expect(find.text('Lektion 1', skipOffstage: false), findsNothing);
    expect(find.text('Övning 1', skipOffstage: false), findsNothing);
    final courseStructureFinder = find.byKey(
      const ValueKey<String>('special-offer-course-structure-0'),
      skipOffstage: false,
    );
    expect(courseStructureFinder, findsOneWidget);
    final lessonBlockFinder = find.byKey(
      const ValueKey<String>('special-offer-lesson-structure-0-0'),
      skipOffstage: false,
    );
    final lessonBadgeFinder = find.byKey(
      const ValueKey<String>('special-offer-lesson-position-badge-0-0'),
      skipOffstage: false,
    );
    final exerciseBlockFinder = find.byKey(
      const ValueKey<String>('special-offer-exercise-structure-0-0-0'),
      skipOffstage: false,
    );
    final lastExerciseBlockFinder = find.byKey(
      const ValueKey<String>('special-offer-exercise-structure-0-0-1'),
      skipOffstage: false,
    );
    final nextLessonBlockFinder = find.byKey(
      const ValueKey<String>('special-offer-lesson-structure-0-1'),
      skipOffstage: false,
    );
    expect(lessonBlockFinder, findsOneWidget);
    expect(lessonBadgeFinder, findsOneWidget);
    expect(exerciseBlockFinder, findsOneWidget);
    expect(lastExerciseBlockFinder, findsOneWidget);
    expect(nextLessonBlockFinder, findsOneWidget);
    expect(
      find.descendant(
        of: lessonBadgeFinder,
        matching: find.text('1', skipOffstage: false),
        skipOffstage: false,
      ),
      findsOneWidget,
    );
    final lessonBadge = tester.widget<CircleAvatar>(lessonBadgeFinder);
    expect(lessonBadge.radius, 14);
    expect(tester.widget<DecoratedBox>(lessonBlockFinder), isA<DecoratedBox>());
    expect(
      tester.widget<DecoratedBox>(exerciseBlockFinder),
      isA<DecoratedBox>(),
    );
    expect(
      find.descendant(
        of: courseStructureFinder,
        matching: find.byType(Icon, skipOffstage: false),
        skipOffstage: false,
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: exerciseBlockFinder,
        matching: find.byType(CircleAvatar, skipOffstage: false),
        skipOffstage: false,
      ),
      findsNothing,
    );
    final theme = Theme.of(tester.element(courseStructureFinder));
    final lessonText = tester.widget<Text>(
      find.text('Introduktion', skipOffstage: false),
    );
    final exerciseText = tester.widget<Text>(
      find.text('Beskyddscirkel', skipOffstage: false),
    );
    expect(lessonText.style, theme.textTheme.bodyMedium);
    expect(exerciseText.style, theme.textTheme.bodySmall);
    expect(_isBold(lessonText.style?.fontWeight), isFalse);
    expect(_isBold(exerciseText.style?.fontWeight), isFalse);

    final courseCardWidth = tester
        .getSize(
          find.byKey(
            const ValueKey<String>('special-offer-course-card-0'),
            skipOffstage: false,
          ),
        )
        .width;
    final lessonBlockSize = tester.getSize(lessonBlockFinder);
    final exerciseBlockSize = tester.getSize(exerciseBlockFinder);
    expect(lessonBlockSize.width, lessThan(courseCardWidth * 0.5));
    expect(exerciseBlockSize.height, lessThan(lessonBlockSize.height));
    final courseDescriptionFinder = find.text(
      'Course 1 public description.',
      skipOffstage: false,
    );
    final lessonCountChipFinder = find
        .ancestor(
          of: find.text('5 lektioner', skipOffstage: false),
          matching: find.byWidgetPredicate((widget) {
            if (widget is! DecoratedBox) return false;
            final decoration = widget.decoration;
            if (decoration is! BoxDecoration) return false;
            final borderRadius = decoration.borderRadius;
            return borderRadius is BorderRadius &&
                borderRadius.topLeft.x == 999;
          }),
        )
        .first;
    final structureLeft = tester.getTopLeft(courseStructureFinder).dx;
    final lessonBadgeLeft = tester.getTopLeft(lessonBadgeFinder).dx;
    expect(lessonBadgeLeft, moreOrLessEquals(structureLeft));
    expect(
      lessonBadgeLeft,
      moreOrLessEquals(tester.getTopLeft(courseDescriptionFinder).dx),
    );
    expect(
      lessonBadgeLeft,
      moreOrLessEquals(tester.getTopLeft(lessonCountChipFinder).dx),
    );
    expect(
      tester.getTopLeft(exerciseBlockFinder).dx,
      greaterThan(tester.getTopLeft(lessonBadgeFinder).dx),
    );
    expect(
      tester.getTopLeft(exerciseBlockFinder).dx,
      greaterThan(tester.getTopLeft(lessonBlockFinder).dx),
    );
    expect(
      tester.getTopLeft(exerciseBlockFinder).dy -
          tester.getBottomLeft(lessonBlockFinder).dy,
      lessThanOrEqualTo(8),
    );
    expect(
      tester.getTopLeft(nextLessonBlockFinder).dy -
          tester.getBottomLeft(lastExerciseBlockFinder).dy,
      lessThanOrEqualTo(8),
    );

    final lessonDecoration =
        tester.widget<DecoratedBox>(lessonBlockFinder).decoration
            as BoxDecoration;
    final exerciseDecoration =
        tester.widget<DecoratedBox>(exerciseBlockFinder).decoration
            as BoxDecoration;
    expect((lessonDecoration.borderRadius! as BorderRadius).topLeft.x, 12);
    expect((exerciseDecoration.borderRadius! as BorderRadius).topLeft.x, 9);
  });

  test('package page does not masquerade as course detail data', () {
    final source = File(
      'lib/features/offers/presentation/special_offer_package_page.dart',
    ).readAsStringSync();

    expect(source, contains('SpecialOfferPackageView'));
    expect(source, isNot(contains('CourseEntryViewData')));
    expect(source, isNot(contains('context.pushNamed(AppRoute.course')));
    expect(source, isNot(contains('createSpecialOfferCheckout')));
    expect(source, isNot(contains('lessonOverview')));
    expect(
      source,
      isNot(contains('specialOfferHostedCheckoutRedirectProvider')),
    );
    expect(
      RegExp(r'class _PackageCourseStructure\b').allMatches(source),
      hasLength(1),
    );
  });

  testWidgets('signed-out visitors can preview named lessons before buying', (
    tester,
  ) async {
    final acquisition = _FakeAcquisitionRepository();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          acquisitionRepositoryProvider.overrideWithValue(acquisition),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              structureVisibility:
                  SpecialOfferPackageStructureVisibility.publicNamed,
            ),
          ),
        ],
        child: const MaterialApp(
          home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey('special-offer-lesson-structure-0-0')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await Scrollable.ensureVisible(
      tester.element(
        find.byKey(const ValueKey('special-offer-lesson-structure-0-0')),
      ),
      alignment: 0.5,
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey('special-offer-lesson-structure-0-0')),
    );
    await tester.pumpAndSettle();

    final preview = find.byKey(
      const ValueKey('special-offer-lesson-preview-0-0'),
    );
    expect(preview, findsOneWidget);
    expect(
      find.descendant(of: preview, matching: find.text('Introduktion')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: preview, matching: find.text('Kurs: Course 1')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: preview, matching: find.text('Om lektionen')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: preview,
        matching: find.text(
          'Öva på att planera en kort workshop. '
          'Välj en fråga att diskutera i par och en övning för hela gruppen. '
          'Avsätt fem minuter för att sammanfatta vad deltagarna kom fram till.',
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: preview, matching: find.text('• Beskyddscirkel')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: preview,
        matching: find.text(
          'Det här är en förhandsvisning. Själva lektionen öppnas i kursen.',
        ),
      ),
      findsOneWidget,
    );
    await tester.tap(find.text('Stäng'));
    await tester.pumpAndSettle();
    final secondLesson = find.byKey(
      const ValueKey('special-offer-lesson-structure-0-1'),
    );
    await Scrollable.ensureVisible(
      tester.element(secondLesson),
      alignment: 0.5,
    );
    await tester.pumpAndSettle();
    await tester.tap(secondLesson);
    await tester.pumpAndSettle();
    final secondPreview = find.byKey(
      const ValueKey('special-offer-lesson-preview-0-1'),
    );
    expect(
      find.descendant(
        of: secondPreview,
        matching: find.text(
          'I den här lektionen utforskar du skyddscirkeln som en symbolisk '
          'ram för din praktik. Du får bekanta dig med visualisering '
          'och reflektera över hur tydliga gränser kan stödja ditt fokus.',
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: secondPreview,
        matching: find.text('Course 1 public description.'),
      ),
      findsNothing,
    );
    await tester.tap(find.text('Stäng'));
    await tester.pumpAndSettle();
    final undescribedLesson = find.byKey(
      const ValueKey('special-offer-lesson-structure-1-0'),
    );
    await tester.scrollUntilVisible(
      undescribedLesson,
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    await Scrollable.ensureVisible(
      tester.element(undescribedLesson),
      alignment: 0.5,
    );
    await tester.pumpAndSettle();
    await tester.tap(undescribedLesson);
    await tester.pumpAndSettle();
    final undescribedPreview = find.byKey(
      const ValueKey('special-offer-lesson-preview-1-0'),
    );
    expect(undescribedPreview, findsOneWidget);
    expect(
      find.descendant(
        of: undescribedPreview,
        matching: find.text('Om lektionen'),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: undescribedPreview,
        matching: find.textContaining('I den här lektionen'),
      ),
      findsNothing,
    );
    expect(acquisition.createCalls, 0);
  });

  test('member package structure stays lightweight', () {
    final source = File(
      'lib/features/offers/presentation/special_offer_package_page.dart',
    ).readAsStringSync();
    final start = source.indexOf('class _PackageLessonStructureBlock');
    final end = source.indexOf('class _IncludedCourseImage');
    final structureSource = source.substring(start, end);

    expect(structureSource, isNot(contains('Icon(')));
    expect(structureSource, isNot(contains('Icons.menu_book_rounded')));
    expect(structureSource, isNot(contains('Icons.edit_note_rounded')));
    expect(structureSource, isNot(contains('FontWeight')));
    expect(structureSource, isNot(contains('labelLarge')));
    expect(structureSource, isNot(contains('titleMedium')));
    expect(structureSource, contains('DecoratedBox'));
    expect(structureSource, contains('special-offer-lesson-structure-'));
    expect(structureSource, contains('special-offer-exercise-structure-'));
  });

  test('package hero does not add a second image overlay layer', () {
    final source = File(
      'lib/features/offers/presentation/special_offer_package_page.dart',
    ).readAsStringSync();
    final start = source.indexOf('class _PackageHero');
    final end = source.indexOf('class _ReferenceImageStrip');
    final heroSource = source.substring(start, end);

    expect(heroSource, contains('fit: BoxFit.contain'));
    expect(heroSource, isNot(contains('fit: BoxFit.cover')));
    expect(heroSource, isNot(contains('Alignment.bottomCenter')));
    expect(heroSource, isNot(contains('offer.productTitle')));
    expect(heroSource, isNot(contains('offer.productTagline')));
  });

  testWidgets('package CTA remains disabled when backend CTA is unavailable', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              cta: const DiscoveryCtaData(
                type: 'unavailable',
                textId: 'discovery.special_offer.cta.unavailable',
                enabled: false,
                action: null,
                reasonCode: 'not_ready',
              ),
            ),
          ),
        ],
        child: const MaterialApp(
          home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
        ),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-cta-unavailable')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    final button = tester.widget<FilledButton>(
      find.descendant(
        of: find.byKey(const ValueKey<String>('special-offer-cta-unavailable')),
        matching: find.byType(FilledButton),
      ),
    );
    expect(button.onPressed, isNull);
  });

  testWidgets('anonymous package CTA creates acquisition intent before signup', (
    tester,
  ) async {
    final acquisitionRepository = _FakeAcquisitionRepository();
    final router = GoRouter(
      initialLocation:
          '/offers/offer-1?offer_link=opaque-share-token&referrer_user_id=forged',
      routes: [
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) => SpecialOfferPackagePage(
            specialOfferId: state.pathParameters['id']!,
          ),
        ),
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, state) =>
              Text('signup:${state.uri.queryParameters['redirect']}'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          acquisitionRepositoryProvider.overrideWithValue(
            acquisitionRepository,
          ),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(
              priceQuote: specialOfferPriceQuote(quoteId: 'anonymous-quote'),
            ),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-cta-start_journey')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    await tester.tap(
      find.text('Starta din resa – inklusive 30 dagars medlemskap'),
    );
    await tester.pumpAndSettle();

    expect(acquisitionRepository.createCalls, 1);
    expect(acquisitionRepository.offerIds, ['offer-1']);
    expect(acquisitionRepository.offerLinkTokens, ['opaque-share-token']);
    expect(acquisitionRepository.campaignIds.single, isNull);
    expect(acquisitionRepository.referrerUserIds.single, isNull);
    expect(acquisitionRepository.originatingPaths.single, '/offers/offer-1');
    expect(acquisitionRepository.destinationPaths.single, '/offers/offer-1');
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.signup);
    final redirect = readAuthRedirect(uri);
    expect(redirect, contains(RoutePath.checkoutSpecialOfferAcquisition));
    expect(redirect, contains('special_offer_id=offer-1'));
    expect(redirect, contains('acquisition_intent_id='));
    expect(redirect, contains('acquisition_intent_token='));
    expect(redirect, contains('expected_quote_id=anonymous-quote'));
  });

  testWidgets(
    'contextual package CTA preserves authority into checkout route',
    (tester) async {
      const authorityContext = SpecialOfferAuthorityContext(
        eligibilityId: 'eligibility-1',
        sourceAuthority: 'intro_transition_milestone',
        courseGroupId: 'family-1',
        premiumOfferFamilyBindingId: 'binding-1',
        specialOfferId: 'offer-1',
      );
      final acquisitionRepository = _FakeAcquisitionRepository();
      final router = GoRouter(
        initialLocation: '/offers/offer-1',
        routes: [
          GoRoute(
            path: RoutePath.specialOffer,
            name: AppRoute.specialOffer,
            builder: (context, state) => SpecialOfferPackagePage(
              specialOfferId: state.pathParameters['id']!,
              authorityContext: authorityContext,
            ),
          ),
          GoRoute(
            path: RoutePath.signup,
            name: AppRoute.signup,
            builder: (context, state) =>
                Text('signup:${state.uri.queryParameters['redirect']}'),
          ),
        ],
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            acquisitionRepositoryProvider.overrideWithValue(
              acquisitionRepository,
            ),
            specialOfferPackageViewProvider(
              'offer-1',
            ).overrideWith((ref) async => specialOfferPackageView()),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );

      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey<String>('special-offer-cta-start_journey')),
        360,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();

      await tester.tap(
        find.text('Starta din resa – inklusive 30 dagars medlemskap'),
      );
      await tester.pumpAndSettle();

      expect(acquisitionRepository.createCalls, 1);
      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.signup);
      final redirect = readAuthRedirect(uri);
      expect(redirect, contains(RoutePath.checkoutSpecialOfferAcquisition));
      expect(redirect, contains('eligibility_id=eligibility-1'));
      expect(redirect, contains('source_authority=intro_transition_milestone'));
      expect(redirect, contains('course_group_id=family-1'));
      expect(redirect, contains('premium_offer_family_binding_id=binding-1'));
      expect(redirect, contains('special_offer_id=offer-1'));
    },
  );

  testWidgets('package CTA creates acquisition intent for buy-package CTA', (
    tester,
  ) async {
    final acquisitionRepository = _FakeAcquisitionRepository();
    final router = GoRouter(
      initialLocation:
          '/offers/offer-1?offer_link=opaque-share-token&campaign_id=forged',
      routes: [
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) => SpecialOfferPackagePage(
            specialOfferId: state.pathParameters['id']!,
          ),
        ),
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, state) =>
              Text('signup:${state.uri.queryParameters['redirect']}'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          acquisitionRepositoryProvider.overrideWithValue(
            acquisitionRepository,
          ),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(checkoutAvailable: true),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-upper-cta')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    await tester.tap(
      find.byKey(const ValueKey<String>('special-offer-upper-cta')),
    );
    await tester.pumpAndSettle();

    expect(acquisitionRepository.createCalls, 1);
    expect(acquisitionRepository.offerIds, ['offer-1']);
    expect(acquisitionRepository.offerLinkTokens, ['opaque-share-token']);
    expect(acquisitionRepository.campaignIds.single, isNull);
    expect(acquisitionRepository.referrerUserIds.single, isNull);
    expect(acquisitionRepository.originatingPaths.single, '/offers/offer-1');
    expect(acquisitionRepository.destinationPaths.single, '/offers/offer-1');
    final uri = router.routeInformationProvider.value.uri;
    expect(uri.path, RoutePath.signup);
    expect(
      uri.queryParameters['redirect'],
      contains(RoutePath.checkoutSpecialOfferAcquisition),
    );
  });

  testWidgets('iOS StoreKit validation blocks package acquisition intents', (
    tester,
  ) async {
    final acquisitionRepository = _FakeAcquisitionRepository();
    final router = GoRouter(
      initialLocation: '/offers/offer-1?offer_link=opaque-share-token',
      routes: [
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) => SpecialOfferPackagePage(
            specialOfferId: state.pathParameters['id']!,
          ),
        ),
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, state) =>
              Text('signup:${state.uri.queryParameters['redirect']}'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_iosStoreKitValidationConfig),
          acquisitionRepositoryProvider.overrideWithValue(
            acquisitionRepository,
          ),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(checkoutAvailable: true),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-cta-buy_package')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Köp erbjudandet nu'));
    await tester.pumpAndSettle();

    expect(acquisitionRepository.createCalls, 0);
    expect(router.routeInformationProvider.value.uri.path, '/offers/offer-1');
  });

  test(
    'iOS StoreKit premium UI validation blocks package detail acquisition routes',
    () {
      final policy = LearnerReleaseUiPolicy.fromConfig(
        _iosStoreKitPremiumUiValidationConfig,
      );

      expect(policy.hideSpecialOfferAcquisitionSurfaces, isTrue);
      expect(policy.blocksRestrictedPath('/offers/offer-1'), isTrue);
      expect(policy.blocksRestrictedPath('/offers/offer-1/details'), isTrue);
    },
  );

  testWidgets('package CTA surfaces acquisition intent errors', (tester) async {
    final acquisitionRepository = _FakeAcquisitionRepository(
      handler:
          ({
            offerId,
            campaignId,
            packageId,
            referrerUserId,
            offerLinkToken,
            originatingPath,
            destinationPath,
          }) async {
            throw ValidationFailure(message: 'Checkout är inte tillgänglig.');
          },
    );
    final router = GoRouter(
      initialLocation: RoutePath.specialOfferWithId('offer-1'),
      routes: [
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) => SpecialOfferPackagePage(
            specialOfferId: state.pathParameters['id']!,
          ),
        ),
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, state) => const Text('signup'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
          acquisitionRepositoryProvider.overrideWithValue(
            acquisitionRepository,
          ),
          specialOfferPackageViewProvider('offer-1').overrideWith(
            (ref) async => specialOfferPackageView(checkoutAvailable: true),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('special-offer-cta-buy_package')),
      360,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Köp erbjudandet nu'));
    await tester.pumpAndSettle();

    expect(acquisitionRepository.createCalls, 1);
    expect(find.text('Checkout är inte tillgänglig.'), findsOneWidget);
  });

  for (final leaveOffer in [false, true]) {
    testWidgets(
      leaveOffer
          ? 'a delayed purchase keeps a different page open'
          : 'a delayed purchase survives scrolling its button off the page',
      (tester) async {
        await tester.binding.setSurfaceSize(const Size(390, 700));
        addTearDown(() => tester.binding.setSurfaceSize(null));
        final completer = Completer<AcquisitionIntentLaunch>();
        final acquisitionRepository = _FakeAcquisitionRepository(
          handler:
              ({
                offerId,
                campaignId,
                packageId,
                referrerUserId,
                offerLinkToken,
                originatingPath,
                destinationPath,
              }) => completer.future,
        );
        final router = GoRouter(
          initialLocation: RoutePath.specialOfferWithId('offer-1'),
          routes: [
            GoRoute(
              path: RoutePath.specialOffer,
              name: AppRoute.specialOffer,
              builder: (context, state) => SpecialOfferPackagePage(
                specialOfferId: state.pathParameters['id']!,
              ),
            ),
            GoRoute(
              path: '/elsewhere',
              builder: (context, state) => const Text('Another page'),
            ),
            GoRoute(
              path: RoutePath.signup,
              name: AppRoute.signup,
              builder: (context, state) => const Text('signup'),
            ),
          ],
        );

        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
              acquisitionRepositoryProvider.overrideWithValue(
                acquisitionRepository,
              ),
              specialOfferPackageViewProvider('offer-1').overrideWith(
                (ref) async => specialOfferPackageView(checkoutAvailable: true),
              ),
            ],
            child: MaterialApp.router(routerConfig: router),
          ),
        );

        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.byKey(const ValueKey<String>('special-offer-cta-buy_package')),
          360,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();

        await tester.tap(find.text('Köp erbjudandet nu'));
        await tester.pump();
        await tester.tap(find.text('Köp erbjudandet nu'), warnIfMissed: false);
        await tester.pump();

        expect(acquisitionRepository.createCalls, 1);

        final lowerCta = find.byKey(
          const ValueKey('special-offer-cta-buy_package'),
        );
        final scroll = tester.state<ScrollableState>(
          find.byType(Scrollable).first,
        );
        scroll.position.jumpTo(0);
        await tester.pumpAndSettle();
        expect(lowerCta, findsNothing);
        if (leaveOffer) {
          unawaited(router.push<void>('/elsewhere'));
          await tester.pumpAndSettle();
        }

        completer.complete(
          const AcquisitionIntentLaunch(
            id: '11111111-1111-1111-1111-111111111111',
            token: 'opaque-token',
            status: 'created',
            destinationPath: '/offers/offer-1',
          ),
        );
        await tester.pumpAndSettle();
        if (leaveOffer) {
          expect(find.text('Another page'), findsOneWidget);
          router.pop();
          await tester.pumpAndSettle();
          await tester.scrollUntilVisible(lowerCta, 360);
          final button = find.descendant(
            of: lowerCta,
            matching: find.byType(FilledButton),
          );
          expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
        } else {
          final uri = router.routeInformationProvider.value.uri;
          expect(uri.path, RoutePath.signup);
          final redirect = Uri.parse(readAuthRedirect(uri)!);
          expect(redirect.path, RoutePath.checkoutSpecialOfferAcquisition);
          expect(
            redirect.queryParameters['acquisition_intent_token'],
            'opaque-token',
          );
        }
      },
    );
  }

  group('erbjudandevideo', () {
    const videoUrl =
        'https://storage.test/storage/v1/object/public/public-media/media/v-1/playback/hls/index.m3u8';

    Future<void> pumpPackage(
      WidgetTester tester,
      SpecialOfferPackageView view,
    ) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_purchasesEnabledConfig),
            specialOfferPackageViewProvider(
              'offer-1',
            ).overrideWith((ref) async => view),
          ],
          child: const MaterialApp(
            home: SpecialOfferPackagePage(specialOfferId: 'offer-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();
    }

    testWidgets('without a video the hero is exactly the image', (
      tester,
    ) async {
      await pumpPackage(tester, specialOfferPackageView());
      final artwork = find.byKey(
        const ValueKey<String>('special-offer-hero-artwork'),
      );
      expect(
        find.byKey(const ValueKey<String>('special-offer-package-hero-image')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('special-offer-video-play-button')),
        findsNothing,
      );
      expect(
        find.descendant(
          of: artwork,
          matching: find.byType(SpecialOfferVideoHero),
        ),
        findsNothing,
      );
      expect(tester.widget<AspectRatio>(artwork).child, isA<Stack>());
    });

    testWidgets('with a video the image is the poster under a play button', (
      tester,
    ) async {
      final plain = specialOfferPackageView();
      final item = plain.item;
      final withVideo = SpecialOfferPackageView(
        item: DiscoverySpecialOfferItem(
          id: item.id,
          productTitle: item.productTitle,
          productTagline: item.productTagline,
          packageDescription: item.packageDescription,
          formattedPrice: item.formattedPrice,
          priceQuote: item.priceQuote,
          priceComparisonText: item.priceComparisonText,
          valueSummary: item.valueSummary,
          educationFacts: item.educationFacts,
          teacher: item.teacher,
          image: item.image,
          video: const DiscoverySpecialOfferVideo(
            mediaId: 'v-1',
            state: 'ready',
            resolvedUrl: videoUrl,
          ),
          includedCourseCount: item.includedCourseCount,
          includedCourses: item.includedCourses,
          readiness: item.readiness,
          checkoutReady: item.checkoutReady,
          checkoutAvailable: item.checkoutAvailable,
          cta: item.cta,
          access: item.access,
          itemPlacement: item.itemPlacement,
        ),
        metadata: plain.metadata,
        structureVisibility: plain.structureVisibility,
        courses: plain.courses,
        includedLessonCount: plain.includedLessonCount,
        includedExerciseCount: plain.includedExerciseCount,
        totalDurationSeconds: plain.totalDurationSeconds,
      );
      await pumpPackage(tester, withVideo);

      final hero = tester.widget<SpecialOfferVideoHero>(
        find.byType(SpecialOfferVideoHero),
      );
      expect(hero.video.resolvedUrl, videoUrl);
      expect(
        find.byKey(const ValueKey<String>('special-offer-package-hero-image')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('special-offer-video-play-button')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('special-offer-video-player')),
        findsNothing,
      );
    });
  });
}

bool _isBold(FontWeight? weight) {
  if (weight == null) return false;
  return weight.value >= FontWeight.w700.value;
}
