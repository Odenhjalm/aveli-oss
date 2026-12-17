import 'package:flutter/material.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/practice/student/student_page.dart';
import 'package:aveli/features/practice/student/student_repository.dart';
import 'student_models_test.dart' show studentFixture;
import 'student_repository_test.dart'
    show StudentFixtureAdapter, fixtureRepository;

Map<String, dynamic> _editableBookingFamily() {
  final fixture = studentFixture();
  final family = fixture['families'][0] as Map<String, dynamic>;
  final workspace = family['workspace']['data'] as Map<String, dynamic>;
  final pending = fixture['pending']['workspace']['data'];
  workspace['state'] = 'pending_practice';
  workspace['presentation'] = pending['presentation'];
  workspace['qualification_progress'] = pending['qualification_progress'];
  workspace['actions'] = [
    {
      'kind': 'edit_contact',
      'target': <String, String>{},
      'presentation': {'label': 'Ändra kontaktuppgifter'},
    },
    {
      'kind': 'create_slot',
      'target': {
        'course_family_id': family['family'],
        'qualification_round_ref': family['round'],
      },
      'presentation': {'label': 'Lägg ut tid'},
    },
  ];
  return family;
}

Future<StudentFixtureAdapter> _pumpBookingPanel(WidgetTester tester) async {
  final family = _editableBookingFamily();
  final (repository, adapter) = fixtureRepository(family);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'synthetic-student',
            generation: 1,
          ),
        ),
        studentPracticeRepositoryProvider.overrideWithValue(repository),
      ],
      child: MaterialApp(
        locale: const Locale('sv', 'SE'),
        supportedLocales: const [Locale('sv', 'SE')],
        localizationsDelegates: const [
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        home: Scaffold(
          body: SingleChildScrollView(
            child: StudentPracticePanel(
              familyId: family['family'],
              roundRef: family['round'],
              showMaterials: false,
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  adapter.responder = (options) async => throw DioException(
    requestOptions: options,
    type: DioExceptionType.connectionTimeout,
  );
  return adapter;
}

Future<void> _chooseWallTime(
  WidgetTester tester,
  DateTime date,
  TimeOfDay time,
) async {
  final input = find.byKey(const ValueKey('practice-start-time'));
  await tester.ensureVisible(input);
  await tester.tap(input);
  await tester.pumpAndSettle();
  Navigator.of(tester.element(find.byType(DatePickerDialog))).pop(date);
  await tester.pumpAndSettle();
  Navigator.of(tester.element(find.byType(TimePickerDialog))).pop(time);
  await tester.pumpAndSettle();
}

Future<void> _chooseOccurrence(WidgetTester tester, String label) async {
  final choice = find.byKey(const ValueKey('practice-time-occurrence'));
  await tester.ensureVisible(choice);
  await tester.tap(choice);
  await tester.pumpAndSettle();
  await tester.tap(find.text(label).last);
  await tester.pumpAndSettle();
}

void main() {
  for (final (entered, expected) in const [
    ('070-174 06 05', '+46701740605'),
    ('0044 7700 900013', '+447700900013'),
  ]) {
    testWidgets(
      'contact input $entered is normalized and retry keeps its command',
      (tester) async {
        final adapter = await _pumpBookingPanel(tester);
        final phone = find.byKey(const ValueKey('practice-contact-phone'));
        await tester.ensureVisible(phone);
        await tester.enterText(phone, entered);
        final save = find.widgetWithText(
          OutlinedButton,
          'Spara kontaktuppgifter',
        );
        await tester.ensureVisible(save);
        await tester.tap(save);
        await tester.pumpAndSettle();
        final retry = find.widgetWithText(OutlinedButton, 'Försök igen');
        await tester.ensureVisible(retry);
        await tester.tap(retry);
        await tester.pumpAndSettle();
        final writes = adapter.requests
            .where((r) => r.method == 'PUT')
            .toList();
        expect(writes.length, 2);
        expect(writes[0].path, '/practice/profile/contact');
        expect(writes[0].data['phone_number'], expected);
        expect(writes[1].data['phone_number'], expected);
        expect(writes[1].data['command_id'], writes[0].data['command_id']);
      },
    );
  }

  testWidgets('invalid contact input shows Swedish help without a write', (
    tester,
  ) async {
    final adapter = await _pumpBookingPanel(tester);
    final phone = find.byKey(const ValueKey('practice-contact-phone'));
    await tester.ensureVisible(phone);
    await tester.enterText(phone, '07O-174 06 05');
    final save = find.widgetWithText(OutlinedButton, 'Spara kontaktuppgifter');
    await tester.ensureVisible(save);
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(
      find.text('Ange ett giltigt telefonnummer, till exempel 070 174 06 08.'),
      findsOneWidget,
    );
    expect(adapter.requests.any((r) => r.method == 'PUT'), isFalse);
    await tester.ensureVisible(phone);
    await tester.enterText(phone, '070-174 06 05');
    await tester.pumpAndSettle();
    expect(
      find.text('Ange ett giltigt telefonnummer, till exempel 070 174 06 08.'),
      findsNothing,
    );
  });

  for (final (month, expected) in const [
    (1, '2027-01-15T10:30:00+01:00'),
    (6, '2027-06-15T10:30:00+02:00'),
  ]) {
    testWidgets(
      'ordinary Swedish time in month $month needs no offset choice',
      (tester) async {
        final adapter = await _pumpBookingPanel(tester);
        await _chooseWallTime(
          tester,
          DateTime(2027, month, 15),
          const TimeOfDay(hour: 10, minute: 30),
        );
        expect(
          find.byKey(const ValueKey('practice-time-occurrence')),
          findsNothing,
        );
        final create = find.widgetWithText(OutlinedButton, 'Lägg ut tid');
        expect(tester.widget<OutlinedButton>(create).onPressed, isNotNull);
        await tester.ensureVisible(create);
        await tester.tap(create);
        await tester.pumpAndSettle();
        final write = adapter.requests.singleWhere(
          (r) => r.method == 'POST' && r.path.endsWith('/slots'),
        );
        expect(write.data['starts_at'], expected);
      },
    );
  }

  testWidgets('a nonexistent spring time cannot be submitted', (tester) async {
    final adapter = await _pumpBookingPanel(tester);
    await _chooseWallTime(
      tester,
      DateTime(2027, 3, 28),
      const TimeOfDay(hour: 2, minute: 30),
    );
    expect(
      find.text(
        'Tiden finns inte när klockan ställs om till sommartid. Välj en annan tid.',
      ),
      findsOneWidget,
    );
    final create = find.widgetWithText(OutlinedButton, 'Lägg ut tid');
    expect(tester.widget<OutlinedButton>(create).onPressed, isNull);
    expect(adapter.requests.any((r) => r.method == 'POST'), isFalse);
  });

  for (final (label, expected) in const [
    ('Första gången (sommartid)', '2027-10-31T02:30:00+02:00'),
    ('Andra gången (vintertid)', '2027-10-31T02:30:00+01:00'),
  ]) {
    testWidgets('the autumn hour requires the explicit choice $label', (
      tester,
    ) async {
      final adapter = await _pumpBookingPanel(tester);
      await _chooseWallTime(
        tester,
        DateTime(2027, 10, 31),
        const TimeOfDay(hour: 2, minute: 30),
      );
      final create = find.widgetWithText(OutlinedButton, 'Lägg ut tid');
      expect(tester.widget<OutlinedButton>(create).onPressed, isNull);
      expect(find.text('Välj tillfälle'), findsOneWidget);
      await _chooseOccurrence(tester, label);
      expect(tester.widget<OutlinedButton>(create).onPressed, isNotNull);
      await tester.ensureVisible(create);
      await tester.tap(create);
      await tester.pumpAndSettle();
      final write = adapter.requests.singleWhere(
        (r) => r.method == 'POST' && r.path.endsWith('/slots'),
      );
      expect(write.data['starts_at'], expected);
    });
  }

  testWidgets('changing the wall time clears a previous autumn choice', (
    tester,
  ) async {
    await _pumpBookingPanel(tester);
    await _chooseWallTime(
      tester,
      DateTime(2027, 10, 31),
      const TimeOfDay(hour: 2, minute: 30),
    );
    await _chooseOccurrence(tester, 'Andra gången (vintertid)');
    final create = find.widgetWithText(OutlinedButton, 'Lägg ut tid');
    expect(tester.widget<OutlinedButton>(create).onPressed, isNotNull);
    await _chooseWallTime(
      tester,
      DateTime(2027, 10, 31),
      const TimeOfDay(hour: 2, minute: 45),
    );
    final choice = tester.widget<DropdownButton<String>>(
      find.byKey(const ValueKey('practice-time-occurrence')),
    );
    expect(choice.value, isNull);
    expect(tester.widget<OutlinedButton>(create).onPressed, isNull);
  });

  testWidgets(
    'pausing an uncertain cancellation retains the same command on return',
    (tester) async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repository, adapter) = fixtureRepository(f);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.authenticated(
                userId: 'synthetic-student',
                generation: 1,
              ),
            ),
            studentPracticeRepositoryProvider.overrideWithValue(repository),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: StudentPracticePanel(
                  familyId: f['family'],
                  roundRef: f['round'],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      adapter.responder = (options) async => throw DioException(
        requestOptions: options,
        type: DioExceptionType.connectionTimeout,
      );
      final cancel = find.widgetWithText(OutlinedButton, 'Avboka');
      await tester.ensureVisible(cancel);
      await tester.tap(cancel);
      await tester.pumpAndSettle();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      expect(find.text('Synthetic method'), findsNothing);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      final retry = find.widgetWithText(OutlinedButton, 'Försök igen');
      await tester.ensureVisible(retry);
      await tester.tap(retry);
      await tester.pumpAndSettle();
      final writes = adapter.requests.where((r) => r.method == 'POST').toList();
      expect(writes, hasLength(2));
      expect(writes[0].path, writes[1].path);
      expect(writes[0].data, writes[1].data);
    },
  );
  testWidgets(
    'real pinned workspace and report render, session closure removes private editor',
    (tester) async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repository, adapter) = fixtureRepository(f);
      adapter.report = f['variants'][0]['reread'];
      final session = StateProvider<AuthSessionScope>(
        (_) => const AuthSessionScope.authenticated(
          userId: 'synthetic-student',
          generation: 1,
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authSessionScopeProvider.overrideWith((ref) => ref.watch(session)),
            studentPracticeRepositoryProvider.overrideWithValue(repository),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: StudentPracticePanel(
                  familyId: f['family'],
                  roundRef: f['round'],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text(f['workspace']['data']['presentation']['title']),
        findsOneWidget,
      );
      expect(find.text('Synthetic method'), findsOneWidget);
      final open = find.widgetWithText(OutlinedButton, 'Visa bokningen');
      await tester.ensureVisible(open);
      await tester.tap(open);
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('reflection:own_development')),
        findsOneWidget,
      );
      final scope = ProviderScope.containerOf(
        tester.element(find.byType(StudentPracticePanel)),
      );
      scope.read(session.notifier).state = const AuthSessionScope.anonymous();
      await tester.pumpAndSettle();
      expect(find.byType(TextField), findsNothing);
      expect(find.text('Synthetic method'), findsNothing);
    },
  );
  testWidgets(
    'fresh denied workspace cannot keep previous private report visible',
    (tester) async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repository, adapter) = fixtureRepository(f);
      adapter.report = f['variants'][0]['reread'];
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.authenticated(
                userId: 'synthetic-student',
                generation: 1,
              ),
            ),
            studentPracticeRepositoryProvider.overrideWithValue(repository),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: StudentPracticePanel(
                  familyId: f['family'],
                  roundRef: f['round'],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final open = find.widgetWithText(OutlinedButton, 'Visa bokningen');
      await tester.ensureVisible(open);
      await tester.tap(open);
      await tester.pumpAndSettle();
      adapter.responder = (_) async => adapter.json({}, 403);
      final reload = find.widgetWithText(TextButton, 'Försök igen');
      await tester.ensureVisible(reload);
      await tester.tap(reload);
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('reflection:own_development')),
        findsNothing,
      );
      expect(find.text('Synthetic method'), findsNothing);
      expect(
        find.text('Underlaget kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
    },
  );
}
