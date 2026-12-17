import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_catalog_page.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/widgets/home_classrooms_section.dart';
import 'package:aveli/features/home/widgets/home_owned_courses_section.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';
import '../helpers/discovery_feed_test_utils.dart';


const _phone = Size(390, 2400);
const _desktop = Size(1440, 2400);

CourseSummary _course({
  required String id,
  required String title,
  required int groupPosition,
  String family = 'Vit magi',
  bool withFamily = true,
  int? priceCents,
  String? description = 'Backendstyrd beskrivning.',
}) {
  final groupId = 'family:$family';
  return CourseSummary(
    id: id,
    slug: id,
    title: title,
    description: description,
    teacher: const CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: groupPosition,
    courseGroupId: groupId,
    family: withFamily ? CourseFamilyData(id: groupId, name: family) : null,
    coverMediaId: null,
    cover: null,
    priceCents: priceCents,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: groupPosition == 0 ? 'intro' : 'purchase',
    enrollable: groupPosition == 0,
    purchasable: groupPosition != 0,
  );
}

void _setSurface(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Override _anonymous() => authControllerProvider.overrideWith(
  (ref) => TestAuthController(
    profile: null,
    entryState: null,
    hasStoredToken: false,
  ),
);

Override _signedIn() => authControllerProvider.overrideWith(
  (ref) => TestAuthController(profile: testProfile()),
);

Future<void> _pumpJourneySection(
  WidgetTester tester, {
  required String section,
  required Size size,
  List<CourseSummary> courses = const <CourseSummary>[],
  List<DiscoverySpecialOfferItem> offers = const <DiscoverySpecialOfferItem>[],
}) async {
  _setSurface(tester, size);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellTestOverrides(),
        _anonymous(),
        discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney).overrideWith(
          (ref) async => discoveryFeedForCourses(
            DiscoveryFeedSurface.aveliJourney,
            courses,
          ),
        ),
        courseCatalogFeaturedPackagesProvider.overrideWith(
          (ref) async =>
              discoveryFeedForItems(DiscoveryFeedSurface.courseCatalog, offers),
        ),
      ],
      child: MaterialApp(
        home: CourseCatalogPage.publicJourney(initialSection: section),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
}

Future<void> _pumpHomeSection(
  WidgetTester tester, {
  required Size size,
  required Widget section,
  List<Override> overrides = const <Override>[],
}) async {
  _setSurface(tester, size);
  final router = GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => Scaffold(
          body: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: section,
          ),
        ),
      ),
      GoRoute(
        path: '/course/:slug',
        name: AppRoute.course,
        builder: (context, state) =>
            Text('Kurs ${state.pathParameters['slug']}'),
      ),
      GoRoute(
        path: '/classrooms/:classroomId',
        name: AppRoute.classroom,
        builder: (context, state) =>
            Text('Rum ${state.pathParameters['classroomId']}'),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [...appShellTestOverrides(), ...overrides],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

HomeEntryClassroom _classroom(
  String id,
  String title, {
  int orderIndex = 0,
  String actionType = 'open_classroom',
}) {
  return HomeEntryClassroom(
    classroomId: id,
    courseGroupId: 'family-$id',
    title: title,
    visibility: 'visible',
    orderIndex: orderIndex,
    authorizedCourseCount: 1,
    notificationIndicator: const HomeEntryClassroomNotificationIndicator(
      state: 'none',
      count: 0,
      reasonCode: 'notification_indicator_none',
    ),
    joinPresence: null,
    action: HomeEntryClassroomAction(
      type: actionType,
      classroomId: id,
      route: '/classrooms/$id',
    ),
  );
}

List<CourseSummary> _educations() => [
  _course(id: 'vm-0', title: 'Vit magi intro', groupPosition: 0),
  _course(
    id: 'vm-1',
    title: 'Vit magiker steg 1 av 2',
    groupPosition: 1,
    priceCents: 149900,
  ),
  _course(
    id: 'vm-2',
    title: 'Vit magiker Master steg 2 av 2',
    groupPosition: 2,
    priceCents: 149900,
  ),
  _course(
    id: 'med-0',
    title: 'Meditation intro',
    groupPosition: 0,
    family: 'Meditation',
  ),
  _course(
    id: 'med-1',
    title: 'Meditationscoach steg 1 av 3',
    groupPosition: 1,
    family: 'Meditation',
    priceCents: 98000,
  ),
  _course(
    id: 'med-2',
    title: 'Meditationscoach steg 2 av 3',
    groupPosition: 2,
    family: 'Meditation',
    priceCents: 149900,
  ),
  _course(
    id: 'med-3',
    title: 'Diplomerad Meditationscoach steg 3 av 3',
    groupPosition: 3,
    family: 'Meditation',
    priceCents: 249900,
  ),
];

Finder _slot(String family, int position) => find.byKey(
  ValueKey('journey-course-slot:family:$family:position$position'),
);

void main() {
  group('Utbildningar', () {
    testWidgets('a phone stacks the steps instead of pushing them off screen', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'education',
        size: _phone,
        courses: _educations(),
      );

      expect(
        find.byKey(const ValueKey('journey-family-stacked:family:Meditation')),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey('journey-family-horizontal-scroll:family:Meditation'),
        ),
        findsNothing,
      );
      expect(find.byType(HorizontalScrollHint), findsNothing);

      final first = tester.getRect(_slot('Meditation', 1));
      final second = tester.getRect(_slot('Meditation', 2));
      final third = tester.getRect(_slot('Meditation', 3));
      for (final rect in [first, second, third]) {
        expect(rect.left, greaterThanOrEqualTo(0));
        expect(rect.right, lessThanOrEqualTo(_phone.width));
      }
      expect(second.top, greaterThan(first.bottom));
      expect(third.top, greaterThan(second.bottom));
      expect(find.byIcon(Icons.arrow_downward_rounded), findsNWidgets(3));
      expect(tester.takeException(), isNull);
    });

    testWidgets('a phone narrower than the rail card still fits the step', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'education',
        size: const Size(320, 2400),
        courses: _educations(),
      );

      final rect = tester.getRect(_slot('Vit magi', 1));
      expect(rect.left, greaterThanOrEqualTo(0));
      expect(rect.right, lessThanOrEqualTo(320));
      expect(tester.takeException(), isNull);
    });

    testWidgets('a wide screen gives every family the same band', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'education',
        size: _desktop,
        courses: _educations(),
      );

      final twoSteps = tester.getRect(
        find.byKey(const ValueKey('journey-family-row:family:Vit magi')),
      );
      final threeSteps = tester.getRect(
        find.byKey(const ValueKey('journey-family-row:family:Meditation')),
      );
      expect(twoSteps.left, threeSteps.left);
      expect(twoSteps.width, threeSteps.width);
      expect(twoSteps.width, closeTo(1200 - 32, 0.01));
      expect(
        tester.getRect(_slot('Meditation', 2)).top,
        tester.getRect(_slot('Meditation', 1)).top,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('labels are Swedish and the price reads like the backend’s', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'education',
        size: _desktop,
        courses: _educations(),
      );

      expect(find.text('Steg 1'), findsNWidgets(2));
      expect(find.text('Steg 3'), findsOneWidget);
      expect(find.text('Steg 1–3 i Meditation.'), findsOneWidget);
      expect(find.textContaining('Step'), findsNothing);
      expect(find.text('1 499 kr'), findsNWidgets(3));
      expect(find.text('980 kr'), findsOneWidget);
      expect(find.textContaining('.00 kr'), findsNothing);
    });

    for (final size in [_phone, _desktop]) {
      testWidgets('the page names itself exactly once at ${size.width}', (
        tester,
      ) async {
        await _pumpJourneySection(
          tester,
          section: 'education',
          size: size,
          courses: _educations(),
        );
        expect(find.text('Utbildningar'), findsOneWidget);
      });
    }
  });

  group('Introkurserna', () {
    final intros = [
      _course(
        id: 'i-1',
        title: 'Inblick i hur du talar med djuren!',
        groupPosition: 0,
        family: 'Djur',
      ),
      _course(
        id: 'i-2',
        title: 'Låt magin leva inom dig',
        groupPosition: 0,
        family: 'Magi',
      ),
      _course(
        id: 'i-3',
        title: 'Tecken från änglarna!',
        groupPosition: 0,
        family: 'Änglar',
      ),
      _course(
        id: 'i-4',
        title: 'Manifestera ditt drömliv',
        groupPosition: 0,
        family: 'Manifestera',
      ),
      _course(
        id: 'i-5',
        title: 'Meditationens grunder',
        groupPosition: 0,
        family: 'Meditation',
      ),
    ];

    Finder card(String id) => find.byKey(ValueKey('journey-intro-card:$id'));

    testWidgets('a phone lists the courses with their whole titles', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'intro',
        size: _phone,
        courses: intros,
      );

      for (final course in intros) {
        final paragraph = tester.renderObject<RenderParagraph>(
          find.text(course.title),
        );
        expect(
          paragraph.didExceedMaxLines,
          isFalse,
          reason: '${course.title} is cut',
        );
      }
      final first = tester.getRect(card('i-1'));
      final second = tester.getRect(card('i-2'));
      expect(first.width, closeTo(_phone.width - 32, 0.01));
      expect(second.top, greaterThan(first.bottom));
      expect(find.text('Introduktion'), findsNothing);
      expect(find.byType(HorizontalScrollHint), findsNothing);
      expect(find.text('Introkurserna'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a wide screen lays them out as a grid of even rows', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'intro',
        size: _desktop,
        courses: intros,
      );

      final rects = [
        for (final course in intros) tester.getRect(card(course.id)),
      ];
      for (final rect in rects.take(4)) {
        expect(rect.top, rects.first.top);
        expect(rect.height, rects.first.height);
        expect(rect.width, closeTo(rects.first.width, 0.01));
      }
      expect(rects[4].top, greaterThan(rects.first.bottom));
      expect(rects[4].left, rects.first.left);
      expect(find.text('Introkurserna'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('Erbjudanden i Aveli', () {
    final offer = discoverySpecialOfferItem(
      DiscoveryFeedSurface.courseCatalog,
      id: 'coach',
      productTitle: 'Utbilda dig medialt till Spirituell coach',
      formattedPrice: '3990 kr',
      position: 0,
    );
    const frame = ValueKey<String>(
      'course-catalog-featured-package-image-frame:coach',
    );

    testWidgets('a wide screen shows the whole image beside the text', (
      tester,
    ) async {
      await _pumpJourneySection(
        tester,
        section: 'offers',
        size: _desktop,
        offers: [offer],
      );

      final image = tester.getRect(find.byKey(frame));
      final title = tester.getRect(
        find.text('Utbilda dig medialt till Spirituell coach'),
      );
      expect(image.width / image.height, closeTo(1.6, 0.01));
      expect(image.right, lessThan(title.left));
      expect(image.width, greaterThan(400));
      expect(find.text('3990 kr'), findsOneWidget);
      expect(find.text('Visa erbjudandet'), findsOneWidget);
      expect(find.text('Erbjudanden i Aveli'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a phone shows the whole image above the text', (tester) async {
      await _pumpJourneySection(
        tester,
        section: 'offers',
        size: _phone,
        offers: [offer],
      );

      final image = tester.getRect(find.byKey(frame));
      final title = tester.getRect(
        find.text('Utbilda dig medialt till Spirituell coach'),
      );
      expect(image.width / image.height, closeTo(1.6, 0.01));
      expect(image.width, closeTo(_phone.width - 32 - 24, 0.01));
      expect(image.bottom, lessThan(title.top));
      expect(tester.takeException(), isNull);
    });

    testWidgets('tapping the card opens the offer', (tester) async {
      _setSurface(tester, _phone);
      final router = GoRouter(
        initialLocation: '/journey',
        routes: [
          GoRoute(
            path: '/journey',
            builder: (context, state) =>
                const CourseCatalogPage.publicJourney(initialSection: 'offers'),
          ),
          GoRoute(
            path: '/offers/:id',
            name: AppRoute.specialOffer,
            builder: (context, state) =>
                Text('Paket ${state.pathParameters['id']}'),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...appShellTestOverrides(),
            _anonymous(),
            courseCatalogFeaturedPackagesProvider.overrideWith(
              (ref) async => discoveryFeedForItems(
                DiscoveryFeedSurface.courseCatalog,
                [offer],
              ),
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));

      await tester.tap(find.text('Visa erbjudandet'));
      await tester.pumpAndSettle();
      expect(find.text('Paket coach'), findsOneWidget);
    });
  });

  group('My courses', () {
    final owned = [
      _course(
        id: 'zen-2',
        title: 'Zen fördjupning',
        groupPosition: 2,
        family: 'Zen',
      ),
      _course(
        id: 'aurora-1',
        title: 'Aurora grund',
        groupPosition: 1,
        family: 'Aurora',
      ),
      _course(id: 'zen-1', title: 'Zen grund', groupPosition: 1, family: 'Zen'),
      _course(id: 'zen-0', title: 'Zen intro', groupPosition: 0, family: 'Zen'),
      _course(
        id: 'loose',
        title: 'Fristående kurs',
        groupPosition: 3,
        withFamily: false,
      ),
    ];

    Future<void> pump(WidgetTester tester, Size size) => _pumpHomeSection(
      tester,
      size: size,
      section: const HomeOwnedCoursesSection(focused: true),
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith((ref) async => owned),
      ],
    );

    Rect tile(WidgetTester tester, String id) =>
        tester.getRect(find.byKey(HomeOwnedCoursesSection.tileKeyFor(id)));

    testWidgets('the page is a grid grouped by education, not a rail', (
      tester,
    ) async {
      await pump(tester, _desktop);

      expect(find.byKey(HomeOwnedCoursesSection.railKey), findsNothing);
      expect(find.byType(HorizontalScrollHint), findsNothing);
      expect(find.text('Mina kurser'), findsOneWidget);

      final aurora = tester.getRect(
        find.byKey(const ValueKey('home-owned-courses-family:Aurora')),
      );
      final zen = tester.getRect(
        find.byKey(const ValueKey('home-owned-courses-family:Zen')),
      );
      expect(aurora.top, lessThan(zen.top));
      expect(tile(tester, 'aurora-1').top, greaterThan(aurora.bottom));
      expect(tile(tester, 'aurora-1').bottom, lessThan(zen.top));

      final intro = tile(tester, 'zen-0');
      final step1 = tile(tester, 'zen-1');
      final step2 = tile(tester, 'zen-2');
      expect(intro.top, step1.top);
      expect(step1.top, step2.top);
      expect(intro.height, step2.height);
      expect(intro.left, lessThan(step1.left));
      expect(step1.left, lessThan(step2.left));

      expect(find.text('Introduktion'), findsOneWidget);
      expect(find.text('Steg 1'), findsNWidgets(2));
      expect(find.text('Steg 2'), findsOneWidget);
      expect(find.text('Aveli Teacher'), findsOneWidget);
      expect(tile(tester, 'loose').top, greaterThan(step2.bottom));
      expect(find.text('Öppna'), findsNWidgets(5));
      expect(tester.takeException(), isNull);
    });

    testWidgets('a phone lists the courses one under another', (tester) async {
      await pump(tester, _phone);

      final intro = tile(tester, 'zen-0');
      final step1 = tile(tester, 'zen-1');
      expect(intro.width, closeTo(_phone.width - 32, 0.01));
      expect(step1.top, greaterThan(intro.bottom));
      expect(find.byKey(HomeOwnedCoursesSection.railKey), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('a course opens from its card', (tester) async {
      await pump(tester, _phone);

      await tester.tap(find.byKey(HomeOwnedCoursesSection.tileKeyFor('zen-1')));
      await tester.pumpAndSettle();
      expect(find.text('Kurs zen-1'), findsOneWidget);
    });
  });

  group('Klassrum', () {
    final rooms = [
      for (var index = 0; index < 8; index += 1)
        _classroom('room-$index', 'Klassrum nummer $index', orderIndex: index),
      _classroom(
        'closed',
        'Stängt rum',
        orderIndex: 8,
        actionType: 'unavailable',
      ),
    ];

    Future<void> pump(WidgetTester tester, Size size) => _pumpHomeSection(
      tester,
      size: size,
      section: HomeClassroomsSection(classrooms: rooms, focused: true),
    );

    testWidgets('the page lists every room with nothing to unfold', (
      tester,
    ) async {
      await pump(tester, _phone);

      expect(
        find.byKey(const ValueKey<String>('home-classrooms-toggle')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('home-classrooms-expand-affordance')),
        findsNothing,
      );
      for (var index = 0; index < 8; index += 1) {
        expect(find.text('Klassrum nummer $index'), findsOneWidget);
      }
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('home-classrooms-surface')),
          matching: find.byType(Scrollable),
        ),
        findsNothing,
      );
      expect(find.text('Klassrum'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('rows read from the left and end in a chevron when openable', (
      tester,
    ) async {
      await pump(tester, _desktop);

      final row = tester.getRect(
        find.byKey(const ValueKey<String>('home-classroom-card-room-0')),
      );
      final title = tester.getRect(find.text('Klassrum nummer 0'));
      expect(row.width, 720);
      expect(title.left, closeTo(row.left + 18, 0.01));
      expect(find.byIcon(Icons.chevron_right_rounded), findsNWidgets(8));
      expect(tester.takeException(), isNull);
    });

    testWidgets('a room opens from its row', (tester) async {
      await pump(tester, _phone);

      await tester.tap(
        find.byKey(const ValueKey<String>('home-classroom-card-room-3')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Rum room-3'), findsOneWidget);
    });
  });
}
