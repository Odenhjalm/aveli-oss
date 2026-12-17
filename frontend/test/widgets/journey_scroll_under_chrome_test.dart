import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_catalog_page.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/presentation/home_dashboard_page.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/features/landing/application/landing_providers.dart'
    as landing;
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/navigation/learner_room_navigation.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show
        TestImageHttpOverrides,
        TestAuthController,
        appShellTestOverrides,
        testProfile;
import '../helpers/discovery_feed_test_utils.dart';
import '../helpers/fake_home_audio_engine.dart';

const _coverUrl = 'https://assets.test/journey-scroll-probe.png';
const _scrollKey = PageStorageKey<String>('public-journey-scroll');
const _toggleKey = ValueKey('home-audio-track-list-toggle');
const _playKey = ValueKey('home-player-play-button');
late List<int> _magentaPng;

void main() {
  late HttpOverrides? previousOverrides;
  setUpAll(() async {
    previousOverrides = HttpOverrides.current;
    HttpOverrides.global = _ImageOverrides();
    final recorder = ui.PictureRecorder();
    Canvas(recorder).drawPaint(Paint()..color = const Color(0xFFFF00FF));
    final picture = recorder.endRecording();
    final image = await picture.toImage(4, 3);
    _magentaPng = (await image.toByteData(
      format: ui.ImageByteFormat.png,
    ))!.buffer.asUint8List();
    image.dispose();
    picture.dispose();
  });
  tearDownAll(() => HttpOverrides.global = previousOverrides);

  for (final (size, insets) in const [
    (Size(390, 844), EdgeInsets.zero),
    (Size(1440, 1000), EdgeInsets.zero),
    (Size(390, 844), EdgeInsets.only(top: 47, bottom: 34)),
  ]) {
    testWidgets(
      'Journey scrolls below usable chrome and preserves audio at ${size.width} inset ${insets.top}',
      (tester) async {
        _setViewport(tester, size, insets);
        final captureKey = GlobalKey();
        final factory = FakeHomeAudioEngineFactory();
        final courses = [
          for (var family = 0; family < 5; family++)
            for (var position = 0; position < 5; position++)
              _course(family, position),
        ];
        final homeCourses = courses.take(5).toList();
        var courseVisits = 0;
        final router = GoRouter(
          initialLocation: RoutePath.home,
          routes: [
            GoRoute(
              path: RoutePath.home,
              name: AppRoute.home,
              builder: (context, state) => const HomeDashboardPage(),
            ),
            GoRoute(
              path: RoutePath.journey,
              name: AppRoute.journey,
              builder: (context, state) =>
                  const CourseCatalogPage.publicJourney(),
            ),
            GoRoute(
              path: RoutePath.course,
              name: AppRoute.course,
              builder: (context, state) =>
                  CoursePage(slug: state.pathParameters['slug']!),
            ),
            GoRoute(
              path: RoutePath.profile,
              name: AppRoute.profile,
              builder: (context, state) =>
                  const Scaffold(body: Text('Profile fixture reached')),
            ),
            GoRoute(
              path: RoutePath.community,
              name: AppRoute.community,
              builder: (context, state) =>
                  const Scaffold(body: Text('Community fixture reached')),
            ),
          ],
        );
        final container = ProviderContainer(
          overrides: [
            ...appShellTestOverrides(),
            authControllerProvider.overrideWith(
              (ref) => _FixtureAuthController(),
            ),
            coursesProvider.overrideWith((ref) async => homeCourses),
            bookingEntryOpenProvider.overrideWith((ref) async => false),
            myCoursesProvider.overrideWith((ref) async => []),
            discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
              (ref) async => discoveryFeedForCourses(
                DiscoveryFeedSurface.home,
                homeCourses,
              ),
            ),
            discoveryFeedProvider(
              DiscoveryFeedSurface.aveliJourney,
            ).overrideWith(
              (ref) async => discoveryFeedForCourses(
                DiscoveryFeedSurface.aveliJourney,
                courses,
              ),
            ),
            courseCatalogFeaturedPackagesProvider.overrideWith(
              (ref) async => discoveryFeedForItems(
                DiscoveryFeedSurface.courseCatalog,
                const [],
              ),
            ),
            landing.popularCoursesProvider.overrideWith(
              (ref) async =>
                  landing.LandingSection<CourseSummary>(items: homeCourses),
            ),
            homeEntryViewProvider.overrideWith(
              (ref) async => HomeEntryViewPayload.empty,
            ),
            homeAudioProvider.overrideWith(_FixtureAudio.new),
            homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
            proDecisionNoticesProvider.overrideWith((ref) async => const []),
            notificationsProvider.overrideWith(
              (ref) async => const NotificationsReadModel(
                showNotificationsBar: false,
                notifications: [],
              ),
            ),
            courseEntryViewProvider.overrideWith((ref, slug) async {
              courseVisits++;
              return _entryView(slug);
            }),
            courseAssessmentsProvider.overrideWith(
              (ref, id) async => throw StateError('No fixture assessments'),
            ),
            ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
            ambientMediaShellRenderBuilderProvider.overrideWithValue(
              (context, state) => const HomeAudioSection(),
            ),
            learnerRoomContainerCanEnterAppProvider.overrideWithValue(true),
            learnerRoomSwipeNavigationEnabledProvider.overrideWithValue(true),
          ],
        );
        addTearDown(container.dispose);
        addTearDown(router.dispose);
        container
            .read(ambientMediaRuntimeControllerProvider.notifier)
            .applyRoutePath(RoutePath.home);
        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: RepaintBoundary(
              key: captureKey,
              child: _Harness(router: router),
            ),
          ),
        );
        await _settleImages(tester);
        await tester.tap(find.byKey(_playKey));
        await _pumpFrames(tester);
        final engine = factory.single;
        engine.emitProgress(const Duration(seconds: 42));
        await tester.pump();

        await tester.tap(find.byIcon(Icons.auto_stories_outlined));
        await _settleImages(tester);
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.journey,
        );
        expect(find.byType(CourseCatalogPage), findsOneWidget);
        _expectAudio(factory, container, engine);
        final main = _mainPosition(tester);
        final originalPlayer = tester.state(find.byType(HomeAudioSection));
        final originalJourney = tester.element(find.byType(CourseCatalogPage));

        for (final expanded in [false, true]) {
          if (expanded) {
            final beforeExpansion = main.pixels;
            await tester.tap(find.byKey(_toggleKey));
            await _pumpFrames(tester);
            expect(_mainPosition(tester), same(main));
            expect(main.pixels, closeTo(beforeExpansion, 0.01));
            final playlist = find.byKey(
              const ValueKey('home-audio-track-list-scroll'),
            );
            final playlistPosition = _position(tester, playlist);
            await tester.drag(playlist, const Offset(0, -100));
            await _pumpFrames(tester);
            expect(playlistPosition.pixels, greaterThan(0));
            expect(main.pixels, closeTo(beforeExpansion, 0.01));
          }
          main.jumpTo(0);
          await _pumpFrames(tester);
          final headerRect = tester.getRect(find.byType(BrandHeader));
          final playerRect = tester.getRect(find.byType(HomeAudioSection));
          final start = tester.getRect(find.text('Börja här'));
          expect(headerRect.top, 0);
          expect(playerRect.top, closeTo(headerRect.bottom + 8, 0.5));
          expect(start.top, greaterThan(playerRect.bottom));
          expect(start.top - playerRect.bottom, lessThan(90));
          expect(start.bottom, lessThan(size.height - insets.bottom));

          final intros = find.byKey(
            const ValueKey('journey-intro-horizontal-scroll'),
          );
          final introPosition = _position(tester, intros);
          await tester.drag(intros, const Offset(-180, 0));
          await _pumpFrames(tester);
          expect(introPosition.pixels, greaterThan(0));
          expect(main.pixels, closeTo(0, 0.01));
          introPosition.jumpTo(0);
          await _pumpFrames(tester);

          final probe = _image(_coverUrl);
          final x = tester.getCenter(find.byKey(_playKey)).dx;
          final probeRect = tester.getRect(probe);
          expect(x, inInclusiveRange(probeRect.left, probeRect.right));
          expect(x, inInclusiveRange(playerRect.left, playerRect.right));
          for (final y in [headerRect.bottom - 6, playerRect.bottom - 5]) {
            await _moveCenterTo(tester, main, probe, y);
            final pixel = (await _pixels(tester, captureKey, [
              Offset(x, y),
            ])).single;
            expect(pixel[0], greaterThan(180));
            expect(pixel[1], lessThan(130));
            expect(pixel[2], greaterThan(180));
            expect(pixel[3], 255);
            expect(tester.getRect(find.byType(BrandHeader)), headerRect);
            expect(tester.getRect(find.byType(HomeAudioSection)), playerRect);
          }
          for (final point in [
            Offset(x, headerRect.bottom - 4),
            Offset(x, (headerRect.bottom + playerRect.top) / 2),
            Offset(x, playerRect.bottom + 5),
          ]) {
            await _moveCenterTo(tester, main, probe, point.dy);
            await tester.tapAt(point);
            await _pumpFrames(tester);
            expect(
              router.routeInformationProvider.value.uri.path,
              RoutePath.journey,
            );
            expect(courseVisits, 0);
          }

          await _moveCenterTo(tester, main, probe, playerRect.bottom + 100);
          final beforeHorizontal = main.pixels;
          final familyRail = find.byKey(
            const ValueKey('journey-family-horizontal-scroll:fixture-0'),
          );
          final familyPosition = _position(tester, familyRail);
          await tester.dragFrom(tester.getCenter(probe), const Offset(-160, 0));
          await _pumpFrames(tester);
          expect(familyPosition.pixels, greaterThan(0));
          expect(main.pixels, closeTo(beforeHorizontal, 0.01));
          familyPosition.jumpTo(0);
          await _pumpFrames(tester);
          await tester.dragFrom(
            Offset(size.width / 2, playerRect.bottom + 100),
            const Offset(0, -80),
          );
          await _pumpFrames(tester);
          expect(main.pixels, greaterThan(beforeHorizontal));
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(originalPlayer),
          );
          _expectAudio(factory, container, engine);

          main.jumpTo(main.maxScrollExtent);
          await _pumpFrames(tester);
          final lastFamily = tester.getRect(
            find.byKey(
              const ValueKey('journey-family-horizontal-scroll:fixture-4'),
            ),
          );
          final familyCard = tester.getRect(
            find.byKey(const ValueKey('journey-family-row:fixture-4')),
          );
          expect(
            familyCard.width,
            closeTo(size.width.clamp(0, 1200) - 32, 0.01),
          );
          expect(lastFamily.bottom, greaterThan(playerRect.bottom));
          expect(
            lastFamily.bottom,
            lessThanOrEqualTo(size.height - insets.bottom - 28),
          );
        }

        await tester.tap(find.byKey(_toggleKey));
        await _pumpFrames(tester);
        final player = tester.getRect(find.byType(HomeAudioSection));
        final probe = _image(_coverUrl);
        final playCenter = tester.getCenter(find.byKey(_playKey));
        await _moveCenterTo(tester, main, probe, playCenter.dy);
        await tester.tap(find.byKey(_playKey));
        await _pumpFrames(tester);
        expect(engine.pauseCalls, 1);
        await tester.tap(find.byKey(_playKey));
        await _pumpFrames(tester);
        expect(engine.playCalls, 2);

        final Offset courseTap;
        if (size.width > 900) {
          await _moveCenterTo(tester, main, probe, player.center.dy);
          courseTap = Offset(tester.getRect(probe).left + 20, player.center.dy);
          expect(courseTap.dx, lessThan(player.left - 8));
          expect((await _pixels(tester, captureKey, [courseTap])).single, [
            255,
            0,
            255,
            255,
          ]);
        } else {
          await _moveCenterTo(tester, main, probe, player.bottom + 60);
          courseTap = tester.getCenter(probe);
        }
        final courseOffset = main.pixels;
        await tester.tapAt(courseTap);
        await _settleImages(tester);
        expect(find.byType(CoursePage), findsOneWidget);
        expect(courseVisits, 1);
        _expectAudio(factory, container, engine, playCalls: 2, pauseCalls: 1);
        await tester.tap(find.byIcon(Icons.arrow_back_rounded));
        await _settleImages(tester);
        expect(
          tester.element(find.byType(CourseCatalogPage)),
          same(originalJourney),
        );
        expect(_mainPosition(tester), same(main));
        expect(main.pixels, closeTo(courseOffset, 0.01));
        _expectAudio(factory, container, engine, playCalls: 2, pauseCalls: 1);

        if (size.width < 600) {
          final menu = tester.getRect(
            find.byKey(const ValueKey('aveli-main-menu-button')),
          );
          final outerTap = Offset(menu.right - 1, menu.center.dy);
          expect(outerTap.dx, greaterThan(size.width - 24));
          await tester.dragFrom(outerTap, const Offset(-160, 0));
          await _pumpFrames(tester);
          expect(
            router.routeInformationProvider.value.uri.path,
            RoutePath.journey,
          );
          final profile = find.byIcon(Icons.person_outline);
          await tester.ensureVisible(profile);
          await tester.tap(profile);
          await _pumpFrames(tester);
          expect(find.text('Profile fixture reached'), findsOneWidget);
          router.goNamed(AppRoute.journey);
          await _settleImages(tester);
          final returnedPlayer = tester.getRect(find.byType(HomeAudioSection));
          final bodyGate = tester.getRect(
            find.byType(LearnerRoomContainer).first,
          );
          await tester.dragFrom(
            Offset(bodyGate.right - 2, returnedPlayer.bottom + 100),
            const Offset(-160, 0),
          );
          await _pumpFrames(tester);
          expect(find.text('Community fixture reached'), findsOneWidget);
          router.goNamed(AppRoute.journey);
          await _settleImages(tester);
        }

        await tester.tap(find.byIcon(Icons.home_outlined));
        await _settleImages(tester);
        expect(find.byType(HomeDashboardPage), findsOneWidget);
        _expectAudio(factory, container, engine, playCalls: 2, pauseCalls: 1);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Journey status transitions remain usable with the room gate enabled',
    (tester) async {
      _setViewport(
        tester,
        const Size(390, 844),
        const EdgeInsets.only(top: 47, bottom: 34),
      );
      var pendingFeed = Completer<DiscoveryFeed>();
      final factory = FakeHomeAudioEngineFactory();
      final router = GoRouter(
        initialLocation: RoutePath.home,
        routes: [
          GoRoute(
            path: RoutePath.home,
            name: AppRoute.home,
            builder: (context, state) => const HomeDashboardPage(),
          ),
          GoRoute(
            path: RoutePath.journey,
            name: AppRoute.journey,
            builder: (context, state) =>
                const CourseCatalogPage.publicJourney(),
          ),
        ],
      );
      final container = ProviderContainer(
        overrides: [
          ...appShellTestOverrides(),
          authControllerProvider.overrideWith(
            (ref) => _FixtureAuthController(),
          ),
          discoveryFeedProvider(
            DiscoveryFeedSurface.aveliJourney,
          ).overrideWith((ref) => pendingFeed.future),
          discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
            (ref) async =>
                discoveryFeedForItems(DiscoveryFeedSurface.home, const []),
          ),
          coursesProvider.overrideWith((ref) async => []),
          bookingEntryOpenProvider.overrideWith((ref) async => false),
          myCoursesProvider.overrideWith((ref) async => []),
          landing.popularCoursesProvider.overrideWith(
            (ref) async =>
                const landing.LandingSection<CourseSummary>(items: []),
          ),
          homeEntryViewProvider.overrideWith(
            (ref) async => HomeEntryViewPayload.empty,
          ),
          homeAudioProvider.overrideWith(_FixtureAudio.new),
          homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
          proDecisionNoticesProvider.overrideWith((ref) async => const []),
          notificationsProvider.overrideWith(
            (ref) async => const NotificationsReadModel(
              showNotificationsBar: false,
              notifications: [],
            ),
          ),
          courseCatalogFeaturedPackagesProvider.overrideWith(
            (ref) async => discoveryFeedForItems(
              DiscoveryFeedSurface.courseCatalog,
              const [],
            ),
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ambientMediaShellRenderBuilderProvider.overrideWithValue(
            (context, state) => const HomeAudioSection(),
          ),
          learnerRoomContainerCanEnterAppProvider.overrideWithValue(true),
          learnerRoomSwipeNavigationEnabledProvider.overrideWithValue(true),
        ],
      );
      addTearDown(container.dispose);
      addTearDown(router.dispose);
      container
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePath(RoutePath.home);
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: _Harness(router: router),
        ),
      );
      await _settleImages(tester);
      await tester.tap(find.byKey(_playKey));
      await _pumpFrames(tester);
      final engine = factory.single;
      engine.emitProgress(const Duration(seconds: 42));
      await tester.pump();
      await tester.tap(find.byIcon(Icons.auto_stories_outlined));
      await _pumpFrames(tester);
      final loading = find.byType(CircularProgressIndicator);
      expect(loading, findsOneWidget);
      expect(tester.takeException(), isNull);
      final header = tester.getRect(find.byType(BrandHeader));
      final originalPlayer = tester.state(find.byType(HomeAudioSection));
      final main = _mainPosition(tester);
      _expectStatusGeometry(tester, loading);
      _expectAudio(factory, container, engine);

      pendingFeed.completeError(StateError('Fixture unavailable'));
      await _pumpFrames(tester);
      final error = find.text('Kurslistan kunde inte visas just nu.');
      expect(error, findsOneWidget);
      _expectStatusGeometry(
        tester,
        find.ancestor(of: error, matching: find.byType(Column)).first,
      );
      expect(tester.state(find.byType(HomeAudioSection)), same(originalPlayer));
      expect(_mainPosition(tester), same(main));
      _expectAudio(factory, container, engine);
      expect(tester.getRect(find.byType(BrandHeader)), header);
      expect(tester.takeException(), isNull);

      pendingFeed = Completer<DiscoveryFeed>();
      container.invalidate(
        discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney),
      );
      pendingFeed.complete(
        discoveryFeedForItems(DiscoveryFeedSurface.aveliJourney, const []),
      );
      await _pumpFrames(tester);
      final empty = find.text('Inga publicerade kurser ännu.');
      expect(empty, findsOneWidget);
      _expectStatusGeometry(
        tester,
        find.ancestor(of: empty, matching: find.byType(Column)).first,
      );
      expect(tester.state(find.byType(HomeAudioSection)), same(originalPlayer));
      expect(_mainPosition(tester), same(main));
      _expectAudio(factory, container, engine);
      expect(tester.getRect(find.byType(BrandHeader)), header);
      expect(tester.takeException(), isNull);

      pendingFeed = Completer<DiscoveryFeed>();
      container.invalidate(
        discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney),
      );
      pendingFeed.complete(
        discoveryFeedForCourses(DiscoveryFeedSurface.aveliJourney, [
          _course(0, 0),
          _course(0, 1),
        ]),
      );
      await _settleImages(tester);
      expect(find.text('Börja här'), findsOneWidget);
      expect(find.text('Din resa'), findsOneWidget);
      expect(tester.getRect(find.byType(BrandHeader)), header);
      expect(tester.state(find.byType(HomeAudioSection)), same(originalPlayer));
      expect(_mainPosition(tester), same(main));
      _expectAudio(factory, container, engine);
      expect(
        tester.getRect(find.text('Börja här')).top,
        greaterThan(header.bottom),
      );
      expect(tester.takeException(), isNull);
    },
  );
}

void _expectStatusGeometry(WidgetTester tester, Finder content) {
  final player = tester.getRect(find.byType(HomeAudioSection));
  final status = tester.getRect(content);
  const safeBottom = 844 - 34;
  expect(status.top, greaterThan(player.bottom));
  expect(status.bottom, lessThanOrEqualTo(safeBottom));
  expect(status.center.dy, closeTo((player.bottom + safeBottom) / 2, 16));
  expect(_mainPosition(tester).maxScrollExtent, closeTo(0, 0.01));
}

ScrollPosition _position(WidgetTester tester, Finder owner) => tester
    .state<ScrollableState>(
      find.descendant(of: owner, matching: find.byType(Scrollable)).first,
    )
    .position;

Future<void> _pumpFrames(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  await tester.pump();
}

CourseSummary _course(int family, int position) {
  final slug = 'journey-$family-$position';
  return CourseSummary(
    id: slug,
    slug: slug,
    title: 'Kurs $family:$position',
    description: 'En kurs i lugn och närvaro.',
    teacher: const CourseTeacherData(userId: 'teacher', displayName: 'Lärare'),
    groupPosition: position,
    courseGroupId: 'fixture-$family',
    family: CourseFamilyData(id: 'fixture-$family', name: 'Familj $family'),
    coverMediaId: family == 0 && position == 1 ? 'cover-$slug' : null,
    cover: family == 0 && position == 1
        ? CourseCoverData(
            mediaId: 'cover-$slug',
            state: 'ready',
            resolvedUrl: _coverUrl,
          )
        : null,
    priceCents: null,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: position == 0 ? 'intro' : 'purchase',
    enrollable: position == 0,
    purchasable: false,
  );
}

ScrollPosition _mainPosition(WidgetTester tester) => tester
    .state<ScrollableState>(
      find
          .descendant(
            of: find.byKey(_scrollKey),
            matching: find.byType(Scrollable),
          )
          .first,
    )
    .position;

Finder _image(String url) => find.byWidgetPredicate((widget) {
  if (widget is! Image) return false;
  final provider = widget.image;
  final source = provider is ResizeImage ? provider.imageProvider : provider;
  return source is NetworkImage && source.url == url;
});

Future<void> _moveCenterTo(
  WidgetTester tester,
  ScrollPosition scroll,
  Finder target,
  double y,
) async {
  final offset = scroll.pixels + tester.getCenter(target).dy - y;
  expect(offset, inInclusiveRange(0, scroll.maxScrollExtent));
  scroll.jumpTo(offset);
  await _pumpFrames(tester);
  expect(tester.getCenter(target).dy, closeTo(y, 0.5));
}

void _expectAudio(
  FakeHomeAudioEngineFactory factory,
  ProviderContainer container,
  FakeHomeAudioEngine engine, {
  int playCalls = 1,
  int pauseCalls = 0,
}) {
  expect(factory.createCount, 1);
  expect(engine.loadedUrls, hasLength(1));
  expect(engine.playCalls, playCalls);
  expect(engine.pauseCalls, pauseCalls);
  expect(engine.disposeCalls, 0);
  expect(engine.currentPosition, const Duration(seconds: 42));
  expect(container.read(homeAudioSessionControllerProvider).isPlaying, isTrue);
}

Future<void> _settleImages(WidgetTester tester) async {
  await tester.pump();
  await tester.pump();
  final images = tester.widgetList<Image>(find.byType(Image)).toList();
  final context = tester.element(find.byType(Scaffold).first);
  await tester.runAsync(() async {
    await Future.wait([
      for (final image in images) precacheImage(image.image, context),
    ]);
  });
  await _pumpFrames(tester);
}

void _setViewport(WidgetTester tester, Size size, EdgeInsets insets) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  tester.view.padding = FakeViewPadding(top: insets.top, bottom: insets.bottom);
  tester.view.viewPadding = FakeViewPadding(
    top: insets.top,
    bottom: insets.bottom,
  );
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(tester.view.resetPadding);
  addTearDown(tester.view.resetViewPadding);
}

Future<List<List<int>>> _pixels(
  WidgetTester tester,
  GlobalKey captureKey,
  List<Offset> points,
) async {
  final boundary =
      captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  return (await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final bytes = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      return [
        for (final point in points)
          [
            for (var c = 0; c < 4; c++)
              bytes.getUint8(
                (point.dy.toInt() * image.width + point.dx.toInt()) * 4 + c,
              ),
          ],
      ];
    } finally {
      image.dispose();
    }
  }))!;
}

class _Harness extends ConsumerWidget {
  const _Harness({required this.router});
  final GoRouter router;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(ambientHomeAudioRuntimeBridgeProvider);
    return MaterialApp.router(
      debugShowCheckedModeBanner: false,
      routerConfig: router,
    );
  }
}

CourseEntryViewData _entryView(String slug) => CourseEntryViewData(
  course: CourseEntryCourseData(
    id: slug,
    slug: slug,
    title: 'Kurs $slug',
    description: 'Kursens innehåll.',
    cover: null,
    requiredEnrollmentSource: 'intro',
    premium: false,
    priceAmountCents: null,
    priceCurrency: null,
    formattedPrice: null,
    sellable: false,
  ),
  lessons: const [],
  access: const CourseEntryAccessData(
    isEnrolled: true,
    isInDrip: false,
    isInAnyIntroDrip: false,
    enrollAllowed: false,
    purchaseAllowed: false,
  ),
  cta: const CourseEntryCtaData(
    type: 'none',
    enabled: false,
    reasonCode: null,
    reasonText: null,
    price: null,
    action: null,
  ),
  textBundles: const [],
  pricing: null,
);

class _FixtureAuthController extends TestAuthController {
  _FixtureAuthController() : super(profile: testProfile());

  @override
  Future<EntryState?> refreshEntryState() async => state.entryState;
}

class _FixtureAudio extends HomeAudioController {
  @override
  Future<HomeAudioState> build() async => HomeAudioState(
    items: [
      for (var i = 0; i < 8; i++)
        HomeAudioFeedItem(
          sourceType: HomeAudioSourceType.directUpload,
          title: 'Stillhet $i',
          teacherId: 'fixture-teacher',
          createdAt: DateTime.utc(2026, 10, 18),
          media: ResolvedMediaData(
            mediaId: 'ambient-$i',
            state: 'ready',
            resolvedUrl: 'https://assets.test/ambient-$i.mp3',
          ),
        ),
    ],
    homeplayerLogo: const HomePlayerLogoSet(
      closed: HomePlayerLogoAsset(
        assetKey: 'homeplayer_logo_closed',
        resolvedUrl: '',
      ),
      open: HomePlayerLogoAsset(
        assetKey: 'homeplayer_logo_open',
        resolvedUrl: '',
      ),
    ),
    textBundle: const HomePlayerTextBundle(),
  );

  @override
  Future<void> refresh({bool silent = false}) async {}
}

class _ImageOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) => _ImageClient();
}

class _ImageClient implements HttpClient {
  @override
  bool autoUncompress = true;
  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _ImageRequest(
    url.toString() == _coverUrl
        ? _magentaPng
        : TestImageHttpOverrides.transparentPng,
  );
  @override
  void close({bool force = false}) {}
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ImageRequest implements HttpClientRequest {
  _ImageRequest(this.bytes);
  final List<int> bytes;
  @override
  Future<HttpClientResponse> close() async => _ImageResponse(bytes);
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ImageResponse extends Stream<List<int>> implements HttpClientResponse {
  _ImageResponse(this.bytes);
  final List<int> bytes;
  @override
  int get statusCode => HttpStatus.ok;
  @override
  int get contentLength => bytes.length;
  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;
  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int>)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) => Stream<List<int>>.value(bytes).listen(
    onData,
    onError: onError,
    onDone: onDone,
    cancelOnError: cancelOnError,
  );
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
