import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/presentation/course_intro_redirect_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

void main() {
  GoRouter buildRouter({
    void Function(String slug)? onCourseOpened,
    VoidCallback? onCatalogOpened,
  }) {
    return GoRouter(
      initialLocation: RoutePath.courseIntroRedirect,
      routes: [
        GoRoute(
          path: RoutePath.landingRoot,
          name: AppRoute.landingRoot,
          builder: (context, state) => const Scaffold(body: Text('Start')),
        ),
        GoRoute(
          path: RoutePath.courseIntroRedirect,
          name: AppRoute.courseIntroRedirect,
          builder: (context, state) => const CourseIntroSelectionPage(),
        ),
        GoRoute(
          path: RoutePath.courseCatalog,
          name: AppRoute.courseCatalog,
          builder: (context, state) {
            onCatalogOpened?.call();
            return const Scaffold(body: Text('Katalogen'));
          },
        ),
        GoRoute(
          path: RoutePath.course,
          name: AppRoute.course,
          builder: (context, state) {
            final slug = state.pathParameters['slug']!;
            onCourseOpened?.call(slug);
            return Scaffold(body: Text('Kurs $slug'));
          },
        ),
      ],
    );
  }

  Future<void> pumpPage(
    WidgetTester tester, {
    required GoRouter router,
    required IntroSelectionStateData selectionState,
  }) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          introSelectionStateProvider.overrideWith(
            (ref) async => selectionState,
          ),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
  }

  const eligibleCourse = CourseSummary(
    id: 'course-1',
    slug: 'forsta-kursen',
    title: 'Första kursen',
    description: 'Första berättigade kursen i slug-ordning',
    teacher: CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: 0,
    courseGroupId: 'group-1',
    coverMediaId: null,
    cover: null,
    priceCents: null,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: 'intro',
    enrollable: true,
    purchasable: false,
  );

  testWidgets('The choice dialog opens the catalog without preselecting a course', (tester) async {
    var catalogOpened = false;
    String? autoOpenedSlug;
    final router = buildRouter(
      onCatalogOpened: () => catalogOpened = true,
      onCourseOpened: (slug) => autoOpenedSlug = slug,
    );
    addTearDown(router.dispose);

    await pumpPage(
      tester,
      router: router,
      selectionState: const IntroSelectionStateData(
        selectionLocked: false,
        selectionLockReason: null,
        eligibleCourses: <CourseSummary>[eligibleCourse],
      ),
    );

    expect(autoOpenedSlug, isNull);
    expect(find.text('Välj en ny introduktionskurs'), findsOneWidget);

    await tester.tap(find.text('Öppna kurskatalogen'));
    await tester.pumpAndSettle();

    expect(catalogOpened, isTrue);
    expect(autoOpenedSlug, isNull);
    expect(find.text('Katalogen'), findsOneWidget);
  });

  testWidgets('The dialog names the active course and its latest date and allows resuming', (tester) async {
    String? openedSlug;
    final router = buildRouter(onCourseOpened: (slug) => openedSlug = slug);
    addTearDown(router.dispose);

    await pumpPage(
      tester,
      router: router,
      selectionState: IntroSelectionStateData(
        selectionLocked: true,
        selectionLockReason: 'incomplete_drip',
        eligibleCourses: const <CourseSummary>[],
        activeIntroCourse: IntroSelectionActiveCourseData(
          courseSlug: 'pagaende-kursen',
          courseTitle: 'Pågående kursen',
          selectionAvailableAt: DateTime.utc(2026, 8, 24, 12),
        ),
      ),
    );

    expect(
      find.text('Du har redan börjat en introduktionskurs'),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'Du har redan börjat introduktionskursen Pågående kursen.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('senast den 24 augusti 2026'), findsOneWidget);

    await tester.ensureVisible(find.text('Fortsätt kursen'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Fortsätt kursen'));
    await tester.pumpAndSettle();

    expect(openedSlug, 'pagaende-kursen');
  });

  testWidgets('A missing projection explains the lock without inventing a date', (
    tester,
  ) async {
    final router = buildRouter();
    addTearDown(router.dispose);

    await pumpPage(
      tester,
      router: router,
      selectionState: const IntroSelectionStateData(
        selectionLocked: true,
        selectionLockReason: 'incomplete_drip',
        eligibleCourses: <CourseSummary>[],
      ),
    );

    expect(
      find.text('Du har redan börjat en introduktionskurs'),
      findsOneWidget,
    );
    expect(find.textContaining('senast den'), findsNothing);
    expect(find.text('Till startsidan'), findsOneWidget);
  });

  testWidgets('Legacy per-teacher fields cannot change the global choice dialog', (
    tester,
  ) async {
    var catalogOpened = false;
    final router = buildRouter(onCatalogOpened: () => catalogOpened = true);
    addTearDown(router.dispose);

    await pumpPage(
      tester,
      router: router,
      selectionState: IntroSelectionStateData(
        selectionLocked: false,
        selectionLockReason: null,
        eligibleCourses: <CourseSummary>[eligibleCourse],
        blockedTeacherIds: const <String>['teacher-a'],
      ),
    );

    expect(find.text('Välj en ny introduktionskurs'), findsOneWidget);
    expect(
      find.text(
        'Du väljer själv vilken introduktionskurs du vill gå. '
        'I katalogen ser du alla som är öppna för dig.',
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('Hos en lärare har du redan en kurs igång'),
      findsNothing,
    );
    await tester.tap(find.text('Öppna kurskatalogen'));
    await tester.pumpAndSettle();
    expect(catalogOpened, isTrue);
    expect(find.text('Katalogen'), findsOneWidget);
  });

  testWidgets('An empty selection produces an explanation and keeps the current page open', (
    tester,
  ) async {
    final router = buildRouter();
    addTearDown(router.dispose);

    await pumpPage(
      tester,
      router: router,
      selectionState: const IntroSelectionStateData(
        selectionLocked: false,
        selectionLockReason: null,
        eligibleCourses: <CourseSummary>[],
      ),
    );

    expect(find.text('Start'), findsNothing);
    expect(
      find.text('Ingen ny introduktionskurs att välja just nu'),
      findsOneWidget,
    );

    await tester.tap(find.text('Till startsidan'));
    await tester.pumpAndSettle();

    expect(find.text('Start'), findsOneWidget);
  });
}
