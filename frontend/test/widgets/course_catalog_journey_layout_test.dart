import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_catalog_page.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';

import '../helpers/discovery_feed_test_utils.dart';

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

CourseSummary _course({
  required String id,
  required String slug,
  required String title,
  required int groupPosition,
  String courseGroupId = '',
  String? familyName,
  int? priceCents,
  String? coverMediaId,
  CourseCoverData? cover,
  String teacherId = 'teacher-1',
  String requiredEnrollmentSource = 'purchase',
  bool enrollable = false,
  bool purchasable = true,
  String? description = 'Backend catalog description',
  bool includeFamily = true,
}) {
  return CourseSummary(
    id: id,
    slug: slug,
    title: title,
    description: description,
    teacher: CourseTeacherData(userId: teacherId, displayName: 'Aveli Teacher'),
    groupPosition: groupPosition,
    courseGroupId: courseGroupId,
    family: !includeFamily || courseGroupId.trim().isEmpty
        ? null
        : CourseFamilyData(
            id: courseGroupId,
            name: familyName ?? 'Familjens riktiga namn',
          ),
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

Future<void> _pumpCatalog(
  WidgetTester tester, {
  required List<CourseSummary> courses,
  DiscoveryFeed? featuredPackages,
  List<Override> extraOverrides = const <Override>[],
  AuthState authState = const AuthState(),
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(appConfig),
        authControllerProvider.overrideWith(
          (ref) => _FakeAuthController(authState),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        coursesProvider.overrideWith((ref) async => courses),
        courseCatalogFeaturedPackagesProvider.overrideWith(
          (ref) async =>
              featuredPackages ??
              discoveryFeedForItems(
                DiscoveryFeedSurface.courseCatalog,
                const [],
              ),
        ),
        ...extraOverrides,
      ],
      child: const MaterialApp(home: CourseCatalogPage()),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
}

Future<void> _pumpPublicJourney(
  WidgetTester tester, {
  required List<DiscoveryItem> journeyItems,
  DiscoveryFeed? featuredPackages,
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(appConfig),
        authControllerProvider.overrideWith(
          (ref) => _FakeAuthController(_teacherAuthState('teacher-1')),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney).overrideWith(
          (ref) async => discoveryFeedForItems(
            DiscoveryFeedSurface.aveliJourney,
            journeyItems,
          ),
        ),
        coursesProvider.overrideWith(
          (ref) async => throw StateError('courses provider not expected'),
        ),
        courseCatalogFeaturedPackagesProvider.overrideWith(
          (ref) async =>
              featuredPackages ??
              discoveryFeedForItems(
                DiscoveryFeedSurface.courseCatalog,
                const [],
              ),
        ),
      ],
      child: const MaterialApp(home: CourseCatalogPage.publicJourney()),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
}

Future<GoRouter> _pumpCatalogRouter(
  WidgetTester tester, {
  required List<CourseSummary> courses,
  DiscoveryFeed? featuredPackages,
  AuthState authState = const AuthState(),
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
}) async {
  final router = GoRouter(
    initialLocation: RoutePath.courseCatalog,
    routes: [
      GoRoute(
        path: RoutePath.courseCatalog,
        name: AppRoute.courseCatalog,
        builder: (context, state) => const CourseCatalogPage(),
      ),
      GoRoute(
        path: RoutePath.specialOffer,
        name: AppRoute.specialOffer,
        builder: (context, state) =>
            Text('Paket ${state.pathParameters['id']}'),
      ),
    ],
  );

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(appConfig),
        authControllerProvider.overrideWith(
          (ref) => _FakeAuthController(authState),
        ),
        brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) => _pendingBackground,
        ),
        coursesProvider.overrideWith((ref) async => courses),
        courseCatalogFeaturedPackagesProvider.overrideWith(
          (ref) async =>
              featuredPackages ??
              discoveryFeedForItems(
                DiscoveryFeedSurface.courseCatalog,
                const [],
              ),
        ),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
  return router;
}

void _setLargeSurface(WidgetTester tester) {
  final view = tester.view;
  view.physicalSize = const Size(1800, 2400);
  view.devicePixelRatio = 1.0;
}

void _setNarrowSurface(WidgetTester tester) {
  final view = tester.view;
  view.physicalSize = const Size(390, 2400);
  view.devicePixelRatio = 1.0;
}

void _resetSurface(WidgetTester tester) {
  final view = tester.view;
  view.resetPhysicalSize();
  view.resetDevicePixelRatio();
}

AuthState _teacherAuthState(String teacherId) {
  final timestamp = DateTime.utc(2026);
  return AuthState(
    profile: Profile(
      id: teacherId,
      email: '$demo-3cffbbe@example.invalid',
      createdAt: timestamp,
      updatedAt: timestamp,
      displayName: 'Aveli Teacher',
    ),
    entryState: const EntryState(
      canEnterApp: true,
      onboardingState: EntryOnboardingState.completed,
      onboardingCompleted: true,
      membershipActive: false,
      needsOnboarding: false,
      needsPayment: false,
      role: 'teacher',
    ),
    hasStoredToken: true,
  );
}

const _teacherRoleWithoutProfile = AuthState(
  entryState: EntryState(
    canEnterApp: true,
    onboardingState: EntryOnboardingState.completed,
    onboardingCompleted: true,
    membershipActive: false,
    needsOnboarding: false,
    needsPayment: false,
    role: 'teacher',
  ),
  hasStoredToken: true,
);

void main() {
  testWidgets('public Journey renders course feed and separate package rail', (
    tester,
  ) async {
    _setLargeSurface(tester);
    tester.view.physicalSize = const Size(1800, 5000);
    addTearDown(() => _resetSurface(tester));

    final intro = _course(
      id: 'intro-public',
      slug: 'intro-public',
      title: 'Public Intro',
      groupPosition: 0,
      courseGroupId: 'series:public',
      familyName: 'Public Family',
      requiredEnrollmentSource: 'intro',
      enrollable: true,
      purchasable: false,
    );
    final premium = _course(
      id: 'premium-public',
      slug: 'premium-public',
      title: 'Public Step 1',
      groupPosition: 1,
      courseGroupId: 'series:public',
      familyName: 'Public Family',
    );
    final premiumTwo = _course(
      id: 'premium-public-2',
      slug: 'premium-public-2',
      title: 'Public Step 2',
      groupPosition: 2,
      courseGroupId: 'series:public',
      familyName: 'Public Family',
    );
    final journeyFeedPackage = discoverySpecialOfferItem(
      DiscoveryFeedSurface.aveliJourney,
      id: 'journey-feed-offer',
      productTitle: 'Journey Feed Package',
      position: 2,
    );
    final featuredPackage = discoverySpecialOfferItem(
      DiscoveryFeedSurface.courseCatalog,
      id: 'public-offer',
      productTitle: 'Public Package',
      position: 0,
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          authControllerProvider.overrideWith(
            (ref) => _FakeAuthController(_teacherAuthState('teacher-1')),
          ),
          brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
          uiBackgroundRenderInputProvider.overrideWith(
            (ref, key) => _pendingBackground,
          ),
          discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney).overrideWith(
            (ref) async =>
                discoveryFeedForItems(DiscoveryFeedSurface.aveliJourney, [
                  discoveryCourseItem(
                    DiscoveryFeedSurface.aveliJourney,
                    intro,
                    position: 0,
                  ),
                  discoveryCourseItem(
                    DiscoveryFeedSurface.aveliJourney,
                    premium,
                    position: 1,
                  ),
                  discoveryCourseItem(
                    DiscoveryFeedSurface.aveliJourney,
                    premiumTwo,
                    position: 2,
                  ),
                  journeyFeedPackage,
                ]),
          ),
          coursesProvider.overrideWith(
            (ref) async => throw StateError('courses provider not expected'),
          ),
          courseCatalogFeaturedPackagesProvider.overrideWith(
            (ref) async => discoveryFeedForItems(
              DiscoveryFeedSurface.courseCatalog,
              [featuredPackage],
            ),
          ),
        ],
        child: const MaterialApp(home: CourseCatalogPage.publicJourney()),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('Public Intro'), findsOneWidget);
    expect(find.text('Public Package'), findsOneWidget);
    expect(find.text('Journey Feed Package'), findsNothing);
    expect(find.text('Public Family'), findsOneWidget);
    expect(find.text('Public Step 1'), findsOneWidget);
    expect(find.text('Public Step 2'), findsOneWidget);
  });

  testWidgets('free learner iOS public Journey hides featured packages', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    final intro = _course(
      id: 'public-intro',
      slug: 'public-intro',
      title: 'Public Intro',
      groupPosition: 0,
      courseGroupId: 'series:public',
      familyName: 'Public Family',
      requiredEnrollmentSource: 'intro',
      enrollable: true,
      purchasable: false,
    );
    final premium = _course(
      id: 'premium-public',
      slug: 'premium-public',
      title: 'Public Step 1',
      groupPosition: 1,
      courseGroupId: 'series:public',
      familyName: 'Public Family',
    );
    final featuredPackage = discoverySpecialOfferItem(
      DiscoveryFeedSurface.courseCatalog,
      id: 'vit-magi',
      productTitle: 'Vit Magi',
      formattedPrice: '2500 kr',
      position: 0,
    );

    await _pumpPublicJourney(
      tester,
      appConfig: const AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner',
        iosRuntime: true,
      ),
      journeyItems: [
        discoveryCourseItem(
          DiscoveryFeedSurface.aveliJourney,
          intro,
          position: 0,
        ),
        discoveryCourseItem(
          DiscoveryFeedSurface.aveliJourney,
          premium,
          position: 1,
        ),
      ],
      featuredPackages: discoveryFeedForItems(
        DiscoveryFeedSurface.courseCatalog,
        [featuredPackage],
      ),
    );

    expect(find.text('Public Intro'), findsOneWidget);
    expect(find.text('Public Step 1'), findsOneWidget);
    expect(
      find.byKey(
        const ValueKey<String>('course-catalog-featured-package:vit-magi'),
      ),
      findsNothing,
    );
    expect(find.text('Vit Magi'), findsNothing);
    expect(find.text('2500 kr'), findsNothing);
    expect(find.text('Visa erbjudandet'), findsNothing);
  });

  testWidgets('renders a single intro course without fixed progression slots', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'intro-1',
          slug: 'intro-start',
          title: 'Intro Start',
          groupPosition: 0,
          courseGroupId: 'series:solo',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
          description: 'Backend intro description',
        ),
      ],
    );

    expect(find.text('Intro Start'), findsOneWidget);
    expect(find.text('Backend intro description'), findsOneWidget);
    expect(find.text('Introduktion'), findsOneWidget);
    expect(find.textContaining('saknas'), findsNothing);
    expect(
      find.byKey(const ValueKey('journey-family-row:series:solo')),
      findsNothing,
    );
    expect(find.text('Fler kurser kommer snart.'), findsOneWidget);
    expect(find.text('Steg 1'), findsNothing);
    expect(find.text('Steg 2'), findsNothing);
    expect(find.text('Steg 3'), findsNothing);
  });

  testWidgets('renders catalog intro without reading intro selection state', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'intro-catalog',
          slug: 'intro-catalog',
          title: 'Catalog Intro',
          groupPosition: 0,
          courseGroupId: 'series:catalog-source',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
      ],
      extraOverrides: [
        introSelectionStateProvider.overrideWith((ref) async {
          throw StateError('catalog must not read intro selection');
        }),
      ],
    );

    expect(find.text('Catalog Intro'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('owned catalog courses drop the price and carry the check', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'owned-intro',
          slug: 'owned-intro',
          title: 'Owned Intro',
          groupPosition: 0,
          courseGroupId: 'series:owned',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'owned-step',
          slug: 'owned-step',
          title: 'Owned Step',
          groupPosition: 1,
          courseGroupId: 'series:owned',
          priceCents: 9900,
        ),
        _course(
          id: 'open-step',
          slug: 'open-step',
          title: 'Open Step',
          groupPosition: 2,
          courseGroupId: 'series:owned',
          priceCents: 12900,
        ),
      ],
      extraOverrides: [
        ownedCourseIdsProvider.overrideWith(
          (ref) => {'owned-intro', 'owned-step'},
        ),
      ],
    );

    expect(find.text('Owned Step'), findsOneWidget);
    expect(find.text('99 kr'), findsNothing);
    expect(
      find.byKey(CourseOwnedBadgeOverlay.badgeKeyFor('owned-step')),
      findsOneWidget,
    );
    expect(
      find.byKey(CourseOwnedBadgeOverlay.badgeKeyFor('owned-intro')),
      findsOneWidget,
    );

    expect(find.text('Open Step'), findsOneWidget);
    expect(find.text('129 kr'), findsOneWidget);
    expect(
      find.byKey(CourseOwnedBadgeOverlay.badgeKeyFor('open-step')),
      findsNothing,
    );
  });

  testWidgets('renders intro catalog above premium journey cards', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'premium-step',
          slug: 'premium-step',
          title: 'Premium Step',
          groupPosition: 1,
          courseGroupId: 'series:intro-first',
          priceCents: 9900,
        ),
        _course(
          id: 'intro-first',
          slug: 'intro-first',
          title: 'Intro First',
          groupPosition: 0,
          courseGroupId: 'series:intro-first',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
      ],
    );

    final introTitle = find.text('Intro First');
    final premiumTitle = find.text('Premium Step');
    expect(introTitle, findsOneWidget);
    expect(premiumTitle, findsOneWidget);
    expect(
      tester.getTopLeft(introTitle).dy,
      lessThan(tester.getTopLeft(premiumTitle).dy),
    );
  });

  testWidgets(
    'does not render generic discovery showcase above the catalog journey',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));
      final intro = _course(
        id: 'intro-start',
        slug: 'intro-start',
        title: 'Intro Start',
        groupPosition: 0,
        courseGroupId: 'series:typed',
        requiredEnrollmentSource: 'intro',
        enrollable: true,
        purchasable: false,
      );
      final premium = _course(
        id: 'premium-step',
        slug: 'premium-step',
        title: 'Premium Step',
        groupPosition: 1,
        courseGroupId: 'series:typed',
        priceCents: 9900,
      );

      await _pumpCatalog(tester, courses: [intro, premium]);

      expect(
        find.byKey(const ValueKey<String>('catalog-typed-discovery-section')),
        findsNothing,
      );
      expect(find.text('Se vad andra gillar just nu.'), findsNothing);
      expect(find.text('Intro Start'), findsOneWidget);
      expect(find.text('Premium Step'), findsOneWidget);
      expect(
        tester.getTopLeft(find.text('Intro Start')).dy,
        lessThan(tester.getTopLeft(find.text('Premium Step')).dy),
      );
    },
  );

  testWidgets('renders featured package before Din resa', (tester) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      featuredPackages:
          discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.courseCatalog,
              id: 'offer-alpha',
              productTitle: 'Alpha Paket',
              packageDescription: 'Kort backendstyrd pakettext.',
              position: 0,
            ),
          ]),
      courses: [
        _course(
          id: 'intro-start',
          slug: 'intro-start',
          title: 'Intro Start',
          groupPosition: 0,
          courseGroupId: 'series:featured',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'premium-step',
          slug: 'premium-step',
          title: 'Premium Step',
          groupPosition: 1,
          courseGroupId: 'series:featured',
          priceCents: 9900,
        ),
      ],
    );

    final packageCard = find.byKey(
      const ValueKey<String>('course-catalog-featured-package:offer-alpha'),
    );
    expect(packageCard, findsOneWidget);
    expect(find.text('Alpha Paket'), findsOneWidget);
    expect(find.text('490.00 kr'), findsOneWidget);
    expect(find.text('Kort backendstyrd pakettext.'), findsOneWidget);
    expect(find.text('Visa erbjudandet'), findsOneWidget);
    expect(find.text('Aktuellt paket'), findsNothing);
    expect(find.text('Samlat av Aveli'), findsNothing);
    expect(
      tester.getTopLeft(packageCard).dy,
      lessThan(tester.getTopLeft(find.text('Din resa')).dy),
    );
  });

  testWidgets(
    'The featured package appears beside the start section on wide layouts',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));

      await _pumpCatalog(
        tester,
        featuredPackages:
            discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.courseCatalog,
                id: 'offer-wide',
                productTitle: 'Wide Package',
                imageUrl: null,
                position: 0,
              ),
            ]),
        courses: [
          _course(
            id: 'intro-wide',
            slug: 'intro-wide',
            title: 'Intro Wide',
            groupPosition: 0,
            courseGroupId: 'series:wide',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
          _course(
            id: 'wide-step',
            slug: 'wide-step',
            title: 'Wide Step',
            groupPosition: 1,
            courseGroupId: 'series:wide',
            priceCents: 9900,
          ),
        ],
      );

      final introSection = find.byKey(
        const ValueKey<String>('course-catalog-intro-section'),
      );
      final packagesSection = find.byKey(
        const ValueKey<String>('course-catalog-featured-packages'),
      );
      expect(introSection, findsOneWidget);
      expect(packagesSection, findsOneWidget);
      expect(
        tester.getTopLeft(packagesSection).dx,
        greaterThan(tester.getTopLeft(introSection).dx),
      );
      final introSize = tester.getSize(introSection);
      final packageSize = tester.getSize(packagesSection);
      final combinedWidth = introSize.width + packageSize.width;
      expect(introSize.width / combinedWidth, closeTo(0.7, 0.03));
      expect(packageSize.width / combinedWidth, closeTo(0.3, 0.03));
      expect((introSize.height - packageSize.height).abs(), lessThan(2));
      final packageImage = find.byKey(
        const ValueKey<String>(
          'course-catalog-featured-package-image-frame:offer-wide',
        ),
      );
      expect(packageImage, findsOneWidget);
      expect(tester.getSize(packageImage).height, greaterThan(104));
      expect(tester.getSize(packageImage).height, closeTo(156, 0.1));
      expect(
        (tester.getTopLeft(packagesSection).dy -
                tester.getTopLeft(introSection).dy)
            .abs(),
        lessThan(2),
      );
    },
  );

  testWidgets('The featured package appears below the start section on narrow layouts', (
    tester,
  ) async {
    _setNarrowSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      featuredPackages:
          discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.courseCatalog,
              id: 'offer-narrow',
              productTitle: 'Narrow Package',
              imageUrl: null,
              position: 0,
            ),
          ]),
      courses: [
        _course(
          id: 'intro-narrow',
          slug: 'intro-narrow',
          title: 'Intro Narrow',
          groupPosition: 0,
          courseGroupId: 'series:narrow',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'narrow-step',
          slug: 'narrow-step',
          title: 'Narrow Step',
          groupPosition: 1,
          courseGroupId: 'series:narrow',
          priceCents: 9900,
        ),
      ],
    );

    final introSection = find.byKey(
      const ValueKey<String>('course-catalog-intro-section'),
    );
    final packagesSection = find.byKey(
      const ValueKey<String>('course-catalog-featured-packages'),
    );
    expect(introSection, findsOneWidget);
    expect(packagesSection, findsOneWidget);
    expect(
      tester.getTopLeft(packagesSection).dy,
      greaterThan(tester.getTopLeft(introSection).dy),
    );
    expect(find.text('Specialerbjudande'), findsOneWidget);
    expect(
      tester.getTopLeft(find.text('Specialerbjudande')).dy,
      greaterThan(tester.getTopLeft(find.text('Börja här')).dy),
    );
    expect(
      tester.getTopLeft(packagesSection).dy,
      lessThan(tester.getTopLeft(find.text('Din resa')).dy),
    );
    expect(
      tester.getTopLeft(find.text('Specialerbjudande')).dy,
      lessThan(tester.getTopLeft(find.text('Din resa')).dy),
    );
  });

  testWidgets('renders featured packages in backend order', (tester) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      featuredPackages:
          discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.courseCatalog,
              id: 'offer-zeta',
              productTitle: 'Zeta Package',
              imageUrl: null,
              position: 0,
            ),
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.courseCatalog,
              id: 'offer-alpha',
              productTitle: 'Alpha Package',
              imageUrl: null,
              position: 1,
            ),
          ]),
      courses: [
        _course(
          id: 'intro-order',
          slug: 'intro-order',
          title: 'Intro Order',
          groupPosition: 0,
          courseGroupId: 'series:order',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'order-step',
          slug: 'order-step',
          title: 'Order Step',
          groupPosition: 1,
          courseGroupId: 'series:order',
          priceCents: 9900,
        ),
      ],
    );

    final first = find.byKey(
      const ValueKey<String>('course-catalog-featured-package:offer-zeta'),
    );
    final second = find.byKey(
      const ValueKey<String>('course-catalog-featured-package:offer-alpha'),
    );
    expect(first, findsOneWidget);
    expect(second, findsOneWidget);
    expect(tester.getTopLeft(first).dy, lessThan(tester.getTopLeft(second).dy));
  });

  testWidgets(
    'The course catalog shows all courses and packages to teachers',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));

      await _pumpCatalog(
        tester,
        authState: _teacherAuthState('teacher-1'),
        featuredPackages:
            discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.courseCatalog,
                id: 'offer-teacher-one',
                productTitle: 'Teacher One Package',
                teacherId: 'teacher-1',
                position: 0,
              ),
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.courseCatalog,
                id: 'offer-teacher-two',
                productTitle: 'Teacher Two Package',
                teacherId: 'teacher-2',
                position: 1,
              ),
            ]),
        courses: [
          _course(
            id: 'teacher-two-intro',
            slug: 'teacher-two-intro',
            title: 'Teacher Two Intro',
            teacherId: 'teacher-2',
            groupPosition: 0,
            courseGroupId: 'series:teacher-two',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
          _course(
            id: 'teacher-one-intro',
            slug: 'teacher-one-intro',
            title: 'Teacher One Intro',
            teacherId: 'teacher-1',
            groupPosition: 0,
            courseGroupId: 'series:teacher-one',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
        ],
      );

      expect(find.text('Teacher One Intro'), findsOneWidget);
      expect(find.text('Teacher One Package'), findsOneWidget);
      expect(find.text('Teacher Two Intro'), findsOneWidget);
      expect(find.text('Teacher Two Package'), findsOneWidget);
      expect(
        find.byKey(
          const ValueKey<String>(
            'course-catalog-featured-package:offer-teacher-two',
          ),
        ),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'The course catalog remains populated while the teacher profile loads',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));

      await _pumpCatalog(
        tester,
        authState: _teacherRoleWithoutProfile,
        featuredPackages:
            discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
              discoverySpecialOfferItem(
                DiscoveryFeedSurface.courseCatalog,
                id: 'offer-stale-cache',
                productTitle: 'Stale Cached Package',
                teacherId: 'teacher-1',
                position: 0,
              ),
            ]),
        courses: [
          _course(
            id: 'stale-cached-intro',
            slug: 'stale-cached-intro',
            title: 'Stale Cached Intro',
            groupPosition: 0,
            courseGroupId: 'series:stale-cache',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
        ],
      );

      expect(find.text('Stale Cached Intro'), findsOneWidget);
      expect(find.text('Stale Cached Package'), findsOneWidget);
      expect(find.text('Inga publicerade kurser ännu.'), findsNothing);
    },
  );

  testWidgets('featured package CTA opens the package route', (tester) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    final router = await _pumpCatalogRouter(
      tester,
      featuredPackages:
          discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, [
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.courseCatalog,
              id: 'offer-cta',
              productTitle: 'CTA Package',
              position: 0,
            ),
          ]),
      courses: [
        _course(
          id: 'intro-cta',
          slug: 'intro-cta',
          title: 'Intro CTA',
          groupPosition: 0,
          courseGroupId: 'series:cta',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'cta-step',
          slug: 'cta-step',
          title: 'CTA Step',
          groupPosition: 1,
          courseGroupId: 'series:cta',
          priceCents: 9900,
        ),
      ],
    );
    addTearDown(router.dispose);

    final packageCard = find.byKey(
      const ValueKey<String>('course-catalog-featured-package:offer-cta'),
    );
    final cta = find.descendant(
      of: packageCard,
      matching: find.text('Visa erbjudandet'),
    );
    expect(cta, findsOneWidget);

    await tester.tap(cta);
    await tester.pumpAndSettle();

    expect(find.text('Paket offer-cta'), findsOneWidget);
  });

  testWidgets('catalog package placement has no hard-coded offer or showcase', (
    tester,
  ) async {
    final source = File(
      'lib/features/courses/presentation/course_catalog_page.dart',
    ).readAsStringSync();

    expect(source, isNot(contains('504e6587-4499-5dd5-89f4-97bcf0dbfae8')));
    expect(source, isNot(contains('CoursesShowcaseSection')));
    expect(source, isNot(contains('courses_showcase_section.dart')));
    expect(source, isNot(contains('Aktuellt paket')));
    expect(source, isNot(contains('Samlat av Aveli')));
    expect(source, contains('kBrandTurquoise'));
    expect(source, contains('kBrandLilac'));
  });

  testWidgets('locked intro selection does not hide catalog intro cards', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'locked-visible-intro',
          slug: 'locked-visible-intro',
          title: 'Locked Visible Intro',
          groupPosition: 0,
          courseGroupId: 'series:locked-selection',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
      ],
      extraOverrides: [
        introSelectionStateProvider.overrideWith(
          (ref) async => IntroSelectionStateData(
            selectionLocked: true,
            selectionLockReason: 'incomplete_drip',
            eligibleCourses: const <CourseSummary>[],
          ),
        ),
      ],
    );

    expect(find.text('Locked Visible Intro'), findsOneWidget);
  });

  testWidgets(
    'renders multiple progression courses in canonical group_position order',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));

      await _pumpCatalog(
        tester,
        courses: [
          _course(
            id: 'healing-4',
            slug: 'healing-path-position-4',
            title: 'Healing Path Position 4',
            groupPosition: 4,
            courseGroupId: 'series:healing-path',
            priceCents: 11900,
          ),
          _course(
            id: 'healing-intro',
            slug: 'healing-path-intro',
            title: 'Healing Path Intro',
            groupPosition: 0,
            courseGroupId: 'series:healing-path',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
          ),
          _course(
            id: 'healing-2',
            slug: 'healing-path-position-2',
            title: 'Healing Path Position 2',
            groupPosition: 2,
            courseGroupId: 'series:healing-path',
            priceCents: 10900,
          ),
          _course(
            id: 'healing-1',
            slug: 'healing-path-position-1',
            title: 'Healing Path Position 1',
            groupPosition: 1,
            courseGroupId: 'series:healing-path',
            priceCents: 9900,
          ),
          _course(
            id: 'healing-3',
            slug: 'healing-path-position-3',
            title: 'Healing Path Position 3',
            groupPosition: 3,
            courseGroupId: 'series:healing-path',
            priceCents: 11400,
          ),
        ],
      );

      final familyRow = find.byKey(
        const ValueKey('journey-family-row:series:healing-path'),
      );
      final slot1 = find.byKey(
        const ValueKey('journey-course-slot:series:healing-path:position1'),
      );
      final slot2 = find.byKey(
        const ValueKey('journey-course-slot:series:healing-path:position2'),
      );
      final slot3 = find.byKey(
        const ValueKey('journey-course-slot:series:healing-path:position3'),
      );
      final slot4 = find.byKey(
        const ValueKey('journey-course-slot:series:healing-path:position4'),
      );

      expect(familyRow, findsOneWidget);
      expect(slot1, findsOneWidget);
      expect(slot2, findsOneWidget);
      expect(slot3, findsOneWidget);
      expect(slot4, findsOneWidget);
      expect(find.text('Steg 1'), findsOneWidget);
      expect(find.text('Steg 2'), findsOneWidget);
      expect(find.text('Steg 3'), findsOneWidget);
      expect(find.text('Steg 4'), findsOneWidget);
      expect(find.textContaining('Step'), findsNothing);
      expect(find.text('Steg 1–4 i Familjens riktiga namn.'), findsOneWidget);

      final slot1X = tester.getTopLeft(slot1).dx;
      final slot2X = tester.getTopLeft(slot2).dx;
      final slot3X = tester.getTopLeft(slot3).dx;
      final slot4X = tester.getTopLeft(slot4).dx;
      expect(slot2X, greaterThan(slot1X));
      expect(slot3X, greaterThan(slot2X));
      expect(slot4X, greaterThan(slot3X));
    },
  );

  testWidgets('renders canonical family name instead of intro course title', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    const courseGroupId = 'series:canonical-family';
    const familyName = 'Familjens riktiga namn';
    const introTitle = 'Intro: fel titel som inte ska visas som familj';

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'canonical-intro',
          slug: 'canonical-intro',
          title: introTitle,
          groupPosition: 0,
          courseGroupId: courseGroupId,
          familyName: familyName,
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'canonical-step',
          slug: 'canonical-step',
          title: 'Fortsatt kurs',
          groupPosition: 1,
          courseGroupId: courseGroupId,
          familyName: familyName,
          priceCents: 9900,
        ),
      ],
    );

    final familyRow = find.byKey(
      const ValueKey('journey-family-row:$courseGroupId'),
    );

    expect(familyRow, findsOneWidget);
    expect(
      find.descendant(of: familyRow, matching: find.text(familyName)),
      findsWidgets,
    );
    expect(
      find.descendant(of: familyRow, matching: find.text(introTitle)),
      findsNothing,
    );
  });

  testWidgets(
    'catalog cards keep deterministic description rendering for short long and exact text',
    (tester) async {
      _setLargeSurface(tester);
      addTearDown(() => _resetSurface(tester));

      const compactDescription = 'Kort kursbeskrivning.';
      const longDescription =
          'En lang kursbeskrivning fran backend som ska fa plats i kortets '
          'fasta beskrivningsyta med exakt tva rader och ellips utan att '
          'kortet vaxer eller flyttar kontroller.';
      const exactDescription = 'Forsta raden\nAndra raden';

      await _pumpCatalog(
        tester,
        courses: [
          _course(
            id: 'intro-short',
            slug: 'intro-short',
            title: 'Intro Short',
            groupPosition: 0,
            courseGroupId: 'series:description-contract',
            requiredEnrollmentSource: 'intro',
            enrollable: true,
            purchasable: false,
            description: compactDescription,
          ),
          _course(
            id: 'journey-long',
            slug: 'journey-long',
            title: 'Journey Long',
            groupPosition: 1,
            courseGroupId: 'series:description-contract',
            priceCents: 9900,
            description: longDescription,
          ),
          _course(
            id: 'journey-exact',
            slug: 'journey-exact',
            title: 'Journey Exact',
            groupPosition: 2,
            courseGroupId: 'series:description-contract',
            priceCents: 10900,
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
        expect(descriptionWidget.maxLines, 2);
        expect(descriptionWidget.overflow, TextOverflow.ellipsis);
      }

      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('reordered backend positions win over title or input order', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'reordered-2',
          slug: 'alpha-journey',
          title: 'Alpha Journey',
          groupPosition: 2,
          courseGroupId: 'series:reordered',
          priceCents: 11900,
        ),
        _course(
          id: 'reordered-1',
          slug: 'zen-foundation',
          title: 'Zen Foundation',
          groupPosition: 1,
          courseGroupId: 'series:reordered',
          priceCents: 10900,
        ),
        _course(
          id: 'reordered-intro',
          slug: 'reordered-intro',
          title: 'Reordered Intro',
          groupPosition: 0,
          courseGroupId: 'series:reordered',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
      ],
    );

    final slot1 = find.byKey(
      const ValueKey('journey-course-slot:series:reordered:position1'),
    );
    final slot2 = find.byKey(
      const ValueKey('journey-course-slot:series:reordered:position2'),
    );
    expect(slot1, findsOneWidget);
    expect(slot2, findsOneWidget);

    expect(
      tester.getTopLeft(slot2).dx,
      greaterThan(tester.getTopLeft(slot1).dx),
    );
    expect(
      tester.getTopLeft(find.text('Alpha Journey')).dx,
      greaterThan(tester.getTopLeft(find.text('Zen Foundation')).dx),
    );
  });

  testWidgets('moved courses render under their new family', (tester) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'healing-intro',
          slug: 'healing-intro',
          title: 'Healing Intro',
          groupPosition: 0,
          courseGroupId: 'series:healing-path',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'tarot-intro',
          slug: 'tarot-intro',
          title: 'Tarot Intro',
          groupPosition: 0,
          courseGroupId: 'series:tarot-core',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'tarot-1',
          slug: 'tarot-position-1',
          title: 'Tarot Position 1',
          groupPosition: 1,
          courseGroupId: 'series:tarot-core',
          priceCents: 10900,
        ),
        _course(
          id: 'moved-course',
          slug: 'moved-course',
          title: 'Moved Course',
          groupPosition: 2,
          courseGroupId: 'series:tarot-core',
          priceCents: 11900,
        ),
      ],
    );

    final tarotRow = find.byKey(
      const ValueKey('journey-family-row:series:tarot-core'),
    );
    expect(tarotRow, findsOneWidget);
    expect(
      find.byKey(const ValueKey('journey-family-row:series:healing-path')),
      findsNothing,
    );
    expect(
      find.descendant(of: tarotRow, matching: find.text('Moved Course')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: tarotRow,
        matching: find.byKey(
          const ValueKey('journey-course-slot:series:tarot-core:position2'),
        ),
      ),
      findsOneWidget,
    );
  });

  testWidgets('missing backend family metadata does not render a family band', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'untitled-intro',
          slug: 'untitled-intro',
          title: '',
          groupPosition: 0,
          courseGroupId: 'series:hidden-family-id',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
          includeFamily: false,
        ),
        _course(
          id: 'untitled-step',
          slug: 'untitled-step',
          title: '',
          groupPosition: 1,
          courseGroupId: 'series:hidden-family-id',
          priceCents: 9900,
          includeFamily: false,
        ),
      ],
    );

    expect(
      find.byKey(const ValueKey('journey-family-row:series:hidden-family-id')),
      findsNothing,
    );
    expect(find.text('Course Family'), findsNothing);
    expect(find.text('Steg 1'), findsNothing);
    expect(find.textContaining('series:hidden-family-id'), findsNothing);
  });

  testWidgets('renders premium discovery cover without enrollment state', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'premium-intro',
          slug: 'premium-intro',
          title: 'Premium Intro',
          groupPosition: 0,
          courseGroupId: 'series:premium-course',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'premium-1',
          slug: 'premium-course',
          title: 'Premium Course',
          groupPosition: 1,
          courseGroupId: 'series:premium-course',
          priceCents: 9900,
          coverMediaId: 'media-1',
          cover: const CourseCoverData(
            mediaId: 'media-1',
            state: 'ready',
            resolvedUrl: 'https://cdn.test/catalog-premium-cover.jpg',
          ),
        ),
      ],
    );

    await tester.pump();

    expect(
      find.byWidgetPredicate(
        (widget) =>
            widget is Image &&
            widget.image is NetworkImage &&
            (widget.image as NetworkImage).url ==
                'https://cdn.test/catalog-premium-cover.jpg',
        description:
            'Image.network(https://cdn.test/catalog-premium-cover.jpg)',
      ),
      findsOneWidget,
    );
    final exception = tester.takeException();
    if (exception != null) {
      expect(exception, isA<NetworkImageLoadException>());
    }
  });

  testWidgets('catalog error state hides raw backend or parser text', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          authControllerProvider.overrideWith(
            (ref) => _FakeAuthController(const AuthState()),
          ),
          brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
          uiBackgroundRenderInputProvider.overrideWith(
            (ref, key) => _pendingBackground,
          ),
          coursesProvider.overrideWith(
            (ref) async =>
                throw StateError('Course not found: backend internal text'),
          ),
        ],
        child: const MaterialApp(home: CourseCatalogPage()),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Kurslistan kunde inte visas just nu.'), findsOneWidget);
    expect(find.text('Kunde inte hämta kurser just nu.'), findsNothing);
    expect(find.text('Försök igen om en stund.'), findsOneWidget);
    expect(find.textContaining('StateError'), findsNothing);
    expect(find.textContaining('Course not found'), findsNothing);
    expect(find.textContaining('backend internal'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('free learner iOS catalog hides prices and Aveli-Pro surface', (
    tester,
  ) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      appConfig: const AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner',
        iosRuntime: true,
      ),
      courses: [
        _course(
          id: 'free-intro',
          slug: 'free-intro',
          title: 'Free Intro',
          groupPosition: 0,
          courseGroupId: 'series:free',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'paid-step',
          slug: 'paid-step',
          title: 'Paid Step',
          groupPosition: 1,
          courseGroupId: 'series:free',
          priceCents: 11900,
        ),
      ],
    );

    expect(find.text('Free Intro'), findsOneWidget);
    expect(find.text('Paid Step'), findsOneWidget);
    expect(find.textContaining('119'), findsNothing);
    expect(find.textContaining('kr'), findsNothing);
    expect(find.textContaining('Aveli-Pro'), findsNothing);
    expect(find.textContaining('Ansök'), findsNothing);
  });

  testWidgets('catalog scroll owners are explicit by axis', (tester) async {
    _setLargeSurface(tester);
    addTearDown(() => _resetSurface(tester));

    await _pumpCatalog(
      tester,
      courses: [
        _course(
          id: 'axis-intro',
          slug: 'axis-intro',
          title: 'Axis Intro',
          groupPosition: 0,
          courseGroupId: 'series:axis',
          requiredEnrollmentSource: 'intro',
          enrollable: true,
          purchasable: false,
        ),
        _course(
          id: 'axis-one',
          slug: 'axis-one',
          title: 'Axis One',
          groupPosition: 1,
          courseGroupId: 'series:axis',
          priceCents: 9900,
        ),
        _course(
          id: 'axis-two',
          slug: 'axis-two',
          title: 'Axis Two',
          groupPosition: 2,
          courseGroupId: 'series:axis',
          priceCents: 10900,
        ),
      ],
    );

    final vertical = tester.widget<CustomScrollView>(
      find.byKey(
        const PageStorageKey<String>('course-catalog-vertical-scroll'),
      ),
    );
    expect(vertical.primary, isFalse);
    expect(vertical.scrollDirection, Axis.vertical);
    expect(vertical.physics, isA<AlwaysScrollableScrollPhysics>());

    final introHorizontal = tester.widget<ListView>(
      find.byKey(const ValueKey('journey-intro-horizontal-scroll')),
    );
    expect(introHorizontal.primary, isFalse);
    expect(introHorizontal.scrollDirection, Axis.horizontal);
    expect(introHorizontal.physics, isA<ClampingScrollPhysics>());

    final journeyHorizontal = tester.widget<SingleChildScrollView>(
      find.byKey(
        const ValueKey('journey-family-horizontal-scroll:series:axis'),
      ),
    );
    expect(journeyHorizontal.primary, isFalse);
    expect(journeyHorizontal.scrollDirection, Axis.horizontal);
    expect(journeyHorizontal.physics, isA<ClampingScrollPhysics>());
  });
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(AuthState initial)
    : super(_StubAuthRepository(), AuthHttpObserver()) {
    state = initial;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _StubAuthRepository implements AuthRepository {
  @override
  Future<Profile> completeWelcome() => throw UnimplementedError();

  @override
  Future<Profile> createProfile({required String displayName, String? bio, String? profileNoticeTextVersion}) =>
      throw UnimplementedError();

  @override
  Future<Profile> getCurrentProfile() => throw UnimplementedError();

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
  Future<Profile> login({required String email, required String password}) =>
      throw UnimplementedError();

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => null;

  @override
  Future<Profile> register({required String email, required String password}) =>
      throw UnimplementedError();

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
  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {}

  @override
  Future<void> sendVerificationEmail(String email) async {}

  @override
  Future<void> verifyEmail(String token) async {}
}
