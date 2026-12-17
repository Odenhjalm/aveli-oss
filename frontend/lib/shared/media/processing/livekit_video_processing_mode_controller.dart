import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_binding.dart';

import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_blur_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_effects_driver.dart';
import 'package:aveli/shared/media/processing/local_background_setup.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

const teacherPresenceBlurRadius = 10;
const teacherPresenceMaxFramesPerSecond = 24;

const automaticMaskTrialMaxFramesPerSecond = 30;

int teacherPresenceMaxFramesPerSecondFor(
  AutomaticMaskTrialSelection? selection,
  int ordinary,
) {
  if (selection != null && selection.isCurrent()) {
    return automaticMaskTrialMaxFramesPerSecond;
  }
  return ordinary;
}
const teacherPresenceBackgroundBlurConfiguration = BackgroundBlurConfiguration(
  blurRadius: teacherPresenceBlurRadius,
  maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
);

typedef LiveKitVideoEffectsTrackDriverFactory =
    VideoEffectsTrackDriver<livekit.LocalVideoTrack> Function();

typedef LiveKitVideoProcessingModeController =
    VideoProcessingModeController<
      livekit.LocalVideoTrack,
      livekit.LocalAudioTrack
    >;

final liveKitBackgroundBlurConfigurationProvider =
    Provider<BackgroundBlurConfiguration>((ref) {
      return teacherPresenceBackgroundBlurConfiguration;
    });

final liveKitBackgroundImageReplacementMaxFramesPerSecondProvider =
    Provider<int>((ref) {
      return teacherPresenceMaxFramesPerSecond;
    });

final liveKitVideoEffectsTrackDriverFactoryProvider =
    Provider.autoDispose<LiveKitVideoEffectsTrackDriverFactory>((ref) {
      final diagnosticsSink = ref.watch(
        teacherPresenceQualityDiagnosticsSinkProvider,
      );
      final observations = ref.watch(liveKitVideoEffectsObservationBusProvider);
      return () {
        return createLiveKitVideoEffectsTrackDriver(
          diagnosticsSink: diagnosticsSink,
          observationSink: observations.add,
        );
      };
    });

final liveKitVideoEffectsObservationBusProvider =
    Provider.autoDispose<VideoEffectsObservationBus>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final bus = VideoEffectsObservationBus();
      ref.onDispose(bus.dispose);
      return bus;
    });

final liveKitVideoProcessingModeControllerProvider =
    StateNotifierProvider.autoDispose<
      LiveKitVideoProcessingModeController,
      VideoProcessingModeState
    >((ref) {
      var closed = false;
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final videoProcessingPipeline = ref.watch(
        liveKitVideoProcessingPipelineProvider,
      );
      final configuration = ref.watch(
        liveKitBackgroundBlurConfigurationProvider,
      );
      final driverFactory = ref.watch(
        liveKitVideoEffectsTrackDriverFactoryProvider,
      );
      final imageMaxFramesPerSecond = ref.watch(
        liveKitBackgroundImageReplacementMaxFramesPerSecondProvider,
      );
      final localSetup = ref.watch(localBackgroundSetupProvider);
      final automaticMaskTrial = ref.watch(
        automaticMaskTrialSelectionStoreProvider,
      );
      final diagnosticsSink = ref.watch(
        teacherPresenceQualityDiagnosticsSinkProvider,
      );
      final controller = LiveKitVideoProcessingModeController(
        localMediaSession: localMediaSession,
        videoProcessingPipeline: videoProcessingPipeline,
        capability: ref.read(videoProcessingCapabilityProvider),
        backgroundBlurProcessorFactory: () {
          return VideoEffectsProcessor<livekit.LocalVideoTrack>(
            driver: driverFactory(),
            configuration: VideoEffectsConfiguration(
              mode: VirtualBackgroundMode.blur,
              blurRadius: configuration.blurRadius,
              maxFramesPerSecond: teacherPresenceMaxFramesPerSecondFor(
                automaticMaskTrial.current,
                configuration.maxFramesPerSecond,
              ),
              automaticMaskTrial: automaticMaskTrial.current,
            ),
          );
        },
        backgroundImageReplacementProcessorFactory: (asset) {
          return VideoEffectsProcessor<livekit.LocalVideoTrack>(
            driver: driverFactory(),
            configuration: VideoEffectsConfiguration(
              mode: VirtualBackgroundMode.image,
              blurRadius: configuration.blurRadius,
              maxFramesPerSecond: teacherPresenceMaxFramesPerSecondFor(
                automaticMaskTrial.current,
                imageMaxFramesPerSecond,
              ),
              imageUrl: asset.imageUrl,
              backgroundAssetId: asset.id,
              automaticMaskTrial: automaticMaskTrial.current,
            ),
          );
        },
        capabilityReader: () => ref.read(videoProcessingCapabilityProvider),
        beforeFailureFallback: () async {
          if (closed) throw StateError('video_processing_owner_disposed');
          if (!localSetup.status.selected) return;
          await localMediaSession.setCameraEnabled(false);
          if (closed) throw StateError('video_processing_owner_disposed');
          final mediaState = ref.read(liveKitLocalMediaSessionProvider);
          if (mediaState.cameraEnabled ||
              mediaState.hasCameraTrack ||
              mediaState.failureReasonCode ==
                  'local_media_capture.camera_dispose_failed') {
            throw StateError('local_background_camera_pause_failed');
          }
        },
        runtimeFailureReporter: (mode, reasonCode) {
          final previous = ref.read(
            videoProcessingRuntimeInitializationFailureProvider,
          );
          if (reasonCode == null && previous != null && previous.mode != mode) {
            return;
          }
          ref
              .read(
                videoProcessingRuntimeInitializationFailureProvider.notifier,
              )
              .state = reasonCode == null
              ? null
              : VideoProcessingRuntimeInitializationFailure(
                  mode: mode,
                  reasonCode: reasonCode,
                );
        },
        diagnosticsSink: diagnosticsSink,
      );
      ref.listen<VideoProcessingCapability>(videoProcessingCapabilityProvider, (
        _,
        capability,
      ) {
        controller.updateCapability(capability);
      });
      ref.onDispose(() {
        closed = true;
        unawaited(controller.disposeController());
      });
      return controller;
    });
