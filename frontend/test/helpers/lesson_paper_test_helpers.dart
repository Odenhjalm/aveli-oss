import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/editor/document/lesson_paper_paragraph.dart';

Finder lessonTextFinder(String text, {bool contains = false}) =>
    find.byWidgetPredicate((widget) {
      final span = switch (widget) {
        LessonPaperParagraph() => widget.text,
        RichText() => widget.text,
        _ => null,
      };
      final plain = span?.toPlainText();
      return plain != null && (contains ? plain.contains(text) : plain == text);
    }, description: 'rendered lesson text: $text');

({InlineSpan text, StrutStyle? strutStyle, TextScaler textScaler})
lessonRenderedText(WidgetTester tester, String text) {
  final widget = tester.widget(lessonTextFinder(text).first);
  return switch (widget) {
    LessonPaperParagraph() => (
      text: widget.text,
      strutStyle: widget.strutStyle,
      textScaler: widget.textScaler,
    ),
    RichText() => (
      text: widget.text,
      strutStyle: widget.strutStyle,
      textScaler: widget.textScaler,
    ),
    _ => throw StateError('Expected rendered lesson text'),
  };
}

double lessonBaselineY(WidgetTester tester, String text) {
  final finder = lessonTextFinder(text).first;
  final render = tester.renderObject<RenderBox>(finder);
  return tester.getTopLeft(finder).dy +
      (render.getDryBaseline(render.constraints, TextBaseline.alphabetic) ?? 0);
}
