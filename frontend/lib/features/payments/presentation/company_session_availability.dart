import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:uuid/uuid.dart';
import 'company_session_entry.dart';

enum AvailabilityResult { saved, publish }

class AvailabilityEditor extends StatefulWidget {
  const AvailabilityEditor({
    super.key,
    required this.today,
    required this.duration,
    required this.save,
    this.title,
    this.publicationInfo,
    this.canPublish = false,
    this.isBreak = false,
    this.existing,
    this.initialTime,
    this.services = const [],
    this.preview,
  });
  final Map<String, dynamic>? existing;
  final DateTime? initialTime;
  final Future<Map<String, dynamic>> Function(Map<String, dynamic>)? preview;
  final List<Map<String, dynamic>> services;
  final DateTime today;
  final int duration;
  final String? title, publicationInfo;
  final bool canPublish;
  final bool isBreak;
  final Future<String?> Function(Map<String, dynamic>) save;

  @override
  State<AvailabilityEditor> createState() => _AvailabilityEditorState();
}

class _AvailabilityEditorState extends State<AvailabilityEditor> {
  late final today = DateTime.utc(
    widget.today.year,
    widget.today.month,
    widget.today.day,
  );
  late final last = today.add(const Duration(days: 42));
  late DateTime monday = today.subtract(Duration(days: today.weekday - 1));
  final dates = <DateTime>{};
  late final from = TextEditingController(
    text: widget.isBreak ? '12:00' : '09:00',
  );
  late final until = TextEditingController(
    text: widget.isBreak ? '13:00' : '17:00',
  );
  final requestIds = <String, String>{};
  final custom = TextEditingController();
  late final selectedServices =
      (widget.existing?['revision_ids'] as List? ??
              widget.services.map((s) => s['revision_id']).toList())
          .cast<String>()
          .toSet();
  bool chooseServices = false;
  Map<String, dynamic> get passFields => {
    if (widget.services.isNotEmpty)
      'revision_ids': selectedServices.toList()..sort(),
    if (widget.existing?['window_ids'] != null)
      'previous_windows': widget.existing!['window_ids'],
  };
  bool hourly = true;
  Map<String, dynamic>? previewResult;
  int previewGeneration = 0;
  bool previewing = false;
  DateTime? previewDay;
  bool saving = false;

  @override
  void initState() {
    super.initState();
    final window = widget.existing;
    chooseServices =
        widget.services.isNotEmpty &&
        selectedServices.length != widget.services.length;
    if (window == null) {
      final time = widget.initialTime;
      if (time != null) {
        final day = DateTime.utc(time.year, time.month, time.day);
        dates.add(day);
        monday = day.subtract(Duration(days: day.weekday - 1));
        final start = time.hour * 60 + time.minute;
        from.text = clock(start);
        until.text = clock((start + 60).clamp(0, 1439));
      }
      return;
    }
    final start = sessionSwedishTime(DateTime.parse(window['starts_at']));
    final day = DateTime.utc(start.year, start.month, start.day);
    dates.add(day);
    monday = day.subtract(Duration(days: day.weekday - 1));
    from.text = DateFormat('HH:mm').format(start);
    until.text = DateFormat(
      'HH:mm',
    ).format(sessionSwedishTime(DateTime.parse(window['ends_at'])));
    final rule = (window['start_minutes'] as List?)?.cast<int>();
    hourly = rule == null || rule.isEmpty;
    if (rule != null) custom.text = rule.map(clock).join(', ');
  }

  List<int>? get rule {
    if (hourly) return [];
    final parsed = custom.text
        .split(RegExp(r'[,;\s]+'))
        .where((s) => s.isNotEmpty)
        .map(minutes)
        .toList();
    if (parsed.isEmpty || parsed.contains(null)) return null;
    return parsed.whereType<int>().toSet().toList()..sort();
  }

  void changed() {
    setState(() {
      previewResult = null;
      previewGeneration++;
      previewing = false;
      error = null;
    });
  }

  Future<void> showPreview() async {
    final start = minutes(from.text),
        end = minutes(until.text),
        selected = rule;
    if (dates.isEmpty ||
        start == null ||
        end == null ||
        end <= start ||
        selected == null) {
      setState(() => error = 'Välj dag och ange giltiga klockslag.');
      return;
    }
    final generation = ++previewGeneration;
    setState(() {
      previewing = true;
      error = null;
    });
    try {
      final result = await widget.preview!({
        ...passFields,
        'request_id': const Uuid().v4(),
        'dates': [
          DateFormat('yyyy-MM-dd').format(
            dates.contains(previewDay)
                ? previewDay!
                : (dates.toList()..sort()).first,
          ),
        ],
        'from_time': clock(start),
        'until_time': clock(end),
        'start_minutes': selected,
      });
      if (mounted && generation == previewGeneration) {
        setState(() => previewResult = result);
      }
    } catch (_) {
      if (mounted && generation == previewGeneration) {
        setState(
          () => error = 'Tiderna kunde inte förhandsvisas. Försök igen.',
        );
      }
    } finally {
      if (mounted && generation == previewGeneration) {
        setState(() => previewing = false);
      }
    }
  }

  String? error;

  @override
  void dispose() {
    custom.dispose();
    from.dispose();
    until.dispose();
    super.dispose();
  }

  int? minutes(String value) {
    final parts = RegExp(
      r'^([0-9]{1,2})(?:[:.]?([0-9]{2}))?$',
    ).firstMatch(value.trim());
    if (parts == null) return null;
    final hour = int.parse(parts[1]!);
    final minute = int.parse(parts[2] ?? '0');
    return hour < 24 && minute < 60 ? hour * 60 + minute : null;
  }

  String clock(int value) =>
      '${(value ~/ 60).toString().padLeft(2, '0')}:${(value % 60).toString().padLeft(2, '0')}';

  Future<void> save(AvailabilityResult result) async {
    if (saving || dates.isEmpty) return;
    final duration = widget.services.isEmpty
        ? widget.duration
        : widget.services
              .where((s) => selectedServices.contains(s['revision_id']))
              .map((s) => s['duration_minutes'] as int)
              .fold(181, (a, b) => a < b ? a : b);
    final start = minutes(from.text);
    final end = minutes(until.text);
    if (start == null || end == null || end - start < duration) {
      setState(() {
        error = start == null || end == null
            ? 'Ange klockslagen som timmar och minuter, till exempel 07:30.'
            : widget.isBreak
            ? 'Sluttiden måste vara senare än starttiden.'
            : 'Välj ett intervall på minst $duration minuter.';
      });
      return;
    }
    final selectedRule = rule;
    if (!widget.isBreak && selectedRule == null) {
      setState(
        () => error = 'Skriv minst ett klockslag, till exempel 10.15, 13.00.',
      );
      return;
    }
    setState(() {
      saving = true;
      error = null;
    });
    final selected = dates.map(DateFormat('yyyy-MM-dd').format).toList()
      ..sort();
    final key =
        '${selected.join(',')}/$start/$end/$selectedRule/${passFields['revision_ids']}';
    String? message;
    try {
      message = await widget.save({
        ...passFields,
        'request_id': requestIds.putIfAbsent(key, () => const Uuid().v4()),
        'dates': selected,
        if (!widget.isBreak) 'start_minutes': selectedRule,
        if (!widget.isBreak && widget.existing?['id'] != null)
          'replaces_window_id': widget.existing!['id'],
        'from_time': clock(start),
        'until_time': clock(end),
      });
    } catch (_) {
      message = 'Tiderna kunde inte sparas. Försök igen.';
    }
    if (!mounted) return;
    if (message == null) {
      Navigator.pop(context, result);
    } else {
      setState(() {
        saving = false;
        error = message;
      });
    }
  }

  bool available(DateTime date) => !date.isBefore(today) && !date.isAfter(last);

  void select(Iterable<DateTime> days) {
    dates.addAll(days.where(available));
    changed();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final days = List.generate(7, (i) => monday.add(Duration(days: i)));
    final summary = dates.length == 1
        ? '1 dag vald'
        : '${dates.length} dagar valda';
    final canSave =
        dates.isNotEmpty &&
        !saving &&
        (widget.services.isEmpty || selectedServices.isNotEmpty);
    return PopScope(
      canPop: !saving,
      child: AlertDialog(
        backgroundColor: colors.surface,
        insetPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 16),
        scrollable: true,
        title: Row(
          children: [
            Expanded(
              child: Text(
                widget.isBreak
                    ? (widget.existing == null
                          ? 'Lägg in en paus'
                          : 'Ändra paus')
                    : widget.services.isEmpty
                    ? 'Välj lediga tider'
                    : widget.existing == null
                    ? 'Lägg till ledig tid'
                    : 'Ändra pass',
              ),
            ),
            IconButton(
              tooltip: 'Avbryt',
              onPressed: saving ? null : () => Navigator.pop(context),
              icon: const Icon(Icons.close),
            ),
          ],
        ),
        content: SizedBox(
          width: 440,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (widget.services.isNotEmpty) ...[
                Text(
                  chooseServices
                      ? 'Tjänster för passet'
                      : 'Alla publicerade tjänster ingår',
                  style: theme.textTheme.titleSmall,
                ),
                if (widget.services.length > 1)
                  TextButton(
                    onPressed: saving
                        ? null
                        : () {
                            chooseServices = !chooseServices;
                            if (!chooseServices)
                              selectedServices.addAll(
                                widget.services.map(
                                  (s) => s['revision_id'] as String,
                                ),
                              );
                            changed();
                          },
                    child: Text(
                      chooseServices
                          ? 'Använd alla tjänster'
                          : 'Välj tjänster för passet',
                    ),
                  ),
                if (chooseServices)
                  Wrap(
                    spacing: 8,
                    children: [
                      for (final service in widget.services)
                        FilterChip(
                          label: Text(service['title']),
                          selected: selectedServices.contains(
                            service['revision_id'],
                          ),
                          onSelected: saving
                              ? null
                              : (on) {
                                  if (on) {
                                    selectedServices.add(
                                      service['revision_id'],
                                    );
                                  } else {
                                    selectedServices.remove(
                                      service['revision_id'],
                                    );
                                  }
                                  changed();
                                },
                        ),
                    ],
                  ),
              ] else
                Text(
                  widget.isBreak
                      ? 'Pausen gäller alla dina sessioner.'
                      : '${widget.title} · ${widget.duration} min',
                ),
              const SizedBox(height: 16),
              Row(
                children: [
                  IconButton(
                    tooltip: 'Föregående vecka',
                    onPressed: !saving && monday.isAfter(today)
                        ? () => setState(
                            () => monday = monday.subtract(
                              const Duration(days: 7),
                            ),
                          )
                        : null,
                    icon: const Icon(Icons.chevron_left),
                  ),
                  Expanded(
                    child: Text(
                      '${DateFormat(days.first.month == days.last.month ? 'd' : 'd MMM', 'sv').format(days.first)}–${DateFormat('d MMM yyyy', 'sv').format(days.last)}',
                      textAlign: TextAlign.center,
                      style: theme.textTheme.titleSmall,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Nästa vecka',
                    onPressed: !saving && days.last.isBefore(last)
                        ? () => setState(
                            () => monday = monday.add(const Duration(days: 7)),
                          )
                        : null,
                    icon: const Icon(Icons.chevron_right),
                  ),
                ],
              ),
              Row(
                children: [
                  for (final day in days)
                    Expanded(child: dayButton(day, colors)),
                ],
              ),
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  TextButton(
                    onPressed:
                        widget.existing != null ||
                            saving ||
                            !days
                                .take(5)
                                .any((d) => available(d) && !dates.contains(d))
                        ? null
                        : () => select(days.take(5)),
                    child: const Text('Välj veckans vardagar'),
                  ),
                  Text(summary, style: theme.textTheme.labelMedium),
                ],
              ),
              const Divider(),
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: Text(
                  'Samma tid för valda dagar',
                  style: theme.textTheme.titleSmall,
                ),
              ),
              Row(
                children: [
                  Expanded(child: timeField('Från', from)),
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 10),
                    child: Text('–'),
                  ),
                  Expanded(child: timeField('Till', until)),
                ],
              ),
              const SizedBox(height: 8),
              Text('Svensk tid', style: theme.textTheme.bodySmall),
              if (!widget.isBreak) ...[
                Text(
                  'Vilka starter vill du erbjuda?',
                  style: theme.textTheme.titleSmall,
                ),
                Wrap(
                  spacing: 8,
                  children: [
                    for (final choice in [true, false])
                      ChoiceChip(
                        label: Text(
                          choice ? 'Varje hel timme' : 'Egna klockslag',
                        ),
                        selected: hourly == choice,
                        onSelected: saving
                            ? null
                            : (_) {
                                hourly = choice;
                                changed();
                              },
                      ),
                  ],
                ),
                if (!hourly)
                  TextField(
                    controller: custom,
                    enabled: !saving,
                    decoration: const InputDecoration(
                      labelText: 'Starttider',
                      hintText: '10.15, 11.30, 13.00',
                    ),
                    onChanged: (_) => changed(),
                  ),
                if (dates.length > 1)
                  DropdownButton<DateTime>(
                    value: dates.contains(previewDay)
                        ? previewDay
                        : (dates.toList()..sort()).first,
                    items: [
                      for (final day in (dates.toList()..sort()))
                        DropdownMenuItem(
                          value: day,
                          child: Text(
                            DateFormat('EEEE d MMMM', 'sv').format(day),
                          ),
                        ),
                    ],
                    onChanged: saving
                        ? null
                        : (day) {
                            previewDay = day;
                            changed();
                          },
                  ),
                if (widget.preview != null)
                  TextButton(
                    onPressed: !canSave || previewing ? null : showPreview,
                    child: Text(
                      previewing ? 'Hämtar tider…' : 'Förhandsvisa starttider',
                    ),
                  ),
                for (final option in previewResult?['options'] as List? ?? [])
                  Text(
                    "${option['title'] == null ? '' : '${option['title']} · '}${option['duration_minutes']} min · ${(option['starts'] as List).isEmpty ? 'Inga lediga starter' : (option['starts'] as List).map((s) => sessionClock(DateTime.parse(s))).join(', ')}",
                  ),
              ],
              if (widget.canPublish && widget.publicationInfo != null)
                Text(widget.publicationInfo!, style: theme.textTheme.bodySmall),
              if (error != null)
                Semantics(
                  liveRegion: true,
                  child: Text(error!, style: TextStyle(color: colors.error)),
                ),
            ],
          ),
        ),
        actions: [
          if (widget.canPublish)
            TextButton(
              onPressed: canSave ? () => save(AvailabilityResult.saved) : null,
              child: const Text('Spara tider'),
            ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: colors.inverseSurface,
              foregroundColor: colors.onInverseSurface,
            ),
            onPressed: canSave
                ? () => save(
                    widget.canPublish
                        ? AvailabilityResult.publish
                        : AvailabilityResult.saved,
                  )
                : null,
            child: Text(
              saving
                  ? 'Sparar…'
                  : widget.isBreak
                  ? 'Spara paus'
                  : widget.canPublish
                  ? 'Spara och publicera'
                  : 'Spara tider',
            ),
          ),
        ],
      ),
    );
  }

  Widget dayButton(DateTime day, ColorScheme colors) {
    final enabled = widget.existing == null && available(day) && !saving;
    final selected = dates.contains(day);
    final textColor = !available(day)
        ? Theme.of(context).disabledColor
        : selected
        ? colors.onInverseSurface
        : colors.onSurface;
    final label = DateFormat('EEEE d MMMM yyyy', 'sv').format(day);
    return Semantics(
      button: true,
      selected: selected,
      enabled: enabled,
      label: label,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 1),
        child: Material(
          color: selected
              ? colors.inverseSurface
              : available(day)
              ? colors.surfaceContainerHigh
              : colors.surface,
          borderRadius: BorderRadius.circular(10),
          child: InkWell(
            key: ValueKey(DateFormat('yyyy-MM-dd').format(day)),
            borderRadius: BorderRadius.circular(10),
            onTap: enabled
                ? () {
                    if (!dates.remove(day)) dates.add(day);
                    changed();
                  }
                : null,
            child: ExcludeSemantics(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 9),
                child: Column(
                  children: [
                    Text(
                      DateFormat('EE', 'sv').format(day).replaceAll('.', ''),
                      style: TextStyle(fontSize: 11, color: textColor),
                    ),
                    Text(
                      '${day.day}',
                      style: TextStyle(
                        fontSize: 17,
                        fontWeight: FontWeight.w600,
                        color: textColor,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget timeField(String label, TextEditingController controller) => TextField(
    controller: controller,
    enabled: !saving,
    keyboardType: TextInputType.datetime,
    textInputAction: label == 'Från'
        ? TextInputAction.next
        : TextInputAction.done,
    onTap: () => controller.selection = TextSelection(
      baseOffset: 0,
      extentOffset: controller.text.length,
    ),
    onChanged: (_) {
      changed();
    },
    decoration: InputDecoration(
      labelText: label,
      border: const OutlineInputBorder(),
    ),
  );
}
