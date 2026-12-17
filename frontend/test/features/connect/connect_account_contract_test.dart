import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/connect/member/connect_account_models.dart';
import 'package:aveli/features/connect/member/connect_account_repository.dart';

final _fixture =
    jsonDecode(File('test/fixtures/dpp_p04_connect.json').readAsStringSync())
        as Map<String, dynamic>;

Map<String, Object?> envelope(String key) => {
  'data': jsonDecode(jsonEncode(_fixture[key])),
  'text_bundles': [jsonDecode(jsonEncode(_fixture['member_bundle']))],
};

typedef Reply = FutureOr<(Object?, int)> Function(RequestOptions request);

class Harness {
  Harness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          final (body, status) = await reply(request);
          if (status == 0) {
            handler.reject(
              DioException(
                requestOptions: request,
                type: DioExceptionType.connectionError,
              ),
            );
            return;
          }
          final response = Response<Object?>(
            requestOptions: request,
            data: body,
            statusCode: status,
          );
          if (status >= 400) {
            handler.reject(
              DioException(
                requestOptions: request,
                response: response,
                type: DioExceptionType.badResponse,
              ),
            );
          } else {
            handler.resolve(response);
          }
        },
      ),
    );
  }
  final Reply reply;
  final Dio dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
}

(Object?, int) refusal(String code, String message, int status) => (
  {
    'detail': {'code': code, 'facts': <String, Object?>{}, 'message': message},
  },
  status,
);

void main() {
  test('Pending rows carry ids, never a wording; delivered rows are finished', () {
    final step = ConnectAccountStep.fromResponse(_fixture['step_onboarding_required']);
    expect(step.status, 'onboarding_required');
    expect(step.presentation.title, 'Ditt konto hos Stripe');
    expect(step.presentation.body, isNull);
    expect(step.presentation.pending, isTrue);
    expect(
      step.presentation.pendingIdFor('body'),
      'connect.status.onboarding_required.body',
    );
    expect(step.observed?.valueDisplay, '2 november 2026 15:40');
    final onboarding = step.action('open_onboarding')!;
    expect(onboarding.renderable, isTrue);
    expect(onboarding.presentation.label, 'Fortsätt till Stripe');
    expect(onboarding.target.context, 'diploma_view');
    final closure = step.action('request_closure')!;
    expect(closure.renderable, isFalse, reason: 'no label delivered yet');
    expect(closure.presentation.pendingIdFor('confirmation'), 'connect.confirm.request_closure');
    final requested = ConnectAccountStep.fromResponse(_fixture['step_closure_requested']);
    expect(requested.notices.single.body, isNull);
    expect(requested.notices.single.pendingIdFor('body'), 'connect.notice.closure_requested');
    expect(requested.action('open_onboarding'), isNull);
    expect(requested.action('withdraw_closure_request')!.renderable, isFalse);
  });

  test('Closed parsing refuses invented text, raw enums and forbidden fields', () {
    final base = jsonDecode(jsonEncode(_fixture['step_creating'])) as Map<String, dynamic>;
    expect(() => ConnectAccountStep.fromResponse(base), returnsNormally);
    for (final (mutate, name)
        in <(void Function(Map<String, dynamic>), String)>[
          ((d) => (d['presentation'] as Map)['body'] = null, 'null body without id'),
          ((d) => (d['presentation'] as Map)['body'] = 'Hej {name}', 'template'),
          ((d) => d['status'] = 'paused', 'raw enum'),
          ((d) => d['url'] = 'https://x', 'url field'),
          ((d) => d['provider_account_id'] = 'acct_x', 'provider identity'),
          ((d) => (d['actions'] as List).add({'kind': 'pause', 'target': {}, 'presentation': {'label': 'x'}}), 'unknown action'),
          ((d) => ((d['actions'] as List)[0] as Map)['target'] = {'context': 'diploma_view', 'context_ref': 'x'}, 'refresh with target'),
          ((d) => d['extra'] = 1, 'extra field'),
        ]) {
      final data = jsonDecode(jsonEncode(_fixture['step_creating'])) as Map<String, dynamic>;
      mutate(data);
      expect(() => ConnectAccountStep.fromResponse(data), throwsStateError, reason: name);
    }
    final pendingAndDelivered = jsonDecode(jsonEncode(_fixture['step_onboarding_required'])) as Map<String, dynamic>;
    (pendingAndDelivered['presentation'] as Map)['body'] = 'Påhittad text';
    expect(() => ConnectAccountStep.fromResponse(pendingAndDelivered), throwsStateError);
  });

  test('The read-failure projection carries no actions and keeps the status', () {
    final error = ConnectAccountStep.fromResponse(_fixture['step_error']);
    expect(error.hasActions, isFalse);
    expect(error.observed, isNull);
    expect(error.status, 'unknown');
    expect(connectAccountFromPro(null), isNull);
    expect(connectAccountFromPro(_fixture['step_error'])!.status, 'unknown');
  });

  test('The iOS client rule drops only the offered onboarding link', () {
    final step = ConnectAccountStep.fromResponse(_fixture['step_onboarding_required']);
    final webOnly = step.withoutExternalLink();
    expect(webOnly.webOnly, isTrue);
    expect(webOnly.action('open_onboarding'), isNull);
    expect(webOnly.action('request_closure'), isNotNull);
    final creating = ConnectAccountStep.fromResponse(_fixture['step_creating']);
    expect(identical(creating.withoutExternalLink(), creating), isTrue);
    expect(creating.withoutExternalLink().webOnly, isFalse);
  });

  test('The link is handed over exactly once and never re-read', () {
    final issued = ConnectOnboardingLinkIssued.fromResponse(_fixture['link_issued']);
    expect(issued.takeUrl(), startsWith('https://'));
    expect(issued.takeUrl(), isNull);
    expect(issued.toString(), isNot(contains('stripe.example')));
    expect(() => ConnectOnboardingLinkIssued.fromResponse({'url': 'http://x', 'presentation': {'body': 'x'}}), throwsStateError);
    final read = ConnectCommandRead.fromResponse(_fixture['command_link']);
    expect(read.kind, 'link_issued');
    expect(read.step, isNull);
    expect(
      () => ConnectCommandRead.fromResponse({
        ...(_fixture['command_link'] as Map<String, dynamic>),
        'result': {'kind': 'link_issued', 'url': 'https://x'},
      }),
      throwsStateError,
    );
  });

  test('Transport: dark 410, refusals, unknown outcome keeps the command id', () async {
    final h = Harness((r) {
      if (r.path == '/connect-account/me') return (null, 410);
      if (r.path == '/connect-account/onboarding-links') {
        final body = r.data as Map;
        if (body['command_id'] == 'retry-me') return (null, 0);
        if (body['command_id'] == 'busy') return refusal('connect_processing_unavailable', 'Det går inte att bekräfta.', 503);
        if (body['command_id'] == 'entry-401') return (null, 401);
        return ({'data': _fixture['link_issued'], 'text_bundles': [_fixture['member_bundle']]}, 201);
      }
      if (r.path == '/connect-account/status-refreshes') {
        return refusal('connect_not_offered', 'Det här steget är inte öppet för ditt konto just nu.', 409);
      }
      return (null, 404);
    });
    final repo = ConnectAccountRepository(h.dio);
    expect(() => repo.step(context: 'diploma_view', contextRef: 'x'), throwsA(isA<ConnectSurfaceDark>()));
    final issued = await repo.issueOnboardingLink(context: 'diploma_view', contextRef: 'x', commandId: 'cmd-1');
    expect(issued.takeUrl(), isNotNull);
    expect((h.requests.last.data as Map)['command_id'], 'cmd-1');
    expect((h.requests.last.data as Map).containsKey('return_url'), isFalse);
    expect(h.requests.last.headers['Cache-Control'], 'no-cache, no-store');
    await expectLater(
      () => repo.issueOnboardingLink(context: 'diploma_view', contextRef: 'x', commandId: 'retry-me'),
      throwsA(isA<ConnectUnknownOutcome>().having((e) => e.commandId, 'commandId', 'retry-me')),
    );
    await expectLater(
      () => repo.issueOnboardingLink(context: 'diploma_view', contextRef: 'x', commandId: 'busy'),
      throwsA(isA<ConnectUnknownOutcome>().having((e) => e.commandId, 'commandId', 'busy')),
    );
    await expectLater(
      () => repo.refreshStatus(context: 'diploma_view', contextRef: 'x'),
      throwsA(isA<ConnectRefusal>().having((e) => e.code, 'code', 'connect_not_offered')),
    );
    await expectLater(
      () => repo.issueOnboardingLink(context: 'diploma_view', contextRef: 'x', commandId: 'entry-401'),
      throwsA(isA<DioException>()),
    );
    for (final request in h.requests) {
      expect(jsonEncode(request.data ?? {}), isNot(contains('stripe.example')));
    }
  });

  test('The account request names where the seller asked and keeps its id', () async {
    for (final context in ['teacher_settings', 'diploma_view']) {
      var lost = false;
      final h = Harness((_) => lost ? (null, 0) : ({'data': _fixture['step_creating'], 'text_bundles': [_fixture['member_bundle']]}, 201));
      final repo = ConnectAccountRepository(h.dio);
      final step = await repo.prepareAccount(context: context, contextRef: 'x', commandId: 'cmd-1');
      expect(step.status, 'creating');
      expect(h.requests.single.method, 'POST');
      expect(h.requests.single.path, '/connect-account/teacher-requests');
      expect(h.requests.single.data, {'command_id': 'cmd-1', 'context': context, 'context_ref': 'x'});
      lost = true;
      await expectLater(
        () => repo.prepareAccount(context: context, contextRef: 'x', commandId: 'cmd-2'),
        throwsA(isA<ConnectUnknownOutcome>().having((e) => e.commandId, 'commandId', 'cmd-2')),
      );
    }
  });
}
