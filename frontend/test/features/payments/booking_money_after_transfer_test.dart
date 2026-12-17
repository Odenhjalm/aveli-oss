import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/booking_money_sheet.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const texts = {
  'state.seller.transferred':
      'Din del har förts över till ditt konto hos Stripe.',
  'state.seller.refunding': 'Återbetalning begärd',
  'compensation.seller_debt':
      'Ditt konto hos Stripe saknar saldo för återtaget.',
  'payout.status.paid':
      'Kontots senast observerade bankutbetalning är genomförd',
  'label.payout_read_at': 'Avläst {at}.',
  'label.blocked_case': 'Överföringen har väntat i 14 dygn.',
  'label.exhausted.transfer':
      'Överföringen har inte gått igenom efter upprepade försök.',
  'action.refund_buyer': 'Hela beloppet tillbaka till köparen',
  'action.rerun': 'Kör om',
  'rerun.action_ref.label': 'Vad har du åtgärdat?',
  'confirm.case.refund_buyer': 'Köparen får hela beloppet tillbaka.',
  'confirm.yes': 'Ja',
  'confirm.no': 'Avbryt',
};

void main() {
  test(
    'the seller reads the own leg and the stored payout, the buyer neither',
    () {
      final seller = BookingMoney.fromJson({
        'reservation_id': 'r1',
        'state': 'transferred',
        'viewer': 'seller',
        'actions': [],
        'compensation': {'state': 'seller_debt', 'amount_ore': 48000},
        'account_bank_payout': {
          'status': 'paid',
          'read_at': '2026-11-30T12:00:00Z',
        },
      });
      final lines = bookingMoneyLines(seller, texts);
      expect(lines.first, texts['state.seller.transferred']);
      expect(lines, contains(texts['compensation.seller_debt']));
      expect(lines, contains(texts['payout.status.paid']));
      expect(lines.where((l) => l.startsWith('Avläst ')), hasLength(1));
      final buyer = BookingMoney.fromJson({
        'reservation_id': 'r1',
        'state': 'transferred',
        'viewer': 'buyer',
        'actions': ['object'],
        'compensation': null,
        'account_bank_payout': null,
      });
      expect(buyer.compensationState, isNull);
      expect(buyer.payoutStatus, isNull);
    },
  );

  testWidgets(
    'a blocked case offers only refund_buyer and an exhausted operation a re-run with the action taken',
    (tester) async {
      final decided = <(String, String)>[];
      final reruns = <(String, String, String)>[];
      final cases = [
        BookingMoney.fromJson({
          'reservation_id': 'b1',
          'state': 'release_blocked',
          'viewer': 'reviewer',
          'kind': 'blocked_release',
          'actions': ['refund_buyer'],
        }),
        BookingMoney.fromJson({
          'reservation_id': 'x1',
          'kind': 'exhausted',
          'state': 'blocked_release',
          'operation': 'transfer',
          'actions': ['rerun'],
        }),
      ];
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: MoneyCaseList(
                cases: cases,
                texts: texts,
                onDecided: (id, outcome) async => decided.add((id, outcome)),
                onRerun: (id, op, note) async => reruns.add((id, op, note)),
              ),
            ),
          ),
        ),
      );
      expect(find.text(texts['label.blocked_case']!), findsOneWidget);
      expect(find.byKey(const Key('case-uphold-b1')), findsNothing);
      await tester.tap(find.byKey(const Key('case-refund_buyer-b1')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('money-confirm-yes')));
      await tester.pumpAndSettle();
      expect(decided, [('b1', 'refund_buyer')]);
      expect(find.text(texts['label.exhausted.transfer']!), findsOneWidget);
      await tester.tap(find.byKey(const Key('rerun-x1')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const Key('rerun-action-ref')),
        'Kontot är klart',
      );
      await tester.tap(find.byKey(const Key('rerun-submit')));
      await tester.pumpAndSettle();
      expect(reruns, [('x1', 'transfer', 'Kontot är klart')]);
    },
  );
}
