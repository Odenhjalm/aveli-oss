import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_permission_recovery_controller.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id, this.deviceId);

  final String id;
  final String deviceId;
  bool disposed = false;
}

final class _FakePermissionGate implements LocalMediaPermissionGate {
  LocalMediaPermissionDecision decision =
      const LocalMediaPermissionDecision.granted();
  final List<({bool camera, bool microphone})> requests = [];

  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    requests.add((camera: camera, microphone: microphone));
    return decision;
  }
}

final class _FakeCaptureDriver
    implements LocalMediaCaptureDriver<_FakeTrack, _FakeTrack> {
  List<LocalMediaDevice> devices = const [
    LocalMediaDevice(
      id: 'camera-1',
      label: 'Camera 1',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'microphone-1',
      label: 'Microphone 1',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];
  final List<String> cameraCreates = [];
  final List<String> microphoneCreates = [];
  Object? cameraCreateError;
  Object? microphoneCreateError;

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => devices;

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    cameraCreates.add(deviceId);
    final error = cameraCreateError;
    if (error != null) throw error;
    return _FakeTrack('camera-${cameraCreates.length}', deviceId);
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    microphoneCreates.add(deviceId);
    final error = microphoneCreateError;
    if (error != null) throw error;
    return _FakeTrack('microphone-${microphoneCreates.length}', deviceId);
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
  Future<void> muteMicrophoneTrack(_FakeTrack track) async {}

  @override
  Future<void> unmuteMicrophoneTrack(_FakeTrack track) async {}
}

final class _RecordingPermissionObserver
    implements LiveClassroomPermissionRecoveryObserver {
  final List<
    ({
      LiveClassroomPermissionRecoveryPhase phase,
      LiveClassroomPermissionRecoverySubject subject,
      String? reasonCode,
    })
  >
  records = [];

  @override
  void record({
    required LiveClassroomPermissionRecoveryPhase phase,
    required LiveClassroomPermissionRecoverySubject subject,
    String? reasonCode,
    Object? error,
  }) {
    records.add((phase: phase, subject: subject, reasonCode: reasonCode));
  }
}

void main() {
  group('LiveClassroomPermissionRecoveryViewState', () {
    late _FakePermissionGate permissionGate;
    late _FakeCaptureDriver driver;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;

    setUp(() {
      permissionGate = _FakePermissionGate();
      driver = _FakeCaptureDriver();
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: permissionGate,
        driver: driver,
        videoProcessingPipeline: pipeline,
      );
    });

    tearDown(() async {
      await localMediaSession.disposeSession();
      await pipeline.dispose();
    });

    test('classifies camera permission denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: false,
        microphoneGranted: true,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );

      await localMediaSession.start();

      expect(
        localMediaSession.state.failureReasonCode,
        'local_media_capture.camera_permission_denied',
      );
      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied,
      );
    });

    test('classifies camera permanently denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: false,
        microphoneGranted: true,
        cameraPermanentlyDenied: true,
        microphonePermanentlyDenied: false,
      );

      await localMediaSession.start();

      expect(
        localMediaSession.state.failureReasonCode,
        'local_media_capture.camera_permission_permanently_denied',
      );
      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.cameraPermanentlyDenied,
      );
    });

    test('classifies microphone permission denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: true,
        microphoneGranted: false,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );

      await localMediaSession.start();

      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.microphonePermissionDenied,
      );
    });

    test('classifies microphone permanently denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: true,
        microphoneGranted: false,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: true,
      );

      await localMediaSession.start();

      expect(
        localMediaSession.state.failureReasonCode,
        'local_media_capture.microphone_permission_permanently_denied',
      );
      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.microphonePermanentlyDenied,
      );
    });

    test('classifies camera missing and microphone missing', () async {
      driver.devices = const [];

      await localMediaSession.start();

      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.cameraMissing,
      );

      await localMediaSession.setCameraEnabled(false);

      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.microphoneMissing,
      );
    });

    test('classifies busy camera and busy microphone failures', () async {
      driver.cameraCreateError = StateError('NotReadableError: camera busy');

      await localMediaSession.start();

      expect(
        localMediaSession.state.failureReasonCode,
        'local_media_capture.camera_busy',
      );
      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.cameraBusy,
      );

      await localMediaSession.disposeSession();
      driver = _FakeCaptureDriver();
      driver.microphoneCreateError = StateError('NotReadableError: mic busy');
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: permissionGate,
        driver: driver,
        videoProcessingPipeline: pipeline,
      );

      await localMediaSession.start(
        cameraEnabled: false,
        microphoneEnabled: true,
      );

      expect(
        localMediaSession.state.failureReasonCode,
        'local_media_capture.microphone_busy',
      );
      expect(
        _view(localMediaSession).status,
        LiveClassroomPermissionRecoveryStatus.microphoneBusy,
      );
    });

    test('retry camera restores camera and companion microphone', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: false,
        microphoneGranted: true,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );
      await localMediaSession.start();
      permissionGate.decision = const LocalMediaPermissionDecision.granted();
      var publishSyncCalls = 0;
      final observer = _RecordingPermissionObserver();
      final controller =
          LiveClassroomPermissionRecoveryController<_FakeTrack, _FakeTrack>(
            localMediaSession: localMediaSession,
            localMediaStateReader: () => localMediaSession.state,
            syncPublishedMedia: () async {
              publishSyncCalls += 1;
            },
            observer: observer,
          );

      await controller.retryCamera();

      expect(localMediaSession.state.hasCameraTrack, true);
      expect(localMediaSession.state.hasMicrophoneTrack, true);
      expect(publishSyncCalls, 1);
      expect(
        controller.state.phase,
        LiveClassroomPermissionRecoveryPhase.recovered,
      );
      expect(
        _view(localMediaSession, controller.state).status,
        LiveClassroomPermissionRecoveryStatus.cameraRecovered,
      );
      expect(
        observer.records.last.phase,
        LiveClassroomPermissionRecoveryPhase.recovered,
      );
    });

    test('retry microphone restores microphone and companion camera', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: true,
        microphoneGranted: false,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );
      await localMediaSession.start();
      permissionGate.decision = const LocalMediaPermissionDecision.granted();
      var publishSyncCalls = 0;
      final controller =
          LiveClassroomPermissionRecoveryController<_FakeTrack, _FakeTrack>(
            localMediaSession: localMediaSession,
            localMediaStateReader: () => localMediaSession.state,
            syncPublishedMedia: () async {
              publishSyncCalls += 1;
            },
            observer: _RecordingPermissionObserver(),
          );

      await controller.retryMicrophone();

      expect(localMediaSession.state.hasMicrophoneTrack, true);
      expect(localMediaSession.state.hasCameraTrack, true);
      expect(publishSyncCalls, 1);
      expect(
        controller.state.phase,
        LiveClassroomPermissionRecoveryPhase.recovered,
      );
      expect(
        _view(localMediaSession, controller.state).status,
        LiveClassroomPermissionRecoveryStatus.microphoneRecovered,
      );
    });

    test(
      'retry failure remains connected and exposes recovery state',
      () async {
        driver.cameraCreateError = StateError('NotReadableError: camera busy');
        await localMediaSession.start();
        var publishSyncCalls = 0;
        final controller =
            LiveClassroomPermissionRecoveryController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              localMediaStateReader: () => localMediaSession.state,
              syncPublishedMedia: () async {
                publishSyncCalls += 1;
              },
              observer: _RecordingPermissionObserver(),
            );

        await controller.retryCamera();

        expect(
          controller.state.phase,
          LiveClassroomPermissionRecoveryPhase.failed,
        );
        expect(localMediaSession.state.hasCameraTrack, false);
        expect(publishSyncCalls, 1);
        expect(
          _view(localMediaSession, controller.state).status,
          LiveClassroomPermissionRecoveryStatus.cameraBusy,
        );
      },
    );
  });
}

LiveClassroomPermissionRecoveryViewState _view(
  LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession, [
  LiveClassroomPermissionRecoveryState recoveryState =
      const LiveClassroomPermissionRecoveryState.initial(),
]) {
  return LiveClassroomPermissionRecoveryViewState.fromLocalMedia(
    runtimeEnabled: true,
    localMediaState: localMediaSession.state,
    recoveryState: recoveryState,
  );
}
