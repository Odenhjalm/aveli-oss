import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/brand_progress_bar.dart';

void main() {
  tearDown(() => EffectsPolicyController.set(EffectsPolicy.full));

  Future<void> pumpBar(WidgetTester tester) {
    return tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(body: Center(child: BrandProgressBar())),
      ),
    );
  }

  testWidgets('paints the brand gradient over the bar under FULL', (
    tester,
  ) async {
    EffectsPolicyController.set(EffectsPolicy.full);
    await pumpBar(tester);

    expect(find.byType(ShaderMask), findsOneWidget);
    final mask = tester.widget<ShaderMask>(find.byType(ShaderMask));
    expect(mask.blendMode, BlendMode.srcIn);

    final indicator = tester.widget<LinearProgressIndicator>(
      find.byType(LinearProgressIndicator),
    );
    expect(indicator.backgroundColor, Colors.transparent);
    expect(indicator.value, isNull, reason: 'indeterminate by default');

    await tester.pump(const Duration(milliseconds: 300));
  });

  testWidgets('falls back to a flat brand colour under SAFE', (tester) async {
    EffectsPolicyController.set(EffectsPolicy.safe);
    await pumpBar(tester);

    expect(find.byType(ShaderMask), findsNothing);
    final indicator = tester.widget<LinearProgressIndicator>(
      find.byType(LinearProgressIndicator),
    );
    expect(indicator.valueColor?.value, kBrandLilac);

    await tester.pump(const Duration(milliseconds: 300));
  });

  testWidgets('keeps the hairline height it replaces', (tester) async {
    await pumpBar(tester);
    expect(tester.getSize(find.byType(BrandProgressBar)).height, 2);
    await tester.pump(const Duration(milliseconds: 300));
  });
}
