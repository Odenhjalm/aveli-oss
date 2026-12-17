import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/editor/document/lesson_paper_paragraph.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/shared/theme/light_theme.dart';

import '../helpers/lesson_paper_test_helpers.dart';

const glyphs = 'ÅÄÖ åäö j g p q y';
final longBody = List.filled(
  80,
  '$glyphs. Jag går på bryggan och läser vidare.',
).join(' ');
final document = LessonDocument(
  blocks: [
    LessonParagraphBlock(children: [LessonTextRun(longBody)]),
    for (var level = 1; level <= 6; level++)
      LessonHeadingBlock(
        level: level,
        children: [LessonTextRun('$glyphs Rubrik $level $glyphs')],
      ),
    const LessonParagraphBlock(
      children: [
        LessonTextRun('Fet ÅÄÖ åäö ', marks: [LessonInlineMark.bold]),
        LessonTextRun('kursiv j g p q y ', marks: [LessonInlineMark.italic]),
        LessonTextRun('understruken', marks: [LessonInlineMark.underline]),
      ],
    ),
    const LessonListBlock.ordered(
      start: 98,
      items: [
        LessonListItem(children: [LessonTextRun('Första ÅÄÖ åäö')]),
        LessonListItem(children: [LessonTextRun('Andra j g p q y')]),
        LessonListItem(children: [LessonTextRun('Tredje ÅÄÖ åäö j g p q y')]),
      ],
    ),
  ],
);

Widget harness({
  required int percent,
  required double systemScale,
  required Widget child,
}) => MaterialApp(
  theme: buildLightTheme(),
  home: MediaQuery(
    data: MediaQueryData(textScaler: TextScaler.linear(systemScale)),
    child: Scaffold(body: child),
  ),
);

void main() {
  for (final width in [320.0, 390.0, 1440.0]) {
    for (final percent in [25, 100, 150, 200]) {
      for (final systemScale in [1.0, 1.5, 2.0]) {
        testWidgets(
          'paper glyph layout width=$width app=$percent system=$systemScale',
          (tester) async {
            tester.view.physicalSize = Size(width, 844);
            tester.view.devicePixelRatio = 1;
            addTearDown(tester.view.resetPhysicalSize);
            addTearDown(tester.view.resetDevicePixelRatio);
            await tester.pumpWidget(
              harness(
                percent: percent,
                systemScale: systemScale,
                child: SingleChildScrollView(
                  child: LessonPageRenderer(
                    document: document,
                    readingMode: LessonDocumentReadingMode.paper,
                    paperScalePercent: percent,
                  ),
                ),
              ),
            );
            await tester.pumpAndSettle();
            expect(tester.takeException(), isNull);
            final bodyFinder = lessonTextFinder(longBody);
            final body = tester.renderObject<RenderLessonPaperParagraph>(
              bodyFinder,
            );
            expect(
              body.textScaler.scale(body.text.style!.fontSize!),
              closeTo(18 * percent / 100 * systemScale, 0.01),
            );
            expect(body.lineMetrics.length, greaterThan(1));
            final renders = tester
                .renderObjectList<RenderLessonPaperParagraph>(
                  find.byType(LessonPaperParagraph),
                )
                .toList();
            expect(renders.length, greaterThanOrEqualTo(10));
            for (final render in renders) {
              final lines = render.lineMetrics;
              expect(lines, isNotEmpty);
              expect(
                lines.first.baseline - lines.first.ascent,
                greaterThanOrEqualTo(-0.51),
              );
              expect(
                lines.last.baseline + lines.last.descent,
                lessThanOrEqualTo(render.size.height + 0.51),
              );
              for (var i = 1; i < lines.length; i++) {
                expect(
                  lines[i].baseline - lines[i].ascent,
                  greaterThanOrEqualTo(
                    lines[i - 1].baseline + lines[i - 1].descent - 0.51,
                  ),
                );
              }
              for (final word in RegExp(
                r'\S+',
              ).allMatches(render.text.toPlainText())) {
                for (final box in render.getBoxesForSelection(
                  TextSelection(baseOffset: word.start, extentOffset: word.end),
                )) {
                  expect(box.top, greaterThanOrEqualTo(-0.1));
                  expect(
                    box.bottom,
                    lessThanOrEqualTo(render.size.height + 0.1),
                  );
                  expect(box.left, greaterThanOrEqualTo(-0.1));
                  expect(box.right, lessThanOrEqualTo(render.size.width + 0.1));
                }
              }
              if (!render.paintGuides) {
                expect(lines.length, 1, reason: 'list marker never wraps');
              }
              final origin = render.localToGlobal(Offset.zero);
              expect(origin.dx, greaterThanOrEqualTo(0));
              expect(
                origin.dx + render.size.width,
                lessThanOrEqualTo(width + 0.1),
              );
            }
          },
        );
      }
    }
  }

  testWidgets(
    'painted guides follow first middle and last baseline through scroll and resize',
    (tester) async {
      tester.view.physicalSize = const Size(390, 700);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final capture = GlobalKey();
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      await tester.pumpWidget(
        harness(
          percent: 100,
          systemScale: 1,
          child: RepaintBoundary(
            key: capture,
            child: SingleChildScrollView(
              controller: scroll,
              child: LessonPageRenderer(
                document: LessonDocument(
                  blocks: [
                    LessonParagraphBlock(children: [LessonTextRun(longBody)]),
                  ],
                ),
                readingMode: LessonDocumentReadingMode.paper,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      for (final width in [390.0, 320.0]) {
        tester.view.physicalSize = Size(width, 700);
        await tester.pumpAndSettle();
        final finder = lessonTextFinder(longBody);
        final render = tester.renderObject<RenderLessonPaperParagraph>(finder);
        final count = render.lineMetrics.length;
        for (final index in [0, count ~/ 2, count - 1]) {
          final target =
              tester.getTopLeft(finder).dy +
              scroll.offset +
              render.lineMetrics[index].baseline -
              250;
          scroll.jumpTo(target.clamp(0, scroll.position.maxScrollExtent));
          await tester.pumpAndSettle();
          final baseline =
              tester.getTopLeft(finder).dy + render.lineMetrics[index].baseline;
          final x = (tester.getTopLeft(finder).dx + render.size.width - 2)
              .floor();
          final boundary =
              capture.currentContext!.findRenderObject()!
                  as RenderRepaintBoundary;
          final boundaryTop = boundary.localToGlobal(Offset.zero).dy;
          final y = (baseline - boundaryTop).round();
          final pixel = await tester.runAsync(() async {
            final image = await boundary.toImage();
            try {
              final bytes = (await image.toByteData(
                format: ui.ImageByteFormat.rawRgba,
              ))!;
              return [
                for (var dy = -1; dy <= 1; dy++)
                  bytes.getUint8(((y + dy) * image.width + x) * 4),
              ].reduce((a, b) => a < b ? a : b);
            } finally {
              image.dispose();
            }
          });
          expect(
            pixel,
            inInclusiveRange(230, 253),
            reason:
                'visible guide at actual baseline $index/$count, width=$width',
          );
        }
        scroll.jumpTo(0);
        await tester.pumpAndSettle();
        expect(scroll.offset, 0);
      }
    },
  );

  testWidgets(
    'paper link retains pointer and screen reader activation after resizing',
    (tester) async {
      final semantics = tester.ensureSemantics();
      final launches = <String>[];
      const link = 'Öppna övningen';
      const url = 'https://example.invalid/ovning';
      for (final percent in [100, 200]) {
        await tester.pumpWidget(
          harness(
            percent: percent,
            systemScale: 1,
            child: LessonPageRenderer(
              document: const LessonDocument(
                blocks: [
                  LessonParagraphBlock(
                    children: [
                      LessonTextRun(link, marks: [LessonLinkMark(url)]),
                    ],
                  ),
                ],
              ),
              readingMode: LessonDocumentReadingMode.paper,
              paperScalePercent: percent,
              onLaunchUrl: launches.add,
            ),
          ),
        );
        await tester.pumpAndSettle();
        final render = tester.renderObject<RenderLessonPaperParagraph>(
          lessonTextFinder(link),
        );
        final box = render
            .getBoxesForSelection(
              const TextSelection(baseOffset: 0, extentOffset: 1),
            )
            .first;
        await tester.tapAt(render.localToGlobal(box.toRect().center));
        await tester.pump();
        expect(launches.length, percent == 100 ? 1 : 3);
        final node = find.semantics.byLabel(link).evaluate().single;
        expect(node.getSemanticsData().hasAction(SemanticsAction.tap), isTrue);
        node.owner!.performAction(node.id, SemanticsAction.tap);
        await tester.pump();
      }
      expect(launches, [url, url, url, url]);
      semantics.dispose();
    },
  );
}
