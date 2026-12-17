import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/widgets/home_event_constellation_section.dart';

void main() {
  HomeEntryCelestialTimeline timeline() {
    final start = DateTime.utc(2026, 1, 1);
    return HomeEntryCelestialTimeline(
      windowStartAt: start,
      windowEndAt: start.add(const Duration(days: 30)),
      events: [
        HomeEntryCelestialEvent(
          eventId: 'next_lesson_release:course-1:lesson-2',
          kind: 'next_lesson_release',
          title: 'Nästa lektion',
          subtitle: 'Lesson 2 · Moon Course',
          occursAt: start.add(const Duration(days: 2)),
          state: 'current',
          isNext: true,
          courseId: 'course-1',
          lessonId: 'lesson-2',
        ),
        HomeEntryCelestialEvent(
          eventId: 'next_lesson_release:course-1:lesson-3',
          kind: 'next_lesson_release',
          title: 'Nästa lektion',
          subtitle: 'Lesson 3 · Moon Course',
          occursAt: start.add(const Duration(days: 8)),
          state: 'upcoming',
          isNext: false,
          courseId: 'course-1',
          lessonId: 'lesson-3',
        ),
      ],
    );
  }

  Future<void> pumpSection(
    WidgetTester tester, {
    required bool disableAnimations,
  }) async {
    await tester.pumpWidget(
      MaterialApp(
        home: MediaQuery(
          data: MediaQueryData(
            size: const Size(1200, 900),
            disableAnimations: disableAnimations,
          ),
          child: Scaffold(
            body: Center(
              child: SizedBox(
                width: 860,
                child: HomeEventConstellationSection(timeline: timeline()),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 32));
  }

  final previousPolicy = EffectsPolicyController.current;
  tearDown(() => EffectsPolicyController.set(previousPolicy));

  testWidgets('breathing ticker runs under the FULL effects policy', (
    tester,
  ) async {
    EffectsPolicyController.set(EffectsPolicy.full);
    await pumpSection(tester, disableAnimations: false);

    expect(
      tester.binding.transientCallbackCount,
      greaterThan(0),
      reason: 'breathing must keep animating on the FULL path',
    );
  });

  testWidgets('breathing ticker is held still under the SAFE effects policy', (
    tester,
  ) async {
    EffectsPolicyController.set(EffectsPolicy.safe);
    await pumpSection(tester, disableAnimations: false);

    expect(
      tester.binding.transientCallbackCount,
      0,
      reason:
          'SAFE zeroes every breathing-derived value, so ticking would rebuild '
          'and re-raster the subtree for pixel-identical output',
    );
  });

  testWidgets('breathing ticker is held still when animations are disabled', (
    tester,
  ) async {
    EffectsPolicyController.set(EffectsPolicy.full);
    await pumpSection(tester, disableAnimations: true);

    expect(
      tester.binding.transientCallbackCount,
      0,
      reason: 'reduce-motion also zeroes every breathing-derived value',
    );
  });

  testWidgets('the section still renders its orbs while held still', (
    tester,
  ) async {
    EffectsPolicyController.set(EffectsPolicy.safe);
    await pumpSection(tester, disableAnimations: false);

    expect(
      find.byKey(const ValueKey('home-event-constellation-section')),
      findsOneWidget,
    );
    expect(find.byType(CustomPaint), findsWidgets);
  });
}
