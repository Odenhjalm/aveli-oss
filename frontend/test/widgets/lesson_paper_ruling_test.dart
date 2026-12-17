import 'dart:ui' as ui;

import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/editor/document/lesson_paper_paragraph.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'dart:typed_data';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/lesson_paper_test_helpers.dart';

const _swedish = 'ÅÄÖ åäö j g p q y';

Widget _harness(Widget child, {double systemScale = 1}) => MaterialApp(
  theme: buildLightTheme(),
  home: MediaQuery(
    data: MediaQueryData(textScaler: TextScaler.linear(systemScale)),
    child: Scaffold(backgroundColor: Colors.white, body: child),
  ),
);

Widget _paper(LessonDocument document, {int percent = 100}) =>
    LessonPageRenderer(
      document: document,
      readingMode: LessonDocumentReadingMode.paper,
      paperScalePercent: percent,
    );

LessonPaperParagraph _paragraph(
  String text, {
  bool guides = true,
  Color color = Colors.black,
}) => LessonPaperParagraph(
  text: TextSpan(
    text: text,
    style: TextStyle(
      fontFamily: 'NotoSans',
      fontSize: 32,
      height: 1.5,
      color: color,
    ),
  ),
  textScaler: TextScaler.noScaling,
  textDirection: TextDirection.ltr,
  strutStyle: const StrutStyle(
    fontFamily: 'NotoSans',
    fontSize: 32,
    height: 1.5,
  ),
  paintGuides: guides,
);

class _Pixels {
  const _Pixels(this.width, this.height, this.bytes, this.origin);

  final int width;
  final int height;
  final ByteData bytes;
  final Offset origin;

  int channel(int x, int y, [int channel = 0]) =>
      bytes.getUint8((y * width + x) * 4 + channel);

  int darkestNear(Offset global) {
    final x = (global.dx - origin.dx).round();
    final y = (global.dy - origin.dy).round();
    expect(x, inInclusiveRange(0, width - 1));
    expect(y, inInclusiveRange(1, height - 2));
    return [
      for (var delta = -1; delta <= 1; delta++) channel(x, y + delta),
    ].reduce((a, b) => a < b ? a : b);
  }
}

Future<_Pixels> _capture(WidgetTester tester, GlobalKey key) async {
  final boundary =
      key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  final origin = boundary.localToGlobal(Offset.zero);
  return (await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: 1);
    try {
      final bytes = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      return _Pixels(image.width, image.height, bytes, origin);
    } finally {
      image.dispose();
    }
  }))!;
}

void _view(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void _expectRule(_Pixels pixels, Offset point, {String? reason}) => expect(
  pixels.darkestNear(point),
  inInclusiveRange(230, 253),
  reason: reason,
);

void main() {
  testWidgets(
    'short rows, paragraph gaps and list indents have continuous rules',
    (tester) async {
      _view(tester, const Size(600, 850));
      final capture = GlobalKey();
      const first = 'Kort ÅÄÖ';
      const second = 'Nästa åäö j g p q y';
      const item = 'Listans korta rad';
      await tester.pumpWidget(
        _harness(
          RepaintBoundary(
            key: capture,
            child: SingleChildScrollView(
              child: _paper(
                const LessonDocument(
                  blocks: [
                    LessonParagraphBlock(children: [LessonTextRun(first)]),
                    LessonParagraphBlock(children: [LessonTextRun(second)]),
                    LessonListBlock.ordered(
                      start: 98,
                      items: [
                        LessonListItem(children: [LessonTextRun(item)]),
                        LessonListItem(
                          children: [LessonTextRun('Ytterligare')],
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      final layer = tester.renderObject<RenderLessonPaperRuling>(
        find.byType(LessonPaperRuling),
      );
      final firstRender = tester.renderObject<RenderLessonPaperParagraph>(
        lessonTextFinder(first),
      );
      final secondRender = tester.renderObject<RenderLessonPaperParagraph>(
        lessonTextFinder(second),
      );
      final itemRender = tester.renderObject<RenderLessonPaperParagraph>(
        lessonTextFinder(item),
      );
      final pixels = await _capture(tester, capture);
      final origin = layer.localToGlobal(Offset.zero);
      final firstBaseline = firstRender
          .localToGlobal(Offset(0, firstRender.lineMetrics.single.baseline))
          .dy;
      final textEnd = firstRender
          .getBoxesForSelection(
            const TextSelection(baseOffset: 0, extentOffset: first.length),
          )
          .last
          .right;
      for (var x = textEnd + 4; x < layer.size.width - 2; x += 3) {
        _expectRule(pixels, Offset(origin.dx + x, firstBaseline));
      }
      final blankRules = layer.geometry.fillerBaselines.where((y) {
        final globalY = origin.dy + y;
        return globalY >
                firstRender.localToGlobal(Offset.zero).dy +
                    firstRender.size.height &&
            globalY < secondRender.localToGlobal(Offset.zero).dy;
      }).toList();
      expect(
        blankRules,
        isNotEmpty,
        reason: 'the empty paragraph row is ruled',
      );
      for (final y in blankRules) {
        for (var x = 2.0; x < layer.size.width - 2; x += 3) {
          _expectRule(pixels, origin + Offset(x, y));
        }
      }
      final itemOrigin = itemRender.localToGlobal(Offset.zero);
      expect(itemOrigin.dx, greaterThan(origin.dx + 5));
      final listY = itemOrigin.dy + itemRender.lineMetrics.single.baseline;
      _expectRule(
        pixels,
        Offset(itemOrigin.dx - 3, listY),
        reason: 'the gap between list marker and body is also ruled',
      );
      _expectRule(pixels, Offset(origin.dx + layer.size.width - 3, listY));
    },
  );

  testWidgets(
    'rules remain behind actual glyph ink without rectangular cutouts',
    (tester) async {
      _view(tester, const Size(600, 200));
      final capture = GlobalKey();
      Future<_Pixels> render({required bool ruled}) async {
        final text = _paragraph(
          _swedish,
          guides: false,
          color: const Color(0xFFFF0000),
        );
        await tester.pumpWidget(
          _harness(
            RepaintBoundary(
              key: capture,
              child: ColoredBox(
                color: Colors.white,
                child: SizedBox(
                  width: 580,
                  child: ruled
                      ? LessonPaperRuling(
                          rowHeight: 48,
                          child: _paragraph(
                            _swedish,
                            color: const Color(0xFFFF0000),
                          ),
                        )
                      : text,
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        return _capture(tester, capture);
      }

      final reference = await render(ruled: false);
      final ruled = await render(ruled: true);
      final paragraph = tester.renderObject<RenderLessonPaperParagraph>(
        find.byType(LessonPaperParagraph),
      );
      final y = paragraph.lineMetrics.single.baseline.round();
      var opaqueInkPixels = 0;
      var backgroundPixels = 0;
      for (var row = y - 1; row <= y + 1; row++) {
        for (var x = 0; x < reference.width; x++) {
          if (reference.channel(x, row, 1) < 8) {
            opaqueInkPixels++;
            expect(
              ruled.channel(x, row),
              greaterThanOrEqualTo(254),
              reason: 'a guide must not darken opaque red glyph ink',
            );
          } else if (reference.channel(x, row, 1) == 255 &&
              ruled.channel(x, row) < 254) {
            backgroundPixels++;
          }
        }
      }
      expect(opaqueInkPixels, greaterThan(10));
      expect(backgroundPixels, greaterThan(200));
      for (final match in RegExp(' ').allMatches(_swedish)) {
        final box = paragraph
            .getBoxesForSelection(
              TextSelection(baseOffset: match.start, extentOffset: match.end),
            )
            .single;
        _expectRule(
          ruled,
          paragraph.localToGlobal(
            Offset((box.left + box.right) / 2, y.toDouble()),
          ),
        );
      }
    },
  );

  testWidgets(
    'heading ascenders and descenders receive no extra filler rules',
    (tester) async {
      _view(tester, const Size(900, 1200));
      final capture = GlobalKey();
      await tester.pumpWidget(
        _harness(
          RepaintBoundary(
            key: capture,
            child: SingleChildScrollView(
              child: _paper(
                LessonDocument(
                  blocks: [
                    for (var level = 1; level <= 6; level++) ...[
                      LessonHeadingBlock(
                        level: level,
                        children: [LessonTextRun('$_swedish Rubrik $level')],
                      ),
                      LessonParagraphBlock(
                        children: [LessonTextRun('Brödtext $level')],
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final layer = tester.renderObject<RenderLessonPaperRuling>(
        find.byType(LessonPaperRuling),
      );
      final pixels = await _capture(tester, capture);
      final origin = layer.localToGlobal(Offset.zero);
      for (var level = 1; level <= 6; level++) {
        final heading = tester.renderObject<RenderLessonPaperParagraph>(
          lessonTextFinder('$_swedish Rubrik $level'),
        );
        final top = heading.localToGlobal(Offset.zero, ancestor: layer).dy;
        for (final line in heading.lineMetrics) {
          final baseline = top + line.baseline;
          expect(
            line.left + line.width,
            lessThan(layer.size.width - 8),
            reason: 'the sampled column must be beyond heading glyphs',
          );
          expect(
            layer.geometry.textBaselines,
            contains(closeTo(baseline, 0.001)),
          );
          for (final filler in layer.geometry.fillerBaselines) {
            expect(
              filler < baseline - line.ascent - 0.5 ||
                  filler > baseline + line.descent + 0.5,
              isTrue,
              reason: 'no extra rule crosses heading $level',
            );
          }
          for (
            var y = (baseline - line.ascent + 2).ceil();
            y < baseline + line.descent - 2;
            y++
          ) {
            if ((y - baseline).abs() <= 2) continue;
            final sample = origin + Offset(layer.size.width - 3, y.toDouble());
            expect(
              pixels.channel(
                (sample.dx - pixels.origin.dx).round(),
                (sample.dy - pixels.origin.dy).round(),
              ),
              255,
              reason: 'heading $level has no visible extra line at $y',
            );
          }
        }
      }
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'ordinary text blocks are protected from blank-row filler rules',
    (tester) async {
      _view(tester, const Size(600, 600));
      final capture = GlobalKey();
      const ordinaryKey = ValueKey('ordinary-text');
      await tester.pumpWidget(
        _harness(
          RepaintBoundary(
            key: capture,
            child: ColoredBox(
              color: Colors.white,
              child: LessonPaperRuling(
                rowHeight: 48,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    _paragraph('Första raden'),
                    const SizedBox(height: 48),
                    const Text(
                      'ÅÄÖ En mediarubrik',
                      key: ordinaryKey,
                      style: TextStyle(fontSize: 32, height: 2),
                    ),
                    const SizedBox(height: 96),
                    _paragraph('Sista raden'),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final layer = tester.renderObject<RenderLessonPaperRuling>(
        find.byType(LessonPaperRuling),
      );
      final ordinary = tester.renderObject<RenderParagraph>(
        find.descendant(
          of: find.byKey(ordinaryKey),
          matching: find.byType(RichText),
        ),
      );
      final top = ordinary.localToGlobal(Offset.zero, ancestor: layer).dy;
      for (final filler in layer.geometry.fillerBaselines) {
        expect(
          filler < top - 0.5 || filler > top + ordinary.size.height + 0.5,
          isTrue,
        );
      }
      final pixels = await _capture(tester, capture);
      final origin = layer.localToGlobal(Offset.zero);
      for (var y = top.ceil() + 2; y < top + ordinary.size.height - 2; y++) {
        expect(pixels.darkestNear(origin + Offset(590, y.toDouble())), 255);
      }
      expect(layer.geometry.fillerBaselines, isNotEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'shared rules follow long-page baselines after resizing and scaling',
    (tester) async {
      _view(tester, const Size(390, 700));
      final capture = GlobalKey();
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      final longText = List.filled(
        100,
        '$_swedish. Jag går på bryggan.',
      ).join(' ');
      final document = LessonDocument(
        blocks: [
          LessonParagraphBlock(children: [LessonTextRun(longText)]),
          const LessonParagraphBlock(
            children: [
              LessonTextRun('Fet ÅÄÖ ', marks: [LessonInlineMark.bold]),
              LessonTextRun(
                'kursiv åäö j g p q y',
                marks: [LessonInlineMark.italic],
              ),
            ],
          ),
          const LessonParagraphBlock(
            children: [LessonTextRun('Sista korta raden')],
          ),
        ],
      );
      for (final (width, percent, systemScale) in [
        (390.0, 100, 1.0),
        (320.0, 25, 1.0),
        (390.0, 150, 1.5),
        (1440.0, 200, 2.0),
        (320.0, 200, 2.0),
      ]) {
        if (scroll.hasClients) scroll.jumpTo(0);
        tester.view.physicalSize = Size(width, 700);
        await tester.pumpWidget(
          _harness(
            RepaintBoundary(
              key: capture,
              child: SingleChildScrollView(
                controller: scroll,
                child: _paper(document, percent: percent),
              ),
            ),
            systemScale: systemScale,
          ),
        );
        await tester.pumpAndSettle();
        final layer = tester.renderObject<RenderLessonPaperRuling>(
          find.byType(LessonPaperRuling),
        );
        final body = tester.renderObject<RenderLessonPaperParagraph>(
          lessonTextFinder(longText),
        );
        expect(body.lineMetrics.length, greaterThan(20));
        for (final paragraph
            in tester.renderObjectList<RenderLessonPaperParagraph>(
              find.byType(LessonPaperParagraph),
            )) {
          final top = paragraph.localToGlobal(Offset.zero, ancestor: layer).dy;
          for (final baseline in paragraph.guideBaselines) {
            expect(
              layer.geometry.textBaselines,
              contains(closeTo(top + baseline, 0.001)),
              reason: 'app=$percent system=$systemScale width=$width',
            );
          }
        }
        final count = body.lineMetrics.length;
        for (final index in [0, count ~/ 2, count - 1]) {
          final globalY =
              body.localToGlobal(Offset.zero).dy +
              body.lineMetrics[index].baseline;
          scroll.jumpTo(
            (globalY + scroll.offset - 250).clamp(
              0,
              scroll.position.maxScrollExtent,
            ),
          );
          await tester.pumpAndSettle();
          final pixels = await _capture(tester, capture);
          final point = layer.localToGlobal(
            Offset(
              layer.size.width - 2,
              body.localToGlobal(Offset.zero, ancestor: layer).dy +
                  body.lineMetrics[index].baseline,
            ),
          );
          _expectRule(
            pixels,
            point,
            reason:
                'actual line $index/$count app=$percent system=$systemScale width=$width',
          );
        }
        expect(tester.takeException(), isNull);
      }
    },
  );

  testWidgets('a standalone paper paragraph retains its baseline rule', (
    tester,
  ) async {
    _view(tester, const Size(600, 200));
    final capture = GlobalKey();
    await tester.pumpWidget(
      _harness(
        RepaintBoundary(
          key: capture,
          child: ColoredBox(color: Colors.white, child: _paragraph(_swedish)),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(LessonPaperRuling), findsNothing);
    final paragraph = tester.renderObject<RenderLessonPaperParagraph>(
      find.byType(LessonPaperParagraph),
    );
    _expectRule(
      await _capture(tester, capture),
      paragraph.localToGlobal(
        Offset(580, paragraph.lineMetrics.single.baseline),
      ),
    );
  });

  testWidgets(
    'shared rules preserve the single faint stroke without doubling it',
    (tester) async {
      _view(tester, const Size(600, 200));
      final capture = GlobalKey();
      Future<_Pixels> render(bool shared) async {
        final paragraph = _paragraph('Kort rad');
        await tester.pumpWidget(
          _harness(
            RepaintBoundary(
              key: capture,
              child: ColoredBox(
                color: Colors.white,
                child: shared
                    ? LessonPaperRuling(rowHeight: 48, child: paragraph)
                    : paragraph,
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        return _capture(tester, capture);
      }

      final local = await render(false);
      final shared = await render(true);
      expect(shared.width, local.width);
      expect(shared.height, local.height);
      for (var y = 0; y < local.height; y++) {
        for (var x = 300; x < local.width - 2; x += 11) {
          expect(
            shared.channel(x, y),
            local.channel(x, y),
            reason: 'one shared stroke has the exact original faint opacity',
          );
        }
      }
    },
  );
}
