import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/studio/observability/teacher_course_family_operational_index_observability.dart';

enum TeacherCourseFamilyOperationalState {
  existingClassroom,
  noCurrentClassroom,
  unavailable,
}

sealed class TeacherCourseFamilyOperationalAction {
  const TeacherCourseFamilyOperationalAction();

  String get type;
}

final class OpenTeacherClassroomAction
    extends TeacherCourseFamilyOperationalAction {
  const OpenTeacherClassroomAction({required this.classroomId});

  @override
  String get type => 'open_classroom';

  final String classroomId;
}

final class ActivateTeacherClassroomAction
    extends TeacherCourseFamilyOperationalAction {
  const ActivateTeacherClassroomAction({required this.courseFamilyId});

  @override
  String get type => 'activate_classroom';

  final String courseFamilyId;
}

final class TeacherCourseFamilyOperationalIndexItem {
  const TeacherCourseFamilyOperationalIndexItem({
    required this.courseFamilyId,
    required this.name,
    required this.courseCount,
    required this.operationalState,
    required this.classroomId,
    required this.action,
  });

  final String courseFamilyId;
  final String name;
  final int courseCount;
  final TeacherCourseFamilyOperationalState operationalState;
  final String? classroomId;
  final TeacherCourseFamilyOperationalAction? action;

  factory TeacherCourseFamilyOperationalIndexItem.fromResponse(
    Object? value, {
    required String label,
  }) {
    final payload = _requiredMap(value, label);
    final courseFamilyId = _requiredString(
      payload['course_family_id'],
      '$label.course_family_id',
    );
    final name = _requiredString(payload['name'], '$label.name');
    final courseCount = _requiredNonNegativeInt(
      payload['course_count'],
      '$label.course_count',
    );
    final operationalState = _requiredOperationalState(
      payload['operational_state'],
      '$label.operational_state',
    );
    final classroomId = _nullableString(
      payload['classroom_id'],
      '$label.classroom_id',
    );
    final action = _parseAction(payload['action'], label: '$label.action');

    switch (operationalState) {
      case TeacherCourseFamilyOperationalState.existingClassroom:
        if (classroomId == null ||
            action is! OpenTeacherClassroomAction ||
            action.classroomId != classroomId) {
          throw FormatException(
            '$label existing Classroom state requires matching Open action',
          );
        }
      case TeacherCourseFamilyOperationalState.noCurrentClassroom:
        if (classroomId != null ||
            action is! ActivateTeacherClassroomAction ||
            action.courseFamilyId != courseFamilyId) {
          throw FormatException(
            '$label no current Classroom state requires matching Activate action',
          );
        }
      case TeacherCourseFamilyOperationalState.unavailable:
        if (classroomId != null || action != null) {
          throw FormatException('$label unavailable state must be actionless');
        }
    }

    return TeacherCourseFamilyOperationalIndexItem(
      courseFamilyId: courseFamilyId,
      name: name,
      courseCount: courseCount,
      operationalState: operationalState,
      classroomId: classroomId,
      action: action,
    );
  }
}

final class TeacherCourseFamilyOperationalIndexPayload {
  const TeacherCourseFamilyOperationalIndexPayload({required this.items});

  final List<TeacherCourseFamilyOperationalIndexItem> items;

  factory TeacherCourseFamilyOperationalIndexPayload.fromResponse(
    Object? value,
  ) {
    final payload = _requiredMap(value, 'course_family_operational_index');
    final sourceItems = _requiredList(
      payload['items'],
      'course_family_operational_index.items',
    );
    final items = List<TeacherCourseFamilyOperationalIndexItem>.unmodifiable(
      sourceItems.indexed.map(
        (entry) => TeacherCourseFamilyOperationalIndexItem.fromResponse(
          entry.$2,
          label: 'course_family_operational_index.items[${entry.$1}]',
        ),
      ),
    );
    final identities = items.map((item) => item.courseFamilyId).toSet();
    if (identities.length != items.length) {
      throw const FormatException(
        'course_family_operational_index contains duplicate Course Family identity',
      );
    }
    return TeacherCourseFamilyOperationalIndexPayload(items: items);
  }
}

class TeacherCourseFamilyOperationalIndexRepository {
  const TeacherCourseFamilyOperationalIndexRepository({
    required ApiClient client,
  }) : _client = client;

  final ApiClient _client;

  Future<TeacherCourseFamilyOperationalIndexPayload> fetch({
    TeacherCourseFamilyOperationalIndexObservabilityContext? observability,
  }) async {
    final requestId = AveliObservability.newRequestId();
    observability?.bindRequestId(requestId);
    observability?.emitBoundary(
      eventName: 'tcrm.transport_request_started',
      boundaryId: 'transport',
      stage: 'transport',
      owner: 'teacher_course_family_operational_index_repository',
      result: 'started',
      outcome: 'start',
    );
    try {
      final response = await _client.getWithMetadata<Map<String, dynamic>>(
        '/studio/course-family-operational-index',
        headers: <String, dynamic>{
          AveliObservability.requestIdHeader: requestId,
        },
      );
      observability?.bindBackendRequestId(response.backendRequestId);
      observability?.emitBoundary(
        eventName: 'tcrm.transport_response_received',
        boundaryId: 'transport',
        stage: 'transport',
        owner: 'teacher_course_family_operational_index_repository',
        result: 'response_received',
        outcome: 'complete',
        data: <String, Object?>{
          'status_code': response.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            response.statusCode,
          ),
          'backend_duration_ms': response.backendDurationMs,
          'client_elapsed_ms': response.dioRoundTripMs,
          'payload_size_bytes': response.payloadBytes,
          'transfer_size_bytes': response.transferSizeBytes,
        },
      );
      observability?.emitBoundary(
        eventName: 'tcrm.projection_consumption_started',
        boundaryId: 'projection_consumption',
        stage: 'projection_consumption',
        owner: 'teacher_course_family_operational_index_repository',
        result: 'started',
        outcome: 'start',
      );
      try {
        final payload = TeacherCourseFamilyOperationalIndexPayload.fromResponse(
          response.data,
        );
        final counts = _safeOperationalCounts(payload.items);
        observability?.emitBoundary(
          eventName: 'tcrm.projection_consumption_completed',
          boundaryId: 'projection_consumption',
          stage: 'projection_consumption',
          owner: 'teacher_course_family_operational_index_repository',
          result: 'accepted',
          outcome: 'complete',
          data: <String, Object?>{
            'received_item_count': payload.items.length,
            ...counts,
          },
        );
        return payload;
      } on FormatException {
        observability?.recordFailure('projection_consumption');
        observability?.emitBoundary(
          eventName: 'tcrm.projection_consumption_failed',
          boundaryId: 'projection_consumption',
          stage: 'projection_consumption',
          owner: 'teacher_course_family_operational_index_repository',
          result: 'failed',
          outcome: 'failed',
          severity: ObservabilitySeverity.error,
          data: const <String, Object?>{
            'failure_class': 'invalid_projection_contract',
            'earliest_failure_boundary': 'projection_consumption',
          },
        );
        rethrow;
      }
    } on DioException catch (error) {
      final boundary = error.response == null
          ? 'transport'
          : 'backend_response';
      observability?.recordFailure(boundary);
      observability?.emitBoundary(
        eventName: 'tcrm.transport_failed',
        boundaryId: boundary,
        stage: 'transport',
        owner: 'teacher_course_family_operational_index_repository',
        result: 'failed',
        outcome: 'failed',
        severity: ObservabilitySeverity.error,
        data: <String, Object?>{
          'failure_class': error.response == null
              ? 'transport_failure'
              : 'backend_response_failure',
          'earliest_failure_boundary': boundary,
          'status_code': error.response?.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            error.response?.statusCode,
          ),
          'timeout':
              error.type == DioExceptionType.connectionTimeout ||
              error.type == DioExceptionType.receiveTimeout ||
              error.type == DioExceptionType.sendTimeout,
          'cancelled': error.type == DioExceptionType.cancel,
        },
      );
      rethrow;
    }
  }
}

Map<String, int> _safeOperationalCounts(
  List<TeacherCourseFamilyOperationalIndexItem> items,
) {
  return <String, int>{
    'state_a_count': items
        .where(
          (item) =>
              item.operationalState ==
              TeacherCourseFamilyOperationalState.existingClassroom,
        )
        .length,
    'state_b_count': items
        .where(
          (item) =>
              item.operationalState ==
              TeacherCourseFamilyOperationalState.noCurrentClassroom,
        )
        .length,
    'state_c_count': items
        .where(
          (item) =>
              item.operationalState ==
              TeacherCourseFamilyOperationalState.unavailable,
        )
        .length,
    'open_action_count': items
        .where((item) => item.action is OpenTeacherClassroomAction)
        .length,
    'activate_action_count': items
        .where((item) => item.action is ActivateTeacherClassroomAction)
        .length,
    'no_action_count': items.where((item) => item.action == null).length,
  };
}

TeacherCourseFamilyOperationalState _requiredOperationalState(
  Object? value,
  String label,
) {
  return switch (value) {
    'existing_classroom' =>
      TeacherCourseFamilyOperationalState.existingClassroom,
    'no_current_classroom' =>
      TeacherCourseFamilyOperationalState.noCurrentClassroom,
    'unavailable' => TeacherCourseFamilyOperationalState.unavailable,
    _ => throw FormatException('$label is unsupported'),
  };
}

TeacherCourseFamilyOperationalAction? _parseAction(
  Object? value, {
  required String label,
}) {
  if (value == null) return null;
  final payload = _requiredMap(value, label);
  final type = _requiredString(payload['type'], '$label.type');
  return switch (type) {
    'open_classroom' => OpenTeacherClassroomAction(
      classroomId: _requiredString(
        payload['classroom_id'],
        '$label.classroom_id',
      ),
    ),
    'activate_classroom' => ActivateTeacherClassroomAction(
      courseFamilyId: _requiredString(
        payload['course_family_id'],
        '$label.course_family_id',
      ),
    ),
    _ => throw FormatException('$label.type is unsupported'),
  };
}

Map<String, dynamic> _requiredMap(Object? value, String label) {
  if (value is! Map) throw FormatException('$label must be an object');
  try {
    return Map<String, dynamic>.from(value);
  } on TypeError {
    throw FormatException('$label must use string keys');
  }
}

List<Object?> _requiredList(Object? value, String label) {
  if (value is! List) throw FormatException('$label must be a list');
  return List<Object?>.from(value);
}

String _requiredString(Object? value, String label) {
  if (value is! String || value.trim().isEmpty) {
    throw FormatException('$label must be a non-empty string');
  }
  return value;
}

String? _nullableString(Object? value, String label) {
  if (value == null) return null;
  return _requiredString(value, label);
}

int _requiredNonNegativeInt(Object? value, String label) {
  if (value is! int || value < 0) {
    throw FormatException('$label must be a non-negative integer');
  }
  return value;
}
