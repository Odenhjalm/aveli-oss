import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show assessmentIdentityMatches;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';

class StudioPublicationRefused implements Exception {
  const StudioPublicationRefused({
    required this.reasons,
    required this.details,
  });

  final List<String> reasons;
  final List<SurfaceRefusal> details;

  static StudioPublicationRefused? fromError(Object error) {
    if (error is! DioException || error.response?.statusCode != 409) {
      return null;
    }
    final data = error.response?.data;
    if (data is! Map) {
      return null;
    }
    final detail = data['detail'];
    if (detail is! Map || detail['code'] != 'publication_refused') {
      return null;
    }
    final reasons = detail['reasons'];
    if (reasons is! List) {
      return null;
    }
    final rawDetails = detail['publication_refusal_details'];
    if (rawDetails is! List || reasons.any((item) => item is! String)) {
      return null;
    }
    try {
      final details = rawDetails
          .map(SurfaceRefusal.fromResponse)
          .toList(growable: false);
      if (details.isEmpty ||
          reasons.any((code) => !details.any((item) => item.code == code))) {
        return null;
      }
      return StudioPublicationRefused(
        reasons: List<String>.unmodifiable(reasons.cast<String>()),
        details: List<SurfaceRefusal>.unmodifiable(details),
      );
    } on StateError {
      return null;
    }
  }

  @override
  String toString() => 'StudioPublicationRefused(${reasons.join(', ')})';
}

abstract final class StudioAssessmentRefusalCodes {
  static const String courseNotDiplomaStep = 'course_not_diploma_step';
  static const String familyAssessmentMissing = 'family_assessment_missing';
  static const String placementInvalid = 'placement_invalid';
  static const String nothingToFill = 'nothing_to_fill';
  static const String generationInProgress = 'generation_in_progress';
  static const String generationRunNotFound = 'generation_run_not_found';

  static const String assessmentNotFound = 'assessment_not_found';
  static const String assessmentPublished = 'assessment_published';
  static const String assessmentHasAttempts = 'assessment_has_attempts';
  static const String noPublishedVersion = 'no_published_version';
  static const String draftExists = 'draft_exists';

  static const String familyNotDiplomaEligible = 'family_not_diploma_eligible';
  static const String drawLocked = 'draw_locked';
  static const String drawOutOfLaw = 'draw_out_of_law';
  static const String placementImmutable = 'placement_immutable';
  static const String noDraft = 'no_draft';
  static const String courseNotFound = 'course_not_found';

  static const String subtestMissing = 'subtest_missing';
  static const String signatureLocked = 'signature_locked';
}

class StudioAssessmentRefusal implements Exception {
  const StudioAssessmentRefusal({
    required this.code,
    required this.detail,
    required this.message,
    this.statusCode,
  });

  final String code;
  final Map<String, Object?> detail;
  final String message;
  final int? statusCode;

  bool get rejectsQuestionWrite => _definitiveQuestionWriteRefusal(statusCode);

  Map<String, Object?> get facts {
    final raw = detail['facts'];
    if (raw is! Map) {
      return const <String, Object?>{};
    }
    return Map<String, Object?>.unmodifiable(Map<String, Object?>.from(raw));
  }

  StudioDrawLockReason? get drawLockReason {
    if (code != StudioAssessmentRefusalCodes.drawLocked) {
      return null;
    }
    final reason = facts['reason'];
    for (final candidate in StudioDrawLockReason.values) {
      if (candidate.wire == reason) {
        return candidate;
      }
    }
    return null;
  }

  static StudioAssessmentRefusal? fromError(Object error) {
    if (error is! DioException) {
      return null;
    }
    final status = error.response?.statusCode;
    if (status == null || status < 400 || status > 599) {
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
    if (code is! String || code.isEmpty || code == 'publication_refused') {
      return null;
    }
    try {
      final refusal = SurfaceRefusal.fromResponse(detail);
      return StudioAssessmentRefusal(
        code: code,
        message: refusal.message,
        statusCode: status,
        detail: Map<String, Object?>.unmodifiable(
          Map<String, Object?>.from(detail),
        ),
      );
    } on StateError {
      return null;
    }
  }

  @override
  String toString() => 'StudioAssessmentRefusal(code: $code)';
}

bool _definitiveQuestionWriteRefusal(int? status) =>
    status != null && status >= 400 && status < 500 && status != 408;

bool studioQuestionWriteNeedsReadback(Object error) {
  if (error is StudioAssessmentRefusal) return !error.rejectsQuestionWrite;
  final original = error is AppFailure ? error.original : error;
  return original is! DioException ||
      !_definitiveQuestionWriteRefusal(original.response?.statusCode);
}

class StudioAssessmentsRepository {
  StudioAssessmentsRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  StudioDraftQuestion _questionAcknowledgement(Object? payload) {
    if (payload is! Map) throw StateError('Invalid question acknowledgement');
    SurfacePresentation.fromResponse(
      payload['presentation'],
      requiredFields: const {'status'},
    );
    return StudioDraftQuestion.fromResponse(payload);
  }

  Object _failure(Object error, StackTrace stackTrace) {
    return StudioPublicationRefused.fromError(error) ??
        StudioAssessmentRefusal.fromError(error) ??
        AppFailure.from(error, stackTrace);
  }

  Future<StudioDiplomaOverview> fetchDiplomaOverview(String familyId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioDiplomaOverview(familyId),
      );
      return StudioDiplomaOverview.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioCourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioCourseAssessments(courseId),
      );
      return StudioCourseAssessmentsPayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioGenerationRunReceipt> requestGenerationRun(
    String courseId,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioCourseAssessmentGenerationRuns(courseId),
      );
      return StudioGenerationRunReceipt.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioAssessmentStepReceipt> requestAssessmentStep(
    String courseId, {
    String? assessmentId,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioCourseAssessmentStep(courseId),
        data: StudioAssessmentStepRequest(assessmentId: assessmentId).toJson(),
      );
      return StudioAssessmentStepReceipt.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioGenerationRun> fetchGenerationRun(String runId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioAssessmentGenerationRun(runId),
      );
      return StudioGenerationRun.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioAssessmentPutResult> putAssessment(
    String assessmentId,
    StudioAssessmentPutRequest request,
  ) async {
    try {
      final response = await _client.raw.put<Object?>(
        ApiPaths.studioAssessment(assessmentId),
        data: request.toJson(),
      );
      return StudioAssessmentPutResult.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<void> deleteAssessment(String assessmentId) async {
    try {
      await _client.raw.delete<Object?>(
        ApiPaths.studioAssessment(assessmentId),
      );
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftBankPayload> createAssessmentVersion(
    String assessmentId,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioAssessmentVersions(assessmentId),
      );
      final data = response.data;
      if (data is! Map) {
        throw StateError('Invalid payload for versions');
      }
      SurfacePresentation.fromResponse(
        data['presentation'],
        requiredFields: const {'status'},
      );
      return StudioDraftBankPayload.fromResponse(data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftBankPayload> fetchDraftQuestions(
    String assessmentId, {
    String? courseId,
  }) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioAssessmentDraftQuestions(assessmentId),
        queryParameters: courseId == null
            ? null
            : <String, Object?>{'course_id': courseId},
      );
      return StudioDraftBankPayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftQuestionEditorState> fetchQuestionEditorState(
    String assessmentId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioAssessmentDraftQuestions(assessmentId),
        queryParameters: const {'response_mode': 'authoring'},
      );
      final current = StudioDraftQuestionEditorState.fromResponse(
        response.data,
      );
      if (!assessmentIdentityMatches(current.assessmentId, assessmentId) ||
          current.questions.any(
            (question) => !assessmentIdentityMatches(
              question.versionId,
              current.version.id,
            ),
          )) {
        throw StateError('Question editor state does not match its draft');
      }
      return current;
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftBankPayload> putDraftQuestions(
    String assessmentId,
    List<StudioDraftQuestionInput> questions,
  ) async {
    try {
      final path = ApiPaths.studioAssessmentDraftQuestions(assessmentId);
      final headers = await _client.authenticatedHeadersFor(
        path,
        method: 'PUT',
      );
      final response = await _client.raw.put<Object?>(
        path,
        data: <String, Object?>{
          'questions': [for (final question in questions) question.toJson()],
        },
        options: Options(headers: headers),
      );
      return StudioDraftBankPayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftQuestionsSaveReceipt> saveDraftQuestions(
    String assessmentId,
    List<StudioDraftQuestionInput> questions, {
    required String expectedVersionId,
  }) async {
    try {
      final path = ApiPaths.studioAssessmentDraftQuestions(assessmentId);
      final headers = await _client.authenticatedHeadersFor(
        path,
        method: 'PUT',
      );
      final response = await _client.raw.put<Object?>(
        path,
        queryParameters: const {'response_mode': 'saved_questions'},
        data: <String, Object?>{
          'expected_version_id': expectedVersionId,
          'questions': [for (final question in questions) question.toJson()],
        },
        options: Options(headers: headers),
      );
      final receipt = StudioDraftQuestionsSaveReceipt.fromResponse(
        response.data,
      );
      if (!assessmentIdentityMatches(receipt.assessmentId, assessmentId) ||
          !assessmentIdentityMatches(receipt.version.id, expectedVersionId) ||
          receipt.questions.length != questions.length) {
        throw StateError(
          'Question save acknowledgement does not match its draft',
        );
      }
      for (var i = 0; i < questions.length; i++) {
        final expectedId = questions[i].id ?? questions[i].creationId;
        final saved = receipt.questions[i];
        if (!assessmentIdentityMatches(saved.versionId, expectedVersionId) ||
            (expectedId != null &&
                !assessmentIdentityMatches(saved.id, expectedId))) {
          throw StateError(
            'Question save acknowledgement does not match its question',
          );
        }
      }
      return receipt;
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftQuestion> editDraftQuestion(
    String assessmentId,
    String questionId,
    StudioQuestionEditRequest edit, {
    String? expectedVersionId,
  }) async {
    try {
      final path = ApiPaths.studioAssessmentDraftQuestion(
        assessmentId,
        questionId,
      );
      final headers = await _client.authenticatedHeadersFor(
        path,
        method: 'PUT',
      );
      final response = await _client.raw.put<Object?>(
        path,
        data: edit.toJson(),
        options: Options(headers: headers),
      );
      final saved = _questionAcknowledgement(response.data);
      if (!assessmentIdentityMatches(saved.id, questionId) ||
          (expectedVersionId != null &&
              !assessmentIdentityMatches(saved.versionId, expectedVersionId))) {
        throw StateError(
          'Question edit acknowledgement does not match its question or draft',
        );
      }
      return saved;
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftQuestion> approveDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioAssessmentDraftQuestionApprove(assessmentId, questionId),
      );
      return _questionAcknowledgement(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<void> rejectDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    try {
      await _client.raw.post<Object?>(
        ApiPaths.studioAssessmentDraftQuestionReject(assessmentId, questionId),
      );
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioDraftQuestion> regenerateDraftQuestion(
    String assessmentId,
    String questionId,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioAssessmentDraftQuestionRegenerate(
          assessmentId,
          questionId,
        ),
      );
      return _questionAcknowledgement(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<AssessmentReviewState> requestReview(
    String assessmentId, {
    required AssessmentReviewState review,
    required String commandId,
  }) => _reviewCommand(
    ApiPaths.studioAssessmentReviewSubmit(assessmentId),
    review.command(commandId),
  );

  Future<AssessmentReviewState> withdrawReview(
    String assessmentId, {
    required AssessmentReviewState review,
    required String commandId,
  }) => _reviewCommand(
    ApiPaths.studioAssessmentReviewWithdraw(assessmentId, review.submissionId!),
    review.command(commandId),
  );

  Future<AssessmentReviewState> _reviewCommand(
    String path,
    Map<String, Object?> body,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(path, data: body);
      if (response.data is! Map) {
        throw StateError('Invalid review acknowledgement');
      }
      return AssessmentReviewState.fromResponse(
        (response.data as Map)['review'],
      );
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioAssessmentVersion> publishAssessment(
    String assessmentId, {
    AssessmentReviewState? review,
    String? commandId,
  }) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.studioAssessmentPublish(assessmentId),
        data: review?.publishCommand(commandId!),
      );
      final data = response.data;
      if (data is! Map) {
        throw StateError('Invalid payload for publish');
      }
      final status = SurfacePresentation.fromResponse(
        data['presentation'],
        requiredFields: const {'status'},
      );
      final version = data['version'];
      if (version is! Map) throw StateError('Invalid published version');
      return StudioAssessmentVersion.fromResponse(<String, Object?>{
        ...Map<String, Object?>.from(version),
        'presentation': <String, Object?>{'status': status.text('status')},
      });
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioCredentialDefinitionPayload> putCredentialDefinition(
    String courseFamilyId,
    StudioCredentialDefinitionPutRequest request,
  ) async {
    try {
      final response = await _client.raw.put<Object?>(
        ApiPaths.studioCourseFamilyCredentialDefinition(courseFamilyId),
        data: request.toJson(),
      );
      return StudioCredentialDefinitionPayload.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }

  Future<StudioCredentialResults> fetchCredentialResults(
    String courseFamilyId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.studioCourseFamilyCredentialResults(courseFamilyId),
      );
      return StudioCredentialResults.fromResponse(response.data);
    } catch (error, stackTrace) {
      throw _failure(error, stackTrace);
    }
  }
}
