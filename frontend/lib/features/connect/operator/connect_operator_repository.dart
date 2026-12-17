import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'connect_operator_models.dart';

class ConnectOperatorRepository {
  const ConnectOperatorRepository(this.client);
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
      if (status == 410) throw const ConnectSurfaceDark();
      final refusal = ConnectRefusal.fromResponse(error.response?.data, status);
      if ((status == 401 || status == 403) && refusal == null) {
        rethrow;
      }
      final commandId = body is Map ? body['command_id'] : null;
      if (commandId is String &&
          (refusal == null ||
              refusal.code == 'connect_processing_unavailable')) {
        throw ConnectUnknownOutcome(commandId);
      }
      if (refusal != null) throw refusal;
      rethrow;
    }
  }

  Future<String> navigationLabel() async {
    final response = opMap(await _request('GET', ApiPaths.operatorConnectAccounts,
        query: const {'view': 'navigation'}));
    final data = opMap(response['data']);
    if (data.length != 1) throw StateError('Invalid Connect navigation');
    return opString(data['navigation_label']);
  }

  Future<ConnectOperatorList> list({
    String? queue,
    String? name,
    String? cursor,
  }) async => ConnectOperatorList.fromResponse(
    await _request(
      'GET',
      ApiPaths.operatorConnectAccounts,
      query: {
        if (queue != null) 'queue': queue,
        if (name != null && name.trim().isNotEmpty) 'name': name.trim(),
        if (cursor != null) 'cursor': cursor,
      },
    ),
  );

  Future<ConnectOperatorAccount> account(String subjectRef) async =>
      ConnectOperatorAccount.fromResponse(
        await _request('GET', ApiPaths.operatorConnectAccount(subjectRef)),
      );

  Future<ConnectOperatorReceipt> resumeCreation(
    ConnectOperatorAccount account, {
    String? commandId,
  }) async => ConnectOperatorReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorConnectCreationResumptions(account.subjectRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': account.revision,
      },
    ),
  );

  Future<ConnectOperatorReceipt> review(
    ConnectOperatorAccount account, {
    required String outcome,
    String? commandId,
  }) async => ConnectOperatorReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorConnectReviews(account.subjectRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': account.revision,
        'outcome': outcome,
      },
    ),
  );

  Future<ConnectOperatorReceipt> closureDecision(
    ConnectOperatorAccount account, {
    required String outcome,
    String? commandId,
  }) async => ConnectOperatorReceipt.fromResponse(
    await _request(
      'POST',
      ApiPaths.operatorConnectClosureDecisions(account.subjectRef),
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'expected_revision': account.revision,
        'outcome': outcome,
      },
    ),
  );

  Future<ConnectOperatorCommandRead> command(String commandId) async =>
      ConnectOperatorCommandRead.fromResponse(
        await _request('GET', ApiPaths.operatorConnectCommand(commandId)),
      );
}
