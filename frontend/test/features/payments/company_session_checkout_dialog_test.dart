import 'package:aveli/features/payments/presentation/company_session_checkout_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';

void main() {
  test('Swedish and international phone numbers qualify as booking contacts', () {
    for (final (raw, expected) in [
      ('070-174 06 05', '+46701740605'),
      ('08-465 00 400', '+46846500400'),
      ('+46 (0)70 174 06 05', '+46701740605'),
      ('+460701740605', '+46701740605'),
      ('0046 70 174 06 05', '+46701740605'),
      ('+44 7700 900013', '+447700900013'),
      ('0044 7700 900013', '+447700900013'),
      ('', null),
      ('070', null),
      ('07O-1740605', null),
      ('+46+46701740605', null),
      ('0000000000', null),
      ('004600701740605', null),
    ]) {
      expect(bookingTelephone(raw), expected, reason: raw);
    }
  });

  for (final days in [2, 20]) {
    testWidgets('Buyers review terms and book a slot $days days ahead', (
      t,
    ) async {
      await initializeDateFormatting('sv');
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = const Size(375, 700);
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      BookingDetails? result;
      await t.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (ctx) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  result = await showDialog<BookingDetails>(
                    context: ctx,
                    builder: (_) => CompanySessionCheckoutDialog(
                      slot: {
                        'title': 'Provsession',
                        'category_name': 'Samtal',
                        'description': 'Ett samtal med Demo.',
                        'duration_minutes': 45,
                        'price_ore': 65000,
                        'starts_at': DateTime.now()
                            .toUtc()
                            .add(Duration(days: days))
                            .toIso8601String(),
                      },
                      smsAvailable: days == 20,
                      terms:
                          '# Köpvillkor\n\nAS-KV-1\n\n## Din telefonsession\n\nHela villkorstexten.\n\n- Första punkten',
                    ),
                  );
                },
                child: const Text('Välj tid'),
              ),
            ),
          ),
        ),
      );
      await t.tap(find.text('Välj tid'));
      await t.pumpAndSettle();
      final pay = find.widgetWithText(
        FilledButton,
        'Beställ och betala 650 kr',
      );
      await t.tap(pay);
      await t.pumpAndSettle();
      expect(
        find.text('Ange ett telefonnummer där Demo kan nå dig.'),
        findsOneWidget,
      );
      final field = find.byType(TextFormField);
      await t.ensureVisible(field);
      for (final phone in ['08-465 00 400', '+44 7700 900013']) {
        await t.enterText(field, phone);
        await t.pump();
        expect(find.byType(Switch), findsNothing);
      }
      await t.enterText(field, '070-174 06 05');
      await t.pump();
      final sms = find.byType(Switch);
      if (days == 20) {
        expect(t.widget<Switch>(sms).value, isTrue);
        await t.ensureVisible(sms);
        await t.tap(sms);
        await t.pumpAndSettle();
        expect(t.widget<Switch>(sms).value, isFalse);
      } else {
        expect(sms, findsNothing);
      }
      final terms = find.text('Läs köpvillkoren');
      await t.ensureVisible(terms);
      await t.tap(terms);
      await t.pumpAndSettle();
      expect(find.text('Din telefonsession'), findsOneWidget);
      expect(find.text('• Första punkten'), findsOneWidget);
      expect(find.textContaining('##'), findsNothing);
      await t.ensureVisible(terms);
      await t.tap(terms);
      await t.pumpAndSettle();
      if (days < 14) {
        expect(t.widget<Checkbox>(find.byType(Checkbox)).value, isFalse);
        await t.tap(pay);
        await t.pumpAndSettle();
        expect(result, isNull);
        expect(find.textContaining('Bekräfta tidig start'), findsOneWidget);
        await t.ensureVisible(find.byType(Checkbox));
        await t.tap(find.byType(Checkbox));
      } else {
        expect(find.byType(Checkbox), findsNothing);
      }
      await t.pumpAndSettle();
      await t.tap(pay);
      await t.pumpAndSettle();
      expect(result, (
        telephone: '+46701740605',
        earlyStart: days < 14,
        bookingSms: days == 20 ? false : null,
        preparationAnswer: null,
      ));
      expect(t.takeException(), isNull);
    });
  }
}
