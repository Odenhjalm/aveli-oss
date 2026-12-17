import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'connect_account_models.dart';

class ConnectAccountRepository {
  const ConnectAccountRepository(this.client);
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
        options: Options(method: method, headers: kApiDarkSurfaceReadHeaders),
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

  Map<String, Object?> _command(
    String context,
    String contextRef,
    String? commandId,
  ) => {
    'command_id': commandId ?? const Uuid().v4(),
    'context': context,
    'context_ref': contextRef,
  };

  Future<SurfaceTextBundle> bootstrap() async {
    final data = await _request('GET', ApiPaths.connectAccountTexts);
    if (data is! Map ||
        data['catalog_id'] != 'connect' ||
        data['text_bundles'] is! List) {
      throw StateError('Invalid connect bootstrap');
    }
    return SurfaceTextBundle.parseRequired(
      data['text_bundles'],
      bundleIds: const {connectMemberBundleId},
    );
  }

  Future<(ConnectAccountStep?, SurfaceTextBundle)> step({
    required String context,
    required String contextRef,
  }) async {
    final envelope = connectMap(
      await _request(
        'GET',
        ApiPaths.connectAccountMe,
        query: {'context': context, 'context_ref': contextRef},
      ),
    );
    final step = connectAccountFromPro(envelope['data']);
    return (step, connectMemberTexts(envelope));
  }

  Future<ConnectAccountStep> prepareAccount({
    required String context,
    required String contextRef,
    required String commandId,
  }) async => ConnectAccountStep.fromResponse(
    connectMap(
      await _request(
        'POST',
        ApiPaths.connectTeacherRequests,
        body: _command(context, contextRef, commandId),
      ),
    )['data'],
  );

  Future<ConnectOnboardingLinkIssued> issueOnboardingLink({
    required String context,
    required String contextRef,
    String? commandId,
  }) async => ConnectOnboardingLinkIssued.fromResponse(
    connectMap(
      await _request(
        'POST',
        ApiPaths.connectAccountOnboardingLinks,
        body: _command(context, contextRef, commandId),
      ),
    )['data'],
  );

  Future<ConnectAccountStep> refreshStatus({
    required String context,
    required String contextRef,
    String? commandId,
  }) async => ConnectAccountStep.fromResponse(
    connectMap(
      await _request(
        'POST',
        ApiPaths.connectAccountStatusRefreshes,
        body: _command(context, contextRef, commandId),
      ),
    )['data'],
  );

  Future<ConnectAccountStep> requestClosure({
    required String context,
    required String contextRef,
    String? commandId,
  }) async => ConnectAccountStep.fromResponse(
    connectMap(
      await _request(
        'POST',
        ApiPaths.connectAccountClosureRequests,
        body: _command(context, contextRef, commandId),
      ),
    )['data'],
  );

  Future<ConnectAccountStep> withdrawClosureRequest({
    required String context,
    required String contextRef,
    String? commandId,
  }) async => ConnectAccountStep.fromResponse(
    connectMap(
      await _request(
        'POST',
        ApiPaths.connectAccountClosureRequestWithdrawals,
        body: _command(context, contextRef, commandId),
      ),
    )['data'],
  );

  Future<ConnectCommandRead> command(String commandId) async =>
      ConnectCommandRead.fromResponse(
        connectMap(
          await _request('GET', ApiPaths.connectAccountCommand(commandId)),
        )['data'],
      );
}
