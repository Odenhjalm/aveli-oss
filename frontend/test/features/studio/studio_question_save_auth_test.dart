import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';

class _Tokens implements TokenStorage {
  _Tokens(this.accessToken);

  String accessToken;
  String refreshToken = 'refresh-before-save';

  @override
  Future<String?> readAccessToken() async => accessToken;

  @override
  Future<String?> readRefreshToken() async => refreshToken;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {
    expect(expectedSessionRevision, sessionMutationRevision);
    this.accessToken = accessToken;
    this.refreshToken = refreshToken;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected token operation: ${invocation.memberName}');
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

String _token(Duration remaining) {
  final expiry = DateTime.now().toUtc().add(remaining);
  final payload = base64Url.encode(
    utf8.encode(jsonEncode({'exp': expiry.millisecondsSinceEpoch ~/ 1000})),
  );
  return 'header.$payload.signature';
}

ResponseBody _json(Object body, {int status = 200}) => ResponseBody.fromString(
  jsonEncode(body),
  status,
  headers: {
    Headers.contentTypeHeader: ['application/json'],
  },
);

const _edit = StudioQuestionEditRequest(
  position: 1,
  kind: AssessmentQuestionKind.single,
  prompt: 'Lärarens första ändring',
  options: ['Ett', 'Två', 'Tre', 'Fyra'],
  explanation: 'Lärarens förklaring',
  sourceBlockRef: {'lesson_id': 'l-1', 'block': 0},
  correct: [1],
);

Map<String, Object?> _question() => {
  ..._edit.toJson(),
  'id': 'q-1',
  'version_id': 'v-1',
  'authored_by_authority': 'teacher',
  'source': {'authored_by': 't-1'},
  'approved_by': null,
  'approved_at': null,
  'created_at': '2026-11-15T10:00:00Z',
  'presentation': {'status': 'Frågan är sparad.'},
};

Object _savedBody(bool adding) => adding
    ? {
        'assessment_id': 'a-1',
        'version': {'id': 'v-1', 'version': 1},
        'questions': [_question()],
        'lesson_options': <Object?>[],
        'publication_refusals': <String>[],
        'publication_refusal_details': <Object?>[],
        'presentation': {
          'review_header': 'Frågor',
          'status': 'Frågan är sparad.',
        },
        'text_bundles': <Object?>[],
      }
    : _question();

Map<String, Object?> _refreshed(String token) => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': 'session_refreshed',
  'authentication_state': 'authenticated',
  'retry_permitted': false,
  'reauthentication_required': false,
  'next_action': 'read_entry_state',
  'error_code': null,
  'clear_local_session': false,
  'reread_entry_state': true,
  'access_token': token,
  'token_type': 'bearer',
  'refresh_token': 'refresh-after-save',
};

Future<StudioDraftQuestion> _save(
  StudioAssessmentsRepository repository, {
  required bool adding,
}) async {
  if (!adding) return repository.editDraftQuestion('a-1', 'q-1', _edit);
  final result = await repository.saveDraftQuestions('a-1', [
    StudioDraftQuestionInput(
      creationId: 'q-1',
      position: _edit.position!,
      kind: _edit.kind,
      prompt: _edit.prompt,
      options: _edit.options,
      explanation: _edit.explanation,
      sourceBlockRef: _edit.sourceBlockRef,
      correct: _edit.correct,
    ),
  ], expectedVersionId: 'v-1');
  return result.questions.single;
}

void main() {
  for (final adding in [false, true]) {
    final action = adding ? 'adding' : 'editing';

    for (final remaining in [
      const Duration(minutes: -1),
      const Duration(seconds: 15),
    ]) {
      test(
        '$action refreshes an expiring token before the first PUT ($remaining)',
        () async {
          final tokens = _Tokens(_token(remaining));
          final renewedToken = _token(const Duration(hours: 1));
          final client = ApiClient(
            baseUrl: 'https://example.test',
            tokenStorage: tokens,
          );
          addTearDown(() => client.raw.close(force: true));
          final transport = _Transport((request) {
            if (request.path == ApiPaths.authSessionRecovery) {
              return _json(_refreshed(renewedToken));
            }
            if (request.headers['Authorization'] != 'Bearer $renewedToken') {
              return _json({'detail': 'unauthorized'}, status: 401);
            }
            return _json(_savedBody(adding));
          });
          client.raw.httpClientAdapter = transport;

          final saved = await _save(
            StudioAssessmentsRepository(client: client),
            adding: adding,
          );

          expect(saved.prompt, _edit.prompt);
          expect(saved.correct, _edit.correct);
          expect(transport.requests.map((request) => request.method), [
            'POST',
            'PUT',
          ]);
          final write = transport.requests.last;
          expect(
            write.path,
            adding
                ? ApiPaths.studioAssessmentDraftQuestions('a-1')
                : ApiPaths.studioAssessmentDraftQuestion('a-1', 'q-1'),
          );
          final data = write.data as Map;
          expect(
            adding
                ? (data['questions'] as List).single['prompt']
                : data['prompt'],
            _edit.prompt,
          );
        },
      );
    }

    test('$action does not send a PUT when session recovery fails', () async {
      final tokens = _Tokens(_token(const Duration(minutes: -1)));
      final client = ApiClient(
        baseUrl: 'https://example.test',
        tokenStorage: tokens,
      );
      addTearDown(() => client.raw.close(force: true));
      final transport = _Transport(
        (request) => _json({'detail': 'unavailable'}, status: 503),
      );
      client.raw.httpClientAdapter = transport;

      await expectLater(
        _save(StudioAssessmentsRepository(client: client), adding: adding),
        throwsA(isA<AppFailure>()),
      );

      expect(transport.requests.map((request) => request.path), [
        ApiPaths.authSessionRecovery,
      ]);
      expect(transport.requests.single.method, 'POST');
      expect(tokens.refreshToken, 'refresh-before-save');
    });

    test('$action saves once without refreshing a valid token', () async {
      final tokens = _Tokens(_token(const Duration(hours: 1)));
      final client = ApiClient(
        baseUrl: 'https://example.test',
        tokenStorage: tokens,
      );
      addTearDown(() => client.raw.close(force: true));
      final transport = _Transport((request) => _json(_savedBody(adding)));
      client.raw.httpClientAdapter = transport;

      final saved = await _save(
        StudioAssessmentsRepository(client: client),
        adding: adding,
      );

      expect(saved.prompt, _edit.prompt);
      expect(transport.requests.single.method, 'PUT');
      expect(
        transport.requests.single.headers['Authorization'],
        'Bearer ${tokens.accessToken}',
      );
    });
  }
}
