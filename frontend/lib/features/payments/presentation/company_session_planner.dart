part of 'company_session_calendar.dart';

enum _PlannerKind { booking, pause, occupied, pass, fixedSlot }

typedef _PlannerEvent = ({
  DateTime start,
  DateTime end,
  String timeLabel,
  _PlannerKind kind,
  _Row data,
});

DateTime _wallTime(DateTime instant) {
  final t = sessionSwedishTime(instant);
  return DateTime.utc(t.year, t.month, t.day, t.hour, t.minute);
}

List<_PlannerEvent> _plannerEvents(_Row view, List<_Row> passes) {
  final events = <_PlannerEvent>[];
  void add(_PlannerKind kind, _Row range, _Row data) {
    final instant = DateTime.parse(range['starts_at']);
    final until = range['ends_at'] != null
        ? DateTime.parse(range['ends_at'])
        : instant.add(Duration(minutes: range['duration_minutes']));
    final start = _wallTime(instant);
    final end = _wallTime(until);
    events.add((
      start: start,
      end: end.isAfter(start) ? end : start.add(until.difference(instant)),
      timeLabel: "${sessionClock(instant)}–${sessionClock(until)}",
      kind: kind,
      data: data,
    ));
  }

  for (final pass in passes) {
    add(_PlannerKind.pass, pass, pass);
  }
  for (final pause in (view['own_breaks'] as List? ?? []).cast<_Row>()) {
    add(_PlannerKind.pause, pause, pause);
  }
  for (final booking in (view['bookings'] as List? ?? []).cast<_Row>()) {
    if (booking['providing'] == true && booking['state'] == 'confirmed') {
      add(_PlannerKind.booking, booking['offer'], booking);
    }
  }
  for (final block in (view['occupied_times'] as List? ?? []).cast<_Row>()) {
    add(_PlannerKind.occupied, block, block);
  }
  for (final slot in (view['own_slots'] as List? ?? []).cast<_Row>()) {
    if (slot['published'] == true && slot['withdrawn'] != true) {
      add(_PlannerKind.fixedSlot, slot, slot);
    }
  }
  events.sort((a, b) => a.kind.index.compareTo(b.kind.index));
  return events;
}

class _PerformerPlanner extends StatefulWidget {
  const _PerformerPlanner({
    super.key,
    required this.today,
    required this.events,
    required this.onSelect,
    required this.busy,
  });
  final DateTime today;
  final List<_PlannerEvent> events;
  final void Function(DateTime, List<_PlannerEvent>) onSelect;
  final bool busy;

  @override
  State<_PerformerPlanner> createState() => _PerformerPlannerState();
}

class _PerformerPlannerState extends State<_PerformerPlanner> {
  late DateTime day = widget.today;
  static const hourHeight = 52.0;
  static const gutter = 48.0;
  bool allHours = false;
  static String clock(DateTime t) => DateFormat('HH:mm').format(t);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final monday = day.subtract(Duration(days: day.weekday - 1));
    final last = widget.today.add(const Duration(days: 42));
    return Card(
      color: colors.surface,
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 14, 12, 8),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final week = constraints.maxWidth >= 740;
            final days = week
                ? List.generate(7, (i) => monday.add(Duration(days: i)))
                : [day];
            var firstHour = allHours ? 0 : 8;
            var endHour = allHours ? 24 : 17;
            final after = days.last.add(const Duration(days: 1));
            for (final event in widget.events) {
              if (!event.start.isBefore(after) ||
                  !event.end.isAfter(days.first))
                continue;
              final crossesMidnight = event.start.day != event.end.day;
              final start = crossesMidnight ? 0 : event.start.hour;
              final end = crossesMidnight
                  ? 24
                  : event.end.hour + (event.end.minute > 0 ? 1 : 0);
              if (firstHour > start) firstHour = start;
              if (endHour < end) endHour = end;
            }
            void move(int delta) {
              final next = day.add(Duration(days: delta * (week ? 7 : 1)));
              setState(
                () => day = next.isBefore(widget.today)
                    ? widget.today
                    : next.isAfter(last)
                    ? last
                    : next,
              );
            }

            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  'Min arbetskalender',
                  style: theme.textTheme.headlineSmall,
                ),
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        week
                            ? '${DateFormat(days.first.month == days.last.month ? 'd' : 'd MMM', 'sv').format(days.first)}–${DateFormat('d MMMM yyyy', 'sv').format(days.last)}'
                            : DateFormat('EEEE d MMMM', 'sv').format(day),
                        style: theme.textTheme.titleMedium,
                      ),
                    ),
                    TextButton(
                      onPressed: () => setState(() => day = widget.today),
                      child: const Text('Idag'),
                    ),
                    IconButton(
                      tooltip: week ? 'Föregående vecka' : 'Föregående dag',
                      onPressed: days.first.isAfter(widget.today)
                          ? () => move(-1)
                          : null,
                      icon: const Icon(Icons.chevron_left),
                    ),
                    IconButton(
                      tooltip: week ? 'Nästa vecka' : 'Nästa dag',
                      onPressed: days.last.isBefore(last)
                          ? () => move(1)
                          : null,
                      icon: const Icon(Icons.chevron_right),
                    ),
                  ],
                ),
                Text(
                  'Tryck på en tid för att lägga in eller ändra ett pass eller en paus.',
                  style: theme.textTheme.bodySmall,
                ),
                const SizedBox(height: 8),
                if (week)
                  Row(
                    children: [
                      const SizedBox(width: gutter),
                      for (final d in days)
                        Expanded(
                          child: Center(
                            child: Text(
                              DateFormat('EEE d', 'sv').format(d),
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: d == widget.today
                                    ? colors.primary
                                    : colors.onSurface,
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: gutter,
                      child: Column(
                        children: [
                          for (int h = firstHour; h < endHour; h++)
                            SizedBox(
                              height: hourHeight,
                              child: Align(
                                alignment: Alignment.topLeft,
                                child: Text(
                                  '${h.toString().padLeft(2, '0')}:00',
                                  style: theme.textTheme.labelSmall,
                                ),
                              ),
                            ),
                        ],
                      ),
                    ),
                    for (final d in days)
                      Expanded(
                        child: dayColumn(d, last, theme, firstHour, endHour),
                      ),
                  ],
                ),
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: () => setState(() => allHours = !allHours),
                    child: Text(
                      allHours ? 'Visa arbetstimmar' : 'Visa hela dygnet',
                    ),
                  ),
                ),
              ],
            );
          },
        ),
      ),
    );
  }

  Widget dayColumn(
    DateTime date,
    DateTime last,
    ThemeData theme,
    int firstHour,
    int endHour,
  ) {
    final lower = date.add(Duration(hours: firstHour));
    final upper = date.add(Duration(hours: endHour));
    final events = widget.events
        .where((e) => e.start.isBefore(upper) && e.end.isAfter(lower))
        .toList();
    final boundaries = <DateTime>{
      for (int h = firstHour; h <= endHour; h++) date.add(Duration(hours: h)),
      for (final event in events) ...[
        if (event.start.isAfter(lower)) event.start,
        if (event.end.isBefore(upper)) event.end,
      ],
    }.toList()..sort();
    final disabled =
        date.isBefore(widget.today) || date.isAfter(last) || widget.busy;
    return Column(
      children: [
        for (int i = 0; i < boundaries.length - 1; i++)
          cell(
            boundaries[i],
            boundaries[i + 1],
            events
                .where(
                  (e) =>
                      !boundaries[i].isBefore(e.start) &&
                      boundaries[i].isBefore(e.end),
                )
                .toList(),
            disabled,
            theme,
          ),
      ],
    );
  }

  Widget cell(
    DateTime from,
    DateTime until,
    List<_PlannerEvent> active,
    bool disabled,
    ThemeData theme,
  ) {
    final colors = theme.colorScheme;
    final event = active.firstOrNull;
    final kind = event?.kind;
    final (label, background, ink) = switch (kind) {
      _PlannerKind.pass => (
        'Pass',
        const Color(0xffe6f4eb),
        const Color(0xff285842),
      ),
      _PlannerKind.fixedSlot => (
        'Ledig start',
        const Color(0xffe6f4eb),
        const Color(0xff285842),
      ),
      _PlannerKind.booking => (
        'Bokat',
        colors.errorContainer,
        colors.onErrorContainer,
      ),
      _PlannerKind.pause => (
        'Paus',
        const Color(0xffffece8),
        const Color(0xff77382f),
      ),
      _PlannerKind.occupied => (
        'Upptagen',
        colors.errorContainer,
        colors.onErrorContainer,
      ),
      null => (
        '',
        disabled ? colors.surfaceContainerLow : colors.surface,
        colors.onSurface,
      ),
    };
    final height = until.difference(from).inMinutes * hourHeight / 60;
    final time = event == null ? clock(from) : event.timeLabel;
    final continued = event != null && from != event.start;
    final caption = kind == _PlannerKind.booking
        ? (event!.data['offer']['title'] as String)
        : time;
    final actionLabel = event == null ? 'Välj tid' : label;
    final hint =
        '${DateFormat('EEEE d MMMM', 'sv').format(from)}, $actionLabel $time';
    return SizedBox(
      height: height,
      width: double.infinity,
      child: Semantics(
        button: true,
        enabled: !disabled,
        label: hint,
        child: Material(
          color: background,
          child: InkWell(
            key: ValueKey('planner-${from.toIso8601String()}'),
            onTap: disabled ? null : () => widget.onSelect(from, active),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 4),
              decoration: BoxDecoration(
                border: Border(
                  top: BorderSide(
                    color: colors.outlineVariant,
                    width: from.minute == 0 ? 1 : .5,
                  ),
                  left: BorderSide(
                    color: event == null ? colors.outlineVariant : ink,
                    width: event == null ? .5 : 2,
                  ),
                ),
              ),
              alignment: Alignment.centerLeft,
              child: event != null && height >= 14
                  ? ExcludeSemantics(
                      child: Text(
                        height >= 34 && !continued ? '$label\n$caption' : label,
                        maxLines: height >= 34 ? 2 : 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: ink,
                          height: 1.1,
                        ),
                      ),
                    )
                  : null,
            ),
          ),
        ),
      ),
    );
  }
}
