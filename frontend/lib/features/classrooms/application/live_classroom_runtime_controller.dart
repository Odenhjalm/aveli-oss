import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';

abstract interface class LiveClassroomRuntimeController {
  Future<void> start();

  Future<void> stop();
}

final liveClassroomTeacherRuntimeControllerProvider = Provider.autoDispose
    .family<LiveClassroomRuntimeController, String>((ref, classroomId) {
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      ref.watch(liveKitVideoProcessingModeControllerProvider.notifier);
      return _TeacherLiveClassroomRuntimeController(
        localMediaSession: localMediaSession,
        publishController: publishController,
      );
    });

final liveClassroomLearnerRuntimeControllerProvider = Provider.autoDispose
    .family<LiveClassroomRuntimeController, String>((ref, classroomId) {
      final subscribeController = ref.watch(
        liveClassroomLearnerSubscribeControllerProvider(classroomId).notifier,
      );
      return _LearnerLiveClassroomRuntimeController(
        subscribeController: subscribeController,
      );
    });

final class _TeacherLiveClassroomRuntimeController
    implements LiveClassroomRuntimeController {
  const _TeacherLiveClassroomRuntimeController({
    required LiveKitLocalMediaSession localMediaSession,
    required LiveClassroomTeacherPublishController<
      livekit.LocalVideoTrack,
      livekit.LocalAudioTrack
    >
    publishController,
  }) : _localMediaSession = localMediaSession,
       _publishController = publishController;

  final LiveKitLocalMediaSession _localMediaSession;
  final LiveClassroomTeacherPublishController<
    livekit.LocalVideoTrack,
    livekit.LocalAudioTrack
  >
  _publishController;

  @override
  Future<void> start() async {
    await _localMediaSession.start();
    await _publishController.start();
  }

  @override
  Future<void> stop() async {
    await _publishController.disconnect();
    await _localMediaSession.disposeSession();
  }
}

final class _LearnerLiveClassroomRuntimeController
    implements LiveClassroomRuntimeController {
  const _LearnerLiveClassroomRuntimeController({
    required LiveClassroomLearnerSubscribeController<
      livekit.RemoteVideoTrack,
      livekit.RemoteAudioTrack
    >
    subscribeController,
  }) : _subscribeController = subscribeController;

  final LiveClassroomLearnerSubscribeController<
    livekit.RemoteVideoTrack,
    livekit.RemoteAudioTrack
  >
  _subscribeController;

  @override
  Future<void> start() {
    return _subscribeController.start();
  }

  @override
  Future<void> stop() {
    return _subscribeController.disconnect();
  }
}
