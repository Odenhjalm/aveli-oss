import 'package:equatable/equatable.dart';

import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

enum VideoProcessingPerformanceTier {
  tier1HighPerformance('tier_1_high_performance'),
  tier2MediumPerformance('tier_2_medium_performance'),
  tier3LowPerformance('tier_3_low_performance'),
  tier4Unsupported('tier_4_unsupported');

  const VideoProcessingPerformanceTier(this.serializedName);

  final String serializedName;
}

enum VideoProcessingProductionStatus {
  productionCandidatePendingVp12('production_candidate_pending_vp12'),
  unsupportedPendingNativeRatification(
    'unsupported_pending_native_ratification',
  ),
  unsupported('unsupported');

  const VideoProcessingProductionStatus(this.serializedName);

  final String serializedName;
}

enum VideoProcessingRolloutStatus {
  blockedUntilVp12('blocked_until_vp12'),
  blockedUntilNativeRatification('blocked_until_native_ratification'),
  unsupported('unsupported');

  const VideoProcessingRolloutStatus(this.serializedName);

  final String serializedName;
}

enum VideoProcessingRiskLevel {
  medium('medium'),
  high('high'),
  critical('critical');

  const VideoProcessingRiskLevel(this.serializedName);

  final String serializedName;
}

enum VideoProcessingThermalState { nominal, warm, hot, critical }

enum VideoProcessingThermalAction {
  continueProcessing,
  throttleProcessor,
  disableProcessor,
}

enum VideoProcessingFallbackStep {
  fallbackToNoneProcessor,
  continuePublishing,
  remainConnected,
  reportRuntimeFailure,
}

final class VideoProcessingDeviceProfile extends Equatable {
  const VideoProcessingDeviceProfile({
    required this.platform,
    required this.cpuCoreCount,
    required this.gpuAccelerationAvailable,
    required this.memoryMegabytes,
    required this.stableFramesPerSecond,
  });

  final VideoProcessingPlatform platform;
  final int cpuCoreCount;
  final bool gpuAccelerationAvailable;
  final int memoryMegabytes;
  final int stableFramesPerSecond;

  @override
  List<Object?> get props => [
    platform,
    cpuCoreCount,
    gpuAccelerationAvailable,
    memoryMegabytes,
    stableFramesPerSecond,
  ];
}

final class VideoProcessingPerformancePolicy extends Equatable {
  const VideoProcessingPerformancePolicy({
    required this.tier,
    required this.cpuExpectation,
    required this.gpuExpectation,
    required this.minimumStableFramesPerSecond,
    required this.memoryBudgetMegabytes,
    required this.expectedProcessingSupport,
    required this.fallbackBehaviour,
  });

  final VideoProcessingPerformanceTier tier;
  final String cpuExpectation;
  final String gpuExpectation;
  final int minimumStableFramesPerSecond;
  final int memoryBudgetMegabytes;
  final String expectedProcessingSupport;
  final String fallbackBehaviour;

  @override
  List<Object?> get props => [
    tier,
    cpuExpectation,
    gpuExpectation,
    minimumStableFramesPerSecond,
    memoryBudgetMegabytes,
    expectedProcessingSupport,
    fallbackBehaviour,
  ];
}

final class VideoProcessingPlatformStrategy extends Equatable {
  const VideoProcessingPlatformStrategy({
    required this.platform,
    required this.currentSupport,
    required this.requiredProcessorImplementation,
    required this.productionStatus,
    required this.currentCapability,
    required this.rolloutStatus,
    required this.featureFlagStatus,
    required this.riskLevel,
    required this.supportedModes,
  });

  final VideoProcessingPlatform platform;
  final String currentSupport;
  final String requiredProcessorImplementation;
  final VideoProcessingProductionStatus productionStatus;
  final VideoProcessingSupportLevel currentCapability;
  final VideoProcessingRolloutStatus rolloutStatus;
  final String featureFlagStatus;
  final VideoProcessingRiskLevel riskLevel;
  final List<VirtualBackgroundMode> supportedModes;

  bool get isProductionCandidate {
    return productionStatus ==
        VideoProcessingProductionStatus.productionCandidatePendingVp12;
  }

  bool supportsMode(VirtualBackgroundMode mode) {
    return supportedModes.contains(mode);
  }

  @override
  List<Object?> get props => [
    platform,
    currentSupport,
    requiredProcessorImplementation,
    productionStatus,
    currentCapability,
    rolloutStatus,
    featureFlagStatus,
    riskLevel,
    supportedModes,
  ];
}

final class VideoProcessingThermalPolicy extends Equatable {
  const VideoProcessingThermalPolicy({
    required this.state,
    required this.action,
    required this.targetFramesPerSecond,
    required this.requiresProcessorShutdown,
    required this.mustRemainConnected,
  });

  final VideoProcessingThermalState state;
  final VideoProcessingThermalAction action;
  final int targetFramesPerSecond;
  final bool requiresProcessorShutdown;
  final bool mustRemainConnected;

  @override
  List<Object?> get props => [
    state,
    action,
    targetFramesPerSecond,
    requiresProcessorShutdown,
    mustRemainConnected,
  ];
}

final class VideoProcessingMemoryPolicy extends Equatable {
  const VideoProcessingMemoryPolicy({
    required this.tier,
    required this.maxProcessorMemoryMegabytes,
    required this.requiresGpuCleanup,
    required this.requiresImageDisposal,
    required this.requiresTrackDisposal,
    required this.requiresRendererCleanup,
  });

  final VideoProcessingPerformanceTier tier;
  final int maxProcessorMemoryMegabytes;
  final bool requiresGpuCleanup;
  final bool requiresImageDisposal;
  final bool requiresTrackDisposal;
  final bool requiresRendererCleanup;

  @override
  List<Object?> get props => [
    tier,
    maxProcessorMemoryMegabytes,
    requiresGpuCleanup,
    requiresImageDisposal,
    requiresTrackDisposal,
    requiresRendererCleanup,
  ];
}

final class VideoProcessingNativePlatformStrategy {
  const VideoProcessingNativePlatformStrategy();

  VideoProcessingPlatformStrategy strategyFor(
    VideoProcessingPlatform platform,
  ) {
    return switch (platform) {
      VideoProcessingPlatform.flutterWeb =>
        const VideoProcessingPlatformStrategy(
          platform: VideoProcessingPlatform.flutterWeb,
          currentSupport:
              'Flutter Web supports no-op, blur, and image replacement through '
              'the existing Web track processor bridge.',
          requiredProcessorImplementation:
              'Existing LiveKit Web track processor bridge; no native bridge.',
          productionStatus:
              VideoProcessingProductionStatus.productionCandidatePendingVp12,
          currentCapability: VideoProcessingSupportLevel.supported,
          rolloutStatus: VideoProcessingRolloutStatus.blockedUntilVp12,
          featureFlagStatus:
              'Runtime effects feature flag remains required until VP.12.',
          riskLevel: VideoProcessingRiskLevel.medium,
          supportedModes: [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
            VirtualBackgroundMode.image,
          ],
        ),
      VideoProcessingPlatform.ios => _unsupportedNativeStrategy(
        platform,
        'Future iOS effects must use a platform frame bridge with '
        'platform-specific acceleration only after separate ratification.',
      ),
      VideoProcessingPlatform.macos => _unsupportedNativeStrategy(
        platform,
        'Future macOS effects must use a platform frame bridge with '
        'platform-specific acceleration only after separate ratification.',
      ),
      VideoProcessingPlatform.android => _unsupportedNativeStrategy(
        platform,
        'Future Android effects must use a platform frame bridge '
        'with GPU-backed processing only after separate ratification.',
      ),
      VideoProcessingPlatform.unsupported =>
        const VideoProcessingPlatformStrategy(
          platform: VideoProcessingPlatform.unsupported,
          currentSupport: 'No-op fallback only.',
          requiredProcessorImplementation: 'None.',
          productionStatus: VideoProcessingProductionStatus.unsupported,
          currentCapability: VideoProcessingSupportLevel.unsupported,
          rolloutStatus: VideoProcessingRolloutStatus.unsupported,
          featureFlagStatus: 'Runtime effects must remain disabled.',
          riskLevel: VideoProcessingRiskLevel.critical,
          supportedModes: [VirtualBackgroundMode.none],
        ),
    };
  }

  VideoProcessingPerformanceTier classifyPerformanceTier(
    VideoProcessingDeviceProfile profile,
  ) {
    if (profile.platform == VideoProcessingPlatform.unsupported ||
        !profile.gpuAccelerationAvailable ||
        profile.memoryMegabytes < 2048 ||
        profile.stableFramesPerSecond < 15) {
      return VideoProcessingPerformanceTier.tier4Unsupported;
    }
    if (profile.cpuCoreCount >= 8 &&
        profile.memoryMegabytes >= 8192 &&
        profile.stableFramesPerSecond >= 24) {
      return VideoProcessingPerformanceTier.tier1HighPerformance;
    }
    if (profile.cpuCoreCount >= 4 &&
        profile.memoryMegabytes >= 4096 &&
        profile.stableFramesPerSecond >= 20) {
      return VideoProcessingPerformanceTier.tier2MediumPerformance;
    }
    return VideoProcessingPerformanceTier.tier3LowPerformance;
  }

  VideoProcessingPerformancePolicy performancePolicyFor(
    VideoProcessingPerformanceTier tier,
  ) {
    return switch (tier) {
      VideoProcessingPerformanceTier.tier1HighPerformance =>
        const VideoProcessingPerformancePolicy(
          tier: VideoProcessingPerformanceTier.tier1HighPerformance,
          cpuExpectation: 'Sustained low-to-moderate processor overhead.',
          gpuExpectation: 'GPU acceleration required for real processors.',
          minimumStableFramesPerSecond: 24,
          memoryBudgetMegabytes: 256,
          expectedProcessingSupport:
              'Blur and image replacement may run when platform support is '
              'ratified.',
          fallbackBehaviour: 'Throttle before falling back to NoneProcessor.',
        ),
      VideoProcessingPerformanceTier.tier2MediumPerformance =>
        const VideoProcessingPerformancePolicy(
          tier: VideoProcessingPerformanceTier.tier2MediumPerformance,
          cpuExpectation: 'Moderate processor overhead with throttling.',
          gpuExpectation: 'GPU acceleration required for real processors.',
          minimumStableFramesPerSecond: 20,
          memoryBudgetMegabytes: 192,
          expectedProcessingSupport:
              'Blur and image replacement may run with reduced frame rate when '
              'platform support is ratified.',
          fallbackBehaviour:
              'Throttle, reduce resolution, then fall back to NoneProcessor.',
        ),
      VideoProcessingPerformanceTier.tier3LowPerformance =>
        const VideoProcessingPerformancePolicy(
          tier: VideoProcessingPerformanceTier.tier3LowPerformance,
          cpuExpectation: 'Processing effects are disabled by default.',
          gpuExpectation: 'GPU may be insufficient for sustained effects.',
          minimumStableFramesPerSecond: 15,
          memoryBudgetMegabytes: 128,
          expectedProcessingSupport:
              'No-op only unless future evidence proves otherwise.',
          fallbackBehaviour: 'Use NoneProcessor.',
        ),
      VideoProcessingPerformanceTier.tier4Unsupported =>
        const VideoProcessingPerformancePolicy(
          tier: VideoProcessingPerformanceTier.tier4Unsupported,
          cpuExpectation: 'Insufficient for production video processing.',
          gpuExpectation: 'Unavailable or unsupported.',
          minimumStableFramesPerSecond: 0,
          memoryBudgetMegabytes: 0,
          expectedProcessingSupport: 'No-op only.',
          fallbackBehaviour:
              'Use NoneProcessor and report unsupported capability.',
        ),
    };
  }

  VideoProcessingThermalPolicy thermalPolicyFor(
    VideoProcessingThermalState state,
  ) {
    return switch (state) {
      VideoProcessingThermalState.nominal => const VideoProcessingThermalPolicy(
        state: VideoProcessingThermalState.nominal,
        action: VideoProcessingThermalAction.continueProcessing,
        targetFramesPerSecond: 24,
        requiresProcessorShutdown: false,
        mustRemainConnected: true,
      ),
      VideoProcessingThermalState.warm => const VideoProcessingThermalPolicy(
        state: VideoProcessingThermalState.warm,
        action: VideoProcessingThermalAction.throttleProcessor,
        targetFramesPerSecond: 18,
        requiresProcessorShutdown: false,
        mustRemainConnected: true,
      ),
      VideoProcessingThermalState.hot => const VideoProcessingThermalPolicy(
        state: VideoProcessingThermalState.hot,
        action: VideoProcessingThermalAction.throttleProcessor,
        targetFramesPerSecond: 15,
        requiresProcessorShutdown: false,
        mustRemainConnected: true,
      ),
      VideoProcessingThermalState.critical =>
        const VideoProcessingThermalPolicy(
          state: VideoProcessingThermalState.critical,
          action: VideoProcessingThermalAction.disableProcessor,
          targetFramesPerSecond: 0,
          requiresProcessorShutdown: true,
          mustRemainConnected: true,
        ),
    };
  }

  VideoProcessingMemoryPolicy memoryPolicyFor(
    VideoProcessingPerformanceTier tier,
  ) {
    final budget = performancePolicyFor(tier).memoryBudgetMegabytes;
    return VideoProcessingMemoryPolicy(
      tier: tier,
      maxProcessorMemoryMegabytes: budget,
      requiresGpuCleanup: true,
      requiresImageDisposal: true,
      requiresTrackDisposal: true,
      requiresRendererCleanup: true,
    );
  }

  List<VideoProcessingFallbackStep> get failureFallbackOrder {
    return const [
      VideoProcessingFallbackStep.fallbackToNoneProcessor,
      VideoProcessingFallbackStep.continuePublishing,
      VideoProcessingFallbackStep.remainConnected,
      VideoProcessingFallbackStep.reportRuntimeFailure,
    ];
  }

  static VideoProcessingPlatformStrategy _unsupportedNativeStrategy(
    VideoProcessingPlatform platform,
    String requiredImplementation,
  ) {
    return VideoProcessingPlatformStrategy(
      platform: platform,
      currentSupport: 'No-op fallback only; platform effects are not ratified.',
      requiredProcessorImplementation: requiredImplementation,
      productionStatus:
          VideoProcessingProductionStatus.unsupportedPendingNativeRatification,
      currentCapability: VideoProcessingSupportLevel.unsupported,
      rolloutStatus:
          VideoProcessingRolloutStatus.blockedUntilNativeRatification,
      featureFlagStatus:
          'Runtime effects must fail closed until native support is ratified.',
      riskLevel: VideoProcessingRiskLevel.high,
      supportedModes: const [VirtualBackgroundMode.none],
    );
  }
}
