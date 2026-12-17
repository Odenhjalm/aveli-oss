part of 'company_session_picker.dart';

class _StudentTimes extends StatelessWidget {
  const _StudentTimes({
    required this.day,
    required this.windows,
    required this.blocks,
    required this.selected,
    required this.chooseTime,
    required this.details,
  });

  final _Day day;
  final List<_Row> windows, blocks;
  final DateTime? selected;
  final ValueChanged<DateTime> chooseTime;
  final Widget details;

  Future<void> _chooseOtherTime(BuildContext context, DateTime start) async {
    final local = sessionSwedishTime(start);
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: local.hour, minute: local.minute),
      initialEntryMode: TimePickerEntryMode.inputOnly,
      helpText: 'Välj starttid',
      confirmText: 'Välj tid',
      cancelText: 'Avbryt',
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
    );
    if (!context.mounted || time == null) return;
    final matches = <DateTime>{};
    for (final row in windows.where((r) => _day(_start(r)) == day)) {
      final first = _start(row);
      final last = _last(row);
      var t = first.add(
        Duration(minutes: (time.minute - first.minute + 60) % 60),
      );
      for (; !t.isAfter(last); t = t.add(const Duration(hours: 1))) {
        if (sessionSwedishTime(t).hour == time.hour) matches.add(t);
      }
    }
    if (matches.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Den starttiden är inte ledig. Välj en av tiderna i kalendern.',
          ),
        ),
      );
      return;
    }
    final sameOffset = matches.where(
      (t) => sessionSwedishTime(t).timeZoneOffset == local.timeZoneOffset,
    );
    chooseTime(sameOffset.firstOrNull ?? matches.first);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final starts = <DateTime>{};
    final flexible = <_Row>[];
    for (final row in windows) {
      final first = _start(row);
      if (_day(first) != day) continue;
      final last = _last(row);
      starts.add(first);
      if (!last.isAfter(first)) continue;
      flexible.add(row);
      starts.add(last);
      for (
        var t = first.add(Duration(minutes: 60 - first.minute));
        !t.isAfter(last);
        t = t.add(const Duration(hours: 1))
      ) {
        starts.add(t);
      }
    }
    final choice = selected;
    if (choice != null && _day(choice) == day) starts.add(choice);
    final entries = <({DateTime start, DateTime? end})>[
      for (final t in starts) (start: t, end: null),
    ];
    final date = _date(day);
    for (final block in blocks) {
      final start = _start(block);
      final end = DateTime.parse(block['ends_at']).toUtc();
      final lastOccupiedDay = _day(
        end.subtract(const Duration(microseconds: 1)),
      );
      if (!_date(_day(start)).isAfter(date) &&
          !_date(lastOccupiedDay).isBefore(date)) {
        entries.add((start: start, end: end));
      }
    }
    entries.sort((a, b) => a.start.compareTo(b.start));
    return LayoutBuilder(
      builder: (context, box) {
        const gap = 8.0;
        final columns = ((box.maxWidth + gap) / 116).floor().clamp(1, 5);
        final width = (box.maxWidth - gap * (columns - 1)) / columns;
        final children = <Widget>[];
        var buttons = <Widget>[];
        var selectedInRow = false;
        void finishRow() {
          if (buttons.isEmpty) return;
          children.add(
            Padding(
              padding: const EdgeInsets.only(bottom: gap),
              child: Wrap(spacing: gap, runSpacing: gap, children: buttons),
            ),
          );
          if (selectedInRow && choice != null) {
            children.add(details);
            if (flexible.any(
              (r) => !choice.isBefore(_start(r)) && !choice.isAfter(_last(r)),
            )) {
              children.add(
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton(
                    onPressed: () => _chooseOtherTime(context, choice),
                    child: const Text('Annan starttid'),
                  ),
                ),
              );
            }
            children.add(const SizedBox(height: gap));
          }
          buttons = [];
          selectedInRow = false;
        }

        for (final entry in entries) {
          final end = entry.end;
          if (end != null) {
            finishRow();
            final from = _day(entry.start) == day
                ? sessionClock(entry.start)
                : '00:00';
            final until = _day(end) == day ? sessionClock(end) : '24:00';
            children.add(
              Padding(
                padding: const EdgeInsets.only(bottom: gap),
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: colors.errorContainer,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 10,
                    ),
                    child: Row(
                      children: [
                        Icon(
                          Icons.block_outlined,
                          size: 18,
                          color: colors.onErrorContainer,
                        ),
                        const SizedBox(width: 8),
                        Flexible(
                          child: Text(
                            '$from–$until · Upptagen',
                            style: theme.textTheme.labelLarge?.copyWith(
                              color: colors.onErrorContainer,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            );
            continue;
          }
          final active = entry.start == choice;
          selectedInRow = selectedInRow || active;
          buttons.add(
            SizedBox(
              width: width,
              child: Semantics(
                selected: active,
                child: OutlinedButton(
                  onPressed: () => chooseTime(entry.start),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(0, 52),
                    visualDensity: VisualDensity.standard,
                    backgroundColor: active
                        ? _SessionWeek.green
                        : _SessionWeek.mint,
                    foregroundColor: active ? Colors.white : _SessionWeek.green,
                    side: const BorderSide(color: Color(0xff9ec4ae)),
                    padding: const EdgeInsets.symmetric(horizontal: 8),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12),
                    ),
                    textStyle: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  child: Text(sessionClock(entry.start)),
                ),
              ),
            ),
          );
          if (buttons.length == columns) finishRow();
        }
        finishRow();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: children,
        );
      },
    );
  }
}
