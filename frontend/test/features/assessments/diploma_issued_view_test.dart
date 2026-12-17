import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/diploma_issued_view.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'assessment_test_fixtures.dart';


const Map<String, String> _texts = <String, String>{
  'credential.issued.title': 'Du är nu Diplomerad {titel}.',
  'credential.issued.number': 'Diplomnummer {nummer}',
  'credential.issued.issued_by':
      'Utfärdat av Aveli den {datum}, provversion {version}',
  'credential.issued.examiner': 'Examinator: {namn}',
  'credential.issued.profile_hint':
      'Märket kan visas på din profil om du vill.',
  'credential.issued.cta': 'Se din profil',
  'credential.issued.back': 'Tillbaka till kursen',
};

List<Object?> _bundles() => <Object?>[
  <String, Object?>{
    'bundle_id': 'assessment.learner.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'a',
    'texts': <String, String>{'assessment.learner.result.back': 'Tillbaka'},
  },
  <String, Object?>{
    'bundle_id': 'credential.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'b',
    'texts': _texts,
  },
];

AssessmentResult _result({
  String scope = 'family',
  bool passed = true,
  bool withCredential = true,
  bool profileAvailable = true,
}) => AssessmentResult.fromResponse(<String, Object?>{
  'scope': scope,
  'attempt_id': 'at-1',
  'submitted_at': '2026-09-23T10:05:00+00:00',
  if (scope == 'family') 'percent_correct': passed ? 100 : 60,
  if (scope == 'subtest') ...<String, Object?>{
    'correct_count': 5,
    'question_count': 5,
    'wrong_positions': <Object?>[],
  },
  'passed': passed,
  'presentation': {
    'title': 'Backendens resultat',
    if (!passed) 'body': 'Backendens karens.',
  },
  if (scope == 'family' && !passed)
    'next_attempt_at': '2026-09-24T10:05:00+00:00',
  if (scope == 'family' && passed)
    'credential': withCredential
        ? <String, Object?>{
            'credential_id': 'cr-1',
            'credential_number': 'AV-2026-000041',
            'title': 'Änglahealer',
            'examiner_signature_name': 'Demo Lindqvist',
            'issued_at': '2026-09-20T10:00:00+00:00',
            'issued_by_authority': 'aveli',
            'status': 'active',
            'assessment_version': 3,
            'profile_action_available': profileAvailable,
            'presentation': {
              ...issuedPresentation(profileAvailable: profileAvailable),
              'examiner': 'Examinator: Demo Lindqvist',
            },
          }
        : null,
  'text_bundles': _bundles(),
});

void main() {
  DiplomaResult withoutCredential() {
    final valid = _result() as DiplomaResult;
    return DiplomaResult(
      attemptId: valid.attemptId,
      submittedAt: valid.submittedAt,
      passed: true,
      text: valid.text,
      presentation: valid.presentation,
      percentCorrect: valid.percentCorrect,
      nextAttemptAt: null,
      credential: null,
    );
  }

  test('the screen applies only to a passed family test with a credential', () {
    expect(DiplomaIssuedView.applies(_result()), isTrue);
    expect(() => _result(withCredential: false), throwsStateError);
    expect(DiplomaIssuedView.applies(withoutCredential()), isFalse);
    expect(DiplomaIssuedView.applies(_result(passed: false)), isFalse);
    expect(DiplomaIssuedView.applies(_result(scope: 'subtest')), isFalse);
  });

  testWidgets('the screen shows number, date, examiner and the way to the '
      'profile, and no text names Pro', (tester) async {
    var seeProfile = 0;
    final result = _result() as DiplomaResult;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: DiplomaIssuedView(
            result: result,
            text: result.text,
            onSeeProfile: () => seeProfile += 1,
          ),
        ),
      ),
    );
    expect(find.text('Du är nu Diplomerad Änglahealer.'), findsOneWidget);
    expect(
      tester
          .widget<GlassCard>(find.byKey(const ValueKey('diploma-issued')))
          .opacity,
      1,
    );
    expect(find.text('Diplomnummer AV-2026-000041'), findsOneWidget);
    expect(
      find.text('Utfärdat av Aveli den 20 september 2026, provversion 3'),
      findsOneWidget,
    );
    expect(find.text('Examinator: Demo Lindqvist'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey<String>('diploma-issued-cta')));
    expect(seeProfile, 1);
    final texts = tester
        .widgetList<Text>(find.byType(Text))
        .map((w) => w.data ?? '')
        .toList();
    expect(texts.where((t) => RegExp(r'\bPro\b').hasMatch(t)), isEmpty);
    expect(
      texts.where((t) => t.toLowerCase().contains('marknadsplats')),
      isEmpty,
    );
  });

  testWidgets('without a credential the screen fails explicitly', (
    tester,
  ) async {
    final result = withoutCredential();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: DiplomaIssuedView(
            result: result,
            text: result.text,
            onSeeProfile: () {},
          ),
        ),
      ),
    );
    expect(tester.takeException(), isStateError);
  });

  testWidgets(
    'a dark profile action shows its backend pending text and only back',
    (tester) async {
      var back = 0;
      final result = _result(profileAvailable: false) as DiplomaResult;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: DiplomaIssuedView(
              result: result,
              text: result.text,
              onSeeProfile: () => fail('profile action is unavailable'),
              onBack: () => back += 1,
            ),
          ),
        ),
      );
      expect(
        find.byKey(const ValueKey<String>('diploma-issued-cta')),
        findsNothing,
      );
      expect(
        find.text(
          'Du kan välja att visa diplommärket när märken blir tillgängliga i din profil.',
        ),
        findsOneWidget,
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('diploma-issued-back')),
      );
      expect(back, 1);
    },
  );
}
