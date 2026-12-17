import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'pro_operator_models.dart';

class ProOperatorRepository {
  const ProOperatorRepository(this.client);
  final Dio client;

  Future<Object?> _request(
    String method,
    String path, {
    Object? body,
    Map<String, Object?>? query,
  }) async {
    try {
      return (await client.request<Object?>(
        path,
        data: body,
        queryParameters: query,
        options: Options(
          method: method,
          headers: kApiDarkSurfaceReadHeaders,
        ),
      )).data;
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      if (status == 410) throw const ProSurfaceDark();
      final refusal = ProRefusal.fromResponse(error.response?.data, status);
      final commandId = body is Map ? body['command_id'] : null;
      if (commandId is String &&
          (refusal == null || refusal.code == 'pro_processing_unavailable')) {
        throw ProUnknownOutcome(commandId);
      }
      if (refusal != null) throw refusal;
      rethrow;
    }
  }

  Future<SurfaceTextBundle> bootstrap() async {
    final data = await _request('GET', ApiPaths.proPresentationTexts);
    if (data is! Map ||
        data['catalog_id'] != 'pro' ||
        data['text_bundles'] is! List) {
      throw StateError('Invalid pro bootstrap');
    }
    return SurfaceTextBundle.parseRequired(
      data['text_bundles'],
      bundleIds: const {proOperatorBundleId},
    );
  }

  Future<ProQueue> queue({String? cursor}) async => ProQueue.fromResponse(
    await _request(
      'GET',
      ApiPaths.operatorProApplications,
      query: {if (cursor != null) 'cursor': cursor},
    ),
  );

  Future<ProReview> review(String applicationRef) async =>
      ProReview.fromResponse(
        await _request('GET', ApiPaths.operatorProApplication(applicationRef)),
      );

  Future<ProDecisionReceipt> decide(
    ProReview review, {
    required String outcome,
    String? reasonCode,
    String? commandId,
  }) async => ProDecisionReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorProDecisions(review.applicationRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': review.revision,
        'outcome': outcome,
        'reason_code': reasonCode,
      },
    ),
  );

  Future<ProAccount> account(String subjectRef) async =>
      ProAccount.fromResponse(
        await _request('GET', ApiPaths.operatorProAccount(subjectRef)),
      );

  Future<ProDecisionReceipt> suspend(
    ProAccount account, {
    required String reasonCode,
    String? commandId,
  }) async => ProDecisionReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorProSuspensions(account.subjectRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': account.revision,
        'reason_code': reasonCode,
      },
    ),
  );

  Future<ProDecisionReceipt> reinstatement(
    ProAccount account, {
    required String outcome,
    String? commandId,
  }) async => ProDecisionReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorProReinstatementDecisions(account.subjectRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': account.revision,
        'outcome': outcome,
      },
    ),
  );

  Future<ProCommandRead> command(String commandId) async =>
      ProCommandRead.fromResponse(
        await _request('GET', ApiPaths.operatorProCommand(commandId)),
      );

  Future<ProAccountList> accounts({
    String? status,
    String? displayNameQuery,
    String? cursor,
  }) async => ProAccountList.fromResponse(
    await _request(
      'GET',
      ApiPaths.operatorProAccounts,
      query: {
        if (status != null) 'status': status,
        if (displayNameQuery != null && displayNameQuery.trim().isNotEmpty)
          'display_name_query': displayNameQuery.trim(),
        if (cursor != null) 'cursor': cursor,
      },
    ),
  );
}
