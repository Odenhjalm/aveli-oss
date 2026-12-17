import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/booking_money_sheet.dart';
import 'package:aveli/features/payments/presentation/settlement_view.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const texts = {
  'settlement.sales': 'Försäljningar: {count} st, {amount}',
  'settlement.seller_share': 'Din andel av försäljningarna: {amount}',
  'settlement.fees': 'Avelis förmedlingsavgift: {amount}, varav moms {vat}',
  'settlement.refunds': 'Återbetalningar till köpare: {count} st, {amount}',
  'settlement.transfers':
      'Överfört till ditt konto hos Stripe: {count} st, {amount}',
  'settlement.reversals':
      'Tillbakatagit från ditt konto hos Stripe: {count} st, {amount}',
  'settlement.invoices': 'Fakturor från Aveli',
  'settlement.empty': 'Inga fakturor ännu.',
  'invoice.kind.invoice': 'Faktura',
  'invoice.kind.credit_note': 'Kreditfaktura',
  'invoice.number': 'Nummer {number}',
  'invoice.credits': 'Krediterar faktura {number}',
  'invoice.issued_on': 'Fakturadatum {at}',
  'invoice.issuer': 'Utfärdare',
  'invoice.vat_number': 'Momsregistreringsnummer {value}',
  'invoice.org_no': 'Organisationsnummer {value}',
  'invoice.recipient': 'Mottagare',
  'invoice.service':
      'Förmedlingsavgift för session {at} till totalpriset {price}',
  'invoice.net': 'Avgift utan moms: {amount}',
  'invoice.vat': 'Moms {rate} %: {amount}',
  'invoice.total':
      'Att betala: {amount}. Avgiften är redan innehållen ur köparens betalning.',
  'invoice.total.credit_note': 'Krediterat belopp: {amount}.',
  'action.close': 'Stäng',
  'settlement.debt': 'Skuld till Aveli: {amount}. Betala senast {at}.',
  'settlement.debt_overdue':
      'Skulden på {amount} är förfallen sedan {at}. Nya bokningar av dina sessioner är stoppade.',
  'label.debt_due': 'Betala skulden senast {at}.',
  'compensation.seller_debt':
      'Ditt konto hos Stripe saknar saldo för återtaget.',
  'label.seller_debt':
      'Säljarens konto hos Stripe saknade saldo för återtaget.',
  'action.write_off_debt': 'Skriv av säljarskulden',
  'confirm.case.write_off_debt': 'Hela beloppet bokförs som Avelis kostnad.',
  'confirm.yes': 'Ja',
  'confirm.no': 'Avbryt',
};

final invoiceJson = {
  'invoice_id': 'i1',
  'number': 7,
  'kind': 'invoice',
  'issued_on': '2026-12-02',
  'credits_number': null,
  'reservation_id': 'r1',
  'session_starts_at': '2026-12-01T09:00:00Z',
  'session_price_ore': 60000,
  'fee_ore': 12000,
  'net_ore': 9600,
  'vat_ore': 2400,
  'rate_bp': 2500,
  'issuer': {
    'name': 'Exempelbolag AB',
    'org_no': '000000-0000',
    'address': 'Exempelgatan 1, 000 00 Teststad',
    'vat_number': 'SE000000000001',
  },
  'recipient': {
    'name': 'Exempel AB',
    'org_no': '556000-0000',
    'address': 'Gatan 1',
  },
};

class SettlementRepo extends TeacherSessionRepository {
  SettlementRepo({this.dark = false, this.debt = false}) : super(Dio());
  final bool dark, debt;
  final months = <String>[];

  @override
  Future<(Map<String, Map<String, int>>, List<SellerDebt>, Map<String, String>)>
  statement(String month) async {
    if (dark) throw const TeacherSessionsDark();
    months.add(month);
    return (
      {
        'sales': {'count': 2, 'gross_ore': 120000, 'seller_share_ore': 96000},
        'refunds': {'count': 1, 'amount_ore': 60000},
        'transfers': {'count': 1, 'amount_ore': 48000},
        'reversals': {'count': 0, 'amount_ore': 0},
        'fees': {
          'invoices': 1,
          'credit_notes': 0,
          'fee_ore': 12000,
          'vat_ore': 2400,
        },
      },
      [
        if (debt)
          SellerDebt.fromJson({
            'reservation_id': 'd9',
            'amount_ore': 48000,
            'due_at': '2026-11-20T10:00:00Z',
            'overdue': true,
          }),
      ],
      texts,
    );
  }

  @override
  Future<TeacherSessionPage<FeeInvoice>> feeInvoices() async =>
      TeacherSessionPage([FeeInvoice.fromJson(invoiceJson)], texts);
}

Widget host(TeacherSessionRepository repo, Widget child) => ProviderScope(
  overrides: [teacherSessionRepositoryProvider.overrideWithValue(repo)],
  child: MaterialApp(home: Scaffold(body: child)),
);

void main() {
  test('Amounts in öre display in Swedish kronor', () {
    expect(kronor(123456), '1 234,56 kr');
    expect(kronor(-2400), '−24,00 kr');
    expect(kronor(0), '0,00 kr');
  });

  test(
    'an invoice shows issuer, VAT number, net, VAT inside the fee and the total',
    () {
      final lines = feeInvoiceLines(FeeInvoice.fromJson(invoiceJson), texts);
      expect(lines.first, 'Faktura · Nummer 7');
      expect(lines, contains('Momsregistreringsnummer SE000000000001'));
      expect(lines, contains('Avgift utan moms: 96,00 kr'));
      expect(lines, contains('Moms 25 %: 24,00 kr'));
      expect(lines, contains('Mottagare: Exempel AB, 556000-0000, Gatan 1'));
      expect(lines.last, startsWith('Att betala: 120,00 kr.'));
    },
  );

  testWidgets('the seller reads the month and opens an invoice', (
    tester,
  ) async {
    final repo = SettlementRepo();
    await tester.pumpWidget(
      host(
        repo,
        SettlementView(darkNotice: 'mörk', now: () => DateTime(2026, 12, 15)),
      ),
    );
    await tester.pumpAndSettle();
    expect(repo.months, ['2026-12']);
    expect(find.text('Försäljningar: 2 st, 1 200,00 kr'), findsOneWidget);
    expect(
      find.text('Avelis förmedlingsavgift: 120,00 kr, varav moms 24,00 kr'),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('fee-invoice-7')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('fee-invoice-detail')), findsOneWidget);
    expect(find.text('Moms 25 %: 24,00 kr'), findsOneWidget);
  });

  testWidgets('a dark surface shows the notice', (tester) async {
    await tester.pumpWidget(
      host(
        SettlementRepo(dark: true),
        const SettlementView(darkNotice: 'Bokningar är inte öppna ännu.'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Bokningar är inte öppna ännu.'), findsOneWidget);
  });

  testWidgets('an open seller debt offers the write-off after a confirmation', (
    tester,
  ) async {
    final decided = <(String, String)>[];
    final debt = BookingMoney.fromJson({
      'reservation_id': 'd1',
      'state': 'refunding',
      'viewer': 'reviewer',
      'kind': 'seller_debt',
      'actions': ['write_off_debt'],
      'compensation': {'state': 'seller_debt', 'amount_ore': 48000},
    });
    await tester.pumpWidget(
      host(
        SettlementRepo(),
        MoneyCaseList(
          cases: [debt],
          texts: texts,
          onDecided: (id, o) async => decided.add((id, o)),
        ),
      ),
    );
    expect(find.text(texts['label.seller_debt']!), findsOneWidget);
    await tester.tap(find.byKey(const Key('case-write_off_debt-d1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('money-confirm-yes')));
    await tester.pumpAndSettle();
    expect(decided, [('d1', 'write_off_debt')]);
  });

  testWidgets('an overdue debt is shown first with the stop of new bookings', (
    tester,
  ) async {
    await tester.pumpWidget(
      host(
        SettlementRepo(debt: true),
        SettlementView(darkNotice: 'mörk', now: () => DateTime(2026, 12, 15)),
      ),
    );
    await tester.pumpAndSettle();
    final text = tester
        .widget<Text>(find.byKey(const Key('seller-debt-d9')))
        .data!;
    expect(
      text,
      startsWith('Skulden på 480,00 kr är förfallen sedan 2026-11-20'),
    );
    expect(text, contains('Nya bokningar av dina sessioner är stoppade.'));
  });

  test('the seller reads when the open debt is due', () {
    final m = BookingMoney.fromJson({
      'reservation_id': 'r1',
      'state': 'refunding',
      'viewer': 'seller',
      'actions': [],
      'compensation': {
        'state': 'seller_debt',
        'amount_ore': 48000,
        'debt_due_at': '2026-12-31T10:00:00Z',
      },
    });
    final lines = bookingMoneyLines(m, texts);
    expect(lines, contains(texts['compensation.seller_debt']));
    expect(
      lines.where((l) => l.startsWith('Betala skulden senast 2026-12-31')),
      hasLength(1),
    );
  });

  testWidgets(
    'a partly lost dispute is shown for reconciliation without any action',
    (tester) async {
      final c = BookingMoney.fromJson({
        'reservation_id': 'x9',
        'state': 'dispute_reconciliation',
        'viewer': 'reviewer',
        'kind': 'dispute_reconciliation',
        'actions': [],
      });
      await tester.pumpWidget(
        host(
          SettlementRepo(),
          MoneyCaseList(
            cases: [c],
            texts: const {
              'label.dispute_reconciliation':
                  'Tvisten förlorades på en del av beloppet.',
            },
            onDecided: (_, _) async {},
          ),
        ),
      );
      expect(
        find.text('Tvisten förlorades på en del av beloppet.'),
        findsOneWidget,
      );
      expect(find.byType(OutlinedButton), findsNothing);
    },
  );

  test(
    'the buyer reads the early start request and the command posts to its own route',
    () {
      final m = BookingMoney.fromJson({
        'reservation_id': 'r1',
        'state': 'paid',
        'viewer': 'buyer',
        'actions': ['cancel', 'withdraw_contract'],
        'early_start_requested_at': '2026-12-01T09:00:00Z',
      });
      expect(
        bookingMoneyLines(m, const {
          'label.early_start_requested': 'Du har begärt tidig start.',
        }),
        contains('Du har begärt tidig start.'),
      );
      expect(bookingMoneyCommands['request_early_start'], 'early-starts');
    },
  );
}
