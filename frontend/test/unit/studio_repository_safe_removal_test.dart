import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  group('Phase 2A safe removal repository integration', () {
    test(
      'lesson remove posts correction-remove and never uses legacy DELETE',
      () async {
        final harness = await _Harness.create();
        final repo = StudioRepository(client: harness.client);

        await repo.correctionRemoveLesson(
          'lesson-1',
          reason: 'studio_correction_remove',
        );

        final requests = harness.adapter.requestsFor(
          '/studio/lessons/lesson-1/correction-remove',
        );
        expect(requests, hasLength(1));
        expect(requests.single.method, 'POST');
        expect(requests.single.data, {'reason': 'studio_correction_remove'});
        expect(
          harness.adapter.requestsFor('/studio/lessons/lesson-1'),
          isEmpty,
        );
        expect(harness.adapter.deleteRequests, isEmpty);
      },
    );

    test(
      'exercise remove posts correction-remove and never uses legacy DELETE',
      () async {
        final harness = await _Harness.create();
        final repo = StudioRepository(client: harness.client);

        await repo.correctionRemoveLessonExercise(
          'exercise-1',
          reason: 'studio_correction_remove',
        );

        final requests = harness.adapter.requestsFor(
          '/studio/exercises/exercise-1/correction-remove',
        );
        expect(requests, hasLength(1));
        expect(requests.single.method, 'POST');
        expect(requests.single.data, {'reason': 'studio_correction_remove'});
        expect(
          harness.adapter.requestsFor('/studio/exercises/exercise-1'),
          isEmpty,
        );
        expect(harness.adapter.deleteRequests, isEmpty);
      },
    );

    test('legacy-named lesson helper is routed through retirement', () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      await repo.deleteLesson('lesson-1');

      final requests = harness.adapter.requestsFor(
        '/studio/lessons/lesson-1/retire',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'POST');
      expect(requests.single.data, {'reason': 'studio_retire'});
      expect(
        harness.adapter.requestsFor('/studio/lessons/lesson-1/correction-remove'),
        isEmpty,
      );
      expect(harness.adapter.requestsFor('/studio/lessons/lesson-1'), isEmpty);
      expect(harness.adapter.deleteRequests, isEmpty);
    });

    test(
      'legacy-named exercise helper is routed through retirement',
      () async {
        final harness = await _Harness.create();
        final repo = StudioRepository(client: harness.client);

        await repo.deleteLessonExercise('exercise-1');

        final requests = harness.adapter.requestsFor(
          '/studio/exercises/exercise-1/retire',
        );
        expect(requests, hasLength(1));
        expect(requests.single.method, 'POST');
        expect(requests.single.data, {'reason': 'studio_retire'});
        expect(
          harness.adapter.requestsFor(
            '/studio/exercises/exercise-1/correction-remove',
          ),
          isEmpty,
        );
        expect(
          harness.adapter.requestsFor('/studio/exercises/exercise-1'),
          isEmpty,
        );
        expect(harness.adapter.deleteRequests, isEmpty);
      },
    );

    test('lesson retire attaches the Special Offer confirmation hash', () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      await repo.retireLesson(
        'lesson-1',
        reason: 'studio_retire',
        specialOfferDependencyConfirmationHash: ' abc123 ',
      );

      final requests = harness.adapter.requestsFor(
        '/studio/lessons/lesson-1/retire',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'POST');
      expect(requests.single.data, {
        'reason': 'studio_retire',
        'special_offer_dependency_confirmation_hash': 'abc123',
      });
      expect(harness.adapter.deleteRequests, isEmpty);
    });

    test(
      'exercise retire attaches the Special Offer confirmation hash',
      () async {
        final harness = await _Harness.create();
        final repo = StudioRepository(client: harness.client);

        await repo.retireLessonExercise(
          'exercise-1',
          reason: 'studio_retire',
          specialOfferDependencyConfirmationHash: 'def456',
        );

        final requests = harness.adapter.requestsFor(
          '/studio/exercises/exercise-1/retire',
        );
        expect(requests, hasLength(1));
        expect(requests.single.method, 'POST');
        expect(requests.single.data, {
          'reason': 'studio_retire',
          'special_offer_dependency_confirmation_hash': 'def456',
        });
        expect(harness.adapter.deleteRequests, isEmpty);
      },
    );

    test('backend 409 guard payload remains backend-authoritative', () async {
      final harness = await _Harness.create(
        handler: (options) {
          if (options.path == '/studio/lessons/lesson-1/correction-remove') {
            return _jsonResponse(
              statusCode: 409,
              body: {
                'code': 'studio_correction_remove_blocked',
                'detail': 'studio_correction_remove_blocked',
                'target': 'lesson',
                'target_id': 'lesson-1',
                'course_id': 'course-1',
                'blocked': true,
                'reason_code': 'target_not_active_tail',
              },
            );
          }
          return _unexpected(options);
        },
      );
      final repo = StudioRepository(client: harness.client);

      Object? captured;
      try {
        await repo.correctionRemoveLesson(
          'lesson-1',
          reason: 'studio_correction_remove',
        );
      } catch (error) {
        captured = error;
      }

      expect(captured, isA<DioException>());
      final error = captured! as DioException;
      expect(error.response?.statusCode, 409);
      expect(error.response?.data, isA<Map>());
      final payload = Map<String, dynamic>.from(error.response!.data as Map);
      expect(payload['code'], 'studio_correction_remove_blocked');
      expect(payload['reason_code'], 'target_not_active_tail');
    });
  });
}

class _Harness {
  const _Harness({required this.client, required this.adapter});

  final ApiClient client;
  final _RecordingAdapter adapter;

  static Future<_Harness> create({
    ResponseBody Function(RequestOptions options)? handler,
  }) async {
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
    final adapter = _RecordingAdapter(handler ?? _defaultHandler);
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }
}

ResponseBody _defaultHandler(RequestOptions options) {
  if (options.method.toUpperCase() == 'POST' &&
      (options.path == '/studio/lessons/lesson-1/retire' ||
          options.path == '/studio/exercises/exercise-1/retire')) {
    return _jsonResponse(
      statusCode: 200,
      body: {
        'removed': true,
        'retired': true,
        'target': options.path.contains('/lessons/') ? 'lesson' : 'exercise',
        'target_id': options.path.contains('/lessons/')
            ? 'lesson-1'
            : 'exercise-1',
        'course_id': 'course-1',
        'lesson_id': 'lesson-1',
        'exercise_id': options.path.contains('/exercises/')
            ? 'exercise-1'
            : null,
        'audit_id': 'audit-1',
        'hard_deleted': false,
        'hard_delete_audit_id': null,
      },
    );
  }
  if (options.method.toUpperCase() == 'POST' &&
      (options.path == '/studio/lessons/lesson-1/correction-remove' ||
          options.path == '/studio/exercises/exercise-1/correction-remove')) {
    return _jsonResponse(
      statusCode: 200,
      body: {
        'target': options.path.contains('/lessons/') ? 'lesson' : 'exercise',
        'target_id': options.path.contains('/lessons/')
            ? 'lesson-1'
            : 'exercise-1',
        'course_id': 'course-1',
        'lesson_id': 'lesson-1',
        'exercise_id': options.path.contains('/exercises/')
            ? 'exercise-1'
            : null,
        'audit_id': 'audit-1',
        'hard_deleted': true,
        'hard_delete_audit_id': 'audit-2',
      },
    );
  }
  return _unexpected(options);
}

ResponseBody _unexpected(RequestOptions options) {
  return _jsonResponse(
    statusCode: 500,
    body: {
      'detail': 'unexpected ${options.method.toUpperCase()} ${options.path}',
    },
  );
}

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, dynamic> body,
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

  List<_RecordedRequest> get deleteRequests => _requests
      .where((request) => request.method == 'DELETE')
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
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
    } else {
      _values[key] = value;
    }
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    _values.clear();
  }
}
