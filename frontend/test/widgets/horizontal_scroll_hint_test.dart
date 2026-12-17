import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';

const _railKey = ValueKey<String>('hint-test-rail');

Future<void> _pumpRail(
  WidgetTester tester, {
  required int itemCount,
  double hostWidth = 300,
  double itemWidth = 120,
  bool disableAnimations = false,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(disableAnimations: disableAnimations),
        child: Scaffold(
          body: Center(
            child: SizedBox(
              width: hostWidth,
              child: HorizontalScrollHint(
                child: SizedBox(
                  height: 140,
                  child: ListView.builder(
                    key: _railKey,
                    scrollDirection: Axis.horizontal,
                    itemCount: itemCount,
                    itemBuilder: (context, index) => SizedBox(
                      width: itemWidth,
                      child: Center(child: Text('Item $index')),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

double _arrowOpacity(WidgetTester tester, Key arrowKey) {
  final opacity = tester.widget<Opacity>(
    find.descendant(of: find.byKey(arrowKey), matching: find.byType(Opacity)),
  );
  return opacity.opacity;
}

void main() {
  testWidgets('an overflowing rail starts with only the forward arrow', (
    tester,
  ) async {
    await _pumpRail(tester, itemCount: 5);

    expect(find.byKey(HorizontalScrollHint.forwardKey), findsOneWidget);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsNothing);

    final glyph = find.descendant(
      of: find.byKey(HorizontalScrollHint.forwardKey),
      matching: find.byKey(HorizontalScrollHint.forwardGlyphKey),
    );
    expect(glyph, findsOneWidget);
    expect(tester.getSize(glyph), const Size(90, 90));
    expect(
      _arrowOpacity(tester, HorizontalScrollHint.forwardKey),
      HorizontalScrollHint.restingOpacity,
    );
  });

  testWidgets('the arrows follow the direction the rail can still move', (
    tester,
  ) async {
    await _pumpRail(tester, itemCount: 5);

    await tester.drag(find.byKey(_railKey), const Offset(-100, 0));
    await tester.pump();
    expect(find.byKey(HorizontalScrollHint.forwardKey), findsOneWidget);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsOneWidget);

    await tester.drag(find.byKey(_railKey), const Offset(-1000, 0));
    await tester.pump();
    expect(find.byKey(HorizontalScrollHint.forwardKey), findsNothing);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsOneWidget);

    expect(
      find.descendant(
        of: find.byKey(HorizontalScrollHint.backwardKey),
        matching: find.byKey(HorizontalScrollHint.backwardGlyphKey),
      ),
      findsOneWidget,
    );
    expect(find.byKey(HorizontalScrollHint.forwardGlyphKey), findsNothing);

    await tester.drag(find.byKey(_railKey), const Offset(1000, 0));
    await tester.pump();
    expect(find.byKey(HorizontalScrollHint.forwardKey), findsOneWidget);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsNothing);
  });

  testWidgets('the arrow is a white 4 px stroke inside a coloured halo', (
    tester,
  ) async {
    await _pumpRail(tester, itemCount: 5);

    expect(
      find.byKey(HorizontalScrollHint.forwardGlyphKey),
      paints
        ..path(
          color: kBrandLilac.withValues(alpha: 0.7),
          style: PaintingStyle.stroke,
          hasMaskFilter: true,
        )
        ..path(
          color: kBrandTurquoise.withValues(alpha: 0.85),
          style: PaintingStyle.stroke,
          hasMaskFilter: true,
        )
        ..path(
          color: Colors.white,
          strokeWidth: 4,
          style: PaintingStyle.stroke,
          hasMaskFilter: false,
        ),
    );
  });

  testWidgets('a rail that fits shows no arrow at all', (tester) async {
    await _pumpRail(tester, itemCount: 2);

    expect(find.byKey(HorizontalScrollHint.forwardKey), findsNothing);
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsNothing);
  });

  testWidgets('the arrow does not take part in hit testing', (tester) async {
    await _pumpRail(tester, itemCount: 5);

    final arrow = find.byKey(HorizontalScrollHint.forwardKey);
    expect(
      find.descendant(of: arrow, matching: find.byType(IgnorePointer)),
      findsOneWidget,
    );
    await tester.dragFrom(tester.getCenter(arrow), const Offset(-100, 0));
    await tester.pump();
    expect(find.byKey(HorizontalScrollHint.backwardKey), findsOneWidget);
  });

  testWidgets('the arrow pulses around half transparency after its delay', (
    tester,
  ) async {
    await _pumpRail(tester, itemCount: 5);

    await tester.pump(const Duration(milliseconds: 1400));
    await tester.pump(const Duration(milliseconds: 300));

    final pulsing = _arrowOpacity(tester, HorizontalScrollHint.forwardKey);
    expect(pulsing, isNot(closeTo(HorizontalScrollHint.restingOpacity, 0.01)));
    expect(pulsing, inInclusiveRange(0.3, 0.7));

    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('the arrow stays static when animations are disabled', (
    tester,
  ) async {
    await _pumpRail(tester, itemCount: 5, disableAnimations: true);

    await tester.pump(const Duration(milliseconds: 1400));
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      _arrowOpacity(tester, HorizontalScrollHint.forwardKey),
      HorizontalScrollHint.restingOpacity,
    );
  });
}
