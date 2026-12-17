import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'assessment_test_fixtures.dart';


List<Map<String, Object?>> _learnerBundle({
  Map<String, String> texts = const <String, String>{
    'assessment.learner.subtest.row.title': 'Delprov',
    'assessment.learner.gate.row.ready': 'Klart att göra',
  },
}) {
  return <Map<String, Object?>>[
    <String, Object?>{
      'bundle_id': 'assessment.learner.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': texts,
    },
  ];
}

Map<String, Object?> _assessment({String scope = 'lesson'}) =>
    <String, Object?>{
      'id': 'a-1',
      'scope': scope,
      'title': 'Delprov 1',
      'course_id': scope == 'family' ? null : 'c-1',
      'lesson_id': scope == 'lesson' ? 'l-1' : null,
      'served_question_count': scope == 'family' ? 20 : 5,
    };

Map<String, Object?> _row({String state = 'ready'}) => <String, Object?>{
  'assessment': _assessment(),
  'version': <String, Object?>{'id': 'v-1', 'version': 2},
  'state': state,
  'after_lesson_position': 1,
  'presentation': rowPresentation(),
  'items': <Object?>[
    if (state == 'locked')
      <String, Object?>{
        'kind': 'lesson',
        'id': 'l-1',
        'state': 'not_completed',
        'presentation': {'status': 'Inte klar'},
      },
  ],
  'passed_at': state == 'passed' ? '2026-09-23T10:00:00+00:00' : null,
};

Map<String, Object?> _coursePayload() => <String, Object?>{
  'course_id': 'c-1',
  'course_family_id': 'f-1',
  'is_family_last_course': false,
  'assessments': <Object?>[_row(), _row(state: 'locked')],
  'text_bundles': _learnerBundle(),
};


Map<String, Object?> _pointer({
  bool published = true,
  bool last = false,
}) => <String, Object?>{
  'exists': true,
  'published': published,
  'last_step_index': 2,
  'last_course_id': 'c-2',
  'last_course_title': 'Steg 2',
  'this_step_index': last ? 2 : 1,
  'subtests_remaining_in_course': published && !last ? 1 : 0,
  'step_end_target': !published
      ? {'kind': 'none', 'assessment_id': null}
      : last
      ? {'kind': 'diploma', 'assessment_id': 'd-1'}
      : {'kind': 'subtest', 'assessment_id': 'a-1'},
  'presentation': !published
      ? <String, Object?>{}
      : <String, Object?>{
          if (!last)
            'row': 'Diplomprov efter steg 2 · Delprov kvar i det här steget: 1',
          'step_end': last
              ? 'Nu väntar diplomprovet'
              : 'Gör delprovet för steg 1',
        },
};

Map<String, Object?> _courseRow() => <String, Object?>{
  ..._row(),
  'assessment': <String, Object?>{
    ..._assessment(scope: 'course'),
    'title': 'Delprov efter kursen',
  },
  'step_number': 1,
  'presentation': <String, Object?>{
    'title': 'Delprov för steg 1 · 5 frågor',
    'status': 'Låst · lektioner kvar i steget: 3',
    'intro_title': 'Delprov för steg 1',
    'purpose':
        'Delprovet visar att du har tagit till dig steget. Alla delprov ska vara klara före diplomprovet.',
    'intro_body': '5 frågor. Alla rätt krävs.',
  },
};

Map<String, Object?> _credential() => <String, Object?>{
  'credential_id': 'cr-1',
  'credential_number': 'AV-2026-000001',
  'title': 'Diplomerad i tarot',
  'examiner_signature_name': 'Demo Lärare',
  'issued_at': '2026-09-23T10:00:00+00:00',
  'issued_by_authority': 'aveli',
  'status': 'active',
  'assessment_version': 3,
  'presentation': issuedPresentation(title: 'Diplomerad i tarot'),
  'profile_action_available': true,
};

Map<String, Object?> _gate(String state) {
  final payload = <String, Object?>{
    'course_family_id': 'f-1',
    'assessment': _assessment(scope: 'family'),
    'version': <String, Object?>{'id': 'v-9', 'version': 3},
    'state': state,
    'learner_state': state,
    'issuance_readiness': {'state': 'ready', 'refusals': []},
    'presentation': {
      'title': 'Diplomprov',
      'status': 'Backendens läge',
      'intro_title': 'Diplomprov',
      'intro_body': '20 frågor från hela utbildningen.',
    },
    'credential_title': 'Änglahealer',
    'text_bundles': _learnerBundle(),
  };
  switch (state) {
    case 'locked':
      payload['checklist'] = <Object?>[
        <String, Object?>{
          'course_id': 'c-1',
          'title': 'Kurs 1',
          'items': <Object?>[
            <String, Object?>{
              'kind': 'subtest',
              'id': 'a-1',
              'state': 'locked',
              'presentation': {'status': 'Låst'},
            },
          ],
        },
        <String, Object?>{'course_id': 'c-2', 'title': 'Kurs 2', 'items': []},
      ];
    case 'ready':
      payload['draw_size'] = 20;
      payload['cooldown_hours'] = 24;
      payload['examiner_signature_name'] = 'Demo Lärare';
      payload['conduct_text_version'] = 1;
      (payload['text_bundles'] as List<Map<String, Object?>>).add(
        <String, Object?>{
          'bundle_id': 'credential.conduct.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'def',
          'texts': <String, String>{
            'credential.conduct.title': 'Regelverk',
            'credential.conduct.body': 'Du svarar själv.',
          },
        },
      );
    case 'passed':
      payload['credential'] = _credential();
      payload['passed_at'] = '2026-09-23T10:00:00+00:00';
  }
  return payload;
}

Map<String, Object?> _question(int n) => <String, Object?>{
  'n': n,
  'id': 'q-$n',
  'kind': 'single',
  'prompt': 'Fråga $n?',
  'options': <String>['A', 'B', 'C', 'D'],
  'authority': 'teacher',
  'presentation': {'help': 'Välj ett alternativ.'},
};

Map<String, Object?> _start() => <String, Object?>{
  'attempt': <String, Object?>{
    'id': 'at-1',
    'assessment_id': 'a-1',
    'version_id': 'v-1',
    'scope': 'lesson',
    'started_at': '2026-09-23T10:00:00+00:00',
    'question_count': 2,
    'conduct_accepted_at': null,
  },
  'questions': <Object?>[_question(1), _question(2)],
  'text_bundles': _learnerBundle(),
};

Map<String, Object?> _subtestResult() => <String, Object?>{
  'scope': 'subtest',
  'attempt_id': 'at-1',
  'submitted_at': '2026-09-23T10:05:00+00:00',
  'correct_count': 4,
  'question_count': 5,
  'passed': false,
  'presentation': {'title': '4 av 5 rätt.'},
  'wrong_positions': <Object?>[
    <String, Object?>{
      'position': 3,
      'question_id': 'q-3',
      'lesson_id': 'l-1',
      'source_block_ref': <String, Object?>{'lesson_id': 'l-1', 'block': 2},
      'explanation': 'Läs om stycket om Solen.',
      'presentation': {'label': 'Fråga 3 · Solen'},
    },
  ],
  'text_bundles': _learnerBundle(),
};

Map<String, Object?> _diplomaResult({bool passed = true}) => <String, Object?>{
  'scope': 'family',
  'attempt_id': 'at-2',
  'submitted_at': '2026-09-23T11:00:00+00:00',
  'percent_correct': passed ? 100 : 60,
  'passed': passed,
  'presentation': {
    'title': 'Backendens resultat',
    if (!passed) 'body': 'Backendens karens.',
  },
  if (!passed) 'next_attempt_at': '2026-09-24T11:00:00+00:00',
  if (passed) 'credential': _credential(),
  'text_bundles': _learnerBundle(),
};

void main() {
  group('CourseAssessmentsPayload', () {
    test('parses rows, versions, items, dates and the learner bundle', () {
      final payload = CourseAssessmentsPayload.fromResponse(_coursePayload());
      expect(payload.courseId, 'c-1');
      expect(payload.courseFamilyId, 'f-1');
      expect(payload.isFamilyLastCourse, isFalse);
      expect(payload.assessments, hasLength(2));
      final ready = payload.assessments.first;
      expect(ready.assessment.scope, AssessmentScope.lesson);
      expect(ready.assessment.lessonId, 'l-1');
      expect(ready.version?.version, 2);
      expect(ready.state, AssessmentGateState.ready);
      expect(ready.items, isEmpty);
      final locked = payload.assessments.last;
      expect(locked.state, AssessmentGateState.locked);
      expect(locked.items.single.kind, AssessmentItemKind.lesson);
      expect(locked.items.single.state, AssessmentItemState.notCompleted);
      expect(
        payload.text.text(AssessmentLearnerTextIds.subtestRowTitle),
        'Delprov',
      );
      expect(payload.text.textOrNull('assessment.learner.result.back'), isNull);
    });

    test('a missing field throws StateError', () {
      final payload = _coursePayload();
      (payload['assessments'] as List<Object?>).add(<String, Object?>{
        'assessment': _assessment(),
        'state': 'ready',
      });
      expect(
        () => CourseAssessmentsPayload.fromResponse(payload),
        throwsStateError,
      );
      expect(
        () => CourseAssessmentsPayload.fromResponse(<String, Object?>{
          'assessments': <Object?>[],
        }),
        throwsStateError,
      );
    });

    test('an unknown state or item state throws StateError', () {
      expect(
        () => CourseAssessmentRow.fromResponse(_row(state: 'open')),
        throwsStateError,
      );
      final row = _row(state: 'locked');
      (row['items'] as List<Object?>)[0] = <String, Object?>{
        'kind': 'lesson',
        'id': 'l-1',
        'state': 'almost',
      };
      expect(() => CourseAssessmentRow.fromResponse(row), throwsStateError);
    });

    test('a payload without its bundle fails explicitly', () {
      final payload = _coursePayload()..remove('text_bundles');
      expect(
        () => CourseAssessmentsPayload.fromResponse(payload),
        throwsStateError,
      );
    });

    test('an empty bundle value is refused', () {
      final payload = _coursePayload();
      payload['text_bundles'] = _learnerBundle(
        texts: <String, String>{'assessment.learner.subtest.row.title': ''},
      );
      expect(
        () => CourseAssessmentsPayload.fromResponse(payload),
        throwsStateError,
      );
    });
  });

  group('CourseAssessmentsPayload diploma pointer', () {
    test(
      'a published diploma pointer carries the step facts, the target and the rendered sentences',
      () {
        final payload = CourseAssessmentsPayload.fromResponse(<String, Object?>{
          ..._coursePayload(),
          'diploma_pointer': _pointer(),
        });
        final pointer = payload.diplomaPointer!;
        expect(pointer.exists, isTrue);
        expect(pointer.published, isTrue);
        expect(pointer.lastStepIndex, 2);
        expect(pointer.lastCourseId, 'c-2');
        expect(pointer.lastCourseTitle, 'Steg 2');
        expect(pointer.thisStepIndex, 1);
        expect(pointer.subtestsRemainingInCourse, 1);
        expect(pointer.stepEndTarget.kind, DiplomaStepEndTargetKind.subtest);
        expect(pointer.stepEndTarget.assessmentId, 'a-1');
        expect(
          pointer.row,
          'Diplomprov efter steg 2 · Delprov kvar i det här steget: 1',
        );
        expect(pointer.stepEnd, 'Gör delprovet för steg 1');
      },
    );

    test(
      'an old course read without diploma_pointer or step_number parses and yields null',
      () {
        final payload = CourseAssessmentsPayload.fromResponse(_coursePayload());
        expect(payload.diplomaPointer, isNull);
        expect(payload.isFamilyLastCourse, isFalse);
        for (final row in payload.assessments) {
          expect(row.stepNumber, isNull);
          expect(row.purpose, isNull);
        }
      },
    );

    test('a null diploma_pointer means a course outside a family', () {
      final payload = CourseAssessmentsPayload.fromResponse(<String, Object?>{
        ..._coursePayload(),
        'course_family_id': null,
        'diploma_pointer': null,
      });
      expect(payload.courseFamilyId, isNull);
      expect(payload.diplomaPointer, isNull);
    });

    test(
      'an unpublished pointer carries an empty presentation and no step-end target',
      () {
        final pointer = DiplomaPointer.fromResponse(_pointer(published: false));
        expect(pointer.exists, isTrue);
        expect(pointer.published, isFalse);
        expect(pointer.stepEndTarget.kind, DiplomaStepEndTargetKind.none);
        expect(pointer.stepEndTarget.assessmentId, isNull);
        expect(pointer.row, isNull);
        expect(pointer.stepEnd, isNull);
      },
    );

    test('the last course points at the diploma test and carries no row', () {
      final pointer = DiplomaPointer.fromResponse(_pointer(last: true));
      expect(pointer.thisStepIndex, 2);
      expect(pointer.stepEndTarget.kind, DiplomaStepEndTargetKind.diploma);
      expect(pointer.stepEndTarget.assessmentId, 'd-1');
      expect(pointer.row, isNull);
      expect(pointer.stepEnd, 'Nu väntar diplomprovet');
    });

    test(
      'a family without a diploma test reads exists false with null steps',
      () {
        final pointer = DiplomaPointer.fromResponse(<String, Object?>{
          ..._pointer(published: false),
          'exists': false,
          'last_step_index': null,
          'last_course_id': null,
          'last_course_title': null,
          'this_step_index': null,
        });
        expect(pointer.exists, isFalse);
        expect(pointer.lastStepIndex, isNull);
        expect(pointer.lastCourseId, isNull);
        expect(pointer.lastCourseTitle, isNull);
        expect(pointer.thisStepIndex, isNull);
      },
    );

    test(
      'a course-scope row carries its step number and the purpose sentence',
      () {
        final row = CourseAssessmentRow.fromResponse(_courseRow());
        expect(row.assessment.scope, AssessmentScope.course);
        expect(row.stepNumber, 1);
        expect(row.presentation.text('title'), 'Delprov för steg 1 · 5 frågor');
        expect(row.presentation.text('intro_title'), 'Delprov för steg 1');
        expect(
          row.purpose,
          startsWith('Delprovet visar att du har tagit till dig steget.'),
        );
        final lessonRow = CourseAssessmentRow.fromResponse(<String, Object?>{
          ..._row(),
          'step_number': null,
        });
        expect(lessonRow.stepNumber, isNull);
        expect(lessonRow.purpose, isNull);
      },
    );

    test(
      'an unknown step-end target kind or a missing pointer fact throws',
      () {
        expect(
          () => DiplomaPointer.fromResponse(<String, Object?>{
            ..._pointer(),
            'step_end_target': {'kind': 'lesson', 'assessment_id': 'l-1'},
          }),
          throwsStateError,
        );
        expect(
          () => DiplomaPointer.fromResponse(_pointer()..remove('published')),
          throwsStateError,
        );
        expect(
          () => CourseAssessmentRow.fromResponse(<String, Object?>{
            ..._courseRow(),
            'step_number': 'one',
          }),
          throwsStateError,
        );
        expect(
          () => CourseAssessmentsPayload.fromResponse(<String, Object?>{
            ..._coursePayload(),
            'diploma_pointer': <String, Object?>{..._pointer()}
              ..remove('step_end_target'),
          }),
          throwsStateError,
        );
      },
    );
  });

  group('DiplomaGatePayload', () {
    test('locked carries the checklist per course', () {
      final gate = DiplomaGatePayload.fromResponse(_gate('locked'));
      expect(gate.state, AssessmentGateState.locked);
      expect(gate.credentialTitle, 'Änglahealer');
      expect(gate.checklist, hasLength(2));
      expect(gate.checklist.first.courseId, 'c-1');
      expect(
        gate.checklist.first.items.single.kind,
        AssessmentItemKind.subtest,
      );
      expect(gate.checklist.last.isDone, isTrue);
      expect(gate.drawSize, isNull);
      expect(gate.credential, isNull);
    });

    test('ready carries draw size, cooldown, examiner, conduct version and '
        'the conduct bundle', () {
      final gate = DiplomaGatePayload.fromResponse(_gate('ready'));
      expect(gate.state, AssessmentGateState.ready);
      expect(gate.drawSize, 20);
      expect(gate.cooldownHours, 24);
      expect(gate.examinerSignatureName, 'Demo Lärare');
      expect(gate.conductTextVersion, 1);
      expect(gate.checklist, isEmpty);
      expect(gate.text.text(CredentialConductTextIds.body), 'Du svarar själv.');
      expect(gate.text.text(AssessmentLearnerTextIds.gateRowReady), isNotEmpty);
    });

    test('passed carries the credential summary and the date', () {
      final gate = DiplomaGatePayload.fromResponse(_gate('passed'));
      expect(gate.state, AssessmentGateState.passed);
      expect(gate.credential?.credentialNumber, 'AV-2026-000001');
      expect(gate.credential?.assessmentVersion, 3);
      expect(gate.passedAt, isNotNull);
    });

    test('ready without its fields throws StateError', () {
      final gate = _gate('ready')..remove('conduct_text_version');
      expect(() => DiplomaGatePayload.fromResponse(gate), throwsStateError);
    });

    test('a credential summary with provenance is refused', () {
      final gate = _gate('passed');
      (gate['credential']
              as Map<String, Object?>)['enrollment_source_provenance'] =
          'course_id=x;';
      expect(() => DiplomaGatePayload.fromResponse(gate), throwsStateError);
    });
  });

  group('AssessmentAttemptStart', () {
    test('question help is required and boolean labels retain wire order', () {
      for (final options in [
        <String>['Falskt', 'Sant'],
        <String>['Sant', 'Falskt'],
      ]) {
        final question = ServedQuestion.fromResponse({
          ..._question(1),
          'kind': 'boolean',
          'options': options,
        });
        expect(question.options, options);
        expect(question.presentation.text('help'), 'Välj ett alternativ.');
      }
      final missingHelp = _question(1)..remove('presentation');
      expect(() => ServedQuestion.fromResponse(missingHelp), throwsStateError);
      expect(
        () => ServedQuestion.fromResponse({
          ..._question(1),
          'kind': 'boolean',
          'options': [false, true],
        }),
        throwsStateError,
      );
    });

    test('only the explicit server course target supplies a destination', () {
      final start = AssessmentAttemptStart.fromResponse({
        ..._start(),
        'course_target': {'course_id': 'authorized-course'},
      });
      expect(start.courseTarget?.courseId, 'authorized-course');
      final result = AssessmentResult.fromResponse({
        ..._subtestResult(),
        'course_target': null,
        'course_id': 'untrusted-hint',
      });
      expect(result.courseTarget, isNull);
      for (final target in [
        {'course_id': ''},
        {'course_id': ' '},
        {'course_id': 2},
        {'course_id': 'ok', 'href': '/other'},
        'bad',
      ]) {
        expect(
          () => AssessmentResult.fromResponse({
            ..._subtestResult(),
            'course_target': target,
          }),
          throwsStateError,
        );
      }
    });

    test('parses the attempt and the served questions in order', () {
      final start = AssessmentAttemptStart.fromResponse(_start());
      expect(start.attempt.id, 'at-1');
      expect(start.attempt.scope, AssessmentScope.lesson);
      expect(start.attempt.conductAcceptedAt, isNull);
      expect(start.questions.map((q) => q.n), <int>[1, 2]);
      expect(start.questions.first.kind, AssessmentQuestionKind.single);
      expect(start.questions.first.options, hasLength(4));
    });

    test('a served question with a key or an explanation is refused', () {
      for (final leak in <String, Object?>{
        'correct': <int>[0],
        'answer_keys': <Object?>[],
        'keys': <Object?>[],
        'explanation': 'x',
      }.entries) {
        final start = _start();
        (start['questions'] as List<Object?>)[0] = <String, Object?>{
          ..._question(1),
          leak.key: leak.value,
        };
        expect(
          () => AssessmentAttemptStart.fromResponse(start),
          throwsStateError,
          reason: leak.key,
        );
      }
    });

    test('a count that disagrees with the served questions is refused', () {
      final start = _start();
      (start['attempt'] as Map<String, Object?>)['question_count'] = 3;
      expect(
        () => AssessmentAttemptStart.fromResponse(start),
        throwsStateError,
      );
    });

    test('request bodies carry exactly the backend schema', () {
      expect(const AssessmentAttemptStartRequest().toJson(), isEmpty);
      expect(
        const AssessmentAttemptStartRequest(conductTextVersion: 1).toJson(),
        <String, Object?>{'conduct_text_version': 1},
      );
      expect(
        const AssessmentAttemptSubmitRequest(
          answers: <String, List<int>>{
            'q-1': <int>[2],
            'q-2': <int>[0, 3],
          },
        ).toJson(),
        <String, Object?>{
          'answers': <String, Object?>{
            'q-1': <int>[2],
            'q-2': <int>[0, 3],
          },
        },
      );
    });
  });

  group('AssessmentResult', () {
    test('a sub-test result carries counts and the wrong positions', () {
      final result = AssessmentResult.fromResponse(_subtestResult());
      expect(result, isA<SubtestResult>());
      final subtest = result as SubtestResult;
      expect(subtest.passed, isFalse);
      expect(subtest.correctCount, 4);
      expect(subtest.questionCount, 5);
      expect(subtest.wrongPositions.single.position, 3);
      expect(subtest.wrongPositions.single.lessonId, 'l-1');
      expect(subtest.wrongPositions.single.explanation, contains('Solen'));
      expect(
        subtest.text.text(AssessmentLearnerTextIds.subtestRowTitle),
        'Delprov',
      );
    });

    test(
      'a diploma result carries the share, the cooldown or the credential',
      () {
        final failed =
            AssessmentResult.fromResponse(_diplomaResult(passed: false))
                as DiplomaResult;
        expect(failed.percentCorrect, 60);
        expect(failed.nextAttemptAt, isNotNull);
        expect(failed.credential, isNull);
        final passed =
            AssessmentResult.fromResponse(_diplomaResult()) as DiplomaResult;
        expect(passed.percentCorrect, 100);
        expect(passed.nextAttemptAt, isNull);
        expect(passed.credential?.title, 'Diplomerad i tarot');
      },
    );

    test(
      'a diploma result with positions, explanations or a count is refused',
      () {
        for (final leak in <String, Object?>{
          'wrong_positions': <Object?>[],
          'explanation': 'x',
          'correct_count': 20,
        }.entries) {
          final result = _diplomaResult()..[leak.key] = leak.value;
          expect(
            () => AssessmentResult.fromResponse(result),
            throwsStateError,
            reason: leak.key,
          );
        }
      },
    );

    test('no result carries a key', () {
      for (final leak in <String>['correct', 'answer_keys', 'keys']) {
        expect(
          () => AssessmentResult.fromResponse(
            _subtestResult()..[leak] = <Object?>[],
          ),
          throwsStateError,
          reason: leak,
        );
        expect(
          () => AssessmentResult.fromResponse(
            _diplomaResult()..[leak] = <Object?>[],
          ),
          throwsStateError,
          reason: leak,
        );
      }
      final wrong = _subtestResult();
      ((wrong['wrong_positions'] as List<Object?>)[0]
          as Map<String, Object?>)['correct'] = <int>[
        1,
      ];
      expect(() => AssessmentResult.fromResponse(wrong), throwsStateError);
    });

    test('an unknown scope or a missing field throws StateError', () {
      expect(
        () => AssessmentResult.fromResponse(_subtestResult()..['scope'] = 'x'),
        throwsStateError,
      );
      expect(
        () => AssessmentResult.fromResponse(
          _subtestResult()..remove('question_count'),
        ),
        throwsStateError,
      );
      expect(
        () => AssessmentResult.fromResponse(
          _diplomaResult(passed: false)..remove('next_attempt_at'),
        ),
        throwsStateError,
      );
    });
  });
}
