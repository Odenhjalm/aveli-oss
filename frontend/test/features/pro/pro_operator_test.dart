import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/practice/quality/quality_repository.dart';
import 'package:aveli/features/pro/operator/pro_operator_models.dart';
import 'package:aveli/features/pro/operator/pro_operator_page.dart';
import 'package:aveli/features/pro/operator/pro_operator_providers.dart';
import 'package:aveli/features/pro/operator/pro_operator_repository.dart';

final _fixture =
    jsonDecode(
          File('test/fixtures/dpp_p03_pro_operator.json').readAsStringSync(),
        )
        as Map<String, dynamic>;

Map<String, Object?> envelope(String key) {
  final data = jsonDecode(jsonEncode(_fixture[key])) as Map<String, dynamic>;
  return {
    ...data,
    'text_bundles': [jsonDecode(jsonEncode(_fixture['bundle']))],
  };
}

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
        proOperatorRepositoryProvider.overrideWithValue(
          ProOperatorRepository(h.dio),
        ),
        practiceQualityRepositoryProvider.overrideWithValue(
          PracticeQualityRepository(h.dio),
        ),
      ],
      child: const MaterialApp(home: ProOperatorPage()),
    ),
  );
  await tester.pumpAndSettle();
}

(Object?, int) byPath(RequestOptions r) {
  if (r.path == '/operator/pro/applications') return (envelope('queue'), 200);
  if (r.path == '/operator/pro/applications/app-1') {
    return (envelope('review'), 200);
  }
  if (r.path == '/operator/pro/accounts/subject-1') {
    return (envelope('account'), 200);
  }
  if (r.path == '/operator/pro/accounts') return (envelope('accounts'), 200);
  return (null, 404);
}

void main() {
  test(
    'Closed parsing refuses private fields, raw enums and unlisted actions',
    () {
      expect(() => ProQueue.fromResponse(envelope('queue')), returnsNormally);
      for (final (mutate, name)
          in <(void Function(Map<String, Object?>), String)>[
            ((d) => (d['data'] as Map)['email'] = 'demo-78a6fce@example.invalid', 'email'),
            ((d) => (d['data'] as Map)['reflection'] = 'private', 'reflection'),
            (
              (d) =>
                  ((d['data'] as Map)['items'] as List)[0]['decision_block'] =
                      'blocked',
              'enum',
            ),
            (
              (d) =>
                  ((d['data'] as Map)['items'] as List)[0]['decision_block'] =
                      'conflict',
              'block without text',
            ),
          ]) {
        final data = envelope('queue');
        mutate(data);
        expect(
          () => ProQueue.fromResponse(data),
          throwsStateError,
          reason: name,
        );
      }
      final review = envelope('review');
      ((review['data'] as Map)['actions'] as List).add({
        'kind': 'suspend',
        'presentation': {'label': 'Suspendera'},
      });
      expect(() => ProReview.fromResponse(review), throwsStateError);
      final extra = envelope('review');
      ((extra['data'] as Map)['k1_profile'] as Map)['email'] = 'x';
      expect(() => ProReview.fromResponse(extra), throwsStateError);
      final reject = envelope('review');
      ((reject['data'] as Map)['actions'] as List).add({
        'kind': 'reject',
        'presentation': {'label': 'Avslå'},
        'reason_options': <Object?>[],
        'reason_selector_label': 'Välj skäl',
      });
      expect(() => ProReview.fromResponse(reject), throwsStateError);
      final account = envelope('account');
      ((account['data'] as Map)['actions'] as List).add({
        'kind': 'approve',
        'presentation': {'label': 'Godkänn'},
      });
      expect(() => ProAccount.fromResponse(account), throwsStateError);
    },
  );

  test('Entry state reads the typed tier and never derives it', () {
    final base = {
      'can_enter_app': true,
      'onboarding_state': 'completed',
      'onboarding_completed': true,
      'membership_active': true,
      'needs_onboarding': false,
      'needs_payment': false,
      'role': 'learner',
    };
    expect(
      EntryState.fromJson({...base, 'membership_tier': 'pro'}).membershipTier,
      'pro',
    );
    expect(
      EntryState.fromJson({
        ...base,
        'membership_tier': 'unavailable',
      }).membershipTier,
      'unavailable',
    );
    expect(
      EntryState.fromJson({...base, 'membership_tier': null}).membershipTier,
      isNull,
    );
    expect(EntryState.fromJson(base).membershipTier, isNull);
    expect(
      EntryState.fromJson({...base, 'membership_tier': 'gold'}).membershipTier,
      'unavailable',
    );
    expect(
      EntryState.fromJson({
        ...base,
        'membership_tier': 'pro',
      }).toJson()['membership_tier'],
      'pro',
    );
  });

  testWidgets('Dark group (410) renders no Pro element and no error', (
    tester,
  ) async {
    final h = Harness((_) => ({'detail': 'pro_surface_not_lit'}, 410));
    await mount(tester, h);
    expect(find.byKey(const ValueKey('pro-operator-empty')), findsOneWidget);
    expect(find.byKey(const ValueKey('pro-operator-retry')), findsNothing);
    expect(find.textContaining('Aveli Pro'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appRenderInputsProvider.overrideWith(
            (ref) => Completer<AppRenderInputs>().future,
          ),
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'admin',
              generation: 1,
            ),
          ),
          proOperatorRepositoryProvider.overrideWithValue(
            ProOperatorRepository(h.dio),
          ),
          practiceQualityRepositoryProvider.overrideWithValue(
            PracticeQualityRepository(h.dio),
          ),
        ],
        child: const MaterialApp(home: Scaffold(body: ProOperatorNavigation())),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('admin-nav-pro')), findsNothing);
  });

  testWidgets('Unauthorized admin sees the backend refusal and a retry', (
    tester,
  ) async {
    final h = Harness(
      (_) => refusal(
        'pro_reviewer_not_authorized',
        'Du har inte behörighet att granska ansökningar om Aveli Pro.',
        403,
      ),
    );
    await mount(tester, h);
    expect(find.byKey(const ValueKey('pro-operator-retry')), findsOneWidget);
    expect(find.byKey(const ValueKey('admin-nav-pro')), findsNothing);
  });

  testWidgets(
    'Queue, review and account render only backend text and offered actions',
    (tester) async {
      final h = Harness(byPath);
      await mount(tester, h);
      expect(find.text('Ansökningar om Aveli Pro'), findsWidgets);
      expect(find.text('Alex Exempel (testdata)'), findsOneWidget);
      expect(
        find.text(
          'Du kan inte fatta beslut om det här kontot eftersom du är sökanden.',
        ),
        findsOneWidget,
      );
      await tester.ensureVisible(find.byKey(const ValueKey('pro-queue-app-1')));
      await tester.tap(find.byKey(const ValueKey('pro-queue-app-1')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('pro-review-status')), findsOneWidget);
      expect(find.text('Ansökan väntar på granskning'), findsOneWidget);
      expect(find.text('Inskickad'), findsOneWidget);
      expect(find.byKey(const ValueKey('pro-action-approve')), findsOneWidget);
      expect(find.byKey(const ValueKey('pro-action-reject')), findsNothing);
      expect(find.textContaining('submitted'), findsNothing);
      expect(find.textContaining('applied'), findsNothing);
      await tester.ensureVisible(
        find.byKey(const ValueKey('pro-open-account')),
      );
      await tester.tap(find.byKey(const ValueKey('pro-open-account')));
      await tester.pumpAndSettle();
      expect(find.text('Suspenderat'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('pro-account-suspension')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('pro-action-reinstate')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('pro-action-keep_suspended')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('pro-action-suspend')), findsNothing);
      expect(find.textContaining('Säljrätt sparad'), findsOneWidget);
      expect(find.textContaining('example.test'), findsNothing);
      expect(
        h.requests
            .where((r) => r.path.startsWith('/operator/pro/'))
            .every((r) => r.headers['Cache-Control'] == 'no-cache, no-store'),
        isTrue,
      );
    },
  );

  testWidgets(
    'A decision carries one command id and an unknown outcome is re-read with it',
    (tester) async {
      var outcome = 0; // 0 = connection lost, 200 = receipt
      final h = Harness((r) {
        if (r.method == 'POST') {
          return outcome == 0 ? (null, 0) : (envelope('receipt'), 200);
        }
        if (r.path.startsWith('/operator/pro/commands/')) {
          return (
            {
              'data': {
                'command_id': r.path.split('/').last,
                'state': 'recorded',
                'result': {
                  'kind': 'decision_receipt',
                  'receipt': (envelope('receipt')['data']),
                },
                'presentation': {'body': 'Din begäran är registrerad.'},
              },
              'text_bundles': envelope('receipt')['text_bundles'],
            },
            200,
          );
        }
        return byPath(r);
      });
      await mount(tester, h);
      await tester.ensureVisible(find.byKey(const ValueKey('pro-queue-app-1')));
      await tester.tap(find.byKey(const ValueKey('pro-queue-app-1')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(
        find.byKey(const ValueKey('pro-action-approve')),
      );
      await tester.tap(find.byKey(const ValueKey('pro-action-approve')));
      await tester.pumpAndSettle();
      final posted = h.requests.where((r) => r.method == 'POST').toList();
      expect(posted, hasLength(1));
      final commandId = (posted.single.data as Map)['command_id'] as String;
      expect((posted.single.data as Map)['expected_revision'], '3');
      expect(
        find.text(
          'Det går inte att bekräfta om begäran registrerades. Hämta det registrerade utfallet eller skicka samma begäran igen.',
        ),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('pro-action-approve')), findsNothing);
      expect(find.byKey(const ValueKey('pro-read-command')), findsOneWidget);
      await tester.ensureVisible(
        find.byKey(const ValueKey('pro-read-command')),
      );
      await tester.tap(find.byKey(const ValueKey('pro-read-command')));
      await tester.pumpAndSettle();
      final reads = h.requests
          .where((r) => r.path.startsWith('/operator/pro/commands/'))
          .toList();
      expect(reads.single.path, '/operator/pro/commands/$commandId');
      expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      expect(find.text('Ansökan godkändes.'), findsOneWidget);
    },
  );

  test(
    'A 503 processing refusal and a reply without the envelope are unknown outcomes',
    () async {
      for (final reply in [
        refusal(
          'pro_processing_unavailable',
          'Begäran kunde inte behandlas just nu.',
          503,
        ),
        ({'detail': 'Bad Gateway'}, 502),
      ]) {
        final h = Harness((r) => r.method == 'POST' ? reply : byPath(r));
        final repository = ProOperatorRepository(h.dio);
        final review = await repository.review('app-1');
        Object? thrown;
        try {
          await repository.decide(
            review,
            outcome: 'approve',
            commandId: 'cmd-unknown',
          );
        } catch (error) {
          thrown = error;
        }
        expect(thrown, isA<ProUnknownOutcome>());
        expect((thrown! as ProUnknownOutcome).commandId, 'cmd-unknown');
        expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      }
      final h = Harness(
        (r) => r.method == 'POST'
            ? refusal('pro_revision_stale', 'Ärendet har ändrats.', 409)
            : byPath(r),
      );
      final repository = ProOperatorRepository(h.dio);
      final review = await repository.review('app-1');
      Object? thrown;
      try {
        await repository.decide(
          review,
          outcome: 'approve',
          commandId: 'cmd-stale',
        );
      } catch (error) {
        thrown = error;
      }
      expect(thrown, isA<ProRefusal>());
      expect((thrown! as ProRefusal).code, 'pro_revision_stale');
    },
  );

  testWidgets('Accounts list filters by server status labels and names', (
    tester,
  ) async {
    final h = Harness(byPath);
    await mount(tester, h);
    await tester.ensureVisible(
      find.byKey(const ValueKey('pro-operator-accounts-tab')),
    );
    await tester.tap(find.byKey(const ValueKey('pro-operator-accounts-tab')));
    await tester.pumpAndSettle();
    expect(find.text('Konton som matchar urvalet.'), findsOneWidget);
    expect(find.text('Suspenderat · Suspension består'), findsOneWidget);
    await tester.tap(
      find.byKey(const ValueKey('pro-accounts-filter-suspended')),
    );
    await tester.pumpAndSettle();
    final list = h.requests
        .where((r) => r.path == '/operator/pro/accounts')
        .toList();
    expect(list.last.queryParameters['status'], 'suspended');
    await tester.enterText(
      find.byKey(const ValueKey('pro-accounts-search')),
      ' alex ',
    );
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    final searched = h.requests
        .where((r) => r.path == '/operator/pro/accounts')
        .toList();
    expect(searched.last.queryParameters['display_name_query'], 'alex');
  });
}
