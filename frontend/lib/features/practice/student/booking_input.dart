import 'package:flutter/material.dart' show TimeOfDay;
import 'package:aveli/features/payments/presentation/company_session_entry.dart'
    show sessionSwedishTime;

List<String> practiceBookingOffsets(DateTime date, TimeOfDay time) {
  final wall = DateTime.utc(
    date.year,
    date.month,
    date.day,
    time.hour,
    time.minute,
  );
  final valid = <String>[];
  for (final (offset, difference) in const [
    ('+02:00', Duration(hours: 2)),
    ('+01:00', Duration(hours: 1)),
  ]) {
    final local = sessionSwedishTime(wall.subtract(difference));
    if (local.year == date.year &&
        local.month == date.month &&
        local.day == date.day &&
        local.hour == time.hour &&
        local.minute == time.minute &&
        local.timeZoneOffset == difference) {
      valid.add(offset);
    }
  }
  return List.unmodifiable(valid);
}
