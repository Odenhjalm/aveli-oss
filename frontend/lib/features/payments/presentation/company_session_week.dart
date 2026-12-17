part of 'company_session_picker.dart';

DateTime _date(_Day day) => DateTime.utc(day.year, day.month, day.day);
_Day _civil(DateTime d) => (year: d.year, month: d.month, day: d.day);

class _SessionWeek extends StatelessWidget {
  const _SessionWeek({
    required this.day,
    required this.performer,
    required this.today,
    required this.details,
    required this.windows,
    required this.blocks,
    required this.selected,
    required this.chooseDay,
    required this.chooseTime,
  });

  final _Day day;
  final bool performer;
  final List<_Row> windows;
  final List<_Row> blocks;
  final DateTime? selected;
  final ValueChanged<_Day> chooseDay;
  final ValueChanged<DateTime> chooseTime;

  final _Day today;
  final Widget details;

  static const green = Color(0xff285842);
  static const mint = Color(0xffe6f4eb);

  Widget _hours(BuildContext context) {
    final theme = Theme.of(context);
    final byHour = <DateTime, Set<DateTime>>{};
    final busy = <({DateTime start, DateTime end})>[];
    DateTime hourOf(DateTime t) => t.subtract(
      Duration(
        minutes: t.minute,
        seconds: t.second,
        milliseconds: t.millisecond,
        microseconds: t.microsecond,
      ),
    );
    final hours = <DateTime>{};
    void include(DateTime start, DateTime end) {
      for (
        var h = hourOf(start);
        h.isBefore(end);
        h = h.add(const Duration(hours: 1))
      ) {
        if (_day(h) == day) hours.add(h);
      }
    }

    for (final w in windows.where((w) => _day(_start(w)) == day)) {
      final first = _start(w);
      final last = _last(w);
      final end = last.add(Duration(minutes: w['duration_minutes']));
      include(first, end);
      for (
        var t = first;
        !t.isAfter(last);
        t = t.add(const Duration(minutes: 1))
      ) {
        byHour.putIfAbsent(hourOf(t), () => {}).add(t);
      }
    }
    for (final b in blocks) {
      final start = _start(b);
      final end = DateTime.parse(b['ends_at']).toUtc();
      if (_date(_day(end)).isBefore(_date(day)) ||
          _date(_day(start)).isAfter(_date(day))) {
        continue;
      }
      busy.add((start: start, end: end));
      include(start, end);
    }
    final sorted = hours.toList()..sort();
    Widget hourRow(DateTime hour) {
      final end = hour.add(const Duration(hours: 1));
      final starts = (byHour[hour] ?? {}).toList()..sort();
      final ranges = <List<DateTime>>[];
      for (final t in starts) {
        if (ranges.isEmpty ||
            t.difference(ranges.last.last) != const Duration(minutes: 1)) {
          ranges.add([]);
        }
        ranges.last.add(t);
      }
      final active = selected != null && hourOf(selected!) == hour;
      final range = active
          ? ranges.where((r) => r.contains(selected)).firstOrNull
          : null;
      final unavailable = busy.where(
        (r) => r.start.isBefore(end) && hour.isBefore(r.end),
      );
      final offers = windows
          .where((w) => _start(w).isBefore(end) && !_last(w).isBefore(hour))
          .toList();
      final available = [
        for (final w in offers)
          (
            start: _start(w),
            end: _last(w).add(Duration(minutes: w['duration_minutes'])),
          ),
      ];
      void tapMinute(int minute) {
        final t = hour.add(Duration(minutes: minute));
        if (unavailable.any((r) => !t.isBefore(r.start) && t.isBefore(r.end)))
          return;
        if (starts.contains(t)) {
          chooseTime(t);
          return;
        }
        for (final w in offers.reversed) {
          final last = _last(w);
          if (!t.isBefore(last) &&
              t.isBefore(last.add(Duration(minutes: w['duration_minutes']))) &&
              starts.contains(last)) {
            chooseTime(last);
            return;
          }
        }
      }

      return Material(
        color: active
            ? theme.colorScheme.surfaceContainerLow
            : theme.colorScheme.surface,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  SizedBox(
                    width: 65,
                    child: Text(
                      sessionClock(hour),
                      style: theme.textTheme.titleSmall,
                    ),
                  ),
                  Expanded(
                    child: _HourTrack(
                      hour: hour,
                      available: available,
                      busy: unavailable,
                      onTap: starts.isEmpty ? null : tapMinute,
                    ),
                  ),
                ],
              ),
              Wrap(
                spacing: 8,
                runSpacing: 2,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  for (final r in ranges)
                    ChoiceChip(
                      label: Text(
                        r.length == 1
                            ? sessionClock(r.first)
                            : '${sessionClock(r.first)}–${sessionClock(r.last)}',
                      ),
                      selected: active && r.contains(selected),
                      onSelected: (_) => chooseTime(r.first),
                      backgroundColor: mint,
                      selectedColor: green,
                      showCheckmark: false,
                      labelStyle: theme.textTheme.labelLarge?.copyWith(
                        color: active && r.contains(selected)
                            ? Colors.white
                            : green,
                      ),
                    ),
                  for (final r in unavailable)
                    Text(
                      'Upptagen · ${sessionClock(r.start.isBefore(hour) ? hour : r.start)}–${sessionClock(r.end.isAfter(end) ? end : r.end)}',
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: theme.colorScheme.error,
                      ),
                    ),
                ],
              ),
              if (range != null && range.length > 1) ...[
                Text(
                  'Start kl. ${sessionClock(selected!)}',
                  style: theme.textTheme.titleSmall,
                ),
                Row(
                  children: [
                    IconButton(
                      tooltip: 'En minut tidigare',
                      onPressed: selected == range.first
                          ? null
                          : () => chooseTime(
                              selected!.subtract(const Duration(minutes: 1)),
                            ),
                      icon: const Icon(Icons.remove),
                    ),
                    Expanded(
                      child: Slider(
                        value: range.indexOf(selected!).toDouble(),
                        max: (range.length - 1).toDouble(),
                        divisions: range.length - 1,
                        semanticFormatterCallback: (v) =>
                            sessionClock(range[v.round()]),
                        onChanged: (v) => chooseTime(range[v.round()]),
                      ),
                    ),
                    IconButton(
                      tooltip: 'En minut senare',
                      onPressed: selected == range.last
                          ? null
                          : () => chooseTime(
                              selected!.add(const Duration(minutes: 1)),
                            ),
                      icon: const Icon(Icons.add),
                    ),
                  ],
                ),
              ],
              if (active) details,
            ],
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (
          var h = sorted.firstOrNull;
          h != null && !h.isAfter(sorted.last);
          h = h.add(const Duration(hours: 1))
        ) ...[hourRow(h), const Divider(height: 1)],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final nextDays =
        windows
            .map((r) => _date(_day(_start(r))))
            .where((d) => d.isAfter(_date(day)))
            .toList()
          ..sort();
    final chosenDate = _date(day);
    final monday = chosenDate.subtract(Duration(days: chosenDate.weekday - 1));
    final days = List.generate(7, (i) => _civil(monday.add(Duration(days: i))));
    final populated = {
      ...windows.map((w) => _day(_start(w))),
      ...blocks.map((b) => _day(_start(b))),
    };
    final firstDay = _date(today);
    final bounds = [
      firstDay,
      firstDay.add(const Duration(days: 45)),
      ...populated.map(_date),
    ]..sort();
    final last = _date(days.last);
    void move(int delta) {
      final next = monday.add(Duration(days: delta * 7));
      final week = List.generate(7, (i) => _civil(next.add(Duration(days: i))));
      chooseDay(week.where(populated.contains).firstOrNull ?? week.first);
    }

    final label =
        '${_dayLabel(days.first, monday.month == last.month ? 'd' : 'd MMM')}–${_dayLabel(days.last, 'd MMMM yyyy')}';
    Widget dayHeader(_Day d) {
      final active = d == day;
      final free = windows.any((w) => _day(_start(w)) == d);
      final busy = blocks.any((b) => _day(_start(b)) == d);
      final colors = theme.colorScheme;
      final textColor = active ? colors.onSecondaryContainer : colors.onSurface;
      return Semantics(
        label: [
          _dayLabel(d, 'EEEE d MMMM yyyy'),
          if (free) 'Lediga starter',
          if (busy) 'Upptagen tid',
        ].join(', '),
        selected: active,
        button: true,
        child: Material(
          color: active ? colors.secondaryContainer : colors.surface,
          borderRadius: BorderRadius.circular(9),
          child: InkWell(
            key: ValueKey(
              'session-day-${_date(d).toIso8601String().substring(0, 10)}',
            ),
            onTap: () => chooseDay(d),
            borderRadius: BorderRadius.circular(9),
            child: ExcludeSemantics(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 6),
                child: Column(
                  children: [
                    Text(
                      _dayLabel(d, 'EEE').replaceAll('.', ''),
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: textColor,
                      ),
                    ),
                    Text(
                      '${d.day}',
                      style: theme.textTheme.titleMedium?.copyWith(
                        color: textColor,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    SizedBox(
                      height: 8,
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          if (free)
                            const Icon(Icons.circle, size: 5, color: green),
                          if (free && busy) const SizedBox(width: 3),
                          if (busy)
                            Icon(Icons.circle, size: 5, color: colors.error),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                label,
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
            IconButton(
              tooltip: 'Föregående kalendervecka',
              onPressed: monday.isAfter(bounds.first) ? () => move(-1) : null,
              icon: const Icon(Icons.chevron_left),
            ),
            IconButton(
              tooltip: 'Nästa kalendervecka',
              onPressed: last.isBefore(bounds.last) ? () => move(1) : null,
              icon: const Icon(Icons.chevron_right),
            ),
          ],
        ),
        if (performer)
          Row(
            children: [
              const Icon(Icons.circle, size: 9, color: green),
              const SizedBox(width: 5),
              const Text('Ledig'),
              const SizedBox(width: 16),
              Icon(Icons.block, size: 14, color: theme.colorScheme.error),
              const SizedBox(width: 5),
              const Text('Upptagen'),
            ],
          ),
        const SizedBox(height: 10),
        DecoratedBox(
          decoration: BoxDecoration(
            border: Border.all(color: theme.colorScheme.outlineVariant),
            borderRadius: BorderRadius.circular(12),
          ),
          child: Padding(
            padding: const EdgeInsets.all(4),
            child: Table(
              children: [
                TableRow(
                  children: [
                    for (final d in days)
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 2),
                        child: dayHeader(d),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
        ...[
          const SizedBox(height: 16),
          Text(
            day == today
                ? "I dag · ${_dayLabel(day, 'EEEE d MMMM')}"
                : _dayLabel(day, 'EEEE d MMMM'),
            style: theme.textTheme.titleMedium,
          ),
          const SizedBox(height: 4),
          if (performer)
            _hours(context)
          else
            _StudentTimes(
              day: day,
              windows: windows,
              blocks: blocks,
              selected: selected,
              chooseTime: chooseTime,
              details: details,
            ),
          if (!windows.any((w) => _day(_start(w)) == day)) ...[
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Text(
                windows.isEmpty
                    ? 'Det finns inga lediga tider just nu.'
                    : 'Inga lediga starttider den här dagen.',
              ),
            ),
            if (nextDays.isNotEmpty)
              Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  onPressed: () => chooseDay(_civil(nextDays.first)),
                  icon: const Icon(Icons.arrow_forward),
                  label: const Text('Nästa lediga dag'),
                ),
              ),
          ],
        ],
      ],
    );
  }
}

typedef _Span = ({DateTime start, DateTime end});

class _HourTrack extends StatelessWidget {
  const _HourTrack({
    required this.hour,
    required this.available,
    required this.busy,
    required this.onTap,
  });
  final DateTime hour;
  final Iterable<_Span> available, busy;
  final ValueChanged<int>? onTap;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return LayoutBuilder(
      builder: (context, box) {
        Widget segment(_Span r, Color color, {Key? key}) {
          double offset(DateTime t) =>
              box.maxWidth * t.difference(hour).inSeconds.clamp(0, 3600) / 3600;
          final left = offset(r.start);
          return Positioned(
            left: left,
            width: offset(r.end) - left,
            top: 0,
            bottom: 0,
            child: ColoredBox(key: key, color: color),
          );
        }

        return GestureDetector(
          excludeFromSemantics: true,
          behavior: HitTestBehavior.opaque,
          onTapUp: onTap == null
              ? null
              : (tap) => onTap!(
                  (tap.localPosition.dx / box.maxWidth * 60).floor().clamp(
                    0,
                    59,
                  ),
                ),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(5),
              child: SizedBox(
                key: ValueKey('hour-track-${hour.toIso8601String()}'),
                height: 12,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    ColoredBox(color: colors.surfaceContainerHighest),
                    for (final r in available)
                      segment(r, const Color(0xffabd5ba)),
                    for (final r in busy)
                      segment(
                        r,
                        colors.error,
                        key: ValueKey(
                          'busy-${hour.toIso8601String()}-${r.start.toIso8601String()}',
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
