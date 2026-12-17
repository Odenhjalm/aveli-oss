import 'package:aveli/core/bootstrap/auth_boot_page.dart';
import 'package:aveli/core/bootstrap/cold_start_presentation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets(
    'waits for the painted destination behind both auth placeholders',
    (tester) async {
      var signals = 0;
      final intro = ColdStartPresentation(
        onDestinationPainted: () => signals++,
      );
      final route = ValueNotifier(false);
      var inlineHold = true;
      Widget app() => ColdStartPresentationScope(
        presentation: intro,
        child: MaterialApp(
          home: ColdStartDestinationProbe(
            changes: route,
            hasDestination: () => route.value,
            child: !route.value || inlineHold
                ? const AuthBootPage()
                : const Text('Startsidan'),
          ),
        ),
      );
      await tester.pumpWidget(app());
      expect(intro.value, isFalse);
      route.value = true;
      await tester.pumpWidget(app());
      expect(intro.value, isFalse);
      inlineHold = false;
      await tester.pumpWidget(app());
      await tester.pump();
      expect(find.text('Startsidan'), findsOneWidget);
      expect(signals, 1);
      route.value = false;
      await tester.pumpWidget(app());
      expect(
        signals,
        1,
        reason: 'later navigation cannot replay the cold intro',
      );
      await tester.pumpWidget(const SizedBox());
      intro.dispose();
      route.dispose();
    },
  );

  testWidgets('a mounted but unpainted destination cannot reveal the app', (
    tester,
  ) async {
    final intro = ColdStartPresentation();
    Widget app({required bool hidden}) => ColdStartPresentationScope(
      presentation: intro,
      child: Offstage(
        offstage: hidden,
        child: const ColdStartDestinationProbe(
          child: ColoredBox(color: Color(0xff898989)),
        ),
      ),
    );
    await tester.pumpWidget(app(hidden: true));
    await tester.pump();
    expect(intro.value, isFalse);
    await tester.pumpWidget(app(hidden: false));
    expect(intro.value, isTrue);
    await tester.pumpWidget(const SizedBox());
    intro.dispose();
  });
}
