import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';

Future<void> prepareAutomaticMaskTrial(
  AutomaticMaskTrialSelection selection,
) async => throw UnsupportedError('automatic_mask_trial_unavailable');
void cancelAutomaticMaskPreparation() {}
void revokeAutomaticMaskTrial() {}

VideoEffectsTrackDriver<livekit.LocalVideoTrack>
createLiveKitVideoEffectsTrackDriver({
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  VideoEffectsObservationSink? observationSink,
}) {
  final _ = diagnosticsSink;
  return const UnsupportedLiveKitVideoEffectsTrackDriver();
}

final class UnsupportedLiveKitVideoEffectsTrackDriver
    implements VideoEffectsTrackDriver<livekit.LocalVideoTrack> {
  const UnsupportedLiveKitVideoEffectsTrackDriver();

  @override
  bool get isSupported => false;

  @override
  Future<void> initialize(VideoEffectsConfiguration configuration) async {
    throw UnsupportedError(
      'LiveKit video effects are unsupported on this platform.',
    );
  }

  @override
  Future<livekit.LocalVideoTrack> processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) async {
    throw UnsupportedError(
      'LiveKit video effects are unsupported on this platform.',
    );
  }

  @override
  Future<void> switchTo(VideoEffectsConfiguration configuration) async {
    throw UnsupportedError(
      'LiveKit video effects are unsupported on this platform.',
    );
  }

  @override
  Future<void> disposeProcessedTrack(livekit.LocalVideoTrack track) async {}

  @override
  Future<void> dispose() async {}
}
