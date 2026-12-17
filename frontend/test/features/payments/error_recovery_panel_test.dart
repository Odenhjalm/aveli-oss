import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/booking_money_sheet.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const texts = {
  'recovery.title': 'Återbetalning vid fel',
  'recovery.intro': 'Hämta bokningen med den referens köparen uppger.',
  'recovery.ref.label': 'Bokningsreferens',
  'action.lookup': 'Hämta bokningen',
  'recovery.not_offered': 'Bokningen kan inte återbetalas som fel.',
  'action.recover_error': 'Återbetala vid fel',
  'error_reason.selector': 'Vilket fel?',
  'error_reason.duplicate_payment': 'Dubbel betalning',
  'error_reason.wrong_amount': 'Fel belopp',
  'error_reason.wrong_booking': 'Fel bokning',
  'error_reason.operator_error': 'Fel i handläggningen',
  'confirm.recover_error': 'Köparen får hela beloppet tillbaka.',
  'recovery.recorded': 'Felet är registrerat.',
  'label.booking_ref': 'Bokningsreferens: {ref}',
  'state.paid': 'Betald',
  'state.refunding': 'Återbetalning begärd',
  'confirm.no': 'Avbryt',
};

const ref = '11111111-2222-3333-4444-555555555555';

BookingMoney booking(String state, List<String> actions) =>
    BookingMoney.fromJson({
      'reservation_id': ref,
      'state': state,
      'viewer': 'reviewer',
      'starts_at': '2026-12-10T09:00:00Z',
      'price_ore': 60000,
      'actions': actions,
    });

class RecoveryRepo extends TeacherSessionRepository {
  RecoveryRepo({this.refuse = false, this.offered = true}) : super(Dio());
  final bool refuse, offered;
  final looked = <String>[];
  final recovered = <(String, String)>[];
  var reloads = 0;

  @override
  Future<(BookingMoney, Map<String, String>)> reviewBooking(String r) async {
    looked.add(r);
    if (refuse) {
      throw const TeacherSessionRefusal(
        'session_money_not_found',
        'Det du söker kunde inte hittas.',
        404,
      );
    }
    return (
      booking(
        recovered.isEmpty ? 'paid' : 'refunding',
        offered && recovered.isEmpty ? const ['recover_error'] : const [],
      ),
      texts,
    );
  }

  @override
  Future<BookingMoney> recoverError(
    String r,
    String errorReason, {
    required String commandId,
  }) async {
    recovered.add((r, errorReason));
    return booking('refunding', const []);
  }
}

Future<void> open(WidgetTester tester, RecoveryRepo repo) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [teacherSessionRepositoryProvider.overrideWithValue(repo)],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: ErrorRecoveryPanel(
              texts: texts,
              onRecorded: () async => repo.reloads++,
            ),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('Återbetalning vid fel'));
  await tester.pumpAndSettle();
  await tester.enterText(
    find.byKey(const Key('error-recovery-ref')),
    '  $ref ',
  );
  await tester.tap(find.byKey(const Key('error-recovery-lookup')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'the reviewer reads the booking, chooses an error and confirms before anything is sent',
    (tester) async {
      final repo = RecoveryRepo();
      await open(tester, repo);
      expect(repo.looked, [ref]);
      expect(find.text('2026-12-10 10:00'), findsOneWidget);
      expect(find.text('600 kr'), findsOneWidget);
      expect(find.text('Betald'), findsOneWidget);
      expect(find.textContaining('Bokningsreferens: '), findsNothing);

      await tester.tap(find.byKey(const Key('error-recovery-start')));
      await tester.pumpAndSettle();
      final submit = find.byKey(const Key('error-recovery-submit'));
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);
      expect(find.text('Köparen får hela beloppet tillbaka.'), findsOneWidget);
      await tester.tap(find.byKey(const Key('error-reason-wrong_amount')));
      await tester.pumpAndSettle();
      await tester.tap(submit);
      await tester.pumpAndSettle();

      expect(repo.recovered, [(ref, 'wrong_amount')]);
      expect(repo.reloads, 1);
      expect(find.text('Felet är registrerat.'), findsOneWidget);
      expect(find.text('Återbetalning begärd'), findsOneWidget);
      expect(find.byKey(const Key('error-recovery-start')), findsNothing);
    },
  );

  testWidgets('cancelling the reason dialog sends nothing', (tester) async {
    final repo = RecoveryRepo();
    await open(tester, repo);
    await tester.tap(find.byKey(const Key('error-recovery-start')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Avbryt'));
    await tester.pumpAndSettle();
    expect(repo.recovered, isEmpty);
  });

  testWidgets(
    'a booking the server does not offer shows why, without a button',
    (tester) async {
      await open(tester, RecoveryRepo(offered: false));
      expect(find.byKey(const Key('error-recovery-start')), findsNothing);
      expect(
        find.text('Bokningen kan inte återbetalas som fel.'),
        findsOneWidget,
      );
    },
  );

  testWidgets('a refusal shows the server message', (tester) async {
    await open(tester, RecoveryRepo(refuse: true));
    expect(find.text('Det du söker kunde inte hittas.'), findsOneWidget);
  });

  test('a party reads the booking ref to quote to Aveli', () {
    final buyer = BookingMoney.fromJson({
      'reservation_id': ref,
      'state': 'paid',
      'viewer': 'buyer',
      'actions': const <String>[],
    });
    expect(bookingMoneyLines(buyer, texts), contains('Bokningsreferens: $ref'));
  });
}
