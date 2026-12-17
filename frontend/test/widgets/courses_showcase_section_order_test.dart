import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/media/data/media_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/courses_showcase_section.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';

import '../helpers/backend_asset_resolver_stub.dart';
import '../helpers/discovery_feed_test_utils.dart';

class _MockMediaRepository extends Mock implements MediaRepository {}

Future<void> _pumpShowcase(
  WidgetTester tester, {
  required List<CourseSummary> courses,
  double width = 580,
  bool centerScaledContent = false,
  double tileScale = 1.0,
  bool showSeeAll = false,
  CoursesShowcaseDesktop? desktop,
  bool useLandingContractsOnly = false,
  LandingShowcaseSource landingSource = LandingShowcaseSource.popular,
  List<CourseSummary> popularCourses = const <CourseSummary>[],
  List<CourseSummary> introShowcaseCourses = const <CourseSummary>[],
  DiscoveryFeed? discoveryFeed,
  List<Override> extraOverrides = const <Override>[],
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
}) async {
  final surface = useLandingContractsOnly
      ? switch (landingSource) {
          LandingShowcaseSource.popular => DiscoveryFeedSurface.landingPopular,
          LandingShowcaseSource.intro => DiscoveryFeedSurface.landingIntro,
        }
      : DiscoveryFeedSurface.home;
  final surfaceCourses = useLandingContractsOnly
      ? switch (landingSource) {
          LandingShowcaseSource.popular => popularCourses,
          LandingShowcaseSource.intro => introShowcaseCourses,
        }
      : courses;

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        backendAssetResolverProvider.overrideWith(
          (ref) => TestBackendAssetResolver(),
        ),
        appConfigProvider.overrideWithValue(appConfig),
        mediaRepositoryProvider.overrideWithValue(_MockMediaRepository()),
        discoveryFeedProvider(surface).overrideWith(
          (ref) async =>
              discoveryFeed ?? discoveryFeedForCourses(surface, surfaceCourses),
        ),
        ...extraOverrides,
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: SizedBox(
              key: const ValueKey('showcase-host'),
              width: width,
              child: CoursesShowcaseSection(
                title: 'Utforska kurser',
                includeOuterChrome: false,
                showHeroBadge: false,
                showSeeAll: showSeeAll,
                useLandingContractsOnly: useLandingContractsOnly,
                landingSource: landingSource,
                centerScaledContent: centerScaledContent,
                tileScale: tileScale,
                desktop: desktop,
              ),
            ),
          ),
        ),
      ),
    ),
  );

  await tester.pumpAndSettle();
}

Offset _titlePosition(WidgetTester tester, String title) {
  return tester.getTopLeft(find.text(title));
}

void main() {
  testWidgets('showcase preserves backend-authored course order', (
    tester,
  ) async {
    final courses = <CourseSummary>[
      _course(id: 'step-2', title: 'Zen Flow', groupPosition: 2),
      _course(id: 'step-1-b', title: 'Breathwork', groupPosition: 1),
      _course(
        id: 'intro-b',
        title: 'Aurora',
        groupPosition: 0,
        requiredEnrollmentSource: 'intro',
        enrollable: true,
        purchasable: false,
      ),
      _course(id: 'step-3', title: 'Tarot Mastery', groupPosition: 3),
      _course(id: 'step-4', title: 'Celestial Practice', groupPosition: 4),
      _course(id: 'unknown', title: 'Mystery Course'),
      _course(
        id: 'intro-a',
        title: 'Alchemy Basics',
        groupPosition: 0,
        requiredEnrollmentSource: 'intro',
        enrollable: true,
        purchasable: false,
      ),
      _course(id: 'step-1-a', title: 'Astral Travel', groupPosition: 1),
    ];

    await _pumpShowcase(tester, courses: courses);

    final expectedTitles = <String>[
      'Zen Flow',
      'Breathwork',
      'Aurora',
      'Tarot Mastery',
      'Celestial Practice',
      'Mystery Course',
      'Alchemy Basics',
      'Astral Travel',
    ];

    for (final title in expectedTitles) {
      expect(find.text(title), findsOneWidget);
    }

    var previous = _titlePosition(tester, expectedTitles.first);
    for (final title in expectedTitles.skip(1)) {
      final current = _titlePosition(tester, title);
      expect(current.dy, greaterThan(previous.dy));
      previous = current;
    }

    await _pumpShowcase(tester, courses: courses);

    previous = _titlePosition(tester, expectedTitles.first);
    for (final title in expectedTitles.skip(1)) {
      final current = _titlePosition(tester, title);
      expect(current.dy, greaterThan(previous.dy));
      previous = current;
    }
  });

  testWidgets('showcase renders special offers as typed package cards', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          backendAssetResolverProvider.overrideWith(
            (ref) => TestBackendAssetResolver(),
          ),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          mediaRepositoryProvider.overrideWithValue(_MockMediaRepository()),
          discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
            (ref) async => discoveryFeedForItems(DiscoveryFeedSurface.home, [
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.home,
                id: 'offer-premium',
                productTitle: 'Änglautbildning',
                productTagline: 'Premiumresa',
                packageDescription:
                    'Ett sammanhållet paket för andlig fördjupning.',
                position: 0,
              ),
            ]),
          ),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 580,
                child: CoursesShowcaseSection(
                  title: 'Utforska kurser',
                  includeOuterChrome: false,
                  showHeroBadge: false,
                ),
              ),
            ),
          ),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('special-offer-card:offer-premium')),
      findsOneWidget,
    );
    final offerCard = find.byKey(
      const ValueKey<String>('special-offer-card:offer-premium'),
    );
    final offerImage = find.byKey(
      const ValueKey<String>('special-offer-card-image:offer-premium'),
    );
    expect(offerImage, findsOneWidget);
    expect(tester.widget<Image>(offerImage).fit, BoxFit.contain);
    expect(
      find.descendant(of: offerCard, matching: find.text('3 kurser')),
      findsNothing,
    );
    expect(
      find.descendant(
        of: offerCard,
        matching: find.byIcon(Icons.layers_rounded),
      ),
      findsNothing,
    );
    expect(find.text('Änglautbildning'), findsOneWidget);
    expect(find.text('Premiumresa'), findsOneWidget);
    expect(find.text('3 kurser - Aveli Teacher'), findsOneWidget);
    expect(find.text('Visa erbjudandet'), findsOneWidget);
    expect(find.text('Öppna'), findsNothing);
  });

  testWidgets('free learner iOS showcase hides special offer package cards', (
    tester,
  ) async {
    final course = _course(id: 'visible-course', title: 'Visible Course');
    await _pumpShowcase(
      tester,
      courses: const <CourseSummary>[],
      appConfig: const AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner',
        iosRuntime: true,
      ),
      discoveryFeed: discoveryFeedForItems(DiscoveryFeedSurface.home, [
        discoveryCourseItem(DiscoveryFeedSurface.home, course, position: 0),
        discoverySpecialOfferItem(
          DiscoveryFeedSurface.home,
          id: 'vit-magi',
          productTitle: 'Vit Magi',
          formattedPrice: '2500 kr',
          position: 1,
        ),
      ]),
    );

    expect(find.text('Visible Course'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('special-offer-card:vit-magi')),
      findsNothing,
    );
    expect(find.text('Vit Magi'), findsNothing);
    expect(find.text('2500 kr'), findsNothing);
    expect(find.text('Visa erbjudandet'), findsNothing);
  });

  testWidgets(
    'StoreKit premium UI validation shows premium prices and hides special offer cards',
    (tester) async {
      final course = _course(
        id: 'paid-showcase',
        title: 'Paid Showcase',
        groupPosition: 1,
        priceCents: 9900,
      );
      await _pumpShowcase(
        tester,
        courses: const <CourseSummary>[],
        appConfig: const AppConfig(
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
        ),
        discoveryFeed: discoveryFeedForItems(DiscoveryFeedSurface.home, [
          discoveryCourseItem(DiscoveryFeedSurface.home, course, position: 0),
          discoverySpecialOfferItem(
            DiscoveryFeedSurface.home,
            id: 'vit-magi',
            productTitle: 'Vit Magi',
            formattedPrice: '2500 kr',
            position: 1,
          ),
        ]),
      );

      expect(find.text('Paid Showcase'), findsOneWidget);
      expect(find.text('99 kr'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('special-offer-card:vit-magi')),
        findsNothing,
      );
      expect(find.text('Vit Magi'), findsNothing);
      expect(find.text('2500 kr'), findsNothing);
      expect(find.text('Visa erbjudandet'), findsNothing);
    },
  );

  test(
    'special offer cards preserve composed raster while course cards keep cover crop',
    () {
      final source = File(
        'lib/shared/widgets/courses_showcase_section.dart',
      ).readAsStringSync();
      final courseStart = source.indexOf('class _CourseTileGlass');
      final offerStart = source.indexOf('class _SpecialOfferTileGlass');
      final offerEnd = source.indexOf('String _specialOfferCtaLabel');
      final courseSource = source.substring(courseStart, offerStart);
      final offerSource = source.substring(offerStart, offerEnd);

      expect(courseSource, contains('fit: BoxFit.cover'));
      expect(offerSource, contains('fit: BoxFit.contain'));
      expect(offerSource, isNot(contains('fit: BoxFit.cover')));
      expect(offerSource, isNot(contains('_PremiumPackageBadge')));
      expect(offerSource, isNot(contains('begin: Alignment.topCenter')));
      expect(offerSource, isNot(contains('end: Alignment.bottomCenter')));
    },
  );

  testWidgets('special offer card navigates to backend package route', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/showcase',
      routes: [
        GoRoute(
          path: '/showcase',
          builder: (context, state) => const Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 580,
                child: CoursesShowcaseSection(
                  title: 'Utforska kurser',
                  includeOuterChrome: false,
                  showHeroBadge: false,
                ),
              ),
            ),
          ),
        ),
        GoRoute(
          path: RoutePath.specialOffer,
          name: AppRoute.specialOffer,
          builder: (context, state) =>
              Text('offer-route:${state.pathParameters['id']}'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          backendAssetResolverProvider.overrideWith(
            (ref) => TestBackendAssetResolver(),
          ),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          mediaRepositoryProvider.overrideWithValue(_MockMediaRepository()),
          discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
            (ref) async => discoveryFeedForItems(DiscoveryFeedSurface.home, [
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.home,
                id: 'offer-premium',
                productTitle: 'Änglautbildning',
                position: 0,
              ),
            ]),
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey<String>('special-offer-card:offer-premium')),
    );
    await tester.pumpAndSettle();

    expect(find.text('offer-route:offer-premium'), findsOneWidget);
  });

  testWidgets(
    'production course card opens split-authority public course detail',
    (tester) async {
      final publicEntrySlugs = <String>[];
      final sandboxEntrySlugs = <String>[];
      final course = _course(
        id: 'production-course-id',
        slug: 'production-course',
        title: 'Production Course Card',
        groupPosition: 1,
        priceCents: 99000,
        requiredEnrollmentSource: 'purchase',
        enrollable: false,
        purchasable: true,
      );
      final router = GoRouter(
        initialLocation: '/showcase',
        routes: [
          GoRoute(
            path: '/showcase',
            builder: (context, state) => const Scaffold(
              body: SingleChildScrollView(
                child: SizedBox(
                  width: 580,
                  child: CoursesShowcaseSection(
                    title: 'Utforska kurser',
                    includeOuterChrome: false,
                    showHeroBadge: false,
                  ),
                ),
              ),
            ),
          ),
          GoRoute(
            path: RoutePath.course,
            name: AppRoute.course,
            builder: (context, state) =>
                CoursePage(slug: state.pathParameters['slug']!),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            backendAssetResolverProvider.overrideWith(
              (ref) => TestBackendAssetResolver(),
            ),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'https://studio.example.invalid',
                publicContentBaseUrl: 'https://studio.example.invalid',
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
            mediaRepositoryProvider.overrideWithValue(_MockMediaRepository()),
            brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
            uiBackgroundRenderInputProvider.overrideWith(
              (ref, key) => _pendingBackground,
            ),
            discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
              (ref) async => discoveryFeedForItems(DiscoveryFeedSurface.home, [
                discoveryCourseItem(
                  DiscoveryFeedSurface.home,
                  course,
                  position: 0,
                ),
              ]),
            ),
            publicCourseEntryViewProvider.overrideWith((ref, slug) async {
              publicEntrySlugs.add(slug);
              return _productionEntryView(slug);
            }),
            courseEntryViewProvider.overrideWith((ref, slug) async {
              sandboxEntrySlugs.add(slug);
              throw StateError('sandbox 404');
            }),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );

      await tester.pumpAndSettle();
      await tester.tap(find.text('Öppna'));
      await tester.pumpAndSettle();

      expect(publicEntrySlugs, ['production-course']);
      expect(sandboxEntrySlugs, isEmpty);
      expect(find.text('Production Course Detail'), findsWidgets);
      expect(find.text('Kursen kunde inte hittas.'), findsNothing);
      expect(find.text('Kursen kunde inte laddas.'), findsNothing);
    },
  );

  testWidgets('showcase preserves backend order for mixed typed items', (
    tester,
  ) async {
    final first = _course(id: 'first-course', title: 'First Course');
    final second = _course(id: 'second-course', title: 'Second Course');
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          backendAssetResolverProvider.overrideWith(
            (ref) => TestBackendAssetResolver(),
          ),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          mediaRepositoryProvider.overrideWithValue(_MockMediaRepository()),
          discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
            (ref) async => discoveryFeedForItems(DiscoveryFeedSurface.home, [
              discoveryCourseItem(
                DiscoveryFeedSurface.home,
                first,
                position: 0,
              ),
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.home,
                id: 'middle-offer',
                productTitle: 'Middle Offer',
                position: 1,
              ),
              discoveryCourseItem(
                DiscoveryFeedSurface.home,
                second,
                position: 2,
              ),
            ]),
          ),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 580,
                child: CoursesShowcaseSection(
                  title: 'Utforska kurser',
                  includeOuterChrome: false,
                  showHeroBadge: false,
                ),
              ),
            ),
          ),
        ),
      ),
    );

    await tester.pumpAndSettle();

    final firstPosition = _titlePosition(tester, 'First Course');
    final offerPosition = _titlePosition(tester, 'Middle Offer');
    final secondPosition = _titlePosition(tester, 'Second Course');
    expect(offerPosition.dy, greaterThan(firstPosition.dy));
    expect(secondPosition.dy, greaterThan(offerPosition.dy));
  });

  testWidgets(
    'showcase renders backend description and intro badge from backend source',
    (tester) async {
      await _pumpShowcase(
        tester,
        courses: [
          _course(
            id: 'intro-description',
            title: 'Intro Description',
            groupPosition: 0,
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
            priceCents: null,
            description: 'Backend showcase description',
          ),
        ],
      );

      expect(find.text('Backend showcase description'), findsOneWidget);
      expect(find.text('Introduktion'), findsOneWidget);
      expect(find.textContaining('saknas'), findsNothing);
    },
  );

  testWidgets(
    'landing intro source renders intro provider data without popular fallback',
    (tester) async {
      await _pumpShowcase(
        tester,
        courses: const <CourseSummary>[],
        useLandingContractsOnly: true,
        landingSource: LandingShowcaseSource.intro,
        introShowcaseCourses: [
          _course(
            id: 'visible-intro',
            title: 'Visible Intro Course',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
        ],
        popularCourses: [
          _course(id: 'popular-fallback', title: 'Popular Fallback Course'),
        ],
      );

      expect(find.text('Visible Intro Course'), findsOneWidget);
      expect(find.text('Popular Fallback Course'), findsNothing);
    },
  );

  testWidgets(
    'showcase cards keep deterministic description rendering for short long and exact text',
    (tester) async {
      const compactDescription = 'Kort beskrivning.';
      const longDescription =
          'En lang kursbeskrivning fran backend som ska visas i tre fasta '
          'rader med ellips nar texten fortsatter utan att landningskortet '
          'andras i hojd eller borjar scrolla.';
      const exactDescription = 'Forsta raden\nAndra raden\nTredje raden';

      await _pumpShowcase(
        tester,
        courses: [
          _course(
            id: 'showcase-short',
            title: 'Showcase Short',
            description: compactDescription,
          ),
          _course(
            id: 'showcase-long',
            title: 'Showcase Long',
            description: longDescription,
          ),
          _course(
            id: 'showcase-exact',
            title: 'Showcase Exact',
            description: exactDescription,
          ),
        ],
      );

      for (final description in [
        compactDescription,
        longDescription,
        exactDescription,
      ]) {
        final descriptionWidget = tester.widget<CourseDescriptionText>(
          find.byWidgetPredicate(
            (widget) =>
                widget is CourseDescriptionText && widget.text == description,
          ),
        );
        expect(descriptionWidget.maxLines, greaterThanOrEqualTo(3));
        expect(descriptionWidget.maxLines, lessThanOrEqualTo(5));
        expect(descriptionWidget.maxLines, greaterThan(3));
        expect(descriptionWidget.overflow, TextOverflow.ellipsis);
      }

      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('showcase renders premium course cover without purchase state', (
    tester,
  ) async {
    final courses = <CourseSummary>[
      _course(
        id: 'premium-cover',
        title: 'Premium Cover',
        groupPosition: 1,
        coverMediaId: 'media-1',
        cover: const CourseCoverData(
          mediaId: 'media-1',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/showcase-premium-cover.jpg',
        ),
        priceCents: 9900,
      ),
    ];

    await _pumpShowcase(tester, courses: courses);
    await tester.pump();

    expect(
      find.byWidgetPredicate(
        (widget) =>
            widget is Image &&
            widget.image is NetworkImage &&
            (widget.image as NetworkImage).url ==
                'https://cdn.test/showcase-premium-cover.jpg',
        description:
            'Image.network(https://cdn.test/showcase-premium-cover.jpg)',
      ),
      findsOneWidget,
    );
    final exception = tester.takeException();
    if (exception != null) {
      expect(exception, isA<NetworkImageLoadException>());
    }
  });

  testWidgets('owned showcase course drops its price and carries the check', (
    tester,
  ) async {
    await _pumpShowcase(
      tester,
      courses: [
        _course(
          id: 'owned-showcase',
          title: 'Owned Showcase',
          groupPosition: 1,
          priceCents: 9900,
        ),
        _course(
          id: 'open-showcase',
          title: 'Open Showcase',
          groupPosition: 2,
          priceCents: 12900,
        ),
      ],
      extraOverrides: [
        ownedCourseIdsProvider.overrideWith((ref) => {'owned-showcase'}),
      ],
    );

    expect(find.text('Owned Showcase'), findsOneWidget);
    expect(find.text('99 kr'), findsNothing);
    final ownedBadge = find.byKey(
      CourseOwnedBadgeOverlay.badgeKeyFor('owned-showcase'),
    );
    expect(ownedBadge, findsOneWidget);

    expect(find.text('Open Showcase'), findsOneWidget);
    expect(find.text('129 kr'), findsOneWidget);
    expect(
      find.byKey(CourseOwnedBadgeOverlay.badgeKeyFor('open-showcase')),
      findsNothing,
    );

    final cardRect = tester.getRect(
      find.ancestor(
        of: find.text('Owned Showcase'),
        matching: find.byType(CourseOwnedBadgeOverlay),
      ),
    );
    final badgeRect = tester.getRect(ownedBadge);
    expect(badgeRect.top, closeTo(cardRect.top + 10, 0.5));
    expect(badgeRect.right, closeTo(cardRect.right - 10, 0.5));
    expect(badgeRect.width, 22);

    expect(find.text('Öppna'), findsNWidgets(2));
  });

  testWidgets('showcase without a signed-in learner marks nothing as owned', (
    tester,
  ) async {
    await _pumpShowcase(
      tester,
      courses: [
        _course(
          id: 'paid-showcase',
          title: 'Paid Showcase',
          groupPosition: 1,
          priceCents: 9900,
        ),
      ],
    );

    expect(find.text('99 kr'), findsOneWidget);
    expect(find.byType(CourseOwnedBadge), findsNothing);
  });

  testWidgets('paged showcase shows the pulsing arrow towards the next page', (
    tester,
  ) async {
    await _pumpShowcase(
      tester,
      width: 1000,
      desktop: const CoursesShowcaseDesktop(columns: 3, rows: 1),
      courses: [
        for (var index = 0; index < 5; index += 1)
          _course(
            id: 'paged-$index',
            title: 'Paged $index',
            groupPosition: index + 1,
            priceCents: 9900,
          ),
      ],
    );

    final pages = find.byKey(
      const ValueKey('courses-showcase-horizontal-pages'),
    );
    expect(pages, findsOneWidget);
    expect(find.byKey(HorizontalScrollHint.forwardKey), findsOneWidget);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsNothing);

    await tester.drag(pages, const Offset(-2000, 0));
    await tester.pump();

    expect(find.byKey(HorizontalScrollHint.forwardKey), findsNothing);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsOneWidget);
  });

  testWidgets('free learner iOS showcase hides course prices', (tester) async {
    await _pumpShowcase(
      tester,
      appConfig: const AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner',
        iosRuntime: true,
      ),
      courses: [
        _course(
          id: 'paid-showcase',
          title: 'Paid Showcase',
          groupPosition: 1,
          priceCents: 9900,
        ),
      ],
    );

    expect(find.text('Paid Showcase'), findsOneWidget);
    expect(find.textContaining('99'), findsNothing);
    expect(find.textContaining('kr'), findsNothing);
    expect(find.text('Öppna'), findsOneWidget);
  });

  testWidgets('centered scaled showcase aligns heading and card frame', (
    tester,
  ) async {
    await _pumpShowcase(
      tester,
      width: 860,
      centerScaledContent: true,
      tileScale: 0.85,
      showSeeAll: true,
      desktop: const CoursesShowcaseDesktop(columns: 2, rows: 3),
      courses: [
        for (var index = 1; index <= 6; index++)
          _course(
            id: 'axis-course-$index',
            title: 'Axis Course $index',
            groupPosition: index,
          ),
      ],
    );

    final hostRect = tester.getRect(
      find.byKey(const ValueKey('showcase-host')),
    );
    final showcaseCard = find.ancestor(
      of: find.text('Axis Course 1'),
      matching: find.byType(GlassCard),
    );
    expect(showcaseCard, findsOneWidget);

    final cardFrameRect = tester.getRect(showcaseCard);
    final headingRect = tester.getRect(find.text('Utforska kurser'));
    final seeAllRect = tester.getRect(find.text('Visa alla'));
    final firstCardTitleRect = tester.getRect(find.text('Axis Course 1'));

    expect(cardFrameRect.width, lessThan(hostRect.width));
    expect(cardFrameRect.center.dx, closeTo(hostRect.center.dx, 1));
    expect(headingRect.left, closeTo(cardFrameRect.left, 1));
    expect(seeAllRect.right, lessThanOrEqualTo(cardFrameRect.right + 1));
    expect(firstCardTitleRect.left, greaterThan(cardFrameRect.left));
  });

  testWidgets('course glass card trims only the narrow top inset', (
    tester,
  ) async {
    await _pumpShowcase(
      tester,
      width: 390,
      courses: [_course(id: 'compact-course', title: 'Compact Course')],
    );

    final compactGlassRect = tester.getRect(find.byType(GlassCard));
    final compactTileRect = tester.getRect(_courseTileFinder().first);
    expect(compactTileRect.top - compactGlassRect.top, closeTo(11, 0.1));
    expect(compactTileRect.left - compactGlassRect.left, closeTo(17, 0.1));

    await _pumpShowcase(
      tester,
      width: 700,
      courses: [_course(id: 'wide-course', title: 'Wide Course')],
    );

    final wideGlassRect = tester.getRect(find.byType(GlassCard));
    final wideTileRect = tester.getRect(_courseTileFinder().first);
    expect(wideTileRect.top - wideGlassRect.top, closeTo(17, 0.1));
    expect(wideTileRect.left - wideGlassRect.left, closeTo(17, 0.1));
  });
}

Finder _courseTileFinder() {
  return find.byWidgetPredicate(
    (widget) => widget.runtimeType.toString() == '_CourseTileGlass',
    description: '_CourseTileGlass',
  );
}

CourseSummary _course({
  required String id,
  String slug = 'foundations-of-soulwisdom',
  required String title,
  int groupPosition = 4,
  String? coverMediaId,
  CourseCoverData? cover,
  int? priceCents,
  String requiredEnrollmentSource = 'purchase',
  bool enrollable = false,
  bool purchasable = true,
  String? description = 'Backend showcase description',
}) {
  return CourseSummary(
    id: id,
    slug: slug,
    title: title,
    description: description,
    teacher: const CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: groupPosition,
    courseGroupId: 'series:foundations-of-soulwisdom',
    coverMediaId: coverMediaId,
    cover: cover,
    priceCents: priceCents,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: requiredEnrollmentSource,
    enrollable: enrollable,
    purchasable: purchasable,
  );
}

CourseEntryViewData _productionEntryView(String slug) {
  return CourseEntryViewData(
    course: CourseEntryCourseData(
      id: 'production-course-id',
      slug: slug,
      title: 'Production Course Detail',
      description: 'Production public entry display',
      teacherIdentity: null,
      cover: null,
      requiredEnrollmentSource: 'purchase',
      premium: true,
      priceAmountCents: 99000,
      priceCurrency: 'sek',
      formattedPrice: '990 kr',
      sellable: true,
    ),
    lessons: const <CourseEntryLessonShellData>[
      CourseEntryLessonShellData(
        id: 'production-lesson-id',
        lessonTitle: 'Production Lesson',
        position: 1,
        availability: CourseEntryLessonAvailabilityData(
          state: 'locked',
          canOpen: false,
          reasonCode: 'not_enrolled',
          reasonText: null,
          nextUnlockAt: null,
        ),
        progression: CourseEntryLessonProgressionData(
          state: 'upcoming',
          completedAt: null,
          isNextRecommended: false,
          isOptional: false,
        ),
      ),
    ],
    access: const CourseEntryAccessData(
      isEnrolled: false,
      isInDrip: false,
      isInAnyIntroDrip: false,
      enrollAllowed: false,
      purchaseAllowed: false,
    ),
    cta: const CourseEntryCtaData(
      type: 'unavailable',
      textId: 'course.cta.unavailable',
      enabled: false,
      reasonCode: 'auth_required',
      reasonText: null,
      price: null,
      action: null,
    ),
    pricing: const CourseEntryPricingData(
      priceAmountCents: 99000,
      priceCurrency: 'sek',
      formattedPrice: '990 kr',
      sellable: true,
    ),
  );
}

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;
