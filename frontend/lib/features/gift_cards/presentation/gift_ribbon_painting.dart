import 'package:flutter/material.dart';

@immutable
class GiftRibbonSatin {
  const GiftRibbonSatin({
    required this.sheen,
    required this.light,
    required this.mid,
    required this.deep,
    required this.shade,
  });
  final Color sheen;
  final Color light;
  final Color mid;
  final Color deep;
  final Color shade;

  static const gold = GiftRibbonSatin(
    sheen: Color(0xFFFFF6DA),
    light: Color(0xFFF6DFA2),
    mid: Color(0xFFE2BC6B),
    deep: Color(0xFFBE9040),
    shade: Color(0xFF7C5718),
  );
  static const burgundy = GiftRibbonSatin(
    sheen: Color(0xFFE39AA2),
    light: Color(0xFFC65A69),
    mid: Color(0xFF9E3049),
    deep: Color(0xFF751D36),
    shade: Color(0xFF4A0F22),
  );
}

void paintSatinBand(Canvas canvas, Rect band, GiftRibbonSatin satin) {
  final lengthwise = band.width >= band.height;
  canvas.drawRect(
    band,
    Paint()
      ..shader = LinearGradient(
        begin: lengthwise ? Alignment.topCenter : Alignment.centerLeft,
        end: lengthwise ? Alignment.bottomCenter : Alignment.centerRight,
        colors: [satin.deep, satin.mid, satin.sheen, satin.light, satin.deep],
        stops: const [0, 0.16, 0.40, 0.68, 1],
      ).createShader(band),
  );
  final edge = Paint()
    ..color = satin.shade.withValues(alpha: 0.45)
    ..strokeWidth = 0.8;
  if (lengthwise) {
    canvas.drawLine(band.topLeft, band.topRight, edge);
    canvas.drawLine(band.bottomLeft, band.bottomRight, edge);
  } else {
    canvas.drawLine(band.topLeft, band.bottomLeft, edge);
    canvas.drawLine(band.topRight, band.bottomRight, edge);
  }
}

void paintGiftBow(
  Canvas canvas,
  Offset knot,
  double reach,
  GiftRibbonSatin satin,
) {
  Path loop(double side) => Path()
    ..moveTo(side * 0.08, -0.07)
    ..cubicTo(side * 0.28, -0.66, side * 0.98, -0.70, side * 1.0, -0.22)
    ..cubicTo(side * 1.02, 0.16, side * 0.50, 0.22, side * 0.08, 0.09)
    ..close();
  Path hollow(double side) => Path()
    ..moveTo(side * 0.26, -0.05)
    ..cubicTo(side * 0.42, -0.40, side * 0.80, -0.44, side * 0.83, -0.20)
    ..cubicTo(side * 0.85, 0.02, side * 0.54, 0.07, side * 0.26, 0.02)
    ..close();
  final leftTail = Path()
    ..moveTo(-0.12, 0.02)
    ..quadraticBezierTo(-0.36, 0.46, -0.64, 0.98)
    ..lineTo(-0.45, 0.91)
    ..lineTo(-0.36, 1.10)
    ..quadraticBezierTo(-0.14, 0.54, 0.04, 0.12)
    ..close();
  final rightTail = Path()
    ..moveTo(-0.03, 0.12)
    ..quadraticBezierTo(0.14, 0.52, 0.27, 1.12)
    ..lineTo(0.40, 0.95)
    ..lineTo(0.59, 1.02)
    ..quadraticBezierTo(0.38, 0.46, 0.13, 0.02)
    ..close();
  final knotShape = RRect.fromRectAndRadius(
    Rect.fromCenter(center: const Offset(0, 0.01), width: 0.30, height: 0.36),
    const Radius.circular(0.10),
  );

  canvas.save();
  canvas.translate(knot.dx, knot.dy);
  canvas.scale(reach);

  final outline = Paint()
    ..style = PaintingStyle.stroke
    ..strokeJoin = StrokeJoin.round
    ..strokeWidth = 0.9 / reach
    ..color = satin.shade.withValues(alpha: 0.55);

  final silhouette = Path()
    ..addPath(loop(-1), Offset.zero)
    ..addPath(loop(1), Offset.zero)
    ..addPath(leftTail, Offset.zero)
    ..addPath(rightTail, Offset.zero);
  canvas.drawPath(
    silhouette.shift(const Offset(0.02, 0.07)),
    Paint()
      ..color = const Color(0x40200810)
      ..maskFilter = MaskFilter.blur(BlurStyle.normal, 0.05 * reach),
  );

  for (final tail in [leftTail, rightTail]) {
    canvas.drawPath(
      tail,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [satin.deep, satin.mid, satin.light],
          stops: const [0, 0.45, 1],
        ).createShader(const Rect.fromLTRB(-0.7, 0, 0.7, 1.12)),
    );
    canvas.drawPath(tail, outline);
  }
  final fold = Paint()
    ..style = PaintingStyle.stroke
    ..strokeCap = StrokeCap.round
    ..strokeWidth = 1.1 / reach
    ..color = satin.sheen.withValues(alpha: 0.7);
  canvas.drawPath(
    Path()
      ..moveTo(-0.10, 0.22)
      ..quadraticBezierTo(-0.28, 0.58, -0.47, 0.88),
    fold,
  );
  canvas.drawPath(
    Path()
      ..moveTo(0.11, 0.22)
      ..quadraticBezierTo(0.28, 0.58, 0.39, 0.90),
    fold,
  );

  for (final side in [-1.0, 1.0]) {
    final bounds = Rect.fromLTRB(
      side < 0 ? -1.02 : 0.08,
      -0.70,
      side < 0 ? -0.08 : 1.02,
      0.22,
    );
    canvas.drawPath(
      loop(side),
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [satin.sheen, satin.light, satin.mid, satin.deep],
          stops: const [0, 0.30, 0.68, 1],
        ).createShader(bounds),
    );
    canvas.drawPath(
      hollow(side),
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [satin.shade, satin.deep],
        ).createShader(bounds),
    );
    canvas.drawPath(loop(side), outline);
    final gather = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = 0.8 / reach
      ..color = satin.shade.withValues(alpha: 0.45);
    canvas.drawLine(
      Offset(side * 0.14, -0.05),
      Offset(side * 0.24, -0.19),
      gather,
    );
    canvas.drawLine(
      Offset(side * 0.14, 0.07),
      Offset(side * 0.25, 0.10),
      gather,
    );
  }

  canvas.drawRRect(
    knotShape,
    Paint()
      ..shader = LinearGradient(
        colors: [satin.mid, satin.sheen, satin.mid],
      ).createShader(knotShape.outerRect),
  );
  canvas.drawRRect(knotShape, outline);
  canvas.restore();
}
