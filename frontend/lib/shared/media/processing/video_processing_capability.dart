import 'package:equatable/equatable.dart';
import 'package:flutter/foundation.dart'
    show TargetPlatform, defaultTargetPlatform, kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_runtime_support.dart';
import 'package:aveli/shared/media/processing/background_blur_runtime_support.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/video_processing_runtime_support.dart';

final videoProcessingRuntimeEffectsFeatureFlagProvider = Provider<bool>((ref) {
  return false;
});

final videoProcessingBackgroundBlurRuntimeSupportProvider =
    Provider<VideoProcessingRuntimeSupport>((ref) {
      return backgroundBlurRuntimeSupport(
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
    });

final videoProcessingBackgroundBlurRuntimeAvailableProvider = Provider<bool>((
  ref,
) {
  return ref
      .watch(videoProcessingBackgroundBlurRuntimeSupportProvider)
      .available;
});

final videoProcessingBackgroundImageReplacementRuntimeAvailableProvider =
    Provider<bool>((ref) {
      return ref
          .watch(
            videoProcessingBackgroundImageReplacementRuntimeSupportProvider,
          )
          .available;
    });

final videoProcessingBackgroundImageReplacementRuntimeSupportProvider =
    Provider<VideoProcessingRuntimeSupport>((ref) {
      return backgroundImageReplacementRuntimeSupport(
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
    });

final videoProcessingRuntimeInitializationFailureProvider =
    StateProvider<VideoProcessingRuntimeInitializationFailure?>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      return null;
    });

final videoProcessingRuntimeEnvironmentProvider =
    Provider<VideoProcessingRuntimeEnvironment>((ref) {
      final runtimeEffectsEnabled = ref.watch(
        videoProcessingRuntimeEffectsFeatureFlagProvider,
      );
      final backgroundBlurRuntimeSupport = ref.watch(
        videoProcessingBackgroundBlurRuntimeSupportProvider,
      );
      final backgroundImageReplacementRuntimeSupport = ref.watch(
        videoProcessingBackgroundImageReplacementRuntimeSupportProvider,
      );
      final runtimeFailure = ref.watch(
        videoProcessingRuntimeInitializationFailureProvider,
      );
      return VideoProcessingRuntimeEnvironment.flutter(
        runtimeEffectsEnabled: runtimeEffectsEnabled,
        webBackgroundBlurRuntimeSupport: backgroundBlurRuntimeSupport,
        webBackgroundImageReplacementRuntimeSupport:
            backgroundImageReplacementRuntimeSupport,
        runtimeInitializationSucceeded: runtimeFailure == null,
        runtimeFailureMode: runtimeFailure?.mode,
        runtimeFailureReasonCode: runtimeFailure?.reasonCode,
      );
    });

final videoProcessingCapabilityDetectorProvider =
    Provider<VideoProcessingCapabilityDetector>((ref) {
      return VideoProcessingCapabilityDetector(
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
    });

final videoProcessingCapabilityProvider = Provider<VideoProcessingCapability>((
  ref,
) {
  final detector = ref.watch(videoProcessingCapabilityDetectorProvider);
  final environment = ref.watch(videoProcessingRuntimeEnvironmentProvider);
  return detector.detect(environment);
});

enum VideoProcessingPlatform {
  flutterWeb('flutter_web'),
  ios('ios'),
  macos('macos'),
  android('android'),
  unsupported('unsupported');

  const VideoProcessingPlatform(this.serializedName);

  final String serializedName;

  static VideoProcessingPlatform fromFlutter({
    required bool isWeb,
    required TargetPlatform targetPlatform,
  }) {
    if (isWeb) return VideoProcessingPlatform.flutterWeb;
    return switch (targetPlatform) {
      TargetPlatform.iOS => VideoProcessingPlatform.ios,
      TargetPlatform.macOS => VideoProcessingPlatform.macos,
      TargetPlatform.android => VideoProcessingPlatform.android,
      TargetPlatform.fuchsia ||
      TargetPlatform.linux ||
      TargetPlatform.windows => VideoProcessingPlatform.unsupported,
    };
  }

  static VideoProcessingPlatform fromJson(Object? value) {
    final serialized = value as String?;
    return VideoProcessingPlatform.values.firstWhere(
      (platform) => platform.serializedName == serialized,
      orElse: () => VideoProcessingPlatform.unsupported,
    );
  }
}

enum VideoProcessingSupportLevel {
  supported('supported'),
  experimental('experimental'),
  unsupported('unsupported'),
  disabledLowPerformance('disabled_low_performance'),
  failedRuntimeInitialization('failed_runtime_initialization');

  const VideoProcessingSupportLevel(this.serializedName);

  final String serializedName;

  static VideoProcessingSupportLevel fromJson(Object? value) {
    final serialized = value as String?;
    return VideoProcessingSupportLevel.values.firstWhere(
      (level) => level.serializedName == serialized,
      orElse: () => VideoProcessingSupportLevel.unsupported,
    );
  }
}

final class VideoProcessingRuntimeInitializationFailure extends Equatable {
  const VideoProcessingRuntimeInitializationFailure({
    required this.mode,
    required this.reasonCode,
  });

  final VirtualBackgroundMode mode;
  final String reasonCode;

  @override
  List<Object?> get props => [mode, reasonCode];
}

final class VideoProcessingRuntimeEnvironment extends Equatable {
  VideoProcessingRuntimeEnvironment({
    required this.platform,
    required this.runtimeEffectsEnabled,
    this.lowPerformanceDevice = false,
    this.runtimeInitializationSucceeded = true,
    this.runtimeFailureMode,
    this.runtimeFailureReasonCode,
    Iterable<VirtualBackgroundMode> verifiedSupportedModes = const [
      VirtualBackgroundMode.none,
    ],
    Iterable<VirtualBackgroundMode> verifiedExperimentalModes = const [],
    Map<VirtualBackgroundMode, String> unavailableModeReasonCodes = const {},
  }) : verifiedSupportedModes = _normalizeModes(verifiedSupportedModes),
       verifiedExperimentalModes = _normalizeModes(verifiedExperimentalModes),
       unavailableModeReasonCodes = Map.unmodifiable(
         unavailableModeReasonCodes,
       );

  factory VideoProcessingRuntimeEnvironment.flutter({
    required bool runtimeEffectsEnabled,
    VideoProcessingRuntimeSupport webBackgroundBlurRuntimeSupport =
        const VideoProcessingRuntimeSupport.unavailable(
          'video_processing_capability.web_bridge_missing',
        ),
    VideoProcessingRuntimeSupport webBackgroundImageReplacementRuntimeSupport =
        const VideoProcessingRuntimeSupport.unavailable(
          'video_processing_capability.web_bridge_missing',
        ),
    bool runtimeInitializationSucceeded = true,
    VirtualBackgroundMode? runtimeFailureMode,
    String? runtimeFailureReasonCode,
    bool? isWeb,
    TargetPlatform? targetPlatform,
  }) {
    final platform = VideoProcessingPlatform.fromFlutter(
      isWeb: isWeb ?? kIsWeb,
      targetPlatform: targetPlatform ?? defaultTargetPlatform,
    );
    final unavailableModeReasonCodes = <VirtualBackgroundMode, String>{};
    if (runtimeEffectsEnabled &&
        platform == VideoProcessingPlatform.flutterWeb) {
      if (!webBackgroundBlurRuntimeSupport.available) {
        unavailableModeReasonCodes[VirtualBackgroundMode.blur] =
            webBackgroundBlurRuntimeSupport.reasonCode;
      }
      if (!webBackgroundImageReplacementRuntimeSupport.available) {
        unavailableModeReasonCodes[VirtualBackgroundMode.image] =
            webBackgroundImageReplacementRuntimeSupport.reasonCode;
      }
    }
    return VideoProcessingRuntimeEnvironment(
      platform: platform,
      runtimeEffectsEnabled: runtimeEffectsEnabled,
      runtimeInitializationSucceeded: runtimeInitializationSucceeded,
      runtimeFailureMode: runtimeFailureMode,
      runtimeFailureReasonCode: runtimeFailureReasonCode,
      verifiedSupportedModes: <VirtualBackgroundMode>[
        VirtualBackgroundMode.none,
        if (runtimeEffectsEnabled &&
            platform == VideoProcessingPlatform.flutterWeb &&
            webBackgroundBlurRuntimeSupport.available)
          VirtualBackgroundMode.blur,
        if (runtimeEffectsEnabled &&
            platform == VideoProcessingPlatform.flutterWeb &&
            webBackgroundImageReplacementRuntimeSupport.available)
          VirtualBackgroundMode.image,
      ],
      unavailableModeReasonCodes: unavailableModeReasonCodes,
    );
  }

  final VideoProcessingPlatform platform;
  final bool runtimeEffectsEnabled;
  final bool lowPerformanceDevice;
  final bool runtimeInitializationSucceeded;
  final VirtualBackgroundMode? runtimeFailureMode;
  final String? runtimeFailureReasonCode;
  final List<VirtualBackgroundMode> verifiedSupportedModes;
  final List<VirtualBackgroundMode> verifiedExperimentalModes;
  final Map<VirtualBackgroundMode, String> unavailableModeReasonCodes;

  String? unavailableReasonCodeFor(VirtualBackgroundMode mode) {
    return unavailableModeReasonCodes[mode];
  }

  @override
  List<Object?> get props => [
    platform,
    runtimeEffectsEnabled,
    lowPerformanceDevice,
    runtimeInitializationSucceeded,
    runtimeFailureMode,
    runtimeFailureReasonCode,
    verifiedSupportedModes,
    verifiedExperimentalModes,
    unavailableModeReasonCodes.entries
        .map((entry) => '${entry.key.name}:${entry.value}')
        .toList(growable: false),
  ];
}

final class VideoProcessingModeCapability extends Equatable {
  const VideoProcessingModeCapability({
    required this.mode,
    required this.supportLevel,
    required this.reasonCode,
  });

  factory VideoProcessingModeCapability.fromJson(Map<String, Object?> json) {
    return VideoProcessingModeCapability(
      mode: _modeFromJson(json['mode']),
      supportLevel: VideoProcessingSupportLevel.fromJson(json['support_level']),
      reasonCode:
          json['reason_code'] as String? ??
          'video_processing_capability.unsupported',
    );
  }

  final VirtualBackgroundMode mode;
  final VideoProcessingSupportLevel supportLevel;
  final String reasonCode;

  bool get isProductionSupported {
    return supportLevel == VideoProcessingSupportLevel.supported;
  }

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'mode': _modeToJson(mode),
      'support_level': supportLevel.serializedName,
      'reason_code': reasonCode,
    };
  }

  @override
  List<Object?> get props => [mode, supportLevel, reasonCode];
}

final class VideoProcessingCapability extends Equatable {
  VideoProcessingCapability({
    required this.platform,
    required this.supportLevel,
    required Iterable<VideoProcessingModeCapability> modeCapabilities,
  }) : modeCapabilities = List.unmodifiable(
         _sortModeCapabilities(modeCapabilities),
       );

  factory VideoProcessingCapability.fromJson(Map<String, Object?> json) {
    final modes = (json['modes'] as List<Object?>? ?? const <Object?>[])
        .whereType<Map<String, Object?>>()
        .map(VideoProcessingModeCapability.fromJson);
    return VideoProcessingCapability(
      platform: VideoProcessingPlatform.fromJson(json['platform']),
      supportLevel: VideoProcessingSupportLevel.fromJson(json['support_level']),
      modeCapabilities: modes,
    );
  }

  final VideoProcessingPlatform platform;
  final VideoProcessingSupportLevel supportLevel;
  final List<VideoProcessingModeCapability> modeCapabilities;

  VideoProcessingModeCapability capabilityFor(VirtualBackgroundMode mode) {
    return modeCapabilities.firstWhere(
      (capability) => capability.mode == mode,
      orElse: () => VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.unsupported,
        reasonCode: 'video_processing_capability.mode_not_reported',
      ),
    );
  }

  bool supportsMode(VirtualBackgroundMode mode) {
    return capabilityFor(mode).isProductionSupported;
  }

  bool canAttemptMode(VirtualBackgroundMode mode) {
    final capability = capabilityFor(mode);
    return capability.isProductionSupported ||
        (capability.supportLevel ==
                VideoProcessingSupportLevel.failedRuntimeInitialization &&
            capability.reasonCode !=
                'video_processing_capability.module_reload_required');
  }

  Map<String, Object?> toJson() {
    return <String, Object?>{
      'platform': platform.serializedName,
      'support_level': supportLevel.serializedName,
      'modes': modeCapabilities
          .map((capability) => capability.toJson())
          .toList(growable: false),
    };
  }

  @override
  List<Object?> get props => [platform, supportLevel, modeCapabilities];
}

final class VideoProcessingCapabilityDetector {
  const VideoProcessingCapabilityDetector({
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) : _diagnosticsSink = diagnosticsSink;

  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;

  VideoProcessingCapability detect(
    VideoProcessingRuntimeEnvironment environment,
  ) {
    final stopwatch = Stopwatch()..start();
    final modeCapabilities = VirtualBackgroundMode.values
        .map((mode) {
          return _detectMode(environment, mode);
        })
        .toList(growable: false);

    final capability = VideoProcessingCapability(
      platform: environment.platform,
      supportLevel: _overallSupportLevel(modeCapabilities),
      modeCapabilities: modeCapabilities,
    );
    _emitCapabilityDetected(environment, capability, stopwatch);
    return capability;
  }

  VideoProcessingModeCapability _detectMode(
    VideoProcessingRuntimeEnvironment environment,
    VirtualBackgroundMode mode,
  ) {
    if (mode == VirtualBackgroundMode.none) {
      return const VideoProcessingModeCapability(
        mode: VirtualBackgroundMode.none,
        supportLevel: VideoProcessingSupportLevel.supported,
        reasonCode: 'video_processing_capability.none_processor_available',
      );
    }
    if (mode == VirtualBackgroundMode.unsupported) {
      return const VideoProcessingModeCapability(
        mode: VirtualBackgroundMode.unsupported,
        supportLevel: VideoProcessingSupportLevel.unsupported,
        reasonCode: 'video_processing_capability.unsupported_mode',
      );
    }
    if (environment.platform == VideoProcessingPlatform.unsupported) {
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.unsupported,
        reasonCode: 'video_processing_capability.unsupported_platform',
      );
    }
    if (!environment.runtimeEffectsEnabled) {
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.unsupported,
        reasonCode:
            'video_processing_capability.runtime_effects_feature_flag_disabled',
      );
    }
    if (environment.lowPerformanceDevice) {
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.disabledLowPerformance,
        reasonCode: 'video_processing_capability.low_performance_device',
      );
    }
    if (environment.verifiedSupportedModes.contains(mode)) {
      if (!environment.runtimeInitializationSucceeded &&
          (environment.runtimeFailureMode == null ||
              environment.runtimeFailureMode == mode)) {
        return VideoProcessingModeCapability(
          mode: mode,
          supportLevel: VideoProcessingSupportLevel.failedRuntimeInitialization,
          reasonCode:
              environment.runtimeFailureReasonCode ??
              'video_processing_capability.runtime_initialization_failed',
        );
      }
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.supported,
        reasonCode: 'video_processing_capability.processor_verified',
      );
    }
    if (environment.verifiedExperimentalModes.contains(mode)) {
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.experimental,
        reasonCode: 'video_processing_capability.processor_experimental',
      );
    }
    final unavailableReasonCode = environment.unavailableReasonCodeFor(mode);
    if (unavailableReasonCode != null) {
      return VideoProcessingModeCapability(
        mode: mode,
        supportLevel: VideoProcessingSupportLevel.unsupported,
        reasonCode: unavailableReasonCode,
      );
    }
    return VideoProcessingModeCapability(
      mode: mode,
      supportLevel: VideoProcessingSupportLevel.unsupported,
      reasonCode: 'video_processing_capability.processor_not_verified',
    );
  }

  static VideoProcessingSupportLevel _overallSupportLevel(
    List<VideoProcessingModeCapability> modeCapabilities,
  ) {
    final effectCapabilities = modeCapabilities
        .where((capability) => capability.mode != VirtualBackgroundMode.none)
        .where(
          (capability) => capability.mode != VirtualBackgroundMode.unsupported,
        )
        .toList(growable: false);
    if (effectCapabilities.any(
      (capability) =>
          capability.supportLevel ==
          VideoProcessingSupportLevel.failedRuntimeInitialization,
    )) {
      return VideoProcessingSupportLevel.failedRuntimeInitialization;
    }
    if (effectCapabilities.any(
      (capability) =>
          capability.supportLevel == VideoProcessingSupportLevel.supported,
    )) {
      return VideoProcessingSupportLevel.supported;
    }
    if (effectCapabilities.any(
      (capability) =>
          capability.supportLevel == VideoProcessingSupportLevel.experimental,
    )) {
      return VideoProcessingSupportLevel.experimental;
    }
    if (effectCapabilities.isNotEmpty &&
        effectCapabilities.every(
          (capability) =>
              capability.supportLevel ==
              VideoProcessingSupportLevel.disabledLowPerformance,
        )) {
      return VideoProcessingSupportLevel.disabledLowPerformance;
    }
    return VideoProcessingSupportLevel.unsupported;
  }

  void _emitCapabilityDetected(
    VideoProcessingRuntimeEnvironment environment,
    VideoProcessingCapability capability,
    Stopwatch stopwatch,
  ) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: 'teacher_presence_video_processing_capability_detected',
        boundary: 'capability_detection',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'platform': capability.platform.serializedName,
          'support_level': capability.supportLevel.serializedName,
          'runtime_effects_enabled': environment.runtimeEffectsEnabled,
          'runtime_initialization_succeeded':
              environment.runtimeInitializationSucceeded,
          if (environment.runtimeFailureMode != null)
            'runtime_failure_mode': _modeToJson(
              environment.runtimeFailureMode!,
            ),
          if (environment.runtimeFailureReasonCode != null)
            'runtime_failure_reason_code': environment.runtimeFailureReasonCode,
          'supported_modes': capability.modeCapabilities
              .where((capability) => capability.isProductionSupported)
              .map((capability) => _modeToJson(capability.mode))
              .toList(growable: false),
          'unsupported_modes': capability.modeCapabilities
              .where(
                (capability) =>
                    capability.supportLevel ==
                    VideoProcessingSupportLevel.unsupported,
              )
              .map((capability) => _modeToJson(capability.mode))
              .toList(growable: false),
          'mode_support_levels': capability.modeCapabilities
              .map(
                (capability) =>
                    '${_modeToJson(capability.mode)}:${capability.supportLevel.serializedName}',
              )
              .toList(growable: false),
          'mode_reason_codes': capability.modeCapabilities
              .map(
                (capability) =>
                    '${_modeToJson(capability.mode)}:${capability.reasonCode}',
              )
              .toList(growable: false),
        },
      ),
    );
  }
}

List<VirtualBackgroundMode> _normalizeModes(
  Iterable<VirtualBackgroundMode> modes,
) {
  final uniqueModes = modes.toSet();
  return VirtualBackgroundMode.values
      .where(uniqueModes.contains)
      .toList(growable: false);
}

List<VideoProcessingModeCapability> _sortModeCapabilities(
  Iterable<VideoProcessingModeCapability> modeCapabilities,
) {
  final capabilitiesByMode =
      <VirtualBackgroundMode, VideoProcessingModeCapability>{
        for (final capability in modeCapabilities) capability.mode: capability,
      };
  return VirtualBackgroundMode.values
      .where(capabilitiesByMode.containsKey)
      .map((mode) => capabilitiesByMode[mode]!)
      .toList(growable: false);
}

String _modeToJson(VirtualBackgroundMode mode) {
  return switch (mode) {
    VirtualBackgroundMode.none => 'none',
    VirtualBackgroundMode.blur => 'blur',
    VirtualBackgroundMode.image => 'image',
    VirtualBackgroundMode.unsupported => 'unsupported',
  };
}

VirtualBackgroundMode _modeFromJson(Object? value) {
  final serialized = value as String?;
  return switch (serialized) {
    'none' => VirtualBackgroundMode.none,
    'blur' => VirtualBackgroundMode.blur,
    'image' => VirtualBackgroundMode.image,
    'unsupported' => VirtualBackgroundMode.unsupported,
    _ => VirtualBackgroundMode.unsupported,
  };
}
