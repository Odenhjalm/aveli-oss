import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

bool
isRawCameraFallback<CameraTrack extends Object, MicrophoneTrack extends Object>(
  VideoProcessingModeState state,
  LocalMediaSessionState<CameraTrack, MicrophoneTrack> media,
) {
  final track = media.cameraTrack;
  return state.phase == VideoProcessingModePhase.failed &&
      (state.requestedMode == VirtualBackgroundMode.blur ||
          state.requestedMode == VirtualBackgroundMode.image) &&
      media.cameraEnabled &&
      track != null &&
      track.processingMode == VirtualBackgroundMode.none &&
      track.preservesRawTrackIdentity &&
      identical(track.rawTrack, track.processedTrack);
}
