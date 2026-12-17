import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import '../data/teacher_session_providers.dart';

final _stockholm = (() {
  tzdata.initializeTimeZones();
  return tz.getLocation('Europe/Stockholm');
})();

DateTime sessionSwedishTime(DateTime instant) =>
    tz.TZDateTime.from(instant, _stockholm);

String sessionClock(DateTime instant) {
  final local = sessionSwedishTime(instant);
  final time = DateFormat('HH:mm').format(local);
  for (final offset in [-1, 1]) {
    final other = sessionSwedishTime(instant.add(Duration(hours: offset)));
    if (other.day == local.day && other.hour == local.hour) {
      return '$time ${local.timeZoneName}';
    }
  }
  return time;
}

final _nextStart = FutureProvider.autoDispose<DateTime?>((ref) async {
  if (!ref.watch(authSessionScopeProvider.select((s) => s.isAuthenticated))) {
    return null;
  }
  final view = await ref
      .watch(teacherSessionRepositoryProvider)
      .companyCalendar();
  if (view['checkout_open'] != true || view['visible'] != true) return null;
  final now = DateTime.now();
  DateTime? first;
  for (final (key, field) in [
    ('available', 'starts_at'),
    ('available_windows', 'first_start'),
  ]) {
    for (final row in view[key] as List? ?? const []) {
      final time = DateTime.tryParse(row[field] as String? ?? '');
      if (time != null &&
          time.isAfter(now) &&
          (first == null || time.isBefore(first))) {
        first = time;
      }
    }
  }
  await initializeDateFormatting('sv');
  return first;
});

class CompanySessionEntry extends ConsumerWidget {
  const CompanySessionEntry({super.key, this.onOpen});
  final VoidCallback? onOpen;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final next = ref.watch(_nextStart).asData?.value;
    final destination = MainMenuDestination.booking;
    final theme = Theme.of(context);
    return Center(
      child: Card.filled(
        color: theme.colorScheme.surface.withValues(alpha: 0.94),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Semantics(
                header: true,
                child: Text(
                  'Nu kan du boka en sittning med Demo',
                  textAlign: TextAlign.center,
                  style: theme.textTheme.titleLarge,
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'Välj coaching eller distanshealing, även utan medlemskap.',
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 12),
              GradientPillButton(
                onPressed: onOpen ?? () => destination.open(context),
                icon: Icons.calendar_month_outlined,
                label: destination.label,
              ),
              if (next != null && next.isAfter(DateTime.now())) ...[
                const SizedBox(height: 8),
                Text(
                  'Nästa lediga tid: ${DateFormat('EEE d MMM', 'sv').format(sessionSwedishTime(next))} kl. ${sessionClock(next)}',
                  textAlign: TextAlign.center,
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
