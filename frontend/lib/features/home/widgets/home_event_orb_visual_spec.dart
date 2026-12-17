import 'dart:math' as math;

import 'package:flutter/animation.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

enum OrbVisualDensityBand { sparse, medium, dense }

class OrbVisualDensity {
  const OrbVisualDensity._(this.band, {this.sparseEventCount = 1});

  factory OrbVisualDensity.sparse({required int eventCount}) {
    return OrbVisualDensity._(
      OrbVisualDensityBand.sparse,
      sparseEventCount: eventCount.clamp(1, 3).toInt(),
    );
  }

  static const medium = OrbVisualDensity._(OrbVisualDensityBand.medium);
  static const dense = OrbVisualDensity._(OrbVisualDensityBand.dense);

  final OrbVisualDensityBand band;
  final int sparseEventCount;
}

class OrbVisualEnvironment {
  const OrbVisualEnvironment({
    required this.effectsPolicy,
    required this.disableAnimations,
  });

  const OrbVisualEnvironment.fullMotion()
    : effectsPolicy = EffectsPolicy.full,
      disableAnimations = false;

  final EffectsPolicy effectsPolicy;
  final bool disableAnimations;
}

class OrbVisualInteraction {
  const OrbVisualInteraction({this.selected = false, this.hovered = false});

  final bool selected;
  final bool hovered;
}

class OrbVisualSpec {
  const OrbVisualSpec({
    required this.core,
    required this.depth,
    required this.aura,
    required this.animation,
    required this.state,
    required this.performance,
  });

  final OrbCoreSpec core;
  final OrbDepthSpec depth;
  final OrbAuraSpec aura;
  final OrbAnimationSpec animation;
  final OrbStateSpec state;
  final OrbPerformanceSpec performance;
}

class OrbCoreSpec {
  const OrbCoreSpec({
    required this.radius,
    required this.baseColor,
    required this.fillColor,
    required this.centerColor,
    required this.edgeColor,
    required this.brightness,
    required this.intensity,
    required this.falloff,
  });

  final double radius;
  final Color baseColor;
  final Color fillColor;
  final Color centerColor;
  final Color edgeColor;
  final double brightness;
  final double intensity;
  final double falloff;
}

class OrbDepthSpec {
  const OrbDepthSpec({
    required this.reflectionOpacity,
    required this.reflectionRadius,
    required this.reflectionWidth,
    required this.reflectionHeight,
    required this.highlightOpacity,
    required this.highlightBlurRadius,
    required this.highlightSpreadRadius,
    required this.depthAlpha,
    required this.glassIntensity,
    required this.glassHighlightOpacity,
    required this.glassRefractionStrength,
  });

  final double reflectionOpacity;
  final double reflectionRadius;
  final double reflectionWidth;
  final double reflectionHeight;
  final double highlightOpacity;
  final double highlightBlurRadius;
  final double highlightSpreadRadius;
  final double depthAlpha;
  final double glassIntensity;
  final double glassHighlightOpacity;
  final double glassRefractionStrength;
}

class OrbAuraSpec {
  const OrbAuraSpec({
    required this.glowRadius,
    required this.glowOpacity,
    required this.glowOuterOpacity,
    required this.spreadRadius,
    required this.spillOpacity,
    required this.spillBlurRadius,
    required this.coreShadowOpacity,
    required this.coreShadowBlurRadius,
    required this.propagationWidth,
    required this.propagationHeight,
  });

  final double glowRadius;
  final double glowOpacity;
  final double glowOuterOpacity;
  final double spreadRadius;
  final double spillOpacity;
  final double spillBlurRadius;
  final double coreShadowOpacity;
  final double coreShadowBlurRadius;
  final double propagationWidth;
  final double propagationHeight;
}

class OrbAnimationSpec {
  const OrbAnimationSpec({
    required this.breathingDuration,
    required this.breathingEnabled,
    required this.rawBreathingPhase,
    required this.phaseOffset,
    required this.resolvedBreathingPhase,
    required this.selectionTransitionDuration,
    required this.selectionTransitionCurve,
    required this.luminanceAmplitude,
    required this.scaleAmplitude,
    required this.glowAmplitude,
    required this.reflectionAmplitude,
    required this.decorativeAnimationEnabled,
  });

  final Duration breathingDuration;
  final bool breathingEnabled;
  final double rawBreathingPhase;
  final double phaseOffset;
  final double resolvedBreathingPhase;
  final Duration selectionTransitionDuration;
  final Curve selectionTransitionCurve;
  final double luminanceAmplitude;
  final double scaleAmplitude;
  final double glowAmplitude;
  final double reflectionAmplitude;
  final bool decorativeAnimationEnabled;
}

class OrbStateSpec {
  const OrbStateSpec({
    required this.opacity,
    required this.selectedScale,
    required this.primaryScale,
    required this.hoverBoost,
    required this.glowBoost,
    required this.isNextEmphasis,
    required this.pastCompletedDimming,
    required this.unavailableDimming,
  });

  final double opacity;
  final double selectedScale;
  final double primaryScale;
  final double hoverBoost;
  final double glowBoost;
  final bool isNextEmphasis;
  final double pastCompletedDimming;
  final double unavailableDimming;
}

class OrbPerformanceSpec {
  const OrbPerformanceSpec({
    required this.blurAllowed,
    required this.shaderAuraAllowed,
    required this.decorativeAnimationAllowed,
  });

  final bool blurAllowed;
  final bool shaderAuraAllowed;
  final bool decorativeAnimationAllowed;
}

class OrbVisualSpecResolver {
  const OrbVisualSpecResolver._();

  static const breathingDuration = Duration(milliseconds: 7000);
  static const double _phaseVariationRange = 0.032;

  static OrbVisualSpec resolve({
    required String styleToken,
    required String state,
    required bool isNext,
    required bool actionEnabled,
    required OrbVisualDensity density,
    required OrbVisualInteraction interaction,
    required double breathingPhase,
    required String phaseSeed,
    required OrbVisualEnvironment environment,
    bool attentionPulseEnabled = false,
  }) {
    final baseColor = _eventColor(styleToken);
    final isPast = state == 'past';
    final isPrimary = isNext || state == 'current';
    final rawBreathingPhase = breathingPhase.clamp(0.0, 1.0).toDouble();
    final phaseOffset = _phaseOffsetFor(phaseSeed);
    final safeEffects = environment.effectsPolicy == EffectsPolicy.safe;
    final breathingEnabled = !environment.disableAnimations && !safeEffects;
    final offsetBreathingPhase = _wrapUnitPhase(
      rawBreathingPhase + phaseOffset,
    );
    final resolvedBreathingPhase = breathingEnabled
        ? _resolveBreathingPhase(offsetBreathingPhase)
        : 0.0;
    final breathingDelta = breathingEnabled
        ? resolvedBreathingPhase - 0.5
        : 0.0;
    final luminanceAmplitude = isPrimary ? 0.18 : 0.12;
    final auraAmplitude = isPrimary ? 0.42 : 0.30;
    final reflectionAmplitude = isPrimary ? 0.18 : 0.12;
    final scaleAmplitude = attentionPulseEnabled ? 0.06 : 0.0;
    final luminanceBoost = 1 + breathingDelta * luminanceAmplitude;
    final auraOpacityBoost = 1 + breathingDelta * auraAmplitude;
    final auraRadiusBoost =
        (isPrimary ? 1.02 : 0.97) *
        (1 + breathingDelta * (isPrimary ? 0.16 : 0.10));
    final reflectionOpacityBoost = 1 + breathingDelta * reflectionAmplitude;
    final reflectionRadiusBoost =
        0.99 * (1 + breathingDelta * (isPrimary ? 0.025 : 0.016));

    final radius = _visualRadiusFor(
      isPast: isPast,
      isPrimary: isPrimary,
      density: density,
    );
    final selectedAuraBoost = interaction.selected ? 1.52 : 1.0;
    final selectedDepthBoost = interaction.selected ? 1.28 : 1.0;
    final hoverAuraBoost = interaction.hovered ? 1.16 : 1.0;
    final primaryBoost = isPrimary ? 1.24 : 1.0;
    final pastAuraDimming = isPast ? 0.35 : 1.0;
    final pastReflectionDimming = isPast ? 0.25 : 1.0;
    final densityAlpha = _densityAlpha(density);
    final glowCap =
        _glowCap(density) *
        primaryBoost *
        selectedAuraBoost *
        hoverAuraBoost *
        (isPrimary ? 1.18 : 1.0);
    final glowRadius = math.min(
      radius *
          _glowScale(density) *
          primaryBoost *
          auraRadiusBoost *
          selectedAuraBoost *
          hoverAuraBoost,
      glowCap,
    );
    final reflectionRadius = math.min(
      radius *
          _reflectionScale(density, isPrimary) *
          reflectionRadiusBoost *
          selectedDepthBoost,
      _reflectionCap(density) * selectedDepthBoost,
    );
    final orbGlowBoost = interaction.selected
        ? 1.46
        : interaction.hovered
        ? 1.18
        : 1.0;
    final glassIntensity = safeEffects
        ? 0.0
        : _glassIntensityFor(
            isPast: isPast,
            isPrimary: isPrimary,
            selected: interaction.selected,
            hovered: interaction.hovered,
            density: density,
          );
    final glassHighlightOpacity = safeEffects
        ? 0.0
        : _glassHighlightOpacityFor(
            isPast: isPast,
            isPrimary: isPrimary,
            selected: interaction.selected,
            hovered: interaction.hovered,
            density: density,
          );
    final glassRefractionStrength = safeEffects
        ? 0.0
        : _glassRefractionStrengthFor(
            isPast: isPast,
            isPrimary: isPrimary,
            selected: interaction.selected,
            hovered: interaction.hovered,
            density: density,
          );
    final densityGlowScale = _densityGlowScale(density);
    final coreShadowBlurRadius =
        (isPrimary ? 18 : 13) * orbGlowBoost * densityGlowScale;
    final coreShadowSpreadRadius =
        (isPrimary ? 5 : 3) * orbGlowBoost * densityGlowScale;
    final centerAlpha = (0.98 + breathingDelta * (isPrimary ? 0.05 : 0.03))
        .clamp(0.94, 1.0)
        .toDouble();
    final fillAlpha = (0.92 + breathingDelta * (isPrimary ? 0.07 : 0.045))
        .clamp(0.86, 0.96)
        .toDouble();
    final edgeAlpha = (0.86 + breathingDelta * (isPrimary ? 0.13 : 0.08))
        .clamp(0.78, 0.93)
        .toDouble();
    final depthFillAlpha = (fillAlpha + glassIntensity * 0.04)
        .clamp(0.86, 0.965)
        .toDouble();
    final depthEdgeAlpha = (edgeAlpha + glassIntensity * 0.08)
        .clamp(0.78, 0.94)
        .toDouble();

    return OrbVisualSpec(
      core: OrbCoreSpec(
        radius: radius,
        baseColor: baseColor,
        fillColor: const Color(0xFFFFFFFF).withValues(alpha: depthFillAlpha),
        centerColor: const Color(0xFFFFFFFF).withValues(alpha: centerAlpha),
        edgeColor: baseColor.withValues(alpha: depthEdgeAlpha),
        brightness: luminanceBoost.clamp(0.91, 1.09).toDouble(),
        intensity: (0.86 * luminanceBoost).clamp(0.76, 0.95).toDouble(),
        falloff: (1 - breathingDelta * 0.025).clamp(0.96, 1.04).toDouble(),
      ),
      depth: OrbDepthSpec(
        reflectionOpacity:
            (0.12 * selectedDepthBoost).clamp(0.0, 0.20).toDouble() *
            reflectionOpacityBoost *
            pastReflectionDimming *
            densityAlpha,
        reflectionRadius: reflectionRadius,
        reflectionWidth: reflectionRadius * 2.2,
        reflectionHeight: reflectionRadius * 0.64,
        highlightOpacity: interaction.selected ? 0.58 : 0.42,
        highlightBlurRadius: interaction.selected ? 7 : 5,
        highlightSpreadRadius: interaction.selected ? 2 : 1,
        depthAlpha: 0.92,
        glassIntensity: glassIntensity,
        glassHighlightOpacity: glassHighlightOpacity,
        glassRefractionStrength: glassRefractionStrength,
      ),
      aura: OrbAuraSpec(
        glowRadius: glowRadius,
        glowOpacity:
            (0.24 * selectedAuraBoost * hoverAuraBoost * auraOpacityBoost)
                .clamp(0.0, 0.42)
                .toDouble() *
            pastAuraDimming *
            densityAlpha,
        glowOuterOpacity:
            (0.09 * selectedAuraBoost * hoverAuraBoost * auraOpacityBoost)
                .clamp(0.0, 0.20)
                .toDouble() *
            pastAuraDimming *
            densityAlpha,
        spreadRadius: coreShadowSpreadRadius,
        spillOpacity:
            (0.11 * selectedAuraBoost * hoverAuraBoost * auraOpacityBoost)
                .clamp(0.0, 0.22)
                .toDouble() *
            pastAuraDimming *
            densityAlpha,
        spillBlurRadius: 14,
        coreShadowOpacity:
            (0.82 *
                    orbGlowBoost *
                    (1 + breathingDelta * (isPrimary ? 0.24 : 0.16)))
                .clamp(0.0, 1.0)
                .toDouble(),
        coreShadowBlurRadius: coreShadowBlurRadius,
        propagationWidth: glowRadius * 1.22,
        propagationHeight: glowRadius * 0.28,
      ),
      animation: OrbAnimationSpec(
        breathingDuration: breathingDuration,
        breathingEnabled: breathingEnabled,
        rawBreathingPhase: rawBreathingPhase,
        phaseOffset: phaseOffset,
        resolvedBreathingPhase: resolvedBreathingPhase,
        selectionTransitionDuration: const Duration(milliseconds: 220),
        selectionTransitionCurve: Curves.easeOutCubic,
        luminanceAmplitude: breathingEnabled ? luminanceAmplitude : 0.0,
        scaleAmplitude: breathingEnabled ? scaleAmplitude : 0.0,
        glowAmplitude: breathingEnabled ? auraAmplitude : 0.0,
        reflectionAmplitude: breathingEnabled ? reflectionAmplitude : 0.0,
        decorativeAnimationEnabled: breathingEnabled,
      ),
      state: OrbStateSpec(
        opacity: isPast ? 0.42 : 1.0,
        selectedScale: interaction.selected ? 1.30 : 1.0,
        primaryScale: 1 + breathingDelta * scaleAmplitude,
        hoverBoost: interaction.hovered ? 1.18 : 1.0,
        glowBoost: orbGlowBoost,
        isNextEmphasis: isNext,
        pastCompletedDimming: isPast ? 0.42 : 1.0,
        unavailableDimming: actionEnabled ? 1.0 : 1.0,
      ),
      performance: OrbPerformanceSpec(
        blurAllowed: !safeEffects,
        shaderAuraAllowed: !safeEffects,
        decorativeAnimationAllowed: breathingEnabled,
      ),
    );
  }

  static double _resolveBreathingPhase(double rawBreathingPhase) {
    return ((math.sin(rawBreathingPhase * math.pi * 2) + 1) / 2)
        .clamp(0.0, 1.0)
        .toDouble();
  }

  static double _phaseOffsetFor(String phaseSeed) {
    final normalizedSeed = phaseSeed.trim();
    if (normalizedSeed.isEmpty) return 0.0;

    var hash = 0;
    for (final codeUnit in normalizedSeed.codeUnits) {
      hash = (hash * 31 + codeUnit) & 0x7fffffff;
    }
    final normalizedHash = (hash % 1000) / 999.0;
    return (normalizedHash - 0.5) * _phaseVariationRange;
  }

  static double _wrapUnitPhase(double phase) {
    final wrapped = phase % 1.0;
    return wrapped < 0 ? wrapped + 1.0 : wrapped;
  }

  static Color _eventColor(String styleToken) {
    switch (styleToken) {
      case 'constellation.purple':
        return kBrandLilac;
      case 'constellation.green':
        return const Color(0xFF49C980);
      case 'constellation.blue':
        return kBrandAzure;
      case 'constellation.turquoise_reserved':
        return kBrandTurquoise;
      default:
        return const Color(0xFFB8BBC8);
    }
  }

  static double _visualRadiusFor({
    required bool isPast,
    required bool isPrimary,
    required OrbVisualDensity density,
  }) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        if (isPast) return 5.5;
        if (isPrimary) {
          return 10.5 + math.min(1.5, density.sparseEventCount / 8);
        }
        return 7.5 + math.min(2.0, density.sparseEventCount / 8);
      case OrbVisualDensityBand.medium:
        if (isPast) return 4.8;
        if (isPrimary) return 9.0;
        return 6.5;
      case OrbVisualDensityBand.dense:
        if (isPast) return 3.8;
        if (isPrimary) return 7.0;
        return 4.5;
    }
  }

  static double _glowScale(OrbVisualDensity density) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 5.8;
      case OrbVisualDensityBand.medium:
        return 4.6;
      case OrbVisualDensityBand.dense:
        return 3.4;
    }
  }

  static double _glowCap(OrbVisualDensity density) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 58;
      case OrbVisualDensityBand.medium:
        return 42;
      case OrbVisualDensityBand.dense:
        return 30;
    }
  }

  static double _reflectionScale(OrbVisualDensity density, bool isPrimary) {
    final primaryBoost = isPrimary ? 1.18 : 1.0;
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 3.9 * primaryBoost;
      case OrbVisualDensityBand.medium:
        return 3.2 * primaryBoost;
      case OrbVisualDensityBand.dense:
        return 2.4 * primaryBoost;
    }
  }

  static double _reflectionCap(OrbVisualDensity density) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 40;
      case OrbVisualDensityBand.medium:
        return 30;
      case OrbVisualDensityBand.dense:
        return 20;
    }
  }

  static double _glassIntensityFor({
    required bool isPast,
    required bool isPrimary,
    required bool selected,
    required bool hovered,
    required OrbVisualDensity density,
  }) {
    var intensity = isPrimary ? 0.10 : 0.075;
    if (selected) intensity += 0.02;
    if (hovered) intensity += 0.012;
    if (isPast) intensity *= 0.55;

    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        break;
      case OrbVisualDensityBand.medium:
        intensity *= 0.88;
        break;
      case OrbVisualDensityBand.dense:
        intensity *= 0.72;
        break;
    }

    return intensity.clamp(0.0, 0.135).toDouble();
  }

  static double _glassHighlightOpacityFor({
    required bool isPast,
    required bool isPrimary,
    required bool selected,
    required bool hovered,
    required OrbVisualDensity density,
  }) {
    var opacity = isPrimary ? 0.034 : 0.024;
    if (selected) opacity += 0.010;
    if (hovered) opacity += 0.006;
    if (isPast) opacity *= 0.50;

    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        break;
      case OrbVisualDensityBand.medium:
        opacity *= 0.86;
        break;
      case OrbVisualDensityBand.dense:
        opacity *= 0.68;
        break;
    }

    return opacity.clamp(0.0, 0.056).toDouble();
  }

  static double _glassRefractionStrengthFor({
    required bool isPast,
    required bool isPrimary,
    required bool selected,
    required bool hovered,
    required OrbVisualDensity density,
  }) {
    var strength = isPrimary ? 0.024 : 0.016;
    if (selected) strength += 0.006;
    if (hovered) strength += 0.004;
    if (isPast) strength *= 0.50;

    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        break;
      case OrbVisualDensityBand.medium:
        strength *= 0.86;
        break;
      case OrbVisualDensityBand.dense:
        strength *= 0.68;
        break;
    }

    return strength.clamp(0.0, 0.038).toDouble();
  }

  static double _densityAlpha(OrbVisualDensity density) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 1.0;
      case OrbVisualDensityBand.medium:
        return 0.82;
      case OrbVisualDensityBand.dense:
        return 0.62;
    }
  }

  static double _densityGlowScale(OrbVisualDensity density) {
    switch (density.band) {
      case OrbVisualDensityBand.sparse:
        return 1.0;
      case OrbVisualDensityBand.medium:
        return 0.76;
      case OrbVisualDensityBand.dense:
        return 0.52;
    }
  }
}
