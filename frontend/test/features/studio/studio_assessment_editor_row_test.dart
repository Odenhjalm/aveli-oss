import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_extras.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_editor_row.dart';
import '../assessments/assessment_test_fixtures.dart';


const Map<String, String> _texts = <String, String>{
  ...neutralAssessmentTexts,
  'assessment.studio.section.title': 'Delprov och diplomprov',
  'assessment.studio.bank.status':
      'Frågor i banken: {n} · Publicerade prov: {publicerade} av {antal}',
};

List<Object?> _bundles() => <Object?>[
  <String, Object?>{
    'bundle_id': 'assessment.studio.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'abc',
    'texts': _texts,
  },
];

Map<String, Object?> _family({bool intro = false}) => <String, Object?>{
  'is_intro_course': intro,
  'is_step': !intro,
  'is_last_course': false,
  'diploma_eligible': true,
  'premium_step': intro ? null : {'index': 1, 'total': 2},
  'last_course': {'id': 'c-2', 'title': 'Steg 2'},
  'diploma_assessment': {'id': 'd-1', 'title': 'Diplomprov'},
  'presentation': <String, String>{},
};

Map<String, Object?> _read({Map<String, Object?>? family, bool old = false}) =>
    <String, Object?>{
      'course_id': 'c-1',
      'course_family_id': 'f-1',
      'assessments': <Object?>[],
      if (!old) 'family': family ?? _family(),
      'family_assessment': null,
      'credential_definition': null,
      'lesson_options': <Object?>[],
      'presentation': <String, String>{
        'bank_status': 'Frågor i banken: 12 · Publicerade prov: 0 av 1',
      },
      'text_bundles': _bundles(),
    };

class _Fake implements StudioAssessmentsRepository {
  _Fake(this.read);

  Map<String, Object?> read;
  Object? loadError;
  int courseReads = 0;

  @override
  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    courseReads += 1;
    if (loadError case final Object error) throw error;
    return StudioCourseAssessmentsPayload.fromResponse(read);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('the row reads the course and nothing else');
}

class _Opened {
  String? courseId;
  Object? extra;
}

Widget _app(
  _Fake repository, {
  String currentUserId = 't-1',
  _Opened? opened,
  String? courseTitle = 'Steg 1',
  String? requiredEnrollmentSource,
}) {
  final router = GoRouter(
    initialLocation: '/editor',
    routes: [
      GoRoute(
        path: '/editor',
        builder: (context, state) => Scaffold(
          key: const ValueKey<String>('editor-host'),
          body: StudioAssessmentEditorRow(
            courseId: 'c-1',
            familyTeacherId: 't-1',
            currentUserId: currentUserId,
            courseTitle: courseTitle,
            requiredEnrollmentSource: requiredEnrollmentSource,
          ),
        ),
      ),
      GoRoute(
        path: RoutePath.studioDiplomering,
        builder: (context, state) {
          opened?.courseId = state.uri.queryParameters['kurs'];
          expect(state.uri.queryParameters['vy'], 'steg');
          expect(state.uri.queryParameters['utbildning'], 'f-1');
          opened?.extra = state.extra;
          return const Scaffold(key: ValueKey<String>('window-stub'));
        },
      ),
    ],
  );
  return ProviderScope(
    overrides: [
      assessmentPresentationTextsProvider.overrideWith(
        (ref) async => neutralAssessmentBundle(),
      ),
      studioAssessmentsRepositoryProvider.overrideWithValue(repository),
    ],
    child: MaterialApp.router(routerConfig: router),
  );
}

void main() {
  testWidgets('the row shows the server bank status and the window button', (
    tester,
  ) async {
    await tester.pumpWidget(_app(_Fake(_read())));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-section')),
      findsOneWidget,
    );
    expect(
      find.text('Frågor i banken: 12 · Publicerade prov: 0 av 1'),
      findsOneWidget,
    );
    expect(find.text('Delprov och diplomprov'), findsOneWidget);
  });

  testWidgets('the button pushes the window route with the course id', (
    tester,
  ) async {
    final opened = _Opened();
    await tester.pumpWidget(_app(_Fake(_read()), opened: opened));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey<String>('assessment-window-open')),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey<String>('window-stub')), findsOneWidget);
    expect(opened.courseId, 'c-1');
    expect(
      (opened.extra as StudioAssessmentWindowRouteArgs).courseTitle,
      'Steg 1',
    );
  });

  testWidgets('the intro course has no row', (tester) async {
    await tester.pumpWidget(_app(_Fake(_read(family: _family(intro: true)))));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-section-absent')),
      findsOneWidget,
    );
    expect(find.text('Delprov och diplomprov'), findsNothing);
  });

  testWidgets(
    'the intro course marked by its enrollment source has no row and no read',
    (tester) async {
      final repository = _Fake(_read());
      await tester.pumpWidget(
        _app(repository, requiredEnrollmentSource: 'intro'),
      );
      await tester.pump();
      expect(
        find.byKey(const ValueKey<String>('assessment-section-absent')),
        findsOneWidget,
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-section-absent')),
        findsOneWidget,
      );
      expect(find.text('Delprov och diplomprov'), findsNothing);
      expect(repository.courseReads, 0);
    },
  );

  testWidgets('the row is absent for a teacher who does not own the family', (
    tester,
  ) async {
    final repository = _Fake(_read());
    await tester.pumpWidget(_app(repository, currentUserId: 't-2'));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-section-absent')),
      findsOneWidget,
    );
    expect(repository.courseReads, 0);
  });

  testWidgets('the old server without family gets the row as the card was', (
    tester,
  ) async {
    await tester.pumpWidget(_app(_Fake(_read(old: true))));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-section')),
      findsOneWidget,
    );
  });

  testWidgets('a failed read shows the catalog recovery and retries', (
    tester,
  ) async {
    final repository = _Fake(_read())..loadError = StateError('raw-load-code');
    await tester.pumpWidget(_app(repository));
    await tester.pumpAndSettle();
    expect(
      find.text(neutralAssessmentTexts['assessment.studio.load_failed']!),
      findsOneWidget,
    );
    expect(find.textContaining('raw-load-code'), findsNothing);
    repository.loadError = null;
    await tester.tap(find.text('Försök igen'));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-section')),
      findsOneWidget,
    );
  });
}
