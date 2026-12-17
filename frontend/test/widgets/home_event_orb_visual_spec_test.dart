import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/features/home/widgets/home_event_orb_visual_spec.dart';

void main() {
  OrbVisualSpec resolveSpec({
    String styleToken = 'constellation.purple',
    String state = 'upcoming',
    bool isNext = false,
    bool actionEnabled = true,
    OrbVisualDensity? density,
    OrbVisualInteraction interaction = const OrbVisualInteraction(),
    double breathingPhase = 0,
    String phaseSeed = '',
    OrbVisualEnvironment environment = const OrbVisualEnvironment.fullMotion(),
    bool attentionPulseEnabled = false,
  }) {
    return OrbVisualSpecResolver.resolve(
      styleToken: styleToken,
      state: state,
      isNext: isNext,
      actionEnabled: actionEnabled,
      density: density ?? OrbVisualDensity.sparse(eventCount: 1),
      interaction: interaction,
      breathingPhase: breathingPhase,
      phaseSeed: phaseSeed,
      environment: environment,
      attentionPulseEnabled: attentionPulseEnabled,
    );
  }

  test('maps style tokens without category inference', () {
    expect(
      resolveSpec(styleToken: 'constellation.purple').core.baseColor,
      const Color(0xFFB58CFF),
    );
    expect(
      resolveSpec(styleToken: 'constellation.green').core.baseColor,
      const Color(0xFF49C980),
    );
    expect(
      resolveSpec(styleToken: 'constellation.blue').core.baseColor,
      const Color(0xFF7AA8F7),
    );
    expect(
      resolveSpec(
        styleToken: 'constellation.turquoise_reserved',
      ).core.baseColor,
      const Color(0xFF63C7D6),
    );
    expect(
      resolveSpec(styleToken: 'constellation.unsupported').core.baseColor,
      const Color(0xFFB8BBC8),
    );
  });

  test('preserves current projection radius behavior', () {
    expect(
      resolveSpec(
        isNext: true,
        density: OrbVisualDensity.sparse(eventCount: 1),
      ).core.radius,
      closeTo(10.625, 0.001),
    );
    expect(
      resolveSpec(density: OrbVisualDensity.sparse(eventCount: 3)).core.radius,
      closeTo(7.875, 0.001),
    );
    expect(
      resolveSpec(state: 'past', density: OrbVisualDensity.medium).core.radius,
      closeTo(4.8, 0.001),
    );
    expect(
      resolveSpec(
        state: 'current',
        density: OrbVisualDensity.dense,
      ).core.radius,
      closeTo(7.0, 0.001),
    );
  });

  test('handles selected, hovered, and is_next as visual state only', () {
    final normalSpec = resolveSpec();
    final selectedSpec = resolveSpec(
      interaction: const OrbVisualInteraction(selected: true),
    );
    final hoveredSpec = resolveSpec(
      interaction: const OrbVisualInteraction(hovered: true),
    );
    final nextSpec = resolveSpec(isNext: true, breathingPhase: 0.25);

    expect(selectedSpec.state.selectedScale, closeTo(1.30, 0.001));
    expect(
      selectedSpec.aura.glowOpacity,
      greaterThan(normalSpec.aura.glowOpacity),
    );
    expect(hoveredSpec.state.hoverBoost, closeTo(1.18, 0.001));
    expect(nextSpec.state.isNextEmphasis, isTrue);
    expect(nextSpec.core.brightness, greaterThan(normalSpec.core.brightness));
  });

  test('resolves raw breathing phase using living-energy interpretation', () {
    final lowSpec = resolveSpec(isNext: true, breathingPhase: 0.75);
    final middleSpec = resolveSpec(isNext: true, breathingPhase: 0.5);
    final highSpec = resolveSpec(isNext: true, breathingPhase: 0.25);

    expect(lowSpec.animation.rawBreathingPhase, closeTo(0.75, 0.001));
    expect(lowSpec.animation.resolvedBreathingPhase, closeTo(0.0, 0.001));

    expect(middleSpec.animation.resolvedBreathingPhase, closeTo(0.5, 0.001));
    expect(middleSpec.core.brightness, closeTo(1.0, 0.001));

    expect(highSpec.animation.rawBreathingPhase, closeTo(0.25, 0.001));
    expect(highSpec.animation.resolvedBreathingPhase, closeTo(1.0, 0.001));
    expect(highSpec.core.brightness, greaterThan(middleSpec.core.brightness));
    expect(middleSpec.core.brightness, greaterThan(lowSpec.core.brightness));
  });

  test('uses the approved 7000ms living-energy breathing duration', () {
    final spec = resolveSpec();

    expect(
      OrbVisualSpecResolver.breathingDuration,
      const Duration(milliseconds: 7000),
    );
    expect(
      spec.animation.breathingDuration,
      const Duration(milliseconds: 7000),
    );
  });

  test(
    'attention pulse adds subtle scale without changing default breathing',
    () {
      final defaultSpec = resolveSpec(breathingPhase: 0.25);
      final lowPulse = resolveSpec(
        breathingPhase: 0.75,
        attentionPulseEnabled: true,
      );
      final highPulse = resolveSpec(
        breathingPhase: 0.25,
        attentionPulseEnabled: true,
      );

      expect(defaultSpec.animation.scaleAmplitude, 0.0);
      expect(defaultSpec.state.primaryScale, 1.0);
      expect(lowPulse.animation.scaleAmplitude, closeTo(0.06, 0.001));
      expect(lowPulse.state.primaryScale, closeTo(0.97, 0.001));
      expect(highPulse.animation.scaleAmplitude, closeTo(0.06, 0.001));
      expect(highPulse.state.primaryScale, closeTo(1.03, 0.001));
    },
  );

  test('living breathing favors luminance aura and reflection over scale', () {
    final lowSpec = resolveSpec(isNext: true, breathingPhase: 0.75);
    final highSpec = resolveSpec(isNext: true, breathingPhase: 0.25);

    expect(highSpec.animation.luminanceAmplitude, closeTo(0.18, 0.001));
    expect(highSpec.animation.glowAmplitude, closeTo(0.42, 0.001));
    expect(highSpec.animation.reflectionAmplitude, greaterThan(0.0));
    expect(highSpec.animation.scaleAmplitude, 0.0);
    expect(
      highSpec.animation.luminanceAmplitude,
      greaterThan(highSpec.animation.scaleAmplitude),
    );
    expect(
      highSpec.animation.glowAmplitude,
      greaterThan(highSpec.animation.scaleAmplitude),
    );
    expect(
      highSpec.animation.reflectionAmplitude,
      greaterThan(highSpec.animation.scaleAmplitude),
    );

    expect(highSpec.state.primaryScale, closeTo(1.0, 0.001));
    expect(highSpec.core.brightness, greaterThan(lowSpec.core.brightness));
    expect(lowSpec.core.brightness, closeTo(0.91, 0.001));
    expect(highSpec.core.brightness, closeTo(1.09, 0.001));
    expect(highSpec.core.intensity, greaterThan(lowSpec.core.intensity));
    expect(highSpec.aura.glowOpacity, greaterThan(lowSpec.aura.glowOpacity));
    expect(lowSpec.aura.glowOpacity, closeTo(0.1896, 0.001));
    expect(highSpec.aura.glowOpacity, closeTo(0.2904, 0.001));
    expect(lowSpec.aura.glowRadius, closeTo(71.7078, 0.001));
    expect(highSpec.aura.glowRadius, closeTo(84.1788, 0.001));
    expect(
      highSpec.aura.coreShadowOpacity,
      greaterThan(lowSpec.aura.coreShadowOpacity),
    );
    expect(lowSpec.aura.coreShadowOpacity, closeTo(0.7216, 0.001));
    expect(highSpec.aura.coreShadowOpacity, closeTo(0.9184, 0.001));
    expect(
      highSpec.depth.reflectionOpacity,
      greaterThan(lowSpec.depth.reflectionOpacity),
    );
    expect(lowSpec.depth.reflectionOpacity, closeTo(0.1092, 0.001));
    expect(highSpec.depth.reflectionOpacity, closeTo(0.1308, 0.001));
    expect(lowSpec.depth.reflectionRadius, closeTo(40.0, 0.001));
    expect(highSpec.depth.reflectionRadius, closeTo(40.0, 0.001));
    expect(
      highSpec.depth.glassHighlightOpacity,
      closeTo(lowSpec.depth.glassHighlightOpacity, 0.001),
    );
    expect(
      highSpec.depth.glassRefractionStrength,
      closeTo(lowSpec.depth.glassRefractionStrength, 0.001),
    );
  });

  test('phase variation is deterministic and microscopic', () {
    final firstSpec = resolveSpec(
      breathingPhase: 0.25,
      phaseSeed: 'event-alpha',
    );
    final repeatSpec = resolveSpec(
      breathingPhase: 0.25,
      phaseSeed: 'event-alpha',
    );
    final differentSpec = resolveSpec(
      breathingPhase: 0.25,
      phaseSeed: 'event-beta',
    );

    expect(
      firstSpec.animation.phaseOffset,
      closeTo(repeatSpec.animation.phaseOffset, 0.000001),
    );
    expect(firstSpec.animation.phaseOffset.abs(), lessThanOrEqualTo(0.0161));
    expect(
      differentSpec.animation.phaseOffset.abs(),
      lessThanOrEqualTo(0.0161),
    );
    expect(
      differentSpec.animation.phaseOffset,
      isNot(closeTo(firstSpec.animation.phaseOffset, 0.000001)),
    );
    expect(firstSpec.animation.rawBreathingPhase, closeTo(0.25, 0.001));
  });

  test(
    'exposes renderer-consumed shadow and reflection values in the spec',
    () {
      final normalSpec = resolveSpec();
      final selectedSpec = resolveSpec(
        interaction: const OrbVisualInteraction(selected: true),
      );
      final nextSpec = resolveSpec(isNext: true);

      expect(normalSpec.aura.coreShadowOpacity, closeTo(0.82, 0.001));
      expect(normalSpec.aura.coreShadowBlurRadius, closeTo(13.0, 0.001));
      expect(normalSpec.aura.spreadRadius, closeTo(3.0, 0.001));
      expect(normalSpec.depth.highlightOpacity, closeTo(0.42, 0.001));
      expect(normalSpec.depth.highlightBlurRadius, closeTo(5.0, 0.001));
      expect(normalSpec.depth.highlightSpreadRadius, closeTo(1.0, 0.001));
      expect(
        normalSpec.depth.reflectionWidth,
        closeTo(normalSpec.depth.reflectionRadius * 2.2, 0.001),
      );
      expect(
        normalSpec.depth.reflectionHeight,
        closeTo(normalSpec.depth.reflectionRadius * 0.64, 0.001),
      );

      expect(selectedSpec.aura.coreShadowOpacity, closeTo(1.0, 0.001));
      expect(selectedSpec.depth.highlightOpacity, closeTo(0.58, 0.001));
      expect(selectedSpec.depth.highlightBlurRadius, closeTo(7.0, 0.001));
      expect(selectedSpec.depth.highlightSpreadRadius, closeTo(2.0, 0.001));
      expect(nextSpec.aura.coreShadowBlurRadius, closeTo(18.0, 0.001));
      expect(nextSpec.aura.spreadRadius, closeTo(5.0, 0.001));
    },
  );

  test('activates premium glass depth in full effects only', () {
    final normalSpec = resolveSpec();
    final nextSpec = resolveSpec(isNext: true);
    final emphasizedSpec = resolveSpec(
      isNext: true,
      interaction: const OrbVisualInteraction(selected: true, hovered: true),
    );
    final denseSpec = resolveSpec(density: OrbVisualDensity.dense);
    final reducedMotionSpec = resolveSpec(
      environment: const OrbVisualEnvironment(
        effectsPolicy: EffectsPolicy.full,
        disableAnimations: true,
      ),
    );
    final safeEffectsSpec = resolveSpec(
      environment: const OrbVisualEnvironment(
        effectsPolicy: EffectsPolicy.safe,
        disableAnimations: false,
      ),
    );

    expect(normalSpec.depth.glassIntensity, closeTo(0.075, 0.001));
    expect(nextSpec.depth.glassIntensity, closeTo(0.10, 0.001));
    expect(emphasizedSpec.depth.glassIntensity, closeTo(0.132, 0.001));
    expect(emphasizedSpec.depth.glassIntensity, lessThan(0.14));
    expect(reducedMotionSpec.depth.glassIntensity, closeTo(0.075, 0.001));
    expect(safeEffectsSpec.depth.glassIntensity, 0.0);
    expect(normalSpec.depth.glassHighlightOpacity, closeTo(0.024, 0.001));
    expect(nextSpec.depth.glassHighlightOpacity, closeTo(0.034, 0.001));
    expect(emphasizedSpec.depth.glassHighlightOpacity, closeTo(0.050, 0.001));
    expect(emphasizedSpec.depth.glassHighlightOpacity, lessThan(0.06));
    expect(
      denseSpec.depth.glassHighlightOpacity,
      lessThan(normalSpec.depth.glassHighlightOpacity),
    );
    expect(
      reducedMotionSpec.depth.glassHighlightOpacity,
      closeTo(0.024, 0.001),
    );
    expect(safeEffectsSpec.depth.glassHighlightOpacity, 0.0);
    expect(normalSpec.depth.glassRefractionStrength, closeTo(0.016, 0.001));
    expect(nextSpec.depth.glassRefractionStrength, closeTo(0.024, 0.001));
    expect(emphasizedSpec.depth.glassRefractionStrength, closeTo(0.034, 0.001));
    expect(emphasizedSpec.depth.glassRefractionStrength, lessThan(0.04));
    expect(
      denseSpec.depth.glassRefractionStrength,
      lessThan(normalSpec.depth.glassRefractionStrength),
    );
    expect(
      reducedMotionSpec.depth.glassRefractionStrength,
      closeTo(0.016, 0.001),
    );
    expect(safeEffectsSpec.depth.glassRefractionStrength, 0.0);
  });

  test(
    'does not require category, kind, payload, countdown, or route inputs',
    () {
      final spec = resolveSpec(
        styleToken: 'constellation.unknown',
        state: 'upcoming',
        actionEnabled: false,
      );

      expect(spec.core.baseColor, const Color(0xFFB8BBC8));
      expect(spec.state.unavailableDimming, 1.0);
    },
  );

  test('resolves reduced motion and safe effects before render', () {
    final reducedMotionSpec = resolveSpec(
      isNext: true,
      breathingPhase: 0.25,
      phaseSeed: 'event-alpha',
      attentionPulseEnabled: true,
      environment: const OrbVisualEnvironment(
        effectsPolicy: EffectsPolicy.full,
        disableAnimations: true,
      ),
    );
    final safeEffectsSpec = resolveSpec(
      attentionPulseEnabled: true,
      environment: const OrbVisualEnvironment(
        effectsPolicy: EffectsPolicy.safe,
        disableAnimations: false,
      ),
    );

    expect(reducedMotionSpec.animation.breathingEnabled, isFalse);
    expect(reducedMotionSpec.animation.decorativeAnimationEnabled, isFalse);
    expect(reducedMotionSpec.animation.rawBreathingPhase, closeTo(0.25, 0.001));
    expect(
      reducedMotionSpec.animation.phaseOffset.abs(),
      lessThanOrEqualTo(0.0161),
    );
    expect(reducedMotionSpec.animation.resolvedBreathingPhase, 0.0);
    expect(reducedMotionSpec.animation.luminanceAmplitude, 0.0);
    expect(reducedMotionSpec.animation.scaleAmplitude, 0.0);
    expect(reducedMotionSpec.animation.glowAmplitude, 0.0);
    expect(reducedMotionSpec.animation.reflectionAmplitude, 0.0);
    expect(reducedMotionSpec.state.primaryScale, 1.0);
    expect(safeEffectsSpec.animation.breathingEnabled, isFalse);
    expect(safeEffectsSpec.animation.resolvedBreathingPhase, 0.0);
    expect(safeEffectsSpec.performance.blurAllowed, isFalse);
    expect(safeEffectsSpec.performance.shaderAuraAllowed, isFalse);
    expect(safeEffectsSpec.performance.decorativeAnimationAllowed, isFalse);
    expect(safeEffectsSpec.depth.glassIntensity, 0.0);
    expect(safeEffectsSpec.depth.glassHighlightOpacity, 0.0);
    expect(safeEffectsSpec.depth.glassRefractionStrength, 0.0);
  });
}
