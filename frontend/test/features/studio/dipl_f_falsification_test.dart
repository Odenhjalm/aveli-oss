import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';

import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_editor_row.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_window_page.dart';
import '../assessments/assessment_test_fixtures.dart';


const Map<String, String> _texts = <String, String>{
  'assessment.studio.question.add': 'Lägg till fråga',
  'assessment.studio.question.kind.label': 'Frågetyp',
  'assessment.studio.question.kind.single': 'Ett rätt svar',
  'assessment.studio.question.kind.multi': 'Flera rätta svar',
  'assessment.studio.question.kind.boolean': 'Sant eller falskt',
  'assessment.studio.question.source.lesson.label': 'Källlektion',
  'assessment.studio.question.source.block.label': 'Källblock',
  'assessment.studio.placement.lesson.label': 'Efter lektion',
  'assessment.studio.placement.draw.label': 'Antal frågor i provet',
  'assessment.studio.placement.create': 'Skapa provplacering',
  'assessment.studio.placement.scope.family': 'Diplomprov efter utbildningen',
  'assessment.studio.question.edit.title': 'Ändra fråga',
  'assessment.studio.question.prompt.label': 'Fråga',
  'assessment.studio.question.option.label': 'Svarsalternativ',
  'assessment.studio.question.correct.option': 'Markera som rätt svar',
  'assessment.studio.question.explanation.label': 'Förklaring',
  'assessment.studio.question.save': 'Spara frågan',
  'assessment.studio.question.cancel': 'Avbryt',
  'assessment.studio.title.label': 'Föreslagen diplomtitel',
  ...neutralAssessmentTexts,
  'assessment.studio.section.title': 'Delprov och diplomprov',
  'assessment.studio.bank.status': 'Frågebank: {n} frågor · {publicerade}',
  'assessment.studio.generate.cta': 'Skapa frågeförslag från kursmaterialet',
  'assessment.studio.generate.no_text': '{n} lektioner saknar text.',
  'assessment.studio.review.header': 'Frågeförslag · {n} st',
  'assessment.studio.review.source': 'Källa: {lektion}, {block}',
  'assessment.studio.review.approve': 'Godkänn',
  'assessment.studio.review.edit': 'Ändra',
  'assessment.studio.review.regenerate': 'Generera om',
  'assessment.studio.review.reject': 'Stryk',
  'assessment.studio.checklist.follows_text': 'Svaret följer av texten',
  'assessment.studio.checklist.answer_key':
      'Facit stämmer med frågetypen och källan',
  'assessment.studio.checklist.no_trick': 'Ingen kuggfråga',
  'assessment.studio.checklist.balanced': 'Alternativen är lika rimliga',
  'assessment.studio.publish.title': 'Publicera version {n}',
  'assessment.studio.publish.body': 'Versionen ändras inte.',
  'assessment.studio.publish.cta': 'Publicera',
  'assessment.studio.publish.refused.bank_too_small':
      'Banken är för liten: minst {krav} frågor krävs för {urval} serverade.',
  'assessment.studio.signature.title': 'Examinatorns signatur',
  'assessment.studio.signature.label': 'Namn som det ska stå på diplomet',
  'assessment.studio.signature.save': 'Spara',
  'assessment.studio.title.title': 'Diplomets titel',
  'assessment.studio.title.body': 'Titeln är ett löfte utåt.',
  'assessment.studio.title.prefix': 'Diplomerad',
  'assessment.studio.title.submit': 'Skicka för godkännande',
  'assessment.studio.title.pending': 'Väntar på godkännande',
  'assessment.studio.title.approved': 'Godkänd',
  'assessment.studio.qa.checkbox': 'Kursen innehåller kvalitetsförsäkran',
  'assessment.studio.results.subtests': 'Godkända delprov',
  'assessment.studio.results.credentials': 'Utfärdade diplom',
  'assessment.studio.results.holders': 'Diplomerade elever',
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

Map<String, Object?> _row({List<String> refusals = const <String>[]}) =>
    <String, Object?>{
      'presentation': <String, String>{
        'title': 'Delprov 1',
        'draw': '5 frågor',
        'publish_title': 'Publicera version 2',
        'publish_body': 'Versionen ändras inte.',
      },
      'publication_refusal_details': _refusalDetails(refusals),
      'assessment': <String, Object?>{
        'id': 'a-1',
        'course_family_id': 'f-1',
        'scope': 'lesson',
        'course_id': 'c-1',
        'lesson_id': 'l-1',
        'title': 'Delprov 1',
        'served_question_count': 5,
        'status': 'draft',
        'author_user_id': 't-1',
        'created_at': '2026-09-22T10:00:00+00:00',
        'updated_at': '2026-09-22T10:00:00+00:00',
      },
      'draft_version': <String, Object?>{
        'id': 'v-2',
        'assessment_id': 'a-1',
        'version': 2,
        'published_at': null,
        'published_by': null,
        'question_bank_hash': null,
        'lesson_ids': <String>['l-1'],
        'operator_approved_by': null,
        'operator_approved_at': null,
        'created_at': '2026-09-22T10:00:00+00:00',
      },
      'published_version': null,
      'bank_size': 3,
      'draw_size': 5,
      'publication_refusals': refusals,
    };

Map<String, Object?> _question() => <String, Object?>{
  'presentation': <String, String>{
    'source': 'Källa: Solen, 2',
    'status': 'Frågan är sparad och behöver godkännas igen.',
  },
  'id': 'q-1',
  'version_id': 'v-2',
  'position': 1,
  'kind': 'single',
  'prompt': 'Vad betyder Solen?',
  'options': <String>['Glädje', 'Sorg', 'Vila', 'Resa'],
  'explanation': 'Solen står för glädje.',
  'source_block_ref': <String, Object?>{'lesson_id': 'l-1', 'block': 2},
  'authored_by_authority': 'teacher',
  'source': <String, Object?>{'authored_by': 't-1'},
  'approved_by': null,
  'approved_at': null,
  'created_at': '2026-09-22T10:30:00+00:00',
  'correct': <int>[0],
};

Map<String, Object?> _definition({
  bool approved = false,
  bool qa = false,
  bool? signatureLocked,
}) => <String, Object?>{
  'presentation': <String, String>{'title': 'Diplomerad Änglahealer'},
  'course_family_id': 'f-1',
  'title': 'Änglahealer',
  'title_status': approved ? 'approved' : 'proposed',
  'title_approved_by': approved ? 'o-1' : null,
  'title_approved_at': approved ? '2026-09-23T10:00:00+00:00' : null,
  'examiner_user_id': 't-1',
  'examiner_signature_name': 'Demo Lindqvist',
  'family_assessment_id': 'd-1',
  'quality_assurance_confirmed_by': qa ? 't-1' : null,
  'quality_assurance_confirmed_at': qa ? '2026-09-23T10:00:00+00:00' : null,
  'active': false,
  'created_at': '2026-09-23T10:00:00+00:00',
  'updated_at': '2026-09-23T10:00:00+00:00',
  if (signatureLocked != null) 'signature_locked': signatureLocked,
};

List<Object?> _refusalDetails(List<String> codes) => <Object?>[
  for (final code in codes)
    <String, Object?>{
      'code': code,
      'facts': <String, Object?>{},
      'message': 'Banken är för liten: minst 15 frågor krävs för 5 serverade.',
    },
];

class _Repository implements StudioAssessmentsRepository {
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();

  _Repository({
    this.refusals = const <String>[],
    this.definition,
    this.results,
  });

  final List<String> refusals;
  Map<String, Object?>? definition;
  final Map<String, Object?>? results;
  final List<String> calls = <String>[];
  final List<StudioCredentialDefinitionPutRequest> definitions = [];

  @override
  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async => StudioCourseAssessmentsPayload.fromResponse(<String, Object?>{
    'presentation': <String, String>{
      'bank_status': 'Frågebank: 3 frågor · 0 publicerade',
    },
    'lesson_options': <Object?>[
      <String, Object?>{
        'lesson_id': 'l-1',
        'lesson_title': 'Solen',
        'position': 1,
        'presentation': <String, String>{'label': 'Lektion 1: Solen'},
      },
    ],
    'course_id': 'c-1',
    'course_family_id': 'f-1',
    'assessments': <Object?>[_row(refusals: refusals)],
    'family_assessment': null,
    'credential_definition': definition,
    'text_bundles': _bundles(),
  });

  @override
  Future<StudioAssessmentStepReceipt> requestAssessmentStep(
    String courseId, {
    String? assessmentId,
  }) async {
    calls.add('step:$courseId');
    throw StateError('the old server offers no step button');
  }

  @override
  Future<void> deleteAssessment(String assessmentId) async {
    calls.add('delete:$assessmentId');
    throw StateError('the old server offers no delete');
  }

  @override
  Future<StudioDraftBankPayload> createAssessmentVersion(
    String assessmentId,
  ) async {
    calls.add('version:$assessmentId');
    throw StateError('the old server offers no new version');
  }

  @override
  Future<StudioDraftBankPayload> fetchDraftQuestions(
    String assessmentId, {
    String? courseId,
  }) async => StudioDraftBankPayload.fromResponse(<String, Object?>{
    'presentation': <String, String>{'review_header': 'Frågeförslag · 1 st'},
    'publication_refusal_details': _refusalDetails(refusals),
    'assessment_id': assessmentId,
    'version': <String, Object?>{'id': 'v-2', 'version': 2},
    'questions': <Object?>[_question()],
    'lesson_options': [
      {
        'lesson_id': 'l-1',
        'lesson_title': 'Solen',
        'position': 1,
        'presentation': {'label': 'Lektion 1: Solen'},
      },
    ],
    'publication_refusals': refusals,
    'text_bundles': _bundles(),
  });

  @override
  Future<StudioDraftQuestion> regenerateDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('regenerate:$questionId');
    return StudioDraftQuestion.fromResponse(_question());
  }

  @override
  Future<void> rejectDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('reject:$questionId');
  }

  @override
  Future<StudioDraftQuestion> approveDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    calls.add('approve:$questionId');
    return StudioDraftQuestion.fromResponse(_question());
  }

  @override
  Future<StudioCredentialDefinitionPayload> putCredentialDefinition(
    String courseFamilyId,
    StudioCredentialDefinitionPutRequest request,
  ) async {
    definitions.add(request);
    definition = <String, Object?>{
      ..._definition(qa: request.qualityAssuranceConfirmed),
      'title': request.title,
      'presentation': <String, String>{'title': 'Diplomerad ${request.title}'},
      'examiner_signature_name': 'Demo Lindqvist',
    };
    return StudioCredentialDefinitionPayload.fromResponse(<String, Object?>{
      'presentation': <String, String>{'status': 'Sparat'},
      'definition': definition,
      'text_bundles': _bundles(),
    });
  }

  @override
  Future<StudioCredentialResults> fetchCredentialResults(
    String courseFamilyId,
  ) async => StudioCredentialResults.fromResponse(
    results ??
        <String, Object?>{
          'course_family_id': courseFamilyId,
          'passed_subtests': 7,
          'issued_credentials': 2,
          'holder_names': <String>['Anna', 'Bo'],
          'text_bundles': _bundles(),
        },
  );

  @override
  Future<StudioAssessmentVersion> publishAssessment(
    String assessmentId, {
    AssessmentReviewState? review,
    String? commandId,
  }) => throw UnimplementedError();

  @override
  Future<StudioAssessmentPutResult> putAssessment(
    String assessmentId,
    StudioAssessmentPutRequest request,
  ) => throw UnimplementedError();

  @override
  Future<StudioDraftBankPayload> putDraftQuestions(
    String assessmentId,
    List<StudioDraftQuestionInput> questions,
  ) => throw UnimplementedError();

  @override
  Future<StudioDraftQuestion> editDraftQuestion(
    String assessmentId,
    String questionId,
    StudioQuestionEditRequest edit, {
    String? expectedVersionId,
  }) => throw UnimplementedError();

  @override
  Future<StudioGenerationRunReceipt> requestGenerationRun(String courseId) =>
      throw UnimplementedError();

  @override
  Future<StudioGenerationRun> fetchGenerationRun(String runId) =>
      throw UnimplementedError();
}

Widget _app(_Repository repository) => ProviderScope(
  overrides: [
    authSessionScopeProvider.overrideWithValue(
      const AuthSessionScope.authenticated(
        userId: 'teacher-test',
        generation: 1,
      ),
    ),
    studioAssessmentsRepositoryProvider.overrideWithValue(repository),
    assessmentPresentationTextsProvider.overrideWith(
      (ref) async => neutralAssessmentBundle(),
    ),
  ],
  child: MaterialApp(
    theme: ThemeData(splashFactory: NoSplash.splashFactory),
    home: const Scaffold(
      body: SingleChildScrollView(
        child: StudioAssessmentWindow(courseId: 'c-1'),
      ),
    ),
  ),
);

Widget _rowApp(_Repository repository, {String currentUserId = 't-1'}) =>
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'teacher-test',
            generation: 1,
          ),
        ),
        studioAssessmentsRepositoryProvider.overrideWithValue(repository),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => neutralAssessmentBundle(),
        ),
      ],
      child: MaterialApp(
        theme: ThemeData(splashFactory: NoSplash.splashFactory),
        home: Scaffold(
          body: StudioAssessmentEditorRow(
            courseId: 'c-1',
            familyTeacherId: 't-1',
            currentUserId: currentUserId,
          ),
        ),
      ),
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

Future<void> _visible(WidgetTester tester, String key) =>
    tester.ensureVisible(find.byKey(ValueKey<String>(key)));

void main() {
  testWidgets('the publish button is inactive with the backend reason', (
    tester,
  ) async {
    await _falls(
      tester,
      claim: 'publish inactive with reason',
      check: (tester) async {
        final cta = find.byKey(
          const ValueKey<String>('assessment-publish-cta-a-1'),
        );
        expect(tester.widget<FilledButton>(cta).onPressed, isNull);
        expect(
          find.text(
            'Banken är för liten: minst 15 frågor krävs för 5 serverade.',
          ),
          findsOneWidget,
        );
      },
      built: _app(_Repository(refusals: const ['bank_too_small'])),
      broken: _app(_Repository()),
    );
  });

  testWidgets('Regenerate and discard call their respective routes', (tester) async {
    Future<void> tapReviewActions(
      WidgetTester tester,
      String first,
      String second,
    ) async {
      await _visible(tester, 'assessment-$first-q-1');
      await tester.tap(find.byKey(ValueKey<String>('assessment-$first-q-1')));
      await tester.pumpAndSettle();
      await _visible(tester, 'assessment-$second-q-1');
      await tester.tap(find.byKey(ValueKey<String>('assessment-$second-q-1')));
      await tester.pumpAndSettle();
    }

    final built = _Repository();
    await tester.pumpWidget(_app(built));
    await tester.pumpAndSettle();
    await tapReviewActions(tester, 'regenerate', 'reject');
    expect(built.calls, <String>['regenerate:q-1', 'reject:q-1']);

    final broken = _Repository();
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(broken));
    await tester.pumpAndSettle();
    await tapReviewActions(tester, 'approve', 'reject');
    var fell = false;
    try {
      expect(broken.calls, <String>['regenerate:q-1', 'reject:q-1']);
    } on TestFailure {
      fell = true;
    }
    expect(fell, isTrue);
  });

  testWidgets(
    'the row is absent for a teacher who does not own the family',
    (tester) async {
      await _falls(
        tester,
        claim: 'row absent for non-owner',
        check: (tester) async {
          expect(
            find.byKey(const ValueKey<String>('assessment-section-absent')),
            findsOneWidget,
          );
          expect(
            find.byKey(const ValueKey<String>('assessment-section')),
            findsNothing,
          );
        },
        built: _rowApp(_Repository(), currentUserId: 't-2'),
        broken: _rowApp(_Repository(), currentUserId: 't-1'),
      );
    },
  );

  testWidgets(
    'the title waits for approval until the backend says approved',
    (tester) async {
      await _falls(
        tester,
        claim: 'title pending until approved',
        check: (tester) async {
          expect(find.text('Väntar på godkännande'), findsOneWidget);
          expect(find.text('Godkänd'), findsNothing);
        },
        built: _app(_Repository(definition: _definition())),
        broken: _app(_Repository(definition: _definition(approved: true))),
      );
    },
  );

  testWidgets('the account signature cannot be entered by the client', (tester) async {
    await _falls(
      tester,
      claim: 'no client-editable examiner',
      check: (tester) async {
        expect(find.byKey(const ValueKey('credential-signature-field')), findsNothing);
        expect(find.text('Demo Lindqvist'), findsOneWidget);
      },
      built: _app(_Repository(definition: _definition())),
      broken: const MaterialApp(home: Scaffold(body: TextField(key: ValueKey('credential-signature-field')))),
    );
  });

  testWidgets('the checkbox sends the confirmation once', (
    tester,
  ) async {
    final built = _Repository(definition: _definition());
    await tester.pumpWidget(_app(built));
    await tester.pumpAndSettle();
    await _visible(tester, 'credential-qa-checkbox');
    await tester.tap(
      find.byKey(const ValueKey<String>('credential-qa-checkbox')),
    );
    await tester.pumpAndSettle();
    expect(built.definitions, hasLength(1));
    expect(built.definitions.single.qualityAssuranceConfirmed, isTrue);
    expect(
      tester
          .widget<CheckboxListTile>(
            find.byKey(const ValueKey<String>('credential-qa-checkbox')),
          )
          .onChanged,
      isNull,
    );

    final broken = _Repository(definition: _definition(qa: true));
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(broken));
    await tester.pumpAndSettle();
    await _visible(tester, 'credential-qa-checkbox');
    await tester.tap(
      find.byKey(const ValueKey<String>('credential-qa-checkbox')),
    );
    await tester.pumpAndSettle();
    var fell = false;
    try {
      expect(broken.definitions, hasLength(1));
    } on TestFailure {
      fell = true;
    }
    expect(fell, isTrue);
  });

  testWidgets('the results view renders from credential-results and '
      'refuses a payload with answers', (tester) async {
    await _falls(
      tester,
      claim: 'results rendered, never answers',
      check: (tester) async {
        expect(
          find.byKey(const ValueKey<String>('credential-results')),
          findsOneWidget,
        );
        expect(find.text('Godkända delprov'), findsOneWidget);
        expect(find.text('7'), findsOneWidget);
        expect(find.text('Anna'), findsOneWidget);
      },
      built: _app(_Repository()),
      broken: _app(
        _Repository(
          results: <String, Object?>{
            'course_family_id': 'f-1',
            'passed_subtests': 7,
            'issued_credentials': 2,
            'holder_names': <String>['Anna'],
            'answers': <Object?>[],
            'text_bundles': _bundles(),
          },
        ),
      ),
    );
  });
}
