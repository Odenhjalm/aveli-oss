import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  test(
    'teacher notification intent posts render-only teacher intent',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final result = await repo.submitTeacherNotificationIntent(
        classroomId: 'classroom-1',
        intentType: 'manual_message',
        message: 'Classroom message',
        requestId: 'notify-1',
      );

      expect(result.intent?.status, 'queued');
      expect(
        result.intent?.communicationIntentId,
        '44444444-4444-4444-4444-444444444444',
      );
      expect(result.intent?.communicationProjectionCount, 2);
      expect(result.intent?.communicationProjectionIds, [
        '55555555-5555-5555-5555-555555555555',
        '66666666-6666-6666-6666-666666666666',
      ]);
      expect(result.notifications.items.single.title, 'Classroom notice');

      final requests = harness.adapter.requestsFor(
        '/studio/classrooms/classroom-1/notifications',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'POST');
      final payload = Map<String, Object?>.from(requests.single.data as Map);
      expect(payload, {
        'intent_type': 'manual_message',
        'message': 'Classroom message',
        'source_entity_id': null,
        'request_id': 'notify-1',
      });
      expect(payload.containsKey('recipients'), isFalse);
      expect(payload.containsKey('channel'), isFalse);
      expect(payload.containsKey('push_provider'), isFalse);
      expect(payload.containsKey('device_token'), isFalse);
    },
  );
}

class _Harness {
  _Harness({required this.client, required this.adapter});

  final ApiClient client;
  final _RecordingAdapter adapter;

  static Future<_Harness> create() async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: _jwtWithExpSeconds(4102444800),
      refreshToken: 'rt-1',
    );

    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter(_defaultHandler);
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }
}

ResponseBody _defaultHandler(RequestOptions options) {
  if (options.path == '/studio/classrooms/classroom-1/notifications' &&
      options.method.toUpperCase() == 'POST') {
    return _jsonResponse(
      statusCode: 200,
      body: {
        'notifications': {
          'state': 'available',
          'reason_code': 'classroom.notifications.available',
          'allowed_intents': ['manual_message'],
          'items': [_notificationIntentJson(status: 'queued')],
        },
        'intent': _notificationIntentJson(status: 'queued'),
      },
    );
  }
  return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
}

Map<String, Object?> _notificationIntentJson({required String status}) {
  return {
    'intent_id': 'intent-1',
    'classroom_id': 'classroom-1',
    'intent_type': 'manual_message',
    'status': status,
    'title': 'Classroom notice',
    'message': 'Classroom message',
    'audience_count': 2,
    'notification_count': 2,
    'delivery_count': 2,
    'communication_intent_id': '44444444-4444-4444-4444-444444444444',
    'communication_projection_count': 2,
    'communication_projection_ids': [
      '55555555-5555-5555-5555-555555555555',
      '66666666-6666-6666-6666-666666666666',
    ],
    'reason_code': null,
    'created_at': '2026-07-02T14:00:00Z',
    'updated_at': '2026-07-02T14:00:00Z',
  };
}

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, Object?> body,
}) {
  return ResponseBody.fromString(
    json.encode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    },
  );
}

String _jwtWithExpSeconds(int expSeconds) {
  final header = base64Url.encode(utf8.encode(json.encode({'alg': 'HS256'})));
  final payload = base64Url.encode(
    utf8.encode(json.encode({'exp': expSeconds})),
  );
  return '$header.$payload.signature';
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
        data: options.data,
      ),
    );
    return _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({
    required this.path,
    required this.method,
    required this.data,
  });

  final String path;
  final String method;
  final Object? data;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return Map<String, String>.from(_values);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }
}
