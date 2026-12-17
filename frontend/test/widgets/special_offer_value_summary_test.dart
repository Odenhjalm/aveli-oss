import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/presentation/special_offer_value_summary.dart';

const summary = SpecialOfferValueSummaryData(
  packagePriceText: 'Paketpris: 3 990 kr.',
  calculationText:
      'Separat kursköp: 4 978 kr. Medlemskap månadsvis: '
      '12 × 130 kr = 1 560 kr. Totalt separat: 6 538 kr.',
  savingText: 'Du sparar 2 548 kr med paketet.',
);

void main() {
  for (final width in [320.0, 1120.0]) {
    for (final scale in [1.0, 2.0]) {
      testWidgets('price summary fits width $width at text scale $scale', (
        tester,
      ) async {
        tester.view.physicalSize = Size(width, 1000);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: MediaQuery(
                data: MediaQueryData(textScaler: TextScaler.linear(scale)),
                child: const SingleChildScrollView(
                  child: Padding(
                    padding: EdgeInsets.all(20),
                    child: SpecialOfferValueSummary(summary: summary),
                  ),
                ),
              ),
            ),
          ),
        );
        final price = tester.widget<Text>(find.text(summary.packagePriceText));
        final calculation = tester.widget<Text>(
          find.text(summary.calculationText),
        );
        final saving = tester.widget<Text>(find.text(summary.savingText!));
        expect(price.style?.fontWeight, FontWeight.w900);
        expect(saving.style?.fontWeight, FontWeight.w800);
        expect(calculation.style?.fontStyle, FontStyle.italic);
        expect(calculation.style!.fontSize!, lessThan(price.style!.fontSize!));
        expect(
          tester.getBottomLeft(find.text(summary.packagePriceText)).dy,
          lessThan(tester.getTopLeft(find.text(summary.calculationText)).dy),
        );
        expect(tester.takeException(), isNull);
      });
    }
  }
  testWidgets('no saving claim when server supplies none', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: SpecialOfferValueSummary(
            summary: SpecialOfferValueSummaryData(
              packagePriceText: 'Paketpris: 9 990 kr.',
              calculationText: 'Totalt separat: 6 538 kr.',
            ),
          ),
        ),
      ),
    );
    expect(
      find.byKey(const ValueKey('special-offer-value-saving')),
      findsNothing,
    );
    expect(tester.takeException(), isNull);
  });
}
