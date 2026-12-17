import 'package:uuid/uuid.dart';
import 'package:dio/dio.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'operator_assessment_models.dart';

class OperatorCommandRefused implements Exception {
  const OperatorCommandRefused(this.refusal);
  final SurfaceRefusal refusal;
}

class OperatorAssessmentRepository {
  const OperatorAssessmentRepository(this.client);
  final ApiClient client;
  Future<Object?> _request(
    String method,
    String path, {
    Object? body,
    Map<String, Object?>? query,
  }) async {
    try {
      return (await client.raw.request<Object?>(
        path,
        data: body,
        queryParameters: query,
        options: Options(method: method),
      )).data;
    } on DioException catch (error) {
      final data = error.response?.data;
      if (data is Map && data['detail'] is Map) {
        SurfaceRefusal? refusal;
        try {
          refusal = SurfaceRefusal.fromResponse(data['detail']);
        } on StateError {
          /* Neutral bootstrap recovery. */
        }
        if (refusal != null) throw OperatorCommandRefused(refusal);
      }
      rethrow;
    }
  }

  Future<OperatorInventory> inventory({String q = '', String? after}) async =>
      OperatorInventory.fromResponse(
        await _request(
          'GET',
          ApiPaths.operatorAssessments,
          query: {
            if (q.trim().isNotEmpty) 'q': q.trim(),
            if (after != null) 'after': after,
          },
        ),
      );
  Future<OperatorReview> review(String assessmentId, int version) async =>
      OperatorReview.fromResponse(
        await _request(
          'GET',
          ApiPaths.operatorAssessmentVersion(assessmentId, version),
        ),
      );
  Future<String> approve(OperatorReview review, Set<String> read) async =>
      _status(
        await _request(
          'POST',
          ApiPaths.operatorAssessmentVersionApprove(
            review.assessmentId,
            review.version.number,
          ),
          body: review.approvalRequest(read, commandId: const Uuid().v4()),
        ),
      );
  Future<String> returnReview(OperatorReview review, String reason) async =>
      _status(
        await _request(
          'POST',
          ApiPaths.operatorAssessmentReviewReturn(
            review.assessmentId,
            review.review!.submissionId!,
          ),
          body: {
            ...review.review!.command(const Uuid().v4()),
            'reason': reason,
          },
        ),
      );
  Future<String> approveTitle(OperatorDefinition definition) async => _status(
    await _request(
      'POST',
      ApiPaths.operatorCredentialTitleApprove(definition.familyId),
      body: definition.approvalRequest,
    ),
  );
  Future<OperatorBank> bank() async => OperatorBank.fromResponse(
    await _request('GET', ApiPaths.operatorAveliDraftQuestions),
  );
  Future<OperatorBank> saveBank(List<OperatorBankQuestion> questions) async =>
      OperatorBank.fromResponse(
        await _request(
          'PUT',
          ApiPaths.operatorAveliDraftQuestions,
          body: {'questions': questions.map((q) => q.toRequest()).toList()},
        ),
      );
  Future<String> publishBank() async =>
      _status(await _request('POST', ApiPaths.operatorAveliPublish));
  String _status(Object? value) => SurfacePresentation.fromResponse(
    operatorMap(value)['presentation'],
    requiredFields: const {'status'},
  ).text('status');
}
