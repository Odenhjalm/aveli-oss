import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_native_platform_strategy.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

void main() {
  group('VideoProcessingNativePlatformStrategy', () {
    const subject = VideoProcessingNativePlatformStrategy();

    test('maps Flutter Web as production candidate pending VP12', () {
      final strategy = subject.strategyFor(VideoProcessingPlatform.flutterWeb);

      expect(strategy.isProductionCandidate, true);
      expect(
        strategy.productionStatus,
        VideoProcessingProductionStatus.productionCandidatePendingVp12,
      );
      expect(
        strategy.rolloutStatus,
        VideoProcessingRolloutStatus.blockedUntilVp12,
      );
      expect(strategy.currentCapability, VideoProcessingSupportLevel.supported);
      expect(strategy.supportsMode(VirtualBackgroundMode.none), true);
      expect(strategy.supportsMode(VirtualBackgroundMode.blur), true);
      expect(strategy.supportsMode(VirtualBackgroundMode.image), true);
    });

    test('maps native platforms as unsupported until separately ratified', () {
      for (final platform in [
        VideoProcessingPlatform.ios,
        VideoProcessingPlatform.macos,
        VideoProcessingPlatform.android,
      ]) {
        final strategy = subject.strategyFor(platform);

        expect(strategy.isProductionCandidate, false);
        expect(
          strategy.productionStatus,
          VideoProcessingProductionStatus.unsupportedPendingNativeRatification,
        );
        expect(
          strategy.rolloutStatus,
          VideoProcessingRolloutStatus.blockedUntilNativeRatification,
        );
        expect(
          strategy.currentCapability,
          VideoProcessingSupportLevel.unsupported,
        );
        expect(strategy.supportedModes, const [VirtualBackgroundMode.none]);
      }
    });

    test('maps unsupported platforms to no-op only', () {
      final strategy = subject.strategyFor(VideoProcessingPlatform.unsupported);

      expect(
        strategy.productionStatus,
        VideoProcessingProductionStatus.unsupported,
      );
      expect(strategy.rolloutStatus, VideoProcessingRolloutStatus.unsupported);
      expect(strategy.riskLevel, VideoProcessingRiskLevel.critical);
      expect(strategy.supportedModes, const [VirtualBackgroundMode.none]);
    });

    test('classifies canonical performance tiers', () {
      expect(
        subject.classifyPerformanceTier(
          const VideoProcessingDeviceProfile(
            platform: VideoProcessingPlatform.flutterWeb,
            cpuCoreCount: 8,
            gpuAccelerationAvailable: true,
            memoryMegabytes: 8192,
            stableFramesPerSecond: 24,
          ),
        ),
        VideoProcessingPerformanceTier.tier1HighPerformance,
      );
      expect(
        subject.classifyPerformanceTier(
          const VideoProcessingDeviceProfile(
            platform: VideoProcessingPlatform.flutterWeb,
            cpuCoreCount: 4,
            gpuAccelerationAvailable: true,
            memoryMegabytes: 4096,
            stableFramesPerSecond: 20,
          ),
        ),
        VideoProcessingPerformanceTier.tier2MediumPerformance,
      );
      expect(
        subject.classifyPerformanceTier(
          const VideoProcessingDeviceProfile(
            platform: VideoProcessingPlatform.android,
            cpuCoreCount: 4,
            gpuAccelerationAvailable: true,
            memoryMegabytes: 3072,
            stableFramesPerSecond: 18,
          ),
        ),
        VideoProcessingPerformanceTier.tier3LowPerformance,
      );
      expect(
        subject.classifyPerformanceTier(
          const VideoProcessingDeviceProfile(
            platform: VideoProcessingPlatform.android,
            cpuCoreCount: 8,
            gpuAccelerationAvailable: false,
            memoryMegabytes: 8192,
            stableFramesPerSecond: 24,
          ),
        ),
        VideoProcessingPerformanceTier.tier4Unsupported,
      );
    });

    test('defines performance policy for each tier', () {
      final tier1 = subject.performancePolicyFor(
        VideoProcessingPerformanceTier.tier1HighPerformance,
      );
      final tier3 = subject.performancePolicyFor(
        VideoProcessingPerformanceTier.tier3LowPerformance,
      );
      final tier4 = subject.performancePolicyFor(
        VideoProcessingPerformanceTier.tier4Unsupported,
      );

      expect(tier1.minimumStableFramesPerSecond, 24);
      expect(tier1.memoryBudgetMegabytes, 256);
      expect(tier3.expectedProcessingSupport, contains('No-op'));
      expect(tier4.fallbackBehaviour, contains('NoneProcessor'));
    });

    test('thermal policy never disconnects the LiveKit room', () {
      for (final state in VideoProcessingThermalState.values) {
        final policy = subject.thermalPolicyFor(state);

        expect(policy.mustRemainConnected, true);
      }

      expect(
        subject.thermalPolicyFor(VideoProcessingThermalState.warm).action,
        VideoProcessingThermalAction.throttleProcessor,
      );
      expect(
        subject.thermalPolicyFor(VideoProcessingThermalState.critical).action,
        VideoProcessingThermalAction.disableProcessor,
      );
      expect(
        subject
            .thermalPolicyFor(VideoProcessingThermalState.critical)
            .requiresProcessorShutdown,
        true,
      );
    });

    test('memory policy requires every owned resource to be cleaned up', () {
      for (final tier in VideoProcessingPerformanceTier.values) {
        final policy = subject.memoryPolicyFor(tier);

        expect(policy.requiresGpuCleanup, true);
        expect(policy.requiresImageDisposal, true);
        expect(policy.requiresTrackDisposal, true);
        expect(policy.requiresRendererCleanup, true);
        expect(
          policy.maxProcessorMemoryMegabytes,
          subject.performancePolicyFor(tier).memoryBudgetMegabytes,
        );
      }
    });

    test('failure fallback order is canonical and transport-safe', () {
      expect(subject.failureFallbackOrder, const [
        VideoProcessingFallbackStep.fallbackToNoneProcessor,
        VideoProcessingFallbackStep.continuePublishing,
        VideoProcessingFallbackStep.remainConnected,
        VideoProcessingFallbackStep.reportRuntimeFailure,
      ]);
    });

    test('feature flag policy does not introduce a new flag surface', () {
      final strategy = subject.strategyFor(VideoProcessingPlatform.flutterWeb);

      expect(
        strategy.featureFlagStatus,
        contains('Runtime effects feature flag'),
      );
      expect(strategy.featureFlagStatus, contains('VP.12'));
      expect(
        strategy.rolloutStatus,
        VideoProcessingRolloutStatus.blockedUntilVp12,
      );
    });
  });
}
