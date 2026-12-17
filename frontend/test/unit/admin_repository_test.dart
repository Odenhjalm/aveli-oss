import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/community/data/admin_repository.dart';
import '../helpers/admin_test_fixtures.dart';

void main() {
  test('fetchSettings uses the canonical admin settings route', () async {
    final harness = await _Harness.create();
    final repository = AdminRepository(harness.client);

    final payload = await repository.fetchSettings();

    expect((payload['metrics'] as Map<String, dynamic>)['total_users'], 42);
    final requests = harness.adapter.requestsFor('/admin/settings');
    expect(requests, hasLength(1));
    expect(requests.single.method, 'GET');
  });

  test(
    'fetchCanonicalObservatory uses the canonical observatory route',
    () async {
      final harness = await _Harness.create();
      final repository = AdminRepository(harness.client);

      final view = await repository.fetchCanonicalObservatory('flow-test');

      expect(view.identity.flowId, 'flow-test');
      expect(view.schemaVersion, 'canonical_admin_view_v1');
      final requests = harness.adapter.requestsFor(
        '/admin/observatory/flow-test',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'GET');
      expect(harness.adapter.requestsFor('/admin/settings'), isEmpty);
      expect(harness.adapter.requestsFor('/admin/media/health'), isEmpty);
    },
  );

  test(
    'fetchOperatorWorkloadRegistry uses the observatory operator route',
    () async {
      final harness = await _Harness.create();
      final repository = AdminRepository(harness.client);

      final registry = await repository.fetchOperatorWorkloadRegistry();

      expect(registry.schemaVersion, 'operator_workload_registry_v1');
      expect(registry.workloads.first.workloadId, 'operator.account_deletion');
      final requests = harness.adapter.requestsFor(
        '/admin/observatory/operators',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'GET');
      expect(harness.adapter.requestsFor('/admin/settings'), isEmpty);
      expect(
        harness.adapter.requestsFor('/admin/observatory/flow-test'),
        isEmpty,
      );
    },
  );

  test('fetchOperatorPanelRoute performs a read-only descriptor GET', () async {
    const userId = '00000000-0000-4000-8000-000000000001';
    final path = '/operator/tmp/demo';
    final harness = await _Harness.create(
      handler: (options) {
        if (options.path == path && options.method.toUpperCase() == 'GET') {
          return _jsonResponse(
            statusCode: 200,
            body: sampleAccountDeletionLifecycleProjectionPayload(
              userId: userId,
            ),
          );
        }
        return _defaultHandler(options);
      },
    );
    final repository = AdminRepository(harness.client);

    final payload = await repository.fetchOperatorPanelRoute(path);

    expect(payload['subject_user_id'], userId);
    expect(payload['status'], 'completed');
    final requests = harness.adapter.requestsFor(path);
    expect(requests, hasLength(1));
    expect(requests.single.method, 'GET');
    expect(requests.single.data, isNull);
  });

  test(
    'fetchOperatorPanelRoute reads StoreKit matrix evidence with GET',
    () async {
      const path = '/operator/storekit/apple-product-matrix';
      final harness = await _Harness.create(
        handler: (options) {
          if (options.path == path && options.method.toUpperCase() == 'GET') {
            return _jsonResponse(
              statusCode: 200,
              body: sampleStoreKitProductMatrixPayload(),
            );
          }
          return _defaultHandler(options);
        },
      );
      final repository = AdminRepository(harness.client);

      final payload = await repository.fetchOperatorPanelRoute(path);

      expect(payload['provider_environment'], 'sandbox');
      expect(payload['matrix_complete'], isFalse);
      final requests = harness.adapter.requestsFor(path);
      expect(requests, hasLength(1));
      expect(requests.single.method, 'GET');
      expect(requests.single.data, isNull);
    },
  );

  test('fetchOperatorPanelRoute rejects unsafe routes before HTTP', () async {
    final harness = await _Harness.create();
    final repository = AdminRepository(harness.client);

    await expectLater(
      repository.fetchOperatorPanelRoute('https://example.com/operator/leak'),
      throwsA(isA<ValidationFailure>()),
    );

    expect(
      harness.adapter.requestsFor('https://example.com/operator/leak'),
      isEmpty,
    );
  });
}

class _Harness {
  _Harness({required this.client, required this.adapter});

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
  if (options.path == '/admin/settings' &&
      options.method.toUpperCase() == 'GET') {
    return _jsonResponse(
      statusCode: 200,
      body: {
        'metrics': {'total_users': 42, 'total_teachers': 7},
        'priorities': const [],
      },
    );
  }
  if (options.path == '/admin/observatory/flow-test' &&
      options.method.toUpperCase() == 'GET') {
    return _jsonResponse(
      statusCode: 200,
      body: sampleCanonicalAdminViewPayload(flowId: 'flow-test'),
    );
  }
  if (options.path == '/admin/observatory/operators' &&
      options.method.toUpperCase() == 'GET') {
    return _jsonResponse(
      statusCode: 200,
      body: sampleOperatorWorkloadRegistryPayload(),
    );
  }
  return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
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
