import 'package:flutter/material.dart';

class ProTermsText extends StatelessWidget {
  const ProTermsText(this.body, {super.key});

  final String body;

  static final _heading = RegExp(r'^(#{1,6})\s+(.*)$');
  static final _row = RegExp(r'^[-*]\s+(.*)$');

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    final blocks = <Widget>[];
    var gap = false;
    for (final raw in body.replaceAll('\r\n', '\n').split('\n')) {
      final line = raw.trimRight();
      if (line.isEmpty) {
        gap = blocks.isNotEmpty;
        continue;
      }
      final heading = _heading.firstMatch(line);
      final row = heading == null ? _row.firstMatch(line) : null;
      if (gap) blocks.add(SizedBox(height: heading == null ? 12 : 20));
      gap = false;
      if (heading != null) {
        blocks.add(
          Semantics(
            header: true,
            child: Text(
              heading.group(2)!,
              style: heading.group(1)!.length == 1
                  ? theme.titleMedium
                  : theme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        );
      } else if (row != null) {
        blocks.add(
          Padding(
            padding: const EdgeInsetsDirectional.only(start: 8, top: 4),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const ExcludeSemantics(child: Text('•')),
                const SizedBox(width: 8),
                Expanded(child: Text(row.group(1)!)),
              ],
            ),
          ),
        );
      } else {
        blocks.add(Text(line));
      }
    }
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: blocks,
      ),
    );
  }
}
