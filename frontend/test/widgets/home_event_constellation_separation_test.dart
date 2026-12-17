import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/widgets/home_event_constellation_section.dart';

const _maxCoreRenderScale = 1.30 * 1.03;

const _epsilon = 1e-9;

void main() {
  group('celestial timeline separation', () {
    for (final width in <double>[280, 320, 375, 430, 600, 834, 1280]) {
      for (final eventCount in <int>[1, 2, 3, 5, 8, 12]) {
        test(
          'no two orbs overlap — $eventCount events at ${width.toInt()}pt',
          () {
            _expectNoOverlap(
              CelestialTimelineProjection.layout(
                timeline: _timeline(eventCount: eventCount),
                width: width,
              ),
              width: width,
            );
          },
        );
      }
    }

    test('no two orbs overlap when every event lands on the same day', () {
      for (final width in <double>[280, 375, 430, 900]) {
        _expectNoOverlap(
          CelestialTimelineProjection.layout(
            timeline: _timeline(eventCount: 12, sameDay: true),
            width: width,
          ),
          width: width,
        );
      }
    });

    test('no two orbs overlap when every event is primary and largest', () {
      for (final width in <double>[280, 375, 430, 900]) {
        _expectNoOverlap(
          CelestialTimelineProjection.layout(
            timeline: _timeline(
              eventCount: 12,
              sameDay: true,
              state: 'current',
              isNext: true,
            ),
            width: width,
          ),
          width: width,
        );
      }
    });

    test('holds far past the server event cap and at absurd widths', () {
      for (final width in <double>[120, 200, 280, 1600]) {
        for (final eventCount in <int>[24, 40, 80]) {
          _expectNoOverlap(
            CelestialTimelineProjection.layout(
              timeline: _timeline(eventCount: eventCount, sameDay: true),
              width: width,
            ),
            width: width,
          );
        }
      }
    });

    test('clustered events still use the width they are given', () {
      for (final width in <double>[375, 430, 900, 1190]) {
        final projections = CelestialTimelineProjection.layout(
          timeline: _timeline(eventCount: 3, sameDay: true),
          width: width,
        ).projections;
        final spread = projections.last.offset.dx - projections.first.offset.dx;
        expect(
          spread,
          greaterThan(width * 0.6),
          reason: 'the constellation huddles instead of using the section',
        );
      }
    });

    test('neighbours honour the minimum-distance rule', () {
      for (final width in <double>[375, 430, 900, 1190]) {
        for (final eventCount in <int>[2, 3, 5, 8, 12]) {
          final projections = CelestialTimelineProjection.layout(
            timeline: _timeline(eventCount: eventCount, sameDay: true),
            width: width,
          ).projections;
          final edgePadding = width < 430 ? 24.0 : 38.0;
          final usableWidth = width - edgePadding * 2;
          final scaled = projections
              .map(
                (projection) => projection.visualRadius * _maxCoreRenderScale,
              )
              .toList();
          final inner = usableWidth - scaled.first - scaled.last;
          final rule = inner / (projections.length - 1) * 0.72;
          for (var index = 1; index < projections.length; index += 1) {
            expect(
              projections[index].offset.dx - projections[index - 1].offset.dx,
              greaterThanOrEqualTo(rule - _epsilon),
              reason:
                  'orbs $index and ${index - 1} sit closer than the rule at '
                  '${width.toInt()}pt with $eventCount events',
            );
          }
        }
      }
    });

    test('keeps the orbs in time order along the arc', () {
      final layout = CelestialTimelineProjection.layout(
        timeline: _timeline(eventCount: 12),
        width: 390,
      );
      final projections = layout.projections;
      for (var index = 1; index < projections.length; index += 1) {
        expect(
          projections[index].offset.dx,
          greaterThanOrEqualTo(projections[index - 1].offset.dx),
          reason: 'orb $index was pushed behind its predecessor',
        );
        expect(
          projections[index].event.occursAt.isBefore(
            projections[index - 1].event.occursAt,
          ),
          isFalse,
        );
      }
    });

    test('every orb stays inside the section it is painted in', () {
      const width = 375.0;
      final layout = CelestialTimelineProjection.layout(
        timeline: _timeline(eventCount: 12),
        width: width,
      );
      for (final projection in layout.projections) {
        final radius = projection.visualRadius * _maxCoreRenderScale;
        expect(projection.offset.dx - radius, greaterThanOrEqualTo(-_epsilon));
        expect(
          projection.offset.dx + radius,
          lessThanOrEqualTo(width + _epsilon),
        );
        expect(projection.offset.dy - radius, greaterThanOrEqualTo(-_epsilon));
        expect(
          projection.offset.dy + radius,
          lessThanOrEqualTo(layout.height + _epsilon),
        );
      }
    });
  });
}

void _expectNoOverlap(CelestialTimelineLayout layout, {required double width}) {
  final projections = layout.projections;
  expect(projections, isNotEmpty);
  for (var left = 0; left < projections.length; left += 1) {
    for (var right = left + 1; right < projections.length; right += 1) {
      final first = projections[left];
      final second = projections[right];
      final distance = (first.offset - second.offset).distance;
      final touching =
          (first.visualRadius + second.visualRadius) * _maxCoreRenderScale;
      expect(
        distance,
        greaterThanOrEqualTo(touching - _epsilon),
        reason:
            'orbs ${first.event.eventId} and ${second.event.eventId} overlap '
            'at ${width.toInt()}pt: centres $distance apart, they touch at '
            '$touching',
      );
    }
  }
}

HomeEntryCelestialTimeline _timeline({
  required int eventCount,
  bool sameDay = false,
  String state = 'upcoming',
  bool isNext = false,
}) {
  final start = DateTime.utc(2026, 6, 2, 8);
  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: start,
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    densityPolicyVersion: 'density_v1',
    events: <HomeEntryCelestialEvent>[
      for (var index = 0; index < eventCount; index += 1)
        HomeEntryCelestialEvent(
          eventId: 'event-$index',
          category: 'live_event',
          kind: 'live_gathering',
          title: 'Event $index',
          subtitle: 'Subtitle $index',
          occursAt: sameDay
              ? start.add(Duration(days: 3, minutes: index * 7))
              : start.add(
                  Duration(days: math.min(29, index * 30 ~/ eventCount)),
                ),
          state: index == 0 ? state : (index.isEven ? state : 'upcoming'),
          isNext: isNext || index == 0,
          style: const HomeEntryCelestialEventStyle(
            token: 'constellation.blue',
            semanticColor: 'backend-owned',
          ),
          legacyLessonRelease: false,
          courseId: null,
          lessonId: null,
        ),
    ],
  );
}
