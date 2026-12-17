import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/release/connect_link_certification.dart';
import 'package:aveli/features/connect/member/connect_account_providers.dart';
import 'package:aveli/features/connect/member/connect_account_repository.dart';
import 'package:aveli/features/pro/member/pro_member_element.dart';
import 'package:aveli/features/pro/member/pro_member_providers.dart';
import 'package:aveli/features/pro/member/pro_member_repository.dart';
import 'package:aveli/features/pro/member/pro_terms_text.dart';
import 'pro_member_contract_test.dart'
    show MemberHarness, proFixture, proEnvelope;

final _session = StateProvider(
  (ref) => const AuthSessionScope.authenticated(
    userId: 'synthetic-a',
    generation: 1,
  ),
);
final _hostRef = StateProvider(
  (ref) => proFixture['context']['course_family_id'] as String,
);
Future<ProviderContainer> mountMember(
  WidgetTester tester,
  MemberHarness h, {
  ConnectAccountRepository? connectRepository,
  bool onWeb = true,
}) async {
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
      proMemberOnWebProvider.overrideWithValue(onWeb),
      proMemberRepositoryProvider.overrideWithValue(ProMemberRepository(h.dio)),
      connectExternalLinkAllowedProvider.overrideWithValue(false),
      if (connectRepository != null)
        connectAccountRepositoryProvider.overrideWithValue(connectRepository),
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
            child: Consumer(
              builder: (context, ref, child) =>
                  ProMemberElement(courseFamilyId: ref.watch(_hostRef)),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  await tester.pump();
  return container;
}

String _bootstrap(String name) =>
    (proFixture['bootstrap']['text_bundles'] as List)
            .first['texts']['pro.bootstrap.member.$name']
        as String;

MemberHarness _pro(
  List<String> reads, {
  FutureOr<(Object?, int)> Function(String path)? onPost,
}) {
  var n = 0;
  return MemberHarness((r) {
    if (r.path.endsWith('presentation-texts')) {
      return (proFixture['bootstrap'], 200);
    }
    if (r.path.endsWith('/current')) return (proEnvelope('terms'), 200);
    if (r.method == 'POST') return onPost!(r.path);
    expect(r.path, '/pro/me');
    final name = reads[n < reads.length ? n : reads.length - 1];
    n++;
    return (proEnvelope(name), 200);
  });
}

List<Map<String, dynamic>> _posted(MemberHarness h, String path) => [
  for (final r in h.requests)
    if (r.method == 'POST' && r.path == path) (r.data as Map).cast(),
];
VoidCallback? _press(WidgetTester tester, String label) =>
    tester.widget<TextButton>(find.widgetWithText(TextButton, label)).onPressed;

void main() {
  testWidgets(
    'every other client than the web shows nothing and asks nothing',
    (tester) async {
      final plain = ProviderContainer();
      addTearDown(plain.dispose);
      expect(plain.read(proMemberOnWebProvider), kIsWeb);
      final h = _pro(['question_lit']);
      await mountMember(tester, h, onWeb: false);
      await tester.pumpAndSettle();
      expect(h.requests, isEmpty);
      expect(find.byType(Text), findsNothing);
      expect(tester.getSize(find.byType(ProMemberElement)), Size.zero);
    },
  );
  testWidgets('the question is shown once and can then be answered', (
    tester,
  ) async {
    final h = _pro(
      ['question_lit', 'question_shown_lit', 'chosen_lit'],
      onPost: (path) => path == '/pro/presentations'
          ? (proEnvelope('acknowledged_pending'), 201)
          : (proEnvelope('chosen_lit'), 200),
    );
    await mountMember(tester, h);
    await tester.pumpAndSettle();
    final asked = proEnvelope('question_lit')['data']['question'];
    expect(find.text(asked['question']['body']), findsOneWidget);
    expect(_posted(h, '/pro/presentations').single, {
      'command_id': isA<String>(),
      'source': 'diploma_view',
      'anchor': asked['anchor'],
    });
    await tester.tap(find.text('Ja'));
    await tester.pumpAndSettle();
    expect(_posted(h, '/pro/answers').single, {
      'command_id': isA<String>(),
      'answer': 'yes',
      'source': 'diploma_view',
      'presentation_ref': proEnvelope(
        'question_shown_lit',
      )['data']['question']['presentation_ref'],
    });
    expect(find.text(asked['question']['body']), findsNothing);
    expect(
      find.text(proEnvelope('chosen_lit')['data']['presentation']['body']),
      findsOneWidget,
    );
  });
  testWidgets(
    'a question that was shown but not answered comes back with working answers',
    (tester) async {
      final again = proEnvelope('question_shown_lit')['data']['question'];
      for (final (label, answer) in [
        ('Ja', 'yes'),
        ('Nej, bara diplom', 'no'),
      ]) {
        final h = _pro([
          'question_shown_lit',
          'declined',
        ], onPost: (_) => (proEnvelope('declined'), 200));
        await mountMember(tester, h);
        await tester.pumpAndSettle();
        expect(find.text(again['question']['body']), findsOneWidget);
        for (final info in again['info'] as List) {
          expect(find.text(info['body']), findsOneWidget);
        }
        expect(_posted(h, '/pro/presentations'), isEmpty);
        expect(_press(tester, 'Ja'), isNotNull);
        expect(_press(tester, 'Nej, bara diplom'), isNotNull);
        await tester.tap(find.text(label));
        await tester.pumpAndSettle();
        expect(_posted(h, '/pro/answers').single, {
          'command_id': isA<String>(),
          'answer': answer,
          'source': 'diploma_view',
          'presentation_ref': again['presentation_ref'],
        });
        expect(find.text(again['question']['body']), findsNothing);
        await tester.pumpWidget(const SizedBox.shrink());
      }
    },
  );
  testWidgets('a lost acknowledgement leaves the question open to an answer', (
    tester,
  ) async {
    final h = _pro(
      ['question_lit', 'chosen_lit'],
      onPost: (path) => path == '/pro/presentations'
          ? (null, 0)
          : (proEnvelope('chosen_lit'), 200),
    );
    await mountMember(tester, h);
    await tester.pumpAndSettle();
    expect(
      find.text(
        proEnvelope('question_lit')['data']['question']['question']['body'],
      ),
      findsOneWidget,
    );
    expect(find.text(_bootstrap('technical_failed')), findsNothing);
    await tester.tap(find.text('Ja'));
    await tester.pumpAndSettle();
    expect(_posted(h, '/pro/presentations'), hasLength(1));
    expect(_posted(h, '/pro/answers').single['presentation_ref'], isNull);
    expect(
      find.text(proEnvelope('chosen_lit')['data']['presentation']['body']),
      findsOneWidget,
    );
  });
  testWidgets(
    'an answer that never arrived is given again as the same command',
    (tester) async {
      var arrives = false;
      final h = MemberHarness((r) {
        if (r.path.endsWith('presentation-texts')) {
          return (proFixture['bootstrap'], 200);
        }
        if (r.path.contains('/commands/')) {
          return (
            {
              'detail': {
                'code': 'pro_command_not_found',
                'facts': {},
                'message': 'Något registrerat utfall kunde inte hittas nu.',
              },
            },
            404,
          );
        }
        if (r.method == 'POST') {
          return arrives ? (proEnvelope('chosen_lit'), 200) : (null, 0);
        }
        return (
          proEnvelope(arrives ? 'chosen_lit' : 'question_shown_lit'),
          200,
        );
      });
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Ja'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(_bootstrap('retry')));
      await tester.pumpAndSettle();
      final first = _posted(h, '/pro/answers').single['command_id'];
      expect(h.requests.map((r) => r.path), contains('/pro/commands/$first'));
      expect(_press(tester, 'Ja'), isNotNull);
      arrives = true;
      await tester.tap(find.text('Ja'));
      await tester.pumpAndSettle();
      expect(_posted(h, '/pro/answers').map((r) => r['command_id']), [
        first,
        first,
      ]);
      expect(
        find.text(proEnvelope('chosen_lit')['data']['presentation']['body']),
        findsOneWidget,
      );
    },
  );
  testWidgets('the application is sent from the diploma view', (tester) async {
    final h = _pro([
      'chosen_lit',
      'applied',
    ], onPost: (_) => (proEnvelope('applied'), 200));
    await mountMember(tester, h);
    await tester.pumpAndSettle();
    expect(_press(tester, 'Skicka ansökan'), isNull);
    await tester.tap(find.text('Läs villkoren'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byType(CheckboxListTile));
    await tester.tap(find.byType(CheckboxListTile));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Skicka ansökan'));
    await tester.tap(find.text('Skicka ansökan'));
    await tester.pumpAndSettle();
    final target = (proEnvelope('chosen_lit')['data']['actions'] as List)
        .singleWhere((a) => a['kind'] == 'submit_application')['target'];
    expect(
      _posted(h, '/pro/applications/${target['application_ref']}/submissions'),
      [
        {
          'command_id': isA<String>(),
          'source': 'diploma_view',
          'terms_version_ref': target['terms_version_ref'],
          'document_sha256': target['document_sha256'],
          'terms_accepted': true,
        },
      ],
    );
    expect(
      find.text(proEnvelope('applied')['data']['presentation']['body']),
      findsOneWidget,
    );
  });
  testWidgets(
    'the account starts on the member\'s own request under the diploma, after its confirmation',
    (tester) async {
      final started = jsonDecode(
        File('test/fixtures/dpp_m06/connect.json').readAsStringSync(),
      )['cases']['creating'];
      final connect = MemberHarness((r) => (started, 201));
      final pro = _pro(['active_lit']);
      await mountMember(
        tester,
        pro,
        connectRepository: ConnectAccountRepository(connect.dio),
      );
      await tester.pumpAndSettle();
      final request = proEnvelope(
        'active_lit',
      )['data']['account']['actions'].single;
      final label = request['presentation']['label'] as String;
      Future<void> open() async {
        await tester.ensureVisible(find.text(label));
        await tester.tap(find.text(label));
        await tester.pumpAndSettle();
        expect(
          find.descendant(
            of: find.byType(AlertDialog),
            matching: find.text(request['presentation']['confirmation']),
          ),
          findsOneWidget,
        );
        expect(connect.requests, isEmpty);
      }

      await open();
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(connect.requests, isEmpty);

      await open();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text(label),
        ),
      );
      await tester.pumpAndSettle();
      expect(connect.requests.single.method, 'POST');
      expect(connect.requests.single.path, '/connect-account/teacher-requests');
      expect(connect.requests.single.data, {
        'command_id': isA<String>(),
        'context': 'diploma_view',
        'context_ref': proFixture['context']['course_family_id'],
      });
      expect(
        find.text(started['data']['presentation']['body']),
        findsOneWidget,
      );
      expect(find.text(label), findsNothing);
    },
  );
  testWidgets(
    'missing fact-free bootstrap retains a retry without invented Pro wording',
    (tester) async {
      var failed = false;
      final h = MemberHarness((r) {
        if (!failed) {
          failed = true;
          return (null, 0);
        }
        return (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('declined'),
          200,
        );
      });
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('pro-member-bootstrap-retry')),
        findsOneWidget,
      );
      expect(find.byType(Text), findsNothing);
      await tester.tap(
        find.byKey(const ValueKey('pro-member-bootstrap-retry')),
      );
      await tester.pumpAndSettle();
      expect(
        find.text(proEnvelope('declined')['data']['presentation']['body']),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'composed Pro host keeps only the Connect outcome id through a private-state pause',
    (tester) async {
      final pendingWrite = Completer<(Object?, int)>();
      final connect = MemberHarness(
        (r) => r.method == 'POST'
            ? pendingWrite.future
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
      final pro = MemberHarness(
        (r) => (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('active_creating'),
          200,
        ),
      );
      await mountMember(
        tester,
        pro,
        connectRepository: ConnectAccountRepository(connect.dio),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hämta status'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 10));
      final id = (connect.requests.single.data as Map)['command_id'];
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.text('Hämta status'), findsNothing);
      pendingWrite.complete((null, 0));
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(
        connect.requests.where((r) => r.method == 'GET').first.path,
        '/connect-account/commands/$id',
      );
      expect(connect.requests.where((r) => r.method == 'POST'), hasLength(1));
    },
  );
  testWidgets(
    'app pause clears the private projection and resume reads the current host again',
    (tester) async {
      final h = MemberHarness(
        (r) => (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('active'),
          200,
        ),
      );
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      final body = proEnvelope('active')['data']['presentation']['body'];
      expect(find.text(body), findsOneWidget);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.text(body), findsNothing);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.text(body), findsOneWidget);
      expect(h.requests.where((r) => r.path == '/pro/me'), hasLength(2));
    },
  );
  testWidgets(
    'pending question shows controlled recovery and never acknowledges or answers',
    (tester) async {
      final h = MemberHarness(
        (r) => (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('question_pending'),
          200,
        ),
      );
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      expect(
        find.text(
          proEnvelope(
            'question_pending',
          )['data']['question']['question']['body'],
        ),
        findsNothing,
      );
      expect(find.text(_bootstrap('technical_failed')), findsOneWidget);
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    },
  );
  testWidgets(
    'an answered question is never asked again, not even under a later diploma',
    (tester) async {
      final h = MemberHarness(
        (r) => (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('declined_later_diploma'),
          200,
        ),
      );
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      expect(
        find.text(
          proEnvelope('declined_later_diploma')['data']['presentation']['body'],
        ),
        findsOneWidget,
      );
      expect(find.byType(CheckboxListTile), findsNothing);
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    },
  );
  testWidgets(
    'terms can be read but pending acceptance prevents checkbox and submission',
    (tester) async {
      var submitted = false;
      final h = MemberHarness((r) {
        if (r.path.endsWith('presentation-texts')) {
          return (proFixture['bootstrap'], 200);
        }
        if (r.path.endsWith('/current')) return (proEnvelope('terms'), 200);
        if (r.method == 'POST') {
          submitted = true;
          return (proEnvelope('applied'), 200);
        }
        return (proEnvelope(submitted ? 'applied' : 'chosen'), 200);
      });
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      final actions = proEnvelope('chosen')['data']['actions'] as List;
      final viewLabel = actions.singleWhere(
        (a) => a['kind'] == 'view_application_terms',
      )['presentation']['label'];
      final submitLabel = actions.singleWhere(
        (a) => a['kind'] == 'submit_application',
      )['presentation']['label'];
      expect(find.byType(CheckboxListTile), findsNothing);
      expect(find.text(submitLabel), findsNothing);
      await tester.tap(find.text(viewLabel));
      await tester.pumpAndSettle();
      expect(
        tester.widget<ProTermsText>(find.byType(ProTermsText)).body,
        proEnvelope('terms')['data']['presentation']['body'],
      );
      expect(find.text('Ansökningsvillkor för Aveli Pro'), findsOneWidget);
      expect(submitted, isFalse);
      final writes = h.requests.where((r) => r.method == 'POST').toList();
      expect(writes, isEmpty);
      expect(find.byType(CheckboxListTile), findsNothing);
    },
  );
  testWidgets('410 removes Pro entirely without changing host content', (
    tester,
  ) async {
    final h = MemberHarness(
      (r) => r.path.endsWith('presentation-texts')
          ? (proFixture['bootstrap'], 200)
          : ({'detail': 'pro_surface_not_lit'}, 410),
    );
    await mountMember(tester, h);
    await tester.pumpAndSettle();
    expect(find.byType(Text), findsNothing);
    expect(find.byType(LinearProgressIndicator), findsNothing);
  });
  testWidgets(
    'logout clears private state and a late reply cannot restore it',
    (tester) async {
      final delayed = Completer<(Object?, int)>();
      final h = MemberHarness(
        (r) => r.path.endsWith('presentation-texts')
            ? (proFixture['bootstrap'], 200)
            : delayed.future,
      );
      final container = await mountMember(tester, h);
      container.read(_session.notifier).state =
          const AuthSessionScope.anonymous();
      await tester.pump();
      delayed.complete((proEnvelope('active'), 200));
      await tester.pumpAndSettle();
      expect(find.byType(Text), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'family change discards a late projection from the previous host',
    (tester) async {
      final previous = Completer<(Object?, int)>();
      final original = proFixture['context']['course_family_id'];
      final h = MemberHarness(
        (r) => r.path.endsWith('presentation-texts')
            ? (proFixture['bootstrap'], 200)
            : r.queryParameters['course_family_id'] == original
            ? previous.future
            : (proEnvelope('declined_later_diploma'), 200),
      );
      final container = await mountMember(tester, h);
      container.read(_hostRef.notifier).state = 'another-family';
      await tester.pump();
      await tester.pump();
      await tester.pumpAndSettle();
      previous.complete((proEnvelope('active'), 200));
      await tester.pumpAndSettle();
      expect(
        find.text(proEnvelope('active')['data']['presentation']['body']),
        findsNothing,
      );
      expect(
        find.text(
          proEnvelope('declined_later_diploma')['data']['presentation']['body'],
        ),
        findsOneWidget,
      );
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    },
  );
  testWidgets('401 and 403 clear previously rendered member controls', (
    tester,
  ) async {
    for (final status in [401, 403]) {
      final h = MemberHarness(
        (r) => r.path.endsWith('presentation-texts')
            ? (proFixture['bootstrap'], 200)
            : ({'detail': 'entry'}, status),
      );
      await mountMember(tester, h);
      await tester.pumpAndSettle();
      expect(find.byType(Text), findsNothing);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
