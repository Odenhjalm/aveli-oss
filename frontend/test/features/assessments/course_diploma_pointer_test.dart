import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/shared/utils/slug_validator.dart';
import 'assessment_test_fixtures.dart';


const _lastCourseId = 'de23940d-187d-57aa-82ae-4c0b9e98f26b';
const _lastCourseSlug = 'kurs-c';

Map<String, Object?> _pointer({
  required bool published,
  bool last = false,
  bool exists = true,
}) => <String, Object?>{
  'exists': exists,
  'published': published,
  'last_step_index': 2,
  'last_course_id': _lastCourseId,
  'last_course_title': 'Steg 2',
  'this_step_index': last ? 2 : 1,
  'subtests_remaining_in_course': published ? 1 : 0,
  'step_end_target': published
      ? <String, Object?>{'kind': 'subtest', 'assessment_id': 'a-1'}
      : <String, Object?>{'kind': 'none', 'assessment_id': null},
  'presentation': published && !last
      ? <String, Object?>{
          'row': 'Diplomprov efter steg 2 · Delprov kvar i det här steget: 1',
          'step_end': 'Gör delprovet för steg 1',
        }
      : published
      ? <String, Object?>{'step_end': 'Gör delprovet för steg 2'}
      : <String, Object?>{},
};

Map<String, Object?> _courseRow() => <String, Object?>{
  'assessment': <String, Object?>{
    'id': 'a-1',
    'scope': 'course',
    'title': 'Delprov efter kursen',
    'course_id': 'c-1',
    'lesson_id': null,
    'served_question_count': 5,
  },
  'version': <String, Object?>{'id': 'v-1', 'version': 1},
  'state': 'locked',
  'after_lesson_position': 3,
  'step_number': 1,
  'presentation': <String, Object?>{
    'title': 'Delprov för steg 1 · 5 frågor',
    'status': 'Låst · lektioner kvar i steget: 3',
    'intro_title': 'Delprov för steg 1',
    'purpose':
        'Delprovet visar att du har tagit till dig steget. Alla delprov ska vara klara före diplomprovet.',
    'intro_body': '5 frågor. Alla rätt krävs.',
  },
  'items': <Object?>[],
  'passed_at': null,
};

Map<String, Object?> _coursePayload({
  required bool last,
  Map<String, Object?>? pointer,
  bool oldServer = false,
}) => <String, Object?>{
  'course_id': 'c-1',
  'course_family_id': 'f-1',
  'is_family_last_course': last,
  if (!oldServer) 'diploma_pointer': pointer,
  'assessments': <Object?>[_courseRow()],
  'text_bundles': learnerTestBundles(),
};

Map<String, Object?> _gatePayload({bool published = true}) => <String, Object?>{
  'course_family_id': 'f-1',
  'assessment': <String, Object?>{
    'id': 'd-1',
    'scope': 'family',
    'title': 'Diplomprov',
    'course_id': null,
    'lesson_id': null,
    'served_question_count': 26,
  },
  'version': published ? <String, Object?>{'id': 'v-9', 'version': 1} : null,
  'state': published ? 'ready' : 'locked',
  'learner_state': published ? 'ready' : 'locked',
  'issuance_readiness': published
      ? {'state': 'ready', 'refusals': []}
      : {
          'state': 'blocked',
          'refusals': [
            {
              'code': 'version_not_approved',
              'facts': <String, Object?>{},
              'message': 'Diplomprovet är inte redo ännu',
            },
          ],
          'presentation': {
            'title': 'Diplomprovet är inte redo ännu',
            'body': 'Läraren eller Aveli behöver slutföra förberedelserna.',
          },
        },
  'presentation': {
    'title': 'Diplomprov',
    'status': published
        ? 'Redo · 26 frågor · alla rätt krävs'
        : 'Diplomprovet är inte redo ännu',
    'intro_title': 'Diplomprov',
    'intro_body': '26 frågor från hela utbildningen.',
  },
  'credential_title': published ? 'Änglahealer' : null,
  if (!published) 'checklist': <Object?>[],
  if (published) ...<String, Object?>{
    'draw_size': 26,
    'cooldown_hours': 24,
    'examiner_signature_name': 'Demo',
    'conduct_text_version': 1,
  },
  'text_bundles': learnerTestBundles(),
};

class _Repository implements AssessmentsRepository {
  _Repository({required this.course, this.gatePublished = true});

  final Map<String, Object?> course;
  final bool gatePublished;
  int courseReads = 0;
  int gateReads = 0;

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    return CourseAssessmentsPayload.fromResponse(course);
  }

  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    gateReads += 1;
    return DiplomaGatePayload.fromResponse(
      _gatePayload(published: gatePublished),
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected assessments call');
}

CourseEntryViewData _entryView({required String slug}) => CourseEntryViewData(
  course: CourseEntryCourseData(
    id: _lastCourseId,
    slug: slug,
    title: 'Steg 2',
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

class _EntryGate {
  Completer<void>? pending;

  void hold() => pending = Completer<void>();

  void release() {
    pending?.complete();
    pending = null;
  }
}

List<Override> _overrides(
  _Repository repository, {
  List<String>? entryReads,
  Object? entryError,
  _EntryGate? entryGate,
}) => [
  authSessionScopeProvider.overrideWithValue(
    const AuthSessionScope.authenticated(userId: 'learner-a', generation: 1),
  ),
  assessmentsRepositoryProvider.overrideWithValue(repository),
  assessmentPresentationTextsProvider.overrideWith(
    (ref) async => neutralAssessmentBundle(),
  ),
  courseEntryViewProvider.overrideWith((ref, courseIdOrSlug) async {
    entryReads?.add(courseIdOrSlug);
    if (entryGate?.pending case final pending?) await pending.future;
    if (entryError case final Object error) throw error;
    return _entryView(slug: _lastCourseSlug);
  }),
];

GoRoute _courseRoute(List<String> observed) => GoRoute(
  path: RoutePath.course,
  builder: (context, state) {
    observed.add(state.uri.path);
    final slug = state.pathParameters['slug']!;
    if (!isValidSlug(slug)) return const SizedBox.shrink();
    return Scaffold(body: Text('course $slug'));
  },
);

GoRouter _stepRouter({
  required Widget Function(BuildContext context) host,
  required List<String> observed,
}) => GoRouter(
  initialLocation: '/step',
  routes: [
    GoRoute(
      path: '/step',
      builder: (context, state) => Scaffold(
        key: const ValueKey<String>('step-host'),
        body: host(context),
      ),
    ),
    _courseRoute(observed),
  ],
);

Future<void> _falls(
  WidgetTester tester, {
  required String claim,
  required Future<void> Function(WidgetTester tester) check,
  required Widget built,
  required Widget broken,
}) async {
  await tester.pumpWidget(built);
  await tester.pumpAndSettle();
  await check(tester);

  await tester.pumpWidget(const SizedBox());
  await tester.pumpWidget(broken);
  await tester.pumpAndSettle();
  var fell = false;
  try {
    await check(tester);
  } on TestFailure {
    fell = true;
  }
  expect(
    fell,
    isTrue,
    reason: 'the check for "$claim" did not fall on the broken subject',
  );
}

Widget _slots(_Repository repository) => ProviderScope(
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
        ],
      ),
    ),
  ),
);

const _pointerRowText =
    'Diplomprov efter steg 2 · Delprov kvar i det här steget: 1';
const _absentKey = ValueKey<String>('course-diploma-row-absent');
const _pointerKey = ValueKey<String>('course-diploma-pointer-row');

void main() {
  testWidgets(
    'the last course with an unpublished diploma test shows no diploma row and reads no gate',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(
          last: true,
          pointer: _pointer(published: false, last: true),
        ),
        gatePublished: false,
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byType(CourseDiplomaGateRow), findsNothing);
      expect(find.byKey(_absentKey), findsOneWidget);
      expect(find.text('Diplomprovet är inte redo ännu'), findsNothing);
      expect(repository.gateReads, 0);
    },
  );

  testWidgets(
    'the last course with a published diploma test shows the diploma row',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(
          last: true,
          pointer: _pointer(published: true, last: true),
        ),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byType(CourseDiplomaGateRow), findsOneWidget);
      expect(find.text('Redo · 26 frågor · alla rätt krävs'), findsOneWidget);
      expect(find.byKey(_pointerKey), findsNothing);
      expect(repository.gateReads, 1);
    },
  );

  testWidgets(
    'a step that is not last shows the server pointer row when the diploma test is published',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: false, pointer: _pointer(published: true)),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byKey(_pointerKey), findsOneWidget);
      expect(find.text(_pointerRowText), findsOneWidget);
      expect(find.byType(CourseDiplomaGateRow), findsNothing);
      expect(repository.gateReads, 0);
    },
  );

  testWidgets(
    'a step that is not last shows nothing while the diploma test is unpublished',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(
          last: false,
          pointer: _pointer(published: false),
        ),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byKey(_pointerKey), findsNothing);
      expect(find.byType(CourseDiplomaGateRow), findsNothing);
      expect(find.textContaining('Diplomprov'), findsNothing);
      expect(repository.gateReads, 0);
    },
  );

  testWidgets(
    'a family without a diploma test shows no row and reads no gate',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(
          last: false,
          pointer: _pointer(published: false, exists: false),
        ),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byKey(_pointerKey), findsNothing);
      expect(find.byType(CourseDiplomaGateRow), findsNothing);
      expect(repository.gateReads, 0);
    },
  );

  testWidgets('the pointer row opens the last course page on top of the step', (
    tester,
  ) async {
    final repository = _Repository(
      course: _coursePayload(last: false, pointer: _pointer(published: true)),
    );
    final observed = <String>[];
    final entryReads = <String>[];
    final router = _stepRouter(
      host: (_) => const CourseDiplomaGateRowSlot(courseId: 'c-1'),
      observed: observed,
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: _overrides(repository, entryReads: entryReads),
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(_pointerKey));
    await tester.pumpAndSettle();
    expect(entryReads, [_lastCourseId]);
    expect(observed, ['/course/$_lastCourseSlug']);
    expect(find.text('course $_lastCourseSlug'), findsOneWidget);
    expect(router.canPop(), isTrue);

    router.pop();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey<String>('step-host')), findsOneWidget);
    expect(find.text(_pointerRowText), findsOneWidget);
  });

  testWidgets(
    'the pointer row pushes the last course by its slug, never by its id',
    (tester) async {
      expect(isValidSlug(_lastCourseId), isFalse);
      final repository = _Repository(
        course: _coursePayload(last: false, pointer: _pointer(published: true)),
      );
      final observed = <String>[];
      final builtRouter = _stepRouter(
        host: (_) => const CourseDiplomaGateRowSlot(courseId: 'c-1'),
        observed: observed,
      );
      addTearDown(builtRouter.dispose);
      final brokenPointer = DiplomaPointer.fromResponse(
        _pointer(published: true),
      );
      final brokenRouter = _stepRouter(
        host: (context) => CourseDiplomaPointerRow(
          pointer: brokenPointer,
          onOpen: () => context.push(RoutePath.courseWithSlug(_lastCourseId)),
        ),
        observed: observed,
      );
      addTearDown(brokenRouter.dispose);
      await _falls(
        tester,
        claim:
            'the pointer row pushes the last course by its slug, never by its id',
        built: ProviderScope(
          overrides: _overrides(repository),
          child: MaterialApp.router(routerConfig: builtRouter),
        ),
        broken: MaterialApp.router(routerConfig: brokenRouter),
        check: (tester) async {
          observed.clear();
          await tester.tap(find.byKey(_pointerKey));
          await tester.pumpAndSettle();
          expect(
            observed.where((path) => path.contains(_lastCourseId)),
            isEmpty,
          );
          expect(observed, ['/course/$_lastCourseSlug']);
          expect(find.text('course $_lastCourseSlug'), findsOneWidget);
        },
      );
    },
  );

  testWidgets(
    'a second tap during the slug lookup opens the last course once',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: false, pointer: _pointer(published: true)),
      );
      final observed = <String>[];
      final entryReads = <String>[];
      final gate = _EntryGate();
      final builtRouter = _stepRouter(
        host: (_) => const CourseDiplomaGateRowSlot(courseId: 'c-1'),
        observed: observed,
      );
      addTearDown(builtRouter.dispose);
      final brokenPointer = DiplomaPointer.fromResponse(
        _pointer(published: true),
      );
      final brokenRouter = _stepRouter(
        host: (_) => Consumer(
          builder: (context, ref, _) => CourseDiplomaPointerRow(
            pointer: brokenPointer,
            onOpen: () => unawaited(() async {
              final view = await ref.read(
                courseEntryViewProvider(_lastCourseId).future,
              );
              if (!context.mounted) return;
              unawaited(
                context.push(RoutePath.courseWithSlug(view.course.slug)),
              );
            }()),
          ),
        ),
        observed: observed,
      );
      addTearDown(brokenRouter.dispose);
      await _falls(
        tester,
        claim: 'a second tap during the slug lookup opens the last course once',
        built: ProviderScope(
          overrides: _overrides(
            repository,
            entryReads: entryReads,
            entryGate: gate,
          ),
          child: MaterialApp.router(routerConfig: builtRouter),
        ),
        broken: ProviderScope(
          overrides: _overrides(
            repository,
            entryReads: entryReads,
            entryGate: gate,
          ),
          child: MaterialApp.router(routerConfig: brokenRouter),
        ),
        check: (tester) async {
          observed.clear();
          entryReads.clear();
          gate.hold();
          await tester.tap(find.byKey(_pointerKey));
          await tester.pump();
          await tester.tap(find.byKey(_pointerKey));
          await tester.pump();
          expect(observed, isEmpty);
          gate.release();
          await tester.pumpAndSettle();
          expect(entryReads, [_lastCourseId]);
          expect(observed, ['/course/$_lastCourseSlug']);
          expect(find.text('course $_lastCourseSlug'), findsOneWidget);
          final router = GoRouter.of(
            tester.element(find.text('course $_lastCourseSlug')),
          );
          router.pop();
          await tester.pumpAndSettle();
          expect(
            find.byKey(const ValueKey<String>('step-host')),
            findsOneWidget,
          );
          expect(router.canPop(), isFalse);
        },
      );
    },
  );

  testWidgets(
    'a failed slug lookup leaves the learner on the step with the recovery text',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: false, pointer: _pointer(published: true)),
      );
      final observed = <String>[];
      final entryReads = <String>[];
      final router = _stepRouter(
        host: (_) => const CourseDiplomaGateRowSlot(courseId: 'c-1'),
        observed: observed,
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: _overrides(
            repository,
            entryReads: entryReads,
            entryError: StateError('entry view unavailable'),
          ),
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(_pointerKey));
      await tester.pumpAndSettle();
      expect(entryReads, [_lastCourseId]);
      expect(observed, isEmpty);
      expect(router.canPop(), isFalse);
      expect(find.byKey(const ValueKey<String>('step-host')), findsOneWidget);
      expect(find.text(_pointerRowText), findsOneWidget);
      expect(
        find.text(neutralAssessmentTexts['assessment.learner.load_failed']!),
        findsOneWidget,
      );
      expect(find.textContaining('entry view unavailable'), findsNothing);
    },
  );

  testWidgets(
    'an old course read without diploma_pointer keeps today diploma slot on the last course',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: true, oldServer: true),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byType(CourseDiplomaGateRow), findsOneWidget);
      expect(find.text('Redo · 26 frågor · alla rätt krävs'), findsOneWidget);
      expect(find.byKey(_pointerKey), findsNothing);
      expect(repository.gateReads, 1);
    },
  );

  testWidgets(
    'an old course read on a step that is not last shows no diploma row as today',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: false, oldServer: true),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.byKey(_pointerKey), findsNothing);
      expect(find.byType(CourseDiplomaGateRow), findsNothing);
      expect(repository.gateReads, 0);
    },
  );

  testWidgets(
    'a course-scope sub-test row shows the server step words after the last lesson',
    (tester) async {
      final repository = _Repository(
        course: _coursePayload(last: false, pointer: _pointer(published: true)),
      );
      await tester.pumpWidget(_slots(repository));
      await tester.pumpAndSettle();
      expect(find.text('Delprov för steg 1 · 5 frågor'), findsOneWidget);
      expect(find.text('Låst · lektioner kvar i steget: 3'), findsOneWidget);
      expect(find.textContaining('efter lektion'), findsNothing);
      expect(find.textContaining('Delprov efter kursen'), findsNothing);
    },
  );
}
