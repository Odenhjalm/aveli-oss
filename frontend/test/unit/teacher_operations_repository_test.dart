import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_repository.dart';

import '../helpers/teacher_operations_fixtures.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  test('fetchTeacherOperations calls only /teacher/operations', () async {
    final adapter = _RecordingAdapter((options) {
      expect(options.path, '/teacher/operations');
      expect(options.method, 'GET');
      return _jsonResponse(sampleTeacherOperationsPayload());
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repository = TeacherOperationsRepository(client: client);

    final projection = await repository.fetchTeacherOperations();

    expect(projection.sourceAuthority, 'teacher_operations_projection');
    expect(projection.learners.single.learner.displayName, 'Alex');
    expect(adapter.requests, hasLength(1));
    expect(adapter.requests.single.path, '/teacher/operations');
  });

  test(
    'fetchTeacherOperations preserves default path Dio diagnostics',
    () async {
      final adapter = _RecordingAdapter((options) {
        expect(options.path, '/teacher/operations');
        expect(options.method, 'GET');
        throw DioException(
          requestOptions: options,
          type: DioExceptionType.receiveTimeout,
        );
      });
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = adapter;
      final repository = TeacherOperationsRepository(client: client);

      await expectLater(
        repository.fetchTeacherOperations(),
        throwsA(
          isA<DioException>().having(
            (error) => error.type,
            'type',
            DioExceptionType.receiveTimeout,
          ),
        ),
      );

      expect(adapter.requests, hasLength(1));
      final events = _teacherOperationsEvents();
      final failureData = _eventData(
        events.singleWhere(
          (event) =>
              event['event_name'] ==
              'teacher_operations.default_transport_failure',
        ),
      );
      expect(failureData['endpoint_id'], 'teacher_operations');
      expect(failureData['method_class'], 'GET');
      expect(failureData['request_path'], '/teacher/operations');
      expect(failureData['request_url'], 'https://api.test/teacher/operations');
      expect(failureData['has_response'], isFalse);
      expect(failureData['response_is_null'], isTrue);
      expect(failureData['http_status_code'], isNull);
      expect(failureData['status_class'], 'no_status');
      expect(failureData['dispatch_state'], 'failed_before_response');
      expect(failureData['client_elapsed_ms'], isA<int>());
      expect(failureData['connect_timeout_ms'], 10000);
      expect(failureData['receive_timeout_ms'], 40000);
      expect(failureData['send_timeout_ms'], isNull);
      expect(failureData['cancelled'], isFalse);
      expect(failureData['timeout'], isTrue);
      expect(failureData['connection_state'], 'timeout');
      expect(failureData['dio_exception_type'], 'receiveTimeout');
      expect(failureData['failure_class'], 'dio_exception');
    },
  );

  test(
    'fetchTeacherOperations emits Slice A transport evidence when scoped',
    () async {
      late String requestId;
      final adapter = _RecordingAdapter((options) {
        expect(options.path, '/teacher/operations');
        expect(options.method, 'GET');
        requestId = options.headers[AveliObservability.requestIdHeader]
            .toString();
        return _jsonResponse(
          sampleTeacherOperationsPayload(),
          headers: {
            AveliObservability.requestIdHeader: <String>[requestId],
            AveliObservability.backendDurationHeader: <String>['18.5'],
          },
        );
      });
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = adapter;
      final repository = TeacherOperationsRepository(client: client);

      final projection = await repository.fetchTeacherOperations(
        observability: _observabilityContext,
      );

      expect(projection.sourceAuthority, 'teacher_operations_projection');
      expect(adapter.requests, hasLength(1));
      expect(
        adapter.requests.single.headers[AveliObservability.requestIdHeader],
        requestId,
      );
      final events = _teacherOperationsEvents();
      expect(
        events.map((event) => event['event_name']),
        containsAllInOrder([
          'teacher_operations.repository_fetch_start',
          'teacher_operations.transport_request_created',
          'teacher_operations.transport_response_complete',
          'teacher_operations.repository_fetch_complete',
        ]),
      );
      final requestData = _eventData(events[1]);
      expect(requestData['feature_id'], 'teacher_communication_central');
      expect(requestData['feature_attempt_id'], 'feature_attempt_test');
      expect(requestData['endpoint_id'], 'teacher_operations');
      expect(requestData['method_class'], 'GET');
      expect(requestData['request_id'], requestId);
      expect(requestData['dispatch_state'], 'created');

      final responseData = _eventData(events[2]);
      expect(responseData['http_status_code'], 200);
      expect(responseData['status_class'], '2xx');
      expect(responseData['backend_request_id'], requestId);
      expect(responseData['backend_duration_ms'], 18.5);
      expect(responseData['dispatch_state'], 'response_received');
    },
  );

  test(
    'fetchTeacherOperations emits non-200 Slice A transport failure',
    () async {
      late String requestId;
      final adapter = _RecordingAdapter((options) {
        requestId = options.headers[AveliObservability.requestIdHeader]
            .toString();
        return _jsonResponse(
          {'detail': 'forbidden'},
          statusCode: 403,
          headers: {
            AveliObservability.requestIdHeader: <String>[requestId],
            AveliObservability.backendDurationHeader: <String>['9.25'],
          },
        );
      });
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = adapter;
      final repository = TeacherOperationsRepository(client: client);

      await expectLater(
        repository.fetchTeacherOperations(observability: _observabilityContext),
        throwsA(isA<DioException>()),
      );

      final events = _teacherOperationsEvents();
      final responseData = _eventData(
        events.singleWhere(
          (event) =>
              event['event_name'] ==
              'teacher_operations.transport_response_complete',
        ),
      );
      expect(responseData['result'], 'failed');
      expect(responseData['http_status_code'], 403);
      expect(responseData['status_class'], '4xx');
      expect(responseData['backend_request_id'], requestId);
      expect(responseData['dispatch_state'], 'response_error');
      expect(responseData['transport_result'], 'failed');
    },
  );

  test('fetchTeacherLearnerDetail calls only detail endpoint', () async {
    final adapter = _RecordingAdapter((options) {
      expect(
        options.path,
        '/teacher/operations/learners/learner%20one/courses/course%2Fone',
      );
      expect(options.method, 'GET');
      return _jsonResponse(sampleTeacherLearnerDetailPayload());
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repository = TeacherOperationsRepository(client: client);

    final detail = await repository.fetchTeacherLearnerDetail(
      learnerId: ' learner one ',
      courseId: ' course/one ',
    );

    expect(detail.learner.displayName, 'Alex');
    expect(detail.course.title, 'Grounding');
    expect(adapter.requests, hasLength(1));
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

const _observabilityContext = TeacherOperationsObservabilityContext(
  featureId: 'teacher_communication_central',
  featureAttemptId: 'feature_attempt_test',
  routeId: 'teacher-communication',
  routeClass: 'teacher_authenticated_workspace',
);

List<Map<String, Object?>> _teacherOperationsEvents() {
  return AveliObservability.eventsSnapshot(category: ObservabilityCategory.api)
      .where(
        (event) =>
            event['event_name'].toString().startsWith('teacher_operations.'),
      )
      .toList(growable: false);
}

Map<String, Object?> _eventData(Map<String, Object?> event) {
  return Map<String, Object?>.from(event['data']! as Map);
}

ResponseBody _jsonResponse(
  Object? body, {
  int statusCode = 200,
  Map<String, List<String>> headers = const <String, List<String>>{},
}) {
  return ResponseBody.fromString(
    jsonEncode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: <String>['application/json'],
      ...headers,
    },
  );
}
