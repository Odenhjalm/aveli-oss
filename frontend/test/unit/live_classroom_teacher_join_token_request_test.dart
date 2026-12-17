import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';


final class _FakeTrack {
  _FakeTrack(this.id, this.deviceId);

  final String id;
  final String deviceId;
  bool disposed = false;
}

final class _GrantingPermissionGate implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    return const LocalMediaPermissionDecision.granted();
  }
}

final class _DenyingPermissionGate implements LocalMediaPermissionGate {
  const _DenyingPermissionGate({this.permanently = false});

  final bool permanently;

  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    return LocalMediaPermissionDecision(
      cameraGranted: false,
      microphoneGranted: false,
      cameraPermanentlyDenied: permanently,
      microphonePermanentlyDenied: permanently,
    );
  }
}

final class _ThrowingPermissionGate implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    throw StateError('permission subsystem unavailable');
  }
}

final class _CaptureDriver implements LocalMediaCaptureDriver<_FakeTrack, _FakeTrack> {
  _CaptureDriver({this.enumerateError, this.cameraError});

  final Object? enumerateError;
  final Object? cameraError;

  int cameraTracks = 0;
  int microphoneTracks = 0;

  static const List<LocalMediaDevice> _devices = [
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

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async {
    final error = enumerateError;
    if (error != null) throw error;
    return _devices;
  }

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    final error = cameraError;
    if (error != null) throw error;
    cameraTracks += 1;
    return _FakeTrack('raw-camera-$cameraTracks', deviceId);
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    microphoneTracks += 1;
    return _FakeTrack('microphone-$microphoneTracks', deviceId);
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

final class _PassthroughProcessor implements VideoProcessor<_FakeTrack, _FakeTrack> {
  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.none;

  @override
  Future<void> initialize() async {}

  @override
  Future<VideoProcessorResult<_FakeTrack, _FakeTrack>> process(
    VideoProcessingContext<_FakeTrack> context,
  ) async {
    final processed = _FakeTrack(
      'processed-${context.rawTrack.id}',
      context.deviceId,
    );
    return VideoProcessorResult<_FakeTrack, _FakeTrack>(
      context: context,
      processedTrack: processed,
      mode: mode,
      preservesRawTrackIdentity: false,
      disposeProcessedTrack: (track) => track.disposed = true,
    );
  }

  @override
  Future<void> dispose() async {}
}

final class _RecordingAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  final LiveClassroomTransportAuthorityRole role =
      LiveClassroomTransportAuthorityRole.host;
  final List<String> requestedClassroomIds = [];

  int get calls => requestedClassroomIds.length;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    requestedClassroomIds.add(classroomId);
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://livekit.test',
      authorization: 'provider-token-$calls',
      expiresAt: DateTime.utc(2026, 7, 30, 20, 30),
      role: role,
    );
  }
}

final class _RoomBoundary
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomTeacherPublishRoomBoundary<_FakeTrack, _FakeTrack> {
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  final List<LiveClassroomTransportConnectRequest> connectRequests = [];

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    connectRequests.add(request);
  }

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() async {
    await _events.close();
  }

  @override
  Future<LiveClassroomPublishedTrack> publishProcessedVideoTrack(
    _FakeTrack track,
  ) async {
    return LiveClassroomPublishedTrack(publicationId: 'video-${track.id}');
  }

  @override
  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(
    _FakeTrack track,
  ) async {
    return LiveClassroomPublishedTrack(publicationId: 'audio-${track.id}');
  }

  @override
  Future<void> unpublishVideoTrack(String publicationId) async {}

  @override
  Future<void> unpublishMicrophoneTrack(String publicationId) async {}

  @override
  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  }) async {}
}

final class _ManualTimer implements Timer {
  @override
  void cancel() {}

  @override
  bool get isActive => false;

  @override
  int get tick => 0;
}

final class _TeacherRuntimeOrdering implements LiveClassroomRuntimeController {
  _TeacherRuntimeOrdering({
    required LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession,
    required LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>
    publishController,
  }) : _localMediaSession = localMediaSession,
       _publishController = publishController;

  final LocalMediaSession<_FakeTrack, _FakeTrack> _localMediaSession;
  final LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>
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

final class _TeacherJoinHarness {
  _TeacherJoinHarness({
    LocalMediaPermissionGate? permissionGate,
    _CaptureDriver? captureDriver,
  }) : authoritySource = _RecordingAuthoritySource(),
       roomBoundary = _RoomBoundary(),
       driver = captureDriver ?? _CaptureDriver() {
    pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
      processor: _PassthroughProcessor(),
    );
    localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
      permissionGate: permissionGate ?? _GrantingPermissionGate(),
      driver: driver,
      videoProcessingPipeline: pipeline,
    );
    transportController = LiveClassroomTransportController(
      classroomId: 'classroom-1',
      authoritySource: authoritySource,
      roomBoundary: roomBoundary,
      enabled: true,
      clock: () => DateTime.utc(2026, 7, 30, 19, 27),
      timerFactory: (_, _) => _ManualTimer(),
      delay: (_) async {},
    );
    publishController =
        LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>(
          transportController: transportController,
          localMediaSession: localMediaSession,
          videoProcessingPipeline: pipeline,
          publishBoundary: roomBoundary,
          enabled: true,
        );
    joinController = LiveClassroomJoinController(
      gatheringId: 'gathering-1',
      runtimeController: _TeacherRuntimeOrdering(
        localMediaSession: localMediaSession,
        publishController: publishController,
      ),
      transportController: transportController,
    );
  }

  final _RecordingAuthoritySource authoritySource;
  final _RoomBoundary roomBoundary;
  final _CaptureDriver driver;
  late final VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
  late final LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
  late final LiveClassroomTransportController transportController;
  late final LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>
  publishController;
  late final LiveClassroomJoinController joinController;

  Future<void> dispose() async {
    await publishController.disposePublish();
    await localMediaSession.disposeSession();
    await transportController.disposeTransport();
  }
}

void main() {
  group('(a) the teacher join actually issues the token request', () {
    test('a join press reaches the transport authority exactly once', () async {
      final harness = _TeacherJoinHarness();
      addTearDown(harness.dispose);

      expect(harness.authoritySource.calls, 0);

      await harness.joinController.join();

      expect(harness.authoritySource.calls, 1);
      expect(harness.authoritySource.requestedClassroomIds, ['classroom-1']);
      expect(harness.transportController.state.hasHostAuthority, true);
      expect(harness.transportController.state.isConnected, true);
      expect(harness.roomBoundary.connectRequests, hasLength(1));
      expect(
        harness.joinController.state.phase,
        LiveClassroomJoinPhase.joined,
      );
    });

    test('a repeated press does not mint a second token', () async {
      final harness = _TeacherJoinHarness();
      addTearDown(harness.dispose);

      await harness.joinController.join();
      await harness.joinController.join();

      expect(harness.authoritySource.calls, 1);
      expect(harness.roomBoundary.connectRequests, hasLength(1));
    });
  });

  group('(b) the media swallow contract cannot suppress the token request', () {
    test('start() does not throw when permissions are denied', () async {
      final harness = _TeacherJoinHarness(
        permissionGate: const _DenyingPermissionGate(),
      );
      addTearDown(harness.dispose);

      await expectLater(harness.localMediaSession.start(), completes);
    });

    test('start() does not throw when permissions are permanently denied', () async {
      final harness = _TeacherJoinHarness(
        permissionGate: const _DenyingPermissionGate(permanently: true),
      );
      addTearDown(harness.dispose);

      await expectLater(harness.localMediaSession.start(), completes);
    });

    test('start() does not throw when the permission gate itself throws', () async {
      final harness = _TeacherJoinHarness(
        permissionGate: _ThrowingPermissionGate(),
      );
      addTearDown(harness.dispose);

      await expectLater(harness.localMediaSession.start(), completes);
    });

    test('start() does not throw when camera capture fails', () async {
      final harness = _TeacherJoinHarness(
        captureDriver: _CaptureDriver(
          cameraError: StateError('camera in use by another application'),
        ),
      );
      addTearDown(harness.dispose);

      await expectLater(harness.localMediaSession.start(), completes);
    });

    test('start() does not throw when device enumeration fails', () async {
      final harness = _TeacherJoinHarness(
        captureDriver: _CaptureDriver(
          enumerateError: StateError('enumerateDevices unavailable'),
        ),
      );
      addTearDown(harness.dispose);

      await expectLater(harness.localMediaSession.start(), completes);
    });

    test('a denied camera still issues the host token and connects', () async {
      final harness = _TeacherJoinHarness(
        permissionGate: const _DenyingPermissionGate(),
      );
      addTearDown(harness.dispose);

      await harness.joinController.join();

      expect(harness.authoritySource.calls, 1);
      expect(harness.transportController.state.hasHostAuthority, true);
      expect(harness.transportController.state.isConnected, true);
      expect(
        harness.joinController.state.phase,
        LiveClassroomJoinPhase.joined,
      );
    });

    test('a failing camera capture still issues the host token', () async {
      final harness = _TeacherJoinHarness(
        captureDriver: _CaptureDriver(
          cameraError: StateError('camera in use by another application'),
        ),
      );
      addTearDown(harness.dispose);

      await harness.joinController.join();

      expect(harness.authoritySource.calls, 1);
      expect(harness.transportController.state.isConnected, true);
    });
  });
}
