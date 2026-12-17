import 'dart:ui' as ui;

import 'package:flutter/gestures.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/widgets.dart';

const _paperGuideColor = Color(0x14000000);
const _paperGuideStrokeWidth = 1.0;
const _paperGuideTolerance = 0.0001;

class LessonPaperRuling extends SingleChildRenderObjectWidget {
  const LessonPaperRuling({
    super.key,
    required this.rowHeight,
    required super.child,
  }) : assert(rowHeight > 0);

  final double rowHeight;

  @override
  RenderLessonPaperRuling createRenderObject(BuildContext context) =>
      RenderLessonPaperRuling(rowHeight: rowHeight);

  @override
  void updateRenderObject(
    BuildContext context,
    RenderLessonPaperRuling renderObject,
  ) {
    renderObject.rowHeight = rowHeight;
  }
}

class LessonPaperRulingGeometry {
  LessonPaperRulingGeometry({
    required List<double> textBaselines,
    required List<double> fillerBaselines,
    required List<Rect> textBands,
  }) : textBaselines = List.unmodifiable(textBaselines),
       fillerBaselines = List.unmodifiable(fillerBaselines),
       guideBaselines = List.unmodifiable(
         [...textBaselines, ...fillerBaselines]..sort(),
       ),
       textBands = List.unmodifiable(textBands);

  final List<double> textBaselines;
  final List<double> fillerBaselines;
  final List<double> guideBaselines;
  final List<Rect> textBands;
}

class RenderLessonPaperRuling extends RenderProxyBox {
  RenderLessonPaperRuling({required double rowHeight})
    : assert(rowHeight > 0 && rowHeight.isFinite),
      _rowHeight = rowHeight;

  double _rowHeight;

  double get rowHeight => _rowHeight;
  set rowHeight(double value) {
    assert(value > 0 && value.isFinite);
    if (_rowHeight == value) return;
    _rowHeight = value;
    markNeedsPaint();
  }

  LessonPaperRulingGeometry get geometry => _collectGeometry();

  List<double> get guideBaselines => geometry.guideBaselines;

  LessonPaperRulingGeometry _collectGeometry() {
    final anchors = <double>[];
    final bands = <Rect>[];

    void addBand(Rect transformed) {
      if (transformed.top.isFinite && transformed.bottom.isFinite) {
        bands.add(transformed);
      }
    }

    void protect(RenderBox box, Rect rect) =>
        addBand(MatrixUtils.transformRect(box.getTransformTo(this), rect));

    void visit(RenderObject object) {
      if (object is RenderOffstage && object.offstage) return;
      if (object is RenderLessonPaperRuling) {
        if (object.hasSize) protect(object, object.paintBounds);
        return;
      }
      if (object is RenderLessonPaperParagraph) {
        if (!object.hasSize) return;
        final transform = object.getTransformTo(this);
        for (final line in object._lineMetrics) {
          addBand(
            MatrixUtils.transformRect(
              transform,
              Rect.fromLTRB(
                0,
                line.baseline - line.ascent,
                object.size.width,
                line.baseline + line.descent,
              ),
            ),
          );
          if (object.paintGuides) {
            final y = MatrixUtils.transformPoint(
              transform,
              Offset(0, line.baseline),
            ).dy;
            if (y.isFinite && y >= 0 && y <= size.height) anchors.add(y);
          }
        }
        return;
      }
      if (object is RenderParagraph) {
        if (object.hasSize) protect(object, object.paintBounds);
        return;
      }
      object.visitChildren(visit);
    }

    if (child != null) visit(child!);
    anchors.sort();
    final actual = <double>[];
    for (final anchor in anchors) {
      if (actual.isEmpty || anchor - actual.last > _paperGuideTolerance) {
        actual.add(anchor);
      }
    }
    bands.sort((a, b) => a.top.compareTo(b.top));
    final protectedBands = <Rect>[];
    for (final band in bands) {
      if (protectedBands.isEmpty || band.top > protectedBands.last.bottom) {
        protectedBands.add(band);
      } else {
        protectedBands[protectedBands.length - 1] = protectedBands.last
            .expandToInclude(band);
      }
    }

    final candidates = <double>[];
    const halfStroke = _paperGuideStrokeWidth / 2;
    void addCandidate(double y) {
      if (y >= halfStroke && y <= size.height - halfStroke) {
        candidates.add(y);
      }
    }

    if (actual.isNotEmpty) {
      final first = actual.first;
      for (var n = (first / rowHeight).floor(); n >= 1; n--) {
        addCandidate(first - n * rowHeight);
      }
      for (var index = 1; index < actual.length; index++) {
        final previous = actual[index - 1];
        final limit = actual[index] - rowHeight + _paperGuideTolerance;
        for (var n = 1; previous + n * rowHeight <= limit; n++) {
          addCandidate(previous + n * rowHeight);
        }
      }
    }
    final last = actual.isEmpty ? 0.0 : actual.last;
    for (var n = 1; last + n * rowHeight <= size.height - halfStroke; n++) {
      addCandidate(last + n * rowHeight);
    }

    final fillers = <double>[];
    var bandIndex = 0;
    for (final y in candidates) {
      while (bandIndex < protectedBands.length &&
          protectedBands[bandIndex].bottom <
              y - halfStroke - _paperGuideTolerance) {
        bandIndex++;
      }
      if (bandIndex < protectedBands.length &&
          protectedBands[bandIndex].top <=
              y + halfStroke + _paperGuideTolerance) {
        continue;
      }
      fillers.add(y);
    }
    return LessonPaperRulingGeometry(
      textBaselines: actual,
      fillerBaselines: fillers,
      textBands: bands,
    );
  }

  @override
  void paint(PaintingContext context, Offset offset) {
    final paint = Paint()
      ..color = _paperGuideColor
      ..strokeWidth = _paperGuideStrokeWidth;
    for (final baseline in geometry.guideBaselines) {
      final y = offset.dy + baseline;
      context.canvas.drawLine(
        Offset(offset.dx, y),
        Offset(offset.dx + size.width, y),
        paint,
      );
    }
    super.paint(context, offset);
  }
}

class LessonPaperParagraph extends LeafRenderObjectWidget {
  const LessonPaperParagraph({
    super.key,
    required this.text,
    required this.textScaler,
    required this.textDirection,
    required this.strutStyle,
    this.locale,
    this.paintGuides = true,
    this.softWrap = true,
  });

  final TextSpan text;
  final TextScaler textScaler;
  final TextDirection textDirection;
  final StrutStyle strutStyle;
  final Locale? locale;
  final bool paintGuides;
  final bool softWrap;

  @override
  RenderLessonPaperParagraph createRenderObject(BuildContext context) =>
      RenderLessonPaperParagraph(
        text: text,
        textScaler: textScaler,
        textDirection: textDirection,
        strutStyle: strutStyle,
        locale: locale,
        paintGuides: paintGuides,
        softWrap: softWrap,
      );

  @override
  void updateRenderObject(
    BuildContext context,
    RenderLessonPaperParagraph renderObject,
  ) {
    renderObject.update(
      text: text,
      textScaler: textScaler,
      textDirection: textDirection,
      strutStyle: strutStyle,
      locale: locale,
      paintGuides: paintGuides,
      softWrap: softWrap,
    );
  }
}

class RenderLessonPaperParagraph extends RenderBox
    with RelayoutWhenSystemFontsChangeMixin {
  RenderLessonPaperParagraph({
    required TextSpan text,
    required TextScaler textScaler,
    required TextDirection textDirection,
    required StrutStyle strutStyle,
    Locale? locale,
    bool paintGuides = true,
    bool softWrap = true,
  }) : _painter = TextPainter(
         text: text,
         textScaler: textScaler,
         textDirection: textDirection,
         strutStyle: strutStyle,
         locale: locale,
         textHeightBehavior: _heightBehavior,
       ),
       _paintGuides = paintGuides,
       _softWrap = softWrap;

  static const _heightBehavior = TextHeightBehavior(
    applyHeightToFirstAscent: true,
    applyHeightToLastDescent: true,
    leadingDistribution: TextLeadingDistribution.even,
  );
  final TextPainter _painter;
  bool _paintGuides;
  bool _softWrap;
  List<ui.LineMetrics> _lineMetrics = const [];
  List<SemanticsNode> _semanticChildren = [];

  TextSpan get text => _painter.text! as TextSpan;
  TextScaler get textScaler => _painter.textScaler;
  TextDirection get textDirection => _painter.textDirection!;
  StrutStyle get strutStyle => _painter.strutStyle!;
  bool get paintGuides => _paintGuides;

  RenderLessonPaperRuling? get _rulingAncestor {
    RenderObject? ancestor = parent;
    while (ancestor != null) {
      if (ancestor is RenderLessonPaperRuling) return ancestor;
      ancestor = ancestor.parent;
    }
    return null;
  }

  List<ui.LineMetrics> get lineMetrics => List.unmodifiable(_lineMetrics);
  List<double> get guideBaselines => _paintGuides
      ? List.unmodifiable(_lineMetrics.map((line) => line.baseline))
      : const [];

  List<ui.TextBox> getBoxesForSelection(TextSelection selection) =>
      _painter.getBoxesForSelection(selection);

  TextPosition getPositionForOffset(Offset offset) =>
      _painter.getPositionForOffset(offset);

  void update({
    required TextSpan text,
    required TextScaler textScaler,
    required TextDirection textDirection,
    required StrutStyle strutStyle,
    required Locale? locale,
    required bool paintGuides,
    required bool softWrap,
  }) {
    if (this.text == text &&
        this.textScaler == textScaler &&
        this.textDirection == textDirection &&
        this.strutStyle == strutStyle &&
        _painter.locale == locale &&
        _paintGuides == paintGuides &&
        _softWrap == softWrap) {
      return;
    }
    _painter
      ..text = text
      ..textScaler = textScaler
      ..textDirection = textDirection
      ..strutStyle = strutStyle
      ..locale = locale;
    _paintGuides = paintGuides;
    _softWrap = softWrap;
    markNeedsLayout();
    markNeedsSemanticsUpdate();
  }

  @override
  void systemFontsDidChange() {
    super.systemFontsDidChange();
    _painter.markNeedsLayout();
    markNeedsSemanticsUpdate();
  }

  TextPainter _measurementPainter() => TextPainter(
    text: text,
    textScaler: textScaler,
    textDirection: textDirection,
    strutStyle: strutStyle,
    locale: _painter.locale,
    textHeightBehavior: _heightBehavior,
  );

  void _layout(TextPainter painter, BoxConstraints constraints) {
    painter.layout(
      minWidth: constraints.minWidth,
      maxWidth: _softWrap ? constraints.maxWidth : double.infinity,
    );
  }

  @override
  void performLayout() {
    _layout(_painter, constraints);
    _lineMetrics = _painter.computeLineMetrics();
    size = _sizeFor(_painter, constraints);
    _rulingAncestor?.markNeedsPaint();
  }

  Size _sizeFor(TextPainter painter, BoxConstraints constraints) =>
      constraints.constrain(
        Size(
          constraints.hasBoundedWidth ? constraints.maxWidth : painter.width,
          painter.height,
        ),
      );

  @override
  Size computeDryLayout(BoxConstraints constraints) {
    final painter = _measurementPainter();
    try {
      _layout(painter, constraints);
      return _sizeFor(painter, constraints);
    } finally {
      painter.dispose();
    }
  }

  @override
  double computeDryBaseline(BoxConstraints constraints, TextBaseline baseline) {
    final painter = _measurementPainter();
    try {
      _layout(painter, constraints);
      return _baselineFor(painter, baseline);
    } finally {
      painter.dispose();
    }
  }

  @override
  double computeDistanceToActualBaseline(TextBaseline baseline) =>
      _baselineFor(_painter, baseline);

  double _baselineFor(TextPainter painter, TextBaseline baseline) {
    final lines = painter.computeLineMetrics();
    if (baseline == TextBaseline.alphabetic && lines.isNotEmpty) {
      return lines.first.baseline;
    }
    return painter.computeDistanceToActualBaseline(baseline);
  }

  double _intrinsicWidth({required bool maximum}) {
    final painter = _measurementPainter();
    try {
      painter.layout();
      return maximum ? painter.maxIntrinsicWidth : painter.minIntrinsicWidth;
    } finally {
      painter.dispose();
    }
  }

  @override
  double computeMinIntrinsicWidth(double height) =>
      _intrinsicWidth(maximum: !_softWrap);

  @override
  double computeMaxIntrinsicWidth(double height) =>
      _intrinsicWidth(maximum: true);

  @override
  double computeMinIntrinsicHeight(double width) =>
      computeDryLayout(BoxConstraints(maxWidth: width)).height;

  @override
  double computeMaxIntrinsicHeight(double width) =>
      computeMinIntrinsicHeight(width);

  @override
  void paint(PaintingContext context, Offset offset) {
    if (_paintGuides && _rulingAncestor == null) {
      final paint = Paint()
        ..color = _paperGuideColor
        ..strokeWidth = _paperGuideStrokeWidth;
      for (final line in _lineMetrics) {
        final y = offset.dy + line.baseline;
        context.canvas.drawLine(
          Offset(offset.dx, y),
          Offset(offset.dx + size.width, y),
          paint,
        );
      }
    }
    _painter.paint(context.canvas, offset);
  }

  @override
  bool hitTestSelf(Offset position) => true;

  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) {
    final glyph = _painter.getClosestGlyphForOffset(position);
    if (glyph == null ||
        !glyph.graphemeClusterLayoutBounds.contains(position)) {
      return false;
    }
    final span = text.getSpanForPosition(
      TextPosition(offset: glyph.graphemeClusterCodeUnitRange.start),
    );
    switch (span) {
      case final HitTestTarget target:
        result.add(HitTestEntry(target));
        return true;
      default:
        return false;
    }
  }

  @override
  void describeSemanticsConfiguration(SemanticsConfiguration config) {
    super.describeSemanticsConfiguration(config);
    config.textDirection = textDirection;
    if (text.getSemanticsInformation().any((info) => info.recognizer != null)) {
      config
        ..isSemanticBoundary = true
        ..explicitChildNodes = true;
    } else {
      config.attributedLabel = AttributedString(text.toPlainText());
    }
  }

  @override
  void assembleSemanticsNode(
    SemanticsNode node,
    SemanticsConfiguration config,
    Iterable<SemanticsNode> children,
  ) {
    if (!text.getSemanticsInformation().any(
      (info) => info.recognizer != null,
    )) {
      _semanticChildren = [];
      super.assembleSemanticsNode(node, config, children);
      return;
    }
    final infos = combineSemanticsInfo(text.getSemanticsInformation());
    final nextChildren = <SemanticsNode>[];
    var start = 0;
    for (final info in infos) {
      final boxes = _painter.getBoxesForSelection(
        TextSelection(
          baseOffset: start,
          extentOffset: start + info.text.length,
        ),
      );
      start += info.text.length;
      if (boxes.isEmpty) continue;
      var rect = boxes.first.toRect();
      for (final box in boxes.skip(1)) {
        rect = rect.expandToInclude(box.toRect());
      }
      final index = nextChildren.length;
      late final SemanticsNode child;
      child = index < _semanticChildren.length
          ? _semanticChildren[index]
          : SemanticsNode(
              showOnScreen: () =>
                  showOnScreen(descendant: this, rect: child.rect),
            );
      final childConfig = SemanticsConfiguration()
        ..sortKey = OrdinalSortKey(index.toDouble())
        ..textDirection = boxes.first.direction
        ..attributedLabel = AttributedString(
          info.semanticsLabel ?? info.text,
          attributes: info.stringAttributes,
        );
      final recognizer = info.recognizer;
      if (recognizer is TapGestureRecognizer && recognizer.onTap != null) {
        childConfig
          ..isLink = true
          ..onTap = recognizer.onTap;
      }
      if (node.parentPaintClipRect case final Rect clip) {
        childConfig.isHidden = clip.intersect(rect).isEmpty && !rect.isEmpty;
      }
      child
        ..rect = rect
        ..updateWith(config: childConfig);
      nextChildren.add(child);
    }
    _semanticChildren = nextChildren;
    node.updateWith(config: config, childrenInInversePaintOrder: nextChildren);
  }

  @override
  void clearSemantics() {
    super.clearSemantics();
    _semanticChildren = [];
  }

  @override
  void dispose() {
    _painter.dispose();
    super.dispose();
  }
}
