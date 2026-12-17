import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/assessments/presentation/assessment_page.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'assessment_test_fixtures.dart';


Map<String, Object?> _coursePayload({String rowState = 'ready'}) =>
    <String, Object?>{
      'course_id': 'c-1',
      'course_family_id': 'f-1',
      'is_family_last_course': true,
      'assessments': <Object?>[
        <String, Object?>{
          'assessment': <String, Object?>{
            'id': 'a-1',
            'scope': 'lesson',
            'title': 'Delprov',
            'course_id': 'c-1',
            'lesson_id': 'l-3',
            'served_question_count': 5,
          },
          'version': <String, Object?>{'id': 'v-1', 'version': 1},
          'state': rowState,
          'after_lesson_position': 3,
          'presentation': rowPresentation(),
          'items': <Object?>[],
          'passed_at': null,
        },
      ],
      'text_bundles': learnerTestBundles(),
    };

Map<String, Object?> _gatePayload() => <String, Object?>{
  'course_family_id': 'f-1',
  'assessment': <String, Object?>{
    'id': 'd-1',
    'scope': 'family',
    'title': 'Diplomprov',
    'course_id': null,
    'lesson_id': null,
    'served_question_count': 26,
  },
  'version': <String, Object?>{'id': 'v-9', 'version': 1},
  'state': 'ready',
  'learner_state': 'ready',
  'issuance_readiness': {'state': 'ready', 'refusals': []},
  'presentation': {
    'title': 'Diplomprov · Diplomerad Änglahealer',
    'status': 'Redo · 26 frågor · alla rätt krävs',
    'intro_title': 'Diplomprov',
    'intro_body': '26 frågor från hela utbildningen.',
  },
  'credential_title': 'Änglahealer',
  'draw_size': 26,
  'cooldown_hours': 24,
  'examiner_signature_name': 'Demo',
  'conduct_text_version': 1,
  'text_bundles': learnerTestBundles(),
};

class _Repository implements AssessmentsRepository {
  _Repository({this.passes = true, this.targetCourse = 'c-1'});

  final bool passes;
  final String? targetCourse;
  int courseReads = 0;
  int gateReads = 0;

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected family command in subtest course return');

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    return CourseAssessmentsPayload.fromResponse(_coursePayload());
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    gateReads += 1;
    return DiplomaGatePayload.fromResponse(_gatePayload());
  }

  @override
  Future<AssessmentContext> fetchContext(String assessmentId) async =>
      AssessmentContext.fromResponse(assessmentContextFixture());

  @override
  Future<AssessmentAttemptStart> startAttempt(
    String assessmentId, {
    int? conductTextVersion,
  }) async => AssessmentAttemptStart.fromResponse(assessmentStartFixture());

  @override
  Future<AssessmentResult> submitAttempt(
    String attemptId, {
    required Map<String, List<int>> answers,
  }) async => AssessmentResult.fromResponse({
    ...subtestResultFixture(passed: passes),
    'course_target': targetCourse == null ? null : {'course_id': targetCourse},
  });

  @override
  Future<AssessmentResult> fetchAttemptResult(String attemptId) async =>
      AssessmentResult.fromResponse(subtestResultFixture(passed: true));
}

class _HeldRepository extends _Repository {
  Completer<void>? hold;

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    final payload = await super.fetchCourseAssessments(courseId);
    await hold?.future;
    return payload;
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    final payload = await super.fetchDiplomaGate(courseFamilyId);
    await hold?.future;
    return payload;
  }
}

class _RefusingRepository extends _Repository {
  _RefusingRepository({this.courseError, this.gateError});

  final Object? courseError;
  final Object? gateError;

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    if (courseError != null) throw courseError!;
    return super.fetchCourseAssessments(courseId);
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    if (gateError != null) throw gateError!;
    return super.fetchDiplomaGate(courseFamilyId);
  }
}

AssessmentRefusal _refusal(int statusCode, String code, String message) =>
    AssessmentRefusal(
      code: code,
      statusCode: statusCode,
      detail: const {'facts': <String, Object?>{}},
      message: message,
    );

CourseEntryViewData _entry({String courseId = 'c-1'}) => CourseEntryViewData(
  course: CourseEntryCourseData(
    id: courseId,
    slug: 'canonical-course',
    title: 'Kursen',
    description: null,
    cover: null,
    requiredEnrollmentSource: null,
    premium: true,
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
    type: 'continue',
    enabled: true,
    reasonCode: null,
    reasonText: null,
    price: null,
    action: null,
  ),
  pricing: null,
);

List<Override> _overrides(
  _Repository repository, {
  Future<CourseEntryViewData> Function(String)? courseRead,
}) => [
  authSessionScopeProvider.overrideWithValue(
    const AuthSessionScope.authenticated(userId: 'learner-a', generation: 1),
  ),
  assessmentsRepositoryProvider.overrideWithValue(repository),
  assessmentPresentationTextsProvider.overrideWith(
    (ref) async => neutralAssessmentBundle(),
  ),
  courseEntryViewProvider.overrideWith((ref, id) async {
    if (courseRead != null) return courseRead(id);
    expect(id, 'c-1');
    return _entry();
  }),
];

class _CourseRows extends StatelessWidget {
  const _CourseRows();

  @override
  Widget build(BuildContext context) => const Scaffold(
    key: ValueKey<String>('course-host'),
    body: Column(
      children: [
        CourseSubtestRowSlot(
          courseId: 'c-1',
          lessonId: 'l-3',
          lessonPosition: 3,
        ),
        CourseDiplomaGateRowSlot(courseId: 'c-1'),
      ],
    ),
  );
}

GoRouter _router() => GoRouter(
  initialLocation: '/course',
  routes: [
    GoRoute(path: '/course', builder: (context, state) => const _CourseRows()),
    GoRoute(
      path: RoutePath.assessment,
      builder: (context, state) =>
          Scaffold(body: Text('test ${state.pathParameters['id']}')),
    ),
  ],
);

void main() {
  Future<void> finishSubtest(WidgetTester tester) async {
    await tester.tap(find.byKey(const ValueKey<String>('assessment-start')));
    await tester.pumpAndSettle();
    for (var n = 0; n < 2; n++) {
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-option-1')),
      );
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
      await tester.pumpAndSettle();
    }
  }

  GoRouter destinationRouter({
    String initial = '/assessment/a-1?course=foreign',
  }) => GoRouter(
    initialLocation: initial,
    routes: [
      GoRoute(
        path: '/origin/:kind',
        builder: (context, state) => Scaffold(
          body: TextButton(
            onPressed: () => context.push('/assessment/a-1?course=foreign'),
            child: const Text('open-test'),
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.assessment,
        builder: (context, state) => Scaffold(
          body: AssessmentFlow(
            assessmentId: state.pathParameters['id']!,
            courseId: state.uri.queryParameters['course'],
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.course,
        builder: (context, state) =>
            Scaffold(body: Text('course ${state.pathParameters['slug']}')),
      ),
      GoRoute(
        path: RoutePath.lesson,
        name: AppRoute.lesson,
        builder: (context, state) =>
            Scaffold(body: Text('lesson ${state.pathParameters['id']}')),
      ),
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => const Scaffold(body: Text('home')),
      ),
    ],
  );

  for (final origin in ['course', 'lesson', 'direct']) {
    testWidgets(
      '$origin result returns to server course, ignoring query and stack',
      (tester) async {
        final router = destinationRouter(
          initial: origin == 'direct'
              ? '/assessment/a-1?course=foreign'
              : '/origin/$origin',
        );
        addTearDown(router.dispose);
        final reads = <String>[];
        await tester.pumpWidget(
          ProviderScope(
            overrides: _overrides(
              _Repository(),
              courseRead: (id) async {
                reads.add(id);
                return _entry();
              },
            ),
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pumpAndSettle();
        if (origin != 'direct') {
          await tester.tap(find.text('open-test'));
          await tester.pumpAndSettle();
        }
        await finishSubtest(tester);
        await tester.tap(find.byKey(const ValueKey<String>('assessment-back')));
        await tester.pumpAndSettle();
        expect(reads, ['c-1']);
        expect(
          router.routeInformationProvider.value.uri.path,
          '/course/canonical-course',
        );
        expect(find.text('course canonical-course'), findsOneWidget);
      },
    );
  }

  testWidgets(
    'null course target keeps result readable and offers no false course button',
    (tester) async {
      var reads = 0;
      final router = destinationRouter();
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(
            _Repository(targetCourse: null),
            courseRead: (id) async {
              reads += 1;
              return _entry();
            },
          ),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      await finishSubtest(tester);
      expect(find.text('2 av 2 rätt.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-back')),
        findsNothing,
      );
      expect(reads, 0);
    },
  );

  testWidgets(
    'failed course lookup stays on result and an explicit retry reaches its course',
    (tester) async {
      var reads = 0;
      final router = destinationRouter();
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(
            _Repository(),
            courseRead: (id) async {
              reads += 1;
              if (reads == 1) throw StateError('transport');
              return _entry();
            },
          ),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      await finishSubtest(tester);
      await tester.tap(find.byKey(const ValueKey<String>('assessment-back')));
      await tester.pumpAndSettle();
      expect(find.text('2 av 2 rätt.'), findsOneWidget);
      expect(
        find.text('Resultatet kunde inte hämtas. Försök igen.'),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('assessment-course-return-error')),
        findsOneWidget,
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-course-return-retry')),
      );
      await tester.pumpAndSettle();
      expect(reads, 2);
      expect(find.text('course canonical-course'), findsOneWidget);
    },
  );

  testWidgets('new subtest clears the previous course navigation failure', (
    tester,
  ) async {
    final router = destinationRouter();
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(
          _Repository(passes: false),
          courseRead: (id) async => throw StateError('transport'),
        ),
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await finishSubtest(tester);
    final back = find.byKey(const ValueKey<String>('assessment-back'));
    await tester.ensureVisible(back);
    await tester.tap(back);
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-course-return-error')),
      findsOneWidget,
    );
    final retry = find.byKey(const ValueKey<String>('assessment-retry'));
    await tester.ensureVisible(retry);
    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-question-q-1')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('assessment-course-return-error')),
      findsNothing,
    );
  });

  testWidgets('wrong course identity refuses navigation', (tester) async {
    final router = destinationRouter();
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(
          _Repository(),
          courseRead: (id) async => _entry(courseId: 'foreign'),
        ),
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await finishSubtest(tester);
    await tester.tap(find.byKey(const ValueKey<String>('assessment-back')));
    await tester.pumpAndSettle();
    expect(find.text('2 av 2 rätt.'), findsOneWidget);
    expect(find.text('course canonical-course'), findsNothing);
  });

  testWidgets(
    'late course lookup after leaving cannot redirect the next view',
    (tester) async {
      final held = Completer<CourseEntryViewData>();
      var reads = 0;
      final router = destinationRouter();
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(
            _Repository(),
            courseRead: (id) {
              reads += 1;
              return held.future;
            },
          ),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      await finishSubtest(tester);
      final back = find.byKey(const ValueKey<String>('assessment-back'));
      await tester.tap(back);
      await tester.pump();
      await tester.tap(back);
      await tester.pump();
      expect(reads, 1);
      router.go('/');
      await tester.pumpAndSettle();
      held.complete(_entry());
      await tester.pumpAndSettle();
      expect(find.text('home'), findsOneWidget);
      expect(find.text('course canonical-course'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'late course lookup cannot replace a lesson pushed above the mounted result',
    (tester) async {
      final held = Completer<CourseEntryViewData>();
      final router = destinationRouter();
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(
            _Repository(passes: false),
            courseRead: (id) => held.future,
          ),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();
      await finishSubtest(tester);
      await tester.tap(find.byKey(const ValueKey<String>('assessment-back')));
      await tester.pump();
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-open-lesson-l-3')),
      );
      await tester.pumpAndSettle();
      expect(find.byType(AssessmentFlow, skipOffstage: false), findsOneWidget);
      held.complete(_entry());
      await tester.pumpAndSettle();
      expect(find.text('lesson l-3'), findsOneWidget);
      expect(find.text('course canonical-course'), findsNothing);
      router.pop();
      await tester.pumpAndSettle();
      expect(find.text('1 av 2 rätt.'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  for (final (label, rowText, assessmentId) in [
    ('a sub-test row', 'Redo', 'a-1'),
    ('the diploma row', 'Redo · 26 frågor · alla rätt krävs', 'd-1'),
  ]) {
    testWidgets('$label opens its test on top of the course', (tester) async {
      final repository = _Repository();
      final router = _router();
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(repository),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.text(rowText));
      await tester.pumpAndSettle();
      expect(find.text('test $assessmentId'), findsOneWidget);
      expect(router.canPop(), isTrue);

      router.pop();
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey<String>('course-host')), findsOneWidget);
    });
  }

  testWidgets(
    'a submitted attempt makes the course rows read their gates again',
    (tester) async {
      final repository = _Repository();
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(repository),
          child: const MaterialApp(
            home: Scaffold(
              body: Column(
                children: [
                  CourseSubtestRowSlot(
                    courseId: 'c-1',
                    lessonId: 'l-3',
                    lessonPosition: 3,
                  ),
                  CourseDiplomaGateRowSlot(courseId: 'c-1'),
                  Expanded(child: AssessmentFlow(assessmentId: 'a-1')),
                ],
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(repository.courseReads, 1);
      expect(repository.gateReads, 1);

      await tester.tap(find.byKey(const ValueKey<String>('assessment-start')));
      await tester.pumpAndSettle();
      for (var i = 0; i < 2; i++) {
        await tester.tap(
          find.byKey(const ValueKey<String>('assessment-option-1')),
        );
        await tester.pump();
        await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
        await tester.pumpAndSettle();
      }

      expect(find.text('2 av 2 rätt.'), findsOneWidget);
      expect(repository.courseReads, 2);
      expect(repository.gateReads, 2);
    },
  );

  testWidgets('a wrong answer opens its lesson on top of the test', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/test',
      routes: [
        GoRoute(
          path: '/test',
          builder: (context, state) =>
              const Scaffold(body: AssessmentFlow(assessmentId: 'a-1')),
        ),
        GoRoute(
          path: RoutePath.lesson,
          name: AppRoute.lesson,
          builder: (context, state) =>
              Scaffold(body: Text('lesson ${state.pathParameters['id']}')),
        ),
      ],
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(_Repository(passes: false)),
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('assessment-start')));
    await tester.pumpAndSettle();
    for (var i = 0; i < 2; i++) {
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-option-1')),
      );
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
      await tester.pumpAndSettle();
    }

    await tester.tap(
      find.byKey(const ValueKey<String>('assessment-open-lesson-l-3')),
    );
    await tester.pumpAndSettle();
    expect(find.text('lesson l-3'), findsOneWidget);
    expect(router.canPop(), isTrue);
  });

  testWidgets('The return action on a result opens its course', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/course',
      routes: [
        GoRoute(
          path: RoutePath.course,
          builder: (context, state) => const _CourseRows(),
        ),
        GoRoute(
          path: '/course',
          builder: (context, state) => const _CourseRows(),
        ),
        GoRoute(
          path: '/',
          name: AppRoute.home,
          builder: (context, state) => const Scaffold(body: Text('home')),
        ),
        GoRoute(
          path: RoutePath.assessment,
          builder: (context, state) => Scaffold(
            body: AssessmentFlow(assessmentId: state.pathParameters['id']!),
          ),
        ),
      ],
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(_Repository()),
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Redo'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('assessment-start')));
    await tester.pumpAndSettle();
    for (var i = 0; i < 2; i++) {
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-option-1')),
      );
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
      await tester.pumpAndSettle();
    }

    await tester.tap(find.byKey(const ValueKey<String>('assessment-back')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey<String>('course-host')), findsOneWidget);
    expect(find.text('home'), findsNothing);
  });

  testWidgets('a refresh keeps both rows on screen, with no spinner', (
    tester,
  ) async {
    final repository = _HeldRepository();
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(repository),
        child: MaterialApp(
          home: Scaffold(
            body: Consumer(
              builder: (context, ref, _) => Column(
                children: [
                  const CourseSubtestRowSlot(
                    courseId: 'c-1',
                    lessonId: 'l-3',
                    lessonPosition: 3,
                  ),
                  const CourseDiplomaGateRowSlot(courseId: 'c-1'),
                  TextButton(
                    key: const ValueKey<String>('refresh'),
                    onPressed: () => refreshLearnerAssessmentGates(ref),
                    child: const Text('refresh'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    repository.hold = Completer<void>();
    await tester.tap(find.byKey(const ValueKey<String>('refresh')));
    await tester.pump();
    await tester.pump();
    expect(find.text('Redo'), findsOneWidget);
    expect(find.text('Redo · 26 frågor · alla rätt krävs'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);

    repository.hold!.complete();
    await tester.pumpAndSettle();
    expect((repository.courseReads, repository.gateReads), (2, 2));
  });

  Widget slots(_Repository repository) => ProviderScope(
    overrides: _overrides(repository),
    child: const MaterialApp(
      home: Scaffold(
        body: Column(
          children: [
            CourseSubtestRowSlot(
              courseId: 'c-1',
              lessonId: 'l-3',
              lessonPosition: 3,
            ),
            CourseDiplomaGateRowSlot(
              courseId: 'c-1',
              assessmentRowsAvailable: true,
              errorText: 'Provet kunde inte hämtas. Försök igen.',
              retryText: 'Försök igen',
            ),
          ],
        ),
      ),
    ),
  );

  testWidgets('a course the learner cannot read shows no rows and no box', (
    tester,
  ) async {
    await tester.pumpWidget(
      slots(
        _RefusingRepository(
          courseError: _refusal(
            403,
            'assessment_access_denied',
            'Du har inte tillgång till det här provet.',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(
      find.text('Du har inte tillgång till det här provet.'),
      findsNothing,
    );
    expect(find.text('Försök igen'), findsNothing);
    expect(find.byType(CourseDiplomaGateRow), findsNothing);
    expect(find.byType(CourseSubtestRow), findsNothing);
  });

  testWidgets('a family without a diploma test shows no diploma row', (
    tester,
  ) async {
    await tester.pumpWidget(
      slots(
        _RefusingRepository(
          gateError: _refusal(
            404,
            'assessment_not_found',
            'Provet kunde inte hittas.',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Provet kunde inte hittas.'), findsNothing);
    expect(find.text('Försök igen'), findsNothing);
    expect(find.byType(CourseDiplomaGateRow), findsNothing);
    expect(find.byType(CourseSubtestRow), findsOneWidget);
  });

  testWidgets('a failed read keeps the retry view, not a bare box', (
    tester,
  ) async {
    await tester.pumpWidget(
      slots(_RefusingRepository(courseError: StateError('transport'))),
    );
    await tester.pumpAndSettle();
    expect(find.text('Provet kunde inte hämtas. Försök igen.'), findsOneWidget);
    expect(find.text('Försök igen'), findsOneWidget);
    expect(find.byType(AssessmentAsyncView), findsOneWidget);
  });
}
