import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/presentation/course_page.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestAuthController, testProfile;

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets(
    'direct lesson route fetches the canonical lesson view endpoint',
    (tester) async {
      final harness = _LessonHttpHarness();
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      expect(
        harness.requestsFor('/courses/lessons/lesson-2').map((r) => r.method),
        ['GET'],
      );
      expect(
        harness.requestsFor('/courses/lessons/lesson-2/complete'),
        isEmpty,
      );
      expect(
        find.textContaining('Body for lesson-2', findRichText: true),
        findsOneWidget,
      );
      expect(
        router.routerDelegate.currentConfiguration.uri.path,
        '/lesson/lesson-2',
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
    },
  );

  testWidgets(
    'canonical completion check survives reload and a new provider session',
    (tester) async {
      final harness = _LessonHttpHarness();
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
      );
      const checkKey = ValueKey<String>('lesson-completed-check');

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();
      expect(find.byKey(checkKey), findsNothing);

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(find.byKey(checkKey), findsOneWidget);
      expect(harness.requestsFor('/courses/lessons/lesson-2'), hasLength(2));
      expect(
        harness.requestsFor('/courses/lessons/lesson-2/complete'),
        hasLength(1),
      );

      final container = ProviderScope.containerOf(
        tester.element(find.byType(LessonPage)),
      );
      final reloaded = await tester.runAsync(
        () => container.refresh(lessonDetailProvider('lesson-2').future),
      );
      expect(reloaded?.completion?.completed, isTrue);
      expect(reloaded?.completion?.completedAt, DateTime.utc(2026, 1, 2));
      await tester.pumpAndSettle();
      expect(find.byKey(checkKey), findsOneWidget);
      expect(harness.requestsFor('/courses/lessons/lesson-2'), hasLength(3));

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      router.dispose();
      final freshHarness = _LessonHttpHarness()
        ..completedLessonIds.addAll(harness.completedLessonIds);
      final freshRouter = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
      );
      addTearDown(freshRouter.dispose);
      await _pumpLessonRouter(
        tester,
        router: freshRouter,
        harness: freshHarness,
      );
      await tester.pumpAndSettle();

      expect(find.byKey(checkKey), findsOneWidget);
      expect(
        freshHarness.requestsFor('/courses/lessons/lesson-2'),
        hasLength(1),
      );
      expect(
        freshHarness.requestsFor('/courses/lessons/lesson-2/complete'),
        isEmpty,
      );
    },
  );

  testWidgets('progression outcome cannot manufacture a completion check', (
    tester,
  ) async {
    final harness = _LessonHttpHarness()
      ..recordCompletion = false
      ..completionProgression = _introSelectionProgressionPayload(
        sourceLessonId: 'lesson-2',
      );
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
    );
    addTearDown(router.dispose);
    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('course-family-progression-card')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('lesson-completed-check')),
      findsNothing,
    );
  });

  testWidgets(
    'next lesson navigation completes lesson 1 before opening lesson 2',
    (tester) async {
      final harness = _LessonHttpHarness();
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: '/',
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.tap(find.byKey(const ValueKey<String>('open-lesson-1')));
      await tester.pumpAndSettle();

      expect(
        harness.requestsFor('/courses/lessons/lesson-1').map((r) => r.method),
        ['GET'],
      );
      expect(
        find.textContaining('Body for lesson-1', findRichText: true),
        findsOneWidget,
      );

      await tester.tap(find.text('Nasta'));
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-1/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(
        tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
        'lesson-2',
      );
      expect(
        harness.requestsFor('/courses/lessons/lesson-2').map((r) => r.method),
        ['GET'],
      );
      expect(
        find.textContaining('Body for lesson-2', findRichText: true),
        findsOneWidget,
      );
      expect(
        find.textContaining('Body for lesson-1', findRichText: true),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('lesson-completed-check')),
        findsNothing,
      );

      await tester.ensureVisible(find.text('Foregaende'));
      await tester.tap(find.text('Foregaende'));
      await tester.pumpAndSettle();
      expect(observedLessonRoutes.last, '/lesson/lesson-1');
      expect(
        find.byKey(const ValueKey<String>('lesson-completed-check')),
        findsOneWidget,
      );
      expect(harness.requestsFor('/courses/lessons/lesson-1'), hasLength(2));
      expect(
        harness.requestsFor('/courses/lessons/lesson-1/complete'),
        hasLength(1),
      );

      expect(router.canPop(), isTrue);
      router.pop();
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('open-lesson-1')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'previous lesson navigation replaces route with lesson 1 and refetches detail',
    (tester) async {
      final harness = _LessonHttpHarness();
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      expect(
        harness.requestsFor('/courses/lessons/lesson-2').map((r) => r.method),
        ['GET'],
      );
      expect(
        find.textContaining('Body for lesson-2', findRichText: true),
        findsOneWidget,
      );

      await tester.tap(find.text('Foregaende'));
      await tester.pumpAndSettle();

      expect(observedLessonRoutes.last, '/lesson/lesson-1');
      expect(
        tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
        'lesson-1',
      );
      expect(
        harness.requestsFor('/courses/lessons/lesson-1').map((r) => r.method),
        ['GET'],
      );
      expect(
        find.textContaining('Body for lesson-1', findRichText: true),
        findsOneWidget,
      );
      expect(
        find.textContaining('Body for lesson-2', findRichText: true),
        findsNothing,
      );
    },
  );

  testWidgets(
    'accessible bottom timeline label replaces route with selected lesson',
    (tester) async {
      final harness = _LessonHttpHarness();
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: '/',
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.tap(find.byKey(const ValueKey<String>('open-lesson-1')));
      await tester.pumpAndSettle();

      final lessonTwoLabel = find.byKey(
        const ValueKey<String>('lesson_timeline_title_lesson-2'),
      );
      await tester.ensureVisible(lessonTwoLabel);
      await tester.pumpAndSettle();
      await tester.tap(lessonTwoLabel);
      await tester.pumpAndSettle();

      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(
        tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
        'lesson-2',
      );
      expect(
        harness.requestsFor('/courses/lessons/lesson-2').map((r) => r.method),
        ['GET'],
      );
      expect(
        find.textContaining('Body for lesson-2', findRichText: true),
        findsOneWidget,
      );
    },
  );

  testWidgets('current bottom timeline label does not navigate', (
    tester,
  ) async {
    final harness = _LessonHttpHarness();
    final observedLessonRoutes = <String>[];
    final router = _lessonRouter(
      initialLocation: '/',
      observedLessonRoutes: observedLessonRoutes,
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.tap(find.byKey(const ValueKey<String>('open-lesson-1')));
    await tester.pumpAndSettle();

    final currentLessonLabel = find.byKey(
      const ValueKey<String>('lesson_timeline_title_lesson-1'),
    );
    await tester.ensureVisible(currentLessonLabel);
    await tester.pumpAndSettle();
    await tester.tap(currentLessonLabel);
    await tester.pumpAndSettle();

    expect(observedLessonRoutes.last, '/lesson/lesson-1');
    expect(
      tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
      'lesson-1',
    );
    expect(harness.requestsFor('/courses/lessons/lesson-1'), hasLength(1));
  });

  testWidgets('locked bottom timeline label does not navigate', (tester) async {
    final harness = _LessonHttpHarness();
    final observedLessonRoutes = <String>[];
    final router = _lessonRouter(
      initialLocation: '/',
      observedLessonRoutes: observedLessonRoutes,
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.tap(find.byKey(const ValueKey<String>('open-lesson-1')));
    await tester.pumpAndSettle();

    final lockedLessonLabel = find.byKey(
      const ValueKey<String>('lesson_timeline_title_lesson-3'),
    );
    await tester.ensureVisible(lockedLessonLabel);
    await tester.pumpAndSettle();
    await tester.tap(lockedLessonLabel);
    await tester.pumpAndSettle();

    expect(observedLessonRoutes.last, '/lesson/lesson-1');
    expect(
      tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
      'lesson-1',
    );
    expect(harness.requestsFor('/courses/lessons/lesson-3'), isEmpty);
  });

  testWidgets(
    'final next immediately opens the backend-authored lesson action',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _allowedProgressionPayload(
          sourceLessonId: 'lesson-2',
          targetCourseId: 'course-2',
          targetLessonId: 'successor-lesson-1',
        );
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/course-1/entry-view')
            .map((r) => r.method),
        ['GET'],
      );
      expect(
        find.byKey(const ValueKey<String>('lesson-completion-button')),
        findsNothing,
      );
      expect(find.text('Markera klar'), findsNothing);

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(
        harness
            .requestsFor('/courses/course-1/entry-view')
            .map((r) => r.method),
        ['GET', 'GET'],
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-card')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
        findsNothing,
      );

      expect(observedLessonRoutes.last, '/lesson/successor-lesson-1');
      expect(
        tester.widget<LessonPage>(find.byType(LessonPage)).lessonId,
        'successor-lesson-1',
      );
      expect(
        harness
            .requestsFor('/courses/lessons/successor-lesson-1')
            .map((r) => r.method),
        ['GET'],
      );
    },
  );

  testWidgets(
    'final next immediately opens the backend-authored course entry action',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _courseEntryProgressionPayload(
          sourceLessonId: 'lesson-2',
          targetCourseId: 'course-2',
          courseSlug: 'successor-course',
          courseTitle: 'Successor Course',
        );
      final observedLessonRoutes = <String>[];
      final observedCourseRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
        observedCourseRoutes: observedCourseRoutes,
      );

      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: [
          authControllerProvider.overrideWith(
            (ref) => TestAuthController(profile: testProfile()),
          ),
        ],
      );
      await tester.pumpAndSettle();

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-card')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
        findsNothing,
      );

      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(observedCourseRoutes.last, '/course/successor-course');
      expect(
        tester.widget<CoursePage>(find.byType(CoursePage)).slug,
        'successor-course',
      );
      expect(
        harness
            .requestsFor('/courses/successor-course/entry-view')
            .map((r) => r.method),
        ['GET'],
      );
      expect(
        harness.requestsFor('/courses/lessons/successor-lesson-1'),
        isEmpty,
      );
    },
  );

  testWidgets(
    'repeated final next taps do not issue duplicate completion requests',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _allowedProgressionPayload(
          sourceLessonId: 'lesson-2',
          targetCourseId: 'course-2',
          targetLessonId: 'successor-lesson-1',
        );
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(observedLessonRoutes.last, '/lesson/successor-lesson-1');
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-card')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
        findsNothing,
      );
    },
  );

  testWidgets('already completed actionable final next remains safe', (
    tester,
  ) async {
    final harness = _LessonHttpHarness()
      ..completionStatus = 'already_completed'
      ..completionProgression = _allowedProgressionPayload(
        sourceLessonId: 'lesson-2',
        targetCourseId: 'course-2',
        targetLessonId: 'successor-lesson-1',
      );
    final observedLessonRoutes = <String>[];
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
      observedLessonRoutes: observedLessonRoutes,
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.pumpAndSettle();

    final nextButton = find.text('Nasta');
    await tester.ensureVisible(nextButton);
    await tester.tap(nextButton);
    await tester.pumpAndSettle();

    expect(
      harness
          .requestsFor('/courses/lessons/lesson-2/complete')
          .map((r) => r.method),
      ['POST'],
    );
    expect(
      find.byKey(const ValueKey<String>('course-family-progression-card')),
      findsNothing,
    );
    expect(observedLessonRoutes.last, '/lesson/successor-lesson-1');
  });

  testWidgets(
    'final intro completion renders intro selection CTA without auto-open',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _introSelectionProgressionPayload(
          sourceLessonId: 'lesson-2',
        );
      final observedLessonRoutes = <String>[];
      final observedIntroSelectionRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
        observedIntroSelectionRoutes: observedIntroSelectionRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-card')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
        findsOneWidget,
      );
      expect(
        find.text('Nu kan du v\u00e4lja n\u00e4sta introduktionskurs'),
        findsOneWidget,
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(observedIntroSelectionRoutes, isEmpty);

      await tester.tap(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
      );
      await tester.pumpAndSettle();

      expect(observedIntroSelectionRoutes.last, RoutePath.courseIntroRedirect);
      expect(
        router.routerDelegate.currentConfiguration.uri.path,
        RoutePath.courseIntroRedirect,
      );
      expect(
        harness.requestsFor('/courses/lessons/successor-lesson-1'),
        isEmpty,
      );
      expect(harness.requestsFor('/courses/course-2/entry-view'), isEmpty);
      expect(harness.requestsFor('/courses/intro-selection'), isEmpty);
      expect(harness.requestsFor('/courses/course-2/enroll'), isEmpty);
      expect(harness.requestsFor('/courses/successor-course/enroll'), isEmpty);
    },
  );

  testWidgets(
    'final intro completion blocked by incomplete required lessons renders recovery CTA',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _blockedIntroRecoveryProgressionPayload(
          sourceLessonId: 'lesson-2',
          recoveryLessonId: 'lesson-1',
        );
      final observedLessonRoutes = <String>[];
      final observedIntroSelectionRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
        observedIntroSelectionRoutes: observedIntroSelectionRoutes,
      );

      await _pumpLessonRouter(tester, router: router, harness: harness);
      await tester.pumpAndSettle();

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();

      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(
        find.text('Slutf\u00f6r dina \u00f6ppna lektioner'),
        findsOneWidget,
      );
      expect(
        find.text(
          'Slutf\u00f6r dina \u00f6ppna lektioner innan du v\u00e4ljer n\u00e4sta introduktionskurs.',
        ),
        findsOneWidget,
      );
      expect(
        find.text('Forts\u00e4tt till \u00f6ppen lektion'),
        findsOneWidget,
      );
      expect(
        find.text('N\u00e4sta kurs \u00e4r inte tillg\u00e4nglig \u00e4n.'),
        findsNothing,
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(observedIntroSelectionRoutes, isEmpty);

      await tester.tap(
        find.byKey(const ValueKey<String>('course-family-progression-cta')),
      );
      await tester.pumpAndSettle();

      expect(observedLessonRoutes.last, '/lesson/lesson-1');
      expect(
        router.routerDelegate.currentConfiguration.uri.path,
        '/lesson/lesson-1',
      );
      expect(observedIntroSelectionRoutes, isEmpty);
      expect(harness.requestsFor('/courses/intro-selection'), isEmpty);
      expect(harness.requestsFor('/courses/course-2/enroll'), isEmpty);
    },
  );

  testWidgets('complete no-destination final next still renders messaging', (
    tester,
  ) async {
    final harness = _LessonHttpHarness()
      ..completionProgression = _completeNoDestinationProgressionPayload(
        sourceLessonId: 'lesson-2',
      );
    final observedLessonRoutes = <String>[];
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
      observedLessonRoutes: observedLessonRoutes,
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.pumpAndSettle();

    final nextButton = find.text('Nasta');
    await tester.ensureVisible(nextButton);
    await tester.tap(nextButton);
    await tester.pumpAndSettle();

    expect(
      harness
          .requestsFor('/courses/lessons/lesson-2/complete')
          .map((r) => r.method),
      ['POST'],
    );
    expect(
      find.byKey(const ValueKey<String>('course-family-progression-card')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('course-family-progression-cta')),
      findsNothing,
    );
    expect(find.text('Du \u00e4r klar med kursen.'), findsOneWidget);
    expect(observedLessonRoutes.last, '/lesson/lesson-2');
  });

  testWidgets('blocked completion transition does not navigate', (
    tester,
  ) async {
    final harness = _LessonHttpHarness()
      ..completionProgression = _blockedProgressionPayload(
        sourceLessonId: 'lesson-2',
        targetCourseId: 'course-2',
        targetLessonId: 'successor-lesson-1',
        reasonCode: 'target_lesson_drip_blocked',
      );
    final observedLessonRoutes = <String>[];
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
      observedLessonRoutes: observedLessonRoutes,
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.pumpAndSettle();

    final nextButton = find.text('Nasta');
    await tester.ensureVisible(nextButton);
    await tester.tap(nextButton);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('course-family-progression-card')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('course-family-progression-cta')),
      findsNothing,
    );
    expect(observedLessonRoutes.last, '/lesson/lesson-2');
    expect(harness.requestsFor('/courses/lessons/successor-lesson-1'), isEmpty);
  });

  testWidgets('visible completion button is not rendered', (tester) async {
    final harness = _LessonHttpHarness();
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
    );

    await _pumpLessonRouter(tester, router: router, harness: harness);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('lesson-completion-button')),
      findsNothing,
    );
    expect(find.text('Markera klar'), findsNothing);
  });

  test('lesson navigation owns no frontend Continue Learning persistence', () {
    final source = [
      File(
        'lib/features/courses/presentation/lesson_page.dart',
      ).readAsStringSync(),
      File(
        'lib/features/courses/application/course_providers.dart',
      ).readAsStringSync(),
      File(
        'lib/features/courses/data/courses_repository.dart',
      ).readAsStringSync(),
    ].join('\n');

    expect(source, contains("'/courses/lessons/\$lessonId'"));
    expect(source, contains("'/courses/lessons/\$lessonId/complete'"));
    for (final forbidden in [
      'localStorage',
      'sessionStorage',
      'SharedPreferences',
      'continue_learning',
      'ContinueLearning',
      'learner_continue_learning_state',
    ]) {
      expect(source, isNot(contains(forbidden)));
    }
  });

  test(
    'lesson page routes backend-authored course actions without inference',
    () {
      final source = File(
        'lib/features/courses/presentation/lesson_page.dart',
      ).readAsStringSync();

      expect(source, contains('AppRoute.course'));
      expect(source, contains('courseSlug'));
      for (final forbidden in [
        'course_group_id',
        'group_position',
        'successor_group_position',
      ]) {
        expect(source, isNot(contains(forbidden)));
      }
    },
  );

  testWidgets('completing a lesson makes open course rows read their gates', (
    tester,
  ) async {
    final harness = _LessonHttpHarness();
    final assessments = _GateCountingAssessments();
    final router = _lessonRouter(
      initialLocation: '/',
      homeRows: const CourseDiplomaGateRowSlot(courseId: 'course-1'),
    );
    addTearDown(router.dispose);
    await _pumpLessonRouter(
      tester,
      router: router,
      harness: harness,
      extraOverrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'learner',
            generation: 1,
          ),
        ),
        assessmentsRepositoryProvider.overrideWithValue(assessments),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => SurfaceTextBundle.empty,
        ),
      ],
    );
    await tester.pumpAndSettle();
    expect((assessments.courseReads, assessments.gateReads), (1, 1));

    await tester.tap(find.byKey(const ValueKey<String>('open-lesson-1')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();
    expect(
      harness.requestsFor('/courses/lessons/lesson-1/complete'),
      hasLength(1),
    );
    expect((assessments.courseReads, assessments.gateReads), (2, 2));

    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();
    expect(
      harness.requestsFor('/courses/lessons/lesson-2/complete'),
      hasLength(1),
    );
    expect((assessments.courseReads, assessments.gateReads), (3, 3));
  });

  testWidgets('completing a lesson refreshes the course page below by slug', (
    tester,
  ) async {
    final harness = _LessonHttpHarness();
    final router = _lessonRouter(
      initialLocation: RoutePath.courseWithSlug('course-slug-1'),
    );
    addTearDown(router.dispose);
    await _pumpLessonRouter(
      tester,
      router: router,
      harness: harness,
      extraOverrides: [
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(profile: testProfile()),
        ),
      ],
    );
    await tester.pumpAndSettle();
    expect(
      harness.requestsFor('/courses/course-slug-1/entry-view'),
      hasLength(1),
    );

    await tester.ensureVisible(find.text('Lesson One'));
    await tester.tap(find.text('Lesson One'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();

    expect(
      harness.requestsFor('/courses/lessons/lesson-1/complete'),
      hasLength(1),
    );
    expect(
      harness.requestsFor('/courses/course-slug-1/entry-view'),
      hasLength(2),
    );

    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();
    expect(
      harness.requestsFor('/courses/lessons/lesson-2/complete'),
      hasLength(1),
    );
    expect(
      harness.requestsFor('/courses/course-slug-1/entry-view'),
      hasLength(3),
    );
  });

  _stepEndTests();
}

const _stepEndKey = ValueKey<String>('lesson-step-end-reference');
const _endCardKey = ValueKey<String>('course-family-progression-card');
const _endCardCtaKey = ValueKey<String>('course-family-progression-cta');

List<Override> _pointerOverrides(_PointerAssessments assessments) => [
  authSessionScopeProvider.overrideWithValue(
    const AuthSessionScope.authenticated(userId: 'learner', generation: 1),
  ),
  assessmentsRepositoryProvider.overrideWithValue(assessments),
  assessmentPresentationTextsProvider.overrideWith(
    (ref) async => SurfaceTextBundle.empty,
  ),
];

void _stepEndTests() {
  testWidgets(
    'the end card shows the step-end reference and pushes the sub-test on top of the lesson',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _completeNoDestinationProgressionPayload(
          sourceLessonId: 'lesson-2',
        );
      final assessments = _PointerAssessments(pointer: _subtestPointer());
      final observedLessonRoutes = <String>[];
      final observedAssessmentRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
        observedAssessmentRoutes: observedAssessmentRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(_stepEndKey), findsNothing);

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();
      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(find.byKey(_endCardKey), findsOneWidget);
      expect(find.text('Du \u00e4r klar med kursen.'), findsOneWidget);
      expect(find.byKey(_stepEndKey), findsOneWidget);
      expect(find.text('G\u00f6r delprovet f\u00f6r steg 1'), findsOneWidget);
      expect(observedLessonRoutes.last, '/lesson/lesson-2');

      await tester.ensureVisible(find.byKey(_stepEndKey));
      await tester.tap(find.byKey(_stepEndKey));
      await tester.pumpAndSettle();
      expect(observedAssessmentRoutes, ['/assessment/a-1']);
      expect(find.text('assessment a-1'), findsOneWidget);
      expect(router.canPop(), isTrue);
      router.pop();
      await tester.pumpAndSettle();
      expect(find.byType(LessonPage), findsOneWidget);
      expect(find.byKey(_endCardKey), findsOneWidget);
      expect(find.byKey(_stepEndKey), findsOneWidget);
    },
  );

  testWidgets(
    'with a step-end reference an allowed progression stays on the end card with both buttons',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _allowedProgressionPayload(
          sourceLessonId: 'lesson-2',
          targetCourseId: 'course-2',
          targetLessonId: 'successor-lesson-1',
        );
      final assessments = _PointerAssessments(pointer: _subtestPointer());
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();
      expect(
        harness
            .requestsFor('/courses/lessons/lesson-2/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(
        harness.requestsFor('/courses/lessons/successor-lesson-1'),
        isEmpty,
      );
      expect(find.byKey(_endCardKey), findsOneWidget);
      expect(find.byKey(_endCardCtaKey), findsOneWidget);
      expect(find.byKey(_stepEndKey), findsOneWidget);
      expect(assessments.courseReads, greaterThanOrEqualTo(2));

      await tester.ensureVisible(find.byKey(_endCardCtaKey));
      await tester.tap(find.byKey(_endCardCtaKey));
      await tester.pumpAndSettle();
      expect(observedLessonRoutes.last, '/lesson/successor-lesson-1');
      expect(
        harness
            .requestsFor('/courses/lessons/successor-lesson-1')
            .map((r) => r.method),
        ['GET'],
      );
    },
  );

  testWidgets(
    'Nasta on a lesson with a successor is unchanged by the step-end reference',
    (tester) async {
      final harness = _LessonHttpHarness();
      final assessments = _PointerAssessments(pointer: _subtestPointer());
      final observedLessonRoutes = <String>[];
      final observedAssessmentRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-1'),
        observedLessonRoutes: observedLessonRoutes,
        observedAssessmentRoutes: observedAssessmentRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(_stepEndKey), findsNothing);

      final nextButton = find.text('Nasta');
      await tester.ensureVisible(nextButton);
      await tester.tap(nextButton);
      await tester.pumpAndSettle();
      expect(
        harness
            .requestsFor('/courses/lessons/lesson-1/complete')
            .map((r) => r.method),
        ['POST'],
      );
      expect(observedLessonRoutes.last, '/lesson/lesson-2');
      expect(observedAssessmentRoutes, isEmpty);
      expect(find.byKey(_endCardKey), findsNothing);
      expect(find.byKey(_stepEndKey), findsNothing);
    },
  );

  testWidgets(
    'the diploma reference opens the diploma test when its gate is ready',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _completeNoDestinationProgressionPayload(
          sourceLessonId: 'lesson-2',
        );
      final assessments = _PointerAssessments(
        pointer: _diplomaPointer(),
        lastCourse: true,
        gateState: 'ready',
      );
      final observedAssessmentRoutes = <String>[];
      final observedCourseRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedAssessmentRoutes: observedAssessmentRoutes,
        observedCourseRoutes: observedCourseRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Nasta'));
      await tester.tap(find.text('Nasta'));
      await tester.pumpAndSettle();
      expect(find.text('Nu v\u00e4ntar diplomprovet'), findsOneWidget);
      expect(assessments.gateReads, greaterThanOrEqualTo(1));

      await tester.ensureVisible(find.byKey(_stepEndKey));
      await tester.tap(find.byKey(_stepEndKey));
      await tester.pumpAndSettle();
      expect(observedAssessmentRoutes, ['/assessment/d-1']);
      expect(observedCourseRoutes, isEmpty);
      expect(router.canPop(), isTrue);
    },
  );

  testWidgets(
    'the diploma reference opens the course page while its gate is locked',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _completeNoDestinationProgressionPayload(
          sourceLessonId: 'lesson-2',
        );
      final assessments = _PointerAssessments(
        pointer: _diplomaPointer(),
        lastCourse: true,
        gateState: 'locked',
      );
      final observedAssessmentRoutes = <String>[];
      final observedCourseRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedAssessmentRoutes: observedAssessmentRoutes,
        observedCourseRoutes: observedCourseRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Nasta'));
      await tester.tap(find.text('Nasta'));
      await tester.pumpAndSettle();
      expect(find.text('Nu v\u00e4ntar diplomprovet'), findsOneWidget);

      await tester.ensureVisible(find.byKey(_stepEndKey));
      await tester.tap(find.byKey(_stepEndKey));
      await tester.pumpAndSettle();
      expect(observedAssessmentRoutes, isEmpty);
      expect(observedCourseRoutes, ['/course/course-1']);
      expect(
        tester.widget<CoursePage>(find.byType(CoursePage)).slug,
        'course-1',
      );
      expect(router.canPop(), isTrue);
    },
  );

  testWidgets('an unpublished diploma test puts no reference on the end card', (
    tester,
  ) async {
    final harness = _LessonHttpHarness()
      ..completionProgression = _completeNoDestinationProgressionPayload(
        sourceLessonId: 'lesson-2',
      );
    final assessments = _PointerAssessments(
      pointer: _subtestPointer(published: false),
    );
    final router = _lessonRouter(
      initialLocation: RoutePath.lessonWithId('lesson-2'),
    );
    addTearDown(router.dispose);
    await _pumpLessonRouter(
      tester,
      router: router,
      harness: harness,
      extraOverrides: _pointerOverrides(assessments),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Nasta'));
    await tester.tap(find.text('Nasta'));
    await tester.pumpAndSettle();
    expect(find.byKey(_endCardKey), findsOneWidget);
    expect(find.byKey(_stepEndKey), findsNothing);
  });

  testWidgets(
    'an old course read without diploma_pointer opens the next step directly as today',
    (tester) async {
      final harness = _LessonHttpHarness()
        ..completionProgression = _allowedProgressionPayload(
          sourceLessonId: 'lesson-2',
          targetCourseId: 'course-2',
          targetLessonId: 'successor-lesson-1',
        );
      final assessments = _PointerAssessments(pointer: null);
      final observedLessonRoutes = <String>[];
      final router = _lessonRouter(
        initialLocation: RoutePath.lessonWithId('lesson-2'),
        observedLessonRoutes: observedLessonRoutes,
      );
      addTearDown(router.dispose);
      await _pumpLessonRouter(
        tester,
        router: router,
        harness: harness,
        extraOverrides: _pointerOverrides(assessments),
      );
      await tester.pumpAndSettle();
      expect(assessments.courseReads, 1);
      await tester.ensureVisible(find.text('Nasta'));
      await tester.tap(find.text('Nasta'));
      await tester.pumpAndSettle();
      expect(observedLessonRoutes.last, '/lesson/successor-lesson-1');
      expect(find.byKey(_endCardKey), findsNothing);
      expect(find.byKey(_stepEndKey), findsNothing);
    },
  );
}

Map<String, Object?> _subtestPointer({
  bool published = true,
}) => <String, Object?>{
  'exists': true,
  'published': published,
  'last_step_index': 2,
  'last_course_id': 'course-2',
  'last_course_title': 'Course Two',
  'this_step_index': 1,
  'subtests_remaining_in_course': published ? 1 : 0,
  'step_end_target': published
      ? <String, Object?>{'kind': 'subtest', 'assessment_id': 'a-1'}
      : <String, Object?>{'kind': 'none', 'assessment_id': null},
  'presentation': published
      ? <String, Object?>{
          'row':
              'Diplomprov efter steg 2 \u00b7 Delprov kvar i det h\u00e4r steget: 1',
          'step_end': 'G\u00f6r delprovet f\u00f6r steg 1',
        }
      : <String, Object?>{},
};

Map<String, Object?> _diplomaPointer() => <String, Object?>{
  'exists': true,
  'published': true,
  'last_step_index': 2,
  'last_course_id': 'course-1',
  'last_course_title': 'Course One',
  'this_step_index': 2,
  'subtests_remaining_in_course': 0,
  'step_end_target': <String, Object?>{
    'kind': 'diploma',
    'assessment_id': 'd-1',
  },
  'presentation': <String, Object?>{'step_end': 'Nu v\u00e4ntar diplomprovet'},
};

class _PointerAssessments implements AssessmentsRepository {
  _PointerAssessments({
    required this.pointer,
    this.lastCourse = false,
    this.gateState = 'locked',
  });

  final Map<String, Object?>? pointer;
  final bool lastCourse;
  final String gateState;
  int courseReads = 0;
  int gateReads = 0;

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    return CourseAssessmentsPayload.fromResponse(<String, Object?>{
      'course_id': courseId,
      'course_family_id': 'family-1',
      'is_family_last_course': lastCourse,
      if (pointer != null) 'diploma_pointer': pointer,
      'assessments': <Object?>[],
      'text_bundles': _GateCountingAssessments._learnerBundle,
    });
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    gateReads += 1;
    final ready = gateState == 'ready';
    return DiplomaGatePayload.fromResponse(<String, Object?>{
      'course_family_id': courseFamilyId,
      'assessment': <String, Object?>{
        'id': 'd-1',
        'scope': 'family',
        'title': 'Diplomprov',
        'course_id': null,
        'lesson_id': null,
        'served_question_count': 20,
      },
      'version': <String, Object?>{'id': 'v-1', 'version': 1},
      'state': gateState,
      'learner_state': gateState,
      'issuance_readiness': {'state': 'ready', 'refusals': []},
      'presentation': {
        'title': 'Diplomprov',
        'status': ready ? 'Redo' : 'L\u00e5st',
        'intro_title': 'Diplomprov',
        'intro_body': '20 fr\u00e5gor.',
      },
      'credential_title': '\u00c4nglahealer',
      if (!ready) 'checklist': <Object?>[],
      if (ready) ...<String, Object?>{
        'draw_size': 20,
        'cooldown_hours': 24,
        'examiner_signature_name': 'Demo',
        'conduct_text_version': 1,
      },
      'text_bundles': _GateCountingAssessments._learnerBundle,
    });
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected assessments call');
}

class _GateCountingAssessments implements AssessmentsRepository {
  int courseReads = 0;
  int gateReads = 0;

  static const _learnerBundle = <Object?>[
    <String, Object?>{
      'bundle_id': 'assessment.learner.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sha256:gate-count',
      'texts': <String, String>{'assessment.learner.retry': 'Försök igen'},
    },
  ];

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    return CourseAssessmentsPayload.fromResponse(<String, Object?>{
      'course_id': courseId,
      'course_family_id': 'family-1',
      'is_family_last_course': true,
      'assessments': <Object?>[],
      'text_bundles': _learnerBundle,
    });
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    gateReads += 1;
    return DiplomaGatePayload.fromResponse(<String, Object?>{
      'course_family_id': courseFamilyId,
      'assessment': <String, Object?>{
        'id': 'd-1',
        'scope': 'family',
        'title': 'Diplomprov',
        'course_id': null,
        'lesson_id': null,
        'served_question_count': 20,
      },
      'version': <String, Object?>{'id': 'v-1', 'version': 1},
      'state': 'locked',
      'learner_state': 'locked',
      'issuance_readiness': {'state': 'ready', 'refusals': []},
      'presentation': {
        'title': 'Diplomprov',
        'status': 'Låst',
        'intro_title': 'Diplomprov',
        'intro_body': '20 frågor.',
      },
      'credential_title': 'Änglahealer',
      'checklist': <Object?>[],
      'text_bundles': _learnerBundle,
    });
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected assessments call');
}

Future<void> _pumpLessonRouter(
  WidgetTester tester, {
  required GoRouter router,
  required _LessonHttpHarness harness,
  List<Override> extraOverrides = const [],
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...extraOverrides,
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        apiClientProvider.overrideWithValue(harness.client),
        appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
}

GoRouter _lessonRouter({
  required String initialLocation,
  Widget? homeRows,
  List<String>? observedLessonRoutes,
  List<String>? observedCourseRoutes,
  List<String>? observedIntroSelectionRoutes,
  List<String>? observedAssessmentRoutes,
}) {
  return GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.assessment,
        builder: (context, state) {
          observedAssessmentRoutes?.add(state.uri.path);
          return Scaffold(
            body: Text('assessment ${state.pathParameters['id']}'),
          );
        },
      ),
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => Scaffold(
          body: homeRows == null
              ? const _HomeLessonLauncher()
              : Column(children: [const _HomeLessonLauncher(), homeRows]),
        ),
      ),
      GoRoute(
        path: RoutePath.lesson,
        name: AppRoute.lesson,
        builder: (context, state) {
          observedLessonRoutes?.add(state.uri.path);
          return LessonPage(lessonId: state.pathParameters['id']!);
        },
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) {
          observedCourseRoutes?.add(state.uri.path);
          return CoursePage(slug: state.pathParameters['slug']!);
        },
      ),
      GoRoute(
        path: RoutePath.courseIntroRedirect,
        name: AppRoute.courseIntroRedirect,
        builder: (context, state) {
          observedIntroSelectionRoutes?.add(state.uri.path);
          return const Scaffold(body: Text('Intro Selection Entry'));
        },
      ),
    ],
  );
}

class _HomeLessonLauncher extends StatelessWidget {
  const _HomeLessonLauncher();

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ElevatedButton(
        key: const ValueKey<String>('open-lesson-1'),
        onPressed: () => context.pushNamed(
          AppRoute.lesson,
          pathParameters: const {'id': 'lesson-1'},
        ),
        child: const Text('Open lesson 1'),
      ),
    );
  }
}

const AppRenderInputs _testRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory.jpg',
      ),
    ),
  ),
);

class _LessonHttpHarness {
  _LessonHttpHarness() {
    client.raw.httpClientAdapter = adapter;
  }

  Map<String, Object?>? completionProgression;
  String completionStatus = 'completed';
  final Set<String> completedLessonIds = <String>{};
  bool recordCompletion = true;

  final ApiClient client = ApiClient(
    baseUrl: 'https://api.test',
    tokenStorage: TokenStorage(storage: _MemoryFlutterSecureStorage()),
  );

  late final _RecordingAdapter adapter = _RecordingAdapter(_handle);

  List<_RecordedRequest> requestsFor(String path) => adapter.requestsFor(path);

  ResponseBody _handle(RequestOptions options) {
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/lessons/lesson-1') {
      return _jsonResponse(
        _lessonPayload(
          lessonId: 'lesson-1',
          completed: completedLessonIds.contains('lesson-1'),
          title: 'Lesson One',
          position: 1,
          previousLessonId: null,
          nextLessonId: 'lesson-2',
        ),
      );
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/lessons/lesson-2') {
      return _jsonResponse(
        _lessonPayload(
          lessonId: 'lesson-2',
          completed: completedLessonIds.contains('lesson-2'),
          title: 'Lesson Two',
          position: 2,
          previousLessonId: 'lesson-1',
          nextLessonId: null,
        ),
      );
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/lessons/successor-lesson-1') {
      return _jsonResponse(
        _lessonPayload(
          lessonId: 'successor-lesson-1',
          courseId: 'course-2',
          title: 'Successor Lesson',
          position: 1,
          previousLessonId: null,
          nextLessonId: null,
        ),
      );
    }
    if (options.method.toUpperCase() == 'POST' &&
        options.path == '/courses/lessons/lesson-1/complete') {
      if (recordCompletion) completedLessonIds.add('lesson-1');
      return _jsonResponse(
        _lessonCompletionPayload(
          lessonId: 'lesson-1',
          status: completionStatus,
          progression: null,
        ),
      );
    }
    if (options.method.toUpperCase() == 'POST' &&
        options.path == '/courses/lessons/lesson-2/complete') {
      if (recordCompletion) completedLessonIds.add('lesson-2');
      return _jsonResponse(
        _lessonCompletionPayload(
          lessonId: 'lesson-2',
          status: completionStatus,
          progression: completionProgression,
        ),
      );
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/course-1/entry-view') {
      return _jsonResponse(_courseEntryPayload());
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/course-slug-1/entry-view') {
      return _jsonResponse(_courseEntryPayload(slug: 'course-slug-1'));
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/course-2/entry-view') {
      return _jsonResponse(
        _courseEntryPayload(
          courseId: 'course-2',
          lessons: [
            _courseEntryLessonPayload(
              lessonId: 'successor-lesson-1',
              title: 'Successor Lesson',
              position: 1,
              progressionState: 'current',
              completedAt: null,
            ),
          ],
        ),
      );
    }
    if (options.method.toUpperCase() == 'GET' &&
        options.path == '/courses/successor-course/entry-view') {
      return _jsonResponse(
        _courseEntryPayload(
          courseId: 'course-2',
          slug: 'successor-course',
          title: 'Successor Course',
          requiredEnrollmentSource: 'purchase',
          isPremium: true,
          priceAmountCents: 12000,
          priceCurrency: 'sek',
          formattedPrice: '120 kr',
          sellable: true,
          access: {
            'is_enrolled': false,
            'is_in_drip': false,
            'is_in_any_intro_drip': false,
            'can_enroll': false,
            'can_purchase': true,
          },
          cta: {
            'type': 'buy',
            'text_id': 'course.cta.buy',
            'enabled': true,
            'reason_code': null,
            'reason_text': null,
            'price': {
              'price_amount_cents': 12000,
              'price_currency': 'sek',
              'formatted_price': '120 kr',
              'sellable': true,
            },
            'action': {'type': 'checkout'},
          },
          pricing: {
            'price_amount_cents': 12000,
            'price_currency': 'sek',
            'formatted_price': '120 kr',
            'sellable': true,
          },
          lessons: [
            _courseEntryLessonPayload(
              lessonId: 'successor-lesson-1',
              title: 'Successor Lesson',
              position: 1,
              availabilityState: 'locked',
              canOpen: false,
              reasonCode: 'not_enrolled',
              reasonText: 'Kop kursen for att fortsatta',
              progressionState: 'upcoming',
              completedAt: null,
            ),
          ],
        ),
      );
    }
    return _jsonResponse({'detail': 'not found'}, statusCode: 404);
  }
}

Map<String, Object?> _courseEntryPayload({
  String courseId = 'course-1',
  String? slug,
  String title = 'Course One',
  String? requiredEnrollmentSource,
  bool isPremium = false,
  int? priceAmountCents,
  String? priceCurrency,
  String? formattedPrice,
  bool sellable = false,
  Map<String, Object?>? access,
  Map<String, Object?>? cta,
  Map<String, Object?>? pricing,
  List<Map<String, Object?>>? lessons,
}) {
  return {
    'course': {
      'id': courseId,
      'slug': slug ?? courseId,
      'title': title,
      'description': null,
      'teacher_identity': null,
      'cover': null,
      'required_enrollment_source': requiredEnrollmentSource,
      'is_premium': isPremium,
      'price_amount_cents': priceAmountCents,
      'price_currency': priceCurrency,
      'formatted_price': formattedPrice,
      'sellable': sellable,
    },
    'lessons':
        lessons ??
        [
          _courseEntryLessonPayload(
            lessonId: 'lesson-1',
            title: 'Lesson One',
            position: 1,
            progressionState: 'completed',
            completedAt: '2026-01-02T00:00:00Z',
          ),
          _courseEntryLessonPayload(
            lessonId: 'lesson-2',
            title: 'Lesson Two',
            position: 2,
            progressionState: 'current',
            completedAt: null,
          ),
          _courseEntryLessonPayload(
            lessonId: 'lesson-3',
            title: 'Locked Lesson',
            position: 3,
            availabilityState: 'locked',
            canOpen: false,
            reasonCode: 'drip',
            reasonText: 'Tillganglig senare',
            progressionState: 'upcoming',
            completedAt: null,
          ),
        ],
    'access':
        access ??
        {
          'is_enrolled': true,
          'is_in_drip': false,
          'is_in_any_intro_drip': false,
          'can_enroll': false,
          'can_purchase': false,
        },
    'cta':
        cta ??
        {
          'type': 'continue',
          'text_id': 'course.cta.continue',
          'enabled': true,
          'reason_code': null,
          'reason_text': null,
          'price': null,
          'action': {'type': 'lesson', 'lesson_id': 'lesson-2'},
        },
    'pricing': pricing,
    'text_bundles': [
      {
        'bundle_id': 'course_lesson.chrome.v1',
        'locale': 'sv-SE',
        'version': 'catalog_v1',
        'hash': 'sha256:test',
        'texts': {
          'course.cta.continue': 'Fortsatt',
          'course.cta.buy': 'Kop kursen',
          'course_lesson.course.title_fallback': 'Kurs',
          'course_lesson.course.drip_release_notice': 'Slapps stegvis',
          'course_lesson.lesson.title_fallback': 'Lektion',
          'course_lesson.lesson.content_missing': 'Saknas',
          'course_lesson.lesson.previous': 'Foregaende',
          'course_lesson.lesson.next': 'Nasta',
          'course_lesson.exercise.optional_enrichment': 'Valfri',
          'learner_course_family_progression.cta.open_intro_selection':
              'Nu kan du v\u00e4lja n\u00e4sta introduktionskurs',
        },
      },
    ],
  };
}

Map<String, Object?> _courseEntryLessonPayload({
  required String lessonId,
  required String title,
  required int position,
  required String progressionState,
  required String? completedAt,
  String availabilityState = 'unlocked',
  bool canOpen = true,
  String? reasonCode,
  String? reasonText,
}) {
  return {
    'id': lessonId,
    'lesson_title': title,
    'position': position,
    'availability': {
      'state': availabilityState,
      'can_open': canOpen,
      'reason_code': reasonCode,
      'reason_text': reasonText,
      'next_unlock_at': null,
    },
    'progression': {
      'state': progressionState,
      'completed_at': completedAt,
      'is_next_recommended': progressionState == 'current',
      'is_optional': false,
    },
  };
}

Map<String, Object?> _lessonPayload({
  required String lessonId,
  bool completed = false,
  String courseId = 'course-1',
  required String title,
  required int position,
  required String? previousLessonId,
  required String? nextLessonId,
}) {
  return {
    'lesson': {
      'id': lessonId,
      'course_id': courseId,
      'lesson_title': title,
      'position': position,
      'content_document': {
        'schema_version': 'lesson_document_v1',
        'blocks': [
          {
            'type': 'paragraph',
            'id': null,
            'children': [
              {'text': 'Body for $lessonId', 'marks': <Object>[]},
            ],
          },
        ],
      },
    },
    'navigation': {
      'previous_lesson_id': previousLessonId,
      'next_lesson_id': nextLessonId,
    },
    'access': {
      'has_access': true,
      'is_enrolled': true,
      'is_in_drip': false,
      'is_premium': false,
      'can_enroll': false,
      'can_purchase': false,
    },
    'cta': null,
    'pricing': null,
    'progression': {'unlocked': true, 'reason': 'available'},
    'completion': {
      'completed': completed,
      'completed_at': completed ? '2026-01-02T00:00:00Z' : null,
    },
    'media': <Object>[],
    'exercises': <Object>[],
    'text_bundles': [
      {
        'bundle_id': 'course_lesson.chrome.v1',
        'locale': 'sv-SE',
        'version': 'catalog_v1',
        'hash': 'sha256:test',
        'texts': {
          'course_lesson.lesson.title_fallback': 'Lektion',
          'course_lesson.lesson.content_missing': 'Saknas',
          'course_lesson.lesson.previous': 'Foregaende',
          'course_lesson.lesson.next': 'Nasta',
          'course_lesson.exercise.optional_enrichment': 'Valfri',
        },
      },
    ],
  };
}

Map<String, Object?> _lessonCompletionPayload({
  required String lessonId,
  String status = 'completed',
  required Map<String, Object?>? progression,
}) {
  return {
    'status': status,
    'completion': {
      'id': 'completion-$lessonId',
      'user_id': 'user-1',
      'course_id': 'course-1',
      'lesson_id': lessonId,
      'completed_at': '2026-01-02T00:00:00Z',
      'completion_source': 'manual',
    },
    'course_family_progression':
        progression ??
        _notApplicableProgressionPayload(sourceLessonId: lessonId),
  };
}

Map<String, Object?> _allowedProgressionPayload({
  required String sourceLessonId,
  required String targetCourseId,
  required String targetLessonId,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'allowed',
    reasonCode: 'successor_allowed',
    targetCourseId: targetCourseId,
    targetLessonId: targetLessonId,
    action: {
      'type': 'open_lesson',
      'route': '/lesson/$targetLessonId',
      'lesson_id': targetLessonId,
      'course_id': targetCourseId,
      'course_slug': null,
      'course_title': null,
      'enabled': true,
      'label_text_id': 'learner_course_family_progression.cta.open_lesson',
    },
  );
}

Map<String, Object?> _courseEntryProgressionPayload({
  required String sourceLessonId,
  required String targetCourseId,
  required String courseSlug,
  required String courseTitle,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'blocked',
    reasonCode: 'successor_not_owned',
    targetCourseId: targetCourseId,
    action: {
      'type': 'open_course_entry',
      'route': '/course/$courseSlug',
      'lesson_id': null,
      'course_id': targetCourseId,
      'course_slug': courseSlug,
      'course_title': courseTitle,
      'enabled': true,
      'label_text_id':
          'learner_course_family_progression.cta.open_course_entry',
    },
    blockedReason: {
      'code': 'successor_not_owned',
      'message_text_id':
          'learner_course_family_progression.blocked.successor_not_owned',
      'retry_after': null,
      'details': <String, Object?>{},
    },
  );
}

Map<String, Object?> _introSelectionProgressionPayload({
  required String sourceLessonId,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'allowed',
    reasonCode: 'intro_selection_available',
    action: {
      'type': 'open_intro_selection',
      'route': RoutePath.courseIntroRedirect,
      'lesson_id': null,
      'course_id': null,
      'course_slug': null,
      'course_title': null,
      'enabled': true,
      'label_text_id':
          'learner_course_family_progression.cta.open_intro_selection',
    },
  );
}

Map<String, Object?> _completeNoDestinationProgressionPayload({
  required String sourceLessonId,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'complete_no_destination',
    reasonCode: 'course_complete_no_successor',
  );
}

Map<String, Object?> _blockedProgressionPayload({
  required String sourceLessonId,
  required String targetCourseId,
  required String targetLessonId,
  required String reasonCode,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'blocked',
    reasonCode: reasonCode,
    targetCourseId: targetCourseId,
    targetLessonId: targetLessonId,
    blockedReason: {
      'code': reasonCode,
      'message_text_id':
          'learner_course_family_progression.blocked.$reasonCode',
      'retry_after': null,
      'details': <String, Object?>{},
    },
  );
}

Map<String, Object?> _blockedIntroRecoveryProgressionPayload({
  required String sourceLessonId,
  required String recoveryLessonId,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'blocked',
    reasonCode: 'intro_selection_locked',
    recoveryAction: {
      'type': 'open_lesson',
      'route': '/lesson/$recoveryLessonId',
      'lesson_id': recoveryLessonId,
      'course_id': 'course-1',
      'course_slug': 'intro-1',
      'course_title': null,
      'enabled': true,
      'label': 'Forts\u00e4tt till \u00f6ppen lektion',
      'label_text_id': 'learner_course_family_progression.cta.open_lesson',
    },
    blockedReason: {
      'code': 'intro_selection_locked',
      'message_text_id':
          'learner_course_family_progression.blocked.intro_selection_locked',
      'retry_after': null,
      'details': <String, Object?>{},
    },
  );
}

Map<String, Object?> _notApplicableProgressionPayload({
  required String sourceLessonId,
}) {
  return _baseProgressionPayload(
    sourceLessonId: sourceLessonId,
    outcome: 'not_applicable',
    reasonCode: 'source_lesson_not_final',
  );
}

Map<String, Object?> _baseProgressionPayload({
  required String sourceLessonId,
  required String outcome,
  required String reasonCode,
  String? targetCourseId,
  String? targetLessonId,
  Map<String, Object?>? action,
  Map<String, Object?>? recoveryAction,
  Map<String, Object?>? blockedReason,
}) {
  return {
    'schema_version': 1,
    'policy_version': 'learner_course_family_progression.v1',
    'source_authority': 'learner_course_family_progression',
    'outcome': outcome,
    'reason_code': reasonCode,
    'source_course_id': 'course-1',
    'source_lesson_id': sourceLessonId,
    'source_completion_id': 'completion-$sourceLessonId',
    'target_course_id': targetCourseId,
    'target_lesson_id': targetLessonId,
    'action':
        action ??
        {
          'type': 'none',
          'route': null,
          'lesson_id': null,
          'course_id': null,
          'course_slug': null,
          'course_title': null,
          'enabled': false,
          'label_text_id': null,
        },
    'recovery_action': recoveryAction,
    'evidence': {
      'source_course_group_id': 'family-1',
      'source_group_position': 0,
      'successor_group_position': targetCourseId == null ? null : 1,
      'successor_course_id': targetCourseId,
      'access_source': targetCourseId == null ? null : 'purchase',
      'app_entry_status': 'valid',
      'membership_status': null,
      'lesson_access_source': targetLessonId == null
          ? null
          : 'initial_enrollment_grant',
      'drip_status': outcome == 'blocked' ? 'blocked' : 'available',
      'course_renderable': targetCourseId == null ? null : true,
      'lesson_renderable': targetLessonId == null ? null : true,
      'evaluated_at': '2026-01-02T00:00:01Z',
      'details': {'completion_status': 'completed'},
    },
    'blocked_reason': blockedReason,
  };
}

ResponseBody _jsonResponse(Object payload, {int statusCode = 200}) {
  return ResponseBody.fromString(
    jsonEncode(payload),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    },
  );
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
      ),
    );
    return _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({required this.path, required this.method});

  final String path;
  final String method;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }
}

final Uint8List _transparentImageBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
);

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      _TestImageHttpClient();
}

class _TestImageHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => _transparentImageBytes.length;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.fromIterable([_transparentImageBytes]).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
