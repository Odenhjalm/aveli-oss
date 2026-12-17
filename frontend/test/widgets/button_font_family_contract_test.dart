import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/theme/light_theme.dart';


void main() {
  testWidgets('every button label under the house theme uses the house font', (
    tester,
  ) async {
    const labels = <String, Widget Function(Widget)>{
      'text': _text,
      'filled': _filled,
      'outlined': _outlined,
      'elevated': _elevated,
    };
    await tester.pumpWidget(
      MaterialApp(
        theme: buildLightTheme(),
        home: Scaffold(
          body: Column(
            children: [
              for (final entry in labels.entries)
                entry.value(Text('${entry.key}-label')),
            ],
          ),
        ),
      ),
    );

    for (final name in labels.keys) {
      final style = tester
          .renderObject<RenderParagraph>(find.text('$name-label'))
          .text
          .style;
      expect(style?.fontFamily, 'NotoSans', reason: '$name button label');
      expect(style?.fontFamilyFallback, [
        'NotoSansSymbols2',
      ], reason: '$name button label');
    }
  });
}

Widget _text(Widget child) => TextButton(onPressed: () {}, child: child);

Widget _filled(Widget child) => FilledButton(onPressed: () {}, child: child);

Widget _outlined(Widget child) =>
    OutlinedButton(onPressed: () {}, child: child);

Widget _elevated(Widget child) =>
    ElevatedButton(onPressed: () {}, child: child);
