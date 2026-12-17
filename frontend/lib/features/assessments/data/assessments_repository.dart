import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';

class AssessmentRefusal implements Exception {
  const AssessmentRefusal({
    required this.code,
    required this.statusCode,
    required this.detail,
    required this.message,
  });

  final String code;
  final int statusCode;
  final Map<String, Object?> detail;
  final String message;

  static AssessmentRefusal? fromError(Object error) {
    if (error is! DioException) {
      return null;
    }
    final status = error.response?.statusCode;
    if (!const {403, 404, 409, 410, 422}.contains(status)) {
      return null;
    }
    final data = error.response?.data;
    if (data is! Map) {
      return null;
    }
    final detail = data['detail'];
    if (detail is! Map) {
      return null;
    }
    final code = detail['code'];
    if (code is! String || code.isEmpty) {
      return null;
    }
    if (detail['read_state'] == 'recovery') {
      final recovery = detail['recovery'];
      final presentation = recovery is Map ? recovery['presentation'] : null;
      final body = presentation is Map ? presentation['body'] : null;
      return AssessmentRefusal(
        code: code,
        statusCode: status!,
        message: body is String ? body : '',
        detail: Map<String, Object?>.unmodifiable(
          Map<String, Object?>.from(detail),
        ),
      );
    }
    final refusal = SurfaceRefusal.fromResponse(detail);
    return AssessmentRefusal(
      code: refusal.code,
      statusCode: status!,
      message: refusal.message,
      detail: Map<String, Object?>.unmodifiable(
        Map<String, Object?>.from(detail),
      ),
    );
  }

  @override
  String toString() => 'AssessmentRefusal(code: $code, status: $statusCode)';
}

class AssessmentsRepository {
  AssessmentsRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<FamilyAttemptLifecycle> startFamilyAttempt(
    FamilyAttemptStartCommand command,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttempts(command.assessmentId),
        data: command.toJson(),
      );
      final result = FamilyAttemptLifecycle.fromResponse(response.data);
      if (!assessmentIdentityMatches(
            result.attempt.assessmentId,
            command.assessmentId,
          ) ||
          !assessmentIdentityMatches(result.command?.id, command.commandId) ||
          result.command?.action != 'start') {
        throw StateError('Start response differs from its command');
      }
      return result;
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<FamilyAttemptLifecycle> fetchFamilyAttempt(String attemptId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.assessmentAttempt(attemptId),
      );
      return _familyAttempt(response.data, attemptId);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<FamilyAttemptOverview> fetchFamilyAttemptState(
    String courseFamilyId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.courseFamilyAttemptState(courseFamilyId),
      );
      final result = FamilyAttemptOverview.fromResponse(response.data);
      if (!assessmentIdentityMatches(result.courseFamilyId, courseFamilyId)) {
        throw StateError('Overview family mismatch');
      }
      return result;
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<FamilyAttemptLifecycle> submitFamilyAttempt(
    String attemptId, {
    required Map<String, List<int>> answers,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttemptSubmit(attemptId),
        data: AssessmentAttemptSubmitRequest(answers: answers).toJson(),
      );
      return _familyAttempt(response.data, attemptId);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<FamilyAttemptLifecycle> cancelFamilyAttempt(
    String attemptId, {
    required String commandId,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttemptCancel(attemptId),
        data: {'command_id': commandId},
      );
      final result = _familyAttempt(response.data, attemptId);
      if (!assessmentIdentityMatches(result.command?.id, commandId) ||
          result.command?.action != 'cancel') {
        throw StateError('Cancel response differs from its command');
      }
      return result;
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  FamilyAttemptLifecycle _familyAttempt(Object? raw, String expectedId) {
    final result = FamilyAttemptLifecycle.fromResponse(raw);
    if (!assessmentIdentityMatches(result.attempt.id, expectedId)) {
      throw StateError('Attempt response identity mismatch');
    }
    return result;
  }

  Future<AssessmentContext> fetchContext(String assessmentId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.assessmentContext(assessmentId),
      );
      final result = AssessmentContext.fromResponse(response.data);
      if (result.assessmentId != assessmentId) {
        throw StateError('Assessment context is for another placement');
      }
      return result;
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.courseAssessments(courseId),
        options: Options(extra: {kApiHandleForbiddenLocallyExtraKey: true}),
      );
      return CourseAssessmentsPayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.courseFamilyDiplomaGate(courseFamilyId),
        options: Options(extra: {kApiHandleForbiddenLocallyExtraKey: true}),
      );
      return DiplomaGatePayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<AssessmentAttemptStart> startAttempt(
    String assessmentId, {
    int? conductTextVersion,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttempts(assessmentId),
        data: AssessmentAttemptStartRequest(
          conductTextVersion: conductTextVersion,
        ).toJson(),
      );
      return AssessmentAttemptStart.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<AssessmentResult> submitAttempt(
    String attemptId, {
    required Map<String, List<int>> answers,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttemptSubmit(attemptId),
        data: AssessmentAttemptSubmitRequest(answers: answers).toJson(),
      );
      return AssessmentResult.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<AssessmentResult> fetchAttemptResult(String attemptId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.assessmentAttempt(attemptId),
      );
      return AssessmentResult.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<EvidenceRecovery> fetchQualificationRecovery(String attemptId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.assessmentAttemptQualificationRecovery(attemptId),
      );
      return EvidenceRecovery.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<EvidenceRecovery> requestQualificationRecovery(
    String attemptId, {
    required String commandId,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.assessmentAttemptQualificationRecovery(attemptId),
        data: {'command_id': commandId},
      );
      return EvidenceRecovery.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw AssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }
}
