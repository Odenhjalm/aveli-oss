import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id, this.deviceId);

  final String id;
  final String deviceId;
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
  final List<_FakeTrack> cameraTracks = [];
  final List<_FakeTrack> microphoneTracks = [];
  Object? cameraCreateError;

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => devices;

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    final error = cameraCreateError;
    if (error != null) throw error;
    final track = _FakeTrack(
      'camera-track-${cameraTracks.length + 1}',
      deviceId,
    );
    cameraTracks.add(track);
    return track;
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    final track = _FakeTrack(
      'microphone-track-${microphoneTracks.length + 1}',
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
  Future<void> muteMicrophoneTrack(_FakeTrack track) async {}

  @override
  Future<void> unmuteMicrophoneTrack(_FakeTrack track) async {}
}

final class _RecordingRecoveryObserver
    implements LiveClassroomFailureRecoveryObserver {
  final List<LiveClassroomFailureRecoveryRecord> records = [];

  @override
  void record(
    LiveClassroomFailureRecoveryRecord record, {
    Object? error,
    StackTrace? stackTrace,
  }) {
    records.add(record);
  }
}

void main() {
  group('LiveClassroomFailureRecoveryPolicy', () {
    test('covers every required PR.4 failure kind', () {
      final matrix = LiveClassroomFailureRecoveryPolicy.matrix;

      expect(matrix, hasLength(LiveClassroomFailureKind.values.length));
      expect(
        matrix.map((plan) => plan.kind).toSet(),
        LiveClassroomFailureKind.values.toSet(),
      );
    });
  });

  group('LiveClassroomFailureRecoveryController', () {
    late _FakeCaptureDriver driver;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
    late _RecordingRecoveryObserver observer;
    late int publishSyncCalls;
    late int disableProcessingCalls;
    late int subscribeSyncCalls;
    late int cleanupCalls;

    setUp(() async {
      driver = _FakeCaptureDriver();
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: _FakePermissionGate(),
        driver: driver,
        videoProcessingPipeline: pipeline,
      );
      observer = _RecordingRecoveryObserver();
      publishSyncCalls = 0;
      disableProcessingCalls = 0;
      subscribeSyncCalls = 0;
      cleanupCalls = 0;
      await localMediaSession.start();
    });

    tearDown(() async {
      await localMediaSession.disposeSession();
      await pipeline.dispose();
    });

    test('recovers camera loss through local media and publish sync', () async {
      final firstTrack = localMediaSession.state.cameraTrack!.rawTrack;
      final subject = _subject(
        localMediaSession: localMediaSession,
        observer: observer,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
      );

      final record = await subject.recover(
        LiveClassroomFailureKind.cameraDeviceLost,
      );

      expect(record.outcome, LiveClassroomFailureRecoveryOutcome.recovered);
      expect(localMediaSession.state.hasCameraTrack, true);
      expect(localMediaSession.state.cameraTrack!.rawTrack, isNot(firstTrack));
      expect(firstTrack.disposed, true);
      expect(publishSyncCalls, 1);
      expect(
        observer.records.single.kind,
        LiveClassroomFailureKind.cameraDeviceLost,
      );
    });

    test('fails camera recovery closed to camera-off publish state', () async {
      driver.cameraCreateError = StateError('camera unavailable');
      final subject = _subject(
        localMediaSession: localMediaSession,
        observer: observer,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
      );

      final record = await subject.recover(
        LiveClassroomFailureKind.cameraInitializationFailure,
      );

      expect(
        record.outcome,
        LiveClassroomFailureRecoveryOutcome.fallbackApplied,
      );
      expect(localMediaSession.state.cameraEnabled, false);
      expect(localMediaSession.state.cameraTrack, isNull);
      expect(publishSyncCalls, 1);
    });

    test(
      'recovers microphone loss through local media and publish sync',
      () async {
        final firstTrack = localMediaSession.state.microphoneTrack!.rawTrack;
        final subject = _subject(
          localMediaSession: localMediaSession,
          observer: observer,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );

        final record = await subject.recover(
          LiveClassroomFailureKind.microphoneLost,
        );

        expect(record.outcome, LiveClassroomFailureRecoveryOutcome.recovered);
        expect(localMediaSession.state.hasMicrophoneTrack, true);
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          isNot(firstTrack),
        );
        expect(firstTrack.disposed, true);
        expect(publishSyncCalls, 1);
      },
    );

    test('processor failure falls back through disableProcessing', () async {
      final subject = _subject(
        localMediaSession: localMediaSession,
        observer: observer,
        disableProcessing: () async {
          disableProcessingCalls += 1;
        },
      );

      final record = await subject.recover(
        LiveClassroomFailureKind.backgroundImageRuntimeFailure,
      );

      expect(
        record.outcome,
        LiveClassroomFailureRecoveryOutcome.fallbackApplied,
      );
      expect(disableProcessingCalls, 1);
      expect(record.roomRemainsAlive, true);
    });

    test(
      'permission revocation disables local media and syncs publish',
      () async {
        final subject = _subject(
          localMediaSession: localMediaSession,
          observer: observer,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );

        final record = await subject.recover(
          LiveClassroomFailureKind.permissionRevokedDuringSession,
        );

        expect(
          record.outcome,
          LiveClassroomFailureRecoveryOutcome.fallbackApplied,
        );
        expect(localMediaSession.state.cameraEnabled, false);
        expect(localMediaSession.state.microphoneEnabled, false);
        expect(localMediaSession.state.cameraTrack, isNull);
        expect(localMediaSession.state.microphoneTrack, isNull);
        expect(publishSyncCalls, 1);
        expect(record.roomRemainsAlive, true);
      },
    );

    test(
      'publish and subscribe recovery stay inside existing sync paths',
      () async {
        final teacherSubject = _subject(
          observer: observer,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );
        final learnerSubject = _subject(
          observer: observer,
          syncSubscribe: () async {
            subscribeSyncCalls += 1;
          },
        );

        await teacherSubject.recover(
          LiveClassroomFailureKind.unexpectedPublishFailure,
        );
        await learnerSubject.recover(
          LiveClassroomFailureKind.unexpectedSubscribeFailure,
        );

        expect(publishSyncCalls, 1);
        expect(subscribeSyncCalls, 1);
      },
    );

    test('runtime exceptions execute deterministic cleanup', () async {
      final subject = _subject(
        observer: observer,
        cleanupRuntime: () async {
          cleanupCalls += 1;
        },
      );

      final record = await subject.recover(
        LiveClassroomFailureKind.runtimeException,
        reasonCode: 'live_classroom_runtime.teacher_start_failed',
      );

      expect(record.outcome, LiveClassroomFailureRecoveryOutcome.failedClosed);
      expect(record.roomRemainsAlive, false);
      expect(record.reasonCode, 'live_classroom_runtime.teacher_start_failed');
      expect(cleanupCalls, 1);
    });

    test(
      'transport and renderer recovery delegate to existing policies',
      () async {
        final subject = _subject(observer: observer);

        final transport = await subject.recover(
          LiveClassroomFailureKind.transportInterruption,
        );
        final renderer = await subject.recover(
          LiveClassroomFailureKind.rendererTrackLoss,
        );

        expect(
          transport.outcome,
          LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy,
        );
        expect(
          renderer.outcome,
          LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy,
        );
      },
    );
  });
}

LiveClassroomFailureRecoveryController<_FakeTrack, _FakeTrack> _subject({
  LocalMediaSession<_FakeTrack, _FakeTrack>? localMediaSession,
  required _RecordingRecoveryObserver observer,
  LiveClassroomRecoveryAction? syncPublishedMedia,
  LiveClassroomRecoveryAction? disableProcessing,
  LiveClassroomRecoveryAction? syncSubscribe,
  LiveClassroomRecoveryAction? cleanupRuntime,
}) {
  return LiveClassroomFailureRecoveryController<_FakeTrack, _FakeTrack>(
    localMediaSession: localMediaSession,
    localMediaStateReader: localMediaSession == null
        ? null
        : () => localMediaSession.state,
    syncPublishedMedia: syncPublishedMedia,
    disableProcessing: disableProcessing,
    syncSubscribe: syncSubscribe,
    cleanupRuntime: cleanupRuntime,
    observer: observer,
  );
}
