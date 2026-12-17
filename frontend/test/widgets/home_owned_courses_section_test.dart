import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/home/widgets/home_owned_courses_section.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';

CourseSummary _course({
  required String id,
  required String title,
  String? slug,
  int groupPosition = 1,
  String? familyName = 'Aveli Serien',
  int? priceCents = 99000,
}) {
  final family = familyName == null
      ? null
      : CourseFamilyData(id: 'family:$familyName', name: familyName);
  return CourseSummary(
    id: id,
    slug: slug ?? id,
    title: title,
    description: 'Backendstyrd beskrivning.',
    teacher: const CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: groupPosition,
    courseGroupId: family?.id ?? 'family:none',
    family: family,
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

Future<void> _pumpSection(
  WidgetTester tester, {
  required List<Override> overrides,
  double hostWidth = 1000,
}) async {
  final router = GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => Scaffold(
          body: Center(
            child: SizedBox(
              width: hostWidth,
              child: const SingleChildScrollView(
                child: HomeOwnedCoursesSection(),
              ),
            ),
          ),
        ),
      ),
      GoRoute(
        path: '/course/:slug',
        name: AppRoute.course,
        builder: (context, state) => Text(
          'Course ${state.pathParameters['slug']}',
          key: const ValueKey('course-route'),
        ),
      ),
    ],
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [...appShellTestOverrides(), ...overrides],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

Override _signedIn() => authControllerProvider.overrideWith(
  (ref) => TestAuthController(profile: testProfile()),
);

Override _anonymous() => authControllerProvider.overrideWith(
  (ref) => TestAuthController(
    profile: null,
    entryState: null,
    hasStoredToken: false,
  ),
);

void main() {
  testWidgets('renders one owned tile per course in family order', (
    tester,
  ) async {
    await _pumpSection(
      tester,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith(
          (ref) async => [
            _course(id: 'zen-2', title: 'Zen Steg 2', groupPosition: 2),
            _course(
              id: 'aurora-1',
              title: 'Aurora Steg 1',
              groupPosition: 1,
              familyName: 'Aurora',
            ),
            _course(id: 'zen-1', title: 'Zen Steg 1', groupPosition: 1),
            _course(
              id: 'loose',
              title: 'Utan familj',
              groupPosition: 3,
              familyName: null,
            ),
          ],
        ),
      ],
    );

    expect(find.byKey(HomeOwnedCoursesSection.sectionKey), findsOneWidget);
    expect(find.text('Mina kurser'), findsOneWidget);
    expect(find.byKey(HomeOwnedCoursesSection.railKey), findsOneWidget);

    for (final id in const ['zen-2', 'aurora-1', 'zen-1', 'loose']) {
      expect(
        find.byKey(HomeOwnedCoursesSection.tileKeyFor(id)),
        findsOneWidget,
      );
      expect(
        find.byKey(CourseOwnedBadgeOverlay.badgeKeyFor(id)),
        findsOneWidget,
      );
    }
    expect(find.textContaining(' kr'), findsNothing);
    expect(find.text('Öppna'), findsNWidgets(4));

    double left(String id) => tester
        .getTopLeft(find.byKey(HomeOwnedCoursesSection.tileKeyFor(id)))
        .dx;
    expect(left('aurora-1'), lessThan(left('zen-1')));
    expect(left('zen-1'), lessThan(left('zen-2')));
    expect(left('zen-2'), lessThan(left('loose')));
  });

  testWidgets('stays hidden for an anonymous session', (tester) async {
    await _pumpSection(
      tester,
      overrides: [
        _anonymous(),
        myCoursesProvider.overrideWith(
          (ref) async => [_course(id: 'zen-1', title: 'Zen Steg 1')],
        ),
      ],
    );

    expect(find.byKey(HomeOwnedCoursesSection.sectionKey), findsNothing);
    expect(find.text('Mina kurser'), findsNothing);
  });

  testWidgets('stays hidden while loading, after a failure and when empty', (
    tester,
  ) async {
    await _pumpSection(
      tester,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith((ref) async => throw StateError('boom')),
      ],
    );
    expect(find.byKey(HomeOwnedCoursesSection.sectionKey), findsNothing);
    expect(tester.takeException(), isNull);

    await _pumpSection(
      tester,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith((ref) async => const <CourseSummary>[]),
      ],
    );
    expect(find.byKey(HomeOwnedCoursesSection.sectionKey), findsNothing);

    await _pumpSection(
      tester,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith(
          (ref) async => [_course(id: 'no-slug', title: 'Utan slug', slug: '')],
        ),
      ],
    );
    expect(find.byKey(HomeOwnedCoursesSection.sectionKey), findsNothing);
  });

  testWidgets('tapping a tile opens the course', (tester) async {
    await _pumpSection(
      tester,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith(
          (ref) async => [_course(id: 'zen-1', title: 'Zen Steg 1')],
        ),
      ],
    );

    await tester.tap(find.byKey(HomeOwnedCoursesSection.tileKeyFor('zen-1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    expect(find.byKey(const ValueKey('course-route')), findsOneWidget);
    expect(find.text('Course zen-1'), findsOneWidget);
  });

  testWidgets('a narrow rail shows the pulsing arrow towards more courses', (
    tester,
  ) async {
    await _pumpSection(
      tester,
      hostWidth: 360,
      overrides: [
        _signedIn(),
        myCoursesProvider.overrideWith(
          (ref) async => [
            _course(id: 'zen-1', title: 'Zen Steg 1', groupPosition: 1),
            _course(id: 'zen-2', title: 'Zen Steg 2', groupPosition: 2),
            _course(id: 'zen-3', title: 'Zen Steg 3', groupPosition: 3),
          ],
        ),
      ],
    );

    final rail = find.byKey(HomeOwnedCoursesSection.railKey);
    expect(
      find.descendant(
        of: find.byKey(HomeOwnedCoursesSection.sectionKey),
        matching: find.byKey(HorizontalScrollHint.forwardKey),
      ),
      findsOneWidget,
    );
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsNothing);

    await tester.drag(rail, const Offset(-2000, 0));
    await tester.pump();

    expect(find.byKey(HorizontalScrollHint.forwardKey), findsNothing);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsOneWidget);
  });
}
