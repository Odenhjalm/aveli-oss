import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/connect/member/connect_account_models.dart';
import 'package:aveli/features/connect/member/connect_account_repository.dart';
import 'package:aveli/features/connect/member/connect_account_providers.dart';
import 'package:aveli/features/connect/member/connect_account_return_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

final _fixture =
    jsonDecode(File('test/fixtures/dpp_m06/connect.json').readAsStringSync())
        as Map<String, dynamic>;
ConnectAccountStep _step(String key) =>
    ConnectAccountStep.fromResponse(_fixture['cases'][key]['data']);
final _session = StateProvider(
  (ref) => const AuthSessionScope.authenticated(
    userId: 'return-user',
    generation: 1,
  ),
);

class ReturnRepository extends ConnectAccountRepository {
  ReturnRepository() : super(Dio());
  final writes = <({String context, String ref, String id})>[];
  final reads = <String>[];
  Completer<ConnectAccountStep>? delayed;
  bool unknownFirst = false, dark = false, denied = false;
  int bootstrapCalls = 0;
  @override
  Future<SurfaceTextBundle> bootstrap() async {
    bootstrapCalls++;
    if (dark) throw const ConnectSurfaceDark();
    return SurfaceTextBundle.parseRequired(
      _fixture['bootstrap']['text_bundles'],
      bundleIds: const {'connect.member.v1'},
    );
  }

  @override
  Future<ConnectAccountStep> refreshStatus({
    required String context,
    required String contextRef,
    String? commandId,
  }) async {
    writes.add((context: context, ref: contextRef, id: commandId!));
    if (denied) {
      throw const ConnectRefusal(
        code: 'connect_not_permitted',
        message: 'Åtgärden är inte tillåten.',
        status: 403,
      );
    }
    if (unknownFirst && writes.length == 1) {
      throw ConnectUnknownOutcome(commandId);
    }
    return delayed?.future ?? Future.value(_step('ready'));
  }

  @override
  Future<ConnectCommandRead> command(String commandId) async {
    reads.add(commandId);
    throw const ConnectRefusal(
      code: 'connect_command_not_found',
      message: 'Begäran hittades inte.',
      status: 404,
    );
  }
}

Future<(GoRouter, ProviderContainer)> _mount(
  WidgetTester tester,
  ReturnRepository repo, {
  ConnectReturnContext memberContext = ConnectReturnContext.requirementsView,
  String outcome = 'return',
}) async {
  final reference =
      _fixture['context'][memberContext == ConnectReturnContext.finalExamResult
              ? 'attempt_id'
              : 'course_family_id']
          as String;
  final destination = connectReturnDestination(memberContext, reference);
  final router = GoRouter(
    initialLocation: '/return',
    routes: [
      GoRoute(
        path: '/return',
        builder: (_, _) => ConnectAccountReturnPage(
          memberContext: memberContext,
          contextRef: reference,
          outcome: outcome,
        ),
      ),
      GoRoute(
        path: Uri.parse(destination).path,
        builder: (_, _) => const Scaffold(body: Text('host page')),
      ),
      GoRoute(
        path: '/elsewhere',
        builder: (_, _) => const Scaffold(body: Text('other page')),
      ),
    ],
  );
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
      connectAccountRepositoryProvider.overrideWithValue(repo),
      appRenderInputsProvider.overrideWith(
        (ref) => Completer<AppRenderInputs>().future,
      ),
    ],
  );
  addTearDown(container.dispose);
  addTearDown(router.dispose);
  addTearDown(() async => tester.pumpWidget(const SizedBox.shrink()));
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump();
  return (router, container);
}

void main() {
  testWidgets(
    'pause during return refresh reads the original id before retrying it',
    (tester) async {
      final repo = ReturnRepository()
        ..delayed = Completer<ConnectAccountStep>();
      await _mount(tester, repo);
      final id = repo.writes.single.id;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      repo.delayed!.complete(_step('ready'));
      await tester.pump();
      expect(find.text('host page'), findsNothing);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(repo.reads, [id]);
      expect(repo.writes.map((w) => w.id).toList(), [id, id]);
      expect(find.text('host page'), findsOneWidget);
    },
  );
  test('return contexts map only to their original host surfaces', () {
    expect(
      connectReturnContext('result'),
      ConnectReturnContext.finalExamResult,
    );
    expect(
      connectReturnContext('requirements'),
      ConnectReturnContext.requirementsView,
    );
    expect(
      connectReturnContext('diploma_view'),
      ConnectReturnContext.diplomaView,
    );
    expect(connectReturnContext('https://outside.invalid'), isNull);
    expect(
      Uri.parse(
        connectReturnDestination(ConnectReturnContext.diplomaView, 'family'),
      ).path,
      '/diploma/families/family',
    );
  });
  for (final memberContext in ConnectReturnContext.values) {
    for (final outcome in ['return', 'refresh']) {
      testWidgets(
        '${memberContext.name} $outcome refreshes first and returns to that host',
        (tester) async {
          final repo = ReturnRepository()
            ..delayed = Completer<ConnectAccountStep>();
          await _mount(
            tester,
            repo,
            memberContext: memberContext,
            outcome: outcome,
          );
          expect(find.text('host page'), findsNothing);
          expect(repo.writes, hasLength(1));
          expect(repo.writes.single.context, memberContext.wireName);
          expect(
            repo.writes.single.ref,
            _fixture['context'][memberContext ==
                    ConnectReturnContext.finalExamResult
                ? 'attempt_id'
                : 'course_family_id'],
          );
          repo.delayed!.complete(_step('ready'));
          await tester.pumpAndSettle();
          expect(find.text('host page'), findsOneWidget);
          expect(repo.reads, isEmpty);
        },
      );
    }
  }
  testWidgets(
    'unknown outcome is read then retried using exactly the same command id',
    (tester) async {
      final repo = ReturnRepository()..unknownFirst = true;
      await _mount(tester, repo);
      await tester.pumpAndSettle();
      expect(find.text('host page'), findsNothing);
      final id = repo.writes.single.id;
      await tester.tap(find.byKey(const ValueKey('connect-return-retry')));
      await tester.pumpAndSettle();
      expect(repo.reads, [id]);
      expect(repo.writes.map((w) => w.id).toList(), [id, id]);
      expect(find.text('host page'), findsOneWidget);
      expect(find.text(id), findsNothing);
    },
  );
  testWidgets(
    'late refresh does not navigate away from a newer current route',
    (tester) async {
      final repo = ReturnRepository()
        ..delayed = Completer<ConnectAccountStep>();
      final (router, _) = await _mount(tester, repo);
      unawaited(router.push('/elsewhere'));
      await tester.pumpAndSettle();
      repo.delayed!.complete(_step('ready'));
      await tester.pumpAndSettle();
      expect(find.text('other page'), findsOneWidget);
      expect(find.text('host page'), findsNothing);
    },
  );
  testWidgets(
    'logout discards late result and sends no new authenticated request',
    (tester) async {
      final repo = ReturnRepository()
        ..delayed = Completer<ConnectAccountStep>();
      final (_, container) = await _mount(tester, repo);
      container.read(_session.notifier).state =
          const AuthSessionScope.anonymous();
      await tester.pump();
      repo.delayed!.complete(_step('ready'));
      await tester.pumpAndSettle();
      expect(repo.writes, hasLength(1));
      expect(repo.bootstrapCalls, 1);
      expect(find.text('host page'), findsNothing);
      expect(find.byKey(const ValueKey('connect-return-retry')), findsNothing);
    },
  );
  testWidgets(
    'confirmed403 clears retry authority; dark410 returns to unaffected host',
    (tester) async {
      final denied = ReturnRepository()..denied = true;
      await _mount(tester, denied);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('connect-return-retry')), findsNothing);
      expect(find.text('host page'), findsNothing);
      await tester.pumpWidget(const SizedBox());
      final dark = ReturnRepository()..dark = true;
      await _mount(tester, dark);
      await tester.pumpAndSettle();
      expect(dark.writes, isEmpty);
      expect(find.text('host page'), findsOneWidget);
    },
  );
}
