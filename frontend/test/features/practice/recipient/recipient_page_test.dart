import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/practice/recipient/recipient_controller.dart';
import 'package:aveli/features/practice/recipient/recipient_page.dart';
import 'recipient_models_test.dart' show recipientFixture, recipientData;
import 'recipient_repository_test.dart' show RecipientHarness, responseAction;
import 'package:aveli/features/practice/recipient/recipient_repository.dart';

final responseTarget = RecipientTarget(
  'response',
  recipientData('response_empty')['booking_ref'] as String,
);
const responseNote = 'Syntetisk egen anteckning.';
Object refusal() => {
  'detail': {
    'code': 'practice_not_found',
    'facts': {},
    'message': 'Syntetisk vägran.',
  },
};

Future<void> mount(
  WidgetTester tester,
  RecipientHarness harness, {
  RecipientTarget? target,
  int generation = 1,
  bool authenticated = true,
  bool settle = true,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        recipientRepositoryProvider.overrideWithValue(harness.repository),
        authSessionScopeProvider.overrideWithValue(
          authenticated
              ? AuthSessionScope.authenticated(
                  userId: 'synthetic-recipient',
                  generation: generation,
                )
              : const AuthSessionScope.anonymous(),
        ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: PracticeRecipientView(target: target ?? responseTarget),
          ),
        ),
      ),
    ),
  );
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

RecipientHarness harness(
  FutureOr<(Object?, int)> Function(RequestOptions) reply,
) => RecipientHarness((r) {
  if (r.path == '/practice/presentation-texts') {
    return (recipientFixture('bootstrap'), 200);
  }
  return reply(r);
});

Future<void> chooseAnswers(WidgetTester tester) async {
  await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'Ja').first);
  await tester.tap(find.widgetWithText(ChoiceChip, 'Ja').first);
  await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'Nej').last);
  await tester.tap(find.widgetWithText(ChoiceChip, 'Nej').last);
  await tester.pump();
}

Future<void> submit(WidgetTester tester) async {
  await tester.ensureVisible(find.byType(FilledButton).first);
  await tester.tap(find.byType(FilledButton).first);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('closed notes keep structured recipient answers usable', (
    tester,
  ) async {
    final closed = recipientFixture('response_empty');
    closed['data']['note_collection_open'] = false;
    closed['data']['questions']['note_help'] =
        'Privata anteckningar är inte öppna i den här versionen.';
    final h = harness(
      (r) => r.method == 'POST'
          ? (recipientFixture('training_receipt'), 200)
          : (closed, 200),
    );
    await mount(tester, h);
    expect(find.byKey(const ValueKey('recipient-note')), findsNothing);
    expect(find.byType(TextField), findsNothing);
    expect(
      find.text('Privata anteckningar är inte öppna i den här versionen.'),
      findsOneWidget,
    );
    await chooseAnswers(tester);
    await submit(tester);
    final body = h.requests.singleWhere((r) => r.method == 'POST').data as Map;
    expect(body['held_as_booked'], true);
    expect(body['recommends_provider'], false);
    expect(body['note'], isNull);
  });

  test(
    'confirmed entry denial discards private command body; only opaque outcome lookup remains',
    () async {
      final h = harness((r) => (refusal(), r.method == 'POST' ? 403 : 404));
      final controller = RecipientController(
        h.repository,
        responseTarget,
        'actor#1',
      );
      final command = RecipientCommand.fromAction(
        responseAction('respond'),
        held: true,
        recommends: true,
        note: 'Private payload',
      );
      await controller.send(command);
      expect(controller.pending, isNull);
      expect(controller.unresolved, isTrue);
      expect(controller.data, isNull);
      expect(controller.response, isNull);
      expect(controller.result, isNull);
      await controller.retryCommand();
      expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      expect(h.requests.last.path, '/practice/commands/${command.id}');
      expect(controller.unresolved, isTrue);
      controller.bind(responseTarget, null);
      expect(controller.unresolved, isFalse);
      controller.dispose();
    },
  );

  testWidgets(
    'questions have no implicit answers; family attestation is initially unchecked and false remains sendable',
    (tester) async {
      var sent = false;
      final h = harness((r) {
        if (r.method == 'POST') {
          sent = true;
          return (recipientFixture('training_receipt'), 200);
        }
        return (
          recipientFixture(sent ? 'response_submitted' : 'response_empty'),
          200,
        );
      });
      await mount(tester, h);
      expect(
        tester.widget<CheckboxListTile>(find.byType(CheckboxListTile)).value,
        isFalse,
      );
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull,
      );
      await chooseAnswers(tester);
      await submit(tester);
      final body =
          h.requests.singleWhere((r) => r.method == 'POST').data as Map;
      expect(body['held_as_booked'], true);
      expect(body['recommends_provider'], false);
      expect(body['not_family_attestation'], false);
      expect(body['note'], null);
      expect(
        find.text(recipientData('training_receipt')['presentation']['body']),
        findsWidgets,
      );
    },
  );

  testWidgets(
    '500 Unicode code points may submit; 501 disables without silently truncating private note',
    (tester) async {
      final h = harness((r) => (recipientFixture('response_empty'), 200));
      await mount(tester, h);
      await chooseAnswers(tester);
      await tester.enterText(find.byType(TextField), '🦉' * 500);
      await tester.pump();
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNotNull,
      );
      await tester.enterText(find.byType(TextField), '🦉' * 501);
      await tester.pump();
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull,
      );
      expect(
        tester
            .widget<TextField>(find.byType(TextField))
            .controller!
            .text
            .runes
            .length,
        501,
      );
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    },
  );

  testWidgets(
    'uncertain command reads 404 then retries the identical body and id',
    (tester) async {
      var writes = 0, sent = false;
      final h = harness((r) {
        if (r.path.startsWith('/practice/commands/')) return (refusal(), 404);
        if (r.method == 'POST') {
          if (writes++ == 0) throw StateError('synthetic lost response');
          sent = true;
          return (recipientFixture('training_receipt'), 200);
        }
        return (
          recipientFixture(sent ? 'response_submitted' : 'response_empty'),
          200,
        );
      });
      await mount(tester, h);
      await chooseAnswers(tester);
      await tester.enterText(find.byType(TextField), 'Private draft');
      await submit(tester);
      await tester.ensureVisible(find.text('Hämta registrerat utfall'));
      await tester.tap(find.text('Hämta registrerat utfall'));
      await tester.pumpAndSettle();
      expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      await tester.ensureVisible(find.text('Försök igen'));
      await tester.tap(find.text('Försök igen'));
      await tester.pumpAndSettle();
      final writesSent = h.requests.where((r) => r.method == 'POST').toList();
      expect(writesSent, hasLength(2));
      expect(writesSent[0].data, writesSent[1].data);
      expect((writesSent[1].data as Map)['note'], 'Private draft');
    },
  );

  testWidgets(
    'R receipt displays processing separately and never claims counted success',
    (tester) async {
      final h = harness((r) => (recipientFixture('pending_receipt'), 200));
      await mount(
        tester,
        h,
        target: RecipientTarget(
          'receipt',
          recipientData('pending_receipt')['receipt_ref'] as String,
        ),
      );
      final data = recipientData('pending_receipt');
      expect(find.text(data['presentation']['body']), findsOneWidget);
      expect(
        find.text(data['processing_presentation']['body']),
        findsOneWidget,
      );
      expect(
        find.text(recipientData('counted_receipt')['presentation']['body']),
        findsNothing,
      );
    },
  );

  for (final phoneVisible in [true, false]) {
    testWidgets(
      'booking composes own response read when phone visibility is $phoneVisible',
      (tester) async {
        final booking = recipientFixture('response_booking');
        booking['data']['phone']['visible_until'] = DateTime.now()
            .toUtc()
            .add(Duration(hours: phoneVisible ? 1 : -1))
            .toIso8601String();
        final h = harness(
          (r) => (
            r.path.endsWith('/response')
                ? recipientFixture('response_empty')
                : booking,
            200,
          ),
        );
        await mount(
          tester,
          h,
          target: RecipientTarget(
            'booking',
            recipientData('response_booking')['booking_ref'] as String,
          ),
        );
        expect(
          h.requests.any(
            (r) => r.path.endsWith(
              '/${recipientData('response_booking')['booking_ref']}/response',
            ),
          ),
          isTrue,
        );
        expect(find.text('Skicka svar'), findsOneWidget);
        expect(find.text('Visa mitt svar'), findsNothing);
        expect(
          find.text('+46701740605'),
          phoneVisible ? findsOneWidget : findsNothing,
        );
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }

  testWidgets(
    'hidden phone projection stays absent and closed response window offers no submit',
    (tester) async {
      final h = harness(
        (r) => (
          recipientFixture(
            r.path.endsWith('/response')
                ? 'response_window_closed'
                : 'contact_hidden_booking',
          ),
          200,
        ),
      );
      await mount(
        tester,
        h,
        target: RecipientTarget(
          'booking',
          recipientData('contact_hidden_booking')['booking_ref'] as String,
        ),
      );
      expect(find.text('+46701740605'), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
      expect(find.byType(TextField), findsNothing);
    },
  );

  testWidgets(
    'session change clears draft and rejects late private response from previous generation',
    (tester) async {
      final late = Completer<(Object?, int)>();
      var reads = 0;
      final h = harness((r) => reads++ == 0 ? late.future : (refusal(), 403));
      await mount(tester, h, settle: false);
      for (var i = 0; i < 20 && reads == 0; i++) {
        await tester.pump(const Duration(milliseconds: 10));
      }
      expect(reads, 1);
      await mount(tester, h, generation: 2, settle: false);
      late.complete((recipientFixture('response_submitted'), 200));
      await tester.pumpAndSettle();
      expect(find.text(responseNote), findsNothing);
      expect(find.byType(TextField), findsNothing);
    },
  );

  testWidgets(
    'logout removes private note, form draft and actions immediately',
    (tester) async {
      final h = harness((r) => (recipientFixture('response_submitted'), 200));
      await mount(tester, h);
      await tester.ensureVisible(find.text('Ändra min privata anteckning'));
      await tester.tap(find.text('Ändra min privata anteckning'));
      await tester.pump();
      await tester.enterText(
        find.byType(TextField),
        'Draft that must disappear',
      );
      await mount(tester, h, authenticated: false);
      expect(find.text(responseNote), findsNothing);
      expect(find.text('Draft that must disappear'), findsNothing);
      expect(find.byType(TextField), findsNothing);
    },
  );

  testWidgets(
    'target change rejects late old receipt and shows only current refusal',
    (tester) async {
      final late = Completer<(Object?, int)>();
      final h = harness(
        (r) => r.path.endsWith('/old') ? late.future : (refusal(), 404),
      );
      await mount(
        tester,
        h,
        target: const RecipientTarget('receipt', 'old'),
        settle: false,
      );
      for (
        var i = 0;
        i < 20 && !h.requests.any((r) => r.path.endsWith('/old'));
        i++
      ) {
        await tester.pump(const Duration(milliseconds: 10));
      }
      await mount(
        tester,
        h,
        target: const RecipientTarget('receipt', 'new'),
        settle: false,
      );
      late.complete((recipientFixture('pending_receipt'), 200));
      await tester.pumpAndSettle();
      expect(
        find.text(recipientData('pending_receipt')['presentation']['body']),
        findsNothing,
      );
      expect(find.text('Syntetisk vägran.'), findsOneWidget);
    },
  );

  testWidgets(
    'note-only edit and withdrawal issue distinct actions and clear old private draft',
    (tester) async {
      var stage = 0;
      final h = harness((r) {
        if (r.method == 'POST') {
          final noteOnly = (r.data as Map)['kind'] == 'note_revision';
          stage = noteOnly ? 1 : 2;
          return (
            recipientFixture(noteOnly ? 'note_receipt' : 'withdrawal_receipt'),
            200,
          );
        }
        return (
          recipientFixture(
            stage == 2
                ? 'response_withdrawn'
                : stage == 1
                ? 'response_note_updated'
                : 'response_submitted',
          ),
          200,
        );
      });
      await mount(tester, h);
      await tester.ensureVisible(find.text('Ändra min privata anteckning'));
      await tester.tap(find.text('Ändra min privata anteckning'));
      await tester.pump();
      expect(find.byType(ChoiceChip), findsNothing);
      await tester.enterText(find.byType(TextField), 'New own note');
      await submit(tester);
      expect(
        (h.requests.singleWhere((r) => r.method == 'POST').data as Map)
            .containsKey('held_as_booked'),
        isFalse,
      );
      await tester.ensureVisible(find.text('Ta tillbaka mitt svar'));
      await tester.tap(find.text('Ta tillbaka mitt svar'));
      await tester.pumpAndSettle();
      final withdrawal =
          h.requests.lastWhere((r) => r.method == 'POST').data as Map;
      expect(withdrawal.keys.toSet(), {
        'command_id',
        'kind',
        'expected_response_ref',
      });
      expect(find.text('New own note'), findsNothing);
      expect(find.byType(TextField), findsNothing);
    },
  );
  testWidgets(
    'well-formed response for another booking shows controlled recovery without private data',
    (tester) async {
      final mismatched = recipientFixture('response_submitted');
      (mismatched['data'] as Map)['booking_ref'] = 'other-booking';
      final h = harness((r) => (mismatched, 200));
      await mount(tester, h);
      expect(find.text(responseNote), findsNothing);
      expect(find.byType(TextField), findsNothing);
      expect(find.text('Ta tillbaka mitt svar'), findsNothing);
      expect(
        find.text(
          'Svaret kunde inte läsas. Hämta det aktuella läget innan du försöker igen.',
        ),
        findsOneWidget,
      );
    },
  );
}
