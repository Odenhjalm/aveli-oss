import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:uuid/uuid.dart';

import '../data/teacher_session_repository.dart';
import 'session_category_field.dart';

class SellerSessionEditor extends StatefulWidget {
  const SellerSessionEditor({
    super.key,
    required this.basis,
    required this.families,
    required this.categories,
    required this.texts,
    required this.save,
    this.existing,
  });

  final String basis;
  final List<SellerFamily> families;
  final Iterable<String> categories;
  final Map<String, String> texts;
  final SellerSessionOffer? existing;
  final Future<String?> Function(Map<String, dynamic>) save;

  @override
  State<SellerSessionEditor> createState() => _SellerSessionEditorState();
}

class _SellerSessionEditorState extends State<SellerSessionEditor> {
  final title = TextEditingController();
  final notice = TextEditingController(text: '1');
  final lengths = <(TextEditingController, TextEditingController)>[];
  final attempts = <String, String>{};
  String? familyId, categoryName, error;
  bool saving = false;

  String text(String key) => widget.texts[key] ?? '';

  @override
  void initState() {
    super.initState();
    final offer = widget.existing;
    title.text = offer?.title ?? '';
    familyId =
        offer?.familyId ??
        (widget.families.length == 1 ? widget.families.single.familyId : null);
    categoryName = offer?.categoryName;
    if (offer == null) {
      lengths.add((TextEditingController(text: '60'), TextEditingController()));
    } else {
      final minutes = offer.noticeMinutes;
      notice.text = minutes % 60 == 0
          ? (minutes ~/ 60).toString()
          : (minutes / 60).toString().replaceAll('.', ',');
      for (final variant in offer.variants) {
        lengths.add((
          TextEditingController(text: variant.durationMinutes.toString()),
          TextEditingController(text: (variant.priceOre ~/ 100).toString()),
        ));
      }
    }
  }

  @override
  void dispose() {
    title.dispose();
    notice.dispose();
    for (final pair in lengths) {
      pair.$1.dispose();
      pair.$2.dispose();
    }
    super.dispose();
  }

  Future<void> save() async {
    if (saving) return;
    final hours = double.tryParse(notice.text.trim().replaceAll(',', '.'));
    if (hours == null ||
        !hours.isFinite ||
        hours < 1 ||
        hours * 60 > 59999 ||
        (hours * 60 - (hours * 60).round()).abs() > 0.000001) {
      setState(() => error = text('scheduling.validation_notice'));
      return;
    }
    if (widget.basis == 'pro' &&
        (familyId == null ||
            !widget.families.any((f) => f.familyId == familyId))) {
      setState(() => error = text('scheduling.family_required'));
      return;
    }
    final variants = <Map<String, int>>[];
    if (title.text.trim().isEmpty || lengths.isEmpty) {
      setState(() => error = text('scheduling.validation'));
      return;
    }
    for (final pair in lengths) {
      final minutes = int.tryParse(pair.$1.text.trim());
      final kronor = int.tryParse(pair.$2.text.trim());
      if (minutes == null ||
          minutes < 15 ||
          minutes > 180 ||
          minutes % 5 != 0 ||
          kronor == null ||
          kronor < 200 ||
          kronor > 20000) {
        setState(() => error = text('scheduling.validation'));
        return;
      }
      if (variants.any((v) => v['duration_minutes'] == minutes)) {
        setState(() => error = text('scheduling.duplicate_length'));
        return;
      }
      variants.add({'duration_minutes': minutes, 'price_ore': kronor * 100});
    }
    variants.sort(
      (a, b) => a['duration_minutes']!.compareTo(b['duration_minutes']!),
    );
    final offer = widget.existing;
    final body = <String, dynamic>{
      'title': title.text.trim(),
      'notice_minutes': (hours * 60).round(),
      'variants': variants,
      if (offer != null) 'expected_revision_id': offer.revisionId,
      if (familyId != null) 'family_id': familyId,
      if (offer?.categoryId != null)
        'category_id': offer!.categoryId
      else if (categoryName?.isNotEmpty == true)
        'category_name': categoryName,
    };
    final key = jsonEncode(body);
    body['request_id'] = attempts.putIfAbsent(key, () => const Uuid().v4());
    setState(() {
      saving = true;
      error = null;
    });
    String? message;
    try {
      message = await widget.save(body);
    } catch (_) {
      message = text('scheduling.failed');
    }
    if (!mounted) return;
    if (message == null) {
      Navigator.of(context).pop(true);
    } else {
      setState(() {
        saving = false;
        error = message;
      });
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !saving,
    child: AlertDialog(
      title: Text(
        text(widget.existing == null ? 'scheduling.create' : 'scheduling.edit'),
      ),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (widget.existing != null)
                Text(
                  widget.existing!.familyTitle ??
                      widget.existing!.categoryName ??
                      '',
                )
              else if (widget.basis == 'teacher')
                IgnorePointer(
                  ignoring: saving,
                  child: SessionCategoryField(
                    names: widget.categories,
                    onChanged: (v) => categoryName = v.trim(),
                  ),
                )
              else
                DropdownButtonFormField<String>(
                  key: const Key('offer-family'),
                  initialValue: familyId,
                  decoration: InputDecoration(labelText: text('field.family')),
                  items: [
                    for (final family in widget.families)
                      DropdownMenuItem(
                        value: family.familyId,
                        child: Text(family.title),
                      ),
                  ],
                  onChanged: saving
                      ? null
                      : (v) => setState(() => familyId = v),
                ),
              TextField(
                key: const Key('offer-title'),
                controller: title,
                enabled: !saving,
                decoration: InputDecoration(labelText: text('field.title')),
              ),
              for (final (index, pair) in lengths.indexed)
                Row(
                  key: ObjectKey(pair.$1),
                  children: [
                    Expanded(
                      child: TextField(
                        key: Key(
                          index == 0 ? 'offer-minutes' : 'offer-minutes-$index',
                        ),
                        controller: pair.$1,
                        enabled: !saving,
                        keyboardType: TextInputType.number,
                        decoration: InputDecoration(
                          labelText: text('field.minutes'),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        key: Key(
                          index == 0 ? 'offer-price' : 'offer-price-$index',
                        ),
                        controller: pair.$2,
                        enabled: !saving,
                        keyboardType: TextInputType.number,
                        decoration: InputDecoration(
                          labelText: text('field.price'),
                        ),
                      ),
                    ),
                    if (lengths.length > 1)
                      IconButton(
                        tooltip: text('scheduling.remove_length'),
                        onPressed: saving
                            ? null
                            : () {
                                setState(() => lengths.remove(pair));
                                pair.$1.dispose();
                                pair.$2.dispose();
                              },
                        icon: const Icon(Icons.remove_circle_outline),
                      ),
                  ],
                ),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  key: const Key('offer-add-length'),
                  onPressed: saving || lengths.length >= 34
                      ? null
                      : () {
                          setState(
                            () => lengths.add((
                              TextEditingController(),
                              TextEditingController(),
                            )),
                          );
                        },
                  icon: const Icon(Icons.add),
                  label: Text(text('scheduling.add_length')),
                ),
              ),
              TextField(
                key: const Key('offer-notice'),
                controller: notice,
                enabled: !saving,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                decoration: InputDecoration(
                  labelText: text('scheduling.notice'),
                  helperText: text('scheduling.notice_help'),
                  helperMaxLines: 2,
                ),
              ),
              if (error != null)
                Semantics(
                  liveRegion: true,
                  child: Text(
                    error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: saving ? null : () => Navigator.pop(context),
          child: Text(text('scheduling.cancel')),
        ),
        FilledButton(
          key: const Key('offer-submit'),
          onPressed: saving ? null : save,
          child: Text(text(saving ? 'scheduling.saving' : 'scheduling.save')),
        ),
      ],
    ),
  );
}
