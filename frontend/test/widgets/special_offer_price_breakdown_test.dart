import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/offers/data/special_offer_price_quote.dart';
import 'package:aveli/features/offers/presentation/special_offer_price_breakdown.dart';

import '../helpers/special_offer_price_quote_test_utils.dart';

void main() {
  testWidgets(
    'course credits expand to show server paid amounts, capped deductions and evidence',
    (tester) async {
      const allocationNote =
          'Beräknat från ditt tidigare paketköp, '
          'jämnt fördelat mellan paketets kurser.';
      final quote = SpecialOfferPriceQuote.fromResponse({
        ...specialOfferPriceQuotePayload(
          ownedCourses: [
            specialOfferOwnedCourseCreditPayload(
              courseId: 'capped-course',
              courseTitle: 'Medial utveckling',
              paidAmountCents: 349000,
              deductionAmountCents: 249000,
              formattedPaidAmount: '3 490 kr',
              formattedDeduction: '2 490 kr',
              allocationNote: allocationNote,
            ),
            specialOfferOwnedCourseCreditPayload(
              courseId: 'paid-course',
              courseTitle: 'Andlig vägledning',
              paidAmountCents: 99000,
              deductionAmountCents: 0,
              formattedPaidAmount: '990 kr',
              formattedDeduction: '0 kr',
            ),
            specialOfferOwnedCourseCreditPayload(
              courseId: 'unverified-course',
              courseTitle: 'Meditation',
              paidAmountCents: 0,
              deductionAmountCents: 0,
              formattedPaidAmount: '0 kr',
              formattedDeduction: '0 kr',
            ),
          ],
        ),
        'package_amount_cents': 249000,
        'formatted_package_price': '2 490 kr',
        'deduction_amount_cents': 249000,
        'formatted_deduction': '2 490 kr',
        'payable_amount_cents': 0,
        'formatted_payable_price': '0 kr',
        'owned_course_count': 3,
      });
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SpecialOfferPriceBreakdown(quote: quote),
            ),
          ),
        ),
      );
      expect(find.text('Visa kursavdrag'), findsOneWidget);
      expect(find.text('Medial utveckling'), findsNothing);
      expect(find.text(allocationNote), findsNothing);

      await tester.tap(find.text('Visa kursavdrag'));
      await tester.pumpAndSettle();

      Finder details(String courseId, String text) => find.descendant(
        of: find.byKey(ValueKey('special-offer-course-credit-$courseId')),
        matching: find.text(text),
      );
      expect(details('capped-course', 'Medial utveckling'), findsOneWidget);
      expect(details('capped-course', 'Tidigare betalt'), findsOneWidget);
      expect(details('capped-course', '3 490 kr'), findsOneWidget);
      expect(details('capped-course', 'Avdrag i paketet'), findsOneWidget);
      expect(details('capped-course', '2 490 kr'), findsOneWidget);
      expect(details('capped-course', allocationNote), findsOneWidget);
      expect(details('paid-course', 'Andlig vägledning'), findsOneWidget);
      expect(details('paid-course', '990 kr'), findsOneWidget);
      expect(details('paid-course', '0 kr'), findsOneWidget);
      const noVerifiedPayment =
          'Inget tidigare betalt belopp kunde verifieras för den här kursen.';
      expect(details('paid-course', noVerifiedPayment), findsNothing);
      expect(details('unverified-course', 'Meditation'), findsOneWidget);
      expect(details('unverified-course', noVerifiedPayment), findsOneWidget);
      expect(tester.takeException(), isNull);

      await tester.tap(find.text('Visa kursavdrag'));
      await tester.pumpAndSettle();
      expect(find.text('Medial utveckling'), findsNothing);
    },
  );

  testWidgets(
    'a waived low base price still shows the original package price',
    (tester) async {
      final quote = SpecialOfferPriceQuote.fromResponse({
        ...specialOfferPriceQuotePayload(),
        'package_amount_cents': 299,
        'formatted_package_price': '2,99 kr',
        'owned_course_count': 0,
        'deduction_amount_cents': 0,
        'formatted_deduction': '0 kr',
        'small_balance_credit_amount_cents': 299,
        'formatted_small_balance_credit': '2,99 kr',
        'payable_amount_cents': 0,
        'formatted_payable_price': '0 kr',
      });
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(body: SpecialOfferPriceBreakdown(quote: quote)),
        ),
      );
      expect(find.text('Paketpris'), findsOneWidget);
      expect(find.text('2,99 kr'), findsOneWidget);
      expect(find.text('−2,99 kr'), findsOneWidget);
      expect(find.text('0 kr'), findsOneWidget);
      expect(find.text('Avdrag för tidigare kursköp'), findsNothing);
    },
  );

  testWidgets('owned courses without verifiable payment explain zero credit', (
    tester,
  ) async {
    final quote = SpecialOfferPriceQuote.fromResponse({
      ...specialOfferPriceQuotePayload(
        ownedCourses: [
          specialOfferOwnedCourseCreditPayload(
            paidAmountCents: 0,
            deductionAmountCents: 0,
            formattedPaidAmount: '0 kr',
            formattedDeduction: '0 kr',
          ),
        ],
      ),
      'deduction_amount_cents': 0,
      'formatted_deduction': '0 kr',
      'payable_amount_cents': 399000,
      'formatted_payable_price': '3 990 kr',
    });
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: SpecialOfferPriceBreakdown(quote: quote)),
      ),
    );
    expect(find.textContaining('Du äger redan 1 av kurserna.'), findsOneWidget);
    expect(find.textContaining('Vi kan inte verifiera'), findsOneWidget);
    expect(find.text('3 990 kr'), findsOneWidget);
    expect(find.text('Avdrag för tidigare kursköp'), findsNothing);
    await tester.tap(find.text('Visa kursavdrag'));
    await tester.pumpAndSettle();
    expect(find.text('Medial utveckling'), findsOneWidget);
    expect(
      find.text(
        'Inget tidigare betalt belopp kunde verifieras för den här kursen.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('waived small balance is distinct from earlier course payments', (
    tester,
  ) async {
    final quote = SpecialOfferPriceQuote.fromResponse({
      ...specialOfferPriceQuotePayload(),
      'deduction_amount_cents': 398900,
      'formatted_deduction': '3 989 kr',
      'small_balance_credit_amount_cents': 100,
      'formatted_small_balance_credit': '1 kr',
      'payable_amount_cents': 0,
      'formatted_payable_price': '0 kr',
    });
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: SpecialOfferPriceBreakdown(quote: quote)),
      ),
    );
    expect(find.text('Avdrag för tidigare kursköp'), findsOneWidget);
    expect(find.text('−3 989 kr'), findsOneWidget);
    expect(find.text('Litet restbelopp efterskänks'), findsOneWidget);
    expect(find.text('−1 kr'), findsOneWidget);
    expect(find.text('0 kr'), findsOneWidget);
  });
}
