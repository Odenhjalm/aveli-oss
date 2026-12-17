import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Video processing web bridge diagnostics', () {
    test('surfaces module, prewarm, and hidden-video timing', () {
      final source = File(
        'web/aveli_livekit_background_blur.js',
      ).readAsStringSync();
      final effectsDriver = File(
        'lib/shared/media/processing/livekit_video_effects_driver_web.dart',
      ).readAsStringSync();

      expect(source, contains('moduleDiagnostics(route.url)'));
      expect(source, contains('lastCreateDiagnostics'));
      expect(source, contains('lastCreateDiagnostics.failureStage = stage'));
      expect(source, contains('effect_start_timeout'));
      expect(effectsDriver, contains('VideoEffectsObservationReasons.values'));
      expect(
        effectsDriver,
        contains('videoEffectsObservationInputGeneration(rawTrack)'),
      );
      expect(source, contains('hiddenVideoReadyDurationMs'));
      expect(source, contains('processorInitDurationMs'));
      expect(source, contains('moduleWasAlreadyLoaded'));
      expect(source, contains('prewarmModule'));
      expect(source, contains('lastPrewarmDiagnostics'));
      expect(source, isNot(contains('scheduleModulePrewarm')));
      expect(source, isNot(contains('warmup')));

      expect(effectsDriver, contains('bridge_prewarm_state'));
      expect(effectsDriver, contains('bridge_prewarm_duration_ms'));
      expect(effectsDriver, contains('bridge_module_load_duration_ms'));
      expect(effectsDriver, contains('bridge_hidden_video_ready_duration_ms'));
      expect(effectsDriver, contains('bridge_processor_init_duration_ms'));
      expect(effectsDriver, contains('bridge_canvas_fallback_used'));
    });
  });
}
