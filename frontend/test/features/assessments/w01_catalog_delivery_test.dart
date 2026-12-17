import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/features/assessments/presentation/diploma_issued_view.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_editor_row.dart';
import 'assessment_test_fixtures.dart';
import 'family_attempt_test_fixtures.dart';
import 'family_flow_test_support.dart';

final _fixture = Map<String, Object?>.from(
  jsonDecode(
        File(
          'test/features/assessments/w01_backend_catalog.json',
        ).readAsStringSync(),
      )
      as Map,
);

List<Object?> _bundles() =>
    List<Object?>.from(jsonDecode(jsonEncode(_fixture['bundles'])) as List);

String _rendered(String key) => (_fixture['rendered'] as Map)[key] as String;

Map<String, Object?> _gateRaw() {
  final context = assessmentContextFixture(diploma: true);
  return {
    ...Map<String, Object?>.from(context['gate'] as Map),
    'text_bundles': _bundles(),
    'presentation': {
      'title': _rendered('learner_gate_title'),
      'status': _rendered('learner_ready_status'),
      'intro_title': _rendered('learner_intro_title'),
      'intro_body': _rendered('learner_intro_body'),
    },
  };
}

Map<String, Object?> _studioRaw() => {
  'course_id': 'c-1',
  'course_family_id': 'f-1',
  'assessments': <Object?>[],
  'family': {
    'is_intro_course': false,
    'is_step': true,
    'is_last_course': false,
    'diploma_eligible': true,
    'premium_step': {'index': 1, 'total': 2},
    'last_course': {'id': 'c-2', 'title': 'Steg 2'},
    'diploma_assessment': {'id': 'd-1', 'title': 'Diplomprov'},
    'presentation': <String, String>{},
  },
  'family_assessment': null,
  'credential_definition': null,
  'lesson_options': <Object?>[],
  'presentation': {'bank_status': _rendered('studio_bank_status')},
  'text_bundles': _bundles(),
};

Map<String, Object?> _issuedRaw() => {
  'scope': 'family',
  'attempt_id': 'at-1',
  'submitted_at': '2026-09-23T10:05:00+00:00',
  'passed': true,
  'percent_correct': 100,
  'presentation': {'title': _rendered('credential_title')},
  'credential': {
    'credential_id': 'cr-1',
    'credential_number': 'AV-2026-000041',
    'title': 'Änglahealer',
    'examiner_signature_name': 'Demo Lärare',
    'issued_at': '2026-09-20T10:00:00+00:00',
    'issued_by_authority': 'aveli',
    'status': 'active',
    'assessment_version': 3,
    'profile_action_available': true,
    'presentation': {
      'title': _rendered('credential_title'),
      'number': _rendered('credential_number'),
      'issued_by': _rendered('credential_issued_by'),
      'examiner': _rendered('credential_examiner'),
      'profile_hint': _rendered('credential_profile_hint'),
    },
  },
  'text_bundles': _bundles(),
};

class _StudioRepository implements StudioAssessmentsRepository {
  @override
  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(
    String id,
  ) async => StudioCourseAssessmentsPayload.fromResponse(_studioRaw());

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected W01 repository operation');
}

void main() {
  test('W01 export carries the exact bundle identities', () {
    expect(_fixture['schema'], 'DPP_W01_CATALOG_FIXTURE_V1');
    final gate = DiplomaGatePayload.fromResponse(_gateRaw());
    final studio = StudioCourseAssessmentsPayload.fromResponse(_studioRaw());
    for (final (id, text) in [
      ('assessment.learner.v1', gate.text),
      ('assessment.studio.v1', studio.text),
    ]) {
      final raw = _bundles().cast<Map>().singleWhere(
        (b) => b['bundle_id'] == id,
      );
      expect(text.identities[id]?.version, raw['version']);
      expect(text.identities[id]?.hash, raw['hash']);
      expect(text.identities[id]?.locale, 'sv-SE');
    }
    expect(gate.assessment.id, 'd-1');
    expect(gate.assessment.scope, AssessmentScope.family);
    expect(gate.assessment.title, 'Diplomprov');
    expect(gate.version?.id, 'v-1');
    expect(gate.presentation.text('title'), 'Slutprov');
    expect(
      gate.text.text(AssessmentLearnerTextIds.diplomaIntroCta),
      'Starta slutprovet',
    );
    expect(
      studio.text.text('assessment.studio.section.title'),
      'Delprov och slutprov',
    );
    expect(studio.text.text('assessment.studio.workspace.title'), 'Diplomering');
  });

  testWidgets(
    'W01 learner and Studio render the exported words without renaming DB facts',
    (tester) async {
      final gate = DiplomaGatePayload.fromResponse(_gateRaw());
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            assessmentPresentationTextsProvider.overrideWith(
              (ref) async => neutralAssessmentBundle(),
            ),
            studioAssessmentsRepositoryProvider.overrideWithValue(
              _StudioRepository(),
            ),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: Column(
                children: [
                  CourseDiplomaGateRow(gate: gate, onOpen: () {}),
                  const StudioAssessmentEditorRow(
                    courseId: 'c-1',
                    familyTeacherId: 't-1',
                    currentUserId: 't-1',
                    courseTitle: 'Steg 1',
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Slutprov'), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('assessment-window-open')),
          matching: find.text('Diplomering'),
        ),
        findsOneWidget,
      );
      expect(find.text(_rendered('learner_ready_status')), findsOneWidget);
      expect(find.text('Diplomprov'), findsNothing);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'W01 missing protected CTA recovers instead of inventing local copy',
    (tester) async {
      final raw = familyContextFixture();
      raw['text_bundles'] = [
        for (final bundle in raw['text_bundles']! as List)
          if ((bundle as Map)['bundle_id'] != 'assessment.learner.v1') bundle,
        for (final bundle in _bundles().cast<Map>())
          if (bundle['bundle_id'] == 'assessment.learner.v1')
            {
              ...bundle,
              'hash': 'w01-deliberately-incomplete-test-bundle',
              'texts': {...bundle['texts'] as Map}
                ..remove(AssessmentLearnerTextIds.diplomaIntroCta),
            },
      ];
      final repo = FamilyFlowRepository()..contextPayload = raw;
      final harness = FamilyHarness(repo, direct: false);
      addTearDown(harness.dispose);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      await harness.mount(tester);
      expect(find.byKey(const ValueKey('family-recovery')), findsOneWidget);
      expect(find.text('Starta slutprovet'), findsNothing);
      expect(repo.starts, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'W01 preserves real issued credential wording and original facts',
    (tester) async {
      final result = DiplomaResult.fromResponse(_issuedRaw());
      expect(result.credential?.credentialId, 'cr-1');
      expect(result.credential?.credentialNumber, 'AV-2026-000041');
      expect(result.credential?.assessmentVersion, 3);
      expect(result.credential?.issuedByAuthority, 'aveli');
      expect(result.credential?.examinerSignatureName, 'Demo Lärare');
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
      expect(find.text('Du är nu Diplomerad Änglahealer.'), findsOneWidget);
      expect(find.text('Diplomnummer AV-2026-000041'), findsOneWidget);
      expect(
        find.text('Utfärdat av Aveli den 20 september 2026, provversion 3'),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  test(
    'W01 wording alone cannot authorize an issued diploma without its credential',
    () {
      final raw = _issuedRaw()..remove('credential');
      expect(() => DiplomaResult.fromResponse(raw), throwsStateError);
      final valid = DiplomaResult.fromResponse(_issuedRaw());
      final withoutCredential = DiplomaResult(
        attemptId: valid.attemptId,
        submittedAt: valid.submittedAt,
        passed: true,
        text: valid.text,
        presentation: valid.presentation,
        percentCorrect: 100,
        nextAttemptAt: null,
        credential: null,
      );
      expect(DiplomaIssuedView.applies(withoutCredential), isFalse);
      expect(DiplomaIssuedView.applies(valid), isTrue);
    },
  );
}
