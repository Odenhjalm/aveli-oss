import 'dart:typed_data';
import 'package:aveli/features/offers/data/education_offer_facts.dart';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show debugPrint, kDebugMode;

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/data/models/teacher_profile_media.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/shared/utils/lesson_media_render_telemetry.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';

import 'studio_models.dart';

part 'studio_repository_lesson_media.dart';

const Duration _specialOfferImageRegenerationTimeout = Duration(seconds: 180);
const Object _specialOfferProductFieldOmitted = Object();
const Duration _classroomCourseMaterialUploadTimeout = Duration(minutes: 10);
const String _studioRetireReason = 'studio_retire';
const String coursePublishUncertainMessage =
    'Publiceringen kan ha slutförts, men appen tappade svaret. Uppdatera kursstatus eller försök igen.';

String? _nullableTrimmed(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) {
    return null;
  }
  return normalized;
}

String _debugLifecycleValue(Object? value) {
  if (value == null) return 'null';
  final escaped = value
      .toString()
      .replaceAll('\\', r'\\')
      .replaceAll('\r', r'\r')
      .replaceAll('\n', r'\n')
      .replaceAll('\t', r'\t')
      .replaceAll(' ', '_');
  return escaped.isEmpty ? '<empty>' : escaped;
}

void _logShareLinkAuthProbe(String event, Map<String, Object?> fields) {
  if (!kDebugMode) return;
  final details = fields.entries
      .map((entry) => '${entry.key}=${_debugLifecycleValue(entry.value)}')
      .join(' ');
  debugPrint('[AveliEditorLifecycle] event=share_link_auth.$event $details');
}

Future<Response<Object?>> _traceLessonEditorContentRequest({
  required String eventBase,
  required String endpointCategory,
  required String targetType,
  required String targetId,
  required Future<Response<Object?>> Function() request,
}) async {
  final correlationId = AveliObservability.newCorrelationId();
  final trace = AveliObservability.traceContext(correlationId: correlationId);
  final stopwatch = Stopwatch()..start();
  emitLessonEditorApiTrace(
    eventName: 'lesson_editor.network.$eventBase.started',
    phase: 'network_start',
    owner: 'studio_repository',
    trace: trace,
    data: <String, Object?>{
      'endpoint_category': endpointCategory,
      'target_type': targetType,
      'target_id': targetId,
    },
  );
  try {
    final response = await request();
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.$eventBase.completed',
      phase: 'network_complete',
      owner: 'studio_repository',
      trace: trace,
      data: <String, Object?>{
        'endpoint_category': endpointCategory,
        'target_type': targetType,
        'target_id': targetId,
        'elapsed_ms': stopwatch.elapsedMilliseconds,
        'status_code': response.statusCode,
        'status_class': AveliObservability.httpStatusClass(response.statusCode),
        'backend_request_id': response.headers.value(
          AveliObservability.requestIdHeader,
        ),
        'backend_duration_ms': response.headers.value(
          AveliObservability.backendDurationHeader,
        ),
      },
    );
    return response;
  } on DioException catch (error) {
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.$eventBase.failed',
      phase: 'network_failed',
      owner: 'studio_repository',
      trace: trace,
      data: <String, Object?>{
        'endpoint_category': endpointCategory,
        'target_type': targetType,
        'target_id': targetId,
        'elapsed_ms': stopwatch.elapsedMilliseconds,
        'status_code': error.response?.statusCode,
        'status_class': AveliObservability.httpStatusClass(
          error.response?.statusCode,
        ),
        'failure_class': AveliObservability.failureClass(error),
      },
    );
    rethrow;
  } catch (error) {
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.$eventBase.failed',
      phase: 'network_failed',
      owner: 'studio_repository',
      trace: trace,
      data: <String, Object?>{
        'endpoint_category': endpointCategory,
        'target_type': targetType,
        'target_id': targetId,
        'elapsed_ms': stopwatch.elapsedMilliseconds,
        'status_class': 'no_status',
        'failure_class': AveliObservability.failureClass(error),
      },
    );
    rethrow;
  }
}

class CoursePublishUncertainException implements Exception {
  CoursePublishUncertainException({required this.message, required this.error});

  final String message;
  final Object error;

  @override
  String toString() => message;
}

class StudioRepository {
  StudioRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;
  int _publishRequestSequence = 0;

  _StudioLessonMediaScope get _lessonMedia => _StudioLessonMediaScope(_client);
  _StudioExerciseMediaScope get _exerciseMedia =>
      _StudioExerciseMediaScope(_client);

  Future<T> _unsupportedRuntime<T>(String surface) {
    return Future<T>.error(
      UnsupportedError('$surface is inert in mounted runtime'),
    );
  }

  static Object? _requiredResponseField(
    Object? payload,
    String field,
    String label,
  ) {
    switch (payload) {
      case final Map data when data.containsKey(field):
        return data[field];
      case final Map _:
        throw StateError('$label is missing required field: $field');
      default:
        throw StateError('$label returned a non-object payload');
    }
  }

  static List<Object?> _requiredResponseListField(
    Object? payload,
    String field,
    String label,
  ) {
    final value = _requiredResponseField(payload, field, label);
    if (value is List) {
      return List<Object?>.from(value);
    }
    throw StateError('$label field "$field" must be a list');
  }

  static Map<String, Object?> _requiredResponseMap(
    Object? payload,
    String label,
  ) {
    switch (payload) {
      case final Map data:
        return Map<String, Object?>.from(data);
      default:
        throw StateError('$label returned a non-object payload');
    }
  }

  static String _requiredEtagHeader(Response<Object?> response, String label) {
    final etag = response.headers.value('etag')?.trim();
    if (etag == null || etag.isEmpty) {
      throw StateError('$label is missing required ETag header');
    }
    return etag;
  }

  static void _attachSpecialOfferDependencyConfirmation(
    Map<String, Object?> body,
    String? confirmationHash,
  ) {
    final normalized = confirmationHash?.trim();
    if (normalized == null || normalized.isEmpty) {
      return;
    }
    body['special_offer_dependency_confirmation_hash'] = normalized;
  }

  String _nextPublishRequestId() {
    _publishRequestSequence += 1;
    return 'course-publish-${DateTime.now().microsecondsSinceEpoch}-$_publishRequestSequence';
  }

  static bool _isPublishNoResponseFailure(DioException error) {
    final statusCode = error.response?.statusCode;
    if (statusCode != null && statusCode != 0) {
      return false;
    }
    if (statusCode == 0) {
      return true;
    }
    if (error.response == null) {
      return switch (error.type) {
        DioExceptionType.connectionTimeout ||
        DioExceptionType.sendTimeout ||
        DioExceptionType.receiveTimeout ||
        DioExceptionType.connectionError ||
        DioExceptionType.unknown => true,
        DioExceptionType.badResponse ||
        DioExceptionType.badCertificate ||
        DioExceptionType.cancel => false,
      };
    }
    return false;
  }

  static void _rejectCourseDripAuthoringPatch(Map<String, Object?> patch) {
    const forbiddenFields = <String>{
      'drip_enabled',
      'drip_interval_days',
      'drip_authoring',
      'legacy_uniform',
      'custom_schedule',
      'mode',
    };
    final forbidden = patch.keys
        .where(forbiddenFields.contains)
        .toList(growable: false);
    if (forbidden.isEmpty) {
      return;
    }
    throw UnsupportedError(
      'Use updateCourseDripAuthoring for drip schedule changes: ${forbidden.join(', ')}',
    );
  }

  static void _rejectCoursePublicContentPatch(Map<String, Object?> patch) {
    if (!patch.containsKey('description')) {
      return;
    }
    throw UnsupportedError(
      'Use upsertCoursePublicContent for course description changes',
    );
  }

  static void _validateCourseDripAuthoringPayload(
    Map<String, Object?> payload,
  ) {
    const allowedFields = <String>{'mode', 'legacy_uniform', 'custom_schedule'};
    final unexpected = payload.keys.where(
      (key) => !allowedFields.contains(key),
    );
    if (unexpected.isNotEmpty) {
      throw UnsupportedError(
        'Course drip authoring payload contains unsupported fields: ${unexpected.join(', ')}',
      );
    }
  }

  Future<StudioStatus> fetchStatus() async {
    final response = await _client.raw.get<Object?>('/studio/status');
    return StudioStatus.fromResponse(response.data);
  }

  Future<SpecialOfferExecutionState?>
  fetchCurrentSpecialOfferExecutionState() async {
    try {
      final response = await _client.raw.get<Object?>(
        '/api/teachers/special-offers/execution/current',
      );
      return SpecialOfferExecutionState.fromResponse(
        response.data,
        label: 'Current special-offer execution state',
      );
    } on DioException catch (error) {
      if (error.response?.statusCode == 404) {
        return null;
      }
      rethrow;
    }
  }

  Future<TeacherActiveOfferLinks> fetchTeacherActiveOfferLinks() async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/special-offers/active-links',
    );
    return TeacherActiveOfferLinks.fromResponse(
      response.data,
      label: 'Teacher active offer links',
    );
  }

  Future<EducationOfferPreview> previewEducationOffer({
    required List<String> courseIds,
    required int priceAmountCents,
    int? educationDurationMonths,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/education-preview',
      data: {
        'course_ids': courseIds,
        'price_amount_cents': priceAmountCents,
        if (educationDurationMonths != null)
          'education_duration_months': educationDurationMonths,
      },
    );
    return EducationOfferPreview.fromResponse(response.data);
  }

  Future<SpecialOfferExecutionState> createSpecialOfferExecution({
    required List<String> courseIds,
    required int priceAmountCents,
    String? productTitle,
    String? productDescription,
    String? productTagline,
    int? educationDurationMonths,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/execution',
      data: <String, Object?>{
        'course_ids': courseIds,
        'price_amount_cents': priceAmountCents,
        'product_title': productTitle,
        'product_description': productDescription,
        'product_tagline': productTagline,
        if (educationDurationMonths != null)
          'education_duration_months': educationDurationMonths,
      },
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Created special-offer execution state',
    );
  }

  Future<SpecialOfferExecutionState> updateSpecialOfferExecution(
    String specialOfferId, {
    List<String>? courseIds,
    int? priceAmountCents,
    Object? productTitle = _specialOfferProductFieldOmitted,
    Object? productDescription = _specialOfferProductFieldOmitted,
    Object? productTagline = _specialOfferProductFieldOmitted,
    String? specialOfferDependencyConfirmationHash,
    int? educationDurationMonths,
  }) async {
    final body = <String, Object?>{
      if (educationDurationMonths != null)
        'education_duration_months': educationDurationMonths,
      if (courseIds != null) 'course_ids': courseIds,
      if (priceAmountCents != null) 'price_amount_cents': priceAmountCents,
      if (!identical(productTitle, _specialOfferProductFieldOmitted))
        'product_title': productTitle,
      if (!identical(productDescription, _specialOfferProductFieldOmitted))
        'product_description': productDescription,
      if (!identical(productTagline, _specialOfferProductFieldOmitted))
        'product_tagline': productTagline,
    };
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.patch<Object?>(
      '/api/teachers/special-offers/$specialOfferId/execution',
      data: body,
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Updated special-offer execution state',
    );
  }

  Future<SpecialOfferExecutionState> generateSpecialOfferImage(
    String specialOfferId,
  ) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/execution/generate',
      options: Options(
        extra: const <String, Object?>{
          kApiConnectTimeoutOverrideExtraKey:
              _specialOfferImageRegenerationTimeout,
          kApiReceiveTimeoutOverrideExtraKey:
              _specialOfferImageRegenerationTimeout,
        },
      ),
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Generated special-offer execution state',
    );
  }

  Future<SpecialOfferExecutionState> regenerateSpecialOfferImage(
    String specialOfferId, {
    required bool confirmOverwrite,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/execution/regenerate',
      data: <String, Object?>{'confirm_overwrite': confirmOverwrite},
      options: Options(
        extra: const <String, Object?>{
          kApiConnectTimeoutOverrideExtraKey:
              _specialOfferImageRegenerationTimeout,
          kApiReceiveTimeoutOverrideExtraKey:
              _specialOfferImageRegenerationTimeout,
        },
      ),
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Regenerated special-offer execution state',
    );
  }

  Future<String> suggestSpecialOfferPackageDescription(
    String specialOfferId, {
    required String requestId,
    String? teacherDescriptionGuidance,
  }) async {
    final guidance = teacherDescriptionGuidance?.trim();
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/package-description/generate',
      data: <String, Object?>{
        'request_id': requestId,
        'suggestion_only': true,
        if (guidance != null && guidance.isNotEmpty)
          'teacher_description_guidance': guidance,
      },
      options: Options(extra: {kApiHandleForbiddenLocallyExtraKey: true}),
    );
    final data = response.data;
    if (data is Map && data['suggestion'] is String) {
      final text = (data['suggestion'] as String).trim();
      if (text.isNotEmpty) return text;
    }
    throw const FormatException('Missing package description suggestion');
  }

  Future<SpecialOfferUploadOutcome> uploadSpecialOfferKeyArt(
    String specialOfferId, {
    required Uint8List bytes,
    required String filename,
  }) async {
    final formData = FormData.fromMap(<String, Object?>{
      'file': MultipartFile.fromBytes(bytes, filename: filename),
    });
    try {
      final response = await _client.raw.post<Object?>(
        '/api/teachers/special-offers/$specialOfferId/key-art/upload',
        data: formData,
      );
      return SpecialOfferUploadOutcome.fromResponse(
        response.data,
        offerId: specialOfferId,
        successfulResponse: true,
      );
    } on DioException catch (error) {
      final data = error.response?.data;
      final detail = data is Map ? data['detail'] : null;
      if (detail is Map && detail.containsKey('upload_receipt')) {
        return SpecialOfferUploadOutcome.fromResponse(
          detail,
          offerId: specialOfferId,
          successfulResponse: false,
        );
      }
      final code = error.response?.statusCode;
      if (code == null || code >= 500)
        return SpecialOfferUploadOutcome.unconfirmed;
      rethrow;
    }
  }

  Future<StudioLessonMediaUploadTarget> createSpecialOfferVideoUploadSession(
    String specialOfferId, {
    required String filename,
    required String mimeType,
    required int sizeBytes,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/video/upload-url',
      data: <String, Object?>{
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
      },
    );
    return StudioLessonMediaUploadTarget.fromResponse(response.data);
  }

  Future<void> uploadSpecialOfferVideo(
    StudioLessonMediaUploadTarget upload, {
    required Object data,
    required int contentLength,
    required String contentType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) async {
    await putCanonicalUploadBytes(
      _client,
      upload: upload,
      data: data,
      contentLength: contentLength,
      contentType: contentType,
      onProgress: onProgress,
      cancelToken: cancelToken,
    );
    await completeCanonicalUpload(
      _client,
      mediaAssetId: upload.mediaAssetId,
      completionEndpoint: upload.completionEndpoint,
      label: 'Special offer video upload-completion',
    );
  }

  Future<SpecialOfferVideoStatus> readSpecialOfferVideoStatus(
    String specialOfferId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/special-offers/$specialOfferId/video/status',
    );
    return SpecialOfferVideoStatus.fromResponse(response.data);
  }

  Future<SpecialOfferVideoStatus> removeSpecialOfferVideo(
    String specialOfferId,
  ) async {
    final response = await _client.raw.delete<Object?>(
      '/api/teachers/special-offers/$specialOfferId/video',
    );
    return SpecialOfferVideoStatus.fromResponse(response.data);
  }

  Future<SpecialOfferExecutionState> writeSpecialOfferPackageDescription(
    String specialOfferId, {
    required String packageDescription,
    required String requestId,
  }) async {
    final response = await _client.raw.put<Object?>(
      '/api/teachers/special-offers/$specialOfferId/package-description',
      options: Options(extra: {kApiHandleForbiddenLocallyExtraKey: true}),
      data: <String, Object?>{
        'package_description': packageDescription,
        'request_id': requestId,
      },
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Manual special-offer package-description execution state',
    );
  }

  Future<SpecialOfferExecutionState> prepareSpecialOffer(
    String specialOfferId,
  ) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/prepare',
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Prepared special-offer execution state',
    );
  }

  Future<SpecialOfferExecutionState> archiveSpecialOffer(
    String specialOfferId,
  ) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/archive',
      data: const <String, Object?>{'reason_code': 'teacher_archive'},
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Archived special-offer execution state',
    );
  }

  Future<SpecialOfferExecutionState> activateSpecialOffer(
    String specialOfferId,
  ) async {
    final response = await _client.raw.post<Object?>(
      '/api/teachers/special-offers/$specialOfferId/activate',
      data: const <String, Object?>{'reason_code': 'teacher_activate'},
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Activated special-offer execution state',
    );
  }

  Future<SpecialOfferShareLink> createSpecialOfferShareLink(
    String specialOfferId,
  ) async {
    final path = '/api/teachers/special-offers/$specialOfferId/share-link';
    _logShareLinkAuthProbe('repository_start', <String, Object?>{
      'method': 'POST',
      'path': path,
      'special_offer_id': specialOfferId,
    });
    try {
      final response = await _client.raw.post<Object?>(path);
      _logShareLinkAuthProbe('repository_success', <String, Object?>{
        'method': 'POST',
        'path': path,
        'final_status_code': response.statusCode,
      });
      return SpecialOfferShareLink.fromResponse(
        response.data,
        label: 'Special-offer share link',
      );
    } on DioException catch (error) {
      _logShareLinkAuthProbe('repository_error', <String, Object?>{
        'method': 'POST',
        'path': path,
        'final_status_code': error.response?.statusCode,
        'error_type': error.type.name,
      });
      rethrow;
    }
  }

  Future<SpecialOfferExecutionState> fetchSpecialOfferExecutionState(
    String specialOfferId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/api/teachers/special-offers/$specialOfferId/execution',
    );
    return SpecialOfferExecutionState.fromResponse(
      response.data,
      label: 'Special-offer execution state',
    );
  }

  Future<Map<String, Object?>> createInvitation({
    required String email,
    required List<String> courseIds,
    int? freeDays,
    int? freeMonths,
    bool sendEmail = true,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/invitations',
      queryParameters: <String, Object?>{'send_email': sendEmail},
      data: <String, Object?>{
        'email': email,
        'course_ids': courseIds,
        if (freeDays != null) 'free_days': freeDays,
        if (freeMonths != null) 'free_months': freeMonths,
      },
    );
    return _requiredResponseMap(response.data, 'Studio invitation');
  }

  Future<DirectAccessGrantResponse> createDirectAccessGrant(
    DirectAccessGrantRequest request,
  ) async {
    final response = await _client.raw.post<Object?>(
      '/studio/direct-access-grants',
      data: request.toJson(),
    );
    return DirectAccessGrantResponse.fromResponse(
      response.data,
      label: 'Direct access grant',
    );
  }

  Future<List<CourseStudio>> myCourses() async {
    final response = await _client.raw.get<Object?>('/studio/courses');
    final items = _requiredResponseListField(
      response.data,
      'items',
      'Studio course list',
    );
    return items
        .map(
          (item) =>
              CourseStudio.fromResponse(item, label: 'Studio course list item'),
        )
        .toList(growable: false);
  }

  Future<List<CourseFamilyStudio>> myCourseFamilies() async {
    final response = await _client.raw.get<Object?>('/studio/course-families');
    final items = _requiredResponseListField(
      response.data,
      'items',
      'Studio course family list',
    );
    return items
        .map(
          (item) => CourseFamilyStudio.fromResponse(
            item,
            label: 'Studio course family list item',
          ),
        )
        .toList(growable: false);
  }

  Future<CourseFamilyStudio> createCourseFamily({required String name}) async {
    final response = await _client.raw.post<Object?>(
      '/studio/course-families',
      data: <String, Object?>{'name': name},
    );
    return CourseFamilyStudio.fromResponse(
      response.data,
      label: 'Created studio course family',
    );
  }

  Future<StudioClassroomCreateResult> activateCourseFamilyClassroom({
    required String courseFamilyId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms',
      data: <String, Object?>{
        'course_group_id': courseFamilyId,
        'classroom_status': 'active',
      },
    );
    return StudioClassroomCreateResult.fromResponse(
      response.data,
      label: 'Created studio classroom',
    );
  }

  Future<StudioGatheringAudienceOptions> fetchGatheringAudienceOptions({
    required String classroomId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/gathering-audience-options',
    );
    return StudioGatheringAudienceOptions.fromResponse(
      response.data,
      label: 'Studio gathering audience options',
    );
  }

  Future<Response<Object?>> _guardAudienceConfirmation(
    Future<Response<Object?>> Function() send,
  ) async {
    try {
      return await send();
    } on DioException catch (error) {
      final stale = StudioGatheringAudienceStaleException.tryParse(
        error.response?.data,
      );
      if (stale != null) {
        throw stale;
      }
      rethrow;
    }
  }

  Future<StudioGatheringAudiencePreview> previewGatheringAudience({
    required String classroomId,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/gathering-audience-preview',
      data: <String, Object?>{
        if (audience != null) 'audience': audience.toRequestJson(),
        if (audienceSelection != null && !audienceSelection.isEmpty)
          'audience_selection': audienceSelection.toRequestJson(),
      },
    );
    return StudioGatheringAudiencePreview.fromResponse(
      response.data,
      label: 'Studio gathering audience preview',
    );
  }

  Future<StudioClassroomGatheringMutationResult> createGathering({
    required String classroomId,
    required String title,
    String? description,
    required DateTime startsAt,
    required int durationMinutes,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
    required StudioGatheringAudiencePreview audienceConfirmation,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _guardAudienceConfirmation(
      () => _client.raw.post<Object?>(
        '/studio/classrooms/$encodedClassroomId/gatherings',
        data: <String, Object?>{
          'title': title.trim(),
          'description': _nullableTrimmed(description),
          'starts_at': startsAt.toUtc().toIso8601String(),
          'duration_minutes': durationMinutes,
          if (audience != null) 'audience': audience.toRequestJson(),
          if (audienceSelection != null && !audienceSelection.isEmpty)
            'audience_selection': audienceSelection.toRequestJson(),
          'audience_confirmation': audienceConfirmation.toConfirmationJson(),
        },
      ),
    );
    return StudioClassroomGatheringMutationResult.fromResponse(
      response.data,
      label: 'Created studio classroom gathering',
    );
  }

  Future<StudioClassroomGatheringMutationResult> updateGathering({
    required String classroomId,
    required String gatheringId,
    required String title,
    String? description,
    required DateTime startsAt,
    required int durationMinutes,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
    required StudioGatheringAudiencePreview audienceConfirmation,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final response = await _guardAudienceConfirmation(
      () => _client.raw.patch<Object?>(
        '/studio/classrooms/$encodedClassroomId/gatherings/$encodedGatheringId',
        data: <String, Object?>{
          'title': title.trim(),
          'description': _nullableTrimmed(description),
          'starts_at': startsAt.toUtc().toIso8601String(),
          'duration_minutes': durationMinutes,
          if (audience != null) 'audience': audience.toRequestJson(),
          if (audienceSelection != null && !audienceSelection.isEmpty)
            'audience_selection': audienceSelection.toRequestJson(),
          'audience_confirmation': audienceConfirmation.toConfirmationJson(),
        },
      ),
    );
    return StudioClassroomGatheringMutationResult.fromResponse(
      response.data,
      label: 'Updated studio classroom gathering',
    );
  }

  Future<StudioClassroomGatheringMutationResult> cancelGathering({
    required String classroomId,
    required String gatheringId,
    String? reasonCode,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/gatherings/$encodedGatheringId/cancel',
      data: <String, Object?>{'reason_code': _nullableTrimmed(reasonCode)},
    );
    return StudioClassroomGatheringMutationResult.fromResponse(
      response.data,
      label: 'Cancelled studio classroom gathering',
    );
  }

  Future<BookingCalendarProjection> fetchBookingCalendarProjection({
    required String viewMode,
    required DateTime rangeStartAt,
    required DateTime rangeEndAt,
  }) async {
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/booking-calendar',
      queryParameters: <String, Object?>{
        'view_mode': viewMode.trim(),
        'range_start_at': rangeStartAt.toUtc().toIso8601String(),
        'range_end_at': rangeEndAt.toUtc().toIso8601String(),
      },
    );
    return BookingCalendarProjection.fromResponse(
      response.data,
      label: 'Fetched booking calendar projection',
    );
  }

  Future<StudioClassroomLiveLifecycleResult> startLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postLiveLifecycleAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'start',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Started studio classroom live',
    );
  }

  Future<StudioClassroomLiveLifecycleResult> endLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postLiveLifecycleAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'end',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Ended studio classroom live',
    );
  }

  Future<StudioClassroomLiveLifecycleResult> abortLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postLiveLifecycleAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'abort',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Aborted studio classroom live',
    );
  }

  Future<StudioClassroomLiveLifecycleResult> _postLiveLifecycleAction({
    required String classroomId,
    required String gatheringId,
    required String action,
    required String label,
    String? requestId,
    String? reasonCode,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final normalizedRequestId = requestId?.trim().isNotEmpty == true
        ? requestId!.trim()
        : 'teacher_live_${action}_${DateTime.now().toUtc().microsecondsSinceEpoch}';
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/gatherings/$encodedGatheringId/live/$action',
      data: <String, Object?>{
        'request_id': normalizedRequestId,
        'reason_code': _nullableTrimmed(reasonCode),
      },
    );
    return StudioClassroomLiveLifecycleResult.fromResponse(
      response.data,
      label: label,
    );
  }

  Future<StudioClassroomRecordingControlResult> fetchRecordingControlStatus({
    required String classroomId,
    required String gatheringId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/gatherings/$encodedGatheringId/recording',
    );
    return StudioClassroomRecordingControlResult.fromResponse(
      response.data,
      label: 'Fetched studio classroom recording control',
    );
  }

  Future<StudioClassroomRecordingControlResult> startRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postRecordingControlAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'start',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Started studio classroom recording',
    );
  }

  Future<StudioClassroomRecordingControlResult> stopRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postRecordingControlAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'stop',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Stopped studio classroom recording',
    );
  }

  Future<StudioClassroomRecordingControlResult> retryRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postRecordingControlAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'retry',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Retried studio classroom recording',
    );
  }

  Future<StudioClassroomRecordingControlResult> withdrawRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) {
    return _postRecordingControlAction(
      classroomId: classroomId,
      gatheringId: gatheringId,
      action: 'withdraw',
      requestId: requestId,
      reasonCode: reasonCode,
      label: 'Withdrew studio classroom recording request',
    );
  }

  Future<StudioClassroomRecordingControlResult> _postRecordingControlAction({
    required String classroomId,
    required String gatheringId,
    required String action,
    required String label,
    String? requestId,
    String? reasonCode,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final normalizedRequestId = requestId?.trim().isNotEmpty == true
        ? requestId!.trim()
        : 'teacher_recording_${action}_${DateTime.now().toUtc().microsecondsSinceEpoch}';
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/gatherings/$encodedGatheringId/recording/$action',
      data: <String, Object?>{
        'request_id': normalizedRequestId,
        'reason_code': _nullableTrimmed(reasonCode),
      },
    );
    return StudioClassroomRecordingControlResult.fromResponse(
      response.data,
      label: label,
    );
  }

  Future<StudioClassroomNotificationIntentResult>
  fetchTeacherNotificationIntents({required String classroomId}) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/notifications',
    );
    return StudioClassroomNotificationIntentResult.fromResponse(
      response.data,
      label: 'Fetched studio classroom notification intents',
    );
  }

  Future<StudioClassroomNotificationIntentResult>
  submitTeacherNotificationIntent({
    required String classroomId,
    required String intentType,
    required String message,
    String? sourceEntityId,
    String? requestId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final normalizedIntentType = intentType.trim();
    final normalizedRequestId = requestId?.trim().isNotEmpty == true
        ? requestId!.trim()
        : 'teacher_notification_${normalizedIntentType}_${DateTime.now().toUtc().microsecondsSinceEpoch}';
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/notifications',
      data: <String, Object?>{
        'intent_type': normalizedIntentType,
        'message': _nullableTrimmed(message),
        'source_entity_id': _nullableTrimmed(sourceEntityId),
        'request_id': normalizedRequestId,
      },
    );
    return StudioClassroomNotificationIntentResult.fromResponse(
      response.data,
      label: 'Submitted studio classroom notification intent',
    );
  }

  Future<StudioClassroomNotificationIntentResult>
  cancelTeacherNotificationIntent({
    required String classroomId,
    required String intentId,
    String? requestId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedIntentId = Uri.encodeComponent(intentId.trim());
    final normalizedRequestId = requestId?.trim().isNotEmpty == true
        ? requestId!.trim()
        : 'teacher_notification_cancel_${DateTime.now().toUtc().microsecondsSinceEpoch}';
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/notifications/$encodedIntentId/cancel',
      data: <String, Object?>{
        'request_id': normalizedRequestId,
        'reason_code': 'teacher_cancelled',
      },
    );
    return StudioClassroomNotificationIntentResult.fromResponse(
      response.data,
      label: 'Cancelled studio classroom notification intent',
    );
  }

  Future<ClassroomTeacherBoard> publishTeacherBoard({
    required String classroomId,
    required String message,
    String visibility = 'visible',
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/teacher-board',
      data: <String, Object?>{'message': message, 'visibility': visibility},
    );
    final payload = _requiredResponseMap(
      response.data,
      'Published studio teacher board',
    );
    final teacherBoard = _requiredResponseMap(
      payload['teacher_board'],
      'Published studio teacher board.teacher_board',
    );
    return ClassroomTeacherBoard.fromJson(
      Map<String, dynamic>.from(teacherBoard),
    );
  }

  Future<ClassroomTeacherBoard> removeTeacherBoard({
    required String classroomId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/teacher-board/remove',
    );
    final payload = _requiredResponseMap(
      response.data,
      'Removed studio teacher board',
    );
    final teacherBoard = _requiredResponseMap(
      payload['teacher_board'],
      'Removed studio teacher board.teacher_board',
    );
    return ClassroomTeacherBoard.fromJson(
      Map<String, dynamic>.from(teacherBoard),
    );
  }

  Future<StudioCourseMaterialTeacherProjection> fetchTeacherCourseMaterial({
    required String classroomId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material',
    );
    final payload = _requiredResponseMap(
      response.data,
      'Fetched studio classroom course material',
    );
    return StudioCourseMaterialTeacherProjection.fromResponse(
      _requiredResponseMap(
        payload['course_material'],
        'Fetched studio classroom course material.course_material',
      ),
    );
  }

  Future<String> uploadClassroomCourseMaterial({
    required String classroomId,
    required Uint8List data,
    required String filename,
    required String contentType,
    required String mediaType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final uploadResponse = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material/upload-url',
      data: <String, Object?>{
        'media_type': mediaType.trim(),
        'filename': filename.trim(),
        'mime_type': contentType.trim(),
        'size_bytes': data.length,
      },
    );
    final upload = StudioCourseMaterialUploadTarget.fromResponse(
      uploadResponse.data,
    );
    if (upload.assetState != 'pending_upload') {
      throw StateError('Course Material upload target is not ready.');
    }
    if (upload.uploadMethod.toUpperCase() != 'PUT') {
      throw StateError('Course Material upload target must use PUT.');
    }
    final directUpload = upload.isDirectUploadEndpoint;
    final uploadHeaders = <String, Object?>{
      if (directUpload) ...upload.uploadHeaders,
      if (!directUpload) 'X-Aveli-Upload-Session': upload.uploadSessionId,
    };
    await _client.raw.request<Object?>(
      upload.uploadEndpoint,
      data: data,
      options: Options(
        method: upload.uploadMethod,
        contentType: contentType,
        headers: uploadHeaders,
        sendTimeout: _classroomCourseMaterialUploadTimeout,
        receiveTimeout: _classroomCourseMaterialUploadTimeout,
        extra: directUpload ? const {'skipAuth': true} : null,
      ),
      cancelToken: cancelToken,
      onSendProgress: (sent, total) {
        if (onProgress == null) return;
        if (total <= 0) {
          throw StateError('Course Material upload progress is missing total.');
        }
        onProgress(UploadProgress(sent: sent, total: total));
      },
    );
    await _client.raw.post<Object?>(
      upload.completionEndpoint,
      data: const <String, Object?>{},
    );
    return upload.mediaAssetId;
  }

  Future<ClassroomCourseMaterial> publishCourseMaterial({
    required String classroomId,
    String? materialId,
    required String title,
    String? description,
    String? groupLabel,
    required int displayOrder,
    String visibility = 'visible',
    required String mediaAssetId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material',
      data: <String, Object?>{
        'material_id': _nullableTrimmed(materialId),
        'title': title.trim(),
        'description': _nullableTrimmed(description),
        'group_label': _nullableTrimmed(groupLabel),
        'display_order': displayOrder,
        'visibility': visibility,
        'media_asset_id': mediaAssetId.trim(),
      },
    );
    final payload = _requiredResponseMap(
      response.data,
      'Published studio classroom course material',
    );
    return ClassroomCourseMaterial.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(
          payload['course_material'],
          'Published studio classroom course material.course_material',
        ),
      ),
    );
  }

  Future<StudioCourseMaterialTeacherProjection> updateCourseMaterial({
    required String classroomId,
    required String materialId,
    required String title,
    String? description,
    String? groupLabel,
    required int displayOrder,
    String visibility = 'visible',
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedMaterialId = Uri.encodeComponent(materialId.trim());
    final response = await _client.raw.patch<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material/$encodedMaterialId',
      data: <String, Object?>{
        'title': title.trim(),
        'description': _nullableTrimmed(description),
        'group_label': _nullableTrimmed(groupLabel),
        'display_order': displayOrder,
        'visibility': visibility,
      },
    );
    return _courseMaterialTeacherProjectionFromResponse(
      response.data,
      label: 'Updated studio classroom course material',
    );
  }

  Future<StudioCourseMaterialTeacherProjection> hideCourseMaterial({
    required String classroomId,
    required String materialId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedMaterialId = Uri.encodeComponent(materialId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material/$encodedMaterialId/hide',
      data: const <String, Object?>{},
    );
    return _courseMaterialTeacherProjectionFromResponse(
      response.data,
      label: 'Hidden studio classroom course material',
    );
  }

  Future<StudioCourseMaterialTeacherProjection> archiveCourseMaterial({
    required String classroomId,
    required String materialId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedMaterialId = Uri.encodeComponent(materialId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/course-material/$encodedMaterialId/archive',
      data: const <String, Object?>{},
    );
    return _courseMaterialTeacherProjectionFromResponse(
      response.data,
      label: 'Archived studio classroom course material',
    );
  }

  StudioCourseMaterialTeacherProjection
  _courseMaterialTeacherProjectionFromResponse(
    Object? payload, {
    required String label,
  }) {
    final data = _requiredResponseMap(payload, label);
    return StudioCourseMaterialTeacherProjection.fromResponse(
      _requiredResponseMap(data['course_material'], '$label.course_material'),
    );
  }

  Future<StudioTeacherReplayPreparation> fetchTeacherReplayPreparation({
    required String classroomId,
    required String gatheringId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedGatheringId = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/gatherings/'
      '$encodedGatheringId/replay-preparation',
    );
    final data = response.data;
    final payload = data is Map<String, Object?> ? data['preparation'] : null;
    return StudioTeacherReplayPreparation.fromResponse(
      payload,
      label: 'Fetched studio classroom replay preparation',
    );
  }

  Future<StudioReplayTeacherProjection> fetchTeacherReplays({
    required String classroomId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/replays',
    );
    return _replayTeacherProjectionFromResponse(
      response.data,
      label: 'Fetched studio classroom replays',
    );
  }

  Future<StudioReplayTeacherProjection> publishReplay({
    required String classroomId,
    required String replayId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedReplayId = Uri.encodeComponent(replayId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/replays/$encodedReplayId/publish',
      data: const <String, Object?>{},
    );
    return _replayTeacherProjectionFromResponse(
      response.data,
      label: 'Published studio classroom replay',
    );
  }

  Future<StudioReplayTeacherProjection> removeReplay({
    required String classroomId,
    required String replayId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedReplayId = Uri.encodeComponent(replayId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/replays/$encodedReplayId/remove',
      data: const <String, Object?>{},
    );
    return _replayTeacherProjectionFromResponse(
      response.data,
      label: 'Removed studio classroom replay',
    );
  }

  StudioReplayTeacherProjection _replayTeacherProjectionFromResponse(
    Object? payload, {
    required String label,
  }) {
    final data = _requiredResponseMap(payload, label);
    return StudioReplayTeacherProjection.fromResponse(
      _requiredResponseMap(data['replay'], '$label.replay'),
    );
  }

  Future<ClassroomConversationProjection> fetchTeacherConversation({
    required String classroomId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/classrooms/$encodedClassroomId/conversation',
    );
    return ClassroomConversationProjection.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(
          response.data,
          'Fetched studio classroom conversation',
        ),
      ),
    );
  }

  Future<ClassroomConversationProjection> postTeacherConversationMessage({
    required String classroomId,
    required String messageBody,
  }) async {
    final normalized = messageBody.trim();
    if (normalized.isEmpty) {
      throw StateError('Conversation message body is required');
    }
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/conversation/messages',
      data: <String, Object?>{'message_body': normalized},
    );
    return _teacherConversationProjectionFromResponse(
      response.data,
      label: 'Posted studio classroom conversation message',
    );
  }

  Future<ClassroomConversationProjection> pinTeacherConversationMessage({
    required String classroomId,
    required String messageId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedMessageId = Uri.encodeComponent(messageId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/conversation/messages/$encodedMessageId/pin',
      data: const <String, Object?>{'reason_code': 'teacher_pin'},
    );
    return _teacherConversationProjectionFromResponse(
      response.data,
      label: 'Pinned studio classroom conversation message',
    );
  }

  Future<ClassroomConversationProjection> unpinTeacherConversationMessage({
    required String classroomId,
    required String messageId,
  }) async {
    final encodedClassroomId = Uri.encodeComponent(classroomId.trim());
    final encodedMessageId = Uri.encodeComponent(messageId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/classrooms/$encodedClassroomId/conversation/messages/$encodedMessageId/unpin',
      data: const <String, Object?>{'reason_code': 'teacher_unpin'},
    );
    return _teacherConversationProjectionFromResponse(
      response.data,
      label: 'Unpinned studio classroom conversation message',
    );
  }

  ClassroomConversationProjection _teacherConversationProjectionFromResponse(
    Object? payload, {
    required String label,
  }) {
    final data = _requiredResponseMap(payload, label);
    return ClassroomConversationProjection.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(data['conversation'], '$label.conversation'),
      ),
    );
  }

  Future<CourseFamilyStudio> renameCourseFamily(
    String courseFamilyId, {
    required String name,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'name': name};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.patch<Object?>(
      '/studio/course-families/$courseFamilyId',
      data: body,
    );
    return CourseFamilyStudio.fromResponse(
      response.data,
      label: 'Renamed studio course family',
    );
  }

  Future<void> deleteCourseFamily(String courseFamilyId) async {
    await _client.delete('/studio/course-families/$courseFamilyId');
  }

  Future<CourseStudio> createCourse({
    required String title,
    required String slug,
    required String courseGroupId,
    required bool dripEnabled,
    required int? dripIntervalDays,
    int? priceAmountCents,
    String? coverMediaId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/courses',
      data: <String, Object?>{
        'title': title,
        'slug': slug,
        'course_group_id': courseGroupId,
        'price_amount_cents': priceAmountCents,
        'drip_enabled': dripEnabled,
        'drip_interval_days': dripIntervalDays,
        'cover_media_id': coverMediaId,
      },
    );
    return CourseStudio.fromResponse(
      response.data,
      label: 'Created studio course',
    );
  }

  Future<CourseStudio> fetchCourseMeta(String courseId) async {
    final response = await _client.raw.get<Object?>(
      '/studio/courses/$courseId',
    );
    return CourseStudio.fromResponse(response.data, label: 'Studio course');
  }

  Future<StudioCoursePublicContent> fetchCoursePublicContent(
    String courseId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/studio/courses/$courseId/public',
    );
    return StudioCoursePublicContent.fromResponse(
      response.data,
      label: 'Studio course public content',
    );
  }

  Future<CourseStudio> updateCourse(
    String courseId,
    Map<String, Object?> patch, {
    String? specialOfferDependencyConfirmationHash,
  }) async {
    if (patch.containsKey('course_group_id') ||
        patch.containsKey('group_position')) {
      throw UnsupportedError(
        'Course family cannot change; use the explicit reorder operation for group_position',
      );
    }
    _rejectCourseDripAuthoringPatch(patch);
    _rejectCoursePublicContentPatch(patch);
    final body = Map<String, Object?>.from(patch);
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.patch<Object?>(
      '/studio/courses/$courseId',
      data: body,
    );
    return CourseStudio.fromResponse(
      response.data,
      label: 'Updated studio course',
    );
  }

  Future<StudioCoursePublicContent> upsertCoursePublicContent(
    String courseId, {
    required String description,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'description': description};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.post<Object?>(
      '/studio/courses/$courseId/public',
      data: body,
    );
    return StudioCoursePublicContent.fromResponse(
      response.data,
      label: 'Studio course public content',
    );
  }

  Future<CourseStudio> updateCourseDripAuthoring(
    String courseId,
    Map<String, Object?> payload,
  ) async {
    _validateCourseDripAuthoringPayload(payload);
    final response = await _client.raw.put<Object?>(
      '/studio/courses/$courseId/drip-authoring',
      data: payload,
    );
    return CourseStudio.fromResponse(
      response.data,
      label: 'Updated studio course drip authoring',
    );
  }

  Future<CourseStudio> reorderCourseWithinFamily(
    String courseId, {
    required int groupPosition,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/courses/$courseId/reorder',
      data: <String, Object?>{'group_position': groupPosition},
    );
    return CourseStudio.fromResponse(
      response.data,
      label: 'Reordered studio course',
    );
  }

  Future<CoursePublishResult> publishCourse(String courseId) async {
    final requestId = _nextPublishRequestId();
    try {
      final response = await _client.raw.post<Object?>(
        '/studio/courses/$courseId/publish',
        options: Options(headers: <String, Object?>{'X-Request-ID': requestId}),
      );
      return CoursePublishResult.fromResponse(
        response.data,
        label: 'Course publish result',
      );
    } on DioException catch (error) {
      if (_isPublishNoResponseFailure(error)) {
        throw CoursePublishUncertainException(
          message: coursePublishUncertainMessage,
          error: error,
        );
      }
      rethrow;
    }
  }

  Future<CoursePublishResult> fetchCoursePublishStatus(String courseId) async {
    final response = await _client.raw.get<Object?>(
      '/studio/courses/$courseId/publish-status',
    );
    return CoursePublishResult.fromResponse(
      response.data,
      label: 'Course publish status',
    );
  }

  Future<void> deleteCourse(String courseId) async {
    await _client.delete('/studio/courses/$courseId');
  }

  Future<List<LessonStudio>> listCourseLessons(String courseId) async {
    final response = await _client.raw.get<Object?>(
      '/studio/courses/$courseId/lessons',
    );
    final items = _requiredResponseListField(
      response.data,
      'items',
      'Studio lesson list',
    );
    return items
        .map(
          (item) =>
              LessonStudio.fromResponse(item, label: 'Studio lesson list item'),
        )
        .toList(growable: false);
  }

  Future<LessonStudio> upsertLesson({
    String? id,
    String? createId,
    required String courseId,
    required String lessonTitle,
    required LessonDocument contentDocument,
    int position = 0,
  }) async {
    return _unsupportedRuntime(
      'Blandad lektionsstruktur och lektionsinnehåll stöds inte',
    );
  }

  Future<LessonStudio> createLessonStructure({
    required String courseId,
    required String lessonTitle,
    int position = 0,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{
      'lesson_title': lessonTitle,
      'position': position,
    };
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.post<Object?>(
      '/studio/courses/$courseId/lessons',
      data: body,
    );
    return LessonStudio.fromResponse(
      response.data,
      label: 'Created studio lesson structure',
    );
  }

  Future<LessonStudio> updateLessonStructure(
    String id, {
    required String lessonTitle,
    int position = 0,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{
      'lesson_title': lessonTitle,
      'position': position,
    };
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    final response = await _client.raw.patch<Object?>(
      '/studio/lessons/$id/structure',
      data: body,
    );
    return LessonStudio.fromResponse(
      response.data,
      label: 'Updated studio lesson structure',
    );
  }

  Future<List<StudioLessonExercise>> listLessonExercises(
    String lessonId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/studio/lessons/$lessonId/exercises',
    );
    final items = _requiredResponseListField(
      response.data,
      'items',
      'Studio lesson exercise list',
    );
    return items
        .map(
          (item) => StudioLessonExercise.fromResponse(
            item,
            label: 'Studio lesson exercise list item',
          ),
        )
        .toList(growable: false);
  }

  Future<StudioLessonExercise> createLessonExercise({
    required String lessonId,
    required String exerciseTitle,
    int unlockOffsetDays = 0,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/lessons/$lessonId/exercises',
      data: <String, Object?>{
        'exercise_title': exerciseTitle,
        'unlock_offset_days': unlockOffsetDays,
      },
    );
    return StudioLessonExercise.fromResponse(
      response.data,
      label: 'Created studio lesson exercise',
    );
  }

  Future<StudioLessonExercise> updateLessonExerciseStructure(
    String exerciseId, {
    required String exerciseTitle,
  }) async {
    final response = await _client.raw.patch<Object?>(
      '/studio/exercises/$exerciseId/structure',
      data: <String, Object?>{'exercise_title': exerciseTitle},
    );
    return StudioLessonExercise.fromResponse(
      response.data,
      label: 'Updated studio lesson exercise structure',
    );
  }

  Future<StudioLessonExercise> updateLessonExerciseTiming(
    String exerciseId, {
    required int unlockOffsetDays,
  }) async {
    final response = await _client.raw.patch<Object?>(
      '/studio/exercises/$exerciseId/timing',
      data: <String, Object?>{'unlock_offset_days': unlockOffsetDays},
    );
    return StudioLessonExercise.fromResponse(
      response.data,
      label: 'Updated studio lesson exercise timing',
    );
  }

  Future<List<StudioLessonExercise>> reorderLessonExercises(
    String lessonId,
    List<StudioLessonExercise> orderedExercises,
  ) async {
    final response = await _client.raw.patch<Object?>(
      '/studio/lessons/$lessonId/exercises/reorder',
      data: <String, Object?>{
        'items': [
          for (var index = 0; index < orderedExercises.length; index += 1)
            {'id': orderedExercises[index].id, 'position': index + 1},
        ],
      },
    );
    final items = _requiredResponseListField(
      response.data,
      'items',
      'Studio lesson exercise reorder',
    );
    return items
        .map(
          (item) => StudioLessonExercise.fromResponse(
            item,
            label: 'Studio lesson exercise reorder item',
          ),
        )
        .toList(growable: false);
  }

  Future<void> deleteLessonExercise(String exerciseId) async {
    await retireLessonExercise(exerciseId, reason: _studioRetireReason);
  }

  Future<void> retireLessonExercise(
    String exerciseId, {
    required String reason,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'reason': reason};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    await _client.raw.post<Object?>(
      '/studio/exercises/$exerciseId/retire',
      data: body,
    );
  }

  Future<void> correctionRemoveLessonExercise(
    String exerciseId, {
    required String reason,
  }) async {
    await _client.raw.post<Object?>(
      '/studio/exercises/$exerciseId/correction-remove',
      data: <String, Object?>{'reason': reason},
    );
  }

  Future<StudioLessonContentRead> readLessonContent(String id) async {
    final response = await _traceLessonEditorContentRequest(
      eventBase: 'lesson_content_read',
      endpointCategory: 'lesson_content_read',
      targetType: 'lesson',
      targetId: id,
      request: () => _client.raw.get<Object?>('/studio/lessons/$id/content'),
    );
    return StudioLessonContentRead.fromResponse(
      response.data,
      etag: _requiredEtagHeader(response, 'Studio lesson content read'),
    );
  }

  Future<LessonViewSurface> readLessonViewSurfacePreview(String id) async {
    final response = await _client.raw.get<Object?>(
      '/courses/lessons/$id',
      queryParameters: const <String, Object?>{'preview': true},
    );
    return LessonViewSurface.fromResponse(
      response.data,
      label: 'Lesson view surface preview',
    );
  }

  Future<StudioLessonContentWriteResult> updateLessonContent(
    String id, {
    required LessonDocument contentDocument,
    required String ifMatch,
  }) async {
    final contentToken = ifMatch.trim();
    if (contentToken.isEmpty) {
      throw StateError('Lesson content requires a valid If-Match token');
    }
    final response = await _traceLessonEditorContentRequest(
      eventBase: 'lesson_content_save',
      endpointCategory: 'lesson_content_save',
      targetType: 'lesson',
      targetId: id,
      request: () => _client.raw.patch<Object?>(
        '/studio/lessons/$id/content',
        data: {'content_document': contentDocument.toJson()},
        options: Options(headers: {'If-Match': contentToken}),
      ),
    );
    return StudioLessonContentWriteResult.fromResponse(
      response.data,
      etag: _requiredEtagHeader(response, 'Updated studio lesson content'),
    );
  }

  Future<StudioExerciseContentRead> readExerciseContent(String id) async {
    final response = await _traceLessonEditorContentRequest(
      eventBase: 'exercise_content_read',
      endpointCategory: 'exercise_content_read',
      targetType: 'exercise',
      targetId: id,
      request: () => _client.raw.get<Object?>('/studio/exercises/$id/content'),
    );
    return StudioExerciseContentRead.fromResponse(
      response.data,
      etag: _requiredEtagHeader(response, 'Studio exercise content read'),
    );
  }

  Future<StudioExerciseContentWriteResult> updateExerciseContent(
    String id, {
    required LessonDocument contentDocument,
    required String ifMatch,
  }) async {
    final contentToken = ifMatch.trim();
    if (contentToken.isEmpty) {
      throw StateError('Exercise content requires a valid If-Match token');
    }
    final response = await _traceLessonEditorContentRequest(
      eventBase: 'exercise_content_save',
      endpointCategory: 'exercise_content_save',
      targetType: 'exercise',
      targetId: id,
      request: () => _client.raw.patch<Object?>(
        '/studio/exercises/$id/content',
        data: {'content_document': contentDocument.toJson()},
        options: Options(headers: {'If-Match': contentToken}),
      ),
    );
    return StudioExerciseContentWriteResult.fromResponse(
      response.data,
      etag: _requiredEtagHeader(response, 'Updated studio exercise content'),
    );
  }

  Future<void> deleteLesson(String lessonId) async {
    await retireLesson(lessonId, reason: _studioRetireReason);
  }

  Future<void> retireLesson(
    String lessonId, {
    required String reason,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'reason': reason};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    await _client.raw.post<Object?>(
      '/studio/lessons/$lessonId/retire',
      data: body,
    );
  }

  Future<void> correctionRemoveLesson(
    String lessonId, {
    required String reason,
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'reason': reason};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    await _client.raw.post<Object?>(
      '/studio/lessons/$lessonId/correction-remove',
      data: body,
    );
  }

  Future<List<StudioLessonMediaItem>> listLessonMedia(String lessonId) =>
      _lessonMedia.listLessonMediaPlacements(lessonId);

  Future<StudioLessonMediaPreviewBatch> fetchLessonMediaPreviews(
    List<String> lessonMediaIds,
  ) => _lessonMedia.fetchLessonMediaPreviews(lessonMediaIds);

  Future<List<StudioLessonMediaItem>> fetchLessonMediaPlacements(
    List<String> lessonMediaIds,
  ) => _lessonMedia.fetchLessonMediaPlacements(lessonMediaIds);

  Future<StudioLessonMediaItem> updateLessonMediaDisplayOrientation({
    required String lessonMediaId,
    required LessonVideoDisplayOrientation displayOrientation,
  }) => _lessonMedia.updateLessonMediaDisplayOrientation(
    lessonMediaId: lessonMediaId,
    displayOrientation: displayOrientation,
  );

  Future<MediaPipelineStatus> fetchMediaPipelineStatus(String mediaAssetId) =>
      _lessonMedia.fetchMediaPipelineStatus(mediaAssetId);

  Future<StudioLessonMediaItem> uploadLessonMedia({
    required String lessonId,
    required Uint8List data,
    required String filename,
    required String contentType,
    required String mediaType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) => _lessonMedia.uploadLessonMedia(
    lessonId: lessonId,
    data: data,
    filename: filename,
    contentType: contentType,
    mediaType: mediaType,
    onProgress: onProgress,
    cancelToken: cancelToken,
  );

  Future<List<StudioExerciseMediaItem>> listExerciseMedia(String exerciseId) =>
      _exerciseMedia.listExerciseMedia(exerciseId);

  Future<List<StudioExerciseMediaItem>> fetchExerciseMediaPlacements(
    List<String> exerciseMediaIds,
  ) => _exerciseMedia.fetchExerciseMediaPlacements(exerciseMediaIds);

  Future<StudioExerciseMediaItem> uploadExerciseMedia({
    required String exerciseId,
    required Uint8List data,
    required String filename,
    required String contentType,
    required String mediaType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) => _exerciseMedia.uploadExerciseMedia(
    exerciseId: exerciseId,
    data: data,
    filename: filename,
    contentType: contentType,
    mediaType: mediaType,
    onProgress: onProgress,
    cancelToken: cancelToken,
  );

  Future<void> deleteExerciseMedia(String exerciseMediaId) =>
      _exerciseMedia.deleteExerciseMedia(exerciseMediaId);

  Future<List<StudioExerciseMediaItem>> reorderExerciseMedia(
    String exerciseId,
    List<String> orderedMediaIds,
  ) => _exerciseMedia.reorderExerciseMedia(exerciseId, orderedMediaIds);

  Future<void> deleteLessonMedia(
    String lessonId,
    String lessonMediaId, {
    bool deleteAll = false,
  }) => _lessonMedia.deleteLessonMedia(
    lessonId,
    lessonMediaId,
    deleteAll: deleteAll,
  );

  Future<TeacherProfileMediaPayload> fetchProfileMedia() async {
    return _unsupportedRuntime('Studio profile media');
  }

  Future<HomePlayerLibraryPayload> fetchHomePlayerLibrary() async {
    final response = await _client.raw.get<Object?>(
      '/studio/home-player/library',
    );
    return HomePlayerLibraryPayload.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(response.data, 'Home player library'),
      ),
    );
  }

  Future<HomePlayerUploadItem> uploadHomePlayerUpload({
    required String title,
    required String mediaAssetId,
    bool active = true,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/home-player/uploads',
      data: <String, Object?>{
        'title': title,
        'media_asset_id': mediaAssetId,
        'active': active,
      },
    );
    return HomePlayerUploadItem.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(response.data, 'Created home player upload'),
      ),
    );
  }

  Future<Map<String, Object?>> requestHomePlayerUploadUrl({
    required String filename,
    required String mimeType,
    required int sizeBytes,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/home-player/media-assets/upload-url',
      data: <String, Object?>{
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
      },
    );
    return _requiredResponseMap(response.data, 'Home player upload URL');
  }

  Future<Map<String, Object?>> refreshHomePlayerUploadUrl({
    required String objectPath,
    required String mimeType,
  }) async {
    return _unsupportedRuntime('Home player upload URL refresh');
  }

  Future<HomePlayerUploadItem> createHomePlayerUploadFromStorage({
    required String title,
    required String storagePath,
    required String contentType,
    required int byteSize,
    required String originalName,
    bool active = true,
    String storageBucket = 'course-media',
  }) async {
    return _unsupportedRuntime('Home player storage uploads');
  }

  Future<HomePlayerUploadItem> updateHomePlayerUpload(
    String uploadId, {
    String? title,
    bool? active,
  }) async {
    final patch = <String, Object?>{};
    if (title != null) {
      patch['title'] = title;
    }
    if (active != null) {
      patch['active'] = active;
    }
    final response = await _client.raw.patch<Object?>(
      '/studio/home-player/uploads/$uploadId',
      data: patch,
    );
    return HomePlayerUploadItem.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(response.data, 'Updated home player upload'),
      ),
    );
  }

  Future<void> deleteHomePlayerUpload(String uploadId) async {
    await _client.delete('/studio/home-player/uploads/$uploadId');
  }

  Future<HomePlayerCourseLinkItem> createHomePlayerCourseLink({
    required String lessonMediaId,
    required String title,
    bool enabled = true,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/studio/home-player/course-links',
      data: <String, Object?>{
        'lesson_media_id': lessonMediaId,
        'title': title,
        'enabled': enabled,
      },
    );
    return HomePlayerCourseLinkItem.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(response.data, 'Created home player course link'),
      ),
    );
  }

  Future<HomePlayerCourseLinkItem> updateHomePlayerCourseLink(
    String linkId, {
    bool? enabled,
    String? title,
  }) async {
    final patch = <String, Object?>{};
    if (enabled != null) {
      patch['enabled'] = enabled;
    }
    if (title != null) {
      patch['title'] = title;
    }
    final response = await _client.raw.patch<Object?>(
      '/studio/home-player/course-links/$linkId',
      data: patch,
    );
    return HomePlayerCourseLinkItem.fromJson(
      Map<String, dynamic>.from(
        _requiredResponseMap(response.data, 'Updated home player course link'),
      ),
    );
  }

  Future<void> deleteHomePlayerCourseLink(String linkId) async {
    await _client.delete('/studio/home-player/course-links/$linkId');
  }

  Future<void> reorderLessonMedia(
    String lessonId,
    List<String> orderedMediaIds,
  ) => _lessonMedia.reorderLessonMedia(lessonId, orderedMediaIds);

  Future<void> reorderCourseLessons(
    String courseId,
    List<Map<String, Object?>> orderedLessons, {
    String? specialOfferDependencyConfirmationHash,
  }) async {
    final body = <String, Object?>{'lessons': orderedLessons};
    _attachSpecialOfferDependencyConfirmation(
      body,
      specialOfferDependencyConfirmationHash,
    );
    await _client.patch(
      '/studio/courses/$courseId/lessons/reorder',
      body: body,
    );
  }

  Future<Uint8List> downloadMedia(String mediaId) async {
    return _unsupportedRuntime('Studio media download');
  }
}

class StudioStatus {
  const StudioStatus({required this.isTeacher, required this.hasApplication});

  final bool isTeacher;
  final bool hasApplication;

  factory StudioStatus.fromResponse(Object? payload) {
    final role = StudioRepository._requiredResponseField(
      payload,
      'role',
      'Studio status',
    );
    final hasApplication = StudioRepository._requiredResponseField(
      payload,
      'has_application',
      'Studio status',
    );
    if (role is! String) {
      throw StateError('Studio status field "role" must be a string');
    }
    if (hasApplication is! bool) {
      throw StateError('Studio status field "has_application" must be a bool');
    }
    return StudioStatus(
      isTeacher: role == 'teacher',
      hasApplication: hasApplication,
    );
  }
}
