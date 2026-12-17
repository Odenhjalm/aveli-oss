import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';

import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

class GradientButton extends StatelessWidget {
  const GradientButton({
    super.key,
    required this.onPressed,
    required this.child,
    this.onLongPress,
    this.gradient,
    this.padding,
    this.borderRadius,
    this.autofocus = false,
    this.focusNode,
  });

  GradientButton.icon({
    super.key,
    required this.onPressed,
    required Widget icon,
    required Widget label,
    this.onLongPress,
    this.gradient,
    this.padding,
    this.borderRadius,
    this.autofocus = false,
    this.focusNode,
    double spacing = 10,
  }) : child = _IconLabel(icon: icon, label: label, spacing: spacing);

  const GradientButton.tonal({
    super.key,
    required this.onPressed,
    required this.child,
    this.onLongPress,
    this.padding,
    this.borderRadius,
    this.autofocus = false,
    this.focusNode,
    Gradient? gradient,
  }) : gradient = gradient ?? _tonalGradient;

  final VoidCallback? onPressed;
  final VoidCallback? onLongPress;
  final Widget child;
  final Gradient? gradient;
  final EdgeInsetsGeometry? padding;
  final BorderRadius? borderRadius;
  final bool autofocus;
  final FocusNode? focusNode;

  static const LinearGradient _tonalGradient = LinearGradient(
    colors: [Color(0xCC63C7D6), Color(0xCC7AA8F7), Color(0xCCB58CFF)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static const EdgeInsetsGeometry _defaultPadding = EdgeInsets.symmetric(
    horizontal: 18,
    vertical: 14,
  );

  @override
  Widget build(BuildContext context) {
    final BorderRadius radius = borderRadius ?? br16;
    final bool enabled = onPressed != null;
    final Gradient resolvedGradient = _resolveGradient(enabled: enabled);
    final FilledButton button = FilledButton(
      onPressed: onPressed,
      onLongPress: onLongPress,
      autofocus: autofocus,
      focusNode: focusNode,
      style: FilledButton.styleFrom(
        backgroundColor: Colors.transparent,
        disabledBackgroundColor: Colors.transparent,
        surfaceTintColor: Colors.transparent,
        shadowColor: Colors.transparent,
        padding: padding ?? _defaultPadding,
        shape: RoundedRectangleBorder(borderRadius: radius),
      ),
      child: child,
    );

    return Stack(
      clipBehavior: Clip.none,
      alignment: Alignment.center,
      children: [
        Positioned.fill(
          child: IgnorePointer(
            child: _ButtonGradientHalo(
              gradient: resolvedGradient,
              borderRadius: radius,
              enabled: enabled,
            ),
          ),
        ),
        ClipRRect(
          borderRadius: radius,
          child: DecoratedBox(
            decoration: BoxDecoration(
              gradient: resolvedGradient,
              borderRadius: radius,
            ),
            child: Stack(
              fit: StackFit.passthrough,
              children: [
                Positioned.fill(
                  child: IgnorePointer(
                    child: Padding(
                      padding: const EdgeInsets.all(1.5),
                      child: _ButtonGlassOverlay(
                        borderRadius: radius,
                        enabled: enabled,
                      ),
                    ),
                  ),
                ),
                button,
              ],
            ),
          ),
        ),
      ],
    );
  }

  Gradient _resolveGradient({required bool enabled}) {
    final Gradient base = gradient ?? kBrandVibrantGradient;
    if (enabled) return base;
    if (base is LinearGradient) {
      return LinearGradient(
        colors: base.colors
            .map((c) => c.withValues(alpha: 0.35))
            .toList(growable: false),
        begin: base.begin,
        end: base.end,
      );
    }
    return LinearGradient(
      colors: const [
        kBrandTurquoise,
        kBrandLilac,
      ].map((c) => c.withValues(alpha: 0.35)).toList(growable: false),
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
    );
  }
}

class GradientPillButton extends StatelessWidget {
  const GradientPillButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.icon,
  });

  final String label;
  final VoidCallback? onPressed;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final text = Text(
      label,
      textAlign: TextAlign.center,
      style: Theme.of(context).textTheme.titleMedium?.copyWith(
        color: DesignTokens.buttonForegroundColor,
        fontWeight: FontWeight.w700,
      ),
    );
    final radius = BorderRadius.circular(999);
    if (icon == null) {
      return GradientButton(
        onPressed: onPressed,
        borderRadius: radius,
        child: text,
      );
    }
    return GradientButton.icon(
      onPressed: onPressed,
      borderRadius: radius,
      icon: Icon(icon, color: DesignTokens.buttonForegroundColor, size: 20),
      label: text,
    );
  }
}

class _ButtonGradientHalo extends StatelessWidget {
  const _ButtonGradientHalo({
    required this.gradient,
    required this.borderRadius,
    required this.enabled,
  });

  final Gradient gradient;
  final BorderRadius borderRadius;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final double opacity = enabled ? 0.28 : 0.10;

    return Opacity(
      opacity: opacity,
      child: Transform.scale(
        scale: 1.045,
        child: ImageFiltered(
          imageFilter: ImageFilter.blur(sigmaX: 8, sigmaY: 8),
          child: DecoratedBox(
            decoration: BoxDecoration(
              gradient: gradient,
              borderRadius: borderRadius,
            ),
          ),
        ),
      ),
    );
  }
}

class _ButtonGlassOverlay extends StatelessWidget {
  const _ButtonGlassOverlay({
    required this.borderRadius,
    required this.enabled,
  });

  final BorderRadius borderRadius;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final double highlightAlpha = enabled ? 0.24 : 0.08;
    final double midAlpha = enabled ? 0.08 : 0.03;

    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: borderRadius,
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [
            Colors.white.withValues(alpha: highlightAlpha),
            Colors.white.withValues(alpha: midAlpha),
            Colors.white.withValues(alpha: 0),
          ],
          stops: const [0, 0.42, 1],
        ),
      ),
    );
  }
}

class _IconLabel extends StatelessWidget {
  const _IconLabel({
    required this.icon,
    required this.label,
    required this.spacing,
  });

  final Widget icon;
  final Widget label;
  final double spacing;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        icon,
        SizedBox(width: spacing),
        Flexible(child: label),
      ],
    );
  }
}
