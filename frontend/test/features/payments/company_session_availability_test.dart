import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/presentation/company_session_calendar.dart';
import 'package:aveli/features/payments/presentation/company_session_entry.dart';
import 'package:aveli/features/payments/presentation/company_session_picker.dart';
import 'package:flutter/material.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'company_session_calendar_test.dart' show CalendarRepo;

class WindowsRepo extends CalendarRepo {
  WindowsRepo(super.manage);
  bool multi = false;
  bool approved = true;
  bool delegated = false;
  bool isTest = false;
  int publishFailures = 0;
  int availabilityWrites = 0;
  final commands = <String, Map<String, dynamic>>{};
  @override
  Future<Map<String, dynamic>> companyCommand(
    String path,
    Map<String, dynamic> body,
  ) async {
    if (path == 'offers/rev/publish' && publishFailures > 0) {
      publishFailures--;
      throw StateError('Publiceringen misslyckades');
    }
    if (path == 'offers/rev/availability') availabilityWrites++;
    commands[path] = body;
    return path == 'offers' ? {'revision_id': 'rev'} : {};
  }

  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    final state = await super.companyCalendar();
    final offer = {
      'revision_id': 'rev',
      'title': 'Healing',
      'category_name': 'Samtal',
      'description': 'Telefonsamtal',
      'delivery_method': 'Telefon',
      'duration_minutes': 45,
      'price_ore': 50000,
      'company_notice_minutes': 120,
      'sale_approved': approved,
      'test_artifact': isTest,
      'sales_grant_id': delegated ? 'grant' : null,
      'published_at': commands.containsKey('offers/rev/publish')
          ? '2026-12-01'
          : null,
      'price_bound': commands.containsKey('offers/rev/publish'),
      'windows': [
        if (commands.containsKey('offers/rev/availability'))
          {
            'id': 'win',
            'starts_at': '2026-12-04T08:00:00Z',
            'ends_at': '2026-12-04T16:00:00Z',
          },
      ],
    };
    return {
      ...state,
      'stockholm_today': '2026-12-01',
      'available': [],
      'own_slots': [],
      'own_offers': [
        if (manage && commands.containsKey('offers')) offer,
        if (manage && multi)
          {...offer, 'revision_id': 'coach', 'title': 'Vägledning'},
      ],
      'own_breaks': [
        if (manage && commands['breaks'] != null)
          for (final day in commands['breaks']!['dates'])
            if (!commands.containsKey('breaks/$day/withdraw'))
              {
                'id': day,
                'day': day,
                'starts_at': '${day}T11:00:00Z',
                'ends_at': '${day}T12:00:00Z',
                'from_time': '12:00',
                'until_time': '13:00',
              },
      ],
      'occupied_times': [
        if (!manage)
          {
            'title': 'Healing',
            'performer': 'Demo',
            'starts_at': '2026-12-01T12:00:00Z',
            'ends_at': '2026-12-01T12:45:00Z',
          },
      ],
      'available_windows': [
        if (!manage && multi)
          for (final (rev, minutes, price) in [
            ('rev', 45, 65000),
            ('long', 90, 90000),
          ])
            {
              ...offer,
              'revision_id': rev,
              'service_id': 'rev',
              'window_id': 'w-$rev',
              'duration_minutes': minutes,
              'price_ore': price,
              'scheduled_start': true,
              'first_start': '2026-12-01T09:00:00Z',
              'last_start': '2026-12-01T09:00:00Z',
            },
        if (!manage && !multi)
          {
            ...offer,
            'window_id': 'win',
            'first_start': '2026-12-01T07:00:00Z',
            'last_start': '2026-12-01T11:15:00Z',
          },
      ],
    };
  }
}

void main() {
  Future<void> mount(WidgetTester t, WindowsRepo repo) async {
    await t.binding.setSurfaceSize(const Size(1100, 1150));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await t.pumpWidget(
      ProviderScope(
        overrides: [teacherSessionRepositoryProvider.overrideWithValue(repo)],
        child: MaterialApp(
          locale: const Locale('sv', 'SE'),
          supportedLocales: const [Locale('sv', 'SE')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const Scaffold(body: CompanySessionCalendar()),
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  testWidgets('The seller saves two prices and custom start times across multiple days', (
    t,
  ) async {
    final repo = WindowsRepo(true)..commands['offers'] = {};
    await mount(t, repo);
    Future<void> click(Finder target) async {
      await t.ensureVisible(target.last);
      await t.pumpAndSettle();
      await t.tap(target.last);
      await t.pumpAndSettle();
    }

    await click(find.text('Ändra session'));
    await click(find.text('Lägg till längd'));
    await t.enterText(
      find.widgetWithText(TextField, 'Längd i minuter').last,
      '90',
    );
    await t.enterText(
      find.widgetWithText(TextField, 'Totalpris i kronor').last,
      '950',
    );
    await click(find.text('Spara ändringar'));
    expect(repo.commands['offers/rev/edit']?['additional_variants'], [
      {'duration_minutes': 90, 'price_ore': 95000},
    ]);
    await click(find.text('Lägg till lediga tider'));
    await click(find.byKey(const ValueKey('2026-12-01')));
    await click(find.byKey(const ValueKey('2026-12-02')));
    await click(find.text('Egna klockslag'));
    await t.enterText(
      find.widgetWithText(TextField, 'Starttider'),
      '10.15, 13.00',
    );
    await click(find.text('Förhandsvisa starttider'));
    expect(repo.commands['offers/rev/availability/preview']?['start_minutes'], [
      615,
      780,
    ]);
    await click(find.text('Spara tider'));
    expect(repo.commands['offers/rev/availability']?['start_minutes'], [
      615,
      780,
    ]);
    expect(repo.commands['offers/rev/availability']?['dates'], [
      '2026-12-01',
      '2026-12-02',
    ]);
  });

  testWidgets(
    'All services start selected and the seller can narrow a session',
    (t) async {
      final repo = WindowsRepo(true)..multi = true;
      repo.commands.addAll({'offers': {}, 'offers/rev/publish': {}});
      await mount(t, repo);
      Future<void> click(Finder f) async {
        await t.ensureVisible(f.last);
        await t.pumpAndSettle();
        await t.tap(f.last);
        await t.pumpAndSettle();
      }

      await click(find.text('Lägg till ledig tid'));
      expect(find.text('Alla publicerade tjänster ingår'), findsOneWidget);
      await click(find.byKey(const ValueKey('2026-12-02')));
      await click(find.text('Förhandsvisa starttider'));
      expect(repo.commands['passes/preview']?['revision_ids'], [
        'coach',
        'rev',
      ]);
      await click(find.text('Välj tjänster för passet'));
      await click(find.widgetWithText(FilterChip, 'Healing'));
      await click(find.text('Spara tider'));
      expect(repo.commands['passes']?['revision_ids'], ['coach']);
    },
  );

  testWidgets(
    'Today appears first and an available quarter hour can start a longer call',
    (t) async {
      await initializeDateFormatting('sv');
      final view = await WindowsRepo(false).companyCalendar();
      final offer =
          (view['available_windows'] as List).single as Map<String, dynamic>;
      view['stockholm_today'] = '2026-11-30';
      view['available_windows'] = [
        {
          ...offer,
          'first_start': '2026-12-01T12:45:00Z',
          'last_start': '2026-12-01T12:45:00Z',
        },
      ];
      await t.pumpWidget(
        MaterialApp(
          theme: ThemeData(visualDensity: VisualDensity.compact),
          home: Scaffold(
            body: SingleChildScrollView(
              child: CompanySessionPicker(
                view: view,
                busy: false,
                onOrder: (_) {},
                openWeb: (_, _) {},
              ),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      final chip = find.widgetWithText(OutlinedButton, '13:45');
      expect(chip, findsNothing);
      await t.tap(find.text('Nästa lediga dag'));
      await t.pumpAndSettle();
      const stamp = '2026-12-01T12:00:00.000Z';
      final track = find.byKey(const ValueKey('hour-track-$stamp'));
      final red = find.text('13:00–13:45 · Upptagen');
      expect(track, findsNothing);
      expect(find.byType(Slider), findsNothing);
      expect(t.getSize(chip).height, greaterThanOrEqualTo(52));
      expect(red, findsOneWidget);
      await t.tap(red);
      await t.pumpAndSettle();
      expect(find.text('Healing'), findsNothing);
      await t.tap(chip);
      await t.pumpAndSettle();
      expect(find.textContaining('13:45–14:30'), findsOneWidget);
    },
  );

  testWidgets(
    'The seven-day view supports creating and editing sessions and breaks',
    (t) async {
      final repo = WindowsRepo(true)
        ..commands.addAll({
          'offers': {},
          'offers/rev/publish': {},
          'offers/rev/availability': {},
        });
      await mount(t, repo);
      final calendar = find.byKey(
        const ValueKey('planner-2026-12-02T10:00:00.000Z'),
      );
      Future<void> click(Finder target) async {
        await t.ensureVisible(target.last);
        await t.pumpAndSettle();
        await t.tap(target.last);
        await t.pumpAndSettle();
      }

      expect(find.text('Min arbetskalender'), findsOneWidget);
      expect(find.byTooltip('Nästa vecka'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('planner-2026-12-06T09:00:00.000Z')),
        findsOneWidget,
      );
      await click(calendar);
      await click(find.widgetWithText(ListTile, 'Lägg till ledig tid'));
      expect(
        t
            .widget<TextField>(find.widgetWithText(TextField, 'Från'))
            .controller!
            .text,
        '10:00',
      );
      await click(find.text('Spara tider'));
      expect(repo.commands['passes']?['dates'], ['2026-12-02']);
      expect(repo.commands['passes']?['revision_ids'], ['rev']);
      final existing = find.byKey(
        const ValueKey('planner-2026-12-04T12:00:00.000Z'),
      );
      await click(existing);
      await click(find.widgetWithText(ListTile, 'Ändra pass'));
      await click(find.text('Spara tider'));
      expect(repo.commands['passes']?['previous_windows'], ['win']);
      await click(existing);
      await click(find.widgetWithText(ListTile, 'Lägg in paus'));
      await click(find.text('Spara paus'));
      expect(repo.commands['breaks']?['from_time'], '12:00');
      await click(existing);
      await click(find.widgetWithText(ListTile, 'Ändra paus'));
      await t.enterText(find.widgetWithText(TextField, 'Till'), '12:45');
      await click(find.text('Spara paus'));
      final edit = repo.commands['breaks/2026-12-04/edit']!;
      expect(edit['dates'], ['2026-12-04']);
      expect(edit['until_time'], '12:45');
      expect(edit.containsKey('replaces_window_id'), isFalse);
    },
  );

  testWidgets(
    'Mobile shows one day and preserves it across automatic refreshes',
    (t) async {
      final repo = WindowsRepo(true);
      await mount(t, repo);
      await t.binding.setSurfaceSize(const Size(390, 844));
      await t.pumpAndSettle();
      Finder hour(int day) =>
          find.byKey(ValueKey('planner-2026-12-0${day}T09:00:00.000Z'));
      expect(hour(1), findsOneWidget);
      expect(hour(2), findsNothing);
      await t.tap(find.byTooltip('Nästa dag'));
      await t.pumpAndSettle();
      await t.pump(const Duration(seconds: 2));
      await t.pumpAndSettle();
      expect(hour(1), findsNothing);
      expect(hour(2), findsOneWidget);
      await t.ensureVisible(hour(2));
      await t.pumpAndSettle();
      await t.tap(hour(2));
      await t.pumpAndSettle();
      await t.tap(find.widgetWithText(ListTile, 'Lägg in paus'));
      await t.pumpAndSettle();
      await t.tap(find.text('Spara paus'));
      await t.pumpAndSettle();
      expect(repo.commands['breaks']?['dates'], ['2026-12-02']);
      expect(repo.commands['breaks']?['from_time'], '09:00');
    },
  );

  testWidgets('Buyers see the offered start and end times for the selected duration', (
    t,
  ) async {
    await mount(t, WindowsRepo(false)..multi = true);
    final longer = find.widgetWithText(
      ChoiceChip,
      'Samtal · Healing · 90 min · 900 kr',
    );
    expect(longer, findsNothing);
    final time = find.widgetWithText(OutlinedButton, '10:00');
    expect(time, findsOneWidget);
    expect(find.text('Visa alla lediga starttider'), findsNothing);
    await t.ensureVisible(time);
    await t.pumpAndSettle();
    await t.tap(time);
    await t.pumpAndSettle();
    await t.ensureVisible(longer);
    await t.pumpAndSettle();
    await t.tap(longer);
    await t.pumpAndSettle();
    expect(find.textContaining('10:00–11:30 · 900'), findsOneWidget);
  });

  testWidgets('Editing a session and confirming deletion are separate actions', (
    t,
  ) async {
    final repo = WindowsRepo(true)..commands['offers'] = {};
    await mount(t, repo);
    Future<void> click(String text) async {
      final match = find.text(text).last;
      await t.ensureVisible(match);
      await t.pumpAndSettle();
      await t.tap(match);
      await t.pumpAndSettle();
    }

    await click('Ändra session');
    final fields = find.byType(TextField);
    expect(t.widget<TextField>(fields.at(0)).controller!.text, 'Samtal');
    expect(t.widget<TextField>(fields.at(1)).controller!.text, 'Healing');
    expect(t.widget<TextField>(fields.at(5)).controller!.text, '2');
    await t.enterText(fields.at(0), 'Coachning');
    await t.enterText(fields.at(1), 'Vägledning');
    await click('Spara ändringar');
    expect(repo.commands['offers/rev/edit']?['title'], 'Vägledning');
    expect(repo.commands['offers/rev/edit']?['category_name'], 'Coachning');
    expect(repo.commands['offers/rev/edit']?['price_ore'], 50000);
    await click('Ta bort session');
    await click('Behåll sessionen');
    expect(repo.commands.containsKey('offers/rev/remove'), isFalse);
    await click('Ta bort session');
    await click('Ta bort sessionen');
    expect(repo.commands.containsKey('offers/rev/remove'), isTrue);
  });

  testWidgets(
    'Save an undated offer and apply the same interval on two days',
    (t) async {
      final repo = WindowsRepo(true);
      await mount(t, repo);
      await t.dragUntilVisible(
        find.text('Skapa och publicera en session').hitTestable(),
        find.byType(ListView).first,
        const Offset(0, -180),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Skapa och publicera en session'));
      await t.pumpAndSettle();
      final fields = find.byType(TextField);
      for (final (i, value) in [
        'Samtal',
        'Healing',
        'Telefonsamtal',
        '45',
        '500',
        '2',
        'Vilket tilltalsnamn ska Demo använda?',
      ].indexed) {
        await t.enterText(fields.at(i), value);
      }
      await t.tap(find.text('Spara utkast'));
      await t.pumpAndSettle();
      expect(repo.commands['offers']?['company_notice_minutes'], 120);
      expect(
        repo.commands['offers']?['preparation_question'],
        'Vilket tilltalsnamn ska Demo använda?',
      );
      expect(repo.commands['offers']!.containsKey('starts'), false);
      final publish = find.widgetWithText(
        FilledButton,
        'Publicera erbjudandet',
      );
      expect(t.widget<FilledButton>(publish).onPressed, isNotNull);
      await t.ensureVisible(find.text('Lägg till lediga tider'));
      await t.pumpAndSettle();
      await t.tap(find.text('Lägg till lediga tider'));
      await t.pumpAndSettle();
      await t.tap(find.byKey(const ValueKey('2026-12-01')));
      await t.pump();
      await t.tap(find.byKey(const ValueKey('2026-12-04')));
      await t.pump();
      await t.tap(find.text('Spara tider'));
      await t.pumpAndSettle();
      final block = repo.commands['offers/rev/availability']!;
      expect(block['dates'], ['2026-12-01', '2026-12-04']);
      expect(block['start_minutes'], isEmpty);
      expect(block['from_time'], '09:00');
      expect(block['until_time'], '17:00');
      await t.ensureVisible(publish);
      await t.pumpAndSettle();
      await t.tap(publish);
      await t.pumpAndSettle();
      expect(repo.commands.containsKey('offers/rev/publish'), isTrue);
      expect(find.text('Publicerat'), findsOneWidget);
    },
  );
  testWidgets('The seller adds lunch breaks across days and reopens one day', (
    t,
  ) async {
    final repo = WindowsRepo(true);
    await mount(t, repo);
    await t.tap(find.text('Lägg in paus'));
    await t.pumpAndSettle();
    expect(find.text('Pausen gäller alla dina sessioner.'), findsOneWidget);
    for (final i in [1, 2]) {
      await t.tap(find.byKey(ValueKey('2026-12-0${i + 1}')));
      await t.pump();
    }
    await t.tap(find.text('Spara paus'));
    await t.pumpAndSettle();
    final body = repo.commands['breaks']!;
    expect(body['dates'], ['2026-12-02', '2026-12-03']);
    expect(body['from_time'], '12:00');
    expect(body['until_time'], '13:00');
    expect(find.text('12:00–13:00 (svensk tid)'), findsNWidgets(2));
    await t.tap(find.text('Ta bort paus').first);
    await t.pumpAndSettle();
    expect(repo.commands.containsKey('breaks/2026-12-02/withdraw'), isTrue);
    expect(find.textContaining('Otillgänglig ·'), findsOneWidget);
  });

  testWidgets(
    'Mobile supports publishing a session with multiple dates and custom minutes',
    (t) async {
      final repo = WindowsRepo(true)..delegated = true;
      await mount(t, repo);
      await t.binding.setSurfaceSize(const Size(390, 844));
      await t.pumpAndSettle();
      await t.dragUntilVisible(
        find.text('Skapa och publicera en session').hitTestable(),
        find.byType(ListView).first,
        const Offset(0, -180),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Skapa och publicera en session'));
      await t.pumpAndSettle();
      final fields = find.byType(TextField);
      for (final (i, value) in [
        'Samtal',
        'Vägledning',
        'En individuell session',
        '45',
        '500',
        '2',
      ].indexed) {
        await t.enterText(fields.at(i), value);
      }
      await t.tap(find.text('Välj lediga tider'));
      await t.pumpAndSettle();
      expect(repo.commands.keys, ['offers']);
      await t.tap(find.text('Välj veckans vardagar'));
      await t.tap(find.byTooltip('Nästa vecka'));
      await t.pumpAndSettle();
      await t.tap(find.byKey(const ValueKey('2026-12-07')));
      await t.pumpAndSettle();
      expect(find.text('5 dagar valda'), findsOneWidget);
      await t.enterText(find.widgetWithText(TextField, 'Från'), '7');
      await t.enterText(find.widgetWithText(TextField, 'Till'), '7:10');
      await t.tap(find.text('Spara och publicera'));
      await t.pumpAndSettle();
      expect(
        find.text('Välj ett intervall på minst 45 minuter.'),
        findsOneWidget,
      );
      expect(repo.commands.length, 1);
      await t.enterText(find.widgetWithText(TextField, 'Till'), '1315');
      await t.tap(find.text('Spara och publicera'));
      await t.pumpAndSettle();
      expect(repo.commands.keys, [
        'offers',
        'offers/rev/availability',
        'offers/rev/publish',
      ]);
      final payload = repo.commands['offers/rev/availability']!;
      expect(payload['dates'], [
        '2026-12-01',
        '2026-12-02',
        '2026-12-03',
        '2026-12-04',
        '2026-12-07',
      ]);
      expect(payload['from_time'], '07:00');
      expect(payload['until_time'], '13:15');
      await t.scrollUntilVisible(
        find.text('Publicerat'),
        180,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Publicerat'), findsOneWidget);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'Publishing a saved draft with no slots opens time selection',
    (t) async {
      final repo = WindowsRepo(true)..commands['offers'] = {};
      await mount(t, repo);
      await t.tap(find.text('Publicera erbjudandet'));
      await t.pumpAndSettle();
      expect(find.text('Välj lediga tider'), findsOneWidget);
      expect(find.text('Spara och publicera'), findsOneWidget);
      await t.tap(find.byTooltip('Avbryt'));
      await t.pumpAndSettle();
      expect(repo.commands.keys, ['offers']);
    },
  );

  testWidgets(
    'A failed publication preserves the time slots for retry',
    (t) async {
      final repo = WindowsRepo(true)..commands['offers'] = {};
      repo.publishFailures = 1;
      await mount(t, repo);
      await t.tap(find.text('Publicera erbjudandet'));
      await t.pumpAndSettle();
      await t.tap(find.byKey(const ValueKey('2026-12-04')));
      await t.pumpAndSettle();
      await t.tap(find.text('Spara och publicera'));
      await t.pumpAndSettle();
      expect(repo.availabilityWrites, 1);
      expect(find.text('1 sparat tidsintervall'), findsOneWidget);
      expect(find.text('Publicerat'), findsNothing);
      await t.tap(find.text('Publicera erbjudandet'));
      await t.pumpAndSettle();
      expect(find.text('Publicerat'), findsOneWidget);
      expect(repo.availabilityWrites, 1);
    },
  );

  testWidgets('The seller explicitly accepts a price including 25% VAT', (
    t,
  ) async {
    final repo = WindowsRepo(true)..delegated = true;
    repo.commands.addAll({'offers': {}, 'offers/rev/availability': {}});
    await mount(t, repo);
    expect(find.textContaining('Priset inkluderar 25 % moms.'), findsOneWidget);
    await t.ensureVisible(find.text('Publicera erbjudandet'));
    await t.pumpAndSettle();
    await t.tap(find.text('Publicera erbjudandet'));
    await t.pumpAndSettle();
    expect(repo.commands.containsKey('offers/rev/publish'), true);
  });
  testWidgets('Test drafts appear separately without a publish button', (
    t,
  ) async {
    final repo = WindowsRepo(true)..isTest = true;
    repo.commands.addAll({'offers': {}, 'offers/rev/availability': {}});
    await mount(t, repo);
    expect(find.textContaining('Testutkast'), findsOneWidget);
    expect(find.text('Publicera erbjudandet'), findsNothing);
    expect(find.text('Lägg till lediga tider'), findsNothing);
  });
  testWidgets('Approval is required even with scheduled slots', (t) async {
    final repo = WindowsRepo(true)..approved = false;
    repo.commands.addAll({'offers': {}, 'offers/rev/availability': {}});
    await mount(t, repo);
    expect(find.textContaining('bolagets godkännande'), findsOneWidget);
    expect(
      t
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Publicera erbjudandet'),
          )
          .onPressed,
      isNull,
    );
  });
  test('The daylight saving transition distinguishes repeated start times', () {
    expect(sessionClock(DateTime.parse('2026-10-25T00:30:00Z')), '02:30 CEST');
    expect(sessionClock(DateTime.parse('2026-10-25T01:30:00Z')), '02:30 CET');
  });

  testWidgets(
    'Changing the day and service clears the time and respects a closed checkout',
    (t) async {
      await initializeDateFormatting('sv');
      final repo = WindowsRepo(false);
      final data = await repo.companyCalendar();
      final window =
          (data['available_windows'] as List).single as Map<String, dynamic>;
      data['checkout_open'] = false;
      data['available_windows'] = [
        window,
        {
          ...window,
          'revision_id': 'annan',
          'title': 'Vägledning',
          'first_start': '2026-12-03T08:10:00Z',
          'last_start': '2026-12-03T08:10:00Z',
        },
      ];
      data['occupied_times'] = [
        {
          ...((data['occupied_times'] as List).single as Map<String, dynamic>),
          'starts_at': '2026-12-02T12:00:00Z',
          'ends_at': '2026-12-02T12:45:00Z',
        },
      ];
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: CompanySessionPicker(
                view: data,
                busy: false,
                onOrder: (_) => fail('Checkout is closed'),
                openWeb: (_, _) => fail('Checkout is closed'),
              ),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.widgetWithText(OutlinedButton, '08:00'));
      await t.pumpAndSettle();
      expect(find.textContaining('08:00–08:45'), findsOneWidget);
      expect(find.text('Boka'), findsNothing);
      await t.tap(find.byKey(const ValueKey('session-day-2026-12-02')));
      await t.pumpAndSettle();
      expect(
        find.text('Inga lediga starttider den här dagen.'),
        findsOneWidget,
      );
      expect(find.textContaining('08:00–08:45'), findsNothing);
      expect(find.text('13:00–13:45 · Upptagen'), findsOneWidget);
      await t.tap(find.text('Nästa lediga dag'));
      await t.pumpAndSettle();
      expect(find.text('09:10'), findsOneWidget);
      expect(find.text('13:00–13:45 · Upptagen'), findsNothing);
      expect(find.text('Kassan är stängd just nu.'), findsOneWidget);
    },
  );

  testWidgets(
    'Buyers select the minute and see the correct time before payment',
    (t) async {
      final repo = WindowsRepo(false);
      await mount(t, repo);
      expect(find.text('Lägg in paus'), findsNothing);
      final blocked = find.text('13:00–13:45 · Upptagen');
      expect(blocked, findsOneWidget);
      expect(find.byType(DropdownMenu<DateTime>), findsNothing);
      final hour = find.widgetWithText(OutlinedButton, '10:00');
      await t.ensureVisible(hour);
      await t.pumpAndSettle();
      await t.tap(hour);
      await t.pumpAndSettle();
      expect(find.byType(Slider), findsNothing);
      final change = find.text('Annan starttid');
      await t.ensureVisible(change);
      await t.pumpAndSettle();
      await t.tap(change);
      await t.pumpAndSettle();
      final fields = find.descendant(
        of: find.byType(TimePickerDialog),
        matching: find.byType(TextField),
      );
      await t.enterText(fields.last, '20');
      await t.tap(find.text('Välj tid'));
      await t.pumpAndSettle();
      expect(find.textContaining('10:20–11:05'), findsOneWidget);
      final proceed = find.text('Boka');
      await t.ensureVisible(proceed);
      await t.pumpAndSettle();
      await t.tap(proceed);
      await t.pumpAndSettle();
      expect(find.text('Din bokning med Demo'), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(Dialog),
          matching: find.textContaining('Kl. 10:20–11:05'),
        ),
        findsOneWidget,
      );
      expect(repo.commands, isEmpty);
    },
    skip: !identical(0, 0.0),
  ); // The customer checkout is available on the web.
}
