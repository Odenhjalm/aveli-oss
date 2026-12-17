import 'package:flutter/material.dart' show TimeOfDay;
import 'package:flutter_test/flutter_test.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;
import 'package:aveli/features/practice/student/booking_input.dart';

void main() {
  test('ordinary Swedish winter and summer times have one offset', () {
    expect(
      practiceBookingOffsets(
        DateTime(2027, 1, 15),
        const TimeOfDay(hour: 10, minute: 30),
      ),
      ['+01:00'],
    );
    expect(
      practiceBookingOffsets(
        DateTime(2027, 6, 15),
        const TimeOfDay(hour: 10, minute: 30),
      ),
      ['+02:00'],
    );
  });

  test(
    'the spring gap has no instant and its neighbouring times remain valid',
    () {
      final date = DateTime(2027, 3, 28);
      expect(
        practiceBookingOffsets(date, const TimeOfDay(hour: 1, minute: 59)),
        ['+01:00'],
      );
      for (final minute in [0, 30, 59]) {
        expect(
          practiceBookingOffsets(date, TimeOfDay(hour: 2, minute: minute)),
          isEmpty,
        );
      }
      expect(
        practiceBookingOffsets(date, const TimeOfDay(hour: 3, minute: 0)),
        ['+02:00'],
      );
    },
  );

  test('both autumn occurrences are offered in chronological order', () {
    final date = DateTime(2027, 10, 31);
    expect(practiceBookingOffsets(date, const TimeOfDay(hour: 1, minute: 59)), [
      '+02:00',
    ]);
    for (final minute in [0, 30, 59]) {
      expect(practiceBookingOffsets(date, TimeOfDay(hour: 2, minute: minute)), [
        '+02:00',
        '+01:00',
      ]);
    }
    expect(practiceBookingOffsets(date, const TimeOfDay(hour: 3, minute: 0)), [
      '+01:00',
    ]);
  });

  test(
    'selected civil components are independent of another device timezone',
    () {
      tzdata.initializeTimeZones();
      for (final name in ['America/Los_Angeles', 'Asia/Tokyo']) {
        final location = tz.getLocation(name);
        expect(
          practiceBookingOffsets(
            tz.TZDateTime(location, 2027, 1, 15),
            const TimeOfDay(hour: 10, minute: 30),
          ),
          ['+01:00'],
        );
        expect(
          practiceBookingOffsets(
            tz.TZDateTime(location, 2027, 3, 28),
            const TimeOfDay(hour: 2, minute: 30),
          ),
          isEmpty,
        );
        expect(
          practiceBookingOffsets(
            tz.TZDateTime(location, 2027, 10, 31),
            const TimeOfDay(hour: 2, minute: 30),
          ),
          ['+02:00', '+01:00'],
        );
      }
    },
  );
}
