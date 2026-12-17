import 'dart:async';

import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';

const Set<String> _legacyCourseProgressionFields = <String>{'step'};
const String _lessonDetailRoute = '/courses/lessons/{lesson_id}';
const String _lessonDetailMethod = 'GET';

Object? _requiredField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      throw StateError('Missing required field: $fieldName');
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

Object? _optionalField(Object? payload, String fieldName) {
  switch (payload) {
    case final Map data when data.containsKey(fieldName):
      return data[fieldName];
    case final Map _:
      return null;
    default:
      throw StateError('Invalid payload for $fieldName');
  }
}

void _rejectLegacyCourseProgressionFields(Object? payload, String context) {
  if (payload case final Map data) {
    for (final field in _legacyCourseProgressionFields) {
      if (data.containsKey(field)) {
        throw StateError('Invalid course progress field in $context');
      }
    }
  }
}

String _requireString(Object? value, String fieldName) {
  switch (value) {
    case final String text when text.isNotEmpty:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

String? _optionalString(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String text:
      return text;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int _requireInt(Object? value, String fieldName) {
  switch (value) {
    case final int number:
      return number;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int? _optionalInt(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final int number:
      return number;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

bool _requireBool(Object? value, String fieldName) {
  switch (value) {
    case final bool flag:
      return flag;
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

CourseCoverData? _optionalCourseCover(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final Map<String, dynamic> data:
      return CourseCoverData.fromJson(data);
    case final Map data:
      return CourseCoverData.fromJson(Map<String, dynamic>.from(data));
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

CourseTeacherData? _optionalCourseTeacher(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final Map<String, dynamic> data:
      return CourseTeacherData.fromResponse(data);
    case final Map data:
      return CourseTeacherData.fromResponse(Map<String, dynamic>.from(data));
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

CourseFamilyData _requiredCourseFamily(Object? value, String fieldName) {
  switch (value) {
    case final Map<String, dynamic> data:
      return CourseFamilyData.fromResponse(data);
    case final Map data:
      return CourseFamilyData.fromResponse(Map<String, dynamic>.from(data));
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

DateTime _requireDateTime(Object? value, String fieldName) {
  final raw = _requireString(value, fieldName);
  return DateTime.parse(raw);
}

DateTime? _optionalDateTime(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    case final String raw:
      return DateTime.parse(raw);
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

int _requireGroupPosition(Object? value, String fieldName) {
  final position = _requireInt(value, fieldName);
  if (position < 0) {
    throw StateError('Invalid field value for $fieldName');
  }
  return position;
}

List<Object?> _requireList(Object? value, String fieldName) {
  switch (value) {
    case final List items:
      return List<Object?>.unmodifiable(items);
    default:
      throw StateError('Invalid field type for $fieldName');
  }
}

Map<String, Object?> _requireMap(Object? value, String fieldName) {
  if (value is Map) {
    return Map<String, Object?>.unmodifiable(
      value.map((key, value) => MapEntry(key.toString(), value)),
    );
  }
  throw StateError('Invalid field type for $fieldName');
}

Map<String, Object?>? _optionalMap(Object? value, String fieldName) {
  switch (value) {
    case null:
      return null;
    default:
      return _requireMap(value, fieldName);
  }
}

const Set<String> _courseEntryRuntimeFields = <String>{
  'content_document',
  'content_markdown',
  'lesson_media_id',
  'media_id',
  'resolved_url',
};

void _rejectCourseEntryRuntimeFields(Object? value, String context) {
  switch (value) {
    case final Map data:
      for (final key in data.keys) {
        if (_courseEntryRuntimeFields.contains(key)) {
          throw StateError('Invalid course entry runtime field in $context');
        }
      }
      for (final entry in data.entries) {
        _rejectCourseEntryRuntimeFields(entry.value, '$context.${entry.key}');
      }
    case final Iterable items:
      for (final item in items) {
        _rejectCourseEntryRuntimeFields(item, context);
      }
  }
}

List<CourseSummary> _courseSummaryListFromResponse(Object? payload) {
  return switch (payload) {
    {'items': final List items} =>
      items.map(CourseSummary.fromResponse).toList(growable: false),
    _ => throw StateError('Invalid course list payload'),
  };
}

class CoursesRepository {
  CoursesRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<List<CourseSummary>> fetchPublishedCourses() async {
    final Object? data;
    try {
      final response = await _client.raw.get<Object?>('/courses');
      data = response.data;
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
    return _courseSummaryListFromResponse(data);
  }

  Future<IntroSelectionStateData> fetchIntroSelectionState() async {
    try {
      final response = await _client.raw.get<Object?>(
        '/courses/intro-selection',
      );
      return IntroSelectionStateData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<List<CourseSummary>> myEnrolledCourses() async {
    try {
      final response = await _client.raw.get<Object?>('/courses/me');
      return switch (response.data) {
        {'items': final List items} =>
          items.map(CourseSummary.fromResponse).toList(growable: false),
        _ => throw StateError('Invalid course list payload'),
      };
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseSummary?> getCourseById(String courseId) async {
    try {
      final detail = await fetchCourseDetailById(courseId);
      return detail.course;
    } catch (error, stackTrace) {
      if (error is AppFailure && error.kind == AppFailureKind.notFound) {
        return null;
      }
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseDetailData> fetchCourseDetailBySlug(String slug) async {
    try {
      final encoded = Uri.encodeComponent(slug);
      final response = await _client.raw.get<Object?>(
        '/courses/by-slug/$encoded',
      );
      return CourseDetailData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseEntryViewData> fetchCourseEntryView(
    String courseIdOrSlug,
  ) async {
    try {
      final encoded = Uri.encodeComponent(courseIdOrSlug);
      final response = await _client.raw.get<Object?>(
        '/courses/$encoded/entry-view',
      );
      return CourseEntryViewData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseDetailData> fetchCourseDetailById(String courseId) async {
    try {
      final response = await _client.raw.get<Object?>('/courses/$courseId');
      return CourseDetailData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<LessonViewSurface> fetchLessonDetail(String lessonId) async {
    final requestPath = '/courses/lessons/$lessonId';
    final requestUrl = _client.resolveUri(requestPath).toString();
    final requestId = AveliObservability.newRequestId();
    final startedAt = DateTime.now();
    _emitLessonDetailRequestEvent(
      eventName: 'api.lesson_detail_request_start',
      lessonId: lessonId,
      requestId: requestId,
      requestPath: requestPath,
      requestUrl: requestUrl,
      status: 'start',
      outcome: 'start',
      data: const <String, Object?>{'has_response': null},
    );
    try {
      final response = await _client.getWithMetadata<Map<String, dynamic>>(
        requestPath,
        headers: <String, dynamic>{
          AveliObservability.requestIdHeader: requestId,
        },
      );
      _emitLessonDetailRequestEvent(
        eventName: 'api.lesson_detail_request_complete',
        lessonId: lessonId,
        requestId: requestId,
        requestPath: requestPath,
        requestUrl: requestUrl,
        status: 'success',
        outcome: 'complete',
        data: <String, Object?>{
          'has_response': true,
          'http_status_code': response.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            response.statusCode,
          ),
          'backend_request_id': response.backendRequestId,
          'backend_duration_ms': response.backendDurationMs,
          'client_duration_ms': response.dioRoundTripMs,
        },
      );
      return LessonViewSurface.fromResponse(response.data);
    } catch (error, stackTrace) {
      final response = error is DioException ? error.response : null;
      final clientDurationMs = DateTime.now()
          .difference(startedAt)
          .inMilliseconds;
      _emitLessonDetailRequestEvent(
        eventName: 'api.lesson_detail_request_complete',
        lessonId: lessonId,
        requestId: requestId,
        requestPath: requestPath,
        requestUrl: requestUrl,
        status: 'error',
        outcome: 'failed',
        severity: ObservabilitySeverity.error,
        level: 900,
        data: <String, Object?>{
          'has_response': response != null,
          'http_status_code': response?.statusCode,
          'status_class': AveliObservability.httpStatusClass(
            response?.statusCode,
          ),
          'backend_request_id': response?.headers.value(
            AveliObservability.requestIdHeader,
          ),
          'backend_duration_ms': _parseLessonDetailBackendDurationMs(
            response?.headers,
          ),
          'client_duration_ms': clientDurationMs,
          'dio_exception_type': error is DioException ? error.type.name : null,
          'failure_class': AveliObservability.failureClass(error),
          'failure_classification': _lessonDetailFailureClassification(error),
        },
      );
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<LessonCompletionCommandResult> completeLesson(String lessonId) async {
    try {
      final response = await _client.raw.post<Object?>(
        '/courses/lessons/$lessonId/complete',
      );
      return LessonCompletionCommandResult.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseAccessData> enrollCourse(String courseId) async {
    try {
      final response = await _client.raw.post<Object?>(
        '/courses/$courseId/enroll',
      );
      return CourseAccessData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseAccessData> fetchCourseState(String courseId) async {
    try {
      final response = await _client.raw.get<Object?>(
        '/courses/$courseId/access',
      );
      return CourseAccessData.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}

void _emitLessonDetailRequestEvent({
  required String eventName,
  required String lessonId,
  required String requestId,
  required String requestPath,
  required String requestUrl,
  required String status,
  required String outcome,
  required Map<String, Object?> data,
  String severity = ObservabilitySeverity.info,
  int level = 800,
}) {
  AveliObservability.emit(
    eventName: eventName,
    category: ObservabilityCategory.api,
    phase: 'lesson_view_request',
    owner: 'courses_repository',
    outcome: outcome,
    severity: severity,
    level: level,
    trace: AveliObservability.traceContext(requestId: requestId),
    consolePrefix: '[API]',
    data: <String, Object?>{
      'endpoint_id': 'lesson_detail',
      'route': _lessonDetailRoute,
      'route_class': 'lesson_detail',
      'method': _lessonDetailMethod,
      'request_path': requestPath,
      'request_url': requestUrl,
      'lesson_id': lessonId,
      'request_id': requestId,
      'status': status,
      ...data,
    },
  );
}

double? _parseLessonDetailBackendDurationMs(Headers? headers) {
  final value = headers?.value(AveliObservability.backendDurationHeader);
  if (value == null) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return double.tryParse(normalized);
}

String _lessonDetailFailureClassification(Object error) {
  if (error is TimeoutException) {
    return 'timeout';
  }
  if (error is DioException) {
    final statusCode = error.response?.statusCode;
    if (_isDioTimeout(error.type)) {
      return 'timeout';
    }
    if (_isDioTransportFailure(error.type)) {
      return 'transport_failure';
    }
    if (statusCode == 401 || statusCode == 403) {
      return 'auth_failure';
    }
    if (statusCode == 404) {
      return 'not_found';
    }
    if (statusCode == 503 &&
        _responseDetail(error.response) == _lessonContentUnavailableDetail) {
      return 'lesson_content_unavailable';
    }
    if (statusCode != null && statusCode >= 500) {
      return 'backend_exception';
    }
    if (statusCode != null && statusCode >= 400) {
      return 'http_client_error';
    }
    return 'dio_${error.type.name}';
  }
  return 'other';
}

bool _isDioTimeout(DioExceptionType type) {
  return switch (type) {
    DioExceptionType.connectionTimeout ||
    DioExceptionType.sendTimeout ||
    DioExceptionType.receiveTimeout => true,
    _ => false,
  };
}

bool _isDioTransportFailure(DioExceptionType type) {
  return switch (type) {
    DioExceptionType.connectionError ||
    DioExceptionType.badCertificate ||
    DioExceptionType.cancel ||
    DioExceptionType.unknown => true,
    _ => false,
  };
}

String? _responseDetail(Response<dynamic>? response) {
  final payload = response?.data;
  if (payload is Map) {
    final detail = payload['detail'];
    return detail is String ? detail : null;
  }
  return null;
}

const String _lessonContentUnavailableDetail =
    'Lektionen kunde inte laddas just nu.';

class LessonCompletionCommandResult {
  const LessonCompletionCommandResult({
    required this.status,
    required this.completion,
    required this.courseFamilyProgression,
  });

  final String status;
  final LessonCompletionRecordData? completion;
  final LearnerCourseFamilyProgressionData? courseFamilyProgression;

  factory LessonCompletionCommandResult.fromResponse(Object? payload) {
    return LessonCompletionCommandResult(
      status: _requireString(_requiredField(payload, 'status'), 'status'),
      completion: switch (_requiredField(payload, 'completion')) {
        null => null,
        final Object completion => LessonCompletionRecordData.fromResponse(
          completion,
        ),
      },
      courseFamilyProgression: switch (_optionalField(
        payload,
        'course_family_progression',
      )) {
        null => null,
        final Object progression =>
          LearnerCourseFamilyProgressionData.fromResponse(progression),
      },
    );
  }
}

class LessonCompletionRecordData {
  const LessonCompletionRecordData({
    required this.id,
    required this.userId,
    required this.courseId,
    required this.lessonId,
    required this.completedAt,
    required this.completionSource,
  });

  final String id;
  final String userId;
  final String courseId;
  final String lessonId;
  final DateTime completedAt;
  final String completionSource;

  factory LessonCompletionRecordData.fromResponse(Object? payload) {
    return LessonCompletionRecordData(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      userId: _requireString(_requiredField(payload, 'user_id'), 'user_id'),
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      lessonId: _requireString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      completedAt: _requireDateTime(
        _requiredField(payload, 'completed_at'),
        'completed_at',
      ),
      completionSource: _requireString(
        _requiredField(payload, 'completion_source'),
        'completion_source',
      ),
    );
  }
}

class LearnerCourseFamilyProgressionData {
  const LearnerCourseFamilyProgressionData({
    required this.schemaVersion,
    required this.policyVersion,
    required this.sourceAuthority,
    required this.outcome,
    required this.reasonCode,
    required this.sourceCourseId,
    required this.sourceLessonId,
    required this.sourceCompletionId,
    required this.targetCourseId,
    required this.targetLessonId,
    required this.action,
    required this.recoveryAction,
    required this.evidence,
    required this.blockedReason,
  });

  final int schemaVersion;
  final String policyVersion;
  final String sourceAuthority;
  final String outcome;
  final String reasonCode;
  final String sourceCourseId;
  final String sourceLessonId;
  final String? sourceCompletionId;
  final String? targetCourseId;
  final String? targetLessonId;
  final LearnerCourseFamilyProgressionActionData action;
  final LearnerCourseFamilyProgressionActionData? recoveryAction;
  final Map<String, Object?> evidence;
  final Map<String, Object?>? blockedReason;

  bool get hasEnabledLessonAction {
    return outcome == 'allowed' && action.isEnabledLessonAction;
  }

  bool get hasEnabledAction {
    return action.isEnabledLessonAction ||
        action.isEnabledCourseEntryAction ||
        action.isEnabledIntroSelectionAction;
  }

  bool get hasEnabledRecoveryLessonAction {
    return outcome == 'blocked' &&
        reasonCode == 'intro_selection_locked' &&
        recoveryAction?.isEnabledLessonAction == true;
  }

  bool get hasAutoOpenAction {
    return action.isEnabledLessonAction || action.isEnabledCourseEntryAction;
  }

  factory LearnerCourseFamilyProgressionData.fromResponse(Object? payload) {
    final recoveryActionPayload = _optionalField(payload, 'recovery_action');
    return LearnerCourseFamilyProgressionData(
      schemaVersion: _requireInt(
        _requiredField(payload, 'schema_version'),
        'schema_version',
      ),
      policyVersion: _requireString(
        _requiredField(payload, 'policy_version'),
        'policy_version',
      ),
      sourceAuthority: _requireString(
        _requiredField(payload, 'source_authority'),
        'source_authority',
      ),
      outcome: _requireString(_requiredField(payload, 'outcome'), 'outcome'),
      reasonCode: _requireString(
        _requiredField(payload, 'reason_code'),
        'reason_code',
      ),
      sourceCourseId: _requireString(
        _requiredField(payload, 'source_course_id'),
        'source_course_id',
      ),
      sourceLessonId: _requireString(
        _requiredField(payload, 'source_lesson_id'),
        'source_lesson_id',
      ),
      sourceCompletionId: _optionalString(
        _requiredField(payload, 'source_completion_id'),
        'source_completion_id',
      ),
      targetCourseId: _optionalString(
        _requiredField(payload, 'target_course_id'),
        'target_course_id',
      ),
      targetLessonId: _optionalString(
        _requiredField(payload, 'target_lesson_id'),
        'target_lesson_id',
      ),
      action: LearnerCourseFamilyProgressionActionData.fromResponse(
        _requiredField(payload, 'action'),
      ),
      recoveryAction: recoveryActionPayload == null
          ? null
          : LearnerCourseFamilyProgressionActionData.fromResponse(
              recoveryActionPayload,
            ),
      evidence: _requireMap(_requiredField(payload, 'evidence'), 'evidence'),
      blockedReason: _optionalMap(
        _requiredField(payload, 'blocked_reason'),
        'blocked_reason',
      ),
    );
  }
}

class LearnerCourseFamilyProgressionActionData {
  const LearnerCourseFamilyProgressionActionData({
    required this.type,
    required this.route,
    required this.lessonId,
    required this.courseId,
    required this.courseSlug,
    required this.courseTitle,
    required this.enabled,
    required this.label,
    required this.labelTextId,
  });

  final String type;
  final String? route;
  final String? lessonId;
  final String? courseId;
  final String? courseSlug;
  final String? courseTitle;
  final bool enabled;
  final String? label;
  final String? labelTextId;

  bool get isEnabledLessonAction {
    final targetLessonId = lessonId?.trim();
    return type == 'open_lesson' &&
        enabled &&
        targetLessonId != null &&
        targetLessonId.isNotEmpty;
  }

  bool get isEnabledCourseEntryAction {
    final targetCourseSlug = courseSlug?.trim();
    return type == 'open_course_entry' &&
        enabled &&
        targetCourseSlug != null &&
        targetCourseSlug.isNotEmpty;
  }

  bool get isEnabledIntroSelectionAction {
    return type == 'open_intro_selection' && enabled;
  }

  factory LearnerCourseFamilyProgressionActionData.fromResponse(
    Object? payload,
  ) {
    return LearnerCourseFamilyProgressionActionData(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      route: _optionalString(_requiredField(payload, 'route'), 'route'),
      lessonId: _optionalString(
        _requiredField(payload, 'lesson_id'),
        'lesson_id',
      ),
      courseId: _optionalString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      courseSlug: _optionalString(
        _optionalField(payload, 'course_slug'),
        'course_slug',
      ),
      courseTitle: _optionalString(
        _optionalField(payload, 'course_title'),
        'course_title',
      ),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      label: _optionalString(_optionalField(payload, 'label'), 'label'),
      labelTextId: _optionalString(
        _requiredField(payload, 'label_text_id'),
        'label_text_id',
      ),
    );
  }
}

class CourseEntryViewData {
  const CourseEntryViewData({
    required this.course,
    required this.lessons,
    required this.access,
    required this.cta,
    required this.pricing,
    this.courseEnd,
    this.assessmentRowsAvailable,
    this.textBundles = const <TextBundle>[],
  });

  final CourseEntryCourseData course;
  final List<CourseEntryLessonShellData> lessons;
  final CourseEntryAccessData access;
  final CourseEntryCtaData cta;
  final CourseEntryPricingData? pricing;
  final CourseEntryCourseEndData? courseEnd;

  final bool? assessmentRowsAvailable;
  final List<TextBundle> textBundles;

  factory CourseEntryViewData.fromResponse(Object? payload) {
    _rejectCourseEntryRuntimeFields(payload, 'course_entry_view');
    return CourseEntryViewData(
      course: CourseEntryCourseData.fromResponse(
        _requiredField(payload, 'course'),
      ),
      lessons: _requireList(
        _requiredField(payload, 'lessons'),
        'lessons',
      ).map(CourseEntryLessonShellData.fromResponse).toList(growable: false),
      access: CourseEntryAccessData.fromResponse(
        _requiredField(payload, 'access'),
      ),
      cta: CourseEntryCtaData.fromResponse(_requiredField(payload, 'cta')),
      textBundles: parseTextBundles(
        _requiredField(payload, 'text_bundles'),
        label: 'CourseEntryViewData',
      ),
      pricing: switch (_requiredField(payload, 'pricing')) {
        null => null,
        final Object pricing => CourseEntryPricingData.fromResponse(pricing),
      },
      courseEnd: switch (payload) {
        final Map data when data['course_end'] != null =>
          CourseEntryCourseEndData.fromResponse(data['course_end']),
        _ => null,
      },
      assessmentRowsAvailable: switch (payload) {
        final Map data when data.containsKey('assessment_rows_available') =>
          _requireBool(
            data['assessment_rows_available'],
            'assessment_rows_available',
          ),
        _ => null,
      },
    );
  }
}

class CourseEntryCourseEndData {
  const CourseEntryCourseEndData({
    required this.cause,
    required this.heading,
    required this.body,
  });

  final String cause;
  final String heading;
  final String body;

  factory CourseEntryCourseEndData.fromResponse(Object? payload) {
    return CourseEntryCourseEndData(
      cause: _requireString(_requiredField(payload, 'cause'), 'cause'),
      heading: _requireString(_requiredField(payload, 'heading'), 'heading'),
      body: _requireString(_requiredField(payload, 'body'), 'body'),
    );
  }
}

class CourseEntryTeacherIdentityData {
  const CourseEntryTeacherIdentityData({
    required this.teacherId,
    required this.displayName,
    required this.profileImageUrl,
    required this.shortBio,
    required this.profilePath,
  });

  final String teacherId;
  final String displayName;
  final String? profileImageUrl;
  final String shortBio;
  final String profilePath;

  factory CourseEntryTeacherIdentityData.fromResponse(Object? payload) {
    return CourseEntryTeacherIdentityData(
      teacherId: _requireString(
        _requiredField(payload, 'teacher_id'),
        'teacher_id',
      ),
      displayName: _requireString(
        _requiredField(payload, 'display_name'),
        'display_name',
      ),
      profileImageUrl: _optionalString(
        _requiredField(payload, 'profile_image_url'),
        'profile_image_url',
      ),
      shortBio:
          _optionalString(_requiredField(payload, 'short_bio'), 'short_bio') ??
          '',
      profilePath: _requireString(
        _requiredField(payload, 'profile_path'),
        'profile_path',
      ),
    );
  }
}

class CourseEntryCourseData {
  const CourseEntryCourseData({
    required this.id,
    required this.slug,
    required this.title,
    required this.description,
    this.teacherIdentity,
    required this.cover,
    required this.requiredEnrollmentSource,
    required this.premium,
    required this.priceAmountCents,
    required this.priceCurrency,
    required this.formattedPrice,
    required this.sellable,
  });

  final String id;
  final String slug;
  final String title;
  final String? description;
  final CourseEntryTeacherIdentityData? teacherIdentity;
  final CourseEntryCoverData? cover;
  final String? requiredEnrollmentSource;
  final bool premium;
  final int? priceAmountCents;
  final String? priceCurrency;
  final String? formattedPrice;
  final bool sellable;

  factory CourseEntryCourseData.fromResponse(Object? payload) {
    return CourseEntryCourseData(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      slug: _requireString(_requiredField(payload, 'slug'), 'slug'),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      description: _optionalString(
        _requiredField(payload, 'description'),
        'description',
      ),
      teacherIdentity: switch (_optionalField(payload, 'teacher_identity')) {
        null => null,
        final Object teacherIdentity =>
          CourseEntryTeacherIdentityData.fromResponse(teacherIdentity),
      },
      cover: switch (_requiredField(payload, 'cover')) {
        null => null,
        final Object cover => CourseEntryCoverData.fromResponse(cover),
      },
      requiredEnrollmentSource: _optionalString(
        _requiredField(payload, 'required_enrollment_source'),
        'required_enrollment_source',
      ),
      premium: _requireBool(
        _requiredField(payload, 'is_premium'),
        'is_premium',
      ),
      priceAmountCents: _optionalInt(
        _requiredField(payload, 'price_amount_cents'),
        'price_amount_cents',
      ),
      priceCurrency: _optionalString(
        _requiredField(payload, 'price_currency'),
        'price_currency',
      ),
      formattedPrice: _optionalString(
        _requiredField(payload, 'formatted_price'),
        'formatted_price',
      ),
      sellable: _requireBool(_requiredField(payload, 'sellable'), 'sellable'),
    );
  }
}

class CourseEntryCoverData {
  const CourseEntryCoverData({required this.url, required this.alt});

  final String url;
  final String? alt;

  factory CourseEntryCoverData.fromResponse(Object? payload) {
    return CourseEntryCoverData(
      url: _requireString(_requiredField(payload, 'url'), 'url'),
      alt: _optionalString(_requiredField(payload, 'alt'), 'alt'),
    );
  }
}

class CourseEntryLessonShellData {
  const CourseEntryLessonShellData({
    required this.id,
    required this.lessonTitle,
    required this.position,
    required this.availability,
    required this.progression,
  });

  final String id;
  final String lessonTitle;
  final int position;
  final CourseEntryLessonAvailabilityData availability;
  final CourseEntryLessonProgressionData progression;

  factory CourseEntryLessonShellData.fromResponse(Object? payload) {
    return CourseEntryLessonShellData(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      lessonTitle: _requireString(
        _requiredField(payload, 'lesson_title'),
        'lesson_title',
      ),
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
      availability: CourseEntryLessonAvailabilityData.fromResponse(
        _requiredField(payload, 'availability'),
      ),
      progression: CourseEntryLessonProgressionData.fromResponse(
        _requiredField(payload, 'progression'),
      ),
    );
  }
}

class CourseEntryLessonAvailabilityData {
  const CourseEntryLessonAvailabilityData({
    required this.state,
    required this.canOpen,
    required this.reasonCode,
    required this.reasonText,
    required this.nextUnlockAt,
    this.lessonRelease,
  });

  final String state;
  final bool canOpen;
  final String? reasonCode;
  final String? reasonText;
  final DateTime? nextUnlockAt;
  final CourseAccessLessonReleaseProjection? lessonRelease;

  factory CourseEntryLessonAvailabilityData.fromResponse(Object? payload) {
    final lessonReleasePayload = _optionalMap(
      _optionalField(payload, 'lesson_release'),
      'lesson_release',
    );
    return CourseEntryLessonAvailabilityData(
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      canOpen: _requireBool(_requiredField(payload, 'can_open'), 'can_open'),
      reasonCode: _optionalString(
        _requiredField(payload, 'reason_code'),
        'reason_code',
      ),
      reasonText: _optionalString(
        _requiredField(payload, 'reason_text'),
        'reason_text',
      ),
      nextUnlockAt: _optionalDateTime(
        _requiredField(payload, 'next_unlock_at'),
        'next_unlock_at',
      ),
      lessonRelease: lessonReleasePayload == null
          ? null
          : CourseAccessLessonReleaseProjection.fromResponse(
              lessonReleasePayload,
            ),
    );
  }
}

class CourseEntryLessonProgressionData {
  const CourseEntryLessonProgressionData({
    required this.state,
    required this.completedAt,
    required this.isNextRecommended,
    required this.isOptional,
  });

  final String state;
  final DateTime? completedAt;
  final bool isNextRecommended;
  final bool isOptional;

  factory CourseEntryLessonProgressionData.fromResponse(Object? payload) {
    return CourseEntryLessonProgressionData(
      state: _requireString(_requiredField(payload, 'state'), 'state'),
      completedAt: _optionalDateTime(
        _requiredField(payload, 'completed_at'),
        'completed_at',
      ),
      isNextRecommended: _requireBool(
        _requiredField(payload, 'is_next_recommended'),
        'is_next_recommended',
      ),
      isOptional: _requireBool(
        _requiredField(payload, 'is_optional'),
        'is_optional',
      ),
    );
  }
}

class CourseEntryAccessData {
  const CourseEntryAccessData({
    required this.isEnrolled,
    required this.isInDrip,
    required this.isInAnyIntroDrip,
    required this.enrollAllowed,
    required this.purchaseAllowed,
  });

  final bool isEnrolled;
  final bool isInDrip;
  final bool isInAnyIntroDrip;
  final bool enrollAllowed;
  final bool purchaseAllowed;

  factory CourseEntryAccessData.fromResponse(Object? payload) {
    return CourseEntryAccessData(
      isEnrolled: _requireBool(
        _requiredField(payload, 'is_enrolled'),
        'is_enrolled',
      ),
      isInDrip: _requireBool(
        _requiredField(payload, 'is_in_drip'),
        'is_in_drip',
      ),
      isInAnyIntroDrip: _requireBool(
        _requiredField(payload, 'is_in_any_intro_drip'),
        'is_in_any_intro_drip',
      ),
      enrollAllowed: _requireBool(
        _requiredField(payload, 'can_enroll'),
        'can_enroll',
      ),
      purchaseAllowed: _requireBool(
        _requiredField(payload, 'can_purchase'),
        'can_purchase',
      ),
    );
  }
}

class CourseEntrySecondaryCtaData {
  const CourseEntrySecondaryCtaData({
    required this.textId,
    required this.enabled,
    required this.action,
  });

  final String textId;
  final bool enabled;
  final Map<String, Object?> action;

  String? get actionType => switch (action['type']) {
    final String type when type.isNotEmpty => type,
    _ => null,
  };

  factory CourseEntrySecondaryCtaData.fromResponse(Object? payload) {
    return CourseEntrySecondaryCtaData(
      textId: _requireString(_requiredField(payload, 'text_id'), 'text_id'),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      action: _requireMap(_requiredField(payload, 'action'), 'action'),
    );
  }
}

enum CourseAuthenticationIntent { enroll, purchase }

class CourseEntryAuthenticationCta {
  const CourseEntryAuthenticationCta(this.intent, this.textId);

  final CourseAuthenticationIntent intent;
  final String textId;

  static CourseEntryAuthenticationCta? read(Object? payload) {
    if (payload is! Map) return null;
    final intent = switch (payload['intent']) {
      'enroll' => CourseAuthenticationIntent.enroll,
      'purchase' => CourseAuthenticationIntent.purchase,
      _ => null,
    };
    final text = payload['text_id'];
    if (intent == null || text is! String || text.isEmpty) return null;
    return CourseEntryAuthenticationCta(intent, text);
  }
}

class CourseEntryCtaData {
  const CourseEntryCtaData({
    required this.type,
    this.textId = '',
    required this.enabled,
    required this.reasonCode,
    required this.reasonText,
    required this.price,
    required this.action,
    this.secondary,
    this.authentication,
  });

  final String type;
  final String textId;
  final bool enabled;
  final String? reasonCode;
  final String? reasonText;
  final Map<String, Object?>? price;
  final Map<String, Object?>? action;
  final CourseEntrySecondaryCtaData? secondary;
  final CourseEntryAuthenticationCta? authentication;

  String? get actionType => switch (action?['type']) {
    final String type when type.isNotEmpty => type,
    _ => null,
  };

  factory CourseEntryCtaData.fromResponse(Object? payload) {
    final secondary = _optionalField(payload, 'secondary');
    return CourseEntryCtaData(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      textId: _requireString(_requiredField(payload, 'text_id'), 'text_id'),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      reasonCode: _optionalString(
        _requiredField(payload, 'reason_code'),
        'reason_code',
      ),
      reasonText: _optionalString(
        _requiredField(payload, 'reason_text'),
        'reason_text',
      ),
      price: _optionalMap(_requiredField(payload, 'price'), 'price'),
      action: _optionalMap(_requiredField(payload, 'action'), 'action'),
      secondary: secondary == null
          ? null
          : CourseEntrySecondaryCtaData.fromResponse(secondary),
      authentication: CourseEntryAuthenticationCta.read(
        _optionalField(payload, 'authentication'),
      ),
    );
  }
}

class CourseEntryPricingData {
  const CourseEntryPricingData({
    required this.priceAmountCents,
    required this.priceCurrency,
    required this.formattedPrice,
    required this.sellable,
  });

  final int? priceAmountCents;
  final String? priceCurrency;
  final String? formattedPrice;
  final bool sellable;

  factory CourseEntryPricingData.fromResponse(Object? payload) {
    return CourseEntryPricingData(
      priceAmountCents: _optionalInt(
        _requiredField(payload, 'price_amount_cents'),
        'price_amount_cents',
      ),
      priceCurrency: _optionalString(
        _requiredField(payload, 'price_currency'),
        'price_currency',
      ),
      formattedPrice: _optionalString(
        _requiredField(payload, 'formatted_price'),
        'formatted_price',
      ),
      sellable: _requireBool(_requiredField(payload, 'sellable'), 'sellable'),
    );
  }
}

class CourseDetailData {
  const CourseDetailData({
    required this.course,
    required this.lessons,
    required this.description,
  });

  final CourseSummary course;
  final List<LessonSummary> lessons;
  final String? description;

  factory CourseDetailData.fromResponse(Object? payload) {
    return CourseDetailData(
      course: CourseSummary.fromResponse(_requiredField(payload, 'course')),
      lessons: _requireList(
        _requiredField(payload, 'lessons'),
        'lessons',
      ).map(LessonSummary.fromResponse).toList(growable: false),
      description: _optionalString(
        _requiredField(payload, 'description'),
        'description',
      ),
    );
  }
}

class CourseEnrollmentRecord {
  const CourseEnrollmentRecord({
    required this.id,
    required this.userId,
    required this.courseId,
    required this.source,
    required this.grantedAt,
    required this.dripStartedAt,
    required this.unlockPosition,
  });

  final String id;
  final String userId;
  final String courseId;
  final String source;
  final DateTime grantedAt;
  final DateTime dripStartedAt;
  final int unlockPosition;

  factory CourseEnrollmentRecord.fromResponse(Object? payload) {
    return CourseEnrollmentRecord(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      userId: _requireString(_requiredField(payload, 'user_id'), 'user_id'),
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      source: _requireString(_requiredField(payload, 'source'), 'source'),
      grantedAt: _requireDateTime(
        _requiredField(payload, 'granted_at'),
        'granted_at',
      ),
      dripStartedAt: _requireDateTime(
        _requiredField(payload, 'drip_started_at'),
        'drip_started_at',
      ),
      unlockPosition: _requireInt(
        _requiredField(payload, 'current_unlock_position'),
        'current_unlock_position',
      ),
    );
  }
}

class IntroSelectionStateData {
  const IntroSelectionStateData({
    required this.selectionLocked,
    required this.selectionLockReason,
    required this.eligibleCourses,
    this.recoveryAction,
    this.activeIntroCourse,
    this.blockedTeacherIds = const <String>[],
  });

  final bool selectionLocked;
  final String? selectionLockReason;
  final List<CourseSummary> eligibleCourses;
  final IntroSelectionRecoveryActionData? recoveryAction;
  final IntroSelectionActiveCourseData? activeIntroCourse;

  final List<String> blockedTeacherIds;

  factory IntroSelectionStateData.fromResponse(Object? payload) {
    final recoveryActionPayload = _optionalField(payload, 'recovery_action');
    final activeIntroCoursePayload = _optionalField(
      payload,
      'active_intro_course',
    );
    return IntroSelectionStateData(
      selectionLocked: _requireBool(
        _requiredField(payload, 'selection_locked'),
        'selection_locked',
      ),
      selectionLockReason: _optionalString(
        _requiredField(payload, 'selection_lock_reason'),
        'selection_lock_reason',
      ),
      eligibleCourses: _requireList(
        _requiredField(payload, 'eligible_courses'),
        'eligible_courses',
      ).map(CourseSummary.fromResponse).toList(growable: false),
      recoveryAction: recoveryActionPayload == null
          ? null
          : IntroSelectionRecoveryActionData.fromResponse(
              recoveryActionPayload,
            ),
      activeIntroCourse: activeIntroCoursePayload == null
          ? null
          : IntroSelectionActiveCourseData.fromResponse(
              activeIntroCoursePayload,
            ),
      blockedTeacherIds: _optionalField(payload, 'blocked_teacher_ids') == null
          ? const <String>[]
          : _requireList(
              _requiredField(payload, 'blocked_teacher_ids'),
              'blocked_teacher_ids',
            ).map((value) => value.toString()).toList(growable: false),
    );
  }
}

class IntroSelectionActiveCourseData {
  const IntroSelectionActiveCourseData({
    required this.courseSlug,
    required this.courseTitle,
    required this.selectionAvailableAt,
  });

  final String? courseSlug;
  final String? courseTitle;

  final DateTime? selectionAvailableAt;

  factory IntroSelectionActiveCourseData.fromResponse(Object? payload) {
    final rawAvailableAt = _optionalString(
      _optionalField(payload, 'selection_available_at'),
      'selection_available_at',
    );
    return IntroSelectionActiveCourseData(
      courseSlug: _optionalString(
        _optionalField(payload, 'course_slug'),
        'course_slug',
      ),
      courseTitle: _optionalString(
        _optionalField(payload, 'course_title'),
        'course_title',
      ),
      selectionAvailableAt: rawAvailableAt == null
          ? null
          : DateTime.tryParse(rawAvailableAt),
    );
  }
}

class IntroSelectionRecoveryActionData {
  const IntroSelectionRecoveryActionData({
    required this.type,
    required this.enabled,
    required this.label,
    required this.courseId,
    required this.courseSlug,
    required this.lessonId,
  });

  final String type;
  final bool enabled;
  final String label;
  final String? courseId;
  final String? courseSlug;
  final String? lessonId;

  bool get isEnabledLessonAction {
    final targetLessonId = lessonId?.trim();
    return type == 'open_lesson' &&
        enabled &&
        targetLessonId != null &&
        targetLessonId.isNotEmpty;
  }

  bool get hasCourseFallback {
    final targetCourseSlug = courseSlug?.trim();
    return enabled && targetCourseSlug != null && targetCourseSlug.isNotEmpty;
  }

  factory IntroSelectionRecoveryActionData.fromResponse(Object? payload) {
    return IntroSelectionRecoveryActionData(
      type: _requireString(_requiredField(payload, 'type'), 'type'),
      enabled: _requireBool(_requiredField(payload, 'enabled'), 'enabled'),
      label: _requireString(_requiredField(payload, 'label'), 'label'),
      courseId: _optionalString(
        _optionalField(payload, 'course_id'),
        'course_id',
      ),
      courseSlug: _optionalString(
        _optionalField(payload, 'course_slug'),
        'course_slug',
      ),
      lessonId: _optionalString(
        _optionalField(payload, 'lesson_id'),
        'lesson_id',
      ),
    );
  }
}

class CourseAccessData {
  const CourseAccessData({
    required this.courseId,
    required this.groupPosition,
    required this.requiredEnrollmentSource,
    required this.enrollable,
    required this.purchasable,
    required this.isIntroCourse,
    required this.selectionLocked,
    required this.canAccess,
    required this.enrollment,
    this.nextUnlockAt,
  });

  final String courseId;
  final int groupPosition;
  final String? requiredEnrollmentSource;
  final bool enrollable;
  final bool purchasable;
  final bool isIntroCourse;
  final bool selectionLocked;
  final bool canAccess;
  final CourseEnrollmentRecord? enrollment;
  final DateTime? nextUnlockAt;

  factory CourseAccessData.fromResponse(Object? payload) {
    _rejectLegacyCourseProgressionFields(payload, 'course_access');
    final enrollmentPayload = _requiredField(payload, 'enrollment');
    return CourseAccessData(
      courseId: _requireString(
        _requiredField(payload, 'course_id'),
        'course_id',
      ),
      groupPosition: _requireGroupPosition(
        _requiredField(payload, 'group_position'),
        'group_position',
      ),
      requiredEnrollmentSource: _optionalString(
        _requiredField(payload, 'required_enrollment_source'),
        'required_enrollment_source',
      ),
      enrollable: _requireBool(
        _requiredField(payload, 'enrollable'),
        'enrollable',
      ),
      purchasable: _requireBool(
        _requiredField(payload, 'purchasable'),
        'purchasable',
      ),
      isIntroCourse: _requireBool(
        _requiredField(payload, 'is_intro_course'),
        'is_intro_course',
      ),
      selectionLocked: _requireBool(
        _requiredField(payload, 'selection_locked'),
        'selection_locked',
      ),
      canAccess: _requireBool(
        _requiredField(payload, 'can_access'),
        'can_access',
      ),
      nextUnlockAt: _optionalDateTime(
        _requiredField(payload, 'next_unlock_at'),
        'next_unlock_at',
      ),
      enrollment: enrollmentPayload == null
          ? null
          : CourseEnrollmentRecord.fromResponse(enrollmentPayload),
    );
  }
}

class CourseSummary {
  const CourseSummary({
    required this.id,
    required this.slug,
    required this.title,
    required this.description,
    required this.teacher,
    required this.groupPosition,
    required this.courseGroupId,
    this.family,
    required this.coverMediaId,
    required this.cover,
    required this.priceCents,
    required this.dripEnabled,
    required this.dripIntervalDays,
    required this.requiredEnrollmentSource,
    required this.enrollable,
    required this.purchasable,
  });

  final String id;
  final String slug;
  final String title;
  final String? description;
  final CourseTeacherData? teacher;
  final int groupPosition;
  final String courseGroupId;
  final CourseFamilyData? family;
  final String? coverMediaId;
  final CourseCoverData? cover;
  final int? priceCents;
  final bool dripEnabled;
  final int? dripIntervalDays;
  final String? requiredEnrollmentSource;
  final bool enrollable;
  final bool purchasable;

  static const String introRequiredEnrollmentSource = 'intro';

  bool get isIntroCourse =>
      requiredEnrollmentSource == introRequiredEnrollmentSource;

  factory CourseSummary.fromResponse(Object? payload) {
    final courseGroupId = _requireString(
      _requiredField(payload, 'course_group_id'),
      'course_group_id',
    );
    final family = _requiredCourseFamily(
      _requiredField(payload, 'family'),
      'family',
    );
    if (family.id != courseGroupId) {
      throw StateError('Course family id must match course_group_id');
    }
    return CourseSummary(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      slug: _requireString(_requiredField(payload, 'slug'), 'slug'),
      title: _requireString(_requiredField(payload, 'title'), 'title'),
      description: _optionalString(
        _requiredField(payload, 'description'),
        'description',
      ),
      teacher: _optionalCourseTeacher(
        _requiredField(payload, 'teacher'),
        'teacher',
      ),
      groupPosition: _requireGroupPosition(
        _requiredField(payload, 'group_position'),
        'group_position',
      ),
      courseGroupId: courseGroupId,
      family: family,
      coverMediaId: _optionalString(
        _requiredField(payload, 'cover_media_id'),
        'cover_media_id',
      ),
      cover: _optionalCourseCover(_requiredField(payload, 'cover'), 'cover'),
      priceCents: _optionalInt(
        _requiredField(payload, 'price_amount_cents'),
        'price_amount_cents',
      ),
      dripEnabled: _requireBool(
        _requiredField(payload, 'drip_enabled'),
        'drip_enabled',
      ),
      dripIntervalDays: _optionalInt(
        _requiredField(payload, 'drip_interval_days'),
        'drip_interval_days',
      ),
      requiredEnrollmentSource: _optionalString(
        _requiredField(payload, 'required_enrollment_source'),
        'required_enrollment_source',
      ),
      enrollable: _requireBool(
        _requiredField(payload, 'enrollable'),
        'enrollable',
      ),
      purchasable: _requireBool(
        _requiredField(payload, 'purchasable'),
        'purchasable',
      ),
    );
  }
}

class CourseFamilyData {
  const CourseFamilyData({required this.id, required this.name});

  final String id;
  final String name;

  factory CourseFamilyData.fromResponse(Object? payload) {
    return CourseFamilyData(
      id: _requireString(_requiredField(payload, 'id'), 'family.id'),
      name: _requireString(_requiredField(payload, 'name'), 'family.name'),
    );
  }
}

class CourseTeacherData {
  const CourseTeacherData({required this.userId, required this.displayName});

  final String userId;
  final String? displayName;

  factory CourseTeacherData.fromResponse(Object? payload) {
    return CourseTeacherData(
      userId: _requireString(_requiredField(payload, 'user_id'), 'user_id'),
      displayName: _optionalString(
        _requiredField(payload, 'display_name'),
        'display_name',
      ),
    );
  }
}

class LessonSummary {
  const LessonSummary({
    required this.id,
    required this.lessonTitle,
    required this.position,
  });

  final String id;
  final String lessonTitle;
  final int position;

  factory LessonSummary.fromResponse(Object? payload) {
    return LessonSummary(
      id: _requireString(_requiredField(payload, 'id'), 'id'),
      lessonTitle: _requireString(
        _requiredField(payload, 'lesson_title'),
        'lesson_title',
      ),
      position: _requireInt(_requiredField(payload, 'position'), 'position'),
    );
  }
}
