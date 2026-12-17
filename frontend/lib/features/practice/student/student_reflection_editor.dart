import 'package:flutter/material.dart';
import 'student_models.dart';

class StudentReflectionEditor extends StatefulWidget {
  const StudentReflectionEditor({
    super.key,
    required this.report,
    required this.onSave,
    this.disabled = false,
  });
  final StudentReflection report;
  final Future<void> Function(String?, Map<String, String?>) onSave;
  final bool disabled;
  @override
  State<StudentReflectionEditor> createState() =>
      _StudentReflectionEditorState();
}

class _StudentReflectionEditorState extends State<StudentReflectionEditor> {
  final _answers = <String, TextEditingController>{};
  String? _variant;
  late List<StudentField> _fields;
  @override
  void initState() {
    super.initState();
    _restore();
  }

  void _clear() {
    for (final c in _answers.values) {
      c.dispose();
    }
    _answers.clear();
  }

  void _restore() {
    _clear();
    _variant = widget.report.variant;
    _fields = widget.report.fields;
    for (final field in _fields) {
      _answers[field.id] = TextEditingController(
        text: widget.report.answers[field.id] ?? '',
      );
    }
  }

  @override
  void didUpdateWidget(covariant StudentReflectionEditor oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.report.booking != widget.report.booking ||
        oldWidget.report.template.ref != widget.report.template.ref ||
        oldWidget.report.revision != widget.report.revision) {
      _restore();
    }
  }

  Future<void> _choose(String? variant) async {
    if (widget.disabled || variant == _variant) return;
    if (_variant != null || _answers.values.any((c) => c.text.isNotEmpty)) {
      final prompt = widget.report.changeVariant!;
      final accepted = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(prompt.text('title')),
          content: Text(prompt.text('body')),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: Text(prompt.text('cancel')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(prompt.text('confirm')),
            ),
          ],
        ),
      );
      if (!mounted || accepted != true || widget.disabled) return;
    }
    setState(() {
      _clear();
      _variant = variant;
      _fields = widget.report.template.fieldsFor(variant);
      for (final field in _fields) {
        _answers[field.id] = TextEditingController();
      }
    });
  }

  @override
  void dispose() {
    _clear();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final report = widget.report, p = report.presentation;
    final save = studentAction(report.actions, 'save_reflection');
    if (save == null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(p.text('title'), style: Theme.of(context).textTheme.titleLarge),
          if (p.optional('status') != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(p.text('status')),
            ),
          for (final field in report.fields)
            if (report.answers[field.id] case final answer?)
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [Text(field.label), SelectableText(answer)],
                ),
              ),
        ],
      );
    }
    final enabled =
        !widget.disabled && !(report.template.v2 && report.restriction != null);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(p.text('title'), style: Theme.of(context).textTheme.titleLarge),
        for (final key in ['body', 'optional', 'privacy', 'readers', 'storage'])
          if (p.optional(key) != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(p.text(key)),
            ),
        if (report.restriction != null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 10),
            child: Text(report.restriction!),
          ),
        if (report.template.v2) ...[
          const SizedBox(height: 16),
          InputDecorator(
            decoration: InputDecoration(
              labelText: p.text('variant_label'),
              helperText: p.text('variant_help'),
              helperMaxLines: 3,
            ),
            child: DropdownButton<String>(
              key: ValueKey('variant:${report.booking}:$_variant'),
              value: _variant,
              isExpanded: true,
              items: [
                DropdownMenuItem<String>(
                  value: null,
                  child: Text(
                    p.text('optional'),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                for (final variant in report.template.variants)
                  DropdownMenuItem(
                    value: variant.id,
                    child: Text(variant.label),
                  ),
              ],
              onChanged: enabled ? _choose : null,
            ),
          ),
        ],
        for (final field in _fields)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: field.access == 'editable'
                ? TextField(
                    key: ValueKey('reflection:${field.id}'),
                    controller: _answers[field.id],
                    enabled: enabled,
                    minLines: 2,
                    maxLines: 5,
                    autocorrect: false,
                    enableSuggestions: false,
                    decoration: InputDecoration(
                      labelText: field.label,
                      helperText: field.help,
                      helperMaxLines: 4,
                      hintText: p.optional('placeholder'),
                    ),
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(field.label),
                      Text(report.answers[field.id] ?? ''),
                    ],
                  ),
          ),
        if (p.optional('status') != null)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: Text(p.text('status'), semanticsLabel: p.text('status')),
          ),
        if (save != null)
          Padding(
            padding: const EdgeInsets.only(top: 16),
            child: FilledButton(
              onPressed: enabled
                  ? () => widget.onSave(_variant, {
                      for (final field in _fields.where(
                        (f) => f.access == 'editable',
                      ))
                        field.id: _answers[field.id]!.text,
                    })
                  : null,
              child: Text(save.label),
            ),
          ),
      ],
    );
  }
}
