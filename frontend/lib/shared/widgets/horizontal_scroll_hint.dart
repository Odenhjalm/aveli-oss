import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

class HorizontalScrollHint extends StatefulWidget {
  const HorizontalScrollHint({
    super.key,
    required this.child,
    this.arrowSize = 90,
    this.overlayWidth = 64,
    this.fadeColor,
    this.arrowColor,
  }) : assert(arrowSize > 0),
       assert(overlayWidth > 0);

  final Widget child;

  final double arrowSize;

  final double overlayWidth;

  final Color? fadeColor;

  final Color? arrowColor;

  static const Key forwardGlyphKey = ValueKey<String>(
    'horizontal-scroll-hint-glyph-forward',
  );
  static const Key backwardGlyphKey = ValueKey<String>(
    'horizontal-scroll-hint-glyph-backward',
  );

  static const Key forwardKey = ValueKey<String>(
    'horizontal-scroll-hint-forward',
  );
  static const Key backwardKey = ValueKey<String>(
    'horizontal-scroll-hint-backward',
  );

  static const double restingOpacity = 0.5;
  static const double _pulseMinOpacity = 0.3;
  static const double _pulseMaxOpacity = 0.7;
  static const double _pulseTravel = 6;
  static const Duration _pulseStartDelay = Duration(milliseconds: 1400);
  static const Duration _pulseHalfCycle = Duration(milliseconds: 1100);

  static const double _edgeTolerance = 2;

  @override
  State<HorizontalScrollHint> createState() => _HorizontalScrollHintState();
}

class _HorizontalScrollHintState extends State<HorizontalScrollHint>
    with SingleTickerProviderStateMixin {
  late final AnimationController _pulseController;
  late final Animation<double> _pulseOpacity;
  late final Animation<double> _pulseOffset;
  Timer? _pulseStartTimer;
  bool _canScrollForward = false;
  bool _canScrollBackward = false;

  @override
  void initState() {
    super.initState();
    _pulseController = AnimationController(
      vsync: this,
      duration: HorizontalScrollHint._pulseHalfCycle,
    );
    final curve = CurvedAnimation(
      parent: _pulseController,
      curve: Curves.easeInOut,
    );
    _pulseOpacity = Tween<double>(
      begin: HorizontalScrollHint._pulseMinOpacity,
      end: HorizontalScrollHint._pulseMaxOpacity,
    ).animate(curve);
    _pulseOffset = Tween<double>(
      begin: 0,
      end: HorizontalScrollHint._pulseTravel,
    ).animate(curve);
  }

  @override
  void dispose() {
    _pulseStartTimer?.cancel();
    _pulseController.dispose();
    super.dispose();
  }

  bool get _hasVisibleArrow => _canScrollForward || _canScrollBackward;

  double get _effectiveOverlayWidth {
    const iconPadding = 8.0;
    const safetyMargin = 12.0;
    return math.max(
      widget.overlayWidth,
      widget.arrowSize + iconPadding + safetyMargin,
    );
  }

  bool _handleMetrics(ScrollMetrics metrics) {
    if (metrics.axis != Axis.horizontal || !metrics.hasContentDimensions) {
      return false;
    }
    final canScrollForward =
        metrics.pixels <
        metrics.maxScrollExtent - HorizontalScrollHint._edgeTolerance;
    final canScrollBackward =
        metrics.pixels >
        metrics.minScrollExtent + HorizontalScrollHint._edgeTolerance;
    if (canScrollForward == _canScrollForward &&
        canScrollBackward == _canScrollBackward) {
      return false;
    }
    if (!mounted) {
      return false;
    }
    setState(() {
      _canScrollForward = canScrollForward;
      _canScrollBackward = canScrollBackward;
    });
    _syncPulse();
    return false;
  }

  bool _pulseAllowed() {
    if (!EffectsPolicyController.isFull) {
      return false;
    }
    final mediaQuery = MediaQuery.maybeOf(context);
    if (mediaQuery?.disableAnimations == true ||
        mediaQuery?.accessibleNavigation == true) {
      return false;
    }
    return true;
  }

  void _syncPulse() {
    if (!_hasVisibleArrow || !_pulseAllowed()) {
      _pulseStartTimer?.cancel();
      _pulseStartTimer = null;
      if (_pulseController.isAnimating || _pulseController.value != 0) {
        _pulseController
          ..stop()
          ..value = 0;
      }
      return;
    }
    if (_pulseController.isAnimating || _pulseStartTimer?.isActive == true) {
      return;
    }
    _pulseStartTimer = Timer(HorizontalScrollHint._pulseStartDelay, () {
      _pulseStartTimer = null;
      if (!mounted || !_hasVisibleArrow || !_pulseAllowed()) {
        return;
      }
      if (!_pulseController.isAnimating) {
        _pulseController
          ..value = 0.5
          ..repeat(reverse: true);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final fadeColor =
        widget.fadeColor ??
        Colors.white.withValues(
          alpha: theme.brightness == Brightness.dark ? 0.17 : 0.28,
        );
    final arrowColor = widget.arrowColor ?? Colors.white;

    return NotificationListener<ScrollMetricsNotification>(
      onNotification: (notification) {
        if (notification.depth != 0) {
          return false;
        }
        return _handleMetrics(notification.metrics);
      },
      child: NotificationListener<ScrollNotification>(
        onNotification: (notification) {
          if (notification.depth != 0) {
            return false;
          }
          return _handleMetrics(notification.metrics);
        },
        child: Stack(
          clipBehavior: Clip.none,
          children: [
            widget.child,
            if (_canScrollBackward)
              Positioned(
                left: 0,
                top: 0,
                bottom: 0,
                width: _effectiveOverlayWidth,
                child: _EdgeHint(
                  key: HorizontalScrollHint.backwardKey,
                  direction: AxisDirection.left,
                  arrowSize: widget.arrowSize,
                  fadeColor: fadeColor,
                  arrowColor: arrowColor,
                  pulseOpacity: _pulseOpacity,
                  pulseOffset: _pulseOffset,
                ),
              ),
            if (_canScrollForward)
              Positioned(
                right: 0,
                top: 0,
                bottom: 0,
                width: _effectiveOverlayWidth,
                child: _EdgeHint(
                  key: HorizontalScrollHint.forwardKey,
                  direction: AxisDirection.right,
                  arrowSize: widget.arrowSize,
                  fadeColor: fadeColor,
                  arrowColor: arrowColor,
                  pulseOpacity: _pulseOpacity,
                  pulseOffset: _pulseOffset,
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _EdgeHint extends StatelessWidget {
  const _EdgeHint({
    super.key,
    required this.direction,
    required this.arrowSize,
    required this.fadeColor,
    required this.arrowColor,
    required this.pulseOpacity,
    required this.pulseOffset,
  });

  final AxisDirection direction;
  final double arrowSize;
  final Color fadeColor;
  final Color arrowColor;
  final Animation<double> pulseOpacity;
  final Animation<double> pulseOffset;

  static const double _glowBlurSigma = 3;
  static const double _bloomBlurSigma = 8;

  static const double _strokeWidth = 4;

  @override
  Widget build(BuildContext context) {
    final forward = direction == AxisDirection.right;
    final icon = SizedBox(
      width: arrowSize,
      height: arrowSize,
      child: CustomPaint(
        key: forward
            ? HorizontalScrollHint.forwardGlyphKey
            : HorizontalScrollHint.backwardGlyphKey,
        painter: _ChevronStrokePainter(
          forward: forward,
          strokeWidth: _strokeWidth,
          coreColor: arrowColor,
          glowColor: kBrandTurquoise.withValues(alpha: 0.85),
          bloomColor: kBrandLilac.withValues(alpha: 0.7),
          glowBlurSigma: _glowBlurSigma,
          bloomBlurSigma: _bloomBlurSigma,
        ),
      ),
    );

    return IgnorePointer(
      child: ExcludeSemantics(
        child: Stack(
          children: [
            DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: forward ? Alignment.centerLeft : Alignment.centerRight,
                  end: forward ? Alignment.centerRight : Alignment.centerLeft,
                  colors: [Colors.transparent, fadeColor],
                ),
              ),
            ),
            Padding(
              padding: EdgeInsets.only(
                right: forward ? 8 : 0,
                left: forward ? 0 : 8,
              ),
              child: Align(
                alignment: forward
                    ? Alignment.centerRight
                    : Alignment.centerLeft,
                child: AnimatedBuilder(
                  animation: pulseOpacity,
                  child: icon,
                  builder: (context, child) {
                    final animating =
                        pulseOpacity.status != AnimationStatus.dismissed;
                    final opacity = animating
                        ? pulseOpacity.value
                        : HorizontalScrollHint.restingOpacity;
                    final travel = animating ? pulseOffset.value : 0.0;
                    return Opacity(
                      opacity: opacity,
                      child: Transform.translate(
                        offset: Offset(forward ? travel : -travel, 0),
                        child: child,
                      ),
                    );
                  },
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ChevronStrokePainter extends CustomPainter {
  const _ChevronStrokePainter({
    required this.forward,
    required this.strokeWidth,
    required this.coreColor,
    required this.glowColor,
    required this.bloomColor,
    required this.glowBlurSigma,
    required this.bloomBlurSigma,
  });

  final bool forward;
  final double strokeWidth;
  final Color coreColor;
  final Color glowColor;
  final Color bloomColor;
  final double glowBlurSigma;
  final double bloomBlurSigma;

  static const double _halfWidthFraction = 0.14;
  static const double _halfHeightFraction = 0.25;

  @override
  void paint(Canvas canvas, Size size) {
    final centerX = size.width / 2;
    final centerY = size.height / 2;
    final halfWidth = size.width * _halfWidthFraction;
    final halfHeight = size.height * _halfHeightFraction;
    final tipX = forward ? centerX + halfWidth : centerX - halfWidth;
    final tailX = forward ? centerX - halfWidth : centerX + halfWidth;

    final path = Path()
      ..moveTo(tailX, centerY - halfHeight)
      ..lineTo(tipX, centerY)
      ..lineTo(tailX, centerY + halfHeight);

    canvas.drawPath(
      path,
      _stroke(bloomColor, strokeWidth * 1.5, bloomBlurSigma),
    );
    canvas.drawPath(path, _stroke(glowColor, strokeWidth * 1.2, glowBlurSigma));
    canvas.drawPath(path, _stroke(coreColor, strokeWidth, null));
  }

  Paint _stroke(Color color, double width, double? blurSigma) {
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = width
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    if (blurSigma != null) {
      paint.maskFilter = MaskFilter.blur(BlurStyle.normal, blurSigma);
    }
    return paint;
  }

  @override
  bool shouldRepaint(covariant _ChevronStrokePainter oldDelegate) {
    return oldDelegate.forward != forward ||
        oldDelegate.strokeWidth != strokeWidth ||
        oldDelegate.coreColor != coreColor ||
        oldDelegate.glowColor != glowColor ||
        oldDelegate.bloomColor != bloomColor ||
        oldDelegate.glowBlurSigma != glowBlurSigma ||
        oldDelegate.bloomBlurSigma != bloomBlurSigma;
  }
}
