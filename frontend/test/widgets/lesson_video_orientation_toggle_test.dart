import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/lesson_video_orientation_toggle.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';

void main() {
  Future<void> pumpToggle(
    WidgetTester tester, {
    required double width,
    bool stretchParent = false,
  }) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Center(
            child: SizedBox(
              width: width,
              child: Column(
                crossAxisAlignment: stretchParent
                    ? CrossAxisAlignment.stretch
                    : CrossAxisAlignment.start,
                children: [
                  LessonVideoOrientationToggle(
                    mediaType: 'video',
                    value: LessonVideoDisplayOrientation.landscape,
                    onChanged: (_) {},
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    await tester.pumpAndSettle();
  }

  double toggleButtonWidth(WidgetTester tester) {
    return tester
        .getSize(
          find.byKey(const ValueKey<String>('lesson-video-orientation-toggle')),
        )
        .width;
  }

  double toggleViewportWidth(WidgetTester tester) {
    return tester
        .getSize(
          find.byKey(
            const ValueKey<String>('lesson-video-orientation-toggle-viewport'),
          ),
        )
        .width;
  }

  double labelHeight(WidgetTester tester, String label) {
    return tester.getSize(find.text(label)).height;
  }

  testWidgets(
    'video orientation control exposes landscape and portrait labels',
    (tester) async {
      LessonVideoDisplayOrientation? selected;

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LessonVideoOrientationToggle(
              mediaType: 'video',
              value: LessonVideoDisplayOrientation.landscape,
              onChanged: (value) => selected = value,
            ),
          ),
        ),
      );

      expect(find.text('Liggande'), findsOneWidget);
      expect(find.text('Stående'), findsOneWidget);

      await tester.tap(find.text('Stående'));
      await tester.pump();

      expect(selected, LessonVideoDisplayOrientation.portrait);
    },
  );

  testWidgets('non-video media does not show or send orientation', (
    tester,
  ) async {
    var called = false;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: LessonVideoOrientationToggle(
            mediaType: 'image',
            value: LessonVideoDisplayOrientation.landscape,
            onChanged: (_) => called = true,
          ),
        ),
      ),
    );

    expect(find.text('Liggande'), findsNothing);
    expect(find.text('Stående'), findsNothing);
    expect(called, isFalse);
  });

  testWidgets(
    'video orientation control stays content-sized in wide containers',
    (tester) async {
      await pumpToggle(tester, width: 420);
      final mediumWidth = toggleButtonWidth(tester);

      await pumpToggle(tester, width: 900);
      final wideWidth = toggleButtonWidth(tester);

      await pumpToggle(tester, width: 900, stretchParent: true);
      final stretchedWideWidth = toggleButtonWidth(tester);

      expect(wideWidth, closeTo(mediumWidth, 0.1));
      expect(stretchedWideWidth, closeTo(mediumWidth, 0.1));
      expect(wideWidth, lessThan(900));
    },
  );

  testWidgets('video orientation control remains capped on narrow layouts', (
    tester,
  ) async {
    await pumpToggle(tester, width: 260);

    expect(toggleViewportWidth(tester), lessThanOrEqualTo(260));
    expect(toggleButtonWidth(tester), greaterThan(toggleViewportWidth(tester)));
    expect(tester.takeException(), isNull);
  });

  testWidgets('video orientation labels never wrap vertically', (tester) async {
    await pumpToggle(tester, width: 900);
    final landscapeHeight = labelHeight(tester, 'Liggande');
    final portraitHeight = labelHeight(tester, 'Stående');

    await pumpToggle(tester, width: 96);

    expect(labelHeight(tester, 'Liggande'), closeTo(landscapeHeight, 0.1));
    expect(labelHeight(tester, 'Stående'), closeTo(portraitHeight, 0.1));
    expect(toggleViewportWidth(tester), lessThanOrEqualTo(96));
    expect(tester.takeException(), isNull);
  });
}
