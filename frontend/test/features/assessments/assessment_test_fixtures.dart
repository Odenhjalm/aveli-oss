import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';

const neutralAssessmentTexts = <String, String>{
  'assessment.studio.loading': 'Hämtar provunderlaget…',
  'assessment.studio.load_failed':
      'Provunderlaget kunde inte hämtas. Försök igen.',
  'assessment.studio.save_failed':
      'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.',
  'assessment.studio.retry': 'Försök igen',
  'assessment.studio.refresh': 'Hämta senaste läget',
  'assessment.operator.loading': 'Hämtar granskningsunderlaget…',
  'assessment.operator.load_failed':
      'Granskningsunderlaget kunde inte hämtas. Försök igen.',
  'assessment.operator.command_failed':
      'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.',
  'assessment.operator.retry': 'Försök igen',
  'assessment.operator.refresh': 'Hämta senaste läget',
  'assessment.learner.loading': 'Hämtar provet…',
  'assessment.learner.load_failed': 'Provet kunde inte hämtas. Försök igen.',
  'assessment.learner.start_failed':
      'Det gick inte att bekräfta att provet startade. Hämta det senaste läget innan du försöker igen.',
  'assessment.learner.result.loading': 'Hämtar resultatet…',
  'assessment.learner.result.load_failed':
      'Resultatet kunde inte hämtas. Försök igen.',
  'assessment.learner.retry': 'Försök igen',
  'assessment.learner.refresh': 'Hämta senaste läget',
  'assessment.learner.refused.surface_not_lit':
      'Proven är inte tillgängliga ännu.',
  'credential.verify.loading': 'Kontrollerar diplomet…',
  'credential.verify.load_failed':
      'Diplomet kunde inte kontrolleras. Försök igen.',
  'credential.verify.retry': 'Försök igen',
  'credential.verify.unavailable':
      'Diplomverifieringen är inte tillgänglig ännu.',
  'assessment.learner.attempt.cancel_failed':
      'Det gick inte att bekräfta om försöket avbröts. Hämta det senaste läget innan du fortsätter.',
  'credential.badges.loading': 'Hämtar dina märken…',
  'credential.badges.load_failed':
      'Dina märken och ditt visningsval kunde inte hämtas. Försök igen.',
  'credential.badges.retry': 'Försök igen',
  'credential.badges.visibility.save_failed':
      'Det gick inte att bekräfta ditt visningsval. Hämta det senaste läget innan du försöker igen.',
  'credential.badges.visibility.refresh': 'Hämta senaste läget',
  'profile_window.loading': 'Hämtar profilen…',
  'profile_window.load_failed':
      'Profilen kunde inte hämtas just nu. Försök igen.',
  'profile_window.retry': 'Försök igen',
  'profile_window.close': 'Stäng',
  'profile_window.unavailable': 'Profilen är inte tillgänglig.',
};

Map<String, Object?> neutralAssessmentPayload() => {
  'text_bundles': [
    for (final bundleId in const [
      'assessment.studio.v1',
      'assessment.operator.v1',
      'assessment.learner.v1',
      'credential.verify.v1',
      'credential.v1',
      'profile_window.v1',
    ])
      <String, Object?>{
        'bundle_id': bundleId,
        'locale': 'sv-SE',
        'version': '1',
        'hash': 'sha256:neutral-fixture',
        'texts': {
          for (final entry in neutralAssessmentTexts.entries)
            if (assessmentPublicPresentationIds[bundleId]!.contains(entry.key))
              entry.key: entry.value,
        },
      },
  ],
};

SurfaceTextBundle neutralAssessmentBundle() =>
    parseAssessmentPresentationTexts(neutralAssessmentPayload());

Map<String, String> issuedPresentation({
  String title = 'Änglahealer',
  bool profileAvailable = true,
}) => {
  'title': 'Du är nu Diplomerad $title.',
  'number': 'Diplomnummer AV-2026-000041',
  'issued_by': 'Utfärdat av Aveli den 20 september 2026, provversion 3',
  'examiner': 'Examinator: Demo Lärare',
  'profile_hint': profileAvailable
      ? 'Märket kan visas på din profil om du vill.'
      : 'Du kan välja att visa diplommärket när märken blir tillgängliga i din profil.',
};

Map<String, String> rowPresentation({
  String title = 'Delprov 1 · efter lektion 3 · 5 frågor',
  String status = 'Redo',
}) => {
  'title': title,
  'status': status,
  'intro_title': 'Delprov 1 av 1',
  'intro_body': '5 frågor. Alla rätt krävs.',
};

Map<String, Object?> verificationNotFoundPayload() => {
  'detail': {
    'code': 'credential_not_found',
    'message': 'Inget diplom med det numret',
  },
  'text_bundles': [
    {
      'bundle_id': 'credential.verify.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sha256:neutral-404',
      'texts': {'credential.verify.not_found': 'Inget diplom med det numret'},
    },
  ],
};

List<Object?> learnerTestBundles({
  bool conduct = false,
  bool credential = false,
}) => [
  {
    'bundle_id': 'assessment.learner.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'sha256:learner-fixture',
    'texts': {
      for (final entry in neutralAssessmentTexts.entries)
        if (entry.key.startsWith('assessment.learner.')) entry.key: entry.value,
      'assessment.learner.subtest.intro.cta': 'Starta delprovet',
      'assessment.learner.diploma.intro.cta': 'Starta diplomprovet',
      'assessment.learner.diploma.conduct.title': 'Innan du börjar',
      'assessment.learner.diploma.conduct.accept': 'Jag har läst och godkänner',
      'assessment.learner.question.progress': 'Fråga {n} av {total}',
      'assessment.learner.question.next': 'Nästa',
      'assessment.learner.submit': 'Lämna in svaren',
      'assessment.learner.submit_failed':
          'Det gick inte att bekräfta inlämningen. Dina svar finns kvar här. Hämta resultatet innan du försöker lämna in igen.',
      'assessment.learner.result.reload': 'Hämta resultatet',
      'assessment.learner.result.back': 'Tillbaka till kursen',
      'assessment.learner.subtest.result.passed.body': 'Delprovet är klart.',
      'assessment.learner.subtest.result.failed.body':
          'Alla rätt krävs. Det här behöver du läsa om:',
      'assessment.learner.subtest.result.retry': 'Gör om delprovet',
      'assessment.learner.gate.item.open': 'Öppna',
      'assessment.learner.gate.checklist.title': 'Innan diplomprovet',
    },
  },
  if (conduct)
    {
      'bundle_id': 'credential.conduct.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sha256:conduct-fixture',
      'texts': {
        'credential.conduct.title': 'Vad du får säga',
        'credential.conduct.body': 'Du lovar aldrig ett resultat.',
      },
    },
  if (credential)
    {
      'bundle_id': 'credential.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sha256:issued-fixture',
      'texts': {
        'credential.issued.cta': 'Se din profil',
        'credential.issued.back': 'Tillbaka till kursen',
      },
    },
];

Map<String, Object?> assessmentContextFixture({
  bool diploma = false,
  bool blocked = false,
}) {
  final display = <String, String>{
    'title': diploma ? 'Diplomprov' : 'Delprov 1 · efter lektion 3 · 2 frågor',
    'status': blocked ? 'Diplomprovet är inte redo ännu' : 'Redo',
    'intro_title': diploma ? 'Diplomprov' : 'Delprov 1 av 1',
    'intro_body': diploma
        ? '22 frågor från hela utbildningen. Efter ett underkänt försök kan du göra om provet efter 24 timmar.'
        : '2 frågor. Alla rätt krävs.',
    if (diploma) 'examiner': 'Examinator: Demo',
  };
  return {
    'assessment_id': diploma ? 'd-1' : 'a-1',
    'scope': diploma ? 'family' : 'lesson',
    'course_id': diploma ? null : 'c-1',
    'course_family_id': 'f-1',
    'lesson_id': diploma ? null : 'l-3',
    'version': {'id': 'v-1', 'version': 1},
    'presentation': display,
    'text_bundles': learnerTestBundles(conduct: diploma && !blocked),
    'gate': {
      'assessment': {
        'id': diploma ? 'd-1' : 'a-1',
        'scope': diploma ? 'family' : 'lesson',
        'title': diploma ? 'Diplomprov' : 'Delprov',
        'course_id': diploma ? null : 'c-1',
        'lesson_id': diploma ? null : 'l-3',
        'served_question_count': diploma ? 20 : 2,
      },
      'version': {'id': 'v-1', 'version': 1},
      'state': blocked ? 'locked' : 'ready',
      'presentation': display,
      if (!diploma) ...{
        'items': [],
        'passed_at': null,
        'n': 1,
        'total': 1,
        'after_lesson_position': 3,
      },
      if (diploma) ...{
        'course_family_id': 'f-1',
        'learner_state': 'ready',
        'credential_title': null,
        'draw_size': 22,
        'cooldown_hours': 24,
        'examiner_signature_name': 'Demo',
        if (!blocked) 'conduct_text_version': 1,
        'checklist': [],
        'issuance_readiness': {
          'state': blocked ? 'blocked' : 'ready',
          'refusals': [
            if (blocked)
              {
                'code': 'title_not_approved',
                'facts': {},
                'message': 'Diplomtiteln väntar på Avelis godkännande.',
              },
          ],
          if (blocked)
            'presentation': {
              'title': 'Diplomprovet är inte redo ännu',
              'body':
                  'Läraren eller Aveli behöver slutföra förberedelserna innan du kan börja. Dina avklarade lektioner och delprov finns kvar.',
            },
        },
      },
    },
  };
}

Map<String, Object?> assessmentStartFixture({bool diploma = false}) => {
  'course_target': {'course_id': 'c-1'},
  'attempt': {
    'id': 'at-1',
    'assessment_id': diploma ? 'd-1' : 'a-1',
    'version_id': 'v-1',
    'scope': diploma ? 'family' : 'lesson',
    'started_at': '2026-09-23T10:00:00+00:00',
    'question_count': 2,
    'conduct_accepted_at': diploma ? '2026-09-23T10:00:00+00:00' : null,
  },
  'questions': [
    for (var n = 1; n <= 2; n++)
      {
        'n': n,
        'id': 'q-$n',
        'kind': 'single',
        'prompt': 'Fråga nummer $n?',
        'options': ['A', 'B', 'C', 'D'],
        'authority': 'teacher',
        'presentation': {'help': 'Välj ett alternativ.'},
      },
  ],
  'text_bundles': learnerTestBundles(),
};

Map<String, Object?> subtestResultFixture({bool passed = false}) => {
  'course_target': {'course_id': 'c-1'},
  'scope': 'subtest',
  'attempt_id': 'at-1',
  'submitted_at': '2026-09-23T10:05:00+00:00',
  'correct_count': passed ? 2 : 1,
  'question_count': 2,
  'passed': passed,
  'presentation': {'title': passed ? '2 av 2 rätt.' : '1 av 2 rätt.'},
  'wrong_positions': [
    if (!passed)
      {
        'position': 2,
        'question_id': 'q-2',
        'lesson_id': 'l-3',
        'source_block_ref': {'lesson_id': 'l-3', 'block': 0},
        'explanation': 'Läs om stycket om Solen.',
        'presentation': {'label': 'Fråga 2 · Solen · block 1'},
      },
  ],
  'text_bundles': learnerTestBundles(),
};

Map<String, Object?> diplomaFailureFixture() => {
  'course_target': {'course_id': 'c-1'},
  'scope': 'family',
  'attempt_id': 'at-1',
  'submitted_at': '2026-09-23T10:05:00+00:00',
  'percent_correct': 50,
  'passed': false,
  'next_attempt_at': '2026-09-24T10:05:00+00:00',
  'presentation': {
    'title': '50 % rätt.',
    'body':
        'Alla rätt krävs. Du kan göra om provet 24 september 2026 kl. 12.05 (svensk tid).',
  },
  'text_bundles': learnerTestBundles(),
};
