import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  test('lesson content read emits safe network timing trace', () async {
    late String requestId;
    final adapter = _RecordingAdapter((options) {
      expect(options.path, '/studio/lessons/lesson-trace/content');
      expect(options.method, 'GET');
      requestId = options.headers[AveliObservability.requestIdHeader]
          .toString();
      return _jsonResponse(
        _lessonContentPayload('lesson-trace'),
        headers: <String, List<String>>{
          'etag': <String>['etag-trace-1'],
          AveliObservability.requestIdHeader: <String>[requestId],
          AveliObservability.backendDurationHeader: <String>['12.5'],
        },
      );
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repository = StudioRepository(client: client);

    final content = await repository.readLessonContent('lesson-trace');

    expect(content.lessonId, 'lesson-trace');
    final events = _lessonEditorApiEvents();
    final eventNames = events
        .map((event) => event['event_name'])
        .toList(growable: false);
    expect(
      eventNames,
      contains('lesson_editor.network.lesson_content_read.started'),
    );
    expect(
      eventNames,
      contains('lesson_editor.network.lesson_content_read.completed'),
    );
    final completeData = _eventData(
      events.lastWhere(
        (event) =>
            event['event_name'] ==
            'lesson_editor.network.lesson_content_read.completed',
      ),
    );
    expect(completeData['endpoint_category'], 'lesson_content_read');
    expect(completeData['target_id'], 'lesson-trace');
    expect(completeData['status_code'], 200);
    expect(completeData['status_class'], '2xx');
    expect(completeData['backend_request_id'], requestId);
    expect(completeData['backend_duration_ms'], '12.5');

    final serializedEvents = AveliObservability.exportJsonLines(
      category: ObservabilityCategory.api,
    );
    expect(serializedEvents, isNot(contains('Secret repository text')));
  });

  test('lesson content save emits safe network timing trace', () async {
    final adapter = _RecordingAdapter((options) {
      expect(options.path, '/studio/lessons/lesson-trace/content');
      expect(options.method, 'PATCH');
      expect(options.headers['If-Match'], 'etag-trace-1');
      return _jsonResponse(
        _lessonContentPayload('lesson-trace'),
        headers: const <String, List<String>>{
          'etag': <String>['etag-trace-2'],
        },
      );
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repository = StudioRepository(client: client);

    final result = await repository.updateLessonContent(
      'lesson-trace',
      contentDocument: _lessonDocument(),
      ifMatch: 'etag-trace-1',
    );

    expect(result.lessonId, 'lesson-trace');
    final eventNames = _lessonEditorApiEvents()
        .map((event) => event['event_name'])
        .toList(growable: false);
    expect(
      eventNames,
      contains('lesson_editor.network.lesson_content_save.started'),
    );
    expect(
      eventNames,
      contains('lesson_editor.network.lesson_content_save.completed'),
    );
    final serializedEvents = AveliObservability.exportJsonLines(
      category: ObservabilityCategory.api,
    );
    expect(serializedEvents, isNot(contains('Secret repository text')));
  });
}

List<Map<String, Object?>> _lessonEditorApiEvents() {
  return AveliObservability.eventsSnapshot(category: ObservabilityCategory.api)
      .where(
        (event) =>
            event['event_name'].toString().startsWith('lesson_editor.network.'),
      )
      .toList(growable: false);
}

Map<String, Object?> _eventData(Map<String, Object?> event) {
  return Map<String, Object?>.from(event['data']! as Map);
}

Map<String, Object?> _lessonContentPayload(String lessonId) {
  return <String, Object?>{
    'lesson_id': lessonId,
    'content_document': _lessonDocument().toJson(),
    'media': const <Object?>[],
  };
}

LessonDocument _lessonDocument() {
  return const LessonDocument(
    blocks: [
      LessonParagraphBlock(children: [LessonTextRun('Secret repository text')]),
    ],
  );
}

ResponseBody _jsonResponse(
  Object? body, {
  Map<String, List<String>> headers = const <String, List<String>>{},
}) {
  return ResponseBody.fromString(
    jsonEncode(body),
    200,
    headers: <String, List<String>>{
      Headers.contentTypeHeader: <String>['application/json'],
      ...headers,
    },
  );
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return _handler(options);
  }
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
