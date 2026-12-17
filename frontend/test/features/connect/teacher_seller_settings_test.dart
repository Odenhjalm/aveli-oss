import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/release/connect_link_certification.dart';
import 'package:aveli/features/connect/member/connect_account_providers.dart';
import 'package:aveli/features/connect/member/connect_account_repository.dart';
import 'package:aveli/features/connect/member/teacher_seller_settings.dart';
import '../pro/member/pro_member_contract_test.dart' show MemberHarness;

final fixture =
    jsonDecode(File('test/fixtures/dpp_m06/connect.json').readAsStringSync())
        as Map<String, dynamic>;
const subject = '00000000-0000-4000-8000-000000000123';
Map<String, dynamic> envelope({bool started = false}) {
  final e =
      jsonDecode(jsonEncode(fixture['cases']['ready'])) as Map<String, dynamic>;
  e['data']['status'] = started ? 'ready' : 'not_started';
  e['data']['presentation'] = {
    'title': 'Säljarkonto',
    'body': started ? 'Kontot är redo.' : 'Förbered ditt säljarkonto.',
  };
  e['data']['actions'] = started
      ? []
      : [
          {
            'kind': 'prepare_teacher_account',
            'target': {'context': 'teacher_settings', 'context_ref': subject},
            'presentation': {
              'label': 'Förbered mitt säljarkonto',
              'confirmation':
                  'Skicka din e-postadress till Stripe för att förbereda kontot.',
            },
          },
        ];
  return e;
}

Future<void> mount(
  WidgetTester tester,
  MemberHarness h, {
  bool returned = false,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        connectExternalLinkAllowedProvider.overrideWithValue(false),
        authSessionScopeProvider.overrideWith(
          (ref) => const AuthSessionScope.authenticated(
            userId: subject,
            generation: 1,
          ),
        ),
        connectAccountRepositoryProvider.overrideWithValue(
          ConnectAccountRepository(h.dio),
        ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: TeacherSellerSettings(subjectId: subject, returned: returned),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('a teacher without an account step sees no empty card', (
    tester,
  ) async {
    final h = MemberHarness(
      (r) => r.path.endsWith('/texts')
          ? (fixture['bootstrap'], 200)
          : ({...envelope(), 'data': null}, 200),
    );
    await mount(tester, h);
    expect(find.byType(Card), findsNothing);
    expect(find.byType(Text), findsNothing);
  });
  testWidgets(
    'reading creates nothing; explicit confirmation posts own teacher request',
    (tester) async {
      final h = MemberHarness(
        (r) => r.path.endsWith('/texts')
            ? (fixture['bootstrap'], 200)
            : (envelope(started: r.method == 'POST'), 200),
      );
      await mount(tester, h);
      expect(h.requests.every((r) => r.method == 'GET'), isTrue);
      await tester.tap(find.text('Förbered mitt säljarkonto'));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Skicka din e-postadress till Stripe för att förbereda kontot.',
        ),
        findsOneWidget,
      );
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.text('Förbered mitt säljarkonto'),
        ),
      );
      await tester.pumpAndSettle();
      final post = h.requests.where((r) => r.method == 'POST').single;
      expect(post.path, '/connect-account/teacher-requests');
      expect((post.data as Map).keys.toSet(), {
        'command_id',
        'context',
        'context_ref',
      });
      expect(post.data['context'], 'teacher_settings');
      expect(post.data['context_ref'], subject);
      expect(find.text('Kontot är redo.'), findsOneWidget);
    },
  );
  testWidgets('Stripe return refreshes status without creating an account', (
    tester,
  ) async {
    final h = MemberHarness(
      (r) => r.path.endsWith('/texts')
          ? (fixture['bootstrap'], 200)
          : (envelope(started: true), 200),
    );
    await mount(tester, h, returned: true);
    final writes = h.requests.where((r) => r.method == 'POST').toList();
    expect(writes, hasLength(1));
    expect(writes.single.path, '/connect-account/status-refreshes');
    expect(writes.single.data['context'], 'teacher_settings');
    expect(find.text('Kontot är redo.'), findsOneWidget);
  });
}
