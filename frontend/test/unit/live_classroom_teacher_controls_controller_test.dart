import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_teacher_controls_controller.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id, this.deviceId);

  final String id;
  final String deviceId;
  bool muted = false;
  bool disposed = false;
}

final class _FakePermissionGate implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    return const LocalMediaPermissionDecision.granted();
  }
}

final class _FakeCaptureDriver
    implements LocalMediaCaptureDriver<_FakeTrack, _FakeTrack> {
  final List<_FakeTrack> cameraTracks = [];
  final List<_FakeTrack> microphoneTracks = [];

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async {
    return const [
      LocalMediaDevice(
        id: 'camera-front',
        label: 'Front camera',
        kind: LocalMediaDeviceKind.camera,
      ),
      LocalMediaDevice(
        id: 'camera-side',
        label: 'Side camera',
        kind: LocalMediaDeviceKind.camera,
      ),
      LocalMediaDevice(
        id: 'microphone-built-in',
        label: 'Built-in microphone',
        kind: LocalMediaDeviceKind.microphone,
      ),
      LocalMediaDevice(
        id: 'microphone-desk',
        label: 'Desk microphone',
        kind: LocalMediaDeviceKind.microphone,
      ),
    ];
  }

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    final track = _FakeTrack('camera-${cameraTracks.length + 1}', deviceId);
    cameraTracks.add(track);
    return track;
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    final track = _FakeTrack(
      'microphone-${microphoneTracks.length + 1}',
      deviceId,
    );
    microphoneTracks.add(track);
    return track;
  }

  @override
  Future<void> disposeCameraTrack(_FakeTrack track) async {
    track.disposed = true;
  }

  @override
  Future<void> disposeMicrophoneTrack(_FakeTrack track) async {
    track.disposed = true;
  }

  @override
  Future<void> muteMicrophoneTrack(_FakeTrack track) async {
    track.muted = true;
  }

  @override
  Future<void> unmuteMicrophoneTrack(_FakeTrack track) async {
    track.muted = false;
  }
}

void main() {
  group('LiveClassroomTeacherControlsController', () {
    late _FakeCaptureDriver driver;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
    late int publishSyncCalls;
    late LiveClassroomTeacherControlsController<_FakeTrack, _FakeTrack> subject;

    setUp(() async {
      driver = _FakeCaptureDriver();
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: _FakePermissionGate(),
        driver: driver,
        videoProcessingPipeline: pipeline,
      );
      publishSyncCalls = 0;
      subject = LiveClassroomTeacherControlsController<_FakeTrack, _FakeTrack>(
        localMediaSession: localMediaSession,
        localMediaStateReader: () => localMediaSession.state,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
      );
      await localMediaSession.start();
    });

    tearDown(() async {
      await localMediaSession.disposeSession();
      await pipeline.dispose();
    });

    test(
      'mutes and unmutes through local media before syncing publish',
      () async {
        final microphoneTrack =
            localMediaSession.state.microphoneTrack!.rawTrack;

        await subject.setMicrophoneMuted(true);
        await subject.setMicrophoneMuted(false);

        expect(localMediaSession.state.microphoneMuted, false);
        expect(microphoneTrack.muted, false);
        expect(publishSyncCalls, 2);
      },
    );

    test('turns camera off and on through local media', () async {
      final firstCameraTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.setCameraEnabled(false);
      expect(localMediaSession.state.cameraEnabled, false);
      expect(localMediaSession.state.cameraTrack, isNull);
      expect(firstCameraTrack.disposed, true);

      await subject.setCameraEnabled(true);
      expect(localMediaSession.state.cameraEnabled, true);
      expect(localMediaSession.state.cameraTrack, isNotNull);
      expect(driver.cameraTracks, hasLength(2));
      expect(publishSyncCalls, 2);
    });

    test('switches camera without touching transport authority', () async {
      final firstCameraTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.switchCamera();

      expect(localMediaSession.state.selectedCameraId, 'camera-side');
      expect(
        localMediaSession.state.cameraTrack!.rawTrack.deviceId,
        'camera-side',
      );
      expect(firstCameraTrack.disposed, true);
      expect(publishSyncCalls, 1);
    });

    test(
      'switches microphone and keeps published media synchronized',
      () async {
        final firstMicrophoneTrack =
            localMediaSession.state.microphoneTrack!.rawTrack;

        await subject.switchMicrophone();

        expect(localMediaSession.state.selectedMicrophoneId, 'microphone-desk');
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack.deviceId,
          'microphone-desk',
        );
        expect(firstMicrophoneTrack.disposed, true);
        expect(publishSyncCalls, 1);
      },
    );

    test('control state exposes active statuses and selected devices', () {
      final state = LiveClassroomTeacherControlsState.fromLocalMedia(
        runtimeEnabled: true,
        localMediaState: localMediaSession.state,
      );

      expect(state.canControl, true);
      expect(state.canSwitchCamera, true);
      expect(state.canSwitchMicrophone, true);
      expect(state.cameraStatusLabel, 'Kamera på');
      expect(state.microphoneStatusLabel, 'Mikrofon på');
      expect(state.selectedCameraLabel, 'Front camera');
      expect(state.selectedMicrophoneLabel, 'Built-in microphone');
    });
  });
}
