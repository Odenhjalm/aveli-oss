import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/application/pending_signup_gift.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';
import 'package:aveli/features/gift_cards/presentation/advent_gift_notice.dart';
import 'package:aveli/features/gift_cards/presentation/gift_delivery_panel.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

import '../../helpers/app_shell_test_overrides.dart';
import '../../helpers/discovery_feed_test_utils.dart';

const _request = 'c4616abf-2ff6-505c-b45d-8ef231fab7fd';
const _product = (kind: GiftProductKind.course, productId: 'meditation');
const _buyer = (userId: 'buyer-a', generation: 1, hasToken: true);
const _other = (userId: 'buyer-b', generation: 2, hasToken: true);
final _identity = StateProvider<GiftIdentity>((ref) => _buyer);
final _quote = GiftQuote(
  available: true,
  title: 'Meditation – en stilla stund',
  amountCents: 390000,
  currency: 'sek',
  includedMembershipMonths: 12,
  termsHash: 'a' * 64,
  trioTermsHash: 'b' * 64,
  trioAmountCents: 780000,
);
const _flags = AveliBetaFlags(
  buildChannel: '',
  iosBeta: false,
  purchasesEnabled: true,
  premiumContentEnabled: true,
  teacherToolsEnabled: false,
  adminToolsEnabled: false,
);
const _web = AppConfig(
  apiBaseUrl: 'https://api.test',
  frontendBaseUrl: 'https://app.test',
  subscriptionsEnabled: true,
  betaFlags: _flags,
);
const _ios = AppConfig(
  apiBaseUrl: 'https://api.test',
  subscriptionsEnabled: true,
  iosRuntime: true,
  betaFlags: _flags,
);

class _Api extends GiftCardApi {
  _Api()
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: const PublicContentTokenStorage(),
        ),
      );
  final attempts = <String>[];
  final friendMails = <(int, String)>[];
  String? lastTermsHash;
  @override
  Future<String> sendCard(String orderId, int number, String address) async {
    friendMails.add((number, address));
    return 'queued';
  }

  int reads = 0;
  int redemptions = 0;
  bool failFirst = false;
  Completer<GiftOrder>? pendingRead;
  @override
  Future<GiftQuote> availability(GiftProduct product) async => _quote;
  @override
  Future<GiftCheckoutLaunch> checkout({
    required GiftProduct product,
    required String termsHash,
    required String requestId,
  }) async {
    attempts.add(requestId);
    lastTermsHash = termsHash;
    if (failFirst && attempts.length == 1) {
      throw NetworkFailure(message: 'Kunde inte nå servern.');
    }
    return const GiftCheckoutLaunch(
      orderId: _request,
      checkoutUrl: 'https://checkout.stripe.com/c/pay/cs_test',
    );
  }

  @override
  Future<GiftOrder> order(String orderId) async {
    reads++;
    if (pendingRead != null) return pendingRead!.future;
    return GiftOrder(
      status: GiftOrderStatus.issued,
      title: 'Meditation',
      amountCents: 390000,
      currency: 'sek',
      code: 'DEMO-GIFT-CODE',
      expiresAt: DateTime.utc(2027, 12, 4, 13, 35),
    );
  }

  @override
  Future<GiftRedemption> redeem(String code) async {
    redemptions++;
    return const GiftRedemption(title: 'Meditation', courseSlug: 'meditation');
  }
}

Future<ProviderContainer> _pumpPage(
  WidgetTester tester,
  Widget page,
  _Api api, {
  AppConfig config = _web,
  Future<void> Function(String)? redirect,
}) async {
  tester.view.physicalSize = const Size(900, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final router = GoRouter(
    initialLocation: '/test',
    routes: [
      GoRoute(path: '/test', builder: (_, _) => page),
      GoRoute(
        path: RoutePath.giftCards,
        builder: (_, _) => const Text('Presentkort'),
      ),
      GoRoute(path: RoutePath.login, builder: (_, _) => const Text('Logga in')),
      GoRoute(
        path: RoutePath.signup,
        builder: (_, _) => const Text('Skapa konto'),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(config),
        giftCardApiProvider.overrideWithValue(api),
        giftIdentityProvider.overrideWith((ref) => ref.watch(_identity)),
        giftHostedCheckoutRedirectProvider.overrideWithValue(
          redirect ?? (_) async {},
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 100));
  return ProviderScope.containerOf(tester.element(find.byType(MaterialApp)));
}

void main() {
  setUpAll(() async {
    if (const String.fromEnvironment('GIFT_SCREENSHOT_DIR').isEmpty) return;
    for (final (name, paths) in [
      (
        'MaterialIcons',
        [
          '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
        ],
      ),
    ]) {
      final loader = FontLoader(name);
      for (final path in paths) {
        loader.addFont(
          File(path).readAsBytes().then((bytes) => ByteData.view(bytes.buffer)),
        );
      }
      await loader.load();
    }
  });

  testWidgets('buyer can write down one card and email another', (
    tester,
  ) async {
    final api = _Api();
    await _pumpPage(
      tester,
      const Scaffold(
        body: SingleChildScrollView(
          child: Column(
            children: [
              GiftDeliveryPanel(
                card: GiftDeliveryCard(
                  1,
                  GiftOrderStatus.issued,
                  'FIRST-CODE',
                  null,
                ),
                orderId: _request,
                title: 'Testkurs',
              ),
              GiftDeliveryPanel(
                card: GiftDeliveryCard(
                  2,
                  GiftOrderStatus.issued,
                  'SECOND-CODE',
                  null,
                ),
                orderId: _request,
                title: 'Testkurs',
              ),
            ],
          ),
        ),
      ),
      api,
    );
    expect(find.text('FIRST-CODE'), findsNothing);
    await tester.tap(find.byType(Checkbox).first);
    await tester.pump();
    expect(find.text('FIRST-CODE'), findsOneWidget);
    expect(find.text('SECOND-CODE'), findsNothing);
    await tester.enterText(find.byType(TextFormField), 'demo-388c735@example.invalid');
    await tester.tap(find.text('Mejla presentkortet'));
    await tester.pump();
    expect(api.friendMails, [(2, 'demo-388c735@example.invalid')]);
    expect(
      find.textContaining('väntar på att skickas till din vän'),
      findsOneWidget,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('trio uses the discounted total and server quote at checkout', (
    tester,
  ) async {
    final api = _Api();
    await _pumpPage(
      tester,
      const GiftPurchasePage(
        product: _product,
        requestId: _request,
        trio: true,
      ),
      api,
    );
    expect(find.text('3 × 3 900 kr = 11 700 kr'), findsOneWidget);
    expect(
      find.text('Det tredje presentkortet ingår · −3 900 kr'),
      findsOneWidget,
    );
    expect(find.text('Att betala 7 800 kr'), findsOneWidget);
    final price = tester.getTopLeft(find.text('PRISET')).dy;
    expect(tester.getTopLeft(find.text('VAR OCH EN FÅR')).dy, lessThan(price));
    for (final line in [
      'Kursen Meditation – en stilla stund',
      '12 månaders medlemskap i Aveli',
      'Från inlösen. Ingen ny prenumeration startas.',
      'En egen kod',
    ]) {
      expect(tester.getTopLeft(find.text(line)).dy, lessThan(price));
    }
    expect(
      tester.getTopLeft(find.text('3 × 3 900 kr = 11 700 kr')).dy,
      greaterThan(price),
    );
    final buy = find.text('Till kassan · 7 800 kr');
    await tester.ensureVisible(buy);
    await tester.tap(buy);
    await tester.pump();
    expect(api.lastTermsHash, 'b' * 64);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final (width, columns) in [(390.0, 1), (1180.0, 3)]) {
    testWidgets(
      'December packages are cream gift cards with the offer image at ${width.toInt()}px',
      (tester) async {
        tester.view.physicalSize = Size(width, 2400);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        const ids = ['paket-a', 'paket-b', 'paket-c'];
        final router = GoRouter(
          initialLocation: '/test',
          routes: [
            GoRoute(
              path: '/test',
              builder: (_, _) => const DecemberGiftPackagesPage(),
            ),
            GoRoute(
              path: RoutePath.giftCardPurchase,
              builder: (_, state) => Text(
                'Köpsida ${state.uri.queryParameters['product_id']} '
                '× ${state.uri.queryParameters['quantity']}',
              ),
            ),
          ],
        );
        addTearDown(router.dispose);
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              ...appShellRenderInputOverrides(),
              appConfigProvider.overrideWithValue(_web),
              giftClockProvider.overrideWithValue(
                () => DateTime.utc(2026, 12, 4),
              ),
              decemberGiftPackagesProvider.overrideWith(
                (ref) async => [
                  for (final id in ids)
                    (
                      id: id,
                      title: 'Utbildning $id',
                      months: 12,
                      trioCents: 780000,
                    ),
                ],
              ),
              specialOfferPackageViewProvider.overrideWith(
                (ref, id) async => specialOfferPackageView(id: id),
              ),
            ],
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 100));
        expect(tester.takeException(), isNull);

        expect(find.text('TRE FÖR TVÅ'), findsNWidgets(3));
        expect(find.text('7 800 kr för tre'), findsNWidgets(3));
        expect(
          find.text('12 månaders medlemskap per person'),
          findsNWidgets(3),
        );
        final tops = <double>{};
        for (final id in ids) {
          final card = find.byKey(ValueKey<String>('gift-package-card:$id'));
          expect(card, findsOneWidget);
          expect(
            find.descendant(
              of: card,
              matching: find.byKey(ValueKey<String>('gift-package-image:$id')),
            ),
            findsOneWidget,
          );
          final artwork = tester.getSize(
            find.byKey(ValueKey<String>('gift-package-artwork:$id')),
          );
          expect(artwork.width / artwork.height, closeTo(1600 / 912, 0.01));
          tops.add(tester.getTopLeft(card).dy);
        }
        expect(tops.length, columns == 3 ? 1 : 3);

        await tester.tap(
          find.descendant(
            of: find.byKey(const ValueKey<String>('gift-package-card:paket-b')),
            matching: find.text('Visa erbjudandet'),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text('Köpsida paket-b × 3'), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }

  testWidgets('December package cards fit a narrow phone at large text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellRenderInputOverrides(),
          appConfigProvider.overrideWithValue(_web),
          giftClockProvider.overrideWithValue(() => DateTime.utc(2026, 12, 4)),
          decemberGiftPackagesProvider.overrideWith(
            (ref) async => [
              (
                id: 'paket-a',
                title: 'Diplomerad Meditationscoach i tre steg',
                months: 12,
                trioCents: 780000,
              ),
            ],
          ),
          specialOfferPackageViewProvider.overrideWith(
            (ref, id) async => specialOfferPackageView(id: id),
          ),
        ],
        child: MaterialApp(
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
            ).copyWith(textScaler: const TextScaler.linear(2)),
            child: child!,
          ),
          home: const DecemberGiftPackagesPage(),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.takeException(), isNull);

    final card = tester.getRect(
      find.byKey(const ValueKey<String>('gift-package-card:paket-a')),
    );
    final badge = tester.getRect(find.text('TRE FÖR TVÅ'));
    expect(badge.right, lessThan(card.right - 78));
    expect(find.text('Visa erbjudandet'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'advent dialog fits a phone and opens the course selection once',
    (tester) async {
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      FlutterSecureStorage.setMockInitialValues({});
      var browsed = 0;
      Widget openApp() {
        final nav = GlobalKey<NavigatorState>();
        return ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_web),
            giftClockProvider.overrideWithValue(
              () => DateTime.utc(2026, 11, 29),
            ),
            adventNoticeAvailableProvider.overrideWith((ref) async => true),
          ],
          child: MaterialApp(
            navigatorKey: nav,
            home: const Scaffold(body: Text('Utbildning')),
            builder: (context, child) => Stack(
              children: [
                child!,
                AdventGiftNotice(onBrowse: () => browsed++),
              ],
            ),
          ),
        );
      }

      await tester.pumpWidget(openApp());
      await tester.pumpAndSettle();
      expect(find.text('God jul från Aveli!'), findsOneWidget);
      await tester.tap(find.text('Se alla specialerbjudanden'));
      await tester.pumpAndSettle();
      expect(browsed, 1);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
      await tester.pumpWidget(openApp());
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('compact purchase button preview', (tester) async {
    tester.view.physicalSize = const Size(390, 220);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final boundary = GlobalKey();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(_web),
          giftCardApiProvider.overrideWithValue(_Api()),
          giftClockProvider.overrideWithValue(() => DateTime.utc(2026, 12, 4)),
        ],
        child: RepaintBoundary(
          key: boundary,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: ThemeData(useMaterial3: true, fontFamily: 'NotoSans'),
            home: Scaffold(
              backgroundColor: const Color(0xFFF6F2ED),
              body: Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      GradientButton(
                        onPressed: () {},
                        gradient: kBrandBluePurpleGradient,
                        child: const Text('Köp nu'),
                      ),
                      const GiftPurchaseButton(
                        kind: GiftProductKind.course,
                        productId: 'meditation',
                        purchaseActionAvailable: true,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Köp som presentkort'), findsOneWidget);
    expect(tester.takeException(), isNull);
    const output = String.fromEnvironment('GIFT_SCREENSHOT_DIR');
    if (output.isNotEmpty) {
      await tester.runAsync(() async {
        final render =
            boundary.currentContext!.findRenderObject()
                as RenderRepaintBoundary;
        final image = await render.toImage(pixelRatio: 2);
        final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
        await Directory(output).create(recursive: true);
        await File(
          '$output/presentkort-knappar.png',
        ).writeAsBytes(bytes!.buffer.asUint8List());
        image.dispose();
      });
    }
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'signup gift prefill is memory-only and requires explicit redemption',
    (tester) async {
      final api = _Api();
      final container = await _pumpPage(tester, const GiftRedeemPage(), api);
      container
          .read(pendingSignupGiftProvider.notifier)
          .store(
            code: 'SIGNUP-GIFT',
            registeredUserId: _buyer.userId,
            sessionGeneration: _buyer.generation,
          );
      await tester.pump();
      await tester.pump();
      expect(
        tester
            .widget<TextFormField>(find.byType(TextFormField))
            .controller!
            .text,
        'SIGNUP-GIFT',
      );
      expect(container.read(pendingSignupGiftProvider), isNull);
      expect(api.redemptions, 0);
      container.read(_identity.notifier).state = _other;
      await tester.pump();
      expect(
        tester
            .widget<TextFormField>(find.byType(TextFormField))
            .controller!
            .text,
        isEmpty,
      );
      expect(api.redemptions, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'signup gift for another identity is discarded without displaying it',
    (tester) async {
      final api = _Api();
      final container = await _pumpPage(tester, const GiftRedeemPage(), api);
      container
          .read(pendingSignupGiftProvider.notifier)
          .store(
            code: 'OTHER-SECRET',
            registeredUserId: _other.userId,
            sessionGeneration: _other.generation,
          );
      await tester.pump();
      await tester.pump();
      expect(
        tester
            .widget<TextFormField>(find.byType(TextFormField))
            .controller!
            .text,
        isEmpty,
      );
      expect(container.read(pendingSignupGiftProvider), isNull);
      expect(api.redemptions, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'purchase requires a click and retries the same request after transport failure',
    (tester) async {
      final api = _Api()..failFirst = true;
      final redirects = <String>[];
      await _pumpPage(
        tester,
        const GiftPurchasePage(product: _product, requestId: _request),
        api,
        redirect: (url) async => redirects.add(url),
      );
      expect(api.attempts, isEmpty);
      await tester.tap(find.text('Till kassan · 3 900 kr'));
      await tester.pump();
      expect(api.attempts, [_request]);
      await tester.tap(find.text('Fortsätt samma köp'));
      await tester.pump();
      expect(api.attempts, [_request, _request]);
      expect(redirects, ['https://checkout.stripe.com/c/pay/cs_test']);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('direct iOS purchase page cannot start gift checkout', (
    tester,
  ) async {
    final api = _Api();
    await _pumpPage(
      tester,
      const GiftPurchasePage(product: _product, requestId: _request),
      api,
      config: _ios,
    );
    expect(find.byType(GiftRibbonButton), findsNothing);
    expect(api.attempts, isEmpty);
    expect(
      find.text('Presentkort kan inte köpas i den här appversionen.'),
      findsOneWidget,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('account switch clears code and ignores previous late receipt', (
    tester,
  ) async {
    final api = _Api();
    final container = await _pumpPage(
      tester,
      const GiftOrderPage(orderId: _request),
      api,
    );
    expect(find.text('DEMO-GIFT-CODE'), findsOneWidget);
    api.pendingRead = Completer<GiftOrder>();
    container.read(_identity.notifier).state = _other;
    await tester.pump();
    expect(find.text('DEMO-GIFT-CODE'), findsNothing);
    container.read(_identity.notifier).state = (
      userId: null,
      generation: 3,
      hasToken: false,
    );
    await tester.pump();
    api.pendingRead!.complete(
      const GiftOrder(
        status: GiftOrderStatus.issued,
        title: 'Another buyer',
        amountCents: 10000,
        currency: 'sek',
        code: 'LATE-SECRET',
      ),
    );
    await tester.pump();
    expect(find.text('LATE-SECRET'), findsNothing);
    expect(
      find.text('Logga in på kontot som köpte presentkortet för att se koden.'),
      findsOneWidget,
    );
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'navigational failure reopens cached checkout without creating another order',
    (tester) async {
      final api = _Api();
      var redirects = 0;
      await _pumpPage(
        tester,
        const GiftPurchasePage(product: _product, requestId: _request),
        api,
        redirect: (_) async {
          redirects++;
          throw StateError('navigation unavailable');
        },
      );
      await tester.tap(find.text('Till kassan · 3 900 kr'));
      await tester.pump();
      await tester.tap(find.text('Öppna samma kassa'));
      await tester.pump();
      expect(api.attempts, [_request]);
      expect(redirects, 2);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('December offer card fits a narrow phone at large text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    for (final trio in [true, false]) {
      await tester.pumpWidget(
        MaterialApp(
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(320, 900),
              textScaler: TextScaler.linear(2),
            ),
            child: Scaffold(
              body: SingleChildScrollView(
                padding: const EdgeInsets.all(20),
                child: GiftCardPresentation.offer(
                  quote: _quote,
                  kind: GiftProductKind.specialOffer,
                  trio: trio,
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
      expect(find.text('Hela utbildningspaketet'), findsOneWidget);
      expect(find.text('TRE FÖR TVÅ'), trio ? findsOneWidget : findsNothing);
      expect(
        find.text('Ta med två vänner i jul'),
        trio ? findsOneWidget : findsNothing,
      );
      expect(find.text('Meditation – en stilla stund'), findsOneWidget);
      expect(
        find.text(trio ? 'VAR OCH EN FÅR' : 'MOTTAGAREN FÅR'),
        findsOneWidget,
      );
    }
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final width in [390.0, 960.0]) {
    testWidgets('gift button and card fit ${width.toInt()}px and large text', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 1120);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final boundary = GlobalKey();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            appConfigProvider.overrideWithValue(_web),
            giftCardApiProvider.overrideWithValue(_Api()),
            giftClockProvider.overrideWithValue(
              () => DateTime.utc(2026, 12, 4),
            ),
          ],
          child: RepaintBoundary(
            key: boundary,
            child: MaterialApp(
              debugShowCheckedModeBanner: false,
              theme: ThemeData(
                useMaterial3: true,
                fontFamily: 'NotoSans',
                colorScheme: ColorScheme.fromSeed(
                  seedColor: const Color(0xFF752A68),
                ),
              ),
              home: Scaffold(
                backgroundColor: const Color(0xFFF6F2ED),
                body: SingleChildScrollView(
                  child: Center(
                    child: SizedBox(
                      width: 520,
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            const SizedBox(height: 24),
                            const Text(
                              'Ge bort en stund\nför sig själv',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                fontFamily: 'PlayfairDisplay',
                                fontSize: 34,
                                height: 1.2,
                                color: Color(0xFF4B2530),
                              ),
                            ),
                            const SizedBox(height: 28),
                            GiftCardPresentation(
                              title: 'Meditation – en stilla stund',
                              subtitle: 'En gåva att växa med',
                              price: '3 900 kr',
                              code: 'DEMO-PRESENTKORT',
                              expiresAt: DateTime.utc(2027, 12, 4, 13, 35),
                            ),
                            const SizedBox(height: 32),
                            FilledButton(
                              onPressed: () {},
                              child: const Text('Köp nu'),
                            ),
                            const GiftPurchaseButton(
                              kind: GiftProductKind.course,
                              productId: 'meditation',
                              purchaseActionAvailable: true,
                              maxWidth: 520,
                            ),
                            const SizedBox(height: 16),
                            const Text(
                              'En kod att själv ge bort. Giltigt i 12 månader från köpet.',
                              textAlign: TextAlign.center,
                              style: TextStyle(
                                color: Color(0xFF6B5D60),
                                height: 1.6,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Köp som presentkort'), findsOneWidget);
      expect(tester.takeException(), isNull);
      const output = String.fromEnvironment('GIFT_SCREENSHOT_DIR');
      if (output.isNotEmpty) {
        await tester.runAsync(() async {
          final render =
              boundary.currentContext!.findRenderObject()
                  as RenderRepaintBoundary;
          final image = await render.toImage(pixelRatio: 2);
          final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
          await Directory(output).create(recursive: true);
          await File(
            '$output/presentkort-${width.toInt()}.png',
          ).writeAsBytes(bytes!.buffer.asUint8List());
          image.dispose();
        });
      }
      final context = tester.element(find.byType(GiftCardPresentation));
      final originalMedia = MediaQuery.of(context);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: MediaQuery(
              data: originalMedia.copyWith(textScaler: TextScaler.linear(2)),
              child: SizedBox(
                width: width,
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: GiftRibbonButton(onPressed: () {}),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
