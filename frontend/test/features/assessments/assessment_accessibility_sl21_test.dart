import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_models.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_providers.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import '../../helpers/app_shell_test_overrides.dart';
import 'family_flow_test_support.dart';

double _contrast(Color first, Color second) {
  final a = first.computeLuminance();
  final b = second.computeLuminance();
  return ((a > b ? a : b) + 0.05) / ((a < b ? a : b) + 0.05);
}

void main() {
  testWidgets(
    'Next is readable and visibly focused on the real light theme',
    (tester) async {
      final harness = FamilyHarness(FamilyFlowRepository());
      addTearDown(harness.dispose);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      await tester.binding.setSurfaceSize(const Size(390, 844));
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: harness.container,
          child: MaterialApp.router(
            theme: buildLightTheme(),
            routerConfig: harness.router,
          ),
        ),
      );
      await tester.pumpAndSettle();
      final next = find.byKey(const ValueKey<String>('assessment-next'));
      await tester.ensureVisible(next);
      await tester.pumpAndSettle();
      final label = find.descendant(of: next, matching: find.byType(Text));
      bool hasFocus() => Focus.of(tester.element(label)).hasFocus;
      for (var steps = 0; steps < 30; steps++) {
        if (hasFocus()) break;
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pumpAndSettle();
      }
      expect(hasFocus(), isTrue);
      final material = tester.widget<Material>(
        find.descendant(of: next, matching: find.byType(Material)),
      );
      final foreground = DefaultTextStyle.of(
        tester.element(label),
      ).style.color!;
      expect(_contrast(foreground, material.color!), greaterThanOrEqualTo(4.5));
      final edge = (material.shape! as OutlinedBorder).side;
      expect(edge.width, greaterThanOrEqualTo(2));
      expect(_contrast(edge.color, material.color!), greaterThanOrEqualTo(3));
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(find.textContaining('Fråga 2'), findsWidgets);
      expect(tester.takeException(), isNull);
    },
  );

  for (final width in [390.0, 1200.0]) {
    testWidgets('full operator heading keeps words intact at $width px', (
      tester,
    ) async {
      addTearDown(() => tester.binding.setSurfaceSize(null));
      await tester.binding.setSurfaceSize(Size(width, 844));
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...adminShellTestOverrides(),
            operatorAssessmentInventoryProvider.overrideWith(
              (ref, query) => Completer<OperatorInventory>().future,
            ),
          ],
          child: MaterialApp(
            theme: buildLightTheme(),
            home: const AdminShell(
              activeDestination: AdminShellDestination.assessments,
              title: 'Diplomprov och kvalitetsförsäkran',
              subtitle: 'Diplomprov att granska',
              child: Text('Synthetic review content'),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      const title = 'Diplomprov och kvalitetsförsäkran';
      final heading = find.text(title);
      final paragraph = tester.renderObject<RenderParagraph>(heading);
      for (final word in title.split(' ')) {
        final start = title.indexOf(word);
        final boxes = paragraph.getBoxesForSelection(
          TextSelection(baseOffset: start, extentOffset: start + word.length),
        );
        expect(
          boxes,
          hasLength(1),
          reason: '$word must not split within a word',
        );
        expect(boxes.single.right, lessThanOrEqualTo(paragraph.size.width));
      }
      expect(tester.getRect(heading).right, lessThanOrEqualTo(width));
      expect(tester.takeException(), isNull);
    });
  }
}
