import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/onboarding/data/welcome_page_projection.dart';
import 'package:aveli/features/onboarding/welcome_page.dart';
import 'package:aveli/features/onboarding/welcome_overlay_request.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';

void main() {
  late HttpOverrides? previousHttpOverrides;
  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });
  tearDownAll(() => HttpOverrides.global = previousHttpOverrides);

  testWidgets('Home is mounted and usable outside the welcome overlay', (
    tester,
  ) async {
    var homeClicks = 0;
    await _pump(tester, onHomeTap: () => homeClicks++);
    expect(find.text('Home content'), findsOneWidget);
    expect(find.byKey(const ValueKey('welcome-overlay')), findsOneWidget);
    expect(
      find.descendant(
        of: find.byType(HomeWelcomeHost),
        matching: find.byType(ModalBarrier),
      ),
      findsNothing,
    );
    await tester.tap(find.text('Home action'));
    expect(homeClicks, 1);
    await tester.tap(find.byKey(const ValueKey('welcome-close')));
    await tester.pump();
    expect(find.byKey(const ValueKey('welcome-overlay')), findsNothing);
    expect(find.text('Home content'), findsOneWidget);
  });

  testWidgets('loading and failure both leave the close control usable', (
    tester,
  ) async {
    final pending = Completer<WelcomePageProjection>();
    await _pump(tester, projectionBuilder: () => pending.future);
    expect(
      find.byKey(const ValueKey('welcome-page-loading-state')),
      findsOneWidget,
    );
    pending.completeError(StateError('private backend detail'));
    await tester.pump();
    await tester.pump();
    expect(
      find.byKey(const ValueKey('welcome-page-error-state')),
      findsOneWidget,
    );
    expect(find.textContaining('private backend detail'), findsNothing);
    await tester.tap(find.byKey(const ValueKey('welcome-close')));
    await tester.pump();
    expect(find.byKey(const ValueKey('welcome-overlay')), findsNothing);
  });

  testWidgets(
    'intro card opens its backend destination without completing onboarding',
    (tester) async {
      final auth = TestAuthController(profile: testProfile());
      await _pump(
        tester,
        auth: auth,
        projection: _projection(introCourses: [_introCourse(1)]),
      );
      await tester.tap(find.text('Intro 1'));
      await tester.pumpAndSettle();
      expect(find.text('Opened /course/intro-1'), findsOneWidget);
      expect(auth.completeWelcomeCalls, 0);
      expect(auth.createProfileCalls, 0);
    },
  );

  testWidgets('offer opens its backend destination and Back returns to Home', (
    tester,
  ) async {
    final router = await _pump(
      tester,
      projection: _projection(specialOffer: _specialOffer()),
    );
    await tester.ensureVisible(find.text('Se erbjudandet'));
    await tester.tap(find.text('Se erbjudandet'));
    await tester.pumpAndSettle();
    expect(find.text('Opened /offers/offer-1'), findsOneWidget);
    router.pop();
    await tester.pumpAndSettle();
    expect(find.text('Home content'), findsOneWidget);
    expect(find.byKey(const ValueKey('welcome-overlay')), findsNothing);
  });

  testWidgets('a welcome request never leaks to another account', (
    tester,
  ) async {
    await _pump(tester, requestedUser: 'another-user');
    expect(find.byKey(const ValueKey('welcome-overlay')), findsNothing);
  });

  testWidgets('backend-disabled offer cannot navigate', (tester) async {
    final offer = _specialOffer();
    final disabled = WelcomeSpecialOfferCard(
      specialOfferId: offer.specialOfferId,
      title: offer.title,
      description: offer.description,
      formattedPrice: offer.formattedPrice,
      image: offer.image,
      cta: const WelcomePageAction(
        type: 'open_special_offer',
        label: 'Ej tillgängligt',
        enabled: false,
        destinationPath: '/offers/offer-1',
        payload: {},
        textId: null,
      ),
    );
    await _pump(tester, projection: _projection(specialOffer: disabled));
    final button = tester.widget<OutlinedButton>(
      find.widgetWithText(OutlinedButton, 'Ej tillgängligt'),
    );
    expect(button.onPressed, isNull);
  });

  testWidgets('large text keeps cards and close usable', (tester) async {
    tester.platformDispatcher.textScaleFactorTestValue = 2;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await _pump(
      tester,
      projection: _projection(
        introCourses: [_introCourse(1)],
        specialOffer: _specialOffer(),
      ),
    );
    await tester.drag(
      find.byType(SingleChildScrollView),
      const Offset(0, -500),
    );
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('welcome-close')).hitTestable(),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  for (final width in [320.0, 390.0, 440.0]) {
    testWidgets(
      'close and continue stay visible while content scrolls at width $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 700);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await _pump(
          tester,
          projection: _projection(
            introCourses: List.generate(4, (index) => _introCourse(index + 1)),
            specialOffer: _specialOffer(),
          ),
        );
        final close = find.byKey(const ValueKey('welcome-close'));
        final continueButton = find.widgetWithText(
          GradientButton,
          'Utforska Aveli',
        );
        final top = tester.getTopLeft(continueButton);
        await tester.drag(
          find.byType(SingleChildScrollView),
          const Offset(0, -500),
        );
        await tester.pumpAndSettle();
        expect(tester.getTopLeft(continueButton), top);
        expect(close.hitTestable(), findsOneWidget);
        expect(continueButton.hitTestable(), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }
}

Future<GoRouter> _pump(
  WidgetTester tester, {
  WelcomePageProjection? projection,
  Future<WelcomePageProjection> Function()? projectionBuilder,
  TestAuthController? auth,
  VoidCallback? onHomeTap,
  String requestedUser = 'user-1',
}) async {
  final router = GoRouter(
    initialLocation: '/home',
    routes: [
      GoRoute(
        path: '/home',
        builder: (context, state) => HomeWelcomeHost(
          child: Scaffold(
            body: Stack(
              children: [
                const Center(child: Text('Home content')),
                Align(
                  alignment: Alignment.bottomCenter,
                  child: TextButton(
                    onPressed: onHomeTap ?? () {},
                    child: const Text('Home action'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
      GoRoute(
        path: '/course/:slug',
        builder: (context, state) =>
            Scaffold(body: Text('Opened ${state.uri.path}')),
      ),
      GoRoute(
        path: '/offers/:id',
        builder: (context, state) =>
            Scaffold(body: Text('Opened ${state.uri.path}')),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellTestOverrides(),
        authControllerProvider.overrideWith(
          (ref) => auth ?? TestAuthController(profile: testProfile()),
        ),
        welcomeOverlayRequestProvider(
          requestedUser,
        ).overrideWith((ref) => true),
        welcomePageProjectionProvider.overrideWith(
          (ref) =>
              projectionBuilder?.call() ??
              Future.value(projection ?? _projection()),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  return router;
}

WelcomePageProjection _projection({
  List<WelcomeIntroCourseCard> introCourses = const <WelcomeIntroCourseCard>[],
  WelcomeSpecialOfferCard? specialOffer,
  List<WelcomePageTextCard> membershipValueCards = const <WelcomePageTextCard>[
    WelcomePageTextCard(
      title: 'Medlemskapets rytm',
      body:
          'Som medlem får du 12 introduktionskurser om året, med nya '
          'kurser som publiceras regelbundet.',
    ),
    WelcomePageTextCard(
      title: 'Utforska i din takt',
      body:
          '12 introduktionskurser om året.\n\n'
          'Nya lektioner och övningar varje vecka.',
    ),
  ],
}) {
  return WelcomePageProjection(
    schemaVersion: welcomePageV2ProjectionVersion,
    text: WelcomePageText(
      header: 'Nu är du redo att börja din resa i Aveli.',
      supporting:
          'Välj en introduktionskurs när du vill, eller fortsätt direkt in i appen.',
      membershipValueCards: membershipValueCards,
      continueCta: 'Utforska Aveli',
    ),
    introCourses: WelcomeIntroCoursesProjection(
      state: introCourses.isEmpty ? 'empty' : 'available',
      items: introCourses,
    ),
    specialOffer: specialOffer,
    metadata: const WelcomePageMetadata(
      projectionVersion: welcomePageV2ProjectionVersion,
    ),
  );
}

WelcomeIntroCourseCard _introCourse(int index) {
  return WelcomeIntroCourseCard(
    courseId: 'course-$index',
    slug: 'intro-$index',
    title: 'Intro $index',
    description: 'Kort introduktion $index från backend-projektionen.',
    coverMediaId: 'media-$index',
    cover: CourseCoverData(
      mediaId: 'media-$index',
      state: 'ready',
      resolvedUrl: 'https://assets.test/intro-$index.png',
    ),
    badgeLabel: 'Introduktion',
    cta: WelcomePageAction(
      type: 'open_intro_course',
      label: 'Visa introduktionskurs',
      enabled: true,
      destinationPath: '/course/intro-$index',
      payload: <String, Object?>{'course_id': 'course-$index'},
      textId: null,
    ),
  );
}

WelcomeSpecialOfferCard _specialOffer() {
  return WelcomeSpecialOfferCard(
    specialOfferId: 'offer-1',
    title: 'Komplett utbildning',
    description: 'En komplett utbildning för dig som vill gå djupare.',
    formattedPrice: '4 490 kr',
    image: null,
    cta: const WelcomePageAction(
      type: 'open_special_offer',
      label: 'Se erbjudandet',
      enabled: true,
      destinationPath: '/offers/offer-1',
      payload: <String, Object?>{'special_offer_id': 'offer-1'},
      textId: 'special_offer.cta.view_package',
    ),
  );
}
