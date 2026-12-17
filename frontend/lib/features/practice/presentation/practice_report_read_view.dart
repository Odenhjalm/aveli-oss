import 'package:flutter/material.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';

class PracticeReportReadView extends StatelessWidget {
  const PracticeReportReadView({super.key, required this.content});
  final PracticeReportContent content;
  @override
  Widget build(BuildContext context) {
    final p = content.presentation;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(p.text('title'), style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        Text(p.text('body')),
        for (final key in ['optional', 'privacy', 'readers', 'storage'])
          if (p.optional(key) case final text?) ...[
            const SizedBox(height: 8),
            Text(text),
          ],
        if (content.variantLabel case final label?) ...[
          const SizedBox(height: 20),
          Text(label, style: Theme.of(context).textTheme.titleMedium),
        ],
        if (content.restricted case final text?) ...[
          const SizedBox(height: 12),
          Text(text),
        ],
        for (final field in content.fields)
          Padding(
            padding: const EdgeInsets.only(top: 18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  field.label,
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                if (field.help case final help?)
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(help),
                  ),
                if (field.valuePresentation ?? field.value case final value?)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      value,
                      key: ValueKey('practice-field-${field.id}'),
                    ),
                  ),
              ],
            ),
          ),
      ],
    );
  }
}
