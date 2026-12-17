import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/utils/snack.dart';

void main() {
  testWidgets('showSnack renders explicit close action', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) {
            return Scaffold(
              body: Center(
                child: FilledButton(
                  onPressed: () => showSnack(context, 'Meddelandet visas'),
                  child: const Text('Visa'),
                ),
              ),
            );
          },
        ),
      ),
    );

    await tester.tap(find.text('Visa'));
    await tester.pumpAndSettle();

    expect(find.text('Meddelandet visas'), findsOneWidget);
    expect(find.text('Stäng'), findsOneWidget);

    await tester.tap(find.widgetWithText(SnackBarAction, 'Stäng'));
    await tester.pumpAndSettle();

    expect(find.text('Meddelandet visas'), findsNothing);
  });
}
