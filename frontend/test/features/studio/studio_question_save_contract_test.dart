import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';

final _fixture =
    jsonDecode(
          File(
            'test/features/studio/question_save_backend_fixture.json',
          ).readAsStringSync(),
        )
        as Map<String, dynamic>;

class _Tokens implements TokenStorage {
  @override
  Future<String?> readAccessToken() async {
    final expiry = DateTime.now().toUtc().add(const Duration(hours: 1));
    final body = base64Url.encode(
      utf8.encode(jsonEncode({'exp': expiry.millisecondsSinceEpoch ~/ 1000})),
    );
    return 'header.$body.signature';
  }

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected token operation');
}

class _Transport implements HttpClientAdapter {
  _Transport(this.answer);

  final ResponseBody Function(RequestOptions) answer;
  final requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return answer(options);
  }

  @override
  void close({bool force = false}) {}
}

ResponseBody _json(Object body, {int status = 200}) => ResponseBody.fromString(
  jsonEncode(body),
  status,
  headers: {
    Headers.contentTypeHeader: ['application/json'],
  },
);

Map<String, dynamic> _body(String key) => {
  ...jsonDecode(jsonEncode(_fixture[key])) as Map<String, dynamic>,
  'text_bundles': _fixture['text_bundles'],
};

StudioDraftQuestionInput _input() {
  final raw = (_fixture['create_request']['questions'] as List).single as Map;
  return StudioDraftQuestionInput(
    creationId: raw['creation_id'] as String,
    position: raw['position'] as int,
    kind: AssessmentQuestionKind.parse(raw['kind'], 'kind'),
    prompt: raw['prompt'] as String,
    options: List<Object>.from(raw['options'] as List),
    explanation: raw['explanation'] as String,
    sourceBlockRef: Map<String, Object?>.from(raw['source_block_ref'] as Map),
    correct: List<int>.from(raw['correct'] as List),
  );
}

({StudioAssessmentsRepository repository, _Transport transport}) _harness(
  ResponseBody Function(RequestOptions) answer,
) {
  final client = ApiClient(
    baseUrl: 'https://example.test',
    tokenStorage: _Tokens(),
  );
  addTearDown(() => client.raw.close(force: true));
  final transport = _Transport(answer);
  client.raw.httpClientAdapter = transport;
  return (
    repository: StudioAssessmentsRepository(client: client),
    transport: transport,
  );
}

Future<StudioDraftQuestionsSaveReceipt> _save(
  StudioAssessmentsRepository repo,
) => repo.saveDraftQuestions(
  _fixture['assessment_id'] as String,
  [_input()],
  expectedVersionId: _fixture['version_id'] as String,
);

Future<StudioDraftQuestion> _edit(StudioAssessmentsRepository repo) {
  final raw = _fixture['edit_request'] as Map;
  return repo.editDraftQuestion(
    _fixture['assessment_id'] as String,
    _fixture['question_id'] as String,
    StudioQuestionEditRequest(
      position: raw['position'] as int,
      kind: AssessmentQuestionKind.parse(raw['kind'], 'kind'),
      prompt: raw['prompt'] as String,
      options: List<Object>.from(raw['options'] as List),
      explanation: raw['explanation'] as String,
      sourceBlockRef: const {},
      correct: List<int>.from(raw['correct'] as List),
      expectedRevision: raw['expected_revision'] as String,
    ),
    expectedVersionId: _fixture['version_id'] as String,
  );
}

void main() {
  test(
    'real backend receipt saves a source-free question on the first PUT',
    () async {
      final harness = _harness((request) => _json(_body('create_response')));
      final saved = await _save(harness.repository);
      final question = saved.questions.single;
      final input = _input();

      expect(question.id, _fixture['question_id']);
      expect(question.versionId, _fixture['version_id']);
      expect(question.prompt, input.prompt);
      expect(question.options, input.options);
      expect(question.correct, input.correct);
      expect(question.explanation, isEmpty);
      expect(question.sourceBlockRef, isEmpty);
      expect(question.isApproved, isFalse);
      expect(question.editorRevision, matches(RegExp(r'^[0-9a-f]{64}$')));
      expect(saved.presentation.text('status'), isNotEmpty);
      expect(harness.transport.requests, hasLength(1));
      final request = harness.transport.requests.single;
      expect(request.method, 'PUT');
      expect(request.queryParameters, {'response_mode': 'saved_questions'});
      expect(request.data, _fixture['create_request']);
      expect(
        (_fixture['create_response'] as Map).containsKey('review'),
        isFalse,
      );
      expect(
        (_fixture['create_response'] as Map).containsKey(
          'publication_refusals',
        ),
        isFalse,
      );
    },
  );

  test(
    'real edit acknowledgement preserves exact teacher text and keys',
    () async {
      final harness = _harness((request) => _json(_body('edit_response')));
      final raw = _fixture['edit_request'] as Map;
      final saved = await _edit(harness.repository);
      expect(saved.prompt, raw['prompt']);
      expect(saved.explanation, raw['explanation']);
      expect(saved.correct, raw['correct']);
      expect(saved.sourceBlockRef, isEmpty);
      expect(saved.editorRevision, isNot(raw['expected_revision']));
      expect(
        (harness.transport.requests.single.data as Map)['expected_revision'],
        (_fixture['read_response']['questions'] as List)
            .single['editor_revision'],
      );
      expect(harness.transport.requests.single.method, 'PUT');
    },
  );

  for (final identity in ['id', 'version_id']) {
    test('a wrong edit $identity cannot confirm the write', () async {
      final body = _body('edit_response');
      body[identity] = 'another-identity';
      final harness = _harness((request) => _json(body));
      await expectLater(
        _edit(harness.repository),
        throwsA(
          isA<AppFailure>().having(
            studioQuestionWriteNeedsReadback,
            'needs readback',
            isTrue,
          ),
        ),
      );
      expect(harness.transport.requests, hasLength(1));
      expect(harness.transport.requests.single.method, 'PUT');
      expect(harness.transport.requests.single.data, _fixture['edit_request']);
    });
  }

  test(
    'a committed write with an unreadable response is recovered by one GET',
    () async {
      final broken = _body('create_response');
      (broken['questions'] as List).single.remove('created_at');
      final harness = _harness(
        (request) =>
            _json(request.method == 'PUT' ? broken : _body('read_response')),
      );
      await expectLater(
        _save(harness.repository),
        throwsA(
          isA<AppFailure>().having(
            studioQuestionWriteNeedsReadback,
            'needs readback',
            isTrue,
          ),
        ),
      );
      final bank = await harness.repository.fetchQuestionEditorState(
        _fixture['assessment_id'] as String,
      );
      final question = bank.questions.single;
      expect(question.id, _input().creationId);
      expect(question.prompt, _input().prompt);
      expect(question.options, _input().options);
      expect(question.correct, _input().correct);
      expect(question.sourceBlockRef, isEmpty);
      expect(bank.editable, isTrue);
      expect(harness.transport.requests.map((request) => request.method), [
        'PUT',
        'GET',
      ]);
      expect(harness.transport.requests.last.queryParameters, {
        'response_mode': 'authoring',
      });
    },
  );

  for (final editable in [true, false]) {
    test('authoring read keeps the server edit permission $editable', () async {
      final body = _body(editable ? 'read_response' : 'read_locked_response');
      final harness = _harness((request) => _json(body));
      final current = await harness.repository.fetchQuestionEditorState(
        _fixture['assessment_id'] as String,
      );
      expect(current.editable, editable);
      expect(current.version.id, _fixture['version_id']);
      expect(current.questions.single.id, _fixture['question_id']);
      expect(
        current.questions.single.editorRevision,
        (_fixture['create_response']['questions'] as List)
            .single['editor_revision'],
      );
      expect(harness.transport.requests.single.queryParameters, {
        'response_mode': 'authoring',
      });
    });
  }

  test('authoring read never guesses a missing edit permission', () async {
    final body = _body('read_response')..remove('editable');
    final harness = _harness((request) => _json(body));
    await expectLater(
      harness.repository.fetchQuestionEditorState(
        _fixture['assessment_id'] as String,
      ),
      throwsA(isA<AppFailure>()),
    );
  });

  for (final dimension in ['assessment', 'version', 'question', 'count']) {
    test(
      'a mismatched $dimension acknowledgement cannot confirm the write',
      () async {
        final body = _body('create_response');
        if (dimension == 'assessment') {
          body['assessment_id'] = 'another-assessment';
        }
        if (dimension == 'version') {
          (body['version'] as Map)['id'] = 'another-version';
        }
        if (dimension == 'question') {
          ((body['questions'] as List).single as Map)['id'] =
              'another-question';
        }
        if (dimension == 'count') body['questions'] = [];
        final harness = _harness((request) => _json(body));
        await expectLater(
          _save(harness.repository),
          throwsA(
            isA<AppFailure>().having(
              studioQuestionWriteNeedsReadback,
              'needs readback',
              isTrue,
            ),
          ),
        );
        expect(harness.transport.requests, hasLength(1));
      },
    );
  }

  test(
    'actual stale-edit refusal is definite and never replays the PUT',
    () async {
      final refusal = _fixture['changed_refusal'] as Map;
      final harness = _harness(
        (request) => _json(refusal['body'], status: refusal['status'] as int),
      );
      await expectLater(
        _edit(harness.repository),
        throwsA(
          isA<StudioAssessmentRefusal>()
              .having((error) => error.code, 'code', 'question_changed')
              .having(
                studioQuestionWriteNeedsReadback,
                'needs readback',
                isFalse,
              ),
        ),
      );
      expect(harness.transport.requests, hasLength(1));
      expect(harness.transport.requests.single.method, 'PUT');
      expect(harness.transport.requests.single.data, _fixture['edit_request']);
    },
  );

  for (final status in [400, 401, 403, 404, 409, 422, 429]) {
    test(
      'HTTP $status refuses the write without an uncertain outcome',
      () async {
        final harness = _harness(
          (request) => _json(_fixture['refusal'], status: status),
        );
        await expectLater(
          _save(harness.repository),
          throwsA(
            isA<StudioAssessmentRefusal>()
                .having((error) => error.statusCode, 'status', status)
                .having(
                  studioQuestionWriteNeedsReadback,
                  'needs readback',
                  isFalse,
                ),
          ),
        );
        expect(
          harness.transport.requests.where(
            (request) => request.method == 'PUT',
          ),
          hasLength(1),
        );
      },
    );
  }

  test(
    'framework validation errors also prove rejection without a domain envelope',
    () async {
      final harness = _harness(
        (request) => _json({
          'detail': [
            {
              'loc': ['body', 'questions'],
              'msg': 'Invalid request',
            },
          ],
        }, status: 422),
      );
      await expectLater(
        _save(harness.repository),
        throwsA(
          isA<AppFailure>().having(
            studioQuestionWriteNeedsReadback,
            'needs readback',
            isFalse,
          ),
        ),
      );
    },
  );

  for (final status in [408, 500, 503]) {
    test(
      'HTTP $status stays uncertain even when it contains a refusal envelope',
      () async {
        final harness = _harness(
          (request) => _json(_fixture['refusal'], status: status),
        );
        await expectLater(
          _save(harness.repository),
          throwsA(
            isA<StudioAssessmentRefusal>().having(
              studioQuestionWriteNeedsReadback,
              'needs readback',
              isTrue,
            ),
          ),
        );
        expect(harness.transport.requests, hasLength(1));
      },
    );
  }

  test(
    'an explicit retry keeps the same creation and draft identities',
    () async {
      final harness = _harness((request) => _json(_body('create_response')));
      final first = await _save(harness.repository);
      final replay = await _save(harness.repository);
      expect(first.questions.single.id, replay.questions.single.id);
      expect(harness.transport.requests, hasLength(2));
      for (final request in harness.transport.requests) {
        expect(request.data, _fixture['create_request']);
      }
    },
  );
}
