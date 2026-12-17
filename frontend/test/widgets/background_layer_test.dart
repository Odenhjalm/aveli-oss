import 'dart:async';

import 'package:aveli/core/bootstrap/boot_palette.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final brightness in Brightness.values) {
    testWidgets(
      'background keeps ${brightness.name} palette before/error data',
      (tester) async {
        final input = Completer<UiBackgroundRenderInput>();
        await tester.pumpWidget(
          ProviderScope(
            overrides: [
              uiBackgroundRenderInputProvider.overrideWith(
                (ref, _) => input.future,
              ),
            ],
            child: MaterialApp(
              theme: ThemeData(brightness: brightness),
              home: const BackgroundLayer(),
            ),
          ),
        );
        final layer = find.descendant(
          of: find.byType(BackgroundLayer),
          matching: find.byType(ColoredBox),
        );
        expect(
          tester.widget<ColoredBox>(layer).color,
          BootPalette.background(brightness),
        );
        input.completeError(StateError('offline'));
        await tester.pump();
        await tester.pump();
        expect(
          tester.widget<ColoredBox>(layer).color,
          BootPalette.background(brightness),
        );
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('image failure leaves the shared palette and no error widget', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          uiBackgroundRenderInputProvider.overrideWith(
            (ref, _) async => const UiBackgroundRenderInput(
              resolvedUrl: 'https://assets.invalid/background.png',
            ),
          ),
        ],
        child: MaterialApp(
          theme: ThemeData(brightness: Brightness.light),
          home: const BackgroundLayer(),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final image = tester.widget<Image>(find.byType(Image));
    expect(image.errorBuilder, isNotNull);
    expect(find.byType(ErrorWidget), findsNothing);
    expect(
      tester
          .widgetList<ColoredBox>(find.byType(ColoredBox))
          .any((box) => box.color == BootPalette.light),
      isTrue,
    );
    expect(tester.takeException(), isNull);
  });
}
