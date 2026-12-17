import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  test('publishReplay posts the replay path with an empty body and uses the response', () async {
    final adapter = _RecordingAdapter((options) {
      expect(
        options.path,
        '/studio/classrooms/classroom-1/replays/replay-1/publish',
      );
      expect(options.method, 'POST');
      return _jsonResponse(<String, Object?>{
        'replay': <String, Object?>{
          'state': 'published',
          'reason_code': 'classroom.replay.published',
          'items': <Object?>[
            <String, Object?>{
              'replay_id': 'replay-1',
              'recording_artifact_id': 'artifact-2',
              'title': 'Older gathering',
              'description': null,
              'display_order': 0,
              'publication_status': 'published',
              'media_type': null,
              'published_at': '2026-08-26T10:05:00Z',
              'can_publish': false,
              'can_remove': true,
              'awaiting_teacher_publish': false,
            },
          ],
        },
      });
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repo = StudioRepository(client: client);

    final projection = await repo.publishReplay(
      classroomId: 'classroom-1',
      replayId: 'replay-1',
    );

    expect(adapter.requests, hasLength(1));
    expect(
      Map<String, Object?>.from(adapter.requests.single.data as Map),
      isEmpty,
    );

    expect(projection.state, 'published');
    expect(projection.reasonCode, 'classroom.replay.published');
    expect(projection.items.single.replayId, 'replay-1');
    expect(projection.items.single.publicationStatus, 'published');
    expect(projection.items.single.canPublish, isFalse);
    expect(projection.items.single.canRemove, isTrue);
    expect(projection.items.single.awaitingTeacherPublish, isFalse);
  });
}

class _FakeTokenStorage implements TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return _handler(options);
  }
}

ResponseBody _jsonResponse(Object? body) {
  return ResponseBody.fromString(
    jsonEncode(body),
    200,
    headers: {
      Headers.contentTypeHeader: <String>['application/json'],
    },
  );
}
