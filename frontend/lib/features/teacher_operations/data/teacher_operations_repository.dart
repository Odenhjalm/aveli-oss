import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_observability.dart';

class TeacherOperationsRepository {
  TeacherOperationsRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<TeacherOperationsProjection> fetchTeacherOperations({
    TeacherOperationsObservabilityContext? observability,
  }) async {
    if (observability == null) {
      return _fetchTeacherOperationsDefault();
    }
    return _fetchTeacherOperationsWithObservability(observability);
  }

  Future<TeacherOperationsProjection> _fetchTeacherOperationsDefault() async {
    const requestPath = ApiPaths.teacherOperations;
    const endpointId = 'teacher_operations';
    const methodClass = 'GET';
    final requestId = AveliObservability.newRequestId();
    final requestUrl = _client.resolveUri(requestPath).toString();
    final startedAt = DateTime.now();
    try {
      return await _client.get<TeacherOperationsProjection>(
        requestPath,
        parser: TeacherOperationsProjection.fromJson,
      );
    } catch (error) {
      final response = error is DioException ? error.response : null;
      final clientElapsedMs = DateTime.now()
          .difference(startedAt)
          .inMilliseconds;
      emitTeacherOperationsTransportDiagnostic(
        eventName: 'teacher_operations.default_transport_failure',
        requestId: requestId,
        data: <String, Object?>{
          'endpoint_id': endpointId,
          'method_class': methodClass,
          'request_id': requestId,
          'request_path': requestPath,
          'request_url': requestUrl,
          'has_response': response != null,
          'response_is_null': response == null,
          'http_status_code': response?.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            response?.statusCode,
          ),
          'dispatch_state': response == null
              ? 'failed_before_response'
              : 'response_error',
          'transport_result': 'failed',
          'timing_class': teacherOperationsTimingClass(clientElapsedMs),
          'backend_duration_ms': _parseBackendDurationMs(response?.headers),
          'client_elapsed_ms': clientElapsedMs,
          'request_method': methodClass,
          'connect_timeout_ms':
              _client.raw.options.connectTimeout?.inMilliseconds,
          'receive_timeout_ms':
              _client.raw.options.receiveTimeout?.inMilliseconds,
          'send_timeout_ms': _client.raw.options.sendTimeout?.inMilliseconds,
          'cancelled': error is DioException
              ? error.type == DioExceptionType.cancel
              : false,
          'timeout': error is DioException ? _isTimeoutException(error) : false,
          'connection_state': _teacherOperationsConnectionState(error),
          'dio_exception_type': error is DioException ? error.type.name : null,
          'failure_class': AveliObservability.failureClass(error),
        },
      );
      rethrow;
    }
  }

  Future<TeacherOperationsProjection> _fetchTeacherOperationsWithObservability(
    TeacherOperationsObservabilityContext observability,
  ) async {
    const requestPath = ApiPaths.teacherOperations;
    const endpointId = 'teacher_operations';
    const methodClass = 'GET';
    final requestId = AveliObservability.newRequestId();
    final requestUrl = _client.resolveUri(requestPath).toString();
    final startedAt = DateTime.now();
    var transportReturned = false;
    emitTeacherOperationsStartupEvent(
      context: observability,
      eventName: 'teacher_operations.repository_fetch_start',
      boundaryId: 'teacher_operations_repository_execution',
      stage: 'repository_execution',
      owner: 'teacher_operations_repository',
      result: 'start',
      outcome: 'start',
      requestId: requestId,
      data: const <String, Object?>{
        'repository_boundary_id': 'teacher_operations_repository',
        'operation_id': 'fetch_teacher_operations',
        'upstream_dependency_id': 'teacher_operations_provider',
      },
    );
    emitTeacherOperationsStartupEvent(
      context: observability,
      eventName: 'teacher_operations.transport_request_created',
      boundaryId: 'teacher_operations_transport',
      stage: 'transport',
      owner: 'teacher_operations_repository',
      result: 'created',
      outcome: 'start',
      requestId: requestId,
      data: <String, Object?>{
        'endpoint_id': endpointId,
        'method_class': methodClass,
        'request_id': requestId,
        'request_path': requestPath,
        'request_url': requestUrl,
        'dispatch_state': 'created',
      },
    );
    try {
      final response = await _client.getWithMetadata<Map<String, dynamic>>(
        requestPath,
        headers: <String, Object?>{
          AveliObservability.requestIdHeader: requestId,
        },
      );
      transportReturned = true;
      emitTeacherOperationsStartupEvent(
        context: observability,
        eventName: 'teacher_operations.transport_response_complete',
        boundaryId: 'teacher_operations_transport',
        stage: 'transport',
        owner: 'teacher_operations_repository',
        result: 'response_received',
        outcome: 'complete',
        requestId: requestId,
        data: <String, Object?>{
          'endpoint_id': endpointId,
          'method_class': methodClass,
          'request_id': requestId,
          'backend_request_id': response.backendRequestId,
          'http_status_code': response.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            response.statusCode,
          ),
          'dispatch_state': 'response_received',
          'transport_result': 'response_returned',
          'timing_class': teacherOperationsTimingClass(
            response.dioRoundTripMs,
          ),
          'backend_duration_ms': response.backendDurationMs,
          'client_elapsed_ms': response.dioRoundTripMs,
        },
      );
      final projection = TeacherOperationsProjection.fromJson(response.data);
      emitTeacherOperationsStartupEvent(
        context: observability,
        eventName: 'teacher_operations.repository_fetch_complete',
        boundaryId: 'teacher_operations_repository_execution',
        stage: 'repository_execution',
        owner: 'teacher_operations_repository',
        result: 'data_returned',
        outcome: 'complete',
        requestId: requestId,
        data: const <String, Object?>{
          'repository_boundary_id': 'teacher_operations_repository',
          'operation_id': 'fetch_teacher_operations',
          'execution_result': 'data_returned',
        },
      );
      return projection;
    } catch (error) {
      final response = error is DioException ? error.response : null;
      final clientElapsedMs = DateTime.now()
          .difference(startedAt)
          .inMilliseconds;
      if (!transportReturned) {
        emitTeacherOperationsStartupEvent(
          context: observability,
          eventName: 'teacher_operations.transport_response_complete',
          boundaryId: 'teacher_operations_transport',
          stage: 'transport',
          owner: 'teacher_operations_repository',
          result: 'failed',
          outcome: 'failed',
          severity: ObservabilitySeverity.error,
          level: 900,
          requestId: requestId,
          data: <String, Object?>{
            'endpoint_id': endpointId,
            'method_class': methodClass,
            'request_id': requestId,
            'backend_request_id': response?.headers.value(
              AveliObservability.requestIdHeader,
            ),
            'http_status_code': response?.statusCode,
            'status_class': AveliObservability.httpStatusClass(
              response?.statusCode,
            ),
            'dispatch_state': response == null
                ? 'failed_before_response'
                : 'response_error',
            'transport_result': 'failed',
            'timing_class': teacherOperationsTimingClass(clientElapsedMs),
            'backend_duration_ms': _parseBackendDurationMs(response?.headers),
            'client_elapsed_ms': clientElapsedMs,
            'cancelled': error is DioException
                ? error.type == DioExceptionType.cancel
                : false,
            'timeout': error is DioException
                ? _isTimeoutException(error)
                : false,
            if (error is DioException) 'dio_exception_type': error.type.name,
            'failure_class': AveliObservability.failureClass(error),
          },
        );
      }
      emitTeacherOperationsStartupEvent(
        context: observability,
        eventName: 'teacher_operations.repository_fetch_complete',
        boundaryId: 'teacher_operations_repository_execution',
        stage: 'repository_execution',
        owner: 'teacher_operations_repository',
        result: 'failed',
        outcome: 'failed',
        severity: ObservabilitySeverity.error,
        level: 900,
        requestId: requestId,
        data: <String, Object?>{
          'repository_boundary_id': 'teacher_operations_repository',
          'operation_id': 'fetch_teacher_operations',
          'execution_result': 'failed',
          'failure_class': AveliObservability.failureClass(error),
        },
      );
      rethrow;
    }
  }

  Future<TeacherLearnerDetailProjection> fetchTeacherLearnerDetail({
    required String learnerId,
    required String courseId,
  }) {
    return _client.get<TeacherLearnerDetailProjection>(
      ApiPaths.teacherLearnerDetail(learnerId: learnerId, courseId: courseId),
      parser: TeacherLearnerDetailProjection.fromJson,
    );
  }
}

double? _parseBackendDurationMs(Headers? headers) {
  final value = headers?.value(AveliObservability.backendDurationHeader);
  if (value == null) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return double.tryParse(normalized);
}

bool _isTimeoutException(DioException error) {
  return error.type == DioExceptionType.connectionTimeout ||
      error.type == DioExceptionType.sendTimeout ||
      error.type == DioExceptionType.receiveTimeout;
}

String _teacherOperationsConnectionState(Object error) {
  if (error is! DioException) return 'not_dio';
  if (error.response != null) return 'response_present';
  if (_isTimeoutException(error)) return 'timeout';
  return switch (error.type) {
    DioExceptionType.cancel => 'cancelled',
    DioExceptionType.connectionError => 'connection_error',
    DioExceptionType.badCertificate => 'bad_certificate',
    DioExceptionType.unknown => 'unknown_transport',
    _ => 'no_response',
  };
}
