import 'dart:async';

import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/payments/presentation/company_session_checkout_dialog.dart';
import 'package:aveli/features/payments/presentation/company_session_provider_bookings.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

Map<String, dynamic> booking({String id = 'o', String name = 'Testkund'}) => {
  'order_id': id,
  'buyer_display_name': name,
  'providing': true,
  'state': 'confirmed',
  'offer': {
    'title': 'Vägledning',
    'starts_at': '2027-01-03T12:00:00Z',
    'ends_at': '2027-01-03T12:45:00Z',
    'duration_minutes': 45,
  },
};

CompanySessionPerformerDetails details({
  String id = 'o',
  String name = 'Testkund',
  CompanySessionPreparationState state =
      CompanySessionPreparationState.answered,
  bool contact = true,
  String answer = 'Jag vill planera nästa steg.',
}) => CompanySessionPerformerDetails(
  orderId: id,
  buyerDisplayName: name,
  telephone: contact ? '+46701740605' : null,
  question:
      {
        CompanySessionPreparationState.answered,
        CompanySessionPreparationState.unanswered,
      }.contains(state)
      ? 'Vad vill du hinna med?'
      : null,
  answer: state == CompanySessionPreparationState.answered ? answer : null,
  preparationState: state,
  contactAvailable: contact,
);

Future<void> mountDetails(
  WidgetTester tester, {
  required PerformerDetailsLoader loader,
  Map<String, dynamic>? item,
  Object? account,
  Future<bool> Function(Uri)? launch,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: CompanySessionProviderBookingDetails(
            key: const ValueKey('private-details'),
            booking: item ?? booking(),
            accountIdentity: account ?? 'same-test-account',
            loadDetails: loader,
            launchPhone: launch,
          ),
        ),
      ),
    ),
  );
}

void main() {
  setUpAll(() => initializeDateFormatting('sv'));

  testWidgets('The empty provider booking list explains its state', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: CompanySessionProviderBookings(
            bookings: const [],
            onOpen: (_) {},
          ),
        ),
      ),
    );
    expect(find.text('Mina kundbokningar'), findsOneWidget);
    expect(find.text('Du har inga kundbokningar just nu.'), findsOneWidget);
  });

  testWidgets('The customer card shows the name and Swedish start and end times first', (
    tester,
  ) async {
    Map<String, dynamic>? opened;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: CompanySessionProviderBookings(
            bookings: [booking()],
            onOpen: (item) => opened = item,
          ),
        ),
      ),
    );
    expect(find.text('Testkund'), findsOneWidget);
    expect(find.textContaining('13:00–13:45'), findsOneWidget);
    expect(find.textContaining('3 januari 2027'), findsOneWidget);
    expect(find.text('Bokad'), findsOneWidget);
    await tester.tap(find.text('Visa kundbokningen'));
    expect(opened?['order_id'], 'o');
  });

  testWidgets(
    'The detail view shows phone and answer and opens the correct tel URI',
    (tester) async {
      Uri? called;
      await mountDetails(
        tester,
        loader: (_) async => details(),
        launch: (uri) async {
          called = uri;
          return true;
        },
      );
      await tester.pumpAndSettle();
      expect(find.text('Testkund'), findsOneWidget);
      expect(find.text('+46701740605'), findsOneWidget);
      expect(find.text('Vad vill du hinna med?'), findsOneWidget);
      expect(find.text('Jag vill planera nästa steg.'), findsOneWidget);
      expect(find.text('Spara svar'), findsNothing);
      await tester.tap(find.text('Ring kunden'));
      await tester.pumpAndSettle();
      expect(called?.scheme, 'tel');
      expect(called?.path, '+46701740605');
    },
  );

  for (final (state, expected) in [
    (
      CompanySessionPreparationState.notConfigured,
      'Ingen förberedelsefråga är kopplad till den här bokningen.',
    ),
    (CompanySessionPreparationState.unanswered, 'Inget svar har lämnats.'),
    (
      CompanySessionPreparationState.unavailable,
      'Fråga och svar är inte tillgängliga för den här bokningen.',
    ),
  ]) {
    testWidgets('The preparation field distinguishes $state from other empty states', (
      tester,
    ) async {
      await mountDetails(
        tester,
        loader: (_) async => details(state: state, contact: false),
      );
      await tester.pumpAndSettle();
      expect(find.text(expected), findsOneWidget);
      expect(find.text('Ring kunden'), findsNothing);
      expect(
        find.text('Telefonnumret är inte tillgängligt för den här bokningen.'),
        findsOneWidget,
      );
      if (state != CompanySessionPreparationState.unanswered) {
        expect(find.text('Inget svar har lämnats.'), findsNothing);
      }
    });
  }

  testWidgets(
    'Private details support loading, a local error and a successful reload',
    (tester) async {
      var attempts = 0;
      final pending = Completer<CompanySessionPerformerDetails>();
      await mountDetails(
        tester,
        loader: (_) {
          attempts++;
          return attempts == 1 ? pending.future : Future.value(details());
        },
      );
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      pending.completeError(StateError('Synthetic network error'));
      await tester.pumpAndSettle();
      expect(find.text('Försök igen'), findsOneWidget);
      expect(find.text('+46701740605'), findsNothing);
      await tester.tap(find.text('Försök igen'));
      await tester.pumpAndSettle();
      expect(attempts, 2);
      expect(find.text('+46701740605'), findsOneWidget);
    },
  );

  testWidgets('Changing account or booking immediately clears previous private answers', (
    tester,
  ) async {
    final old = Completer<CompanySessionPerformerDetails>();
    final first = Object(), second = Object();
    await mountDetails(
      tester,
      account: first,
      item: booking(name: 'Första kunden'),
      loader: (_) => old.future,
    );
    await mountDetails(
      tester,
      account: second,
      item: booking(id: 'other', name: 'Andra kunden'),
      loader: (_) async => details(
        id: 'other',
        name: 'Andra kunden',
        state: CompanySessionPreparationState.notConfigured,
        contact: false,
      ),
    );
    await tester.pumpAndSettle();
    old.complete(
      details(name: 'Första kunden', answer: 'Tidigare privat svar'),
    );
    await tester.pumpAndSettle();
    expect(find.text('Andra kunden'), findsOneWidget);
    expect(find.text('Första kunden'), findsNothing);
    expect(find.text('Tidigare privat svar'), findsNothing);
    expect(find.text('+46701740605'), findsNothing);
  });

  testWidgets('Details for a different order remain hidden', (tester) async {
    await mountDetails(tester, loader: (_) async => details(id: 'wrong-order'));
    await tester.pumpAndSettle();
    expect(find.text('Försök igen'), findsOneWidget);
    expect(find.text('+46701740605'), findsNothing);
    expect(find.text('Jag vill planera nästa steg.'), findsNothing);
  });

  testWidgets('Long customer names and answers fit on mobile with larger text', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(390, 844));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final longName = List.filled(5, 'Ett långt provnamn').join(' ');
    final longAnswer = List.filled(
      24,
      'Ett längre praktiskt svar inför samtalet.',
    ).join(' ');
    final identity = Object();
    await tester.pumpWidget(
      MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(1.3)),
          child: child!,
        ),
        home: Builder(
          builder: (context) => Scaffold(
            body: FilledButton(
              onPressed: () => showDialog<void>(
                context: context,
                builder: (_) => AlertDialog(
                  title: const Text('Kundbokning'),
                  scrollable: true,
                  content: SizedBox(
                    width: 560,
                    child: CompanySessionProviderBookingDetails(
                      booking: booking(name: longName),
                      accountIdentity: identity,
                      loadDetails: (_) async =>
                          details(name: longName, answer: longAnswer),
                    ),
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('Stäng'),
                    ),
                  ],
                ),
              ),
              child: const Text('Öppna'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Öppna'));
    await tester.pumpAndSettle();
    expect(find.text(longName), findsOneWidget);
    expect(find.text(longAnswer), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.ensureVisible(find.text('Ring kunden'));
    await tester.pumpAndSettle();
    expect(find.text('Ring kunden').hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  test(
    'The private GET uses the exact order route and rejects a different order ID',
    () async {
      final dio = Dio();
      String? path;
      var responseId = 'o';
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) {
            path = options.path;
            handler.resolve(
              Response(
                requestOptions: options,
                data: {
                  'order_id': responseId,
                  'buyer_display_name': 'Testkund',
                  'telephone': null,
                  'question': null,
                  'answer': null,
                  'preparation_state': 'not_configured',
                  'contact_available': false,
                },
              ),
            );
          },
        ),
      );
      final repo = TeacherSessionRepository(dio);
      expect((await repo.companyPerformerDetails('o')).orderId, 'o');
      expect(path, '/api/company-sessions/orders/o/performer-details');
      responseId = 'other';
      await expectLater(
        repo.companyPerformerDetails('o'),
        throwsFormatException,
      );
    },
  );

  for (final scenario in ['med svar', 'utan svar', 'utan fråga']) {
    testWidgets(
      'Optional pre-checkout questions bind to the version for $scenario',
      (tester) async {
        BookingDetails? result;
        final hasQuestion = scenario != 'utan fråga';
        final slot = <String, dynamic>{
          'title': 'Vägledning',
          'description': 'Individuellt samtal',
          'delivery_method': 'Telefon',
          'price_ore': 50000,
          'duration_minutes': 45,
          'starts_at': DateTime.now()
              .toUtc()
              .add(const Duration(days: 30))
              .toIso8601String(),
          if (hasQuestion) 'preparation_question': 'Vad vill du hinna med?',
        };
        await tester.pumpWidget(
          MaterialApp(
            home: Builder(
              builder: (context) => Scaffold(
                body: FilledButton(
                  onPressed: () async {
                    result = await showDialog<BookingDetails>(
                      context: context,
                      builder: (_) => CompanySessionCheckoutDialog(
                        slot: slot,
                        terms: 'Villkor för Exempelbolag AB',
                      ),
                    );
                  },
                  child: const Text('Öppna'),
                ),
              ),
            ),
          ),
        );
        await tester.tap(find.text('Öppna'));
        await tester.pumpAndSettle();
        await tester.enterText(
          find.byType(TextFormField).first,
          '070-174 06 05',
        );
        final answerField = find.byKey(
          const ValueKey('checkout-preparation-answer'),
        );
        expect(answerField, hasQuestion ? findsOneWidget : findsNothing);
        if (scenario == 'med svar') {
          await tester.ensureVisible(answerField);
          await tester.enterText(answerField, '  Mitt praktiska svar.  ');
        }
        await tester.tap(find.textContaining('Beställ och betala'));
        await tester.pumpAndSettle();
        expect(result?.telephone, '+46701740605');
        expect(
          result?.preparationAnswer,
          scenario == 'med svar' ? 'Mitt praktiska svar.' : isNull,
        );
      },
    );
  }
}
