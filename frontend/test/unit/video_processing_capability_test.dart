import 'package:flutter/foundation.dart' show TargetPlatform;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/video_processing_runtime_support.dart';

final class _FakeTrack {
  _FakeTrack(this.id);

  final String id;
}

void main() {
  group('VideoProcessingCapabilityDetector', () {
    const detector = VideoProcessingCapabilityDetector();

    test(
      'reports supported platform capability only from verified evidence',
      () {
        final capability = detector.detect(
          VideoProcessingRuntimeEnvironment(
            platform: VideoProcessingPlatform.flutterWeb,
            runtimeEffectsEnabled: true,
            verifiedSupportedModes: const [
              VirtualBackgroundMode.none,
              VirtualBackgroundMode.blur,
            ],
          ),
        );

        expect(capability.platform, VideoProcessingPlatform.flutterWeb);
        expect(capability.supportLevel, VideoProcessingSupportLevel.supported);
        expect(capability.supportsMode(VirtualBackgroundMode.none), true);
        expect(capability.supportsMode(VirtualBackgroundMode.blur), true);
        expect(capability.supportsMode(VirtualBackgroundMode.image), false);
        expect(
          capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
          'video_processing_capability.processor_not_verified',
        );
      },
    );

    test('fails closed on unsupported platforms', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.unsupported,
          runtimeEffectsEnabled: true,
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.image,
          ],
        ),
      );

      expect(capability.supportLevel, VideoProcessingSupportLevel.unsupported);
      expect(capability.supportsMode(VirtualBackgroundMode.image), false);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
        'video_processing_capability.unsupported_platform',
      );
    });

    test('reports experimental capability without production support', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.android,
          runtimeEffectsEnabled: true,
          verifiedExperimentalModes: const [VirtualBackgroundMode.image],
        ),
      );

      final image = capability.capabilityFor(VirtualBackgroundMode.image);

      expect(capability.supportLevel, VideoProcessingSupportLevel.experimental);
      expect(image.supportLevel, VideoProcessingSupportLevel.experimental);
      expect(image.isProductionSupported, false);
      expect(
        image.reasonCode,
        'video_processing_capability.processor_experimental',
      );
    });

    test(
      'remembered failure never overrides current flag or browser gates',
      () {
        for (final scenario in [
          (enabled: false, supported: true, low: false),
          (enabled: true, supported: false, low: false),
          (enabled: true, supported: true, low: true),
        ]) {
          final capability = detector.detect(
            VideoProcessingRuntimeEnvironment(
              platform: VideoProcessingPlatform.flutterWeb,
              runtimeEffectsEnabled: scenario.enabled,
              lowPerformanceDevice: scenario.low,
              runtimeInitializationSucceeded: false,
              runtimeFailureMode: VirtualBackgroundMode.image,
              verifiedSupportedModes: [
                VirtualBackgroundMode.none,
                if (scenario.supported) VirtualBackgroundMode.image,
              ],
            ),
          );
          expect(
            capability.capabilityFor(VirtualBackgroundMode.image).supportLevel,
            isNot(VideoProcessingSupportLevel.failedRuntimeInitialization),
          );
          expect(capability.supportsMode(VirtualBackgroundMode.image), false);
          expect(capability.canAttemptMode(VirtualBackgroundMode.image), false);
        }
      },
    );

    test('explicit retry is distinct from currently working support', () {
      for (final reason in [
        'video_processing_capability.background_image_replacement_image_load_failed',
        'video_processing_capability.background_image_replacement_runtime_failed',
        'video_processing_capability.module_reload_required',
      ]) {
        final capability = detector.detect(
          VideoProcessingRuntimeEnvironment(
            platform: VideoProcessingPlatform.flutterWeb,
            runtimeEffectsEnabled: true,
            runtimeInitializationSucceeded: false,
            runtimeFailureMode: VirtualBackgroundMode.image,
            runtimeFailureReasonCode: reason,
            verifiedSupportedModes: const [
              VirtualBackgroundMode.none,
              VirtualBackgroundMode.blur,
              VirtualBackgroundMode.image,
            ],
          ),
        );
        expect(capability.supportsMode(VirtualBackgroundMode.image), false);
        expect(
          capability.canAttemptMode(VirtualBackgroundMode.image),
          reason != 'video_processing_capability.module_reload_required',
        );
        expect(capability.canAttemptMode(VirtualBackgroundMode.blur), true);
      }
    });

    test('classifies runtime inspection failure', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.ios,
          runtimeEffectsEnabled: true,
          runtimeInitializationSucceeded: false,
          runtimeFailureReasonCode:
              'video_processing_capability.native_probe_failed',
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
          ],
        ),
      );

      expect(
        capability.supportLevel,
        VideoProcessingSupportLevel.failedRuntimeInitialization,
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).supportLevel,
        VideoProcessingSupportLevel.failedRuntimeInitialization,
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).reasonCode,
        'video_processing_capability.native_probe_failed',
      );
      expect(capability.supportsMode(VirtualBackgroundMode.blur), false);
    });

    test('classifies runtime failure for the affected processor only', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.flutterWeb,
          runtimeEffectsEnabled: true,
          runtimeInitializationSucceeded: false,
          runtimeFailureMode: VirtualBackgroundMode.image,
          runtimeFailureReasonCode:
              'video_processing_capability.background_image_replacement_image_load_failed',
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
            VirtualBackgroundMode.image,
          ],
        ),
      );

      expect(capability.supportsMode(VirtualBackgroundMode.blur), true);
      expect(capability.supportsMode(VirtualBackgroundMode.image), false);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).supportLevel,
        VideoProcessingSupportLevel.failedRuntimeInitialization,
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
        'video_processing_capability.background_image_replacement_image_load_failed',
      );
    });

    test('disables future effects on low-performance devices', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.macos,
          runtimeEffectsEnabled: true,
          lowPerformanceDevice: true,
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
            VirtualBackgroundMode.image,
          ],
        ),
      );

      expect(
        capability.supportLevel,
        VideoProcessingSupportLevel.disabledLowPerformance,
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).supportLevel,
        VideoProcessingSupportLevel.disabledLowPerformance,
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
        'video_processing_capability.low_performance_device',
      );
    });

    test('serializes deterministic capability state', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.flutterWeb,
          runtimeEffectsEnabled: true,
          verifiedExperimentalModes: const [VirtualBackgroundMode.blur],
        ),
      );

      final restored = VideoProcessingCapability.fromJson(capability.toJson());

      expect(restored, capability);
      expect(restored.toJson(), capability.toJson());
    });

    test('maps Flutter platforms explicitly', () {
      expect(
        VideoProcessingPlatform.fromFlutter(
          isWeb: true,
          targetPlatform: TargetPlatform.iOS,
        ),
        VideoProcessingPlatform.flutterWeb,
      );
      expect(
        VideoProcessingPlatform.fromFlutter(
          isWeb: false,
          targetPlatform: TargetPlatform.iOS,
        ),
        VideoProcessingPlatform.ios,
      );
      expect(
        VideoProcessingPlatform.fromFlutter(
          isWeb: false,
          targetPlatform: TargetPlatform.macOS,
        ),
        VideoProcessingPlatform.macos,
      );
      expect(
        VideoProcessingPlatform.fromFlutter(
          isWeb: false,
          targetPlatform: TargetPlatform.android,
        ),
        VideoProcessingPlatform.android,
      );
      expect(
        VideoProcessingPlatform.fromFlutter(
          isWeb: false,
          targetPlatform: TargetPlatform.linux,
        ),
        VideoProcessingPlatform.unsupported,
      );
    });

    test('feature flag keeps future effects unavailable', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.flutterWeb,
          runtimeEffectsEnabled: false,
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
          ],
        ),
      );

      expect(capability.supportLevel, VideoProcessingSupportLevel.unsupported);
      expect(capability.supportsMode(VirtualBackgroundMode.blur), false);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).reasonCode,
        'video_processing_capability.runtime_effects_feature_flag_disabled',
      );
    });

    test('reports bridge missing diagnostics for Flutter Web effects', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment.flutter(
          runtimeEffectsEnabled: true,
          isWeb: true,
          webBackgroundBlurRuntimeSupport:
              const VideoProcessingRuntimeSupport.unavailable(
                'video_processing_capability.web_bridge_missing',
              ),
          webBackgroundImageReplacementRuntimeSupport:
              const VideoProcessingRuntimeSupport.unavailable(
                'video_processing_capability.web_bridge_missing',
              ),
        ),
      );

      expect(capability.platform, VideoProcessingPlatform.flutterWeb);
      expect(capability.supportsMode(VirtualBackgroundMode.blur), false);
      expect(capability.supportsMode(VirtualBackgroundMode.image), false);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).reasonCode,
        'video_processing_capability.web_bridge_missing',
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
        'video_processing_capability.web_bridge_missing',
      );
    });

    test('supports Flutter Web effects when the bridge reports support', () {
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment.flutter(
          runtimeEffectsEnabled: true,
          isWeb: true,
          webBackgroundBlurRuntimeSupport:
              const VideoProcessingRuntimeSupport.available(),
          webBackgroundImageReplacementRuntimeSupport:
              const VideoProcessingRuntimeSupport.available(),
        ),
      );

      expect(capability.platform, VideoProcessingPlatform.flutterWeb);
      expect(capability.supportsMode(VirtualBackgroundMode.blur), true);
      expect(capability.supportsMode(VirtualBackgroundMode.image), true);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.blur).reasonCode,
        'video_processing_capability.processor_verified',
      );
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).reasonCode,
        'video_processing_capability.processor_verified',
      );
    });

    test('emits deterministic capability baseline diagnostics', () {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      final detector = VideoProcessingCapabilityDetector(
        diagnosticsSink: diagnostics.add,
      );

      detector.detect(
        VideoProcessingRuntimeEnvironment.flutter(
          runtimeEffectsEnabled: true,
          isWeb: true,
          webBackgroundBlurRuntimeSupport:
              const VideoProcessingRuntimeSupport.available(),
          webBackgroundImageReplacementRuntimeSupport:
              const VideoProcessingRuntimeSupport.unavailable(
                'video_processing_capability.web_bridge_missing',
              ),
        ),
      );

      expect(diagnostics, hasLength(1));
      expect(
        diagnostics.single.eventName,
        'teacher_presence_video_processing_capability_detected',
      );
      expect(diagnostics.single.boundary, 'capability_detection');
      expect(diagnostics.single.toData(), contains('duration_ms'));
      expect(
        diagnostics.single.toData(),
        containsPair('platform', 'flutter_web'),
      );
      expect(
        diagnostics.single.toData(),
        containsPair('runtime_effects_enabled', true),
      );
      expect(
        diagnostics.single.toData(),
        containsPair('support_level', 'supported'),
      );
    });

    test('provider startup detection is read-only and fail-closed', () {
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.anonymous(),
          ),
        ],
      );
      addTearDown(container.dispose);

      final capability = container.read(videoProcessingCapabilityProvider);

      expect(capability.supportsMode(VirtualBackgroundMode.none), true);
      expect(capability.supportsMode(VirtualBackgroundMode.blur), false);
      expect(capability.supportsMode(VirtualBackgroundMode.image), false);
    });

    test(
      'runtime failure is cleared across identity, session and logout boundaries',
      () {
        final scope = StateProvider<AuthSessionScope>(
          (ref) => const AuthSessionScope.authenticated(
            userId: 'teacher-1',
            generation: 1,
          ),
        );
        final container = ProviderContainer(
          overrides: [
            authSessionScopeProvider.overrideWith((ref) => ref.watch(scope)),
          ],
        );
        addTearDown(container.dispose);
        final listener = container.listen(
          videoProcessingRuntimeInitializationFailureProvider,
          (_, _) {},
          fireImmediately: true,
        );
        addTearDown(listener.close);
        const failure = VideoProcessingRuntimeInitializationFailure(
          mode: VirtualBackgroundMode.image,
          reasonCode:
              'video_processing_capability.background_image_replacement_runtime_failed',
        );
        for (final next in [
          const AuthSessionScope.authenticated(
            userId: 'teacher-2',
            generation: 1,
          ),
          const AuthSessionScope.authenticated(
            userId: 'teacher-2',
            generation: 2,
          ),
          const AuthSessionScope.anonymous(),
        ]) {
          final previous = container.read(
            videoProcessingRuntimeInitializationFailureProvider.notifier,
          );
          previous.state = failure;
          expect(
            container.read(videoProcessingRuntimeInitializationFailureProvider),
            failure,
          );
          container.read(scope.notifier).state = next;
          final replacement = container.read(
            videoProcessingRuntimeInitializationFailureProvider.notifier,
          );
          expect(replacement, isNot(same(previous)));
          expect(previous.mounted, false);
          expect(
            container.read(videoProcessingRuntimeInitializationFailureProvider),
            isNull,
          );
        }
      },
    );

    test('provider accepts platform-specific capability evidence', () {
      final container = ProviderContainer(
        overrides: [
          videoProcessingRuntimeEnvironmentProvider.overrideWithValue(
            VideoProcessingRuntimeEnvironment(
              platform: VideoProcessingPlatform.android,
              runtimeEffectsEnabled: true,
              verifiedExperimentalModes: const [VirtualBackgroundMode.image],
            ),
          ),
        ],
      );
      addTearDown(container.dispose);

      final capability = container.read(videoProcessingCapabilityProvider);

      expect(capability.platform, VideoProcessingPlatform.android);
      expect(
        capability.capabilityFor(VirtualBackgroundMode.image).supportLevel,
        VideoProcessingSupportLevel.experimental,
      );
    });

    test('capability detection does not replace NoneProcessor', () async {
      final pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      final capability = detector.detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.flutterWeb,
          runtimeEffectsEnabled: true,
          verifiedSupportedModes: const [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
          ],
        ),
      );
      final rawTrack = _FakeTrack('camera-track-1');

      final result = await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: rawTrack,
        ),
      );

      expect(capability.supportsMode(VirtualBackgroundMode.blur), true);
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(pipeline.activeProcessorCount, 1);
      expect(result.processedTrack, same(rawTrack));

      await pipeline.dispose();
    });
  });
}
