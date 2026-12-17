import 'package:flutter_test/flutter_test.dart';
import 'package:dio/dio.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show AssessmentQuestionKind, AssessmentScope;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';


List<Object?> _studioBundle() => <Object?>[
  <String, Object?>{
    'bundle_id': 'assessment.studio.v1',
    'locale': 'sv-SE',
    'version': '1',
    'hash': 'abc',
    'texts': <String, String>{
      'assessment.studio.section.title': 'Delprov och diplomprov',
      'assessment.studio.publish.refused.bank_too_small':
          'Banken är för liten.',
    },
  },
];

Map<String, Object?> _assessment({String scope = 'lesson'}) =>
    <String, Object?>{
      'id': 'a-1',
      'course_family_id': 'f-1',
      'scope': scope,
      'course_id': scope == 'family' ? null : 'c-1',
      'lesson_id': scope == 'lesson' ? 'l-1' : null,
      'title': 'Delprov 1',
      'served_question_count': scope == 'family' ? 20 : 5,
      'status': 'draft',
      'author_user_id': 't-1',
      'created_at': '2026-09-22T10:00:00+00:00',
      'updated_at': '2026-09-22T10:00:00+00:00',
    };

Map<String, Object?> _version({bool published = false}) => <String, Object?>{
  'id': published ? 'v-1' : 'v-2',
  'assessment_id': 'a-1',
  'version': published ? 1 : 2,
  'published_at': published ? '2026-09-22T12:00:00+00:00' : null,
  'published_by': published ? 't-1' : null,
  'question_bank_hash': published ? 'ab' * 32 : null,
  'lesson_ids': <String>['l-1'],
  'operator_approved_by': null,
  'operator_approved_at': null,
  'created_at': '2026-09-22T10:00:00+00:00',
};

Map<String, Object?> _row() => <String, Object?>{
  'presentation': {
    'title': 'Serverns provrad',
    'draw': '5 frågor',
    'publish_title': 'Publicera version 2',
    'publish_body': 'Serverns publiceringsfakta.',
  },
  'publication_refusal_details': [
    {
      'code': 'bank_too_small',
      'facts': {'required': 25},
      'message': 'Minst 25 frågor krävs.',
    },
    {
      'code': 'unapproved',
      'facts': {'count': 1},
      'message': 'En fråga behöver godkännas.',
    },
  ],
  'assessment': _assessment(),
  'draft_version': _version(),
  'published_version': _version(published: true),
  'bank_size': 3,
  'draw_size': 5,
  'publication_refusals': <String>['bank_too_small', 'unapproved'],
};

Map<String, Object?> _question({bool approved = false}) => <String, Object?>{
  'presentation': {'source': 'Källa: Solen, 2'},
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
  'approved_by': approved ? 't-1' : null,
  'approved_at': approved ? '2026-09-22T11:00:00+00:00' : null,
  'created_at': '2026-09-22T10:30:00+00:00',
  'correct': <int>[0],
};

Map<String, Object?> _lessonOption({Object? sourceBlocks}) => {
  'lesson_id': 'l-1',
  'lesson_title': 'Solen',
  'position': 1,
  'presentation': {'label': 'Lektion 1: Solen'},
  'source_blocks': sourceBlocks,
};

Map<String, Object?> _sourceBlock() => {
  'block': 0,
  'block_id': 'text-block-1',
  'presentation': {'label': 'Solen står för glädje.'},
};

Map<String, Object?> _run() => <String, Object?>{
  'presentation': {
    'status': 'Frågeförslagen är klara för din granskning.',
    'no_text': 'Serverns rad om textlösa lektioner.',
  },
  'id': 'r-1',
  'course_id': 'c-1',
  'requested_by': 't-1',
  'model': 'gpt-6-astra',
  'register_row': 6,
  'status': 'completed',
  'input_lesson_count': 4,
  'output_question_count': 12,
  'requested_at': '2026-09-22T10:00:00+00:00',
  'started_at': '2026-09-22T10:00:01+00:00',
  'completed_at': '2026-09-22T10:01:00+00:00',
  'no_text_lessons': <Object?>[
    <String, Object?>{
      'lesson_id': 'l-4',
      'lesson_title': 'Video',
      'text_length': 12,
    },
  ],
  'text_lesson_count': 3,
};

Map<String, Object?> _definition() => <String, Object?>{
  'presentation': {'title': 'Diplomerad i tarot'},
  'course_family_id': 'f-1',
  'title': 'Diplomerad i tarot',
  'title_status': 'proposed',
  'title_approved_by': null,
  'title_approved_at': null,
  'examiner_user_id': 't-1',
  'examiner_signature_name': 'Demo Lärare',
  'family_assessment_id': 'a-9',
  'quality_assurance_confirmed_by': 't-1',
  'quality_assurance_confirmed_at': '2026-09-22T13:00:00+00:00',
  'active': false,
  'created_at': '2026-09-22T13:00:00+00:00',
  'updated_at': '2026-09-22T13:00:00+00:00',
};


Map<String, Object?> _runFacts({bool released = false}) => <String, Object?>{
  ..._run(),
  'status': released ? 'failed' : 'running',
  'completed_at': released ? '2026-09-22T10:40:00+00:00' : null,
  'presentation': released
      ? {
          'status':
              'Genereringen avbröts efter 9 förslag från Steg 2. De väntar på din granskning. Tryck igen för att fylla resten.',
          'skipped':
              'Lektioner som inte gav några förslag: 1. Frågorna till dem skriver du själv.',
        }
      : {
          'status': 'Frågeförslagen skapas.',
          'progress': 'Lektioner klara: 1 av 2 · Förslag hittills: 9',
          'no_text':
              'Lektioner utan frågeunderlag: 0. Frågorna till dem skriver du själv.',
        },
  'no_text_lessons': <Object?>[],
  'course_title': 'Steg 2',
  'unapproved_draft_count': 9,
  'progress': {
    'lessons_done': 1,
    'lessons_total': 2,
    'lessons_skipped': released ? 1 : 0,
    'drafts_so_far': 9,
  },
  'written': <Object?>[
    {'assessment_id': 'a-1', 'count': 9},
  ],
  'release_reason': released ? 'released_stale' : null,
};

Map<String, Object?> _family({bool last = false}) => <String, Object?>{
  'is_intro_course': false,
  'is_step': true,
  'is_last_course': last,
  'diploma_eligible': true,
  'premium_step': {'index': last ? 2 : 1, 'total': 2},
  'last_course': {'id': 'c-2', 'title': 'Steg 2'},
  'diploma_assessment': {'id': 'a-9', 'title': 'Diplomprov'},
  'presentation': {
    if (!last)
      'home_hint':
          'Diplomprovet, signaturen och titeln sköts i utbildningens sista kurs: Steg 2.',
    'create_confirm':
        'Delprovet läggs efter kursen: 5 frågor per försök ur en bank på minst 25. Placeringen går inte att flytta. Frågeförslag skapas för delprovet och för stegets andel av diplomprovet, 30 frågor.',
  },
};

Map<String, Object?> _generation({
  Map<String, Object?>? run,
}) => <String, Object?>{
  'can_generate': run == null,
  'needed': {'lessons': 0, 'subtest': 16, 'family_share': 0, 'total': 16},
  'targets': <Object?>[
    {
      'assessment_id': 'a-1',
      'scope': 'course',
      'need': 16,
      'text_lessons': 2,
      'share': null,
    },
    {
      'assessment_id': 'a-9',
      'scope': 'family',
      'need': 0,
      'text_lessons': 2,
      'share': 30,
    },
  ],
  'family_share': {'quota': 30, 'drafted': 30, 'approved': 0, 'need': 0},
  'active_run': run,
  'latest_run': run,
  'presentation': {
    'cta': 'Skapa frågeförslag från kursmaterialet',
    if (run != null)
      'blocked': 'En generering pågår redan i Steg 2. Vänta tills den är klar.',
  },
};

Map<String, Object?> _courseRow() => <String, Object?>{
  ..._row(),
  'assessment': _assessment(scope: 'course'),
  'published_version': null,
  'can_delete': true,
  'draw_locked': {'locked': false, 'reason': null},
  'can_new_version': false,
  'presentation': {
    'title': 'Delprov efter kursen',
    'draw': '5 frågor',
    'publish_title': 'Publicera version 2',
    'publish_body': 'Serverns publiceringsfakta.',
    'delete_confirm':
        'Provet och dess 3 frågeförslag tas bort. Det går inte att ångra.',
  },
};

Map<String, Object?> _familyRow() => <String, Object?>{
  ..._row(),
  'assessment': _assessment(scope: 'family'),
  'can_delete': false,
  'draw_locked': {'locked': true, 'reason': 'published'},
  'can_new_version': false,
  'operator_approval': {'state': 'invalidated', 'reason': 'lessons_changed'},
  'presentation': {
    'title': 'Diplomprov',
    'draw': '20 frågor',
    'publish_title': 'Publicera version 2',
    'publish_body': 'Serverns publiceringsfakta.',
    'operator_approval':
        'Avelis godkännande gäller inte längre, eftersom lektionerna i utbildningen ändrades.',
  },
};

Map<String, Object?> _publishedRow() => <String, Object?>{
  ..._row(),
  'draft_version': null,
  'publication_refusals': <String>[],
  'publication_refusal_details': <Object?>[],
  'can_delete': false,
  'draw_locked': {'locked': true, 'reason': 'published'},
  'can_new_version': true,
  'presentation': {
    'title': 'Diplomprov',
    'draw': '20 frågor',
    'new_version_confirm':
        'Den publicerade banken kopieras till version 2. Du godkänner frågorna på nytt. Aveli godkänner diplomprovets version innan den publiceras.',
  },
};

Map<String, Object?> _newRead({
  bool last = false,
  Map<String, Object?>? run,
}) => <String, Object?>{
  'course_id': last ? 'c-2' : 'c-1',
  'course_family_id': 'f-1',
  'presentation': {'bank_status': 'Serverns bankstatus'},
  'lesson_options': <Object?>[],
  'assessments': <Object?>[_courseRow()],
  'family': _family(last: last),
  'family_assessment': last ? _familyRow() : null,
  'family_share': {
    'quota': 30,
    'drafted': 30,
    'approved': 12,
    'presentation': {
      'share': 'Stegets andel av diplomprovet: 12 av 30 frågor godkända',
    },
  },
  'diploma_draw_options': last
      ? <Object?>[
          for (var draw = 20; draw <= 25; draw++)
            {
              'draw': draw,
              'bank': 3 * draw,
              'default': draw == 20,
              'presentation': {
                'label': '$draw frågor',
                'create_confirm':
                    'Diplomprovet skapas för hela utbildningen: $draw frågor per försök ur en bank på minst ${3 * draw}. Antalet låses när Aveli har godkänt versionen.',
              },
            },
        ]
      : null,
  'generation': _generation(run: run),
  'credential_definition': {..._definition(), 'signature_locked': true},
  'text_bundles': _studioBundle(),
};

Map<String, Object?> _oldRead() => <String, Object?>{
  'course_id': 'c-1',
  'presentation': {'bank_status': 'Serverns bankstatus'},
  'lesson_options': <Object?>[],
  'course_family_id': 'f-1',
  'assessments': <Object?>[_row()],
  'family_assessment': <String, Object?>{
    ..._row(),
    'assessment': _assessment(scope: 'family'),
  },
  'credential_definition': _definition(),
  'text_bundles': _studioBundle(),
};

Map<String, Object?> _stepReceipt({bool reused = false}) => <String, Object?>{
  'assessment': _assessment(scope: 'course'),
  'created': true,
  'run_id': 'r-1',
  'status': 'requested',
  'reused': reused,
  'run': {..._runFacts(), 'run_id': 'r-1', 'reused': reused},
  'presentation': {
    'status': 'Frågeförslagen skapas.',
    if (reused)
      'reused': 'En generering pågår redan i Steg 2. Vänta tills den är klar.',
  },
};

DioException _refusal(
  String code,
  Map<String, Object?> facts,
  String message, {
  int status = 409,
}) {
  final request = RequestOptions(path: '/studio/assessments/a');
  return DioException(
    requestOptions: request,
    response: Response(
      requestOptions: request,
      statusCode: status,
      data: {
        'detail': {...facts, 'code': code, 'facts': facts, 'message': message},
      },
    ),
  );
}

void main() {
  test('boolean request keeps bool values and explicit source facts', () {
    const request = StudioDraftQuestionInput(
      position: 1,
      kind: AssessmentQuestionKind.boolean,
      prompt: 'St?mmer det?',
      options: [true, false],
      explanation: 'D?rf?r.',
      sourceBlockRef: {'lesson_id': 'l-1', 'block': 0},
      correct: [1],
    );
    expect(request.toJson()['options'], [true, false]);
    expect(request.toJson()['correct'], [1]);
    expect(request.toJson()['source_block_ref'], {
      'lesson_id': 'l-1',
      'block': 0,
    });
    const edit = StudioQuestionEditRequest(
      position: 3,
      kind: AssessmentQuestionKind.boolean,
      prompt: 'St?mmer det?',
      options: [false, true],
      explanation: 'D?rf?r.',
      sourceBlockRef: {'lesson_id': 'l-1', 'block': 2},
      correct: [0],
    );
    expect(edit.toJson()['options'], [false, true]);
    expect(edit.toJson()['position'], 3);
  });

  test('repository refusals require backend prose even for unknown codes', () {
    final request = RequestOptions(path: '/studio/assessments/a/publish');
    DioException failure(Map<String, Object?> detail) => DioException(
      requestOptions: request,
      response: Response(
        requestOptions: request,
        statusCode: 409,
        data: {'detail': detail},
      ),
    );
    final parsed = StudioAssessmentRefusal.fromError(
      failure({
        'code': 'unknown-reason',
        'facts': <String, Object?>{},
        'message': 'Serverns färdiga meddelande.',
      }),
    );
    expect(parsed?.message, 'Serverns färdiga meddelande.');
    expect(parsed?.code, 'unknown-reason');
    expect(
      StudioAssessmentRefusal.fromError(failure({'code': 'unknown-reason'})),
      isNull,
    );
    final refused = StudioPublicationRefused.fromError(
      failure({
        'code': 'publication_refused',
        'reasons': ['empty_lesson'],
        'publication_refusal_details': [
          {
            'code': 'empty_lesson',
            'facts': {'lesson_id': 'a'},
            'message': 'Lektionen Solen saknar innehåll.',
          },
          {
            'code': 'empty_lesson',
            'facts': {'lesson_id': 'b'},
            'message': 'Lektionen Månen saknar innehåll.',
          },
        ],
      }),
    );
    expect(refused?.details, hasLength(2));
    expect(refused?.reasons, ['empty_lesson']);
  });
  test('required presentation and completed refusal details fail closed', () {
    expect(
      () => StudioCourseAssessmentRow.fromResponse(
        _row()..remove('presentation'),
      ),
      throwsStateError,
    );
    expect(
      () => StudioCourseAssessmentRow.fromResponse(
        _row()
          ..['presentation'] = {
            'title': 'Prov',
            'draw': '{antal} frågor',
            'publish_title': 'Publicera',
            'publish_body': 'Text',
          },
      ),
      throwsStateError,
    );
    expect(
      () => StudioCourseAssessmentRow.fromResponse(
        _row()..['publication_refusal_details'] = [],
      ),
      throwsStateError,
    );
    expect(
      () => StudioGenerationRun.fromResponse(_run()..remove('presentation')),
      throwsStateError,
    );
  });
  test(
    'absent source prose is omitted and provider errors are not a model field',
    () {
      final question = StudioDraftQuestion.fromResponse(
        _question()
          ..remove('presentation')
          ..['source_block_ref'] = null,
      );
      expect(question.presentation.optional('source'), isNull);
      expect(question.sourceBlockRef, isEmpty);
      final run = StudioGenerationRun.fromResponse(
        _run()..['error_code'] = 'provider raw details',
      );
      expect(
        run.presentation.text('status'),
        'Frågeförslagen är klara för din granskning.',
      );
    },
  );
  group('StudioLessonOption source blocks', () {
    test('missing and null source blocks retain the older-server state', () {
      for (final payload in [
        _lessonOption()..remove('source_blocks'),
        _lessonOption(),
      ]) {
        final lesson = StudioLessonOption.fromResponse(payload);
        expect(lesson.sourceBlocks, isNull);
        expect(lesson.id, 'l-1');
        expect(lesson.presentation.text('label'), 'Lektion 1: Solen');
      }
    });

    test('the existing constructor does not require source blocks', () {
      final parsed = StudioLessonOption.fromResponse(_lessonOption());
      final lesson = StudioLessonOption(
        id: parsed.id,
        title: parsed.title,
        position: parsed.position,
        presentation: parsed.presentation,
      );
      expect(lesson.sourceBlocks, isNull);
    });

    test('an empty list explicitly means no valid source blocks', () {
      final lesson = StudioLessonOption.fromResponse(
        _lessonOption(sourceBlocks: []),
      );
      expect(lesson.sourceBlocks, isNotNull);
      expect(lesson.sourceBlocks, isEmpty);
    });

    test('valid blocks preserve server order, IDs and labels', () {
      final lesson = StudioLessonOption.fromResponse(
        _lessonOption(
          sourceBlocks: [
            _sourceBlock()..['block'] = 3,
            _sourceBlock()..remove('block_id'),
          ],
        ),
      );
      final blocks = lesson.sourceBlocks!;
      expect(blocks.map((option) => option.block), [3, 0]);
      expect(blocks.map((option) => option.blockId), ['text-block-1', null]);
      expect(blocks.first.label, 'Solen står för glädje.');
      expect(() => blocks.clear(), throwsUnsupportedError);
    });

    test(
      'authored source text preserves braces without relaxing catalog prose',
      () {
        const label = 'Svar med {tecken} och mängden {a, b}.';
        final source = StudioSourceBlockOption.fromResponse(
          _sourceBlock()..['presentation'] = {'label': label},
        );
        expect(source.label, label);
        expect(
          () => SurfacePresentation.fromResponse({'label': label}),
          throwsStateError,
        );
      },
    );

    test('a draft bank carries its lessons source block choices', () {
      final bank = StudioDraftBankPayload.fromResponse({
        'assessment_id': 'a-1',
        'version': {'id': 'v-2', 'version': 2},
        'questions': [_question()],
        'lesson_options': [
          _lessonOption(sourceBlocks: [_sourceBlock()]),
        ],
        'publication_refusals': <String>[],
        'publication_refusal_details': <Object?>[],
        'presentation': {'review_header': 'Serverns granskningsrubrik'},
        'text_bundles': _studioBundle(),
      });
      expect(bank.lessonOptions.single.sourceBlocks!.single.block, 0);
      expect(
        bank.lessonOptions.single.sourceBlocks!.single.blockId,
        'text-block-1',
      );
    });

    test('duplicate indexes are refused even when their IDs differ', () {
      expect(
        () => StudioLessonOption.fromResponse(
          _lessonOption(
            sourceBlocks: [
              _sourceBlock(),
              _sourceBlock()..['block_id'] = 'different-block-id',
            ],
          ),
        ),
        throwsStateError,
      );
    });

    test('malformed block lists, indexes, IDs and labels are refused', () {
      final invalidLists = <String, Object?>{
        'not a list': {},
        'string list': 'blocks',
        'null entry': [null],
        'non-object entry': [0],
        'missing index': [_sourceBlock()..remove('block')],
        'negative index': [_sourceBlock()..['block'] = -1],
        'string index': [_sourceBlock()..['block'] = '0'],
        'fractional index': [_sourceBlock()..['block'] = 0.5],
        'integral double index': [_sourceBlock()..['block'] = 0.0],
        'boolean index': [_sourceBlock()..['block'] = true],
        'null index': [_sourceBlock()..['block'] = null],
        'empty ID': [_sourceBlock()..['block_id'] = ''],
        'blank ID': [_sourceBlock()..['block_id'] = '  '],
        'non-string ID': [_sourceBlock()..['block_id'] = 1],
        'null ID': [_sourceBlock()..['block_id'] = null],
        'missing presentation': [_sourceBlock()..remove('presentation')],
        'missing label': [_sourceBlock()..['presentation'] = {}],
        'empty label': [
          _sourceBlock()..['presentation'] = {'label': ''},
        ],
        'blank label': [
          _sourceBlock()..['presentation'] = {'label': '  '},
        ],
        'non-string label': [
          _sourceBlock()..['presentation'] = {'label': 1},
        ],
        'null label': [
          _sourceBlock()..['presentation'] = {'label': null},
        ],
      };
      for (final invalid in invalidLists.entries) {
        expect(
          () => StudioLessonOption.fromResponse(
            _lessonOption(sourceBlocks: invalid.value),
          ),
          throwsStateError,
          reason: invalid.key,
        );
      }
    });
  });

  group('StudioCourseAssessmentsPayload', () {
    test('parses rows with versions, bank and draw sizes and refusals', () {
      final payload = StudioCourseAssessmentsPayload.fromResponse(
        <String, Object?>{
          'course_id': 'c-1',
          'presentation': {'bank_status': 'Serverns bankstatus'},
          'lesson_options': [
            {
              'lesson_id': 'l-1',
              'lesson_title': 'Solen',
              'position': 1,
              'presentation': {'label': 'Lektion 1: Solen'},
            },
          ],
          'course_family_id': 'f-1',
          'assessments': <Object?>[_row()],
          'family_assessment': <String, Object?>{
            ..._row(),
            'assessment': _assessment(scope: 'family'),
          },
          'credential_definition': _definition(),
          'text_bundles': _studioBundle(),
        },
      );
      final row = payload.assessments.single;
      expect(row.assessment.scope, AssessmentScope.lesson);
      expect(row.assessment.status, StudioAssessmentStatus.draft);
      expect(row.assessment.authorUserId, 't-1');
      expect(row.draftVersion?.version, 2);
      expect(row.publishedVersion?.isPublished, isTrue);
      expect(row.bankSize, 3);
      expect(row.drawSize, 5);
      expect(row.isPublishable, isFalse);
      expect(payload.presentation.text('bank_status'), 'Serverns bankstatus');
      expect(
        payload.lessonOptions.single.presentation.text('label'),
        'Lektion 1: Solen',
      );
      expect(
        row.publicationRefusalDetails.first.message,
        'Minst 25 frågor krävs.',
      );
      expect(row.publicationRefusals, contains('bank_too_small'));
      expect(
        payload.familyAssessment?.assessment.scope,
        AssessmentScope.family,
      );
      expect(payload.credentialDefinition?.title, 'Diplomerad i tarot');
      expect(
        payload.text.text(StudioAssessmentTextIds.sectionTitle),
        'Delprov och diplomprov',
      );
    });

    test('a missing field or an unknown status throws StateError', () {
      expect(
        () => StudioAssessment.fromResponse(_assessment()..remove('title')),
        throwsStateError,
      );
      expect(
        () => StudioAssessment.fromResponse(_assessment()..['status'] = 'live'),
        throwsStateError,
      );
      expect(
        () =>
            StudioCourseAssessmentRow.fromResponse(_row()..remove('bank_size')),
        throwsStateError,
      );
      expect(
        () => StudioAssessmentVersion.fromResponse(
          _version()..remove('lesson_ids'),
        ),
        throwsStateError,
      );
    });

    test('a placement row that carries a key is refused', () {
      expect(
        () => StudioAssessment.fromResponse(
          _assessment()..['correct'] = <int>[0],
        ),
        throwsStateError,
      );
    });
  });

  group('StudioDraftBankPayload', () {
    test('question revisions are optional for reading but must be valid', () {
      expect(
        StudioDraftQuestion.fromResponse(_question()).editorRevision,
        isNull,
      );
      final revision = 'a' * 64;
      expect(
        StudioDraftQuestion.fromResponse(
          _question()..['editor_revision'] = revision,
        ).editorRevision,
        revision,
      );
      expect(
        () => StudioDraftQuestion.fromResponse(
          _question()..['editor_revision'] = 'not-a-revision',
        ),
        throwsStateError,
      );
    });

    test('the review view carries the key, the source and the approval', () {
      final bank = StudioDraftBankPayload.fromResponse(<String, Object?>{
        'assessment_id': 'a-1',
        'version': <String, Object?>{'id': 'v-2', 'version': 2},
        'questions': <Object?>[_question(), _question(approved: true)],
        'publication_refusals': <String>[],
        'publication_refusal_details': <Object?>[],
        'presentation': {'review_header': 'Serverns granskningsrubrik'},
        'text_bundles': _studioBundle(),
      });
      expect(bank.version.version, 2);
      expect(bank.publicationRefusals, isEmpty);
      final draft = bank.questions.first;
      expect(draft.kind, AssessmentQuestionKind.single);
      expect(draft.correct, <int>[0]);
      expect(draft.sourceBlockRef['lesson_id'], 'l-1');
      expect(draft.isApproved, isFalse);
      expect(bank.questions.last.isApproved, isTrue);
    });

    test('a question without its key or its source throws StateError', () {
      expect(
        () => StudioDraftQuestion.fromResponse(_question()..remove('correct')),
        throwsStateError,
      );
      expect(
        () => StudioDraftQuestion.fromResponse(
          _question()..remove('source_block_ref'),
        ),
        throwsStateError,
      );
      expect(
        () => StudioDraftQuestion.fromResponse(_question()..['kind'] = 'essay'),
        throwsStateError,
      );
    });

    test('request bodies carry exactly the backend schema', () {
      expect(
        const StudioAssessmentPutRequest(
          scope: AssessmentScope.lesson,
          courseFamilyId: 'f-1',
          courseId: 'c-1',
          lessonId: 'l-1',
          title: 'Delprov 1',
          servedQuestionCount: 5,
        ).toJson(),
        <String, Object?>{
          'scope': 'lesson',
          'course_family_id': 'f-1',
          'course_id': 'c-1',
          'lesson_id': 'l-1',
          'title': 'Delprov 1',
          'served_question_count': 5,
        },
      );
      expect(
        const StudioAssessmentPutRequest(
          scope: AssessmentScope.family,
          title: 'Diplomprov',
          servedQuestionCount: 20,
          status: StudioAssessmentStatus.retired,
        ).toJson()['status'],
        'retired',
      );
      final input = const StudioDraftQuestionInput(
        position: 1,
        kind: AssessmentQuestionKind.single,
        prompt: 'Vad betyder Solen?',
        options: <String>['Glädje', 'Sorg', 'Vila', 'Resa'],
        explanation: 'Solen står för glädje.',
        sourceBlockRef: <String, Object?>{'lesson_id': 'l-1', 'block': 2},
        correct: <int>[0],
      ).toJson();
      expect(input.containsKey('id'), isFalse);
      expect(input['correct'], <int>[0]);
      expect(input['kind'], 'single');
      final edit = const StudioQuestionEditRequest(
        kind: AssessmentQuestionKind.multi,
        prompt: 'Vilka?',
        options: <String>['A', 'B', 'C', 'D'],
        explanation: 'Både A och B.',
        sourceBlockRef: <String, Object?>{'lesson_id': 'l-1', 'block': 3},
        correct: <int>[0, 1],
      ).toJson();
      expect(edit.containsKey('position'), isFalse);
      expect(edit.containsKey('expected_revision'), isFalse);
      expect(edit['correct'], <int>[0, 1]);
      expect(
        const StudioCredentialDefinitionPutRequest(
          title: 'Diplomerad i tarot',
          examinerSignatureName: 'Demo Lärare',
          qualityAssuranceConfirmed: true,
        ).toJson(),
        <String, Object?>{
          'title': 'Diplomerad i tarot',
          'quality_assurance_confirmed': true,
        },
      );
    });
  });

  group('StudioGenerationRun', () {
    test('parses the receipt and the described run', () {
      final receipt = StudioGenerationRunReceipt.fromResponse(<String, Object?>{
        'run_id': 'r-1',
        'status': 'requested',
        'presentation': {'status': 'Frågeförslagen skapas.'},
      });
      expect(receipt.status, StudioGenerationRunStatus.requested);
      expect(receipt.status.isTerminal, isFalse);
      final run = StudioGenerationRun.fromResponse(_run());
      expect(run.status, StudioGenerationRunStatus.completed);
      expect(run.status.isTerminal, isTrue);
      expect(run.model, 'gpt-6-astra');
      expect(run.registerRow, 6);
      expect(run.outputQuestionCount, 12);
      expect(run.noTextLessons.single.lessonId, 'l-4');
      expect(run.noTextLessons.single.textLength, 12);
      expect(run.textLessonCount, 3);
    });

    test('a missing field or an unknown status throws StateError', () {
      expect(
        () =>
            StudioGenerationRun.fromResponse(_run()..remove('no_text_lessons')),
        throwsStateError,
      );
      expect(
        () => StudioGenerationRun.fromResponse(_run()..['status'] = 'done'),
        throwsStateError,
      );
    });
  });

  group('StudioCredentialDefinition and results', () {
    test('parses the definition with its title status and confirmation', () {
      final payload = StudioCredentialDefinitionPayload.fromResponse(
        <String, Object?>{
          'definition': _definition(),
          'presentation': {
            'status':
                'Titelförslaget är sparat och väntar på Avelis godkännande.',
          },
          'text_bundles': _studioBundle(),
        },
      );
      final definition = payload.definition;
      expect(definition.titleStatus, StudioCredentialTitleStatus.proposed);
      expect(definition.isTitleApproved, isFalse);
      expect(definition.isQualityAssuranceConfirmed, isTrue);
      expect(definition.examinerSignatureName, 'Demo Lärare');
      expect(definition.active, isFalse);
      expect(
        () => StudioCredentialDefinition.fromResponse(
          _definition()..remove('examiner_signature_name'),
        ),
        throwsStateError,
      );
      expect(
        () => StudioCredentialDefinition.fromResponse(
          _definition()..['title_status'] = 'signed',
        ),
        throwsStateError,
      );
    });

    test('results carry counts and names, never answers', () {
      final results = StudioCredentialResults.fromResponse(<String, Object?>{
        'course_family_id': 'f-1',
        'passed_subtests': 7,
        'issued_credentials': 2,
        'holder_names': <String>['Anna', 'Bo'],
        'text_bundles': _studioBundle(),
      });
      expect(results.passedSubtests, 7);
      expect(results.issuedCredentials, 2);
      expect(results.holderNames, <String>['Anna', 'Bo']);
      expect(
        () => StudioCredentialResults.fromResponse(<String, Object?>{
          'course_family_id': 'f-1',
          'passed_subtests': 7,
          'issued_credentials': 2,
          'holder_names': <String>[],
          'answers': <Object?>[],
        }),
        throwsStateError,
      );
      expect(
        () => StudioCredentialResults.fromResponse(<String, Object?>{
          'course_family_id': 'f-1',
          'passed_subtests': 7,
        }),
        throwsStateError,
      );
    });
  });

  group('ACA02 course read', () {
    test(
      'the full new course read parses family, share, draw options, generation and row facts',
      () {
        final payload = StudioCourseAssessmentsPayload.fromResponse(
          _newRead(last: true, run: _runFacts()),
        );
        final family = payload.family!;
        expect(family.isIntroCourse, isFalse);
        expect(family.isStep, isTrue);
        expect(family.isLastCourse, isTrue);
        expect(family.diplomaEligible, isTrue);
        expect(family.premiumStep?.index, 2);
        expect(family.premiumStep?.total, 2);
        expect(family.lastCourse?.id, 'c-2');
        expect(family.lastCourse?.title, 'Steg 2');
        expect(family.diplomaAssessment?.id, 'a-9');
        expect(
          family.createConfirm,
          startsWith('Delprovet läggs efter kursen'),
        );
        expect(family.presentation.optional('home_hint'), isNull);
        expect(payload.familyShare?.quota, 30);
        expect(payload.familyShare?.drafted, 30);
        expect(payload.familyShare?.approved, 12);
        expect(payload.familyShare?.need, isNull);
        expect(
          payload.familyShare?.presentation.text('share'),
          'Stegets andel av diplomprovet: 12 av 30 frågor godkända',
        );
        expect(payload.diplomaDrawOptions, hasLength(6));
        expect(payload.diplomaDrawOptions?.first.draw, 20);
        expect(payload.diplomaDrawOptions?.first.isDefault, isTrue);
        expect(payload.diplomaDrawOptions?.last.draw, 25);
        expect(payload.diplomaDrawOptions?.last.bank, 75);
        expect(payload.diplomaDrawOptions?.last.isDefault, isFalse);
        expect(
          payload.diplomaDrawOptions?.last.presentation.text('label'),
          '25 frågor',
        );
        expect(
          payload.diplomaDrawOptions?.first.presentation.text('create_confirm'),
          startsWith('Diplomprovet skapas för hela utbildningen: 20 frågor'),
        );
        final generation = payload.generation!;
        expect(generation.canGenerate, isFalse);
        expect(generation.needed.lessons, 0);
        expect(generation.needed.subtest, 16);
        expect(generation.needed.familyShare, 0);
        expect(generation.needed.total, 16);
        expect(generation.targets, hasLength(2));
        expect(generation.targets.first.scope, AssessmentScope.course);
        expect(generation.targets.first.need, 16);
        expect(generation.targets.first.textLessons, 2);
        expect(generation.targets.first.share, isNull);
        expect(generation.targets.last.scope, AssessmentScope.family);
        expect(generation.targets.last.share, 30);
        expect(generation.familyShare?.need, 0);
        expect(generation.familyShare?.quota, 30);
        expect(generation.activeRun?.id, 'r-1');
        expect(generation.latestRun?.status, StudioGenerationRunStatus.running);
        expect(
          generation.blocked,
          'En generering pågår redan i Steg 2. Vänta tills den är klar.',
        );
        expect(
          generation.presentation.text('cta'),
          'Skapa frågeförslag från kursmaterialet',
        );
        final row = payload.assessments.single;
        expect(row.assessment.scope, AssessmentScope.course);
        expect(row.canDelete, isTrue);
        expect(row.isDrawLocked, isFalse);
        expect(row.drawLocked?.reason, isNull);
        expect(row.canNewVersion, isFalse);
        expect(row.operatorApproval, isNull);
        expect(
          row.deleteConfirm,
          'Provet och dess 3 frågeförslag tas bort. Det går inte att ångra.',
        );
        final familyRow = payload.familyAssessment!;
        expect(familyRow.canDelete, isFalse);
        expect(familyRow.isDrawLocked, isTrue);
        expect(familyRow.drawLocked?.reason, StudioDrawLockReason.published);
        expect(
          familyRow.operatorApproval?.state,
          StudioOperatorApprovalState.invalidated,
        );
        expect(
          familyRow.operatorApproval?.reason,
          StudioOperatorApprovalReason.lessonsChanged,
        );
        expect(
          familyRow.presentation.text('operator_approval'),
          startsWith('Avelis godkännande gäller inte längre'),
        );
        expect(payload.credentialDefinition?.signatureLocked, isTrue);
      },
    );

    test(
      'an old response without any new field parses and yields today defaults',
      () {
        final payload = StudioCourseAssessmentsPayload.fromResponse(_oldRead());
        expect(payload.family, isNull);
        expect(payload.familyShare, isNull);
        expect(payload.diplomaDrawOptions, isNull);
        expect(payload.generation, isNull);
        expect(
          payload.familyAssessment?.assessment.scope,
          AssessmentScope.family,
        );
        for (final row in [
          payload.assessments.single,
          payload.familyAssessment!,
        ]) {
          expect(row.canDelete, isFalse);
          expect(row.canOfferDelete, isFalse);
          expect(row.deleteConfirm, isNull);
          expect(row.drawLocked, isNull);
          expect(row.isDrawLocked, isFalse);
          expect(row.canNewVersion, isFalse);
          expect(row.canOfferNewVersion, isFalse);
          expect(row.newVersionConfirm, isNull);
          expect(row.operatorApproval, isNull);
        }
        expect(payload.credentialDefinition?.signatureLocked, isFalse);
        final run = StudioGenerationRun.fromResponse(_run());
        expect(run.courseTitle, isNull);
        expect(run.unapprovedDraftCount, isNull);
        expect(run.progress, isNull);
        expect(run.written, isEmpty);
        expect(run.releaseReason, isNull);
        expect(run.wasReleasedStale, isFalse);
        final receipt = StudioGenerationRunReceipt.fromResponse(
          <String, Object?>{
            'run_id': 'r-1',
            'status': 'requested',
            'presentation': {'status': 'Frågeförslagen skapas.'},
          },
        );
        expect(receipt.reused, isFalse);
      },
    );

    test(
      'explicit nulls for share, draw options, runs and approval parse as absent',
      () {
        final payload = StudioCourseAssessmentsPayload.fromResponse(
          <String, Object?>{
            ..._newRead(),
            'family_share': null,
            'diploma_draw_options': null,
            'generation': _generation(),
            'family_assessment': <String, Object?>{
              ..._familyRow(),
              'operator_approval': null,
            },
          },
        );
        expect(payload.family?.isLastCourse, isFalse);
        expect(payload.familyShare, isNull);
        expect(payload.diplomaDrawOptions, isNull);
        expect(payload.generation?.canGenerate, isTrue);
        expect(payload.generation?.activeRun, isNull);
        expect(payload.generation?.latestRun, isNull);
        expect(payload.generation?.blocked, isNull);
        expect(payload.familyAssessment?.operatorApproval, isNull);
      },
    );

    test('the intro course carries an empty family presentation', () {
      final family = StudioFamilyFacts.fromResponse(<String, Object?>{
        ..._family(),
        'is_intro_course': true,
        'is_step': false,
        'premium_step': null,
        'presentation': <String, Object?>{},
      });
      expect(family.isIntroCourse, isTrue);
      expect(family.isStep, isFalse);
      expect(family.premiumStep, isNull);
      expect(family.createConfirm, isNull);
      expect(family.presentation.optional('home_hint'), isNull);
      expect(family.presentation.optional('diploma_first'), isNull);
      expect(family.lastCourse?.title, 'Steg 2');
    });

    test(
      'a delete or new-version offer needs both the flag and the server sentence',
      () {
        final offered = StudioCourseAssessmentRow.fromResponse(_courseRow());
        expect(offered.canOfferDelete, isTrue);
        final flagOnly = StudioCourseAssessmentRow.fromResponse(
          <String, Object?>{
            ..._courseRow(),
            'presentation': {
              'title': 'Delprov efter kursen',
              'draw': '5 frågor',
              'publish_title': 'Publicera version 2',
              'publish_body': 'Serverns publiceringsfakta.',
            },
          },
        );
        expect(flagOnly.canDelete, isTrue);
        expect(flagOnly.canOfferDelete, isFalse);
        final sentenceOnly = StudioCourseAssessmentRow.fromResponse(
          <String, Object?>{..._courseRow(), 'can_delete': false},
        );
        expect(sentenceOnly.canOfferDelete, isFalse);
        final published = StudioCourseAssessmentRow.fromResponse(
          _publishedRow(),
        );
        expect(published.canNewVersion, isTrue);
        expect(published.canOfferNewVersion, isTrue);
        expect(
          published.newVersionConfirm,
          startsWith('Den publicerade banken kopieras till version 2.'),
        );
        expect(published.canOfferDelete, isFalse);
        final withoutSentence = StudioCourseAssessmentRow.fromResponse(
          <String, Object?>{
            ..._publishedRow(),
            'presentation': {'title': 'Diplomprov', 'draw': '20 frågor'},
          },
        );
        expect(withoutSentence.canNewVersion, isTrue);
        expect(withoutSentence.canOfferNewVersion, isFalse);
      },
    );

    test('draw lock reasons select the fact-free locked-text ids', () {
      expect(
        StudioDrawLockReason.published.textId,
        StudioAssessmentTextIds.placementRefusedDrawLockedPublished,
      );
      expect(
        StudioDrawLockReason.operatorApproved.textId,
        StudioAssessmentTextIds.placementRefusedDrawLockedOperatorApproved,
      );
      final approved = StudioDrawLock.fromResponse(<String, Object?>{
        'locked': true,
        'reason': 'operator_approved',
      });
      expect(approved.locked, isTrue);
      expect(
        approved.reason?.textId,
        'assessment.studio.placement.refused.draw_locked.operator_approved',
      );
      expect(
        StudioDrawLock.fromResponse(<String, Object?>{
          'locked': false,
          'reason': null,
        }).reason,
        isNull,
      );
    });

    test('operator approval reads approved and missing without a reason', () {
      final approved = StudioOperatorApproval.fromResponse(<String, Object?>{
        'state': 'approved',
        'reason': null,
      });
      expect(approved.state, StudioOperatorApprovalState.approved);
      expect(approved.reason, isNull);
      final missing = StudioOperatorApproval.fromResponse(<String, Object?>{
        'state': 'missing',
        'reason': null,
      });
      expect(missing.state, StudioOperatorApprovalState.missing);
      for (final reason in <String, StudioOperatorApprovalReason>{
        'questions_changed': StudioOperatorApprovalReason.questionsChanged,
        'lessons_changed': StudioOperatorApprovalReason.lessonsChanged,
        'settings_changed': StudioOperatorApprovalReason.settingsChanged,
      }.entries) {
        expect(
          StudioOperatorApproval.fromResponse(<String, Object?>{
            'state': 'invalidated',
            'reason': reason.key,
          }).reason,
          reason.value,
          reason: reason.key,
        );
      }
    });

    test(
      'an unknown lock reason, approval state, approval reason or flag type throws',
      () {
        expect(
          () => StudioDrawLock.fromResponse(<String, Object?>{
            'locked': true,
            'reason': 'frozen',
          }),
          throwsStateError,
        );
        expect(
          () => StudioOperatorApproval.fromResponse(<String, Object?>{
            'state': 'pending',
            'reason': null,
          }),
          throwsStateError,
        );
        expect(
          () => StudioOperatorApproval.fromResponse(<String, Object?>{
            'state': 'invalidated',
            'reason': 'weather',
          }),
          throwsStateError,
        );
        expect(
          () => StudioCourseAssessmentRow.fromResponse(<String, Object?>{
            ..._courseRow(),
            'can_delete': 'yes',
          }),
          throwsStateError,
        );
        expect(
          () => StudioCourseAssessmentsPayload.fromResponse(<String, Object?>{
            ..._newRead(),
            'family': <String, Object?>{..._family()}..remove('is_step'),
          }),
          throwsStateError,
        );
        expect(
          () => StudioCourseAssessmentsPayload.fromResponse(<String, Object?>{
            ..._newRead(),
            'generation': <String, Object?>{..._generation()}
              ..remove('can_generate'),
          }),
          throwsStateError,
        );
      },
    );
  });

  group('runs and the step button', () {
    test(
      'a run read carries the course, the derived count, progress, written counts and the release reason',
      () {
        final running = StudioGenerationRun.fromResponse(_runFacts());
        expect(running.status, StudioGenerationRunStatus.running);
        expect(running.courseTitle, 'Steg 2');
        expect(running.unapprovedDraftCount, 9);
        expect(running.progress?.lessonsDone, 1);
        expect(running.progress?.lessonsTotal, 2);
        expect(running.progress?.lessonsSkipped, 0);
        expect(running.progress?.draftsSoFar, 9);
        expect(running.written.single.assessmentId, 'a-1');
        expect(running.written.single.count, 9);
        expect(running.releaseReason, isNull);
        expect(running.wasReleasedStale, isFalse);
        expect(running.hasNoTextLessons, isFalse);
        expect(
          running.presentation.text('progress'),
          'Lektioner klara: 1 av 2 · Förslag hittills: 9',
        );
        expect(running.outputQuestionCount, 12);
        expect(running.presentation.text('status'), 'Frågeförslagen skapas.');
        final released = StudioGenerationRun.fromResponse(
          _runFacts(released: true),
        );
        expect(released.status, StudioGenerationRunStatus.failed);
        expect(released.status.isTerminal, isTrue);
        expect(released.releaseReason, 'released_stale');
        expect(released.wasReleasedStale, isTrue);
        expect(released.progress?.lessonsSkipped, 1);
        expect(
          released.presentation.text('status'),
          startsWith('Genereringen avbröts efter 9 förslag'),
        );
        expect(released.presentation.optional('progress'), isNull);
        expect(released.presentation.optional('skipped'), isNotNull);
      },
    );

    test('a run read with a malformed new key fails closed', () {
      expect(
        () => StudioGenerationRun.fromResponse(<String, Object?>{
          ..._runFacts(),
          'progress': {'lessons_done': 1},
        }),
        throwsStateError,
      );
      expect(
        () => StudioGenerationRun.fromResponse(<String, Object?>{
          ..._runFacts(),
          'unapproved_draft_count': 'nine',
        }),
        throwsStateError,
      );
    });

    test(
      'the step receipt parses the placement, the run and the reuse flag',
      () {
        final receipt = StudioAssessmentStepReceipt.fromResponse(
          _stepReceipt(),
        );
        expect(receipt.assessment.scope, AssessmentScope.course);
        expect(receipt.assessment.title, 'Delprov 1');
        expect(receipt.created, isTrue);
        expect(receipt.runId, 'r-1');
        expect(receipt.status, StudioGenerationRunStatus.requested);
        expect(receipt.status.isTerminal, isFalse);
        expect(receipt.reused, isFalse);
        expect(receipt.run.id, 'r-1');
        expect(receipt.run.courseTitle, 'Steg 2');
        expect(receipt.presentation.text('status'), 'Frågeförslagen skapas.');
        expect(receipt.presentation.optional('reused'), isNull);
        final reused = StudioAssessmentStepReceipt.fromResponse(
          _stepReceipt(reused: true),
        );
        expect(reused.reused, isTrue);
        expect(
          reused.presentation.text('reused'),
          'En generering pågår redan i Steg 2. Vänta tills den är klar.',
        );
        expect(
          () => StudioAssessmentStepReceipt.fromResponse(
            _stepReceipt()..remove('run'),
          ),
          throwsStateError,
        );
      },
    );

    test('the run receipt reads reused from the new server', () {
      final receipt = StudioGenerationRunReceipt.fromResponse(<String, Object?>{
        ..._runFacts(),
        'run_id': 'r-1',
        'reused': true,
        'presentation': {
          'status': 'Frågeförslagen skapas.',
          'reused':
              'En generering pågår redan i Steg 2. Vänta tills den är klar.',
        },
      });
      expect(receipt.reused, isTrue);
      expect(receipt.runId, 'r-1');
    });

    test('the step request body carries exactly the backend schema', () {
      expect(const StudioAssessmentStepRequest().toJson(), isEmpty);
      expect(
        const StudioAssessmentStepRequest(assessmentId: 'a-1').toJson(),
        <String, Object?>{'assessment_id': 'a-1'},
      );
    });
  });

  group('refusal codes', () {
    test(
      'each amendment refusal code maps to its code, facts and the server sentence',
      () {
        final cases = <String, (Map<String, Object?>, String)>{
          StudioAssessmentRefusalCodes.courseNotDiplomaStep: (
            <String, Object?>{},
            'Delprov kan bara skapas i en publik premiumkurs.',
          ),
          StudioAssessmentRefusalCodes.familyAssessmentMissing: (
            <String, Object?>{
              'last_course': {'id': 'c-2', 'title': 'Steg 2'},
            },
            'Skapa diplomprovet i utbildningens sista kurs först.',
          ),
          StudioAssessmentRefusalCodes.placementInvalid: (
            <String, Object?>{},
            'Lektionen hör inte till kursen.',
          ),
          StudioAssessmentRefusalCodes.nothingToFill: (
            <String, Object?>{},
            'Frågebankerna är fyllda. Det finns inget att skapa. Stryk en fråga om du vill ha ett nytt förslag.',
          ),
          StudioAssessmentRefusalCodes.generationInProgress: (
            <String, Object?>{'run_id': 'r-1', 'kurs': 'Steg 2'},
            'En generering pågår redan i Steg 2. Vänta tills den är klar.',
          ),
          StudioAssessmentRefusalCodes.assessmentPublished: (
            <String, Object?>{},
            'Ett prov med en publicerad version kan inte tas bort.',
          ),
          StudioAssessmentRefusalCodes.assessmentHasAttempts: (
            <String, Object?>{},
            'Provet har försök och kan inte tas bort.',
          ),
          StudioAssessmentRefusalCodes.noPublishedVersion: (
            <String, Object?>{},
            'Det finns ingen publicerad version att utgå från.',
          ),
          StudioAssessmentRefusalCodes.draftExists: (
            <String, Object?>{},
            'Det finns redan ett utkast. Publicera eller ta bort det innan en ny version skapas.',
          ),
          StudioAssessmentRefusalCodes.familyNotDiplomaEligible: (
            <String, Object?>{'step_count': 1},
            'Utbildningen behöver minst två publika premiumkurser för att få ett diplomprov.',
          ),
          StudioAssessmentRefusalCodes.drawLocked: (
            <String, Object?>{'reason': 'operator_approved'},
            'Antalet frågor är låst sedan Aveli godkände versionen.',
          ),
          StudioAssessmentRefusalCodes.subtestMissing: (
            <String, Object?>{
              'courses': [
                {'id': 'c-1', 'title': 'Steg 1'},
              ],
            },
            'Diplomprovet kan inte publiceras förrän varje steg har ett publicerat delprov. Steg utan: Steg 1.',
          ),
          StudioAssessmentRefusalCodes.signatureLocked: (
            <String, Object?>{},
            'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
          ),
        };
        for (final entry in cases.entries) {
          final (facts, message) = entry.value;
          final refusal = StudioAssessmentRefusal.fromError(
            _refusal(entry.key, facts, message),
          );
          expect(refusal, isNotNull, reason: entry.key);
          expect(refusal?.code, entry.key);
          expect(refusal?.message, message, reason: entry.key);
          expect(refusal?.facts, facts, reason: entry.key);
        }
      },
    );

    test('a 404 envelope without facts of its own still maps its code', () {
      for (final code in <String>[
        StudioAssessmentRefusalCodes.assessmentNotFound,
        StudioAssessmentRefusalCodes.courseNotFound,
        StudioAssessmentRefusalCodes.generationRunNotFound,
      ]) {
        final refusal = StudioAssessmentRefusal.fromError(
          _refusal(
            code,
            <String, Object?>{},
            'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.',
            status: 404,
          ),
        );
        expect(refusal?.code, code, reason: code);
        expect(refusal?.facts, isEmpty, reason: code);
      }
    });

    test('a draw_locked refusal names the reason for the locked-text id', () {
      final published = StudioAssessmentRefusal.fromError(
        _refusal(
          StudioAssessmentRefusalCodes.drawLocked,
          <String, Object?>{'reason': 'published'},
          'Antalet frågor kan inte ändras efter att provet har publicerats.',
        ),
      );
      expect(published?.drawLockReason, StudioDrawLockReason.published);
      expect(
        published?.drawLockReason?.textId,
        StudioAssessmentTextIds.placementRefusedDrawLockedPublished,
      );
      final other = StudioAssessmentRefusal.fromError(
        _refusal(StudioAssessmentRefusalCodes.nothingToFill, <String, Object?>{
          'reason': 'published',
        }, 'Frågebankerna är fyllda.'),
      );
      expect(other?.drawLockReason, isNull);
      final unknown = StudioAssessmentRefusal.fromError(
        _refusal(StudioAssessmentRefusalCodes.drawLocked, <String, Object?>{
          'reason': 'frozen',
        }, 'Antalet frågor är låst.'),
      );
      expect(unknown?.drawLockReason, isNull);
      expect(unknown?.message, 'Antalet frågor är låst.');
    });
  });
}
