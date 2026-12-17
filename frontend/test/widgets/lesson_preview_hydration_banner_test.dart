import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/lesson_media_preview_hydration.dart';

void main() {
  testWidgets('lesson preview hydration banner can be dismissed and re-shown', (
    tester,
  ) async {
    int runId = 1;
    var visible = true;

    Future<void> pumpHarness() async {
      await tester.pumpWidget(
        MaterialApp(
          home: StatefulBuilder(
            builder: (context, setState) {
              return Scaffold(
                body: Column(
                  children: [
                    if (visible)
                      LessonPreviewHydrationBanner(
                        pendingCount: runId,
                        totalCount: 2,
                        onDismiss: () {
                          setState(() {
                            visible = false;
                          });
                        },
                      ),
                    FilledButton(
                      key: const ValueKey<String>('editor_media_controls'),
                      onPressed: () {},
                      child: const Text('Infoga bild'),
                    ),
                    FilledButton(
                      key: const ValueKey<String>('start_new_hydration'),
                      onPressed: () {
                        setState(() {
                          runId += 1;
                          visible = true;
                        });
                      },
                      child: const Text('Ny hydration'),
                    ),
                  ],
                ),
              );
            },
          ),
        ),
      );
    }

    await pumpHarness();

    expect(
      find.byKey(const ValueKey<String>('lesson_preview_hydration_banner')),
      findsOneWidget,
    );
    expect(find.text('Förhandsvisningar laddas (1/2)'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('editor_media_controls')),
      findsOneWidget,
    );

    await tester.tap(
      find.byKey(
        const ValueKey<String>('lesson_preview_hydration_banner_close'),
      ),
    );
    await tester.pump();

    expect(
      find.byKey(const ValueKey<String>('lesson_preview_hydration_banner')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('editor_media_controls')),
      findsOneWidget,
    );

    await tester.tap(find.byKey(const ValueKey<String>('start_new_hydration')));
    await tester.pump();

    expect(
      find.byKey(const ValueKey<String>('lesson_preview_hydration_banner')),
      findsOneWidget,
    );
    expect(find.text('Förhandsvisningar laddas (2/2)'), findsOneWidget);
  });
}
