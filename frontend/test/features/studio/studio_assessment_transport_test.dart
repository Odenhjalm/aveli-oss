import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show AssessmentScope;
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';


class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected API method');
}

void _answer(
  RequestOptions request,
  RequestInterceptorHandler handler,
  Object? body, {
  int status = 200,
}) {
  final response = Response<Object?>(
    requestOptions: request,
    data: body,
    statusCode: status,
  );
  if (status < 400) {
    handler.resolve(response);
  } else {
    handler.reject(
      DioException(
        requestOptions: request,
        response: response,
        type: DioExceptionType.badResponse,
      ),
    );
  }
}

({StudioAssessmentsRepository repository, List<RequestOptions> requests})
_harness((Object?, int) Function(RequestOptions request) answer) {
  final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
  addTearDown(() => dio.close(force: true));
  final requests = <RequestOptions>[];
  dio.interceptors.add(
    InterceptorsWrapper(
      onRequest: (request, handler) {
        requests.add(request);
        final (body, status) = answer(request);
        _answer(request, handler, body, status: status);
      },
    ),
  );
  return (
    repository: StudioAssessmentsRepository(client: _Client(dio)),
    requests: requests,
  );
}

Map<String, Object?> _refused(
  String code,
  String message, {
  Map<String, Object?> facts = const <String, Object?>{},
}) => <String, Object?>{
  'detail': {...facts, 'code': code, 'facts': facts, 'message': message},
};

Map<String, Object?> _assessment() => <String, Object?>{
  'id': 'a-1',
  'course_family_id': 'f-1',
  'scope': 'course',
  'course_id': 'c-1',
  'lesson_id': null,
  'title': 'Delprov efter kursen',
  'served_question_count': 5,
  'status': 'draft',
  'author_user_id': 't-1',
  'created_at': '2026-09-25T10:00:00+00:00',
  'updated_at': '2026-09-25T10:00:00+00:00',
};

Map<String, Object?> _run() => <String, Object?>{
  'id': 'r-1',
  'run_id': 'r-1',
  'course_id': 'c-1',
  'requested_by': 't-1',
  'model': 'gpt-6-astra',
  'register_row': 6,
  'status': 'requested',
  'input_lesson_count': 0,
  'output_question_count': 0,
  'requested_at': '2026-09-25T10:00:00+00:00',
  'started_at': null,
  'completed_at': null,
  'no_text_lessons': <Object?>[],
  'text_lesson_count': 2,
  'course_title': 'Steg 1',
  'unapproved_draft_count': 0,
  'progress': {
    'lessons_done': 0,
    'lessons_total': 2,
    'lessons_skipped': 0,
    'drafts_so_far': 0,
  },
  'written': <Object?>[],
  'release_reason': null,
  'presentation': {
    'status': 'Frågeförslagen skapas.',
    'progress': 'Lektioner klara: 0 av 2 · Förslag hittills: 0',
  },
};

Map<String, Object?> _stepReceipt() => <String, Object?>{
  'assessment': _assessment(),
  'created': true,
  'run_id': 'r-1',
  'status': 'requested',
  'reused': false,
  'run': _run(),
  'presentation': {'status': 'Frågeförslagen skapas.'},
};

Map<String, Object?> _question() => <String, Object?>{
  'id': 'q-1',
  'version_id': 'v-2',
  'position': 1,
  'kind': 'single',
  'prompt': 'Vad betyder Solen?',
  'options': <String>['Glädje', 'Sorg', 'Vila', 'Resa'],
  'explanation': 'Solen står för glädje.',
  'source_block_ref': <String, Object?>{'lesson_id': 'l-1', 'block': 2},
  'authored_by_authority': 'teacher',
  'source': <String, Object?>{
    'authored_by': 't-1',
    'copied_from_version': 1,
    'copied_from_question_id': 'q-0',
  },
  'approved_by': null,
  'approved_at': null,
  'created_at': '2026-09-25T10:30:00+00:00',
  'correct': <int>[0],
};

Map<String, Object?> _draft({bool withStatus = true}) => <String, Object?>{
  'assessment_id': 'a-1',
  'version': <String, Object?>{'id': 'v-2', 'version': 2},
  'questions': <Object?>[_question()],
  'lesson_options': <Object?>[],
  'publication_refusals': <String>['unapproved'],
  'publication_refusal_details': <Object?>[
    {
      'code': 'unapproved',
      'facts': {'count': 1},
      'message': 'Frågor som saknar ditt godkännande: 1.',
    },
  ],
  'presentation': {
    'review_header': 'Frågeförslag · 1 st · väntar på din granskning',
    if (withStatus) 'status': 'Version 2 är skapad som utkast.',
  },
  'text_bundles': <Object?>[],
};

void main() {
  group('POST assessment-step', () {
    test(
      'the step route posts an empty body and reads the 202 receipt',
      () async {
        final harness = _harness((request) => (_stepReceipt(), 202));
        final receipt = await harness.repository.requestAssessmentStep('c-1');
        final request = harness.requests.single;
        expect(request.method, 'POST');
        expect(request.path, '/studio/courses/c-1/assessment-step');
        expect(request.path, ApiPaths.studioCourseAssessmentStep('c-1'));
        expect(request.data, isEmpty);
        expect(request.queryParameters, isEmpty);
        expect(receipt.assessment.id, 'a-1');
        expect(receipt.assessment.scope, AssessmentScope.course);
        expect(receipt.created, isTrue);
        expect(receipt.runId, 'r-1');
        expect(receipt.status, StudioGenerationRunStatus.requested);
        expect(receipt.reused, isFalse);
        expect(receipt.run.courseTitle, 'Steg 1');
        expect(receipt.run.progress?.lessonsTotal, 2);
        expect(receipt.presentation.text('status'), 'Frågeförslagen skapas.');
      },
    );

    test(
      'the step route carries the client id for an idempotent repeat',
      () async {
        final harness = _harness((request) => (_stepReceipt(), 202));
        await harness.repository.requestAssessmentStep(
          'c-1',
          assessmentId: 'a-1',
        );
        expect(harness.requests.single.data, <String, Object?>{
          'assessment_id': 'a-1',
        });
      },
    );

    test(
      'a 409 nothing_to_fill surfaces the code and the server sentence',
      () async {
        final harness = _harness(
          (request) => (
            _refused(
              'nothing_to_fill',
              'Frågebankerna är fyllda. Det finns inget att skapa. Stryk en fråga om du vill ha ett nytt förslag.',
            ),
            409,
          ),
        );
        await expectLater(
          harness.repository.requestAssessmentStep('c-1'),
          throwsA(
            isA<StudioAssessmentRefusal>()
                .having(
                  (error) => error.code,
                  'code',
                  StudioAssessmentRefusalCodes.nothingToFill,
                )
                .having(
                  (error) => error.message,
                  'message',
                  startsWith('Frågebankerna är fyllda.'),
                )
                .having((error) => error.facts, 'facts', isEmpty),
          ),
        );
      },
    );

    test(
      'a 409 family_assessment_missing carries the last course as a fact',
      () async {
        final harness = _harness(
          (request) => (
            _refused(
              'family_assessment_missing',
              'Skapa diplomprovet i utbildningens sista kurs först.',
              facts: <String, Object?>{
                'last_course': {'id': 'c-2', 'title': 'Steg 2'},
              },
            ),
            409,
          ),
        );
        await expectLater(
          harness.repository.requestAssessmentStep('c-1'),
          throwsA(
            isA<StudioAssessmentRefusal>()
                .having(
                  (error) => error.code,
                  'code',
                  StudioAssessmentRefusalCodes.familyAssessmentMissing,
                )
                .having((error) => error.facts['last_course'], 'last_course', {
                  'id': 'c-2',
                  'title': 'Steg 2',
                }),
          ),
        );
      },
    );
  });

  group('DELETE assessment', () {
    test(
      'delete sends DELETE to the placement and accepts a 204 without a body',
      () async {
        final harness = _harness((request) => (null, 204));
        await harness.repository.deleteAssessment('a-1');
        final request = harness.requests.single;
        expect(request.method, 'DELETE');
        expect(request.path, '/studio/assessments/a-1');
        expect(request.path, ApiPaths.studioAssessment('a-1'));
        expect(request.data, isNull);
      },
    );

    test('a 204 with an empty string body is also accepted', () async {
      final harness = _harness((request) => ('', 204));
      await expectLater(harness.repository.deleteAssessment('a-1'), completes);
    });

    test(
      'a refused delete surfaces assessment_published with the sentence',
      () async {
        final harness = _harness(
          (request) => (
            _refused(
              'assessment_published',
              'Ett prov med en publicerad version kan inte tas bort.',
            ),
            409,
          ),
        );
        await expectLater(
          harness.repository.deleteAssessment('a-1'),
          throwsA(
            isA<StudioAssessmentRefusal>()
                .having(
                  (error) => error.code,
                  'code',
                  StudioAssessmentRefusalCodes.assessmentPublished,
                )
                .having(
                  (error) => error.message,
                  'message',
                  'Ett prov med en publicerad version kan inte tas bort.',
                ),
          ),
        );
      },
    );

    test('A generation_in_progress refusal includes the run ID and course', () async {
      final harness = _harness(
        (request) => (
          _refused(
            'generation_in_progress',
            'En generering pågår redan i Steg 2. Vänta tills den är klar.',
            facts: <String, Object?>{'run_id': 'r-9', 'kurs': 'Steg 2'},
          ),
          409,
        ),
      );
      await expectLater(
        harness.repository.deleteAssessment('a-1'),
        throwsA(
          isA<StudioAssessmentRefusal>()
              .having(
                (error) => error.code,
                'code',
                StudioAssessmentRefusalCodes.generationInProgress,
              )
              .having((error) => error.facts['run_id'], 'run_id', 'r-9')
              .having((error) => error.facts['kurs'], 'kurs', 'Steg 2'),
        ),
      );
    });
  });

  group('POST versions', () {
    test(
      'new version posts to /versions and reads the 201 draft with its receipt',
      () async {
        final harness = _harness((request) => (_draft(), 201));
        final draft = await harness.repository.createAssessmentVersion('a-1');
        final request = harness.requests.single;
        expect(request.method, 'POST');
        expect(request.path, '/studio/assessments/a-1/versions');
        expect(request.path, ApiPaths.studioAssessmentVersions('a-1'));
        expect(request.data, isNull);
        expect(draft.assessmentId, 'a-1');
        expect(draft.version.version, 2);
        expect(draft.questions.single.isApproved, isFalse);
        expect(draft.questions.single.source['copied_from_version'], 1);
        expect(draft.publicationRefusals, <String>['unapproved']);
        expect(
          draft.presentation.text('status'),
          'Version 2 är skapad som utkast.',
        );
        expect(
          draft.presentation.text('review_header'),
          'Frågeförslag · 1 st · väntar på din granskning',
        );
      },
    );

    test('a 201 without the version receipt fails closed', () async {
      final harness = _harness((request) => (_draft(withStatus: false), 201));
      await expectLater(
        harness.repository.createAssessmentVersion('a-1'),
        throwsA(
          isA<AppFailure>().having(
            (failure) => failure.original,
            'original',
            isA<StateError>(),
          ),
        ),
      );
    });

    test('a refused version surfaces draft_exists with the sentence', () async {
      final harness = _harness(
        (request) => (
          _refused(
            'draft_exists',
            'Det finns redan ett utkast. Publicera eller ta bort det innan en ny version skapas.',
          ),
          409,
        ),
      );
      await expectLater(
        harness.repository.createAssessmentVersion('a-1'),
        throwsA(
          isA<StudioAssessmentRefusal>().having(
            (error) => error.code,
            'code',
            StudioAssessmentRefusalCodes.draftExists,
          ),
        ),
      );
    });
  });

  group('GET draft/questions', () {
    test(
      'the draft read carries course_id as a query only when given',
      () async {
        final harness = _harness((request) => (_draft(withStatus: false), 200));
        await harness.repository.fetchDraftQuestions('a-9');
        await harness.repository.fetchDraftQuestions('a-9', courseId: 'c-1');
        expect(harness.requests, hasLength(2));
        final whole = harness.requests.first;
        expect(whole.method, 'GET');
        expect(whole.path, ApiPaths.studioAssessmentDraftQuestions('a-9'));
        expect(whole.queryParameters, isEmpty);
        final narrowed = harness.requests.last;
        expect(narrowed.path, ApiPaths.studioAssessmentDraftQuestions('a-9'));
        expect(narrowed.queryParameters, <String, Object?>{'course_id': 'c-1'});
      },
    );

    test('a 404 course_not_found on the narrowed read maps its code', () async {
      final harness = _harness(
        (request) => (
          _refused(
            'course_not_found',
            'Ändringen kunde inte bekräftas. Hämta det senaste läget innan du försöker igen.',
          ),
          404,
        ),
      );
      await expectLater(
        harness.repository.fetchDraftQuestions('a-9', courseId: 'x'),
        throwsA(
          isA<StudioAssessmentRefusal>().having(
            (error) => error.code,
            'code',
            StudioAssessmentRefusalCodes.courseNotFound,
          ),
        ),
      );
    });
  });

  group('PUT credential-definition', () {
    test(
      'the definition answer reads signature_locked and defaults it',
      () async {
        Map<String, Object?> definition({bool? locked}) => <String, Object?>{
          'definition': <String, Object?>{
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
            if (locked != null) 'signature_locked': locked,
          },
          'presentation': {
            'status':
                'Titelförslaget är sparat och väntar på Avelis godkännande.',
          },
        };
        const request = StudioCredentialDefinitionPutRequest(
          title: 'Diplomerad i tarot',
          examinerSignatureName: 'Demo Lärare',
          qualityAssuranceConfirmed: true,
        );
        final locked = _harness((request) => (definition(locked: true), 200));
        final lockedAnswer = await locked.repository.putCredentialDefinition(
          'f-1',
          request,
        );
        expect(
          locked.requests.single.path,
          ApiPaths.studioCourseFamilyCredentialDefinition('f-1'),
        );
        expect(locked.requests.single.method, 'PUT');
        expect(locked.requests.single.data, request.toJson());
        expect(lockedAnswer.definition.signatureLocked, isTrue);
        final old = _harness((request) => (definition(), 200));
        final oldAnswer = await old.repository.putCredentialDefinition(
          'f-1',
          request,
        );
        expect(oldAnswer.definition.signatureLocked, isFalse);
      },
    );

    test('a signature_locked refusal surfaces its code and sentence', () async {
      final harness = _harness(
        (request) => (
          _refused(
            'signature_locked',
            'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
          ),
          409,
        ),
      );
      await expectLater(
        harness.repository.putCredentialDefinition(
          'f-1',
          const StudioCredentialDefinitionPutRequest(
            title: 'Diplomerad i tarot',
            examinerSignatureName: 'Annan Lärare',
            qualityAssuranceConfirmed: true,
          ),
        ),
        throwsA(
          isA<StudioAssessmentRefusal>()
              .having(
                (error) => error.code,
                'code',
                StudioAssessmentRefusalCodes.signatureLocked,
              )
              .having(
                (error) => error.message,
                'message',
                'Signaturen kan inte ändras efter att ett diplom har utfärdats.',
              ),
        ),
      );
    });
  });
}
