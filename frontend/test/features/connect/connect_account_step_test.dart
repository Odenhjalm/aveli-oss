import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/connect_link_certification.dart';
import 'package:aveli/features/connect/member/connect_account_models.dart';
import 'package:aveli/features/connect/member/connect_account_step.dart';
import 'package:aveli/features/connect/member/connect_account_providers.dart';
import 'package:aveli/features/connect/member/connect_account_repository.dart';
import '../pro/member/pro_member_contract_test.dart' show MemberHarness;

final _fixture =
    jsonDecode(File('test/fixtures/dpp_m06/connect.json').readAsStringSync())
        as Map<String, dynamic>;
Map<String, dynamic> _envelope(String name) =>
    jsonDecode(jsonEncode(_fixture['cases'][name])) as Map<String, dynamic>;
String _text(String id) =>
    (_fixture['bootstrap']['text_bundles'] as List)
            .first['texts']['connect.bootstrap.member.$id']
        as String;
final _session = StateProvider(
  (ref) => const AuthSessionScope.authenticated(
    userId: 'connect-user',
    generation: 1,
  ),
);
Future<ProviderContainer> _mount(
  WidgetTester tester,
  String name, {
  MemberHarness? harness,
  bool allowed = false,
  void Function(Uri)? launch,
}) async {
  final envelope = _envelope(name);
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
      connectAccountRepositoryProvider.overrideWithValue(
        ConnectAccountRepository(
          (harness ?? MemberHarness((_) => (envelope, 200))).dio,
        ),
      ),
      connectExternalLinkAllowedProvider.overrideWithValue(allowed),
      connectExternalLinkLauncherProvider.overrideWithValue((uri) async {
        launch?.call(uri);
        return true;
      }),
    ],
  );
  addTearDown(container.dispose);
  addTearDown(() async => tester.pumpWidget(const SizedBox.shrink()));
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: ConnectAccountStepWidget(
              step: ConnectAccountStep.fromResponse(envelope['data']),
              texts: connectMemberTexts(envelope),
              context: 'diploma_view',
              contextRef: _fixture['context']['course_family_id'],
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  return container;
}

void main() {
  testWidgets(
    'pause during refresh clears facts and resumes by reading the original command',
    (tester) async {
      final write = Completer<(Object?, int)>();
      final h = MemberHarness(
        (r) => r.method == 'POST'
            ? write.future
            : (
                {
                  'detail': {
                    'code': 'connect_command_not_found',
                    'facts': {},
                    'message': 'Begäran hittades inte.',
                  },
                },
                404,
              ),
      );
      await _mount(tester, 'verification_pending', harness: h);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hämta status'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 10));
      final id = (h.requests.single.data as Map)['command_id'];
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.text('Hämta status'), findsNothing);
      write.complete((_envelope('ready'), 200));
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(
        h.requests.where((r) => r.method == 'GET').first.path,
        '/connect-account/commands/$id',
      );
      expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      expect(find.text(_text('retry')), findsOneWidget);
      expect(
        find.text(_envelope('ready')['data']['presentation']['body']),
        findsNothing,
      );
    },
  );
  test(
    'all fourteen real states retain exact observed/notices/actions and pending texts',
    () {
      final statuses = <String>{};
      for (final value in (_fixture['cases'] as Map).values) {
        final data = value['data'];
        if (data is! Map || !data.containsKey('status')) continue;
        final step = ConnectAccountStep.fromResponse(data);
        statuses.add(step.status);
        expect(
          step.actions.map((a) => a.kind).toList(),
          (data['actions'] as List).map((a) => a['kind']).toList(),
        );
        expect(step.observed == null, data['observed'] == null);
      }
      expect(statuses, connectStepStatuses);
    },
  );
  test(
    'iOS external-link certification is default closed and web remains independent',
    () {
      expect(connectIosLinkCertified, isFalse);
      for (final ios in [false, true]) {
        final container = ProviderContainer(
          overrides: [
            appConfigProvider.overrideWithValue(
              AppConfig(
                apiBaseUrl: 'https://synthetic.invalid',
                subscriptionsEnabled: false,
                iosRuntime: ios,
              ),
            ),
          ],
        );
        expect(container.read(connectExternalLinkAllowedProvider), !ios);
        container.dispose();
      }
    },
  );
  for (final state in [
    'closed',
    'not_in_use',
    'stopped',
    'teacher',
    'unknown',
  ]) {
    testWidgets(
      'known $state read failure keeps bar and cannot offer actions',
      (tester) async {
        final name = 'read_error_$state';
        final envelope = _envelope(name);
        await _mount(tester, name);
        await tester.pumpAndSettle();
        expect(envelope['data']['status'], state);
        expect(envelope['data']['actions'], isEmpty);
        expect(envelope['data']['observed'], isNull);
        final body = envelope['data']['presentation']['body'];
        if (body != null) {
          expect(find.text(body), findsOneWidget);
        }
        expect(find.text('Hämta status'), findsNothing);
      },
    );
  }
  testWidgets(
    'pending onboarding text and missing certification never open a hosted link',
    (tester) async {
      var launches = 0;
      for (final certified in [false, true]) {
        final h = MemberHarness(
          (_) => throw StateError('No request is offered'),
        );
        await _mount(
          tester,
          'onboarding_required',
          allowed: certified,
          harness: h,
          launch: (_) => launches++,
        );
        await tester.pumpAndSettle();
        expect(find.text('Fortsätt till Stripe'), findsNothing);
        expect(find.text(_text('technical_failed')), findsOneWidget);
        expect(h.requests, isEmpty);
      }
      expect(launches, 0);
    },
  );
  testWidgets('closure request pending labels are never invented or sent', (
    tester,
  ) async {
    final h = MemberHarness(
      (_) => throw StateError('No closure text delivered'),
    );
    await _mount(tester, 'closure_requested', harness: h);
    await tester.pumpAndSettle();
    expect(find.text(_text('technical_failed')), findsOneWidget);
    expect(h.requests, isEmpty);
    expect(find.byType(AlertDialog), findsNothing);
  });
  testWidgets(
    'creating polls only GET after five seconds and stops on logout',
    (tester) async {
      final h = MemberHarness((_) => (_envelope('creating'), 200));
      final container = await _mount(tester, 'creating', harness: h);
      await tester.pump(const Duration(seconds: 4));
      expect(h.requests, isEmpty);
      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(h.requests, hasLength(1));
      expect(h.requests.single.method, 'GET');
      container.read(_session.notifier).state =
          const AuthSessionScope.anonymous();
      await tester.pump();
      await tester.pump(const Duration(seconds: 15));
      expect(h.requests, hasLength(1));
      expect(find.byType(Text), findsNothing);
    },
  );
  testWidgets(
    'a command that never arrived is sent again only on a new tap, with its own id',
    (tester) async {
      final h = MemberHarness(
        (r) => r.method == 'POST'
            ? (null, 0)
            : r.path.contains('/commands/')
            ? (
                {
                  'detail': {
                    'code': 'connect_command_not_found',
                    'facts': {},
                    'message': 'Begäran hittades inte.',
                  },
                },
                404,
              )
            : (_envelope('verification_pending'), 200),
      );
      VoidCallback? press() => tester
          .widget<TextButton>(find.widgetWithText(TextButton, 'Hämta status'))
          .onPressed;
      await _mount(tester, 'verification_pending', harness: h);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hämta status'));
      await tester.pumpAndSettle();
      final id = (h.requests.single.data as Map)['command_id'];
      expect(press(), isNull);
      await tester.tap(find.text(_text('retry')));
      await tester.pumpAndSettle();
      expect(h.requests.map((r) => r.path).skip(1), [
        '/connect-account/commands/$id',
        '/connect-account/me',
      ]);
      expect(press(), isNotNull);
      await tester.tap(find.text('Hämta status'));
      await tester.pumpAndSettle();
      expect(
        [
          for (final r in h.requests)
            if (r.method == 'POST') (r.data as Map)['command_id'],
        ],
        [id, id],
      );
    },
  );
  testWidgets('a late refresh cannot restore a logged-out account step', (
    tester,
  ) async {
    final delayed = Completer<(Object?, int)>();
    final h = MemberHarness((_) => delayed.future);
    final container = await _mount(tester, 'verification_pending', harness: h);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hämta status'));
    await tester.pump();
    container.read(_session.notifier).state =
        const AuthSessionScope.anonymous();
    await tester.pump();
    delayed.complete((_envelope('ready'), 200));
    await tester.pumpAndSettle();
    expect(find.byType(Text), findsNothing);
    expect(tester.takeException(), isNull);
  });
}
