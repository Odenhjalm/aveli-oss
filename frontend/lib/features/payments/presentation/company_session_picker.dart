import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import 'booking_checkout_link.dart';
import 'company_session_entry.dart';

part 'company_session_week.dart';
part 'company_session_student_times.dart';

typedef _Row = Map<String, dynamic>;
typedef _Day = ({int year, int month, int day});

_Day _day(DateTime utc) {
  final date = sessionSwedishTime(utc);
  return (year: date.year, month: date.month, day: date.day);
}

DateTime _start(_Row row) =>
    DateTime.parse(row['first_start'] ?? row['starts_at']).toUtc();
DateTime _last(_Row row) =>
    DateTime.parse(row['last_start'] ?? row['starts_at']).toUtc();
String _dayLabel(_Day day, String format) =>
    DateFormat(format, 'sv').format(DateTime.utc(day.year, day.month, day.day));

Iterable<_Row> _confirmedCalls(List bookings) sync* {
  final now = DateTime.now();
  for (final booking in bookings.cast<_Row>()) {
    if (booking['providing'] != true || booking['state'] != 'confirmed')
      continue;
    final offer = booking['offer'] as _Row;
    final start = _start(offer);
    final end = offer['ends_at'] == null
        ? start.add(Duration(minutes: offer['duration_minutes']))
        : DateTime.parse(offer['ends_at']);
    if (end.isAfter(now))
      yield {
        'starts_at': start.toIso8601String(),
        'ends_at': end.toIso8601String(),
      };
  }
}

List<_Row> _busyRanges(List<_Row> rows) {
  rows.sort((a, b) => _start(a).compareTo(_start(b)));
  final result = <_Row>[];
  for (final row in rows) {
    final start = _start(row);
    final end = DateTime.parse(row['ends_at']);
    if (result.isNotEmpty &&
        _day(_start(result.last)) == _day(start) &&
        !start.isAfter(DateTime.parse(result.last['ends_at']))) {
      if (end.isAfter(DateTime.parse(result.last['ends_at']))) {
        result.last['ends_at'] = row['ends_at'];
      }
    } else {
      result.add({'starts_at': row['starts_at'], 'ends_at': row['ends_at']});
    }
  }
  return result;
}

class CompanySessionPicker extends StatefulWidget {
  const CompanySessionPicker({
    super.key,
    required this.view,
    required this.busy,
    required this.onOrder,
    required this.openWeb,
    this.initialRevision,
    this.initialTime,
  });
  final Map<String, dynamic> view;
  final bool busy;
  final ValueChanged<Map<String, dynamic>> onOrder;
  final void Function(String?, DateTime?) openWeb;
  final String? initialRevision;
  final DateTime? initialTime;

  @override
  State<CompanySessionPicker> createState() => _CompanySessionPickerState();
}

class _CompanySessionPickerState extends State<CompanySessionPicker> {
  String? service;
  _Day? day;
  DateTime? selection;

  @override
  void initState() {
    super.initState();
    service = widget.initialRevision;
    selection = widget.initialTime;
    if (selection != null) day = _day(selection!);
  }

  void resetTime() {
    selection = null;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final view = widget.view;
    final allRows = [
      ...(view['available'] as List? ?? []).cast<_Row>(),
      ...(view['available_windows'] as List? ?? []).cast<_Row>(),
    ]..sort((a, b) => _start(a).compareTo(_start(b)));
    final occupied = _busyRanges([
      ...(view['occupied_times'] as List? ?? []).cast<_Row>(),
      if (view['can_manage'] == true) ...[
        for (final pause in (view['own_breaks'] as List? ?? []).cast<_Row>())
          if (pause['starts_at'] != null && pause['ends_at'] != null) pause,
        ..._confirmedCalls(view['bookings'] as List? ?? const []),
      ],
    ]);
    final admin = view['can_manage'] == true;
    final todayText = DateTime.tryParse(view['stockholm_today'] ?? '');
    final today = todayText == null ? _day(DateTime.now()) : _civil(todayText);
    final selectedDay = day ?? today;
    final rows = allRows.where((r) => _day(_start(r)) == selectedDay).toList();
    Map<String, _Row> optionsAt(DateTime? t) => {
      if (t != null)
        for (final row in rows)
          if (!t.isBefore(_start(row)) && !t.isAfter(_last(row)))
            row['revision_id'] as String: row,
    };
    final options = optionsAt(selection);
    if (options.isEmpty || (service != null && !options.containsKey(service))) {
      selection = null;
      service = null;
    }
    if (selection != null && service == null && options.length == 1) {
      service = options.keys.single;
    }
    final time = selection;
    final chosen = time == null ? null : options[service];

    void pick(DateTime? t) => setState(() {
      selection = t;
      if (t != null) day = _day(t);
      final choices = optionsAt(t);
      service = choices.length == 1 ? choices.keys.single : null;
    });
    String details(_Row row) =>
        "${row['duration_minutes']} min · ${formatKr(row['price_ore'])}";
    String offerLabel(_Row row) => "${row['title']} · ${details(row)}";
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 1100),
        child: Card(
          margin: EdgeInsets.zero,
          color: theme.colorScheme.surface,
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  admin ? 'Din gemensamma kalender' : 'Boka med Demo',
                  style: theme.textTheme.headlineSmall,
                ),
                Text(
                  admin
                      ? 'Här ser du dina publicerade tider för alla tjänster.'
                      : 'Välj den tid som passar dig. Demo ringer dig när samtalet börjar.',
                ),
                const SizedBox(height: 12),
                if (view['visible'] != true)
                  const Text('Bokningen är stängd just nu.')
                else ...[
                  _SessionWeek(
                    performer: admin,
                    day: selectedDay,
                    today: today,
                    windows: allRows,
                    blocks: occupied,
                    selected: time,
                    chooseDay: (d) => setState(() {
                      day = d;
                      service = null;
                      resetTime();
                    }),
                    chooseTime: pick,
                    details: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (time != null && options.length > 1) ...[
                          const Divider(height: 24),
                          Text(
                            admin
                                ? 'Tjänster vid den här tiden'
                                : 'Vilken session vill du boka?',
                            style: theme.textTheme.titleMedium,
                          ),
                          Wrap(
                            spacing: 8,
                            runSpacing: 4,
                            children: [
                              for (final entry in options.entries)
                                ChoiceChip(
                                  label: Text(
                                    [
                                      entry.value['category_name'],
                                      offerLabel(entry.value),
                                    ].whereType<String>().join(' · '),
                                  ),
                                  selected: service == entry.key,
                                  onSelected: (_) =>
                                      setState(() => service = entry.key),
                                ),
                            ],
                          ),
                        ],
                        if (time != null && chosen != null) ...[
                          const Divider(height: 24),
                          Text(
                            chosen['title'],
                            style: theme.textTheme.titleMedium,
                          ),
                          Text(
                            "${chosen['duration_minutes']} min · Telefonsamtal med Demo hos Exempelbolag AB",
                          ),
                          if (admin &&
                              (chosen['description'] as String? ?? '')
                                  .isNotEmpty)
                            Text(chosen['description']),
                          Semantics(
                            liveRegion: true,
                            child: Text(
                              "${_dayLabel(selectedDay, 'EEEE d MMMM')} kl. ${sessionClock(time)}–${sessionClock(time.add(Duration(minutes: chosen['duration_minutes'])))} · ${formatKr(chosen['price_ore'])} inkl. moms",
                              style: theme.textTheme.titleMedium,
                            ),
                          ),
                          if (!admin && view['checkout_open'] == true && kIsWeb)
                            Padding(
                              padding: const EdgeInsets.only(top: 8),
                              child: FilledButton(
                                onPressed: widget.busy
                                    ? null
                                    : () => widget.onOrder({
                                        ...chosen,
                                        'starts_at': time
                                            .toUtc()
                                            .toIso8601String(),
                                      }),
                                child: const Text('Boka'),
                              ),
                            ),
                        ],
                        if (view['checkout_open'] == true &&
                            !admin &&
                            !kIsWeb &&
                            chosen != null)
                          OutlinedButton.icon(
                            onPressed: () =>
                                widget.openWeb(chosen['revision_id'], time),
                            icon: const Icon(Icons.open_in_new),
                            label: const Text('Boka i webbläsaren'),
                          ),
                      ],
                    ),
                  ),
                  if (view['checkout_open'] != true)
                    const Padding(
                      padding: EdgeInsets.only(top: 12),
                      child: Text('Kassan är stängd just nu.'),
                    ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
