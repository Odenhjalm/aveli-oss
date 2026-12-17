import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/diploma_checklist_sheet.dart';
import 'package:aveli/features/pro/member/pro_member_element.dart';
import 'package:aveli/features/pro/member/pro_member_providers.dart';
import 'family_flow_test_support.dart' show DarkProRepository;


const Map<String, String> _texts = <String, String>{
  'assessment.learner.gate.checklist.title': 'Innan diplomprovet',
  'assessment.learner.gate.checklist.course_done':
      'alla lektioner och delprov klara',
  'assessment.learner.gate.checklist.cta': 'Fortsätt där du var',
  'assessment.learner.gate.item.open': 'Öppna',
  'assessment.learner.gate.item.do': 'Gör',
  'assessment.learner.gate.item.locked': 'Låst',
  'assessment.learner.gate.item.not_completed': 'Inte klar',
  'assessment.learner.gate.item.cannot_complete':
      'Lektionsinnehåll saknas. Kontakta läraren.',
  'assessment.learner.gate.item.must_republish':
      'Be läraren publicera om provet.',
};

DiplomaGatePayload _gate() => DiplomaGatePayload.fromResponse(<String, Object?>{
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
  'state': 'locked',
  'learner_state': 'locked',
  'issuance_readiness': {'state': 'ready', 'refusals': []},
  'presentation': {
    'title': 'Diplomprov',
    'status': 'Låst',
    'intro_title': 'Diplomprov',
    'intro_body': '30 frågor från hela utbildningen.',
  },
  'credential_title': 'Änglahealer',
  'checklist': <Object?>[
    <String, Object?>{
      'course_id': 'c-1',
      'title': 'Steg 1',
      'items': <Object?>[],
    },
    <String, Object?>{
      'course_id': 'c-3',
      'title': 'Steg 3',
      'items': <Object?>[
        <String, Object?>{
          'kind': 'lesson',
          'id': 'l-41',
          'state': 'not_completed',
          'title': 'Avslutning',
          'presentation': {'status': 'Inte klar'},
        },
        <String, Object?>{
          'kind': 'subtest',
          'id': 'a-3',
          'state': 'not_completed',
          'title': 'Delprov 3',
          'presentation': {'status': 'Inte klar'},
        },
        <String, Object?>{
          'kind': 'subtest',
          'id': 'a-4',
          'state': 'locked',
          'title': 'Delprov 4',
          'presentation': {'status': 'Låst'},
        },
      ],
    },
  ],
  'text_bundles': <Object?>[
    <String, Object?>{
      'bundle_id': 'assessment.learner.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': _texts,
    },
  ],
});

Future<void> _pump(WidgetTester tester, Widget child) => tester.pumpWidget(
  ProviderScope(
    overrides: [
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.anonymous(),
      ),
    ],
    child: child,
  ),
);

void main() {
  testWidgets('the sheet renders the checklist from the payload', (
    tester,
  ) async {
    String? openedLesson;
    (String, String?)? openedSubtest;
    await _pump(
      tester,
      MaterialApp(
        home: Scaffold(
          body: DiplomaChecklistSheet(
            gate: _gate(),
            onOpenLesson: (id) => openedLesson = id,
            onOpenSubtest: (id, courseId) => openedSubtest = (id, courseId),
            onClose: () {},
          ),
        ),
      ),
    );
    expect(find.text('Innan diplomprovet'), findsOneWidget);
    expect(find.text('alla lektioner och delprov klara'), findsOneWidget);
    expect(find.text('Steg 1'), findsOneWidget);
    expect(find.text('Steg 3'), findsOneWidget);
    expect(find.text('Avslutning'), findsOneWidget);
    expect(find.text('Delprov 3'), findsOneWidget);
    expect(find.text('Låst'), findsOneWidget);
    await tester.tap(
      find.byKey(const ValueKey<String>('diploma-checklist-open-l-41')),
    );
    expect(openedLesson, 'l-41');
    await tester.tap(
      find.byKey(const ValueKey<String>('diploma-checklist-do-a-3')),
    );
    expect(openedSubtest, ('a-3', 'c-3'));
  });

  testWidgets('the sheet asks nothing about Aveli Pro', (tester) async {
    final pro = DarkProRepository();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'learner-a',
              generation: 1,
            ),
          ),
          proMemberOnWebProvider.overrideWithValue(true),
          proMemberRepositoryProvider.overrideWithValue(pro),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: DiplomaChecklistSheet(
              gate: _gate(),
              onOpenLesson: (_) {},
              onOpenSubtest: (_, _) {},
              onClose: () {},
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Innan diplomprovet'), findsOneWidget);
    expect(find.byType(ProMemberElement), findsNothing);
    expect(pro.requests, 0);
  });

  testWidgets('The open action navigates to RoutePath.lesson with the correct ID', (
    tester,
  ) async {
    final router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (context, state) => Scaffold(
            body: Builder(
              builder: (context) => TextButton(
                key: const ValueKey<String>('open-sheet'),
                onPressed: () =>
                    showDiplomaChecklistSheet(context, gate: _gate()),
                child: const SizedBox.shrink(),
              ),
            ),
          ),
        ),
        GoRoute(
          path: RoutePath.lesson,
          builder: (context, state) => Scaffold(
            body: SizedBox.shrink(
              key: ValueKey<String>(
                'lesson-page-${state.pathParameters['id']}',
              ),
            ),
          ),
        ),
      ],
    );
    await _pump(tester, MaterialApp.router(routerConfig: router));
    await tester.tap(find.byKey(const ValueKey<String>('open-sheet')));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('diploma-checklist')),
      findsOneWidget,
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('diploma-checklist-open-l-41')),
    );
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('lesson-page-l-41')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('diploma-checklist')),
      findsNothing,
    );
  });

  testWidgets('Open and complete actions use the page beneath the sheet', (
    tester,
  ) async {
    for (final key in [
      'diploma-checklist-open-l-41',
      'diploma-checklist-do-a-3',
    ]) {
      final router = GoRouter(
        routes: [
          GoRoute(
            path: '/',
            builder: (context, state) => Scaffold(
              body: Builder(
                builder: (context) => TextButton(
                  key: const ValueKey<String>('open-sheet'),
                  onPressed: () =>
                      showDiplomaChecklistSheet(context, gate: _gate()),
                  child: const SizedBox.shrink(),
                ),
              ),
            ),
          ),
          GoRoute(
            path: RoutePath.lesson,
            builder: (context, state) => const Scaffold(body: Text('lesson')),
          ),
          GoRoute(
            path: RoutePath.assessment,
            builder: (context, state) => const Scaffold(body: Text('test')),
          ),
        ],
      );
      await _pump(tester, MaterialApp.router(routerConfig: router));
      await tester.tap(find.byKey(const ValueKey<String>('open-sheet')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(ValueKey<String>(key)));
      await tester.pumpAndSettle();
      expect(
        find.text(key.contains('-open-') ? 'lesson' : 'test'),
        findsOneWidget,
        reason: key,
      );
      expect(
        find.byKey(const ValueKey<String>('diploma-checklist')),
        findsNothing,
        reason: key,
      );
      expect(router.canPop(), isTrue, reason: key);
      router.pop();
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey<String>('open-sheet')), findsOneWidget);
    }
  });
}
