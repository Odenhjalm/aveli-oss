import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'assessment_test_fixtures.dart';


const Map<String, String> _texts = <String, String>{
  'assessment.learner.subtest.row.title':
      'Delprov {n} · efter lektion {lektion} · {antal} frågor',
  'assessment.learner.subtest.row.locked':
      'Låst · markera lektion {lektion} som klar först',
  'assessment.learner.subtest.row.ready': 'Redo',
  'assessment.learner.subtest.row.passed':
      'Klart · {rätt} av {antal} rätt · {datum}',
  'assessment.learner.subtest.row.retired':
      'Stängt · läraren publicerar en ny version',
  'assessment.learner.gate.row.title': 'Diplomprov · Diplomerad {titel}',
  'assessment.learner.gate.row.locked': 'Låst · {saknas}',
  'assessment.learner.gate.row.ready':
      'Redo · {antal} frågor · alla rätt krävs',
  'assessment.learner.gate.row.passed': 'Klart · diplom utfärdat {datum}',
  'assessment.learner.gate.saknas.lessons': '{lektioner} lektioner kvar',
  'assessment.learner.gate.saknas.subtests': '{delprov} delprov kvar',
  'assessment.learner.gate.saknas.lessons_and_subtests':
      '{lektioner} lektioner och {delprov} delprov kvar',
};

SurfaceTextBundle _bundle() => SurfaceTextBundle.parse(
  <Object?>[
    <String, Object?>{
      'bundle_id': 'assessment.learner.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': _texts,
    },
  ],
  bundleIds: const <String>{'assessment.learner.v1'},
);

CourseAssessmentRow _row(String state, {bool retired = false}) =>
    CourseAssessmentRow.fromResponse(<String, Object?>{
      'assessment': <String, Object?>{
        'id': 'a-1',
        'scope': 'lesson',
        'title': 'Delprov',
        'course_id': 'c-1',
        'lesson_id': 'l-3',
        'served_question_count': 5,
      },
      'version': <String, Object?>{'id': 'v-1', 'version': 1},
      'state': retired ? 'locked' : state,
      'after_lesson_position': 3,
      'presentation': rowPresentation(
        status: retired
            ? 'Stängt · läraren publicerar en ny version'
            : state == 'passed'
            ? 'Klart · 5 av 5 rätt · 20 september 2026'
            : state == 'locked'
            ? 'Låst · markera lektion 3 som klar först'
            : 'Redo',
      ),
      'items': <Object?>[
        if (retired)
          <String, Object?>{
            'kind': 'subtest',
            'id': 'a-1',
            'state': 'must_republish',
            'presentation': {
              'status': 'Be läraren publicera om provet.',
            },
          },
      ],
      'passed_at': state == 'passed' ? '2026-09-20T10:00:00+00:00' : null,
    });

DiplomaGatePayload _gate(String state) =>
    DiplomaGatePayload.fromResponse(<String, Object?>{
      'course_family_id': 'f-1',
      'assessment': <String, Object?>{
        'id': 'd-1',
        'scope': 'family',
        'title': 'Diplomprov',
        'course_id': null,
        'lesson_id': null,
        'served_question_count': 30,
      },
      'version': null,
      'state': state,
      'learner_state': state,
      'issuance_readiness': {'state': 'ready', 'refusals': []},
      'presentation': {
        'title': 'Diplomprov · Diplomerad Änglahealer',
        'status': state == 'locked'
            ? 'Låst · Lektioner kvar: 3 · Delprov kvar: 2'
            : state == 'ready'
            ? 'Redo · 30 frågor · alla rätt krävs'
            : 'Klart · diplom utfärdat 20 september 2026',
        'intro_title': 'Diplomprov',
        'intro_body': '30 frågor från hela utbildningen.',
      },
      'credential_title': 'Änglahealer',
      'text_bundles': <Object?>[
        <String, Object?>{
          'bundle_id': 'assessment.learner.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'abc',
          'texts': _texts,
        },
      ],
      if (state == 'locked')
        'checklist': <Object?>[
          <String, Object?>{
            'course_id': 'c-3',
            'title': 'Steg 3',
            'items': <Object?>[
              <String, Object?>{
                'kind': 'lesson',
                'id': 'l-41',
                'state': 'not_completed',
                'presentation': {'status': 'Inte klar'},
              },
              <String, Object?>{
                'kind': 'lesson',
                'id': 'l-42',
                'state': 'not_completed',
                'presentation': {'status': 'Inte klar'},
              },
              <String, Object?>{
                'kind': 'lesson',
                'id': 'l-43',
                'state': 'not_completed',
                'presentation': {'status': 'Inte klar'},
              },
              <String, Object?>{
                'kind': 'subtest',
                'id': 'a-3',
                'state': 'not_completed',
                'presentation': {'status': 'Inte klar'},
              },
              <String, Object?>{
                'kind': 'subtest',
                'id': 'a-4',
                'state': 'locked',
                'presentation': {'status': 'Låst'},
              },
            ],
          },
        ],
      if (state == 'ready') ...<String, Object?>{
        'draw_size': 30,
        'cooldown_hours': 24,
        'examiner_signature_name': 'Demo',
        'conduct_text_version': 1,
      },
      if (state == 'passed') ...<String, Object?>{
        'credential': null,
        'passed_at': '2026-09-20T10:00:00+00:00',
      },
    });

Widget _app(Widget child) => MaterialApp(
  home: Scaffold(body: ListView(children: [child])),
);

void main() {
  testWidgets('locked course rows fade text within an opaque surface', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          backgroundColor: Colors.black,
          body: ListView(
            children: [
              CourseSubtestRow(
                row: _row('locked'),
                text: _bundle(),
                onOpen: () {},
              ),
              CourseDiplomaGateRow(gate: _gate('locked'), onOpen: () {}),
            ],
          ),
        ),
      ),
    );
    for (final key in ['course-subtest-row-a-1', 'course-diploma-gate-row']) {
      final context = tester.element(find.byKey(ValueKey(key)));
      final material = context.findAncestorWidgetOfExactType<Material>()!;
      final opacity = context.findAncestorWidgetOfExactType<Opacity>()!;
      expect(material.color, Colors.white);
      final foreground = Color.alphaBlend(
        Colors.black.withValues(alpha: opacity.opacity),
        material.color!,
      );
      expect(
        (material.color!.computeLuminance() + 0.05) /
            (foreground.computeLuminance() + 0.05),
        greaterThanOrEqualTo(4.5),
      );
      final materialContext = tester.element(find.byWidget(material));
      expect(materialContext.findAncestorWidgetOfExactType<Opacity>(), isNull);
    }
  });
  testWidgets('a locked sub-test row says locked with the lesson to finish', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(
        CourseSubtestRow(
          row: _row('locked'),
          ordinal: 1,
          lessonPosition: 3,
          text: _bundle(),
          onOpen: () => fail('a locked row never opens'),
        ),
      ),
    );
    expect(find.text('Delprov 1 · efter lektion 3 · 5 frågor'), findsOneWidget);
    expect(
      find.text('Låst · markera lektion 3 som klar först'),
      findsOneWidget,
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('course-subtest-row-a-1')),
    );
    await tester.pump();
    expect(find.byType(SnackBar), findsOneWidget);
  });

  testWidgets('a ready row opens, a passed row carries the date, a retired '
      'row says so', (tester) async {
    var opened = 0;
    await tester.pumpWidget(
      _app(
        Column(
          children: [
            CourseSubtestRow(
              row: _row('ready'),
              ordinal: 1,
              lessonPosition: 3,
              text: _bundle(),
              onOpen: () => opened += 1,
            ),
            CourseSubtestRow(
              row: _row('passed'),
              ordinal: 2,
              lessonPosition: 5,
              text: _bundle(),
              onOpen: () {},
            ),
            CourseSubtestRow(
              row: _row('passed', retired: true),
              ordinal: 3,
              lessonPosition: 7,
              text: _bundle(),
              onOpen: () {},
            ),
          ],
        ),
      ),
    );
    expect(find.text('Redo'), findsOneWidget);
    expect(
      find.text('Klart · 5 av 5 rätt · 20 september 2026'),
      findsOneWidget,
    );
    expect(
      find.text('Stängt · läraren publicerar en ny version'),
      findsOneWidget,
    );
    await tester.tap(find.text('Redo'));
    expect(opened, 1);
  });

  testWidgets('the diploma row renders the backend missing summary', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(CourseDiplomaGateRow(gate: _gate('locked'), onOpen: () {})),
    );
    expect(find.text('Diplomprov · Diplomerad Änglahealer'), findsOneWidget);
    expect(
      find.text('Låst · Lektioner kvar: 3 · Delprov kvar: 2'),
      findsOneWidget,
    );
  });

  testWidgets('the diploma row ready opens and passed carries the date', (
    tester,
  ) async {
    var opened = 0;
    await tester.pumpWidget(
      _app(
        Column(
          children: [
            CourseDiplomaGateRow(
              gate: _gate('ready'),
              onOpen: () => opened += 1,
            ),
            CourseDiplomaGateRow(gate: _gate('passed'), onOpen: () {}),
          ],
        ),
      ),
    );
    expect(find.text('Redo · 30 frågor · alla rätt krävs'), findsOneWidget);
    expect(
      find.text('Klart · diplom utfärdat 20 september 2026'),
      findsOneWidget,
    );
    await tester.tap(find.text('Redo · 30 frågor · alla rätt krävs'));
    expect(opened, 1);
  });

  testWidgets('the row of an issued diploma opens the own diploma page', (
    tester,
  ) async {
    final router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (_, _) => Scaffold(
            body: CourseDiplomaGateRow(
              gate: _gate('passed'),
              onOpen: () => fail('a passed diploma test is not opened again'),
            ),
          ),
        ),
        GoRoute(
          path: RoutePath.ownDiploma,
          builder: (_, state) =>
              Text('diploma of ${state.pathParameters['familyId']}'),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.tap(
      find.byKey(const ValueKey<String>('course-diploma-gate-row')),
    );
    await tester.pumpAndSettle();
    expect(find.text('diploma of f-1'), findsOneWidget);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('row text ignores local ordinal and lesson hints', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(
        CourseSubtestRow(
          row: _row('ready'),
          ordinal: 999,
          lessonPosition: 888,
          text: _bundle(),
          onOpen: () {},
        ),
      ),
    );
    expect(find.text('Delprov 1 · efter lektion 3 · 5 frågor'), findsOneWidget);
    expect(find.textContaining('999'), findsNothing);
    expect(find.textContaining('888'), findsNothing);
  });
}
