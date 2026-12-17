import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/features/connect/operator/connect_operator_models.dart';
import 'package:aveli/features/connect/operator/connect_operator_page.dart';
import 'package:aveli/features/connect/operator/connect_operator_providers.dart';
import 'package:aveli/features/connect/operator/connect_operator_repository.dart';

final _fixture =
    jsonDecode(File('test/fixtures/dpp_p04_connect.json').readAsStringSync())
        as Map<String, dynamic>;

Map<String, Object?> envelope(String key) => {
  'data': jsonDecode(jsonEncode(_fixture[key])),
  'text_bundles': [jsonDecode(jsonEncode(_fixture['operator_bundle']))],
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

Future<void> mount(WidgetTester tester, Harness h) async {
  tester.view.physicalSize = const Size(1600, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appRenderInputsProvider.overrideWith(
          (ref) => Completer<AppRenderInputs>().future,
        ),
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(userId: 'admin', generation: 1),
        ),
        connectOperatorRepositoryProvider.overrideWithValue(
          ConnectOperatorRepository(h.dio),
        ),
      ],
      child: const MaterialApp(home: ConnectOperatorPage()),
    ),
  );
  await tester.pumpAndSettle();
}

(Object?, int) byPath(RequestOptions r) {
  if (r.path == '/operator/connect-accounts') return (envelope('queue'), 200);
  if (r.path == '/operator/connect-accounts/subject-1') {
    return (envelope('account'), 200);
  }
  if (r.path == '/operator/connect-accounts/subject-1/creation-resumptions') {
    return (envelope('receipt'), 201);
  }
  return (null, 404);
}

void main() {
  testWidgets('A reader on the member surface sees the account without admin navigation or decision actions', (tester) async {
    final h = Harness((request) async {
      if (request.path == '/operator/connect-accounts/subject-1') {
        final answer = envelope('account');
        (answer['data'] as Map)['actions'] = <Object?>[];
        return (answer, 200);
      }
      return byPath(request);
    });
    await mount(tester, h);
    expect(find.byKey(const ValueKey('admin-nav-connect')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('connect-item-subject-1')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('connect-account-status')), findsOneWidget);
    expect(find.byKey(const ValueKey('connect-action-resume_creation')), findsNothing);
    expect(h.requests.where((r) => r.method != 'GET'), isEmpty);
  });

  test('Closed parsing refuses Pro facts, personal values and raw enums', () {
    expect(() => ConnectOperatorList.fromResponse(envelope('queue')), returnsNormally);
    expect(() => ConnectOperatorAccount.fromResponse(envelope('account')), returnsNormally);
    for (final (mutate, name)
        in <(void Function(Map<String, Object?>), String)>[
          ((d) => (d['data'] as Map)['email'] = 'demo-78a6fce@example.invalid', 'email'),
          ((d) => (d['data'] as Map)['suspension_persists'] = true, 'suspension'),
          ((d) => (d['data'] as Map)['latest_answer'] = 'yes', 'answer'),
          ((d) => (d['data'] as Map)['status'] = 'paused', 'raw enum'),
          ((d) => (d['data'] as Map)['decision_block'] = 'account_inactive', 'block without text'),
          (
            (d) => ((d['data'] as Map)['actions'] as List).add({
              'kind': 'review',
              'outcomes': <Object?>[],
              'presentation': {'label': 'Gör prövningen'},
            }),
            'action without outcome',
          ),
          (
            (d) => ((d['data'] as Map)['actions'] as List).add({
              'kind': 'pause',
              'presentation': {'label': 'Pausa'},
            }),
            'provider action',
          ),
        ]) {
      final data = envelope('account');
      mutate(data);
      expect(() => ConnectOperatorAccount.fromResponse(data), throwsStateError, reason: name);
    }
    final list = envelope('queue');
    ((list['data'] as Map)['items'] as List)[0]['dormant'] = true;
    expect(() => ConnectOperatorList.fromResponse(list), throwsStateError, reason: 'dormant without label');
  });

  testWidgets('Dark group (410) renders nothing and no navigation entry', (tester) async {
    final h = Harness((_) => ({'detail': 'connect_surface_not_lit'}, 410));
    await mount(tester, h);
    expect(find.byKey(const ValueKey('connect-operator-empty')), findsOneWidget);
    expect(find.byKey(const ValueKey('connect-operator-retry')), findsNothing);
    expect(find.textContaining('Stripe'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appRenderInputsProvider.overrideWith(
            (ref) => Completer<AppRenderInputs>().future,
          ),
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(userId: 'admin', generation: 1),
          ),
          connectOperatorRepositoryProvider.overrideWithValue(
            ConnectOperatorRepository(h.dio),
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: ConnectOperatorNavigation())),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('admin-nav-connect')), findsNothing);
  });

  testWidgets('An admin without the account authority sees the refusal', (tester) async {
    final h = Harness(
      (_) => refusal(
        'connect_decision_not_authorized',
        'Du har inte behörighet att se eller fatta beslut om konton hos Stripe.',
        403,
      ),
    );
    await mount(tester, h);
    expect(find.byKey(const ValueKey('connect-operator-retry')), findsOneWidget);
    expect(find.byKey(const ValueKey('admin-nav-connect')), findsNothing);
  });

  testWidgets('Queue and account render backend text; resume re-reads with the same id on an unknown outcome', (tester) async {
    var outage = true;
    final h = Harness((r) {
      if (r.path == '/operator/connect-accounts/subject-1/creation-resumptions' && outage) {
        outage = false;
        return (null, 0);
      }
      if (r.path.startsWith('/operator/connect-accounts/commands/')) {
        return ({
          'data': {
            'command_id': r.path.split('/').last,
            'state': 'recorded',
            'result': {'kind': 'operator_receipt', 'receipt': _fixture['receipt']},
            'presentation': {'body': 'Din begäran är registrerad.'},
          },
          'text_bundles': [_fixture['operator_bundle']],
        }, 200);
      }
      return byPath(r);
    });
    await mount(tester, h);
    expect(find.text('Eskalerade kontoskapanden'), findsWidgets);
    expect(find.byKey(const ValueKey('connect-item-subject-1')), findsOneWidget);
    expect(find.text('Billie Eskalerad (testdata)'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('connect-item-subject-1')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('connect-account-status')), findsOneWidget);
    expect(find.text('Kontoskapandet är eskalerat'), findsWidgets);
    expect(find.byKey(const ValueKey('connect-provider-account')), findsNothing);
    expect(find.byKey(const ValueKey('connect-action-resume_creation')), findsOneWidget);
    expect(find.byKey(const ValueKey('connect-action-review-retain')), findsNothing);
    await tester.tap(find.byKey(const ValueKey('connect-action-resume_creation')));
    await tester.pumpAndSettle();
    final sent = h.requests.where((r) => r.path.endsWith('/creation-resumptions')).toList();
    expect(sent, hasLength(1));
    final commandId = (sent.single.data as Map)['command_id'] as String;
    expect(find.text('Det går inte att bekräfta om begäran registrerades. Hämta det registrerade utfallet eller skicka samma begäran igen.'), findsOneWidget);
    expect(find.byKey(const ValueKey('connect-read-pending')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('connect-read-pending')));
    await tester.pumpAndSettle();
    expect(
      h.requests.map((r) => r.path),
      contains('/operator/connect-accounts/commands/$commandId'),
    );
    expect(find.text('Arbetet med kontoskapandet har återupptagits.'), findsOneWidget);
    expect(h.requests.where((r) => r.path.endsWith('/creation-resumptions')), hasLength(1), reason: 'never resent with a new id');
    expect(tester.takeException(), isNull);
  });
}
