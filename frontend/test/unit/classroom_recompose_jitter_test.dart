import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';

void main() {
  group('recompose jitter', () {
    test('never negative and never past the ceiling', () {
      const ceiling = classroomEntryViewRecomposeJitterCeiling;

      for (var i = 0; i < 500; i += 1) {
        final draw = randomRecomposeJitter(ceiling);
        expect(draw, greaterThanOrEqualTo(Duration.zero));
        expect(draw, lessThanOrEqualTo(ceiling));
      }
    });

    test('the ceiling leaves acceptance row 3 its margin', () {
      expect(
        classroomEntryViewRecomposeJitterCeiling,
        lessThanOrEqualTo(const Duration(seconds: 9)),
      );
      expect(
        classroomEntryViewRecomposeJitterCeiling,
        greaterThan(Duration.zero),
      );
    });

    test('the spread actually spreads', () {
      const ceiling = classroomEntryViewRecomposeJitterCeiling;
      final draws = <int>{};

      for (var i = 0; i < 200; i += 1) {
        draws.add(randomRecomposeJitter(ceiling).inMilliseconds);
      }

      expect(
        draws.length,
        greaterThan(10),
        reason: 'a hundred learners must not all pick the same slot',
      );
    });

    test('a zero ceiling asks for no wait at all', () {
      expect(randomRecomposeJitter(Duration.zero), Duration.zero);
      expect(
        randomRecomposeJitter(const Duration(milliseconds: -5)),
        Duration.zero,
      );
    });
  });
}
