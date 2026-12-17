import 'dart:async';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/brand_logo_image.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/payment_method_marks.dart';
import 'package:aveli/widgets/app_logo.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

void main() {
  group('Payment method badges below the purchase button', () {
    const purchasesOn = AveliBetaFlags(
      buildChannel: '',
      iosBeta: false,
      purchasesEnabled: true,
      premiumContentEnabled: true,
      teacherToolsEnabled: false,
      adminToolsEnabled: false,
    );
    const purchasesEnabledConfig = AppConfig(
      apiBaseUrl: 'http://localhost:8080',
      subscriptionsEnabled: true,
      betaFlags: purchasesOn,
    );
    const buyCta = CourseEntryCtaData(
      type: 'buy',
      textId: 'course.cta.buy',
      enabled: true,
      reasonCode: null,
      reasonText: null,
      price: {
        'price_amount_cents': 99000,
        'price_currency': 'sek',
        'formatted_price': '990 kr',
        'sellable': true,
      },
      action: {'type': 'checkout'},
    );

    CourseEntryViewData premiumView({CourseEntryCtaData cta = buyCta}) {
      return _entryView(
        title: 'Premium Course',
        description: 'Backend-authored course description',
        requiredEnrollmentSource: 'purchase',
        premium: true,
        access: const CourseEntryAccessData(
          isEnrolled: false,
          isInDrip: false,
          isInAnyIntroDrip: false,
          enrollAllowed: false,
          purchaseAllowed: true,
        ),
        pricing: const CourseEntryPricingData(
          priceAmountCents: 99000,
          priceCurrency: 'sek',
          formattedPrice: '990 kr',
          sellable: true,
        ),
        cta: cta,
      );
    }

    Finder tray() =>
        find.byKey(PaymentMethodMarks.trayKey, skipOffstage: false);
    Finder caption() =>
        find.text(PaymentMethodMarks.klarnaCaption, skipOffstage: false);
    FilledButton primaryFilledButton(WidgetTester tester) =>
        tester.widget<FilledButton>(
          find.descendant(
            of: find.byType(GradientButton),
            matching: find.byType(FilledButton),
          ),
        );

    testWidgets('December shows a separate gift card for the course', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        premiumView(),
        appConfig: purchasesEnabledConfig,
        giftCampaignDate: DateTime.utc(2026, 12, 15),
        giftAvailable: true,
      );
      expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);
      expect(find.text('Köp som presentkort'), findsOneWidget);
      final gift = tester.widget<GiftPurchaseButton>(
        find.byType(GiftPurchaseButton),
      );
      expect(gift.kind, GiftProductKind.course);
      expect(gift.productId, 'intro-course');
      expect(tester.takeException(), isNull);
    });

    testWidgets('January retains course purchases and hides gift card sales', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        premiumView(),
        appConfig: purchasesEnabledConfig,
        giftCampaignDate: DateTime.utc(2026, 12, 31, 23),
        giftAvailable: true,
      );
      expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);
      expect(find.text('Köp som presentkort'), findsNothing);
    });

    testWidgets('Web checkout centers the row below the button in a 320-pixel column', (
      tester,
    ) async {
      final semantics = tester.ensureSemantics();
      await _pumpCoursePage(
        tester,
        premiumView(),
        appConfig: purchasesEnabledConfig,
      );

      expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);
      expect(tray(), findsOneWidget);
      final button = tester.getRect(find.byType(GradientButton));
      final trayRect = tester.getRect(tray());
      expect(trayRect.top, greaterThan(button.bottom));
      expect(trayRect.center.dx, closeTo(button.center.dx, 0.5));
      expect(trayRect.width, lessThanOrEqualTo(320));
      expect(
        find.descendant(
          of: tray(),
          matching: find.byType(Image, skipOffstage: false),
        ),
        findsNWidgets(4),
      );
      expect(caption(), findsOneWidget);
      expect(
        find.bySemanticsLabel(PaymentMethodMarks.semanticsLabel),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
      semantics.dispose();
    });

    testWidgets('The introductory enrollment action shows no badges', (tester) async {
      await _pumpCoursePage(
        tester,
        _entryView(
          cta: const CourseEntryCtaData(
            type: 'enroll',
            textId: 'course.cta.enroll',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            price: null,
            action: {'type': 'enroll'},
          ),
        ),
        appConfig: purchasesEnabledConfig,
      );
      expect(find.text(_catalogText('course.cta.enroll')), findsOneWidget);
      expect(tray(), findsNothing);
      expect(caption(), findsNothing);
    });

    testWidgets('A disabled purchase action renders a disabled button without badges', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        premiumView(
          cta: const CourseEntryCtaData(
            type: 'buy',
            textId: 'course.cta.buy',
            enabled: false,
            reasonCode: 'auth_required',
            reasonText: 'Logga in för att köpa kursen.',
            price: null,
            action: {'type': 'checkout'},
          ),
        ),
        appConfig: purchasesEnabledConfig,
      );
      expect(primaryFilledButton(tester).onPressed, isNull);
      expect(tray(), findsNothing);
      expect(caption(), findsNothing);
    });

    testWidgets('A free learner on iOS sees neither a button nor badges', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        premiumView(),
        appConfig: const AppConfig(
          apiBaseUrl: 'http://localhost:8080',
          subscriptionsEnabled: true,
          releasePosture: 'free_learner',
          iosRuntime: true,
          betaFlags: purchasesOn,
        ),
      );
      expect(find.text(_catalogText('course.cta.buy')), findsNothing);
      expect(tray(), findsNothing);
      expect(find.textContaining('Klarna', skipOffstage: false), findsNothing);
    });

    testWidgets('The iOS checkout action renders a disabled button without badges', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        premiumView(),
        appConfig: const AppConfig(
          apiBaseUrl: 'http://localhost:8080',
          subscriptionsEnabled: true,
          releasePosture: 'storekit_premium_ui_validation',
          iosRuntime: true,
          betaFlags: purchasesOn,
        ),
      );
      expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);
      expect(primaryFilledButton(tester).onPressed, isNull);
      expect(tray(), findsNothing);
      expect(caption(), findsNothing);
    });

    testWidgets('Disabling purchases in configuration retains the button and hides badges', (
      tester,
    ) async {
      await _pumpCoursePage(tester, premiumView());
      expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);
      expect(tray(), findsNothing);
    });

    testWidgets(
      'a paid course awaiting delivery replaces buy with its owner-bound receipt',
      (tester) async {
        const id = '138a6109-0edf-540a-817c-f4a846c25211';
        final api = _PendingCheckoutApi(id);
        final identity = StateProvider<AuthSessionScope>(
          (ref) => const AuthSessionScope.authenticated(
            userId: 'buyer',
            generation: 1,
          ),
        );
        final container = ProviderContainer(
          overrides: [
            ..._scaffoldOverrides(appConfig: purchasesEnabledConfig),
            courseAssessmentsProvider.overrideWith(
              (ref, id) => Completer<Never>().future,
            ),
            courseEntryViewProvider.overrideWith(
              (ref, slug) async => premiumView(),
            ),
            checkoutApiProvider.overrideWithValue(api),
            giftQuoteProvider.overrideWith(
              (ref, product) async => const GiftQuote(available: false),
            ),
            authSessionScopeProvider.overrideWith((ref) => ref.watch(identity)),
          ],
        );
        addTearDown(container.dispose);
        final router = GoRouter(
          initialLocation: '/course/intro-course',
          routes: [
            GoRoute(
              path: '/course/:slug',
              builder: (c, s) => CoursePage(slug: s.pathParameters['slug']!),
            ),
            GoRoute(
              path: '/checkout/return',
              builder: (c, s) => const Scaffold(body: Text('Min order')),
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
        await tester.pumpAndSettle();
        await tester.tap(find.byType(GradientButton));
        await tester.pumpAndSettle();
        expect(find.text('Kontrollera mitt köp'), findsOneWidget);
        expect(find.byType(GradientButton), findsNothing);
        expect(tray(), findsNothing);
        await tester.tap(find.text('Kontrollera mitt köp'));
        await tester.pumpAndSettle();
        expect(
          router.routerDelegate.currentConfiguration.uri.toString(),
          '/checkout/return?purchase_order_id=$id',
        );
        expect(api.calls, 1);
        router.go('/course/intro-course');
        await tester.pumpAndSettle();
        await tester.tap(find.byType(GradientButton));
        await tester.pumpAndSettle();
        expect(find.text('Kontrollera mitt köp'), findsOneWidget);
        container
            .read(identity.notifier)
            .state = const AuthSessionScope.authenticated(
          userId: 'other',
          generation: 2,
        );
        await tester.pumpAndSettle();
        expect(find.text('Kontrollera mitt köp'), findsNothing);
      },
    );
    testWidgets('The row stays visible while the purchase button shows progress', (
      tester,
    ) async {
      final view = premiumView();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._scaffoldOverrides(appConfig: purchasesEnabledConfig),
            courseEntryViewProvider.overrideWith((ref, slug) async => view),
            checkoutApiProvider.overrideWithValue(_HangingCheckoutApi()),
          ],
          child: const MaterialApp(home: CoursePage(slug: 'intro-course')),
        ),
      );
      await tester.pumpAndSettle();
      expect(tray(), findsOneWidget);

      await tester.tap(find.byType(GradientButton));
      await tester.pump();

      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.text(_catalogText('course.cta.buy')), findsNothing);
      expect(tray(), findsOneWidget);
      expect(caption(), findsOneWidget);
    });
  });

  testWidgets(
    'Course Page renders closure emblem after entry-view content without top logo',
    (tester) async {
      await _pumpCoursePage(
        tester,
        _entryView(
          title: 'Intro Course',
          description: 'Backend-authored intro description',
        ),
      );

      const closureKey = ValueKey<String>('course_entry_closure_emblem');
      final closure = find.byKey(closureKey);
      final cta = find.text(_catalogText('course.cta.continue'));
      final lesson = find.text('Lesson 1');

      expect(find.byType(AppLogo), findsNothing);
      expect(closure, findsOneWidget);
      expect(
        find.descendant(of: closure, matching: find.byType(BrandLogoImage)),
        findsOneWidget,
      );
      expect(
        find.ancestor(of: closure, matching: find.byType(ListView)),
        findsOneWidget,
      );
      expect(tester.getTopLeft(cta).dy, lessThan(tester.getTopLeft(lesson).dy));
      expect(
        tester.getTopLeft(lesson).dy,
        lessThan(tester.getTopLeft(closure).dy),
      );
    },
  );

  testWidgets('Course Page renders from entry-view CTA and course fields', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        title: 'Intro Course',
        description: 'Backend-authored intro description',
        cta: const CourseEntryCtaData(
          type: 'enroll',
          textId: 'course.cta.enroll',
          enabled: true,
          reasonCode: null,
          reasonText: null,
          price: null,
          action: {'type': 'enroll'},
        ),
      ),
    );

    expect(find.text('Intro Course'), findsWidgets);
    expect(find.text('Backend-authored intro description'), findsOneWidget);
    expect(find.text(_catalogText('course.cta.enroll')), findsOneWidget);
    expect(find.text('Lesson 1'), findsOneWidget);
    expect(find.text('current'), findsNothing);
  });

  testWidgets(
    'anonymous visitor uses public entry provider for distinct public content authority',
    (tester) async {
      var authenticatedCalls = 0;
      var publicCalls = 0;

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._scaffoldOverrides(
              appConfig: _distinctPublicContentConfig,
              authController: _FakeAuthController(),
            ),
            courseEntryViewProvider.overrideWith((ref, slug) async {
              authenticatedCalls += 1;
              return _entryView();
            }),
            publicCourseEntryViewProvider.overrideWith((ref, slug) async {
              publicCalls += 1;
              return _entryView(
                cta: const CourseEntryCtaData(
                  type: 'unavailable',
                  textId: 'course.cta.unavailable',
                  enabled: false,
                  reasonCode: 'auth_required',
                  reasonText: null,
                  price: null,
                  action: null,
                ),
              );
            }),
          ],
          child: const MaterialApp(home: CoursePage(slug: 'intro-course')),
        ),
      );
      await tester.pumpAndSettle();

      expect(authenticatedCalls, 0);
      expect(publicCalls, 1);
      expect(find.text(_catalogText('course.cta.unavailable')), findsOneWidget);
      expect(find.text(_catalogText('course.cta.continue')), findsNothing);
    },
  );

  for (final intent in CourseAuthenticationIntent.values) {
    testWidgets('guest ${intent.name} opens login from the same overview', (
      tester,
    ) async {
      final textId = intent == CourseAuthenticationIntent.enroll
          ? 'course.cta.enroll'
          : 'course.cta.buy';
      final router = GoRouter(
        initialLocation: '/course/intro-course',
        routes: [
          GoRoute(
            path: '/course/:slug',
            name: AppRoute.course,
            builder: (_, state) =>
                CoursePage(slug: state.pathParameters['slug']!),
          ),
          GoRoute(
            path: '/login',
            name: AppRoute.login,
            builder: (_, _) => const Scaffold(body: Text('Login')),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._scaffoldOverrides(
              authController: _FakeAuthController(),
              appConfig: const AppConfig(
                apiBaseUrl: 'http://localhost:8080',
                subscriptionsEnabled: true,
                betaFlags: AveliBetaFlags(
                  buildChannel: '',
                  iosBeta: false,
                  purchasesEnabled: true,
                  premiumContentEnabled: true,
                  teacherToolsEnabled: false,
                  adminToolsEnabled: false,
                ),
              ),
            ),
            publicCourseEntryViewProvider.overrideWith(
              (ref, slug) async => _entryView(
                cta: CourseEntryCtaData(
                  type: 'unavailable',
                  textId: 'course.cta.unavailable',
                  enabled: false,
                  reasonCode: 'auth_required',
                  reasonText: null,
                  price: null,
                  action: null,
                  authentication: CourseEntryAuthenticationCta(intent, textId),
                ),
              ),
            ),
            courseEntryViewProvider.overrideWith(
              (ref, slug) async =>
                  throw StateError('unexpected authenticated request'),
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      expect(router.state.uri.path, '/course/intro-course');
      await tester.tap(find.text(_catalogText(textId)));
      await tester.pumpAndSettle();
      expect(find.text('Login'), findsOneWidget);
      expect(
        router.state.uri.queryParameters['redirect'],
        '/course/intro-course',
      );
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets(
    'anonymous single-course checkout stays unavailable on StoreKit iOS',
    (tester) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._scaffoldOverrides(
              authController: _FakeAuthController(),
              appConfig: const AppConfig(
                apiBaseUrl: 'http://localhost:8080',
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
              ),
            ),
            publicCourseEntryViewProvider.overrideWith(
              (ref, slug) async => _entryView(
                cta: const CourseEntryCtaData(
                  type: 'unavailable',
                  textId: 'course.cta.unavailable',
                  enabled: false,
                  reasonCode: 'auth_required',
                  reasonText: null,
                  price: null,
                  action: null,
                  authentication: CourseEntryAuthenticationCta(
                    CourseAuthenticationIntent.purchase,
                    'course.cta.buy',
                  ),
                ),
              ),
            ),
          ],
          child: const MaterialApp(home: CoursePage(slug: 'intro-course')),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text(_catalogText('course.cta.buy')), findsNothing);
      expect(
        tester.widget<GradientButton>(find.byType(GradientButton)).onPressed,
        isNull,
      );
    },
  );

  testWidgets(
    'authenticated learner uses authenticated entry provider and opens backend CTA lesson',
    (tester) async {
      var authenticatedCalls = 0;
      var publicCalls = 0;
      final router = GoRouter(
        routes: [
          GoRoute(
            path: '/',
            builder: (context, state) => const CoursePage(slug: 'intro-course'),
          ),
          GoRoute(
            path: '/lesson/:id',
            name: AppRoute.lesson,
            builder: (context, state) => Scaffold(
              body: Text('Lesson opened: ${state.pathParameters['id']}'),
            ),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._scaffoldOverrides(
              authController: _FakeAuthController(authenticated: true),
              appConfig: _distinctPublicContentConfig,
            ),
            courseEntryViewProvider.overrideWith((ref, slug) async {
              authenticatedCalls += 1;
              return _entryView(
                cta: const CourseEntryCtaData(
                  type: 'continue',
                  textId: 'course.cta.continue',
                  enabled: true,
                  reasonCode: null,
                  reasonText: null,
                  price: null,
                  action: {
                    'type': 'lesson',
                    'lesson_id': 'backend-resume-lesson',
                  },
                ),
              );
            }),
            publicCourseEntryViewProvider.overrideWith((ref, slug) async {
              publicCalls += 1;
              return _entryView(
                cta: const CourseEntryCtaData(
                  type: 'unavailable',
                  textId: 'course.cta.unavailable',
                  enabled: false,
                  reasonCode: 'auth_required',
                  reasonText: null,
                  price: null,
                  action: null,
                ),
              );
            }),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      expect(authenticatedCalls, 1);
      expect(publicCalls, 0);
      expect(find.text(_catalogText('course.cta.continue')), findsOneWidget);
      expect(find.text(_catalogText('course.cta.unavailable')), findsNothing);

      await tester.tap(find.text(_catalogText('course.cta.continue')));
      await tester.pumpAndSettle();

      expect(find.text('Lesson opened: backend-resume-lesson'), findsOneWidget);
    },
  );

  testWidgets('Course Page CTA uses constrained local halo slot', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        cta: const CourseEntryCtaData(
          type: 'enroll',
          textId: 'course.cta.enroll',
          enabled: true,
          reasonCode: null,
          reasonText: null,
          price: null,
          action: {'type': 'enroll'},
        ),
      ),
    );

    final ctaButton = find.byType(GradientButton);
    final ctaConstraints = tester
        .widgetList<ConstrainedBox>(
          find.ancestor(of: ctaButton, matching: find.byType(ConstrainedBox)),
        )
        .map((widget) => widget.constraints);
    final ctaSizedBoxes = tester.widgetList<SizedBox>(
      find.ancestor(of: ctaButton, matching: find.byType(SizedBox)),
    );

    expect(
      ctaConstraints.any((constraints) => constraints.maxWidth == 320),
      isTrue,
    );
    expect(ctaSizedBoxes.any((box) => box.width == double.infinity), isFalse);
  });

  testWidgets('blocked intro CTA renders backend reason and disabled state', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        access: const CourseEntryAccessData(
          isEnrolled: false,
          isInDrip: false,
          isInAnyIntroDrip: true,
          enrollAllowed: false,
          purchaseAllowed: false,
        ),
        cta: const CourseEntryCtaData(
          type: 'blocked',
          textId: 'course.cta.unavailable',
          enabled: false,
          reasonCode: 'active_intro_drip',
          reasonText:
              'Finish your active intro course before starting another.',
          price: null,
          action: null,
        ),
      ),
    );

    final button = tester.widget<FilledButton>(find.byType(FilledButton));
    expect(button.onPressed, isNull);
    expect(find.text(_catalogText('course.cta.unavailable')), findsOneWidget);
    expect(
      find.text('Finish your active intro course before starting another.'),
      findsOneWidget,
    );
  });

  testWidgets('premium course shows backend formatted price and buy CTA', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        requiredEnrollmentSource: 'purchase',
        premium: true,
        access: const CourseEntryAccessData(
          isEnrolled: false,
          isInDrip: false,
          isInAnyIntroDrip: false,
          enrollAllowed: false,
          purchaseAllowed: true,
        ),
        pricing: const CourseEntryPricingData(
          priceAmountCents: 99000,
          priceCurrency: 'sek',
          formattedPrice: '990 kr',
          sellable: true,
        ),
        cta: const CourseEntryCtaData(
          type: 'buy',
          textId: 'course.cta.buy',
          enabled: true,
          reasonCode: null,
          reasonText: null,
          price: {
            'price_amount_cents': 99000,
            'price_currency': 'sek',
            'formatted_price': '990 kr',
            'sellable': true,
          },
          action: {'type': 'checkout'},
        ),
      ),
    );

    expect(find.text('990 kr'), findsOneWidget);
    expect(find.text(_catalogText('course.cta.buy')), findsOneWidget);

    final price = find.byKey(const ValueKey<String>('course-entry-price'));
    expect(price, findsOneWidget);
    final cta = find.text(_catalogText('course.cta.buy'));
    expect(
      tester.getBottomLeft(price).dy,
      lessThanOrEqualTo(tester.getTopLeft(cta).dy),
    );
    expect(
      (tester.getCenter(price).dx - tester.getCenter(cta).dx).abs(),
      lessThan(1.0),
    );
  });

  testWidgets(
    'premium enrolled learner opens lesson when premium content is disabled',
    (tester) async {
      await _pumpCoursePageRouter(
        tester,
        _entryView(
          requiredEnrollmentSource: 'purchase',
          premium: true,
          access: const CourseEntryAccessData(
            isEnrolled: true,
            isInDrip: false,
            isInAnyIntroDrip: false,
            enrollAllowed: false,
            purchaseAllowed: false,
          ),
          pricing: const CourseEntryPricingData(
            priceAmountCents: 99000,
            priceCurrency: 'sek',
            formattedPrice: '990 kr',
            sellable: true,
          ),
        ),
      );

      expect(find.text('990 kr'), findsNothing);

      await tester.tap(
        find.ancestor(
          of: find.text('Lesson 1'),
          matching: find.byType(ListTile),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Lesson opened: lesson-1'), findsOneWidget);
      expect(find.byType(SnackBar), findsNothing);
    },
  );

  testWidgets(
    'premium non-enrolled learner remains blocked when premium content is disabled',
    (tester) async {
      await _pumpCoursePageRouter(
        tester,
        _entryView(
          requiredEnrollmentSource: 'purchase',
          premium: true,
          access: const CourseEntryAccessData(
            isEnrolled: false,
            isInDrip: false,
            isInAnyIntroDrip: false,
            enrollAllowed: false,
            purchaseAllowed: false,
          ),
        ),
      );

      await tester.tap(
        find.ancestor(
          of: find.text('Lesson 1'),
          matching: find.byType(ListTile),
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.text('Premiuminnehåll är inte tillgängligt i betaversionen.'),
        findsOneWidget,
      );
      expect(find.text('Lesson opened: lesson-1'), findsNothing);
    },
  );

  testWidgets('non-premium lesson opens when premium content is disabled', (
    tester,
  ) async {
    await _pumpCoursePageRouter(tester, _entryView());

    await tester.tap(
      find.ancestor(of: find.text('Lesson 1'), matching: find.byType(ListTile)),
    );
    await tester.pumpAndSettle();

    expect(find.text('Lesson opened: lesson-1'), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets(
    'locked lesson availability blocks before premium enrollment override',
    (tester) async {
      await _pumpCoursePageRouter(
        tester,
        _entryView(
          requiredEnrollmentSource: 'purchase',
          premium: true,
          access: const CourseEntryAccessData(
            isEnrolled: true,
            isInDrip: true,
            isInAnyIntroDrip: false,
            enrollAllowed: false,
            purchaseAllowed: false,
          ),
          pricing: const CourseEntryPricingData(
            priceAmountCents: 99000,
            priceCurrency: 'sek',
            formattedPrice: '990 kr',
            sellable: true,
          ),
          lessons: [
            _lesson(
              availability: const CourseEntryLessonAvailabilityData(
                state: 'locked',
                canOpen: false,
                reasonCode: 'drip',
                reasonText: 'Tillgänglig senare',
                nextUnlockAt: null,
              ),
            ),
          ],
        ),
      );

      expect(find.text('990 kr'), findsNothing);

      await tester.tap(
        find.ancestor(
          of: find.text('Lesson 1'),
          matching: find.byType(ListTile),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Tillgänglig senare'), findsWidgets);
      expect(find.text('Lesson opened: lesson-1'), findsNothing);
      expect(
        find.text('Premiuminnehåll är inte tillgängligt i betaversionen.'),
        findsNothing,
      );
    },
  );

  testWidgets(
    'free learner iOS course page hides prices purchase CTA and commerce lock copy',
    (tester) async {
      await _pumpCoursePage(
        tester,
        _entryView(
          title: 'Premium Course',
          description: 'Backend-authored course description',
          requiredEnrollmentSource: 'purchase',
          premium: true,
          access: const CourseEntryAccessData(
            isEnrolled: false,
            isInDrip: false,
            isInAnyIntroDrip: false,
            enrollAllowed: false,
            purchaseAllowed: true,
          ),
          pricing: const CourseEntryPricingData(
            priceAmountCents: 99000,
            priceCurrency: 'sek',
            formattedPrice: '990 kr',
            sellable: true,
          ),
          cta: const CourseEntryCtaData(
            type: 'buy',
            textId: 'course.cta.buy',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            price: {
              'price_amount_cents': 99000,
              'price_currency': 'sek',
              'formatted_price': '990 kr',
              'sellable': true,
            },
            action: {'type': 'checkout'},
          ),
          lessons: [
            _lesson(
              id: 'lesson-1',
              title: 'Lesson 1',
              availability: const CourseEntryLessonAvailabilityData(
                state: 'locked',
                canOpen: false,
                reasonCode: 'purchase_required',
                reasonText: 'Köp kursen för att låsa upp lektionen.',
                nextUnlockAt: null,
              ),
            ),
          ],
        ),
        appConfig: const AppConfig(
          apiBaseUrl: 'http://localhost:8080',
          subscriptionsEnabled: true,
          releasePosture: 'free_learner',
          iosRuntime: true,
        ),
      );

      expect(find.text('Premium Course'), findsWidgets);
      expect(find.text('Backend-authored course description'), findsOneWidget);
      expect(find.text('Lesson 1'), findsOneWidget);
      expect(find.text('990 kr'), findsNothing);
      expect(find.text(_catalogText('course.cta.buy')), findsNothing);
      expect(find.textContaining('Köp'), findsNothing);
      expect(find.textContaining('Betal'), findsNothing);
      expect(find.textContaining('checkout'), findsNothing);
    },
  );

  testWidgets(
    'course page invitation query does not redeem outside invite activation',
    (tester) async {
      final authController = _FakeAuthController(hasStoredToken: true);
      await _pumpCoursePage(
        tester,
        _entryView(
          requiredEnrollmentSource: 'purchase',
          premium: true,
          pricing: const CourseEntryPricingData(
            priceAmountCents: 99000,
            priceCurrency: 'sek',
            formattedPrice: '990 kr',
            sellable: true,
          ),
          cta: const CourseEntryCtaData(
            type: 'buy',
            textId: 'course.cta.buy',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            price: {
              'price_amount_cents': 99000,
              'price_currency': 'sek',
              'formatted_price': '990 kr',
              'sellable': true,
            },
            action: {'type': 'checkout'},
          ),
        ),
        invitationCode: ' INV123 ',
        authController: authController,
      );

      expect(authController.redeemInvitationCalls, 0);
      expect(authController.redeemedCode, isNull);
    },
  );

  testWidgets('missing course text bundles disables CTA without fallback', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(textBundles: const <TextBundle>[]),
    );

    final button = tester.widget<FilledButton>(find.byType(FilledButton));
    expect(button.onPressed, isNull);
    expect(find.text(_catalogText('course.cta.continue')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('locked lessons render backend availability without local math', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        lessons: [
          _lesson(
            id: 'lesson-1',
            title: 'Lesson 1',
            availability: const CourseEntryLessonAvailabilityData(
              state: 'unlocked',
              canOpen: true,
              reasonCode: null,
              reasonText: null,
              nextUnlockAt: null,
            ),
            progression: const CourseEntryLessonProgressionData(
              state: 'completed',
              completedAt: null,
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
          _lesson(
            id: 'lesson-2',
            title: 'Lesson 2',
            availability: const CourseEntryLessonAvailabilityData(
              state: 'locked',
              canOpen: false,
              reasonCode: 'drip',
              reasonText: 'Tillgänglig senare',
              nextUnlockAt: null,
            ),
            progression: const CourseEntryLessonProgressionData(
              state: 'upcoming',
              completedAt: null,
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
          _lesson(
            id: 'lesson-3',
            title: 'Lesson 3',
            availability: const CourseEntryLessonAvailabilityData(
              state: 'locked',
              canOpen: false,
              reasonCode: 'drip',
              reasonText: null,
              nextUnlockAt: null,
            ),
            progression: const CourseEntryLessonProgressionData(
              state: 'upcoming',
              completedAt: null,
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
        ],
      ),
    );

    expect(find.text('Lesson 1'), findsOneWidget);
    expect(find.text('completed'), findsNothing);
    expect(find.text('Lesson 2'), findsOneWidget);
    expect(find.text('Tillgänglig senare'), findsOneWidget);
    expect(find.text('Lesson 3'), findsOneWidget);
    expect(find.text('Låst'), findsNothing);
    expect(find.byIcon(Icons.lock_outline_rounded), findsNWidgets(2));

    await tester.ensureVisible(find.text('Lesson 3'));
    await tester.pumpAndSettle();
    await tester.tap(
      find.ancestor(of: find.text('Lesson 3'), matching: find.byType(ListTile)),
    );
    await tester.pumpAndSettle();

    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('locked lessons render backend lesson release projection', (
    tester,
  ) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        lessons: [
          _lesson(
            id: 'lesson-2',
            title: 'Lesson 2',
            availability: CourseEntryLessonAvailabilityData(
              state: 'locked',
              canOpen: false,
              reasonCode: 'drip',
              reasonText: 'Legacy unavailable text',
              nextUnlockAt: null,
              lessonRelease: _lessonReleaseProjection(
                message: 'Backend course release',
                unlockAt: DateTime(2026, 1, 4, 3),
                displayUnlockAt: DateTime(2026, 1, 4, 6, 45),
              ),
            ),
            progression: const CourseEntryLessonProgressionData(
              state: 'upcoming',
              completedAt: null,
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
        ],
      ),
    );

    expect(find.text('Lesson 2'), findsOneWidget);
    expect(find.text('Backend course release'), findsOneWidget);
    expect(find.text('2026-01-04 06:45'), findsOneWidget);
    expect(find.text('2026-01-04 03:00'), findsNothing);
    expect(find.text('Legacy unavailable text'), findsNothing);
    expect(find.text('course_access.lesson_release.drip_locked'), findsNothing);
    expect(find.byIcon(Icons.lock_outline_rounded), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'optional additive lessons render catalog label without opening locked rows',
    (tester) async {
      await _pumpCoursePage(
        tester,
        _entryView(
          lessons: [
            _lesson(
              id: 'lesson-optional',
              title: 'Bonus lesson',
              availability: const CourseEntryLessonAvailabilityData(
                state: 'locked',
                canOpen: false,
                reasonCode: 'drip',
                reasonText: 'TillgÃ¤nglig senare',
                nextUnlockAt: null,
              ),
              progression: const CourseEntryLessonProgressionData(
                state: 'available',
                completedAt: null,
                isNextRecommended: false,
                isOptional: true,
              ),
            ),
          ],
        ),
      );

      expect(find.text('Bonus lesson'), findsOneWidget);
      expect(
        find.text(_catalogText('course_lesson.lesson.optional_enrichment')),
        findsNothing,
      );
      expect(find.text('TillgÃ¤nglig senare'), findsOneWidget);
      expect(find.text('completed'), findsNothing);
      expect(find.byIcon(Icons.lock_outline_rounded), findsOneWidget);

      await tester.tap(
        find.ancestor(
          of: find.text('Bonus lesson'),
          matching: find.byType(ListTile),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(SnackBar), findsOneWidget);
      expect(find.text('TillgÃ¤nglig senare'), findsWidgets);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Course Page renders entry-view cover URL', (tester) async {
    await _pumpCoursePage(
      tester,
      _entryView(
        cover: const CourseEntryCoverData(
          url: 'https://cdn.test/course-cover.jpg',
          alt: 'Course cover',
        ),
      ),
    );

    await tester.pump();

    expect(
      find.byWidgetPredicate(
        (widget) =>
            widget is Image &&
            widget.image is NetworkImage &&
            (widget.image as NetworkImage).url ==
                'https://cdn.test/course-cover.jpg',
        description: 'Image.network(https://cdn.test/course-cover.jpg)',
      ),
      findsOneWidget,
    );
    expect(tester.takeException(), isA<NetworkImageLoadException>());
  });

  testWidgets('ended course keeps lesson continuation and secondary selection', (
    tester,
  ) async {
    final router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (context, state) => const CoursePage(slug: 'intro-course'),
        ),
        GoRoute(
          path: '/lesson/:id',
          name: AppRoute.lesson,
          builder: (context, state) => Scaffold(
            body: Text('Lesson opened: ${state.pathParameters['id']}'),
          ),
        ),
        GoRoute(
          path: '/course-intro-redirect',
          name: AppRoute.courseIntroRedirect,
          builder: (context, state) => const Scaffold(body: Text('Valrutan')),
        ),
        GoRoute(
          path: '/courses',
          name: AppRoute.courseCatalog,
          builder: (context, state) => const Scaffold(body: Text('Katalogen')),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._scaffoldOverrides(),
          courseEntryViewProvider.overrideWith(
            (ref, slug) async => _entryView(
              access: const CourseEntryAccessData(
                isEnrolled: true,
                isInDrip: false,
                isInAnyIntroDrip: true,
                enrollAllowed: false,
                purchaseAllowed: false,
              ),
              cta: const CourseEntryCtaData(
                type: 'continue',
                textId: 'course.cta.continue',
                enabled: true,
                reasonCode: null,
                reasonText: null,
                price: null,
                action: {'type': 'lesson', 'lesson_id': 'lesson-1'},
                secondary: CourseEntrySecondaryCtaData(
                  textId: 'course.cta.ended',
                  enabled: true,
                  action: {'type': 'open_intro_selection'},
                ),
              ),
            ),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text(_catalogText('course.cta.ended')), findsOneWidget);
    await tester.tap(find.text(_catalogText('course.cta.continue')));
    await tester.pumpAndSettle();
    expect(find.text('Lesson opened: lesson-1'), findsOneWidget);
    router.pop();
    await tester.pumpAndSettle();

    await tester.tap(find.text(_catalogText('course.cta.ended')));
    await tester.pumpAndSettle();

    expect(find.text('Valrutan'), findsOneWidget);
    expect(find.text('Katalogen'), findsNothing);
  });

  for (final actionType in ['open_intro_selection', 'checkout', 'unexpected']) {
    testWidgets('secondary action respects disabled/unsupported $actionType', (
      tester,
    ) async {
      await _pumpCoursePage(
        tester,
        _entryView(
          cta: CourseEntryCtaData(
            type: 'continue',
            textId: 'course.cta.continue',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            price: null,
            action: const {'type': 'lesson', 'lesson_id': 'lesson-1'},
            secondary: CourseEntrySecondaryCtaData(
              textId: 'course.cta.ended',
              enabled: actionType != 'open_intro_selection',
              action: {'type': actionType},
            ),
          ),
        ),
      );
      final selection = find.ancestor(
        of: find.text(_catalogText('course.cta.ended')),
        matching: find.byType(TextButton),
      );
      expect(tester.widget<TextButton>(selection).onPressed, isNull);
      expect(find.text(_catalogText('course.cta.continue')), findsOneWidget);
    });
  }

  testWidgets('absent secondary CTA renders only primary action', (
    tester,
  ) async {
    await _pumpCoursePage(tester, _entryView());
    expect(find.text(_catalogText('course.cta.continue')), findsOneWidget);
    expect(find.text(_catalogText('course.cta.ended')), findsNothing);
  });

  testWidgets('Course Page load error hides raw backend or parser text', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._scaffoldOverrides(),
          courseEntryViewProvider.overrideWith(
            (ref, slug) async =>
                throw StateError('Course not found: backend internal text'),
          ),
        ],
        child: const MaterialApp(home: CoursePage(slug: 'missing-course')),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Kursen kunde inte laddas.'), findsOneWidget);
    expect(find.textContaining('StateError'), findsNothing);
    expect(find.textContaining('Course not found'), findsNothing);
    expect(find.textContaining('backend internal'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}

Future<void> _pumpCoursePage(
  WidgetTester tester,
  CourseEntryViewData view, {
  String? invitationCode,
  _FakeAuthController? authController,
  AppConfig? appConfig,
  DateTime? giftCampaignDate,
  bool giftAvailable = false,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ..._scaffoldOverrides(
          authController: authController,
          appConfig: appConfig,
        ),
        courseEntryViewProvider.overrideWith((ref, slug) async => view),
        giftClockProvider.overrideWithValue(
          () => giftCampaignDate ?? DateTime.utc(2026, 11, 23),
        ),
        giftQuoteProvider.overrideWith(
          (ref, product) async => GiftQuote(
            available: giftAvailable,
            title: 'Premium Course',
            amountCents: 99000,
            currency: 'sek',
            termsHash:
                'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
          ),
        ),
      ],
      child: MaterialApp(
        home: CoursePage(slug: 'intro-course', invitationCode: invitationCode),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _pumpCoursePageRouter(
  WidgetTester tester,
  CourseEntryViewData view, {
  AppConfig? appConfig,
}) async {
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (context, state) => const CoursePage(slug: 'intro-course'),
      ),
      GoRoute(
        path: '/lesson/:id',
        name: AppRoute.lesson,
        builder: (context, state) => Scaffold(
          body: Text('Lesson opened: ${state.pathParameters['id']}'),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ..._scaffoldOverrides(appConfig: appConfig),
        courseEntryViewProvider.overrideWith((ref, slug) async => view),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
}

List<Override> _scaffoldOverrides({
  _FakeAuthController? authController,
  AppConfig? appConfig,
}) {
  return [
    authControllerProvider.overrideWith(
      (ref) => authController ?? _FakeAuthController(authenticated: true),
    ),
    appConfigProvider.overrideWithValue(
      appConfig ??
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
    ),
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
  ];
}

class _FakeAuthController extends AuthController {
  _FakeAuthController({bool hasStoredToken = false, bool authenticated = false})
    : super(_FakeAuthRepository(), AuthHttpObserver()) {
    state = AuthState(
      entryState: authenticated ? _authenticatedLearnerEntryState : null,
      hasStoredToken: hasStoredToken || authenticated,
      sessionUserId: authenticated ? 'learner-1' : null,
    );
  }

  int redeemInvitationCalls = 0;
  String? redeemedCode;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _FakeAuthRepository implements AuthRepository {
  @override
  Future<void> login({required String email, required String password}) async {}

  @override
  Future<void> register({
    required String email,
    required String password,
  }) async {}

  @override
  Future<void> continueInvitation({
    required String token,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<List<PendingInvitation>> getPendingInvitations() async => [];

  @override
  Future<void> acceptPendingInvitation({
    required String invitationId,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> requestInvitationPasswordReset({
    required String email,
    required String invitationToken,
  }) async {}

  @override
  Future<String?> resetPasswordWithContinuation({
    required String token,
    required String newPassword,
  }) async => null;

  @override
  Future<void> activateInvitation({
    required String token,
    required String password,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> requestPasswordReset(String email) async {}

  @override
  Future<void> sendVerificationEmail(String email) async {}

  @override
  Future<void> verifyEmail(String token) async {}

  @override
  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {}

  @override
  Future<Profile> getCurrentProfile() {
    throw UnsupportedError('No profile available for course page test');
  }

  @override
  Future<Profile> createProfile({
    required String displayName,
    String? bio,
    String? profileNoticeTextVersion,
  }) {
    throw UnsupportedError('Not used in course page test');
  }

  @override
  Future<void> redeemReferral({required String code}) async {}

  @override
  Future<void> redeemInvitation({required String code}) async {}

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) async {
    return const InvitationEntryResponse(
      valid: false,
      expired: false,
      redeemed: false,
      requiresAuth: false,
      email: '',
      teacherDisplayName: '',
      hasMembership: false,
      hasCourseAccess: false,
    );
  }

  @override
  Future<void> completeWelcome() async {}

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => null;
}

const _authenticatedLearnerEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);

const _distinctPublicContentConfig = AppConfig(
  apiBaseUrl: 'https://sandbox.test',
  publicContentBaseUrl: 'https://public.test',
  subscriptionsEnabled: true,
);

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

CourseEntryViewData _entryView({
  String title = 'Course Title',
  String? description = 'Backend-authored description',
  String? requiredEnrollmentSource = 'intro',
  bool premium = false,
  CourseEntryCoverData? cover,
  CourseEntryAccessData access = const CourseEntryAccessData(
    isEnrolled: true,
    isInDrip: false,
    isInAnyIntroDrip: false,
    enrollAllowed: false,
    purchaseAllowed: false,
  ),
  CourseEntryCtaData cta = const CourseEntryCtaData(
    type: 'continue',
    textId: 'course.cta.continue',
    enabled: true,
    reasonCode: null,
    reasonText: null,
    price: null,
    action: {'type': 'lesson', 'lesson_id': 'lesson-1'},
  ),
  CourseEntryPricingData? pricing,
  List<CourseEntryLessonShellData>? lessons,
  List<TextBundle> textBundles = _courseTextBundles,
}) {
  return CourseEntryViewData(
    course: CourseEntryCourseData(
      id: 'course-1',
      slug: 'intro-course',
      title: title,
      description: description,
      cover: cover,
      requiredEnrollmentSource: requiredEnrollmentSource,
      premium: premium,
      priceAmountCents: pricing?.priceAmountCents,
      priceCurrency: pricing?.priceCurrency,
      formattedPrice: pricing?.formattedPrice,
      sellable: pricing?.sellable ?? false,
    ),
    lessons: lessons ?? [_lesson()],
    access: access,
    cta: cta,
    textBundles: textBundles,
    pricing: pricing,
  );
}

String _catalogText(String textId) => resolveText(textId, _courseTextBundles);

CourseAccessLessonReleaseProjection _lessonReleaseProjection({
  required String? message,
  required DateTime unlockAt,
  required DateTime displayUnlockAt,
}) {
  return CourseAccessLessonReleaseProjection(
    projectionVersion: 'course_access_lesson_release_v1',
    sourceAuthority: 'course_access',
    sourceId: 'course_access:lesson_release:enrollment-1:lesson-1',
    courseId: 'course-1',
    enrollmentId: 'enrollment-1',
    lessonId: 'lesson-1',
    lessonPosition: 2,
    lessonTitle: 'Next lesson',
    state: 'locked_by_drip',
    reasonCode: 'drip_locked',
    unlockAt: unlockAt,
    displayUnlockAt: displayUnlockAt,
    messageTextId: 'course_access.lesson_release.drip_locked',
    message: message,
    action: const CourseAccessLessonReleaseAction(
      type: 'none',
      enabled: false,
      target: null,
    ),
  );
}

const List<TextBundle> _courseTextBundles = <TextBundle>[
  TextBundle(
    bundleId: 'course_cta.v1',
    locale: 'sv-SE',
    version: 'catalog_v1',
    hash: 'sha256:test',
    texts: <String, TextNode>{
      'course.cta.continue': TextNode(value: 'Fortsätt'),
      'course.cta.ended': TextNode(value: 'Välj en till introduktionskurs'),
      'course.cta.enroll': TextNode(value: 'Börja kursen'),
      'course.cta.buy': TextNode(value: 'Köp kursen'),
      'course.cta.unavailable': TextNode(value: 'Inte tillgänglig'),
      'lesson.cta.continue': TextNode(value: 'Fortsätt'),
      'lesson.cta.start': TextNode(value: 'Börja kursen'),
      'lesson.cta.buy': TextNode(value: 'Köp kursen'),
      'lesson.cta.unavailable': TextNode(value: 'Inte tillgänglig'),
    },
  ),
  TextBundle(
    bundleId: 'course_lesson.chrome.v1',
    locale: 'sv-SE',
    version: 'catalog_v1',
    hash: 'sha256:chrome-test',
    texts: <String, TextNode>{
      'course_lesson.course.title_fallback': TextNode(value: 'Kurs'),
      'course_lesson.course.drip_release_notice': TextNode(
        value: 'Kursen släpps stegvis',
      ),
      'course_lesson.lesson.title_fallback': TextNode(value: 'Lektion'),
      'course_lesson.lesson.content_missing': TextNode(
        value: 'Lektionsinnehållet saknas.',
      ),
      'course_lesson.lesson.optional_enrichment': TextNode(
        value: 'Valfri fördjupning',
      ),
      'course_lesson.lesson.previous': TextNode(value: 'Föregående'),
      'course_lesson.lesson.next': TextNode(value: 'Nästa'),
    },
  ),
];

CourseEntryLessonShellData _lesson({
  String id = 'lesson-1',
  String title = 'Lesson 1',
  int position = 1,
  CourseEntryLessonAvailabilityData availability =
      const CourseEntryLessonAvailabilityData(
        state: 'unlocked',
        canOpen: true,
        reasonCode: null,
        reasonText: null,
        nextUnlockAt: null,
      ),
  CourseEntryLessonProgressionData progression =
      const CourseEntryLessonProgressionData(
        state: 'current',
        completedAt: null,
        isNextRecommended: true,
        isOptional: false,
      ),
}) {
  return CourseEntryLessonShellData(
    id: id,
    lessonTitle: title,
    position: position,
    availability: availability,
    progression: progression,
  );
}

class _PendingCheckoutApi extends _HangingCheckoutApi {
  _PendingCheckoutApi(this.id);
  final String id;
  int calls = 0;
  @override
  Future<CheckoutLaunch> createCourseCheckout({required String slug}) async {
    calls++;
    throw PendingCourseReceipt.fromResponse(409, {
      'status': 'error',
      'error_code': 'course_checkout_payment_processing',
      'order_id': id,
      'message': 'Betalningen är registrerad.',
    })!;
  }
}

class _HangingCheckoutApi extends CheckoutApi {
  _HangingCheckoutApi()
    : super(
        ApiClient(
          baseUrl: 'http://localhost:8080',
          tokenStorage: _NoTokenStorage(),
        ),
      );

  @override
  Future<CheckoutLaunch> createCourseCheckout({required String slug}) =>
      Completer<CheckoutLaunch>().future;
}

class _NoTokenStorage implements TokenStorage {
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
