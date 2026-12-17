import 'dart:async';
import 'package:dio/dio.dart';
import 'package:aveli/features/payments/data/seller_directory_repository.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'seller_directory_test.dart' as directory;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/booking_money_sheet.dart';
import 'package:aveli/features/payments/presentation/booking_page.dart';
import 'package:aveli/features/payments/presentation/company_session_calendar.dart';

const texts = {
  'scheduling.retry': 'Försök igen',
  'scheduling.break_scope': 'Paus för dina betalda sessioner',
  'error.scheduling_unavailable': 'Bokningsuppgifterna kunde inte hämtas eller sparas. Försök igen.',
  'scheduling.choose_day': 'Välj dag',
  'scheduling.previous_day': 'Föregående dag',
  'scheduling.next_day': 'Nästa dag',
  'scheduling.days_scope': 'Visar lediga tider för vald dag.',
  'scheduling.legacy_times': 'Tidigare publicerade tider',
  'scheduling.create': 'Skapa session',
  'scheduling.edit': 'Ändra session',
  'scheduling.save': 'Spara session',
  'scheduling.saving': 'Sparar…',
  'scheduling.cancel': 'Avbryt',
  'scheduling.add_length': 'Lägg till längd',
  'scheduling.remove_length': 'Ta bort längden',
  'scheduling.notice': 'Minsta framförhållning i timmar',
  'scheduling.notice_help': 'Till exempel 1,5, 2 eller 24 timmar.',
  'scheduling.validation': 'Fyll i titel och välj 15–180 minuter i femminuterssteg och 200–20 000 kr för varje längd.',
  'scheduling.duplicate_length': 'Ange varje längd en gång.',
  'scheduling.validation_notice': 'Ange minst 1 och under 1 000 timmar, i hela minuter.',
  'scheduling.family_required': 'Välj ett ämne som du får sälja sessioner inom.',
  'scheduling.failed': 'Sessionen kunde inte sparas. Försök igen.',
  'scheduling.account_changed': 'Öppna Mina sessioner igen.',
  'scheduling.add_availability': 'Lägg till lediga tider',
  'scheduling.edit_availability': 'Ändra lediga tider',
  'scheduling.withdraw_availability': 'Dra in tiden',
  'scheduling.add_break': 'Lägg in paus',
  'scheduling.edit_break': 'Ändra paus',
  'scheduling.withdraw_break': 'Ta bort paus',
  'scheduling.remove': 'Ta bort session',
  'scheduling.remove_confirm': 'Ta bort sessionen?',
  'scheduling.remove_info': 'Lediga tider försvinner. Redan bokade sessioner behåller sin tid och sitt pris.',
  'scheduling.keep': 'Behåll sessionen',
  'scheduling.done': 'Ändringarna är sparade.',
  'scheduling.command_failed': 'Åtgärden kunde inte slutföras. Försök igen.',
  'scheduling.notice_summary': 'Minsta framförhållning: {minutes} minuter.',
  'scheduling.pause': 'Paus',
  'scheduling.empty': 'Skapa en session och lägg till dina lediga tider.',
  'scheduling.swedish_time': 'Svensk tid',
  'calendar.title': 'Kalender',
  'kind.paid': 'Betald session',
  'kind.practice': 'Gratis praktik',
  'requirement.payment_required': 'Betalning krävs.',
  'requirement.invitation_required': 'Endast med inbjudan.',
  'role.open': 'Ledig tid',
  'role.own_offer': 'Din tid',
  'role.my_booking': 'Din bokning',
  'flag.conflicts': 'Krockar med en av dina andra tider.',
  'state.waiting_payment': 'Väntar på betalning',
  'empty': 'Inga tider.',
  'page.title': 'Bokningar',
  'tab.open': 'Lediga tider',
  'tab.mine': 'Mina bokningar',
  'tab.offers': 'Mina sessioner',
  'tab.sold': 'Sålda sessioner',
  'empty.open': 'Inga lediga tider.',
  'empty.mine': 'Inga bokningar.',
  'booking.waiting_payment': 'Väntar på betalning',
  'booking.payment_verified': 'Betalningen är verifierad',
  'booking.booked': 'Bokad',
  'booking.refunded': 'Återbetald',
  'booking.payment_processing': 'Betalningen är mottagen. Bokningen behandlas.',
  'booking.refund_pending': 'Bokningen kunde inte slutföras. Återbetalning pågår.',
  'booking.refund_reconciling': 'Bokningen kunde inte slutföras. Aveli kontrollerar återbetalningen.',
  'booking.refund_completed': 'Bokningen kunde inte slutföras. Hela beloppet är återbetalt.',
  'action.reserve': 'Reservera',
  'action.cancel': 'Avboka',
  'action.pay': 'Betala',
  'action.withdraw': 'Dra in',
  'state.open': 'Ledig',
  'state.booked': 'Bokad',
  'label.waiting_until': 'Gäller till',
  'label.refunded': 'Återbetalt',
  'terms.seller.title': 'Villkor för säljare',
  'terms.seller.intro': 'Läs villkoren.',
  'terms.seller.status': 'Jag säljer som',
  'terms.seller.status.private_person': 'Privatperson',
  'terms.seller.status.trader': 'Näringsidkare',
  'terms.seller.field.name': 'Företagets namn',
  'terms.seller.field.org_no': 'Organisationsnummer',
  'terms.seller.field.address': 'Adress',
  'terms.seller.field.email': 'E-post',
  'terms.seller.field.phone': 'Telefon',
  'terms.seller.accept':
      'Jag har läst villkoren, version {version}, och godkänner dem.',
  'terms.seller.submit': 'Godkänn villkoren',
  'terms.seller.accepted': 'Du godkände version {version} den {date}.',
  'terms.seller.needed': 'Du behöver godkänna villkoren.',
  'terms.buyer.title': 'Köpvillkor',
  'terms.buyer.open': 'Läs köpvillkoren',
  'terms.buyer.notice':
      'Genom att betala godkänner du köpvillkoren, version {version}. Du bokar av {seller}, som säljer som {status}.',
  'terms.buyer.status.private_person': 'privatperson',
  'terms.buyer.status.trader': 'näringsidkare',
  'action.pay_terms': 'Boka och betala',
  'action.create': 'Publicera session',
  'action.manage': 'Hantera',
  'field.family': 'Ämne',
  'field.title': 'Titel',
  'field.minutes': 'Minuter',
  'field.price': 'Pris (kr)',
  'field.times': 'Tider',
  'field.add_time': 'Lägg till tid',
  'seller.pro.intro':
      'Som Aveli Pro kan du lägga ut egna betalda sessioner i de ämnen du är diplomerad i.',
  'seller.none':
      'Du kan lägga ut egna sessioner när du är lärare eller Aveli Pro.',
};

const moneyTexts = {
  'state.paid': 'Betald',
  'action.cancel': 'Avboka',
  'action.withdraw_contract': 'Ångra avtal',
  'action.confirm_held': 'Bekräfta att sessionen hölls',
  'action.object': 'Invänd',
  'action.uphold': 'Godta invändningen',
  'action.reject': 'Avslå invändningen',
  'confirm.cancel': 'Vill du avboka?',
  'confirm.object': 'Din invändning öppnar ett ärende.',
  'confirm.case.uphold': 'Köparen får hela beloppet tillbaka.',
  'confirm.yes': 'Ja',
  'confirm.no': 'Avbryt',
  'label.free_cancel_until': 'Gratis avbokning till {at}.',
  'label.withdrawal_until': 'Ångerrätt till {at}.',
  'label.case_open': 'Invändningen handläggs. Avgörs senast {at}.',
  'label.case_note': 'Köparens anteckning: {note}',
  'objection.reason.selector': 'Varför invänder du?',
  'label.case_reason': 'Köparens skäl:',
  'objection.note.label': 'Anteckning (valfritt)',
  'objection.reason.not_held': 'Sessionen hölls inte',
  'objection.reason.cut_short': 'Sessionen avbröts i förtid',
  'objection.reason.other': 'Annat',
  'tab.cases': 'Ärenden',
  'empty.cases': 'Inga öppna ärenden.',
};

const sellerText = 'Provvillkor för den som erbjuder en bokning.';
const buyerText = 'Provvillkor för den som bokar en tid.';
final sha = 'a' * 64;

class FakeRepo extends TeacherSessionRepository {
  FakeRepo({
    this.dark = false,
    this.teacher = false,
    this.pro = false,
    this.refuseReserve = false,
    this.checkoutDark = false,
    this.reviewer = false,
    this.moneyActions = const ['cancel', 'withdraw_contract'],
    this.refuseCommand = false,
    this.askCases = false,
  }) : super(Dio());
  final bool askCases;
  int caseQuestions = 0;
  final bool dark, teacher, pro, refuseReserve, checkoutDark, reviewer;
  final List<String> moneyActions;
  final bool refuseCommand;
  final calls = <String>[];
  final t = DateTime(2026, 12, 1, 10, 0);

  @override
  Future<TeacherSessionPage<CalendarEntry>> calendar() async {
    if (dark) throw const TeacherSessionsDark();
    CalendarEntry e(
      String kind,
      String role,
      String state,
      String ref, {
      int? price,
      bool conflicts = false,
    }) => CalendarEntry(
      kind: kind,
      role: role,
      state: state,
      ref: ref,
      title: kind == 'paid' ? 'Samtal' : 'Övningspass',
      startsAt: t,
      endsAt: t.add(const Duration(hours: 1)),
      durationMinutes: 60,
      priceOre: price,
      providerName: null,
      requirement: kind == 'paid' ? 'payment_required' : 'invitation_required',
      conflicts: conflicts,
    );
    return TeacherSessionPage([
      e('paid', 'open', 'open', 'p1', price: 60000, conflicts: true),
      e('paid', 'my_booking', 'waiting_payment', 'p2', price: 60000),
      e('practice', 'own_offer', 'open', 'q1'),
    ], texts);
  }

  @override
  Future<TeacherSessionPage<OpenSlot>> openSlots() async {
    if (dark) throw const TeacherSessionsDark();
    return TeacherSessionPage([
      OpenSlot(
        slotId: 's1',
        title: 'Enskilt samtal',
        teacherName: 'Demo',
        startsAt: t,
        endsAt: t.add(const Duration(hours: 1)),
        durationMinutes: 60,
        priceOre: 60000,
      ),
    ], texts);
  }

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({
    bool sold = false,
  }) async {
    TeacherBooking b(String id, String state, {int? refunded, DateTime? exp}) =>
        TeacherBooking(
          reservationId: id,
          state: state,
          title: 'Samtal',
          startsAt: t,
          priceOre: 60000,
          expiresAt: exp,
          refundedOre: refunded,
          sellerName: 'Demo',
          sellerStatus: 'private_person',
        );
    return TeacherSessionPage(
      sold
          ? [b('x1', 'booked')]
          : [
              b('r1', 'waiting_payment', exp: t),
              b('r2', 'payment_verified'),
              b('r3', 'refunded', refunded: 60000),
            ],
      texts,
    );
  }

  @override
  Future<(BookingMoney, Map<String, String>)> bookingMoney(String ref) async =>
      (
        BookingMoney(
          reservationId: ref,
          state: 'paid',
          actions: moneyActions,
          freeCancelUntil: t,
          withdrawalUntil: t,
        ),
        moneyTexts,
      );

  @override
  Future<BookingMoney> bookingCommand(
    String ref,
    String action, {
    required String commandId,
    String? reason,
    String? note,
  }) async {
    calls.add('cmd:$ref:$action${reason == null ? '' : ':$reason:$note'}');
    if (refuseCommand) {
      throw const TeacherSessionRefusal(
        'cancellation_too_late',
        'Gratis avbokning kräver mer än 24 timmar kvar till start. Bokningen står kvar.',
        409,
      );
    }
    return BookingMoney(
      reservationId: ref,
      state: 'cancelled_refunding',
      actions: const [],
    );
  }

  @override
  Future<TeacherSessionPage<BookingMoney>> moneyCases() async {
    caseQuestions++;
    if (!reviewer) {
      throw DioException(
        requestOptions: RequestOptions(path: '/operator/session-money/cases'),
        response: Response(
          requestOptions: RequestOptions(path: '/operator/session-money/cases'),
          statusCode: 403,
          data: {'detail': 'admin_required'},
        ),
      );
    }
    return TeacherSessionPage([
      BookingMoney(
        reservationId: 'c1',
        state: 'objected',
        actions: const ['uphold', 'reject'],
        caseReason: 'cut_short',
        caseOpen: true,
        caseRefundDueAt: t,
        caseNote: 'Avbröts tidigt.',
        startsAt: t,
        viewer: 'reviewer',
      ),
    ], moneyTexts);
  }

  @override
  Future<BookingMoney> decideCase(
    String ref,
    String outcome, {
    required String commandId,
  }) async {
    calls.add('decide:$ref:$outcome');
    return BookingMoney(
      reservationId: ref,
      state: 'holding',
      actions: const [],
    );
  }

  @override
  Future<(String?, List<SellerFamily>)> sellerFamilies() async {
    if (teacher) return ('teacher', const <SellerFamily>[]);
    if (pro) {
      return ('pro', const [SellerFamily(familyId: 'fam-1', title: 'Healing')]);
    }
    throw const TeacherSessionRefusal('not_found', 'x', 404);
  }

  @override
  Future<SellerSessionSchedule> sellerSchedule() async => SellerSessionSchedule(
    today: DateTime.utc(2026, 12, 1),
    offers: const [],
    breaks: const [],
    actions: teacher || pro ? const ['create_offer', 'add_break'] : const [],
    texts: texts,
  );

  @override
  Future<SellerSessionOptions> sellerOpenOptions({String? day}) async =>
      SellerSessionOptions(
        today: DateTime.utc(2026, 12, 1),
        selectedDay: DateTime.parse('${day ?? '2026-12-01'}T00:00:00Z'),
        lastDay: DateTime.utc(2027, 1, 11),
        items: const [], texts: texts,
      );

  @override
  Future<void> saveSellerOffer(Map<String, dynamic> body, {String? offerId}) async {
    final variant = (body['variants'] as List).first as Map;
    calls.add('create:${body['title']}:${variant['price_ore']}:${body['family_id']}');
  }

  @override
  Future<void> createOffer({
    required String title,
    required int durationMinutes,
    required int priceOre,
    required List<DateTime> starts,
    String? familyId,
    String? categoryName,
  }) async {
    calls.add('create:$title:$priceOre:$familyId');
  }

  @override
  Future<TeacherSessionPage<TeacherOffer>> myOffers() async {
    if (!teacher && !pro) {
      throw const TeacherSessionRefusal('not_found', 'x', 404);
    }
    return TeacherSessionPage([
      TeacherOffer(
        sessionId: 'o1',
        title: 'Enskilt samtal',
        durationMinutes: 60,
        priceOre: 60000,
        familyTitle: pro ? 'Healing' : null,
        slots: [
          TeacherSlot(slotId: 'a', startsAt: t, endsAt: t, state: 'open'),
          TeacherSlot(slotId: 'b', startsAt: t, endsAt: t, state: 'booked'),
        ],
      ),
    ], texts);
  }

  @override
  Future<void> reserve(String slotId) async {
    calls.add('reserve:$slotId');
    if (refuseReserve) {
      throw const TeacherSessionRefusal(
        'money_not_open',
        'Betalningar är inte öppna. Ingenting har reserverats.',
        409,
      );
    }
  }

  @override
  Future<void> release(String reservationId) async =>
      calls.add('release:$reservationId');
  @override
  Future<void> withdraw(String slotId) async => calls.add('withdraw:$slotId');
  bool sellerAccepted = false;
  String? acceptedWith;
  Completer<SessionTerms>? acceptancePending;

  @override
  Future<(SessionTerms, Map<String, String>)> sellerTerms() async => (
    SessionTerms(
      versionRef: 'DPP-SV-1.1',
      documentSha256: sha,
      text: sellerText,
      accepted: sellerAccepted,
      acceptedAt: sellerAccepted ? t : null,
      acceptedStatus: sellerAccepted ? 'trader' : null,
      traderFields: const ['name', 'org_no', 'address', 'email', 'phone'],
    ),
    texts,
  );

  @override
  Future<SessionTerms> acceptSellerTerms({
    required SessionTerms shown,
    required String status,
    Map<String, String>? identity,
    required String commandId,
  }) async {
    calls.add('accept:${shown.versionRef}:$status:${identity?['name']}');
    if (acceptancePending != null) return acceptancePending!.future;
    sellerAccepted = true;
    return shown;
  }

  @override
  Future<(SessionTerms, Map<String, String>)> buyerTerms() async => (
    SessionTerms(
      versionRef: 'DPP-KV-2.0',
      documentSha256: sha,
      text: buyerText,
    ),
    texts,
  );

  @override
  Future<String?> startCheckout(
    String reservationId, {
    required SessionTerms terms,
    required String commandId,
  }) async {
    calls.add('checkout:$reservationId:${terms.versionRef}');
    if (checkoutDark) throw const TeacherSessionsDark();
    return 'https://checkout.stripe.test/c/1';
  }
}

class SettlingRepo extends FakeRepo {
  SettlingRepo({required this.bookedAfterReads});
  final int? bookedAfterReads;
  int reads = 0;

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({
    bool sold = false,
  }) async {
    if (sold) return super.bookings(sold: true);
    reads++;
    final booked = bookedAfterReads != null && reads > bookedAfterReads!;
    return TeacherSessionPage([
      TeacherBooking(
        reservationId: 'r9',
        state: booked ? 'booked' : 'waiting_payment',
        title: 'Samtal',
        startsAt: t,
        priceOre: 60000,
        expiresAt: booked ? null : t,
        refundedOre: null,
        sellerName: 'Demo',
        sellerStatus: 'private_person',
      ),
    ], texts);
  }
}


class UnbookedPaymentRepo extends FakeRepo {
  UnbookedPaymentRepo(this.states);
  final List<String> states;
  int reads = 0;
  int moneyReads = 0;

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({bool sold = false}) async {
    if (sold) return super.bookings(sold: true);
    final index = reads < states.length ? reads : states.length - 1;
    reads++;
    final state = states[index];
    return TeacherSessionPage([
      TeacherBooking(
        reservationId: 'unbooked-payment',
        state: state,
        title: 'Samtal',
        startsAt: t,
        priceOre: 60000,
        expiresAt: null,
        refundedOre: state == 'refund_completed' ? 60000 : null,
        sellerName: 'Demo',
        sellerStatus: 'private_person',
      ),
    ], texts);
  }

  @override
  Future<(BookingMoney, Map<String, String>)> bookingMoney(String ref) {
    moneyReads++;
    throw StateError('unbooked payment has no paid-booking management');
  }
}

Future<void> mountAfterCheckout(
  WidgetTester tester,
  FakeRepo repo,
  String outcome,
) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        teacherSessionRepositoryProvider.overrideWithValue(repo),
        sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake(source: 'fixed')),
        profileWindowAvailableProvider.overrideWithValue(false),
        bookingCaseQueueAskedProvider.overrideWithValue(false),
      ],
      child: MaterialApp(home: BookingPage(checkoutOutcome: outcome)),
    ),
  );
  await tester.pump();
  await tester.pump();
}

Future<void> mount(WidgetTester tester, FakeRepo repo, {directory.DirectoryFake? catalog}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        teacherSessionRepositoryProvider.overrideWithValue(repo),
        sellerDirectoryRepositoryProvider.overrideWithValue(catalog ?? directory.DirectoryFake(source: 'fixed')),
        profileWindowAvailableProvider.overrideWithValue(false),
        bookingCaseQueueAskedProvider.overrideWithValue(
          repo.reviewer || repo.askCases,
        ),
      ],
      child: const MaterialApp(home: BookingPage()),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> openDirectoryChoice(WidgetTester tester) async {
  await directory.directoryClick(tester, find.byKey(const Key('directory-next-opaque-seller')));
}

String get fixedChoiceKey =>
    'directory-reserve-${SellerDirectoryOption.fromJson(directory.directoryOptionJson(source: 'fixed')).selectionKey}';

void main() {

  testWidgets('A catalog error never replaces booking history with stale seller data', (tester) async {
    final catalog = directory.DirectoryFake()
      ..listFailure = const SellerDirectoryRefusal('not_lit',
        'Uppgiften är inte tillgänglig.', 410, directory.directoryTexts);
    final repo = FakeRepo();
    await mount(tester, repo, catalog: catalog);
    await tester.tap(find.text('Lediga tider'));
    await tester.pumpAndSettle();
    expect(find.text('Uppgiften är inte tillgänglig.'), findsOneWidget);
    expect(find.text('Enskilt samtal'), findsNothing);
    expect(find.byKey(ValueKey(fixedChoiceKey)), findsNothing);
    await tester.tap(find.text('Mina bokningar'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('pay-r1')), findsOneWidget);
    expect(find.textContaining('Betalningen är verifierad'), findsOneWidget);
  });

  setUp(() => bookingClock = () => DateTime(2026, 11, 30, 12));


  for (final state in [
    'payment_processing',
    'refund_pending',
    'refund_reconciling',
    'refund_completed',
  ]) {
    testWidgets('unbooked $state shows server status without booking or payment actions',
        (tester) async {
      final repo = UnbookedPaymentRepo([state]);
      await mount(tester, repo);
      await tester.tap(find.text('Mina bokningar'));
      await tester.pumpAndSettle();
      expect(find.textContaining(texts['booking.$state']!), findsOneWidget);
      expect(find.byKey(const Key('manage-unbooked-payment')), findsNothing);
      expect(find.byKey(const Key('pay-unbooked-payment')), findsNothing);
      expect(find.byKey(const Key('cancel-unbooked-payment')), findsNothing);
      expect(repo.moneyReads, 0);
      if (state == 'refund_completed') {
        expect(find.textContaining('Återbetalt 600'), findsOneWidget);
      } else {
        expect(find.textContaining('Återbetalt 600'), findsNothing);
      }
      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets('checkout return keeps reading a captured payment until the server resolves it',
      (tester) async {
    final repo = UnbookedPaymentRepo([
      'payment_processing',
      'payment_processing',
      'refund_pending',
    ]);
    await mountAfterCheckout(tester, repo, 'return');
    expect(repo.reads, 1);
    expect(find.textContaining(texts['booking.payment_processing']!), findsOneWidget);
    expect(find.byKey(const Key('manage-unbooked-payment')), findsNothing);
    expect(find.byKey(const Key('pay-unbooked-payment')), findsNothing);
    await tester.pump(bookingSettleInterval);
    await tester.pump();
    expect(repo.reads, 2);
    await tester.pump(bookingSettleInterval);
    await tester.pump();
    expect(repo.reads, 3);
    expect(find.textContaining(texts['booking.refund_pending']!), findsOneWidget);
    await tester.pump(bookingSettleInterval * 3);
    expect(repo.reads, 3);
    expect(repo.moneyReads, 0);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets(
    'back from Stripe the page opens My bookings and reads again until the payment is booked',
    (tester) async {
      final repo = SettlingRepo(bookedAfterReads: 2);
      await mountAfterCheckout(tester, repo, 'return');
      expect(find.byKey(const Key('pay-r9')), findsOneWidget);
      expect(find.textContaining('Väntar på betalning'), findsOneWidget);
      expect(find.textContaining('Bokad'), findsNothing);
      expect(repo.reads, 1);
      await tester.pump(bookingSettleInterval);
      await tester.pump();
      expect(repo.reads, 2);
      expect(find.textContaining('Väntar på betalning'), findsOneWidget);
      await tester.pump(bookingSettleInterval);
      await tester.pump();
      expect(repo.reads, 3);
      expect(find.textContaining('Bokad'), findsOneWidget);
      expect(find.byKey(const Key('pay-r9')), findsNothing);
      await tester.pump(bookingSettleInterval * 3);
      expect(repo.reads, 3);
    },
  );

  testWidgets(
    'a payment that is never booked is read a bounded number of times',
    (tester) async {
      final repo = SettlingRepo(bookedAfterReads: null);
      await mountAfterCheckout(tester, repo, 'return');
      for (var i = 0; i < bookingSettleReads + 5; i++) {
        await tester.pump(bookingSettleInterval);
        await tester.pump();
      }
      expect(repo.reads, 1 + bookingSettleReads);
      expect(find.textContaining('Väntar på betalning'), findsOneWidget);
    },
  );

  testWidgets('a left Checkout opens My bookings and reads once', (
    tester,
  ) async {
    final repo = SettlingRepo(bookedAfterReads: null);
    await mountAfterCheckout(tester, repo, 'cancel');
    expect(find.byKey(const Key('pay-r9')), findsOneWidget);
    await tester.pump(bookingSettleInterval * 4);
    expect(repo.reads, 1);
  });

  testWidgets(
    'without a return the page opens on the calendar and reads once',
    (tester) async {
      final repo = SettlingRepo(bookedAfterReads: null);
      await mount(tester, repo);
      expect(find.text('Betald session'), findsNWidgets(2));
      expect(find.byKey(const Key('pay-r9')), findsNothing);
      await tester.pump(bookingSettleInterval * 4);
      expect(repo.reads, 1);
    },
  );

  testWidgets('the calendar keeps paid sessions and free practice apart', (
    tester,
  ) async {
    await mount(tester, FakeRepo());
    expect(find.text('Kalender'), findsOneWidget);
    expect(find.text('Betald session'), findsNWidgets(2));
    expect(find.text('Gratis praktik'), findsOneWidget);
    expect(find.textContaining('600\u00a0kr'), findsNWidgets(2));
    expect(find.textContaining('Övningspass · 60 min'), findsOneWidget);
    expect(find.textContaining('Övningspass · 60 min · '), findsNothing);
    expect(find.textContaining('Endast med inbjudan.'), findsOneWidget);
    expect(find.textContaining('Betalning krävs.'), findsNWidgets(2));
    expect(
      find.textContaining('Krockar med en av dina andra tider.'),
      findsOneWidget,
    );
    expect(find.textContaining('Väntar på betalning'), findsOneWidget);
  });

  group('while the marketplace is dark (DPP-RESTART-01)', () {
    Future<void> mountDark(WidgetTester tester, DarkRepo repo) async {
      await mount(tester, repo);
      addTearDown(() => tester.pumpWidget(const SizedBox()));
    }

    testWidgets("the page is Demo's calendar, with no closed notice in between", (tester) async {
      final repo = DarkRepo();
      await mountDark(tester, repo);
      expect(find.byType(CompanySessionCalendar), findsOneWidget);
      expect(find.text('Boka med Demo'), findsOneWidget);
      expect(find.text(bookingDarkNotice), findsNothing);
      expect(find.text('Sessioner med Demo'), findsNothing);
      expect(find.text('Reservera'), findsNothing);
      expect(repo.companyReads, greaterThan(0));
    });

    testWidgets('a return from the marketplace checkout settles nothing and shows the same calendar', (tester) async {
      final repo = DarkRepo();
      await mountAfterCheckout(tester, repo, 'return');
      addTearDown(() => tester.pumpWidget(const SizedBox()));
      await tester.pump();
      expect(find.byType(CompanySessionCalendar), findsOneWidget);
      expect(find.text(bookingDarkNotice), findsNothing);
      await tester.pump(bookingSettleInterval * 2);
      expect(repo.bookingReads, 0);
    });
  });

  testWidgets('an unreachable marketplace is not a dark one: the page says it could not read', (tester) async {
    await mount(tester, UnreachableRepo());
    expect(find.text('Bokningarna kunde inte hämtas.'), findsOneWidget);
    expect(find.text('Sessioner med Demo'), findsOneWidget);
    expect(find.byType(CompanySessionCalendar), findsNothing);
  });

  testWidgets(
    'a closed money gate shows the server refusal and reserves nothing',
    (tester) async {
      final repo = FakeRepo(refuseReserve: true);
      await mount(tester, repo);
      expect(find.text('Mina sessioner'), findsNothing);
      await tester.tap(find.text('Lediga tider'));
      await tester.pumpAndSettle();
      await openDirectoryChoice(tester);
      await directory.directoryClick(tester, find.byKey(ValueKey(fixedChoiceKey)));
      await tester.pumpAndSettle();
      expect(
        find.text('Betalningar är inte öppna. Ingenting har reserverats.'),
        findsOneWidget,
      );
      expect(repo.calls, ['reserve:s1']);
    },
  );

  testWidgets(
    'waiting, verified and refunded are shown apart; only waiting can be cancelled',
    (tester) async {
      final repo = FakeRepo();
      await mount(tester, repo);
      await tester.tap(find.text('Mina bokningar'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Väntar på betalning'), findsOneWidget);
      expect(find.textContaining('Betalningen är verifierad'), findsOneWidget);
      expect(find.textContaining('Återbetald'), findsWidgets);
      expect(find.textContaining('Återbetalt 600 kr'), findsOneWidget);
      expect(find.byKey(const Key('cancel-r1')), findsOneWidget);
      expect(find.byKey(const Key('cancel-r2')), findsNothing);
      expect(find.byKey(const Key('cancel-r3')), findsNothing);
      await tester.tap(find.byKey(const Key('cancel-r1')));
      await tester.pumpAndSettle();
      expect(repo.calls, ['release:r1']);
    },
  );

  testWidgets('pay opens the server checkout only for a waiting booking', (
    tester,
  ) async {
    final opened = <String>[];
    bookingCheckoutLauncher = (url) async {
      opened.add(url);
      return true;
    };
    final repo = FakeRepo();
    await mount(tester, repo);
    await tester.tap(find.text('Mina bokningar'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('pay-r1')), findsOneWidget);
    expect(find.byKey(const Key('pay-r2')), findsNothing);
    await tester.tap(find.byKey(const Key('pay-r1')));
    await tester.pumpAndSettle();
    expect(repo.calls, isEmpty);
    expect(
      find.text(
        'Genom att betala godkänner du köpvillkoren, version DPP-KV-2.0. Du bokar av Demo, som säljer som privatperson.',
      ),
      findsOneWidget,
    );
    expect(find.text(buyerText), findsNothing);
    await tester.tap(find.byKey(const Key('buyer-terms-open')));
    await tester.pumpAndSettle();
    expect(find.text(buyerText), findsOneWidget);
    await tester.tap(find.byKey(const Key('buyer-terms-pay')));
    await tester.pumpAndSettle();
    expect(repo.calls, ['checkout:r1:DPP-KV-2.0']);
    expect(opened, ['https://checkout.stripe.test/c/1']);
    expect(find.textContaining('Väntar på betalning'), findsOneWidget);
  });

  testWidgets(
    'pay on a dark checkout shows the dark notice and opens nothing',
    (tester) async {
      final opened = <String>[];
      bookingCheckoutLauncher = (url) async {
        opened.add(url);
        return true;
      };
      final repo = FakeRepo(checkoutDark: true);
      await mount(tester, repo);
      await tester.tap(find.text('Mina bokningar'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('pay-r1')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('buyer-terms-pay')));
      await tester.pumpAndSettle();
      expect(opened, isEmpty);
      expect(find.text(bookingDarkNotice), findsOneWidget);
    },
  );

  testWidgets(
    'a teacher sees own sessions and sold bookings; only open times can be withdrawn',
    (tester) async {
      final repo = FakeRepo(teacher: true);
      await mount(tester, repo);
      await tester.tap(find.text('Mina sessioner'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('create-offer')), findsOneWidget);
      expect(find.byKey(const Key('withdraw-a')), findsOneWidget);
      expect(find.byKey(const Key('withdraw-b')), findsNothing);
      await tester.tap(find.byKey(const Key('withdraw-a')));
      await tester.pumpAndSettle();
      expect(repo.calls, ['withdraw:a']);
      await tester.tap(find.text('Sålda sessioner'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('booking-x1')), findsOneWidget);
    },
  );

  testWidgets(
    'a teacher reads the full seller terms and accepts only with the box ticked',
    (tester) async {
      final repo = FakeRepo(teacher: true);
      await mount(tester, repo);
      await tester.tap(find.text('Mina sessioner'));
      await tester.pumpAndSettle();
      expect(find.text('Du behöver godkänna villkoren.'), findsOneWidget);
      await tester.tap(find.byKey(const Key('seller-terms-open')));
      await tester.pumpAndSettle();
      expect(find.text(sellerText), findsOneWidget);
      final submit = find.byKey(const Key('seller-terms-submit'));
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);
      await tester.ensureVisible(find.byKey(const Key('seller-status-trader')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('seller-status-trader')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const Key('seller-trader-name')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const Key('seller-trader-name')),
        'Exempel AB',
      );
      await tester.ensureVisible(find.byKey(const Key('seller-terms-accept')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('seller-terms-accept')));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Jag har läst villkoren, version DPP-SV-1.1, och godkänner dem.',
        ),
        findsOneWidget,
      );
      await tester.ensureVisible(submit);
      await tester.pumpAndSettle();
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(repo.calls, ['accept:DPP-SV-1.1:trader:Exempel AB']);
      expect(
        find.text('Du godkände version DPP-SV-1.1 den 2026-12-01.'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('seller-terms-open')), findsNothing);
    },
  );


  testWidgets('Switching accounts dismisses seller terms and ignores late acceptance', (tester) async {
    final first = FakeRepo(teacher: true), second = FakeRepo(teacher: true);
    final active = StateProvider<TeacherSessionRepository>((ref) => first);
    final container = ProviderContainer(overrides: [
      teacherSessionRepositoryProvider.overrideWith((ref) => ref.watch(active)),
      sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake(source: 'fixed')),
      profileWindowAvailableProvider.overrideWithValue(false),
      bookingCaseQueueAskedProvider.overrideWithValue(false),
    ]);
    addTearDown(container.dispose);
    await tester.pumpWidget(UncontrolledProviderScope(
      container: container,
      child: const MaterialApp(home: BookingPage()),
    ));
    await tester.pumpAndSettle();
    await directory.directoryClick(tester, find.text('Mina sessioner'));
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-open')));
    await directory.directoryClick(tester, find.byKey(const Key('seller-status-trader')));
    await tester.ensureVisible(find.byKey(const Key('seller-trader-name')));
    await tester.enterText(find.byKey(const Key('seller-trader-name')), 'Gamla kontots företag');
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-accept')));
    final lateSubmit = tester.widget<FilledButton>(
      find.byKey(const Key('seller-terms-submit')),
    ).onPressed!;
    container.read(active.notifier).state = second;
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('Gamla kontots företag'), findsNothing);
    lateSubmit();
    await tester.pumpAndSettle();
    expect(first.calls, isEmpty);
    expect(second.calls, isEmpty);
    await directory.directoryClick(tester, find.text('Mina sessioner'));
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-open')));
    await directory.directoryClick(tester, find.byKey(const Key('seller-status-trader')));
    expect(tester.widget<TextField>(
      find.byKey(const Key('seller-trader-name')),
    ).controller!.text, isEmpty);
    expect(tester.widget<FilledButton>(
      find.byKey(const Key('seller-terms-submit')),
    ).onPressed, isNull);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
  });

  testWidgets('A late response about terms cannot affect the next account', (tester) async {
    final first = FakeRepo(teacher: true)
      ..acceptancePending = Completer<SessionTerms>();
    final second = FakeRepo(teacher: true);
    final active = StateProvider<TeacherSessionRepository>((ref) => first);
    final container = ProviderContainer(overrides: [
      teacherSessionRepositoryProvider.overrideWith((ref) => ref.watch(active)),
      sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake(source: 'fixed')),
      profileWindowAvailableProvider.overrideWithValue(false),
      bookingCaseQueueAskedProvider.overrideWithValue(false),
    ]);
    addTearDown(container.dispose);
    await tester.pumpWidget(UncontrolledProviderScope(
      container: container,
      child: const MaterialApp(home: BookingPage()),
    ));
    await tester.pumpAndSettle();
    await directory.directoryClick(tester, find.text('Mina sessioner'));
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-open')));
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-accept')));
    await directory.directoryClick(tester, find.byKey(const Key('seller-terms-submit')));
    expect(first.calls, ['accept:DPP-SV-1.1:private_person:null']);
    container.read(active.notifier).state = second;
    await tester.pumpAndSettle();
    first.acceptancePending!.completeError(const TeacherSessionRefusal(
      'changed', 'Gammalt kontos privata villkorsbesked', 409,
    ));
    await tester.pumpAndSettle();
    expect(find.text('Gammalt kontos privata villkorsbesked'), findsNothing);
    expect(second.calls, isEmpty);
    expect(second.sellerAccepted, isFalse);
    await directory.directoryClick(tester, find.text('Mina sessioner'));
    expect(find.text('Du behöver godkänna villkoren.'), findsOneWidget);
  });

  test('prices read as whole kronor', () {
    expect(formatKr(60000), '600 kr');
    expect(formatKr(2000000), '20 000 kr');
  });

  testWidgets('an Aveli Pro member publishes in the education of the diploma', (
    tester,
  ) async {
    final repo = FakeRepo(pro: true);
    await mount(tester, repo);
    await tester.tap(find.text('Mina sessioner'));
    await tester.pumpAndSettle();
    expect(find.text(texts['seller.pro.intro']!), findsOneWidget);
    expect(find.textContaining('Healing · 60 min'), findsOneWidget);
    await tester.tap(find.byKey(const Key('create-offer')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('offer-family')), findsOneWidget);
    expect(find.text('Healing'), findsWidgets);
    await tester.enterText(find.byKey(const Key('offer-title')), 'Samtal');
    await tester.enterText(find.byKey(const Key('offer-price')), '450');
    await tester.tap(find.byKey(const Key('offer-submit')));
    await tester.pumpAndSettle();
    expect(repo.calls, ['create:Samtal:45000:fam-1']);
  });

  testWidgets('a teacher publishes without an education', (tester) async {
    final repo = FakeRepo(teacher: true);
    await mount(tester, repo);
    await tester.tap(find.text('Mina sessioner'));
    await tester.pumpAndSettle();
    expect(find.text(texts['seller.pro.intro']!), findsNothing);
    await tester.tap(find.byKey(const Key('create-offer')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('offer-family')), findsNothing);
    await tester.enterText(find.byKey(const Key('offer-title')), 'Samtal');
    await tester.enterText(find.byKey(const Key('offer-price')), '600');
    await tester.tap(find.byKey(const Key('offer-submit')));
    await tester.pumpAndSettle();
    expect(repo.calls, ['create:Samtal:60000:null']);
  });

  testWidgets('a member without a selling ground sees no seller tabs', (
    tester,
  ) async {
    await mount(tester, FakeRepo());
    expect(find.text('Mina sessioner'), findsNothing);
  });

  testWidgets(
    'a paid booking offers the server\'s actions and cancels after a confirmation',
    (tester) async {
      final repo = FakeRepo();
      await mount(tester, repo);
      await tester.tap(find.text('Mina bokningar'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('manage-r1')), findsNothing);
      await tester.tap(find.byKey(const Key('manage-r2')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('booking-money-sheet')), findsOneWidget);
      expect(find.text('Betald'), findsOneWidget);
      expect(find.textContaining('Gratis avbokning till'), findsOneWidget);
      expect(find.byKey(const Key('money-withdraw_contract')), findsOneWidget);
      expect(find.byKey(const Key('money-object')), findsNothing);
      await tester.tap(find.byKey(const Key('money-cancel')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('money-confirm-no')));
      await tester.pumpAndSettle();
      expect(repo.calls, isEmpty);
      await tester.tap(find.byKey(const Key('manage-r2')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('money-cancel')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('money-confirm-yes')));
      await tester.pumpAndSettle();
      expect(repo.calls, ['cmd:r2:cancel']);
    },
  );

  testWidgets('an objection needs a reason and carries the note', (
    tester,
  ) async {
    final repo = FakeRepo(moneyActions: const ['confirm_held', 'object']);
    await mount(tester, repo);
    await tester.tap(find.text('Mina bokningar'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('manage-r2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('money-object')));
    await tester.pumpAndSettle();
    final submit = find.byKey(const Key('objection-submit'));
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);
    await tester.tap(find.byKey(const Key('objection-reason-cut_short')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('objection-note')),
      'Tio minuter',
    );
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(repo.calls, ['cmd:r2:object:cut_short:Tio minuter']);
  });

  testWidgets('a refused command shows the server\'s message on the page', (
    tester,
  ) async {
    final repo = FakeRepo(refuseCommand: true);
    await mount(tester, repo);
    await tester.tap(find.text('Mina bokningar'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('manage-r2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('money-cancel')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('money-confirm-yes')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Bokningen står kvar.'), findsOneWidget);
  });

  testWidgets('a member who is no admin is never asked for the case queue', (
    tester,
  ) async {
    final repo = FakeRepo();
    await mount(tester, repo);
    expect(repo.caseQuestions, 0);
    expect(find.text('Ärenden'), findsNothing);
  });

  testWidgets('an admin who is no reviewer sees no cases tab', (tester) async {
    await mount(tester, FakeRepo(askCases: true));
    expect(find.text('Ärenden'), findsNothing);
    expect(find.text('Bokningarna kunde inte hämtas.'), findsNothing);
    expect(find.text('Lediga tider'), findsOneWidget);
  });

  testWidgets('only an admitted reviewer sees the cases tab and decides', (
    tester,
  ) async {
    final repo = FakeRepo(reviewer: true);
    await mount(tester, repo);
    await tester.tap(find.text('Ärenden'));
    await tester.pumpAndSettle();
    expect(
      find.textContaining('Köparens anteckning: Avbröts tidigt.'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Köparens skäl: Sessionen avbröts i förtid'),
      findsOneWidget,
    );
    expect(find.textContaining('Varför invänder du?'), findsNothing);
    await tester.tap(find.byKey(const Key('case-uphold-c1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('money-confirm-yes')));
    await tester.pumpAndSettle();
    expect(repo.calls, ['decide:c1:uphold']);
  });

  test('a transfer state is worded for the party that reads it', () {
    const texts = {
      'state.transferred': 'Överförd',
      'state.buyer.transferred': 'Säljarens del är överförd.',
      'state.seller.transferred':
          'Din del har förts över till ditt konto hos Stripe.',
    };
    String first(String viewer) => bookingMoneyLines(
      BookingMoney(
        reservationId: 'r',
        state: 'transferred',
        actions: const [],
        viewer: viewer,
      ),
      texts,
    ).first;
    expect(first('buyer'), 'Säljarens del är överförd.');
    expect(
      first('seller'),
      'Din del har förts över till ditt konto hos Stripe.',
    );
    expect(first('reviewer'), 'Överförd');
  });

  testWidgets('an action keeps the tab the member stands on (B8)', (
    tester,
  ) async {
    final repo = SlowRepo();
    await mount(tester, repo);
    await tester.tap(find.text('Lediga tider'));
    await tester.pumpAndSettle();
    await openDirectoryChoice(tester);
      await directory.directoryClick(tester, find.byKey(ValueKey(fixedChoiceKey)));
    await tester.pumpAndSettle();
    expect(repo.calls, contains('reserve:s1'));
    expect(find.byKey(ValueKey(fixedChoiceKey)), findsOneWidget);
    expect(
      DefaultTabController.of(
        tester.element(find.byKey(ValueKey(fixedChoiceKey))),
      ).index,
      1,
    );
  });

  testWidgets(
    'a waiting reservation counts down and the list is read again when it runs out (B7)',
    (tester) async {
      final repo = CountdownRepo();
      var now = repo.t.subtract(const Duration(seconds: 90));
      bookingClock = () => now;
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            teacherSessionRepositoryProvider.overrideWithValue(repo),
        sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake(source: 'fixed')),
        profileWindowAvailableProvider.overrideWithValue(false),
            bookingCaseQueueAskedProvider.overrideWithValue(false),
          ],
          child: const MaterialApp(home: BookingPage()),
        ),
      );
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      await tester.tap(find.text('Mina bokningar'));
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(find.textContaining('Tid kvar att betala: 01:30'), findsOneWidget);
      now = repo.t.subtract(const Duration(seconds: 30));
      await tester.pump(const Duration(seconds: 1));
      expect(find.textContaining('Tid kvar att betala: 00:30'), findsOneWidget);
      final before = repo.reads;
      now = repo.t.add(const Duration(seconds: 1));
      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(milliseconds: 100));
      expect(repo.reads, before + 1);
      await tester.pump(const Duration(seconds: 3));
      expect(repo.reads, before + 1);
      expect(find.textContaining('Gäller till'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );
}

class DarkRepo extends FakeRepo {
  DarkRepo() : super(dark: true);
  int companyReads = 0, bookingReads = 0;

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({bool sold = false}) async {
    bookingReads++;
    return super.bookings(sold: sold);
  }

  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    companyReads++;
    return {
      'stockholm_today': '2027-01-03',
      'can_manage': false,
      'visible': true,
      'checkout_open': true,
      'own_slots': const [],
      'available': const [],
      'categories': const [],
      'bookings': const [],
      'terms': const {'version': 'AS-KV-1', 'digest': 'digest', 'text': 'Villkor för Exempelbolag AB'},
    };
  }
}

class UnreachableRepo extends FakeRepo {
  @override
  Future<TeacherSessionPage<CalendarEntry>> calendar() async => throw StateError('unreachable');
}

class SlowRepo extends FakeRepo {
  int calendarReads = 0;

  @override
  Future<TeacherSessionPage<CalendarEntry>> calendar() async {
    if (++calendarReads > 1) {
      await Future<void>.delayed(const Duration(milliseconds: 300));
    }
    return super.calendar();
  }
}

class CountdownRepo extends FakeRepo {
  int reads = 0;

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({
    bool sold = false,
  }) async {
    if (!sold) reads++;
    final page = await super.bookings(sold: sold);
    return TeacherSessionPage(page.items, {
      ...page.texts,
      'label.time_left': 'Tid kvar att betala: {left}',
    });
  }
}
