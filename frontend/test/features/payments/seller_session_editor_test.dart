import 'dart:async';

import 'package:dio/dio.dart';
import 'package:aveli/features/payments/data/seller_directory_repository.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'seller_directory_test.dart' as directory;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/presentation/booking_page.dart';
import 'package:aveli/features/payments/presentation/seller_session_editor.dart';

import 'booking_page_test.dart' as booking;

Map<String, dynamic> offerJson() => {
  'offer_id': 'offer',
  'session_id': 'offer',
  'revision_id': 'group-1',
  'title': 'Vägledning',
  'notice_minutes': 90,
  'family_id': null,
  'family_title': null,
  'category_id': 'category',
  'category_name': 'Samtal',
  'variants': [
    {'revision_id': 'short', 'duration_minutes': 45, 'price_ore': 50000},
    {'revision_id': 'long', 'duration_minutes': 90, 'price_ore': 90000},
  ],
  'windows': [
    {
      'id': 'window',
      'starts_at': '2026-12-02T08:00:00Z',
      'ends_at': '2026-12-02T16:00:00Z',
      'start_minutes': [615, 780],
      'actions': ['edit', 'withdraw'],
    },
  ],
  'actions': ['edit', 'remove', 'add_availability', 'preview_availability'],
};

Map<String, dynamic> breakJson() => {
  'id': 'pause',
  'starts_at': '2026-12-02T11:00:00Z',
  'ends_at': '2026-12-02T12:00:00Z',
  'actions': ['edit', 'withdraw'],
};

Map<String, dynamic> optionJson({
  bool longer = false,
  bool canReserve = true,
}) => {
  'offer_id': 'offer',
  'revision_id': longer ? 'long' : 'short',
  'window_id': 'window',
  'title': 'Vägledning',
  'display_name': 'Säljaren',
  'category_name': 'Samtal',
  'family_title': null,
  'starts_at': '2026-12-02T09:15:00Z',
  'ends_at': longer ? '2026-12-02T10:45:00Z' : '2026-12-02T10:00:00Z',
  'duration_minutes': longer ? 90 : 45,
  'price_ore': longer ? 90000 : 50000,
  'actions': canReserve ? ['reserve'] : <String>[],
};

class SchedulingRepo extends booking.FakeRepo {
  SchedulingRepo({bool pro = false, this.allow = true})
    : super(teacher: !pro, pro: pro);
  final bool allow;
  final commands = <(String, Map<String, dynamic>)>[];
  bool windowPresent = false, breakPresent = false, offerPresent = true;
  int windowFailures = 0;
  Object? scheduleFailure, openFailure;
  Completer<void>? savePending;
  bool offerReadDelayed = false;
  Completer<SellerSessionSchedule>? schedulePending;
  final selectedDays = <String?>[];

  @override
  Future<SellerSessionSchedule> sellerSchedule() async {
    if (scheduleFailure != null) throw scheduleFailure!;
    if (offerReadDelayed) return schedulePending!.future;
    final data = offerJson();
    if (pro) {
      data['family_id'] = 'fam-1';
      data['family_title'] = 'Healing';
      data['category_id'] = null;
      data['category_name'] = null;
    }
    if (!windowPresent) data['windows'] = [];
    if (!allow) {
      data['actions'] = <String>[];
      for (final w in data['windows']) w['actions'] = <String>[];
    }
    final pause = breakJson();
    if (!allow) pause['actions'] = <String>[];
    return SellerSessionSchedule(
      today: DateTime.utc(2026, 12, 1),
      offers: offerPresent ? [SellerSessionOffer.fromJson(data)] : [],
      breaks: breakPresent ? [SellerSessionBreak.fromJson(pause)] : [],
      actions: allow ? ['create_offer', 'add_break'] : [],
      texts: booking.texts,
    );
  }

  @override
  Future<SellerSessionOptions> sellerOpenOptions({String? day}) async {
    selectedDays.add(day);
    if (openFailure != null) throw openFailure!;
    return SellerSessionOptions(
      today: DateTime.utc(2026, 12, 1),
      selectedDay: DateTime.parse('${day ?? '2026-12-02'}T00:00:00Z'),
      lastDay: DateTime.utc(2027, 1, 11),
      items: day == null || day == '2026-12-02'
          ? [
              SellerSessionOption.fromJson(optionJson(canReserve: allow)),
              SellerSessionOption.fromJson(
                optionJson(longer: true, canReserve: allow),
              ),
            ]
          : [],
      texts: booking.texts,
    );
  }

  @override
  Future<void> saveSellerOffer(
    Map<String, dynamic> body, {
    String? offerId,
  }) async {
    commands.add((offerId == null ? 'create' : 'edit', {...body}));
    if (savePending != null) await savePending!.future;
  }

  @override
  Future<Map<String, dynamic>> previewSellerAvailability(
    String offerId,
    Map<String, dynamic> body,
  ) async {
    commands.add(('preview', {...body}));
    return {
      'options': [
        {
          'duration_minutes': 45,
          'starts': ['2026-12-02T09:15:00Z'],
        },
        {
          'duration_minutes': 90,
          'starts': ['2026-12-02T12:00:00Z'],
        },
      ],
    };
  }

  @override
  Future<void> saveSellerAvailability(
    String offerId,
    Map<String, dynamic> body,
  ) async {
    commands.add(('availability', {...body}));
    if (windowFailures-- > 0) {
      throw const TeacherSessionRefusal(
        'busy',
        'Tiden krockar med en bokning. Välj en annan tid.',
        409,
      );
    }
    windowPresent = true;
  }

  @override
  Future<void> withdrawSellerWindow(
    String windowId, {
    required String requestId,
  }) async {
    commands.add((
      'withdraw_window',
      {'id': windowId, 'request_id': requestId},
    ));
    windowPresent = false;
  }

  @override
  Future<void> saveSellerBreak(
    Map<String, dynamic> body, {
    String? breakId,
  }) async {
    commands.add((breakId == null ? 'add_break' : 'edit_break', {...body}));
    breakPresent = true;
  }

  @override
  Future<void> withdrawSellerBreak(
    String breakId, {
    required String requestId,
  }) async {
    commands.add(('withdraw_break', {'id': breakId, 'request_id': requestId}));
    breakPresent = false;
  }

  @override
  Future<void> removeSellerOffer(
    SellerSessionOffer offer, {
    required String requestId,
  }) async {
    commands.add((
      'remove_offer',
      {
        'offer_id': offer.offerId,
        'expected_revision_id': offer.revisionId,
        'request_id': requestId,
      },
    ));
    offerPresent = false;
  }

  @override
  Future<void> reserveSellerOption(
    SellerSessionOption option, {
    required String requestId,
  }) async {
    commands.add((
      'reserve',
      {
        'revision_id': option.revisionId,
        'window_id': option.windowId,
        'starts_at': option.startsAt.toIso8601String(),
        'request_id': requestId,
      },
    ));
  }
}

class SchedulingReadRaceRepo extends SchedulingRepo {
  final expiry = DateTime.utc(2026, 12, 1, 10);
  int historyReads = 0;
  Completer<TeacherSessionPage<TeacherBooking>>? nextHistory;
  final optionGates = <String?, Completer<SellerSessionOptions>>{};

  TeacherSessionPage<TeacherBooking> history({required bool initial}) =>
      TeacherSessionPage([
        TeacherBooking(
          reservationId: 'race-booking',
          state: initial ? 'waiting_payment' : 'booked',
          title: initial ? 'Väntande bokning' : 'Uppdaterad bokning',
          startsAt: expiry.add(const Duration(days: 1)),
          priceOre: 60000,
          expiresAt: initial ? expiry : null,
          refundedOre: null,
        ),
      ], booking.texts);

  SellerSessionOptions options(String day, {bool stale = false}) =>
      SellerSessionOptions(
        today: DateTime.utc(2026, 12, 1),
        selectedDay: DateTime.parse('${day}T00:00:00Z'),
        lastDay: DateTime.utc(2027, 1, 11),
        items: day == '2026-12-02' ? [
          SellerSessionOption.fromJson({
            ...optionJson(longer: true),
            if (stale) 'title': 'Föråldrad fullprojektion',
          }),
        ] : [],
        texts: booking.texts,
      );

  @override
  Future<SellerSessionOptions> sellerOpenOptions({String? day}) async {
    selectedDays.add(day);
    final gate = optionGates.remove(day);
    if (gate != null) return gate.future;
    return options(day ?? '2026-12-02');
  }

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({bool sold = false}) async {
    if (sold) return super.bookings(sold: true);
    historyReads++;
    final gate = nextHistory;
    nextHistory = null;
    if (gate != null) return gate.future;
    return history(initial: historyReads == 1);
  }
}

class DelayedCheckoutRepo extends booking.FakeRepo {
  int historyReads = 0;
  final lateHistory = Completer<TeacherSessionPage<TeacherBooking>>();

  TeacherSessionPage<TeacherBooking> history(String title) =>
      TeacherSessionPage([
        TeacherBooking(
          reservationId: 'private-old-account',
          state: 'payment_processing',
          title: title,
          startsAt: DateTime.utc(2026, 12, 2, 10),
          priceOre: 60000,
          expiresAt: null,
          refundedOre: null,
        ),
      ], booking.texts);

  @override
  Future<TeacherSessionPage<TeacherBooking>> bookings({bool sold = false}) async {
    if (sold) return super.bookings(sold: true);
    historyReads++;
    if (historyReads == 1) return history('Tidigare kontots betalning');
    return lateHistory.future;
  }
}

Future<void> click(WidgetTester t, Finder finder) async {
  await t.ensureVisible(finder.last);
  await t.pumpAndSettle();
  await t.tap(finder.last);
  await t.pumpAndSettle();
}

Future<void> ownTab(WidgetTester t, SchedulingRepo repo) async {
  await booking.mount(t, repo);
  await click(t, find.text('Mina sessioner'));
}

Future<void> editor(
  WidgetTester t, {
  bool pro = false,
  SellerSessionOffer? existing,
  required Future<String?> Function(Map<String, dynamic>) save,
}) async {
  await t.pumpWidget(
    MaterialApp(
      home: Builder(
        builder: (context) => Scaffold(
          body: FilledButton(
            onPressed: () => showDialog<bool>(
              context: context,
              builder: (_) => SellerSessionEditor(
                basis: pro ? 'pro' : 'teacher',
                families: pro
                    ? const [SellerFamily(familyId: 'fam-1', title: 'Healing')]
                    : const [],
                categories: const [],
                texts: booking.texts,
                existing: existing,
                save: save,
              ),
            ),
            child: const Text('Öppna'),
          ),
        ),
      ),
    ),
  );
  await click(t, find.text('Öppna'));
}

void main() {
  setUp(() {
    bookingClock = () => DateTime(2026, 11, 30, 12);
  });

  test(
    'The transport reads the projection and binds the correct target, revision and command',
    () async {
      final requests = <RequestOptions>[];
      final dio = Dio();
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            requests.add(options);
            final Map<String, dynamic> data;
            if (options.method == 'GET' && options.path.endsWith('/open')) {
              data = {
                'stockholm_today': '2026-12-01',
                'selected_day': options.queryParameters['day'] ?? '2026-12-02',
                'last_day': '2027-01-11',
                'options': [optionJson(longer: true)],
              };
            } else if (options.method == 'GET') {
              data = {
                'stockholm_today': '2026-12-01',
                'own_offers': [offerJson()],
                'own_breaks': [breakJson()],
                'actions': ['create_offer', 'add_break'],
              };
            } else if (options.path.endsWith('/preview')) {
              data = {
                'options': [
                  {'duration_minutes': 90, 'starts': []},
                ],
              };
            } else {
              data = {};
            }
            handler.resolve(
              Response(
                requestOptions: options,
                data: {'data': data, 'texts': booking.texts},
              ),
            );
          },
        ),
      );
      final repo = TeacherSessionRepository(dio);
      final schedule = await repo.sellerSchedule();
      final offer = schedule.offers.single;
      expect(schedule.today, DateTime.utc(2026, 12, 1));
      expect(offer.revisionId, 'group-1');
      expect(offer.variants.last.revisionId, 'long');
      expect(offer.windows.single.startMinutes, [615, 780]);
      expect(schedule.breaks.single.id, 'pause');
      expect(schedule.actions, ['create_offer', 'add_break']);
      final option = (await repo.sellerOpenOptions()).items.single;
      expect(option.priceOre, 90000);
      expect(option.endsAt, DateTime.utc(2026, 12, 2, 10, 45));

      final body = <String, dynamic>{
        'request_id': 'request',
        'expected_revision_id': 'group-1',
        'dates': ['2026-12-02'],
        'from_time': '09:00',
        'until_time': '17:00',
        'start_minutes': [615],
      };
      await repo.saveSellerOffer({'request_id': 'new', 'variants': []});
      await repo.saveSellerOffer(body, offerId: 'offer/a');
      final preview = await repo.previewSellerAvailability('offer', body);
      expect((preview['options'] as List).single['duration_minutes'], 90);
      await repo.saveSellerAvailability('offer', {
        ...body,
        'replaces_window_id': 'window',
      });
      await repo.withdrawSellerWindow('window', requestId: 'withdraw-window');
      await repo.saveSellerBreak(body);
      await repo.saveSellerBreak(body, breakId: 'pause');
      await repo.withdrawSellerBreak('pause', requestId: 'withdraw-break');
      await repo.removeSellerOffer(offer, requestId: 'remove');
      await repo.reserveSellerOption(option, requestId: 'reserve');
      expect(requests.map((r) => r.path).toList(), [
        '/teacher-sessions/scheduling',
        '/teacher-sessions/scheduling/open',
        '/teacher-sessions/scheduling/offers',
        '/teacher-sessions/scheduling/offers/offer%2Fa/edit',
        '/teacher-sessions/scheduling/offers/offer/availability/preview',
        '/teacher-sessions/scheduling/offers/offer/availability',
        '/teacher-sessions/scheduling/availability/window/withdraw',
        '/teacher-sessions/scheduling/breaks',
        '/teacher-sessions/scheduling/breaks/pause/edit',
        '/teacher-sessions/scheduling/breaks/pause/withdraw',
        '/teacher-sessions/scheduling/offers/offer/remove',
        '/teacher-sessions/scheduling/reservations',
      ]);
      expect((requests[5].data as Map)['expected_revision_id'], 'group-1');
      expect((requests[5].data as Map)['replaces_window_id'], 'window');
      expect((requests[10].data as Map)['expected_revision_id'], 'group-1');
      expect((requests.last.data as Map)['revision_id'], 'long');
      expect((requests.last.data as Map)['window_id'], 'window');
      expect(
        (requests.last.data as Map)['starts_at'],
        '2026-12-02T09:15:00.000Z',
      );
      expect((requests.last.data as Map)['request_id'], 'reserve');
      expect(
        requests.every((r) => !r.path.contains('company-sessions')),
        isTrue,
      );
      final nextDay = await repo.sellerOpenOptions(day: '2026-12-03');
      expect(requests.last.queryParameters['day'], '2026-12-03');
      expect(nextDay.selectedDay, DateTime.utc(2026, 12, 3));
      expect(nextDay.lastDay, DateTime.utc(2027, 1, 11));
    },
  );

  test(
    'The transport distinguishes a closed surface from a localized version refusal',
    () async {
      var status = 410;
      final dio = Dio();
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            handler.reject(
              DioException(
                requestOptions: options,
                type: DioExceptionType.badResponse,
                response: Response(
                  requestOptions: options,
                  statusCode: status,
                  data: {
                    'detail': {
                      'code': 'offer_changed',
                      'message':
                          'Sessionen ändrades i en annan flik. Öppna den igen.',
                    },
                  },
                ),
              ),
            );
          },
        ),
      );
      final repo = TeacherSessionRepository(dio);
      await expectLater(
        repo.sellerSchedule(),
        throwsA(isA<TeacherSessionsDark>()),
      );
      status = 409;
      await expectLater(
        repo.saveSellerOffer({
          'request_id': 'same-command',
          'expected_revision_id': 'group-1',
        }, offerId: 'offer'),
        throwsA(
          isA<TeacherSessionRefusal>()
              .having((e) => e.code, 'code', 'offer_changed')
              .having((e) => e.status, 'status', 409)
              .having(
                (e) => e.message,
                'message',
                'Sessionen ändrades i en annan flik. Öppna den igen.',
              ),
        ),
      );
    },
  );

  for (final pro in [false, true]) {
    testWidgets(
      'The first session supports multiple durations for ${pro ? 'Pro' : 'teacher'}',
      (t) async {
        if (pro) {
          t.view.physicalSize = const Size(390, 844);
          t.view.devicePixelRatio = 1;
          addTearDown(t.view.resetPhysicalSize);
          addTearDown(t.view.resetDevicePixelRatio);
        }
        Map<String, dynamic>? sent;
        await editor(
          t,
          pro: pro,
          save: (body) async {
            sent = body;
            return null;
          },
        );
        expect(
          find.byKey(const Key('offer-family')),
          pro ? findsOneWidget : findsNothing,
        );
        await t.enterText(find.byKey(const Key('offer-title')), 'Samtal');
        await t.enterText(find.byKey(const Key('offer-price')), '500');
        await t.enterText(find.byKey(const Key('offer-notice')), '1,5');
        await click(t, find.byKey(const Key('offer-add-length')));
        await t.enterText(find.byKey(const Key('offer-minutes-1')), '90');
        await t.enterText(find.byKey(const Key('offer-price-1')), '900');
        await click(t, find.byKey(const Key('offer-submit')));
        expect(sent?['variants'], [
          {'duration_minutes': 60, 'price_ore': 50000},
          {'duration_minutes': 90, 'price_ore': 90000},
        ]);
        expect(sent?['notice_minutes'], 90);
        expect(sent?['family_id'], pro ? 'fam-1' : null);
        expect(sent!.containsKey('starts'), isFalse);
        expect(find.byType(SellerSessionEditor), findsNothing);
        expect(t.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'A refusal preserves input and command identity until the input changes',
    (t) async {
      final bodies = <Map<String, dynamic>>[];
      await editor(
        t,
        save: (body) async {
          bodies.add({...body});
          return 'Sessionen ändrades i en annan flik. Öppna den igen.';
        },
      );
      await t.enterText(find.byKey(const Key('offer-title')), 'Mitt samtal');
      await t.enterText(find.byKey(const Key('offer-price')), '500');
      await click(t, find.byKey(const Key('offer-submit')));
      expect(
        find.text('Sessionen ändrades i en annan flik. Öppna den igen.'),
        findsOneWidget,
      );
      expect(
        t
            .widget<TextField>(find.byKey(const Key('offer-title')))
            .controller!
            .text,
        'Mitt samtal',
      );
      await click(t, find.byKey(const Key('offer-submit')));
      expect(bodies[1]['request_id'], bodies[0]['request_id']);
      await t.enterText(find.byKey(const Key('offer-price')), '550');
      await click(t, find.byKey(const Key('offer-submit')));
      expect(bodies[2]['request_id'], isNot(bodies[0]['request_id']));
      expect(bodies[2]['variants'].single['price_ore'], 55000);
    },
  );

  testWidgets(
    'Duplicate durations fail before writing and preserve existing seller settings',
    (t) async {
      var writes = 0;
      Map<String, dynamic>? body;
      await editor(
        t,
        existing: SellerSessionOffer.fromJson(offerJson()),
        save: (value) async {
          writes++;
          body = value;
          return null;
        },
      );
      expect(find.byKey(const Key('offer-family')), findsNothing);
      await t.enterText(find.byKey(const Key('offer-minutes-1')), '45');
      await click(t, find.byKey(const Key('offer-submit')));
      expect(writes, 0);
      expect(find.text('Ange varje längd en gång.'), findsOneWidget);
      await t.enterText(find.byKey(const Key('offer-minutes-1')), '90');
      await click(t, find.byKey(const Key('offer-submit')));
      expect(writes, 1);
      expect(body?['expected_revision_id'], 'group-1');
      expect(body?['category_id'], 'category');
    },
  );

  testWidgets(
    'Multi-date intervals support preview, stable retry and editable grouping',
    (t) async {
      final repo = SchedulingRepo()..windowFailures = 1;
      await ownTab(t, repo);
      await click(t, find.byKey(const ValueKey('seller-add-window-offer')));
      await click(t, find.byKey(const ValueKey('2026-12-02')));
      await click(t, find.byKey(const ValueKey('2026-12-03')));
      await click(t, find.text('Egna klockslag'));
      await t.enterText(
        find.widgetWithText(TextField, 'Starttider'),
        '10.15, 13.00',
      );
      await click(t, find.text('Förhandsvisa starttider'));
      final preview = repo.commands.single.$2;
      expect(preview['expected_revision_id'], 'group-1');
      expect(preview['start_minutes'], [615, 780]);
      expect(find.textContaining('45 min · 10:15'), findsOneWidget);
      await click(t, find.text('Spara tider'));
      expect(
        find.text('Tiden krockar med en bokning. Välj en annan tid.'),
        findsOneWidget,
      );
      await click(t, find.text('Spara tider'));
      final saves = repo.commands.where((c) => c.$1 == 'availability').toList();
      expect(saves.length, 2);
      expect(saves[0].$2['request_id'], saves[1].$2['request_id']);
      expect(saves.last.$2['dates'], ['2026-12-02', '2026-12-03']);
      expect(saves.last.$2['from_time'], '09:00');
      expect(saves.last.$2['until_time'], '17:00');
      await click(t, find.text('Ändra lediga tider'));
      await t.enterText(find.widgetWithText(TextField, 'Till'), '16:00');
      await click(t, find.text('Spara tider'));
      expect(repo.commands.last.$2['replaces_window_id'], 'window');
      expect(repo.commands.last.$2['expected_revision_id'], 'group-1');
      await click(t, find.text('Dra in tiden'));
      expect(repo.commands.last.$1, 'withdraw_window');
      expect(find.byKey(const ValueKey('seller-window-window')), findsNothing);
    },
  );

  testWidgets(
    'Pro starts with the same break controls for updates and removal',
    (t) async {
      final repo = SchedulingRepo(pro: true);
      await ownTab(t, repo);
      expect(find.text('Paus för dina betalda sessioner'), findsOneWidget);
      await click(t, find.byKey(const Key('seller-add-break')));
      await click(t, find.byKey(const ValueKey('2026-12-02')));
      await click(t, find.byKey(const ValueKey('2026-12-03')));
      await click(t, find.text('Spara paus'));
      expect(repo.commands.single.$1, 'add_break');
      expect(repo.commands.single.$2['dates'], ['2026-12-02', '2026-12-03']);
      expect(repo.commands.single.$2['from_time'], '12:00');
      expect(repo.commands.single.$2.containsKey('start_minutes'), isFalse);
      await t.scrollUntilVisible(
        find.text('Ändra paus'),
        200,
        scrollable: find.descendant(
          of: find.ancestor(
            of: find.byKey(const ValueKey('seller-offer-offer')),
            matching: find.byType(ListView),
          ),
          matching: find.byType(Scrollable),
        ),
      );
      await click(t, find.text('Ändra paus'));
      await t.enterText(find.widgetWithText(TextField, 'Från'), '14:00');
      await t.enterText(find.widgetWithText(TextField, 'Till'), '15:00');
      await click(t, find.text('Spara paus'));
      expect(repo.commands.last.$1, 'edit_break');
      expect(repo.commands.last.$2['dates'], ['2026-12-02']);
      expect(repo.commands.last.$2['from_time'], '14:00');
      await click(t, find.text('Ta bort paus'));
      expect(repo.commands.last.$1, 'withdraw_break');
      expect(find.byKey(const ValueKey('seller-break-pause')), findsNothing);
    },
  );

  testWidgets('Deletion requires separate confirmation and sends the displayed version', (
    t,
  ) async {
    final repo = SchedulingRepo();
    await ownTab(t, repo);
    await click(t, find.text('Ta bort session'));
    await click(t, find.text('Behåll sessionen'));
    expect(repo.commands, isEmpty);
    await click(t, find.text('Ta bort session'));
    await click(t, find.widgetWithText(FilledButton, 'Ta bort session'));
    expect(repo.commands.single.$1, 'remove_offer');
    expect(repo.commands.single.$2['expected_revision_id'], 'group-1');
    expect(find.byKey(const ValueKey('seller-offer-offer')), findsNothing);
  });

  testWidgets(
    'Empty server actions hide seller writes without granting permission',
    (t) async {
      final repo = SchedulingRepo(allow: false)
        ..windowPresent = true
        ..breakPresent = true;
      await ownTab(t, repo);
      expect(find.byKey(const Key('create-offer')), findsNothing);
      expect(find.byKey(const Key('seller-add-break')), findsNothing);
      expect(find.text('Ändra session'), findsNothing);
      expect(find.text('Ändra lediga tider'), findsNothing);
      expect(find.text('Ta bort paus'), findsNothing);
      expect(repo.commands, isEmpty);
    },
  );

  testWidgets(
    'The catalog passes exact duration, price and Swedish start time to the reservation',
    (t) async {
      final repo = SchedulingRepo();
      final catalog = directory.DirectoryFake();
      await booking.mount(t, repo, catalog: catalog);
      await click(t, find.text('Lediga tider'));
      await directory.directoryClick(t, find.byKey(const Key('directory-next-opaque-seller')));
      final option = catalog.choices('2026-12-02').items.last;
      await directory.directoryReveal(t,
        find.byKey(ValueKey('directory-option-${option.selectionKey}')));
      expect(find.textContaining('10:15–11:45'), findsOneWidget);
      expect(find.textContaining('90 min · 900'), findsOneWidget);
      await directory.directoryClick(t,
        find.byKey(ValueKey('directory-reserve-${option.selectionKey}')));
      expect(repo.commands.single.$1, 'reserve');
      expect(repo.commands.single.$2['revision_id'], 'long');
      expect(repo.commands.single.$2['window_id'], 'window');
      expect(repo.commands.single.$2['starts_at'], '2026-12-02T09:15:00.000Z');
      expect(repo.selectedDays, isEmpty);
    },
  );

  testWidgets('The buyer catalog follows the server day and hides stale openings', (t) async {
    final repo = SchedulingRepo();
    final catalog = directory.DirectoryFake();
    await booking.mount(t, repo, catalog: catalog);
    await click(t, find.text('Lediga tider'));
    await directory.directoryClick(t, find.byKey(const Key('directory-next-opaque-seller')));
    await click(t, find.byKey(const Key('directory-next-day')));
    expect(catalog.days.last, '2026-12-03');
    expect(find.textContaining('10:15–11:45'), findsNothing);
    expect(find.byKey(const Key('directory-empty')), findsOneWidget);
    expect(find.text('Tidigare publicerade tider'), findsNothing);
    await click(t, find.byKey(const Key('directory-previous-day')));
    expect(catalog.days.last, '2026-12-02');
    final longer = catalog.choices('2026-12-02').items.last;
    await directory.directoryReveal(t,
      find.byKey(ValueKey('directory-option-${longer.selectionKey}')));
    expect(find.textContaining('10:15–11:45'), findsOneWidget);
    expect(repo.selectedDays, isEmpty);
  });

  for (final dark in [false, true]) {
    testWidgets(
      'Schedule failure (${dark ? 'closed' : 'unavailable'}) preserves previous bookings and payment',
      (t) async {
        final failure = dark ? const TeacherSessionsDark() : StateError('unavailable');
        final repo = SchedulingRepo()..scheduleFailure = failure;
        final catalog = directory.DirectoryFake()..listFailure =
          const SellerDirectoryRefusal('not_available',
            'Uppgiften är inte tillgänglig.', 410, directory.directoryTexts);
        await booking.mount(t, repo, catalog: catalog);
        expect(find.text('Betald session'), findsNWidgets(2));
        await click(t, find.text('Lediga tider'));
        expect(find.text('Uppgiften är inte tillgänglig.'), findsOneWidget);
        expect(find.byKey(const Key('directory-choose-day')), findsNothing);
        expect(find.text('Inga lediga tider.'), findsNothing);
        expect(find.byKey(const Key('reserve-s1')), findsNothing);
        await click(t, find.text('Mina bokningar'));
        expect(find.byKey(const Key('pay-r1')), findsOneWidget);
        expect(find.textContaining('Betalningen är verifierad'), findsOneWidget);
        expect(find.textContaining('Återbetalt 600'), findsOneWidget);
        await click(t, find.text('Mina sessioner'));
        expect(find.byKey(const ValueKey('seller-own-unavailable')), findsOneWidget);
        expect(find.byKey(const Key('create-offer')), findsNothing);
        expect(find.byKey(const Key('seller-add-break')), findsNothing);
        expect(find.byKey(const Key('withdraw-a')), findsOneWidget);
        await click(t, find.text('Sålda sessioner'));
        expect(find.byKey(const Key('booking-x1')), findsOneWidget);
        expect(repo.commands, isEmpty);
        repo.scheduleFailure = null;
        await click(t, find.text('Mina sessioner'));
        await click(t, find.descendant(
          of: find.byKey(const ValueKey('seller-own-unavailable')),
          matching: find.text('Försök igen')));
        expect(find.byKey(const Key('create-offer')), findsOneWidget);
        expect(find.byKey(const ValueKey('seller-own-unavailable')), findsNothing);
        expect(t.takeException(), isNull);
      },
    );
  }

  testWidgets('A failed catalog day change clears old selections and retries the requested day', (t) async {
    final repo = SchedulingRepo();
    final catalog = directory.DirectoryFake();
    await booking.mount(t, repo, catalog: catalog);
    await click(t, find.text('Lediga tider'));
    await directory.directoryClick(t, find.byKey(const Key('directory-next-opaque-seller')));
    catalog.optionsFailure = StateError('unavailable');
    await click(t, find.byKey(const Key('directory-next-day')));
    expect(catalog.days.last, '2026-12-03');
    expect(find.textContaining('10:15–11:45'), findsNothing);
    expect(find.byKey(const Key('directory-choose-day')), findsNothing);
    expect(find.text('Inga lediga sessioner matchar ditt val.'), findsNothing);
    catalog.optionsFailure = null;
    await click(t, find.text('Försök igen'));
    expect(catalog.days.last, '2026-12-03');
    expect(find.byKey(const Key('directory-empty')), findsOneWidget);
    expect(repo.commands, isEmpty);
    expect(repo.selectedDays, isEmpty);
  });

  for (final dayFirst in [true, false]) {
    testWidgets(
      'Catalog day selection and automatic history refresh are independent with ${dayFirst ? 'day first' : 'history first'}',
      (t) async {
        final repo = SchedulingReadRaceRepo();
        final catalog = directory.DirectoryFake();
        var now = repo.expiry.subtract(const Duration(seconds: 1));
        bookingClock = () => now;
        await booking.mount(t, repo, catalog: catalog);
        await click(t, find.text('Lediga tider'));
        await directory.directoryClick(t, find.byKey(const Key('directory-next-opaque-seller')));
        final dayReply = Completer<SellerDirectoryOptions>();
        final historyReply = Completer<TeacherSessionPage<TeacherBooking>>();
        catalog.optionGates['2026-12-03'] = dayReply;
        repo.nextHistory = historyReply;
        if (dayFirst) {
          await t.tap(find.byKey(const Key('directory-next-day')));
          await t.pump();
          now = repo.expiry;
          await t.pump(const Duration(seconds: 1));
          dayReply.complete(catalog.choices('2026-12-03'));
          await t.pumpAndSettle();
          expect(t.widget<IconButton>(find.byKey(const Key('directory-next-day'))).onPressed, isNotNull);
          historyReply.complete(repo.history(initial: false));
        } else {
          now = repo.expiry;
          await t.pump(const Duration(seconds: 1));
          await t.tap(find.byKey(const Key('directory-next-day')));
          await t.pump();
          historyReply.complete(repo.history(initial: false));
          await t.pump();
          await t.tap(find.text('Mina bokningar'));
          await t.pump();
          await t.pump(const Duration(milliseconds: 350));
          expect(find.textContaining('Uppdaterad bokning'), findsOneWidget);
          dayReply.complete(catalog.choices('2026-12-03'));
        }
        await t.pumpAndSettle();
        expect(repo.historyReads, 2);
        expect(repo.selectedDays, isEmpty);
        await click(t, find.text('Mina bokningar'));
        expect(find.textContaining('Uppdaterad bokning'), findsOneWidget);
        expect(find.byKey(const Key('pay-race-booking')), findsNothing);
        await click(t, find.text('Lediga tider'));
        expect(catalog.days, ['2026-12-02', '2026-12-03', '2026-12-03']);
        await click(t, find.byKey(const Key('directory-choose-day')));
        final picker = t.widget<DatePickerDialog>(find.byType(DatePickerDialog));
        expect([picker.initialDate!.year, picker.initialDate!.month,
          picker.initialDate!.day], [2026, 12, 3]);
        await click(t, find.text('Avbryt'));
        expect(t.takeException(), isNull);
      },
    );
  }

  testWidgets('Switching accounts stops checkout polling and ignores late bookings', (t) async {
    final first = DelayedCheckoutRepo();
    final second = booking.SettlingRepo(bookedAfterReads: null);
    final active = StateProvider<TeacherSessionRepository>((ref) => first);
    final container = ProviderContainer(overrides: [
      sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake()),
      profileWindowAvailableProvider.overrideWithValue(false),
      teacherSessionRepositoryProvider.overrideWith((ref) => ref.watch(active)),
      bookingCaseQueueAskedProvider.overrideWithValue(false),
    ]);
    addTearDown(container.dispose);
    await t.pumpWidget(UncontrolledProviderScope(
      container: container,
      child: const MaterialApp(home: BookingPage(checkoutOutcome: 'return')),
    ));
    await t.pumpAndSettle();
    expect(first.historyReads, 1);
    await t.pump(bookingSettleInterval);
    await t.pump();
    expect(first.historyReads, 2);
    container.read(active.notifier).state = second;
    await t.pumpAndSettle();
    expect(find.byKey(const Key('pay-r9')), findsOneWidget);
    expect(second.reads, 1);
    first.lateHistory.complete(first.history('Privat svar från förra kontot'));
    await t.pumpAndSettle();
    expect(find.textContaining('Privat svar från förra kontot'), findsNothing);
    expect(find.byKey(const Key('booking-private-old-account')), findsNothing);
    expect(find.byKey(const Key('pay-r9')), findsOneWidget);
    await t.pump(bookingSettleInterval * 2);
    await t.pump();
    expect(first.historyReads, 2);
    expect(second.reads, 1);
    expect(t.takeException(), isNull);
  });

  testWidgets(
    'Switching accounts closes the form and discards late writes',
    (t) async {
      final first = SchedulingRepo()..savePending = Completer<void>();
      final second = booking.FakeRepo();
      final active = StateProvider<TeacherSessionRepository>((ref) => first);
      final container = ProviderContainer(
        overrides: [
      sellerDirectoryRepositoryProvider.overrideWithValue(directory.DirectoryFake()),
      profileWindowAvailableProvider.overrideWithValue(false),
          teacherSessionRepositoryProvider.overrideWith(
            (ref) => ref.watch(active),
          ),
          bookingCaseQueueAskedProvider.overrideWithValue(false),
        ],
      );
      addTearDown(container.dispose);
      await t.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: const MaterialApp(home: BookingPage()),
        ),
      );
      await t.pumpAndSettle();
      await click(t, find.text('Mina sessioner'));
      await click(t, find.byKey(const Key('create-offer')));
      await t.enterText(find.byKey(const Key('offer-title')), 'Privat titel');
      await t.enterText(find.byKey(const Key('offer-price')), '500');
      await click(t, find.byKey(const Key('offer-submit')));
      expect(first.commands.length, 1);
      container.read(active.notifier).state = second;
      await t.pumpAndSettle();
      expect(find.byType(SellerSessionEditor), findsNothing);
      expect(find.text('Privat titel'), findsNothing);
      first.savePending!.complete();
      await t.pumpAndSettle();
      expect(find.text('Mina sessioner'), findsNothing);
      expect(second.calls, isEmpty);
      expect(t.takeException(), isNull);
    },
  );
}
