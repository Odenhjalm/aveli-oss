import 'dart:async';
import 'package:aveli/features/payments/presentation/company_session_entry.dart'
    show sessionClock;
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/company_session_calendar.dart';
import 'package:aveli/features/payments/presentation/company_checkout_return.dart';
import 'package:aveli/features/payments/presentation/booking_checkout_link.dart'
    show bookingCheckoutLauncher;
import 'package:flutter/foundation.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class CalendarRepo extends TeacherSessionRepository {
  CalendarRepo(this.manage, {this.closed = false, this.booked = false})
    : super(Dio());
  final bool manage, closed, booked;
  Map<String, dynamic>? lastAction;
  String? bookingStart;
  bool hasQuestion = false;
  String answer = '';
  @override
  Future<Map<String, dynamic>> companyPreparation(String id) async => {
    'question': 'Vad vill du hinna med?',
    'answer': answer,
    'can_edit': !manage,
  };
  String savedPhone = '+46701740605';
  @override
  Future<CompanySessionPerformerDetails> companyPerformerDetails(
    String id,
  ) async => CompanySessionPerformerDetails(
    orderId: id,
    buyerDisplayName: 'Testkund',
    telephone: savedPhone,
    question: hasQuestion ? 'Vad vill du hinna med?' : null,
    answer: hasQuestion && answer.isNotEmpty ? answer : null,
    preparationState: !hasQuestion
        ? CompanySessionPreparationState.notConfigured
        : answer.isEmpty
        ? CompanySessionPreparationState.unanswered
        : CompanySessionPreparationState.answered,
    contactAvailable: true,
  );
  @override
  Future<String> companyContact(String orderId) async => savedPhone;
  Map<String, dynamic>? checkout;
  @override
  Future<Map<String, dynamic>> companyCommand(
    String path,
    Map<String, dynamic> body,
  ) async {
    if (path == 'orders/o/preparation') {
      answer = body['answer'] as String;
      return {};
    }
    if (path == 'orders/o/actions') {
      lastAction = body;
      return {'message': 'Mottagningsbevis för ånger från Exempelbolag AB'};
    }
    if (path == 'orders/o/contact') {
      savedPhone = body['telephone'] as String;
      return {'telephone': savedPhone};
    }
    if (path != 'checkout') throw StateError('Unexpected command');
    checkout = body;
    return {
      'order_id': 'o',
      'checkout_url': 'https://checkout.stripe.com/c/pay/fixture',
    };
  }

  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    final slot = <String, dynamic>{
      'slot_id': 's',
      'revision_id': 'r',
      'title': 'Vägledning',
      'description': 'Individuellt samtal',
      'delivery_method': 'Telefon',
      'price_ore': 50000,
      'duration_minutes': 45,
      'starts_at': bookingStart ?? '2027-01-03T12:00:00Z',
      'published': false,
      'withdrawn': false,
      'preparation_question': hasQuestion ? 'Vad vill du hinna med?' : null,
    };
    return {
      'stockholm_today': (bookingStart ?? '2027-01-03').substring(0, 10),
      'can_manage': manage,
      'visible': !closed,
      'checkout_open': !closed,
      'own_slots': [if (manage) slot],
      'available': [if (!closed && !manage) slot],
      'categories': [
        if (manage) {'id': 'k', 'name': 'Min kategori'},
      ],
      'bookings': [
        if (booked)
          {
            'order_id': 'o',
            'offer': slot,
            'confirmed': true,
            'providing': manage,
            'buyer_display_name': manage ? 'Testkund' : null,
            'has_preparation_question': hasQuestion,
            'state': 'confirmed',
            'contact_available': true,
            'preparation_available': hasQuestion,
            'withdrawal_email': 'demo-c8b1fe7@example.invalid',
          },
      ],
      'terms': {
        'version': 'AS-KV-1',
        'digest': 'digest',
        'text': 'Villkor för Exempelbolag AB',
      },
    };
  }
}

class LiveCalendarRepo extends CalendarRepo {
  LiveCalendarRepo() : super(false);
  int reads = 0;
  bool published = false;
  bool occupied = false;
  Object? failure;
  Completer<void>? wait;

  bool overlap = false;
  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    reads++;
    await wait?.future;
    if (failure != null) throw failure!;
    final result = await super.companyCalendar();
    final slot = (result['available'] as List).single as Map<String, dynamic>;
    return {
      ...result,
      'available': [
        if (published && !occupied) slot,
        if (published && (!overlap || !occupied))
          {
            ...slot,
            'revision_id': 'annan',
            'title': 'Samtal',
            'starts_at': overlap ? slot['starts_at'] : '2027-01-04T13:30:00Z',
            'category_name': 'Coaching',
            'price_ore': 75000,
            'slot_id': 's2',
          },
      ],
      'occupied_times': [
        if (occupied)
          {
            'title': slot['title'],
            'performer': 'Demo',
            'starts_at': slot['starts_at'],
            'ends_at': '2027-01-03T12:45:00Z',
          },
      ],
    };
  }
}

class PerformerCalendarRepo extends CalendarRepo {
  PerformerCalendarRepo() : super(true, booked: true);

  bool secondPaymentConfirmed = false;
  int reads = 0;

  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    reads++;
    final view = await super.companyCalendar();
    if (secondPaymentConfirmed) {
      final first = (view['bookings'] as List).single as Map<String, dynamic>;
      view['bookings'] = [
        first,
        {
          ...first,
          'order_id': 'o2',
          'offer': {
            ...first['offer'] as Map<String, dynamic>,
            'title': 'Uppföljande samtal',
            'starts_at': '2027-01-04T13:00:00Z',
          },
        },
      ];
    }
    return view;
  }
}

class ReturnedCheckoutRepo extends CalendarRepo {
  ReturnedCheckoutRepo(this.state, {this.fail = false, this.foreign = false})
    : super(false);
  String state;
  final bool fail, foreign;
  int releases = 0;

  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    final data = await super.companyCalendar();
    final slot = (data['available'] as List).single;
    data['bookings'] = [
      if (!foreign)
        {
          'order_id': 'return-order',
          'state': state,
          'offer': slot,
          'resume': state == 'reserved' ? {'request_id': 'request'} : null,
        },
    ];
    if (state != 'expired') data['available'] = [];
    return data;
  }

  @override
  Future<Map<String, dynamic>> companyCommand(
    String path,
    Map<String, dynamic> body,
  ) async {
    expect(path, 'orders/return-order/actions');
    expect(body['action'], 'release');
    releases++;
    if (fail) throw DioException(requestOptions: RequestOptions(path: path));
    state = 'expired';
    return {'message': 'Kassan har stängts och reservationen har släppts.'};
  }
}

void main() {
  Future<void> mount(
    WidgetTester t,
    CalendarRepo repo, {
    String? orderId,
    bool checkoutCancelled = false,
  }) async {
    await t.pumpWidget(
      ProviderScope(
        overrides: [teacherSessionRepositoryProvider.overrideWithValue(repo)],
        child: MaterialApp(
          home: Scaffold(
            body: CompanySessionCalendar(
              orderId: orderId,
              checkoutCancelled: checkoutCancelled,
            ),
          ),
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  const interval = Duration(seconds: 2);
  Future<void> tick(WidgetTester t, [Duration by = interval]) async {
    await t.pump(by);
    await t.pumpAndSettle();
  }

  for (final scenario in [
    'avbruten',
    'betald',
    'lyckad retur före bekräftelse',
    'annans konto',
    'oklart svar',
  ]) {
    testWidgets('Return from session checkout for $scenario', (t) async {
      final repo = ReturnedCheckoutRepo(
        scenario == 'betald' ? 'confirmed' : 'reserved',
        foreign: scenario == 'annans konto',
        fail: scenario == 'oklart svar',
      );
      await openCompanyCheckout(
        'return-order',
        'https://checkout.stripe.com/',
        (_) async => true,
      );
      addTearDown(() => forgetCompanyCheckout('return-order'));
      await mount(
        t,
        repo,
        orderId: 'return-order',
        checkoutCancelled: scenario != 'lyckad retur före bekräftelse',
      );
      await tick(t);
      final shouldRelease = scenario == 'avbruten' || scenario == 'oklart svar';
      expect(repo.releases, shouldRelease ? 1 : 0);
      if (scenario == 'avbruten') {
        expect(
          find.text('Kassan har stängts och reservationen har släppts.'),
          findsOneWidget,
        );
        expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
      }
      if (scenario == 'oklart svar') {
        expect(
          find.textContaining('Vi kunde inte kontrollera betalningen'),
          findsOneWidget,
        );
        expect(find.widgetWithText(OutlinedButton, '13:00'), findsNothing);
      }
    }, skip: !kIsWeb);
  }

  testWidgets('Students can switch weeks in the seven-day calendar', (
    t,
  ) async {
    await t.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await mount(t, LiveCalendarRepo()..published = true);
    expect(
      find.byKey(const ValueKey('session-day-2026-12-28')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('session-day-2027-01-03')),
      findsOneWidget,
    );
    expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
    await t.tap(find.byTooltip('Nästa kalendervecka'));
    await t.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('session-day-2027-01-04')),
      findsOneWidget,
    );
    expect(find.widgetWithText(OutlinedButton, '14:30'), findsOneWidget);
    expect(find.widgetWithText(OutlinedButton, '13:00'), findsNothing);
    await t.tap(find.byTooltip('Föregående kalendervecka'));
    await t.pumpAndSettle();
    expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
  });

  testWidgets(
    'Students select the right service when two categories share a start time',
    (t) async {
      await t.binding.setSurfaceSize(const Size(1100, 1200));
      addTearDown(() => t.binding.setSurfaceSize(null));
      final repo = LiveCalendarRepo()
        ..published = true
        ..overlap = true;
      await mount(t, repo);
      final start = find.widgetWithText(OutlinedButton, '13:00');
      expect(start, findsOneWidget);
      await t.tap(start);
      await t.pumpAndSettle();
      expect(find.text('Vilken session vill du boka?'), findsOneWidget);
      expect(find.text('Boka'), findsNothing);
      final choice = find.widgetWithText(
        ChoiceChip,
        'Coaching · Samtal · 45 min · 750 kr',
      );
      await t.ensureVisible(choice);
      await t.tap(choice);
      await t.pumpAndSettle();
      final proceed = find.text('Boka');
      await t.ensureVisible(proceed);
      await t.tap(proceed);
      await t.pumpAndSettle();
      expect(
        find.widgetWithText(FilledButton, 'Beställ och betala 750 kr'),
        findsOneWidget,
      );
      await t.tap(find.text('Tillbaka'));
      await t.pumpAndSettle();
      repo.occupied = true;
      await tick(t);
      expect(find.text('13:00–13:45 · Upptagen'), findsOneWidget);
      expect(start, findsNothing);
      expect(proceed, findsNothing);
    },
    skip: !kIsWeb,
  ); // 'Boka' is built for the web only (company_session_picker.dart).
  testWidgets('The open student calendar refreshes new and booked slots automatically', (
    t,
  ) async {
    final repo = LiveCalendarRepo();
    await mount(t, repo);
    expect(find.text('Det finns inga lediga tider just nu.'), findsOneWidget);
    repo.published = true;
    await tick(t);
    await t.tap(find.widgetWithText(OutlinedButton, '13:00'));
    await t.pumpAndSettle();
    expect(find.textContaining('13:00–13:45'), findsOneWidget);
    await tick(t);
    expect(find.textContaining('13:00–13:45'), findsOneWidget);
    repo.occupied = true;
    await tick(t);
    expect(find.text('13:00–13:45 · Upptagen'), findsOneWidget);
    const stamp = '2027-01-03T12:00:00.000Z';
    final red = find
        .ancestor(
          of: find.text('13:00–13:45 · Upptagen'),
          matching: find.byType(DecoratedBox),
        )
        .first;
    expect(find.byKey(const ValueKey('hour-track-$stamp')), findsNothing);
    expect(
      (t.widget<DecoratedBox>(red).decoration as BoxDecoration).color,
      Theme.of(t.element(red)).colorScheme.errorContainer,
    );
    await t.tap(find.text('13:00–13:45 · Upptagen'));
    await t.pumpAndSettle();
    expect(find.text('Boka'), findsNothing);
    expect(find.widgetWithText(OutlinedButton, '13:00'), findsNothing);
    repo.occupied = false;
    await tick(t);
    expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
    expect(find.text('Boka'), findsNothing);
    expect(repo.checkout, isNull);
  });

  testWidgets('The open bookings list adds a newly paid session automatically', (
    t,
  ) async {
    await t.binding.setSurfaceSize(const Size(1100, 1200));
    addTearDown(() => t.binding.setSurfaceSize(null));
    final repo = PerformerCalendarRepo();
    await mount(t, repo);
    await t.scrollUntilVisible(
      find.text('Mina kundbokningar'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    final newSession = find.text('Uppföljande samtal');
    expect(find.text('Mina kundbokningar'), findsOneWidget);
    expect(find.text('Mina bokningar'), findsNothing);
    expect(find.text('Bokad'), findsOneWidget);
    expect(newSession, findsNothing);
    repo.secondPaymentConfirmed = true;
    await tick(t);
    expect(newSession, findsOneWidget);
    await t.ensureVisible(newSession);
    await t.pumpAndSettle();
    expect(find.text('Bokad'), findsNWidgets(2));
    await tick(t);
    expect(newSession, findsOneWidget);
  });

  testWidgets(
    'A new payment creates an interactive booking in the selected week',
    (t) async {
      await t.binding.setSurfaceSize(const Size(1100, 1150));
      addTearDown(() => t.binding.setSurfaceSize(null));
      final repo = PerformerCalendarRepo();
      await mount(t, repo);
      await t.tap(find.byTooltip('Nästa vecka'));
      await t.pumpAndSettle();
      final block = find.byKey(
        const ValueKey('planner-2027-01-04T14:00:00.000Z'),
      );
      final marked = find.descendant(
        of: block,
        matching: find.textContaining('Bokat'),
      );
      expect(marked, findsNothing);
      repo.secondPaymentConfirmed = true;
      await tick(t);
      expect(marked, findsOneWidget);
      expect(t.getSize(block).height, closeTo(52 * 0.75, .1));
      await t.ensureVisible(block);
      await t.pumpAndSettle();
      await t.tap(block);
      await t.pumpAndSettle();
      expect(
        find.descendant(
          of: find.byType(SimpleDialog),
          matching: find.text('Uppföljande samtal'),
        ),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'Returning to the calendar preserves the draft and refreshes bookings',
    (t) async {
      final repo = PerformerCalendarRepo();
      await mount(t, repo);
      await t.dragUntilVisible(
        find.text('Skapa och publicera en session').hitTestable(),
        find.byType(ListView).first,
        const Offset(0, -180),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Skapa och publicera en session'));
      await t.pumpAndSettle();
      final title = find.widgetWithText(TextField, 'Sessionens titel');
      await t.enterText(title, 'Mitt pågående utkast');
      final before = repo.reads;
      repo.secondPaymentConfirmed = true;
      await tick(t, const Duration(seconds: 10));
      expect(repo.reads, before);
      expect(
        t.widget<TextField>(title).controller!.text,
        'Mitt pågående utkast',
      );
      t.state<NavigatorState>(find.byType(Navigator)).pop();
      await t.pumpAndSettle();
      expect(repo.reads, before + 1);
      await t.scrollUntilVisible(
        find.text('Uppföljande samtal'),
        -200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Uppföljande samtal'), findsOneWidget);
    },
  );

  testWidgets(
    'Automatic refresh waits for a response and recovers from network errors',
    (t) async {
      final repo = LiveCalendarRepo()..published = true;
      await mount(t, repo);
      final pending = repo.wait = Completer<void>();
      await tick(t);
      final reads = repo.reads;
      await tick(t, const Duration(seconds: 15));
      expect(repo.reads, reads);
      repo.failure = StateError('Network error');
      pending.complete();
      await t.pumpAndSettle();
      expect(find.textContaining('Försöker igen'), findsOneWidget);
      expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
      repo.failure = null;
      repo.occupied = true;
      await tick(t);
      expect(find.textContaining('Försöker igen'), findsNothing);
      expect(find.text('13:00–13:45 · Upptagen'), findsOneWidget);
      repo.failure = DioException(
        requestOptions: RequestOptions(path: '/api/company-sessions'),
        response: Response(statusCode: 403, requestOptions: RequestOptions()),
      );
      await tick(t);
      expect(find.text('13:00–13:45 · Upptagen'), findsNothing);
    },
  );

  testWidgets(
    'Refresh stops when hidden or closed and runs immediately on return',
    (t) async {
      final repo = LiveCalendarRepo();
      await mount(t, repo);
      final original = repo.reads;
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      repo.published = true;
      await tick(t, const Duration(seconds: 20));
      expect(repo.reads, original);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await t.pumpAndSettle();
      expect(repo.reads, original + 1);
      expect(find.widgetWithText(OutlinedButton, '13:00'), findsOneWidget);
      final nav = t.state<NavigatorState>(find.byType(Navigator));
      unawaited(
        nav.push<void>(MaterialPageRoute(builder: (_) => const Scaffold())),
      );
      await t.pumpAndSettle();
      final before = repo.reads;
      repo.occupied = true;
      await tick(t, const Duration(seconds: 20));
      expect(repo.reads, before);
      nav.pop();
      await t.pumpAndSettle();
      expect(find.text('13:00–13:45 · Upptagen'), findsOneWidget);
      await t.pumpWidget(const SizedBox());
      final last = repo.reads;
      await tick(t, const Duration(seconds: 20));
      expect(repo.reads, last);
    },
  );

  testWidgets(
    'The web payment button uses the selected offer price and terms',
    (t) async {
      final now = DateTime.now().toUtc().add(const Duration(days: 3));
      final start = DateTime.utc(now.year, now.month, now.day, 12);
      final repo = CalendarRepo(false)
        ..bookingStart = start.toIso8601String()
        ..hasQuestion = true;
      String? opened;
      final original = bookingCheckoutLauncher;
      addTearDown(() => bookingCheckoutLauncher = original);
      bookingCheckoutLauncher = (url) async {
        opened = url;
        return true;
      };
      await mount(t, repo);
      await t.tap(find.widgetWithText(OutlinedButton, sessionClock(start)));
      await t.pumpAndSettle();
      final proceed = find.text('Boka');
      await t.ensureVisible(proceed);
      await t.tap(proceed);
      await t.pumpAndSettle();
      final terms = find.text('Läs köpvillkoren');
      await t.ensureVisible(terms);
      await t.tap(terms);
      await t.pumpAndSettle();
      expect(find.text('Villkor för Exempelbolag AB'), findsOneWidget);
      await t.tap(terms);
      await t.pumpAndSettle();
      await t.enterText(find.byType(TextField).first, '070-174 06 05');
      expect(find.text('Vad vill du hinna med?'), findsOneWidget);
      await t.enterText(
        find.byKey(const ValueKey('checkout-preparation-answer')),
        '  Jag vill planera nästa steg.  ',
      );
      await t.pumpAndSettle();
      await t.ensureVisible(find.byType(Checkbox));
      await t.tap(find.byType(Checkbox));
      await t.pumpAndSettle();
      expect(
        t
            .widget<FilledButton>(
              find.ancestor(
                of: find.textContaining('Beställ och betala'),
                matching: find.byType(FilledButton),
              ),
            )
            .onPressed,
        isNotNull,
      );
      await t.tap(find.textContaining('Beställ och betala'));
      await t.pumpAndSettle();
      expect(repo.checkout?['telephone'], '+46701740605');
      expect(
        repo.checkout?['preparation_answer'],
        'Jag vill planera nästa steg.',
      );
      expect(repo.checkout?['terms_version'], 'AS-KV-1');
      expect(repo.checkout?['terms_digest'], 'digest');
      expect(repo.checkout?['price_ore'], 50000);
      expect(repo.checkout?['slot_id'], 's');
      expect(repo.checkout?['early_start'], true);
      expect(opened, 'https://checkout.stripe.com/c/pay/fixture');
    },
    skip: !kIsWeb,
  );
  testWidgets('Buyers see the time, method, duration and company', (t) async {
    await mount(t, CalendarRepo(false));
    expect(find.text('Vägledning'), findsNothing);
    await t.tap(find.widgetWithText(OutlinedButton, '13:00'));
    await t.pumpAndSettle();
    expect(find.text('Vägledning'), findsOneWidget);
    expect(find.textContaining('45 min'), findsOneWidget);
    expect(find.textContaining('Exempelbolag AB'), findsOneWidget);
    expect(find.text('Skapa och publicera en session'), findsNothing);
  });
  testWidgets('Providers can review their drafts', (t) async {
    await mount(t, CalendarRepo(true));
    await t.scrollUntilVisible(
      find.text('Publicera erbjudandet'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Publicera erbjudandet'), findsOneWidget);
    await t.ensureVisible(find.text('Skapa och publicera en session'));
    await t.tap(find.text('Skapa och publicera en session'));
    await t.pumpAndSettle();
    expect(find.text('Sessionens titel'), findsOneWidget);
    expect(
      find.text('Demo ringer kunden vid den bokade tiden.'),
      findsOneWidget,
    );
    expect(find.text('Vad får kunden under sessionen?'), findsOneWidget);
    expect(find.byType(TextField), findsNWidgets(7));
    expect(find.text('Totalpris i kronor'), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Kategori'), 'Min');
    await t.pumpAndSettle();
    await t.tap(find.text('Min kategori'));
    await t.pumpAndSettle();
    expect(
      t
          .widget<TextField>(find.widgetWithText(TextField, 'Kategori'))
          .controller!
          .text,
      'Min kategori',
    );
  });
  testWidgets('Buyers confirm name, agreement and email to withdraw from a purchase', (
    t,
  ) async {
    final repo = CalendarRepo(false, booked: true, closed: true);
    await mount(t, repo);
    await t.ensureVisible(find.text('Ångra köpet'));
    await t.tap(find.text('Ångra köpet'));
    await t.pumpAndSettle();
    expect(find.text('Order o'), findsOneWidget);
    expect(find.textContaining('demo-c8b1fe7@example.invalid'), findsOneWidget);
    final submit = find.widgetWithText(
      FilledButton,
      'Bekräfta att jag frånträder avtalet',
    );
    expect(t.widget<FilledButton>(submit).onPressed, isNull);
    await t.enterText(find.widgetWithText(TextField, 'Ditt namn'), 'Anna Prov');
    await t.pumpAndSettle();
    await t.tap(submit);
    await t.pumpAndSettle();
    expect(repo.lastAction?['confirm_withdrawal'], true);
    expect(repo.lastAction?['withdrawal_name'], 'Anna Prov');
    expect(repo.lastAction?['receipt_email'], 'demo-c8b1fe7@example.invalid');
    expect(
      find.text('Mottagningsbevis för ånger från Exempelbolag AB'),
      findsOneWidget,
    );
  });
  testWidgets(
    'Buyers can answer and clear the provider question on a paid booking',
    (t) async {
      final repo = CalendarRepo(false, booked: true, closed: true)
        ..hasQuestion = true;
      await mount(t, repo);
      final open = find.text('Svara på Lisas fråga');
      await t.ensureVisible(open);
      await t.tap(open);
      await t.pumpAndSettle();
      expect(find.text('Vad vill du hinna med?'), findsOneWidget);
      await t.enterText(find.byType(TextFormField), 'Planera mitt nästa steg');
      await t.tap(find.text('Spara svar'));
      await t.pumpAndSettle();
      expect(repo.answer, 'Planera mitt nästa steg');
      await t.ensureVisible(open);
      await t.tap(open);
      await t.pumpAndSettle();
      await t.tap(find.text('Radera svar'));
      await t.pumpAndSettle();
      expect(repo.answer, isEmpty);
    },
  );

  testWidgets('Buyers can correct a phone number without displaying it in the calendar', (
    t,
  ) async {
    final repo = CalendarRepo(false, booked: true, closed: true);
    await mount(t, repo);
    expect(find.text(repo.savedPhone), findsNothing);
    await t.tap(find.text('Visa eller ändra telefonnummer'));
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextFormField), '070-174 06 06');
    await t.pumpAndSettle();
    await t.tap(find.text('Spara telefonnummer'));
    await t.pumpAndSettle();
    expect(repo.savedPhone, '+46701740606');
    expect(find.text(repo.savedPhone), findsNothing);
  });
  testWidgets('Returning from payment shows the question first for a confirmed booking', (
    t,
  ) async {
    final repo = CalendarRepo(false, booked: true, closed: true)
      ..hasQuestion = true;
    await t.pumpWidget(
      ProviderScope(
        overrides: [teacherSessionRepositoryProvider.overrideWithValue(repo)],
        child: const MaterialApp(
          home: Scaffold(body: CompanySessionCalendar(orderId: 'o')),
        ),
      ),
    );
    await t.pumpAndSettle();
    final question = find.text('Öppna Lisas fråga inför samtalet');
    expect(question.hitTestable(), findsOneWidget);
    await t.tap(question);
    await t.pumpAndSettle();
    expect(find.text('Vad vill du hinna med?'), findsOneWidget);
  });
  testWidgets('The provider can read the student response before the session', (t) async {
    final repo = CalendarRepo(true, booked: true, closed: true)
      ..hasQuestion = true
      ..answer = 'Praktiskt provsvar';
    await mount(t, repo);
    final show = find.text('Visa kundbokningen');
    await t.scrollUntilVisible(
      show,
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text(repo.answer), findsNothing);
    await t.tap(show);
    await t.pumpAndSettle();
    expect(find.text(repo.answer), findsOneWidget);
    expect(find.text('Spara svar'), findsNothing);
    expect(find.text('Radera svar'), findsNothing);
  });
  testWidgets('The provider can read the phone number for a confirmed booking', (
    t,
  ) async {
    final repo = CalendarRepo(true, booked: true, closed: true);
    await mount(t, repo);
    final show = find.text('Visa kundbokningen');
    await t.scrollUntilVisible(
      show,
      200,
      scrollable: find.byType(Scrollable).first,
    );
    await Scrollable.ensureVisible(t.element(show), alignment: 0.4);
    await t.pumpAndSettle();
    await t.tap(show);
    await t.pumpAndSettle();
    expect(find.text(repo.savedPhone), findsOneWidget);
    expect(find.text('Spara telefonnummer'), findsNothing);
  });
  testWidgets(
    'Switching accounts closes contact details and loads the new calendar',
    (t) async {
      final active = StateProvider<CalendarRepo>(
        (ref) => CalendarRepo(true, booked: true, closed: true),
      );
      final container = ProviderContainer(
        overrides: [
          teacherSessionRepositoryProvider.overrideWith(
            (ref) => ref.watch(active),
          ),
        ],
      );
      addTearDown(container.dispose);
      await t.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: const MaterialApp(
            home: Scaffold(body: CompanySessionCalendar()),
          ),
        ),
      );
      await t.pumpAndSettle();
      final show = find.text('Visa kundbokningen');
      await t.scrollUntilVisible(
        show,
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await Scrollable.ensureVisible(t.element(show), alignment: 0.4);
      await t.pumpAndSettle();
      await t.tap(show);
      await t.pumpAndSettle();
      expect(find.text('+46701740605'), findsOneWidget);
      container.read(active.notifier).state = CalendarRepo(false, closed: true);
      await t.pumpAndSettle();
      expect(find.text('+46701740605'), findsNothing);
      expect(show, findsNothing);
    },
  );
  testWidgets('A closed calendar shows no payment button', (t) async {
    await mount(t, CalendarRepo(false, closed: true));
    expect(find.text('Bokningen är stängd just nu.'), findsOneWidget);
    expect(find.text('Boka'), findsNothing);
  });
}
