import 'assessment_test_fixtures.dart';

Map<String, Object?> familyAttemptFixture({
  String state = 'open',
  String attemptId = 'at-1',
  String? nextAction,
  String? resumeAttemptId,
  bool passed = false,
  String credentialStatus = 'active',
  int questionCount = 2,
  Map<String, Object?>? command,
  bool pendingPractice = false,
}) {
  final open = state == 'open';
  final submitted = state == 'submitted';
  final action =
      nextAction ??
      (open
          ? 'resume'
          : state == 'aborted' || submitted && !passed
          ? 'wait'
          : 'back');
  final source = assessmentStartFixture(diploma: true);
  final display = <String, Object?>{
    'identity':
        'Provversion 1 · startat 23 september 2026 kl. 12.00 (svensk tid)',
    'title': open
        ? 'Du har ett pågående diplomförsök'
        : state == 'aborted'
        ? 'Försöket är avbrutet'
        : state == 'closed_retired'
        ? 'Provversionen är stängd'
        : state == 'closed_legacy'
        ? 'Ett tidigare försök har avslutats'
        : passed
        ? 'Du är nu Diplomerad Änglahealer.'
        : '50 % rätt.',
    'body': open
        ? 'Fortsätt samma försök med samma frågor i samma ordning.'
        : state == 'aborted'
        ? 'Du avbröt försöket 23 september 2026. Det har inte rättats.'
        : state == 'closed_retired'
        ? 'Provversion 1 har stängts och ditt pågående försök har avslutats utan rättning. Avslutet ger ingen ny väntetid.'
        : state == 'closed_legacy'
        ? 'Det här försöket avslutades när Aveli gick över till ett pågående diplomförsök per person och utbildning. Det fick inget resultat och gav ingen ny väntetid.'
        : 'Alla rätt krävs. Du kan göra om provet 24 september 2026 kl. 12.05 (svensk tid).',
    if (open) ...{
      'unsaved_answers':
          familyAttemptTexts['assessment.learner.attempt.unsaved_answers']!,
      'leave_hint':
          familyAttemptTexts['assessment.learner.attempt.leave_hint']!,
      'cancel_body':
          'Försöket avslutas utan rättning. Du behöver sedan vänta 24 timmar innan du kan starta ett nytt diplomförsök i utbildningen. Vill du bara göra paus kan du lämna provvyn och fortsätta senare.',
    },
    if (action == 'resume') 'cta': 'Fortsätt försöket',
    if (action == 'start') ...{
      'cta': 'Starta ett nytt försök',
      'next':
          'En ny provversion är tillgänglig. Du kan starta ett nytt försök.',
    },
    if (action == 'wait')
      'cooldown':
          'Du kan tidigast starta ett nytt diplomförsök 24 september 2026 kl. 12.05 (svensk tid). Då behöver de vanliga startvillkoren också vara uppfyllda.',
  };
  final credential = <String, Object?>{
    'credential_id': 'cred-1',
    'credential_number': 'AV-2026-000041',
    'title': 'Änglahealer',
    'examiner_signature_name': 'Demo Lärare',
    'issued_at': '2026-09-23T10:05:00+00:00',
    'issued_by_authority': 'aveli',
    'status': credentialStatus,
    'assessment_version': 1,
    'profile_action_available': credentialStatus == 'active',
    'presentation': credentialStatus == 'revoked'
        ? {
            'title': 'Diplomet är återkallat',
            'body':
                'Det här diplomet gäller inte längre. Det tidigare provresultatet finns kvar.',
            'record':
                'Diplomerad Änglahealer · Aveli · 23 september 2026 · provversion 1 · AV-2026-000041',
          }
        : {
            ...issuedPresentation(),
            'issued_by':
                'Utfärdat av Aveli den 23 september 2026, provversion 1',
          },
  };
  if (submitted && passed && pendingPractice) {
    display
      ..['title'] = 'Du har klarat slutprovet.'
      ..['body'] = 'Diplomet utfärdas när din praktik är bekräftad.';
  } else if (submitted && passed) {
    display.addAll(credential['presentation']! as Map<String, Object?>);
  }
  return {
    'state': state,
    'attempt': {
      ...source['attempt']! as Map,
      'id': attemptId,
      'version': 1,
      'course_family_id': 'f-1',
      'title': 'Diplomprov',
      'question_count': questionCount,
    },
    'next_action': action,
    if (action == 'resume')
      'action_target': {'attempt_id': resumeAttemptId ?? attemptId},
    if (action == 'start')
      'action_target': {'assessment_id': 'd-1', 'course_family_id': 'f-1'},
    if (action == 'wait') 'next_attempt_at': '2026-09-24T10:05:00+00:00',
    'course_target': {'course_id': 'c-1'},
    if (command != null) 'command': command,
    if (open)
      'questions': <Object?>[
        for (var n = 1; n <= questionCount; n++)
          {
            'id': 'q-$n',
            'n': n,
            'kind': 'single',
            'prompt': 'Fråga nummer $n?',
            'options': ['A', 'B', 'C', 'D'],
            'authority': 'teacher',
            'presentation': {'help': 'Välj ett alternativ.'},
          },
      ],
    if (submitted) ...{
      'scope': 'family',
      'attempt_id': attemptId,
      'passed': passed,
      'submitted_at': '2026-09-23T10:05:00+00:00',
      'percent_correct': passed ? 100 : 50,
      'credential': passed && !pendingPractice ? credential : null,
      if (passed && pendingPractice) ...{
        'diploma_progress': {
          'state': 'pending_practice',
          'qualification_round_ref': 'round-1',
          'requirements_version_ref': 'req-v1',
        },
        'diploma_actions': [
          {
            'kind': 'view_requirements',
            'target': {
              'course_family_id': 'f-1',
              'qualification_round_ref': 'round-1',
              'requirements_version_ref': 'req-v1',
            },
            'presentation': {'label': 'Visa kravlistan'},
          },
        ],
      },
      if (!passed) 'next_attempt_at': '2026-09-24T10:05:00+00:00',
    },
    if (!open && !submitted)
      'closure': <String, Object?>{
        'reason': state == 'aborted'
            ? 'voluntary_cancel'
            : state == 'closed_legacy'
            ? 'legacy_parallel'
            : 'version_retired',
        'closed_at': '2026-09-23T10:05:00+00:00',
      },
    'presentation': display,
    'text_bundles': familyTestBundles(
      credential: submitted && passed && !pendingPractice,
    ),
  };
}

List<Object?> familyTestBundles({
  bool conduct = false,
  bool credential = false,
}) => [
  for (final raw in learnerTestBundles(
    conduct: conduct,
    credential: credential,
  ))
    if ((raw! as Map)['bundle_id'] == 'assessment.learner.v1')
      <String, Object?>{
        ...Map<String, Object?>.from(raw as Map),
        'hash': 'sha256:sl18-learner-fixture',
        'texts': {...raw['texts'] as Map, ...familyAttemptTexts},
      }
    else
      raw,
];

Map<String, Object?> familyOverviewFixture({
  Map<String, Object?>? openAttempt,
  List<Object?> closures = const [],
  String? nextAction,
}) {
  final action = nextAction ?? (openAttempt == null ? 'start' : 'resume');
  return {
    'course_family_id': 'f-1',
    'open_attempt': openAttempt,
    'closures': closures,
    'next_action': action,
    if (action == 'resume')
      'action_target': {'attempt_id': (openAttempt!['attempt'] as Map)['id']},
    if (action == 'start')
      'action_target': {'assessment_id': 'd-1', 'course_family_id': 'f-1'},
    if (action == 'wait') 'next_attempt_at': '2026-09-24T10:05:00+00:00',
    'course_target': {'course_id': 'c-1'},
    'presentation': {
      'title': openAttempt == null
          ? 'Diplomprov'
          : 'Du har ett pågående diplomförsök',
      if (openAttempt == null)
        'body': 'Du har inget pågående diplomförsök kvar i utbildningen.',
      if (action == 'resume') 'cta': 'Fortsätt försöket',
      if (action == 'start') 'cta': 'Starta ett nytt försök',
      if (action == 'wait')
        'cooldown':
            'Du kan tidigast starta ett nytt diplomförsök 24 september 2026.',
    },
    'text_bundles': familyTestBundles(),
  };
}

Map<String, Object?> familyContextFixture({
  Map<String, Object?>? overview,
  bool blocked = false,
}) {
  final raw = assessmentContextFixture(diploma: true, blocked: blocked);
  return {
    ...raw,
    'gate': {
      ...raw['gate']! as Map,
      'attempt_state': overview ?? familyOverviewFixture(),
    },
    'text_bundles': familyTestBundles(conduct: !blocked),
  };
}

const Map<String, String> familyAttemptTexts = {
  'assessment.learner.submitting': 'Lämnar in dina svar…',
  'assessment.learner.attempt.resume': 'Fortsätt försöket',
  'assessment.learner.attempt.open': 'Visa försöket',
  'assessment.learner.attempt.unsaved_answers':
      'Svar som inte har lämnats in sparas inte mellan besök. När du öppnar provet igen får du samma frågor och svarar på dem på nytt.',
  'assessment.learner.attempt.leave': 'Lämna provvyn',
  'assessment.learner.attempt.leave_hint':
      'Försöket är kvar tills du lämnar in, väljer att avbryta eller provversionen stängs. Svar som inte har lämnats in sparas inte när du lämnar vyn.',
  'assessment.learner.attempt.leave_confirm.title': 'Lämna provvyn?',
  'assessment.learner.attempt.leave_confirm.body':
      'Svar som inte har lämnats in sparas inte när du lämnar vyn. Att lämna vyn avbryter inte försöket.',
  'assessment.learner.attempt.leave_confirm.stay': 'Stanna kvar',
  'assessment.learner.attempt.cancel': 'Avbryt försöket',
  'assessment.learner.attempt.cancel.title': 'Avbryta diplomförsöket?',
  'assessment.learner.attempt.cancel.confirm': 'Ja, avbryt försöket',
  'assessment.learner.attempt.cancel.keep': 'Fortsätt med försöket',
  'assessment.learner.attempt.cancelling': 'Avbryter försöket…',
  'assessment.learner.attempt.cancel_failed':
      'Det gick inte att bekräfta om försöket avbröts. Hämta det senaste läget innan du fortsätter.',
  'assessment.learner.attempt.next.start': 'Starta ett nytt försök',
};

const evidenceRecoveryRequiredBody =
    'Underlaget behöver återställas av Aveli. Dina tidigare resultat finns kvar. Du behöver inte göra om provet.';
const evidenceRecoveryRecordedBody =
    'Aveli har tagit emot ärendet om ditt underlag. Dina tidigare resultat finns kvar. Du behöver inte göra om provet.';
const evidenceRecoveryRequestLabel = 'Begär hjälp med underlaget';
const evidenceRecoveryViewLabel = 'Visa ärendet';

Map<String, Object?> evidenceRecoveryFixture({
  String state = 'required',
  String? recoveryRef,
  String attemptId = 'at-1',
  bool malformed = false,
}) => {
  'state': state,
  'recovery_ref': state == 'recorded' ? (recoveryRef ?? 'case-1') : recoveryRef,
  'presentation': malformed
      ? const <String, Object?>{}
      : {
          'body': state == 'recorded'
              ? evidenceRecoveryRecordedBody
              : evidenceRecoveryRequiredBody,
        },
  'action': {
    'kind': state == 'recorded' ? 'view_recovery' : 'request_recovery',
    'target': state == 'recorded'
        ? {'attempt_id': attemptId, 'recovery_ref': recoveryRef ?? 'case-1'}
        : {'course_family_id': 'fam-1', 'attempt_id': attemptId},
    'presentation': {
      'label': state == 'recorded'
          ? evidenceRecoveryViewLabel
          : evidenceRecoveryRequestLabel,
    },
  },
};

Map<String, Object?> recoveryRefusalBody({bool malformed = false}) => {
  'detail': {
    'read_state': 'recovery',
    'code': 'qualification_evidence_unavailable',
    'recovery': evidenceRecoveryFixture(malformed: malformed),
  },
};
