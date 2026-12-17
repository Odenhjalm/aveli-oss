import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/widgets/base_page.dart';

void main() {
  testWidgets('BasePage does not inject legal links', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: BasePage(logoSize: 0, child: Text('Page-owned content')),
        ),
      ),
    );

    expect(find.text('Page-owned content'), findsOneWidget);
    expect(find.byType(LegalLinks), findsNothing);
    expect(find.text('Terms of Service'), findsNothing);
    expect(find.text('Privacy Policy'), findsNothing);
    expect(find.text('Data Deletion'), findsNothing);
  });
}
