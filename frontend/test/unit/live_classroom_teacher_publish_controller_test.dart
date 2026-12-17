import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/background_blur_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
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
    implements
        LocalMediaCaptureDriver<_FakeTrack, _FakeTrack>,
        LocalTrackLiveness {
  @override
  bool isStopped(Object track) => (track as _FakeTrack).disposed;

  Completer<void>? microphoneCreateBarrier;

  final List<LocalMediaDevice> devices = const [
    LocalMediaDevice(
      id: 'camera-1',
      label: 'Camera 1',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'camera-2',
      label: 'Camera 2',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'microphone-1',
      label: 'Microphone 1',
      kind: LocalMediaDeviceKind.microphone,
    ),
    LocalMediaDevice(
      id: 'microphone-2',
      label: 'Microphone 2',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];

  final List<_FakeTrack> cameraTracks = [];
  final List<_FakeTrack> microphoneTracks = [];

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => devices;

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    final track = _FakeTrack('raw-camera-${cameraTracks.length + 1}', deviceId);
    cameraTracks.add(track);
    return track;
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    await microphoneCreateBarrier?.future;
    final track = _FakeTrack(
      'microphone-${microphoneTracks.length + 1}',
      deviceId,
    );
    microphoneTracks.add(track);
    return track;
  }

  Object? disposeCameraError;

  @override
  Future<void> disposeCameraTrack(_FakeTrack track) async {
    final error = disposeCameraError;
    if (error != null) throw error;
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

final class _FakeVideoEffectsDriver
    implements VideoEffectsTrackDriver<_FakeTrack> {
  int initializeCalls = 0;
  int processCalls = 0;
  int disposeProcessedTrackCalls = 0;
  int disposeCalls = 0;
  final List<VirtualBackgroundMode> switchedModes = [];
  Object? processError;

  @override
  bool get isSupported => true;

  @override
  Future<void> initialize(VideoEffectsConfiguration configuration) async {
    initializeCalls += 1;
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    processCalls += 1;
    final error = processError;
    if (error != null) throw error;
    return _FakeTrack('effects-${rawTrack.id}', rawTrack.deviceId);
  }

  @override
  Future<void> switchTo(VideoEffectsConfiguration configuration) async {
    switchedModes.add(configuration.mode);
  }

  @override
  Future<void> disposeProcessedTrack(_FakeTrack track) async {
    disposeProcessedTrackCalls += 1;
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {
    disposeCalls += 1;
  }
}

final class _ProcessedTrackProcessor
    implements VideoProcessor<_FakeTrack, _FakeTrack> {
  final List<_FakeTrack> processedTracks = [];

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
    processedTracks.add(processed);
    return VideoProcessorResult<_FakeTrack, _FakeTrack>(
      context: context,
      processedTrack: processed,
      mode: mode,
      preservesRawTrackIdentity: false,
      disposeProcessedTrack: (track) {
        track.disposed = true;
      },
    );
  }

  @override
  Future<void> dispose() async {}
}

final class _FakeBackgroundBlurDriver
    implements BackgroundBlurTrackDriver<_FakeTrack> {
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedProcessedTracks = [];

  @override
  bool get isSupported => true;

  @override
  Future<void> initialize(BackgroundBlurConfiguration configuration) async {}

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    final processed = _FakeTrack(
      'blurred-${rawTrack.id}-${processedTracks.length + 1}',
      rawTrack.deviceId,
    );
    processedTracks.add(processed);
    return processed;
  }

  @override
  Future<void> disposeProcessedTrack(_FakeTrack track) async {
    disposedProcessedTracks.add(track);
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {}
}

final class _FakeBackgroundImageReplacementDriver
    implements BackgroundImageReplacementTrackDriver<_FakeTrack> {
  final List<BackgroundImageReplacementConfiguration> configurations = [];
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedProcessedTracks = [];

  @override
  bool get isSupported => true;

  @override
  Future<void> initialize(
    BackgroundImageReplacementConfiguration configuration,
  ) async {
    configurations.add(configuration);
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    final assetId = configurations.last.asset.id;
    final processed = _FakeTrack(
      'image-$assetId-${rawTrack.id}-${processedTracks.length + 1}',
      rawTrack.deviceId,
    );
    processedTracks.add(processed);
    return processed;
  }

  @override
  Future<void> disposeProcessedTrack(_FakeTrack track) async {
    disposedProcessedTracks.add(track);
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {}
}

final class _FakeAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  LiveClassroomTransportAuthorityRole role =
      LiveClassroomTransportAuthorityRole.host;
  int calls = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    calls += 1;
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://livekit.test',
      authorization: 'provider-token-$calls',
      expiresAt: DateTime.utc(2026, 7, 3, 12, 30 + calls),
      role: role,
    );
  }
}

final class _FakePublishRoomBoundary
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomTeacherPublicationPresenceBoundary,
        LiveClassroomTeacherPublishRoomBoundary<_FakeTrack, _FakeTrack> {
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();

  final List<LiveClassroomTransportConnectRequest> connectRequests = [];
  final List<_FakeTrack> publishedVideos = [];
  final List<_FakeTrack> publishedAudios = [];
  final List<String> unpublishedVideos = [];
  final List<String> unpublishedAudios = [];
  final List<({String publicationId, bool muted})> microphoneMuteUpdates = [];
  int disconnectCalls = 0;
  int disposeCalls = 0;
  Object? publishVideoError;
  Object? publishAudioError;
  Object? unpublishVideoError;
  Object? unpublishAudioError;
  Completer<void>? videoUnpublishBarrier;
  Completer<void>? audioUnpublishBarrier;
  Completer<void>? videoPublishBarrier;
  Completer<void>? audioPublishBarrier;
  Completer<void>? videoPublishStarted;
  Completer<void>? audioPublishStarted;
  int videoPublishCalls = 0;
  int audioPublishCalls = 0;
  bool disposeAudioOnUnpublish = false;
  final Map<String, _FakeTrack> audioPublications = {};

  final Set<String> lostPublications = {};

  @override
  bool isPublished(String publicationId) =>
      !lostPublications.contains(publicationId);

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  final List<Object?> connectScript = [];

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    connectRequests.add(request);
    final error = connectScript.isEmpty ? null : connectScript.removeAt(0);
    if (error != null) throw error;
  }

  @override
  Future<void> disconnect() async {
    disconnectCalls += 1;
  }

  @override
  Future<void> dispose() async {
    disposeCalls += 1;
    await _events.close();
  }

  @override
  Future<LiveClassroomPublishedTrack> publishProcessedVideoTrack(
    _FakeTrack track,
  ) async {
    videoPublishCalls += 1;
    final started = videoPublishStarted;
    if (started != null && !started.isCompleted) started.complete();
    await videoPublishBarrier?.future;
    final error = publishVideoError;
    if (error != null) throw error;
    publishedVideos.add(track);
    return LiveClassroomPublishedTrack(
      publicationId: 'video-publication-${publishedVideos.length}',
    );
  }

  @override
  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(
    _FakeTrack track,
  ) async {
    audioPublishCalls += 1;
    final started = audioPublishStarted;
    if (started != null && !started.isCompleted) started.complete();
    await audioPublishBarrier?.future;
    final error = publishAudioError;
    if (error != null) throw error;
    publishedAudios.add(track);
    final id = 'audio-publication-${publishedAudios.length}';
    audioPublications[id] = track;
    return LiveClassroomPublishedTrack(publicationId: id);
  }

  @override
  Future<void> unpublishVideoTrack(String publicationId) async {
    await videoUnpublishBarrier?.future;
    final error = unpublishVideoError;
    if (error != null) throw error;
    unpublishedVideos.add(publicationId);
  }

  @override
  Future<void> unpublishMicrophoneTrack(String publicationId) async {
    await audioUnpublishBarrier?.future;
    final error = unpublishAudioError;
    if (error != null) throw error;
    unpublishedAudios.add(publicationId);
    final track = audioPublications.remove(publicationId);
    if (disposeAudioOnUnpublish && track != null) track.disposed = true;
  }

  @override
  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  }) async {
    microphoneMuteUpdates.add((publicationId: publicationId, muted: muted));
  }

  void emitTransportEvent(LiveClassroomTransportRoomEvent event) {
    _events.add(event);
  }
}

void main() {
  group('LiveClassroomTeacherPublishController', () {
    late _FakeAuthoritySource authoritySource;
    late _FakePublishRoomBoundary roomBoundary;
    late _FakeCaptureDriver captureDriver;
    late _ProcessedTrackProcessor processor;
    late List<_ManualTimer> transportTimers;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> processingPipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
    late LiveClassroomTransportController transportController;
    late LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack> subject;
    late List<TeacherPresenceQualityDiagnostic> diagnostics;

    setUp(() {
      authoritySource = _FakeAuthoritySource();
      roomBoundary = _FakePublishRoomBoundary();
      captureDriver = _FakeCaptureDriver();
      processor = _ProcessedTrackProcessor();
      diagnostics = <TeacherPresenceQualityDiagnostic>[];
      transportTimers = <_ManualTimer>[];
      processingPipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
        processor: processor,
      );
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: _FakePermissionGate(),
        driver: captureDriver,
        videoProcessingPipeline: processingPipeline,
      );
      transportController = LiveClassroomTransportController(
        classroomId: 'classroom-1',
        authoritySource: authoritySource,
        roomBoundary: roomBoundary,
        enabled: true,
        clock: () => DateTime.utc(2026, 7, 3, 12),
        timerFactory: (duration, callback) {
          final timer = _ManualTimer(duration, callback);
          transportTimers.add(timer);
          return timer;
        },
        delay: (_) async {},
      );
      subject = LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>(
        transportController: transportController,
        localMediaSession: localMediaSession,
        videoProcessingPipeline: processingPipeline,
        publishBoundary: roomBoundary,
        enabled: true,
        diagnosticsSink: diagnostics.add,
      );
    });

    tearDown(() async {
      await subject.disposePublish();
      await localMediaSession.disposeSession();
      await transportController.disposeTransport();
    });

    test('does not connect or publish when feature flag is disabled', () async {
      final disabled =
          LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>(
            transportController: transportController,
            localMediaSession: localMediaSession,
            videoProcessingPipeline: processingPipeline,
            publishBoundary: roomBoundary,
            enabled: false,
          );

      await disabled.start();

      expect(disabled.state.phase, LiveClassroomTeacherPublishPhase.disabled);
      expect(authoritySource.calls, 0);
      expect(roomBoundary.publishedVideos, isEmpty);
      await disabled.disposePublish();
    });

    test(
      'teacher joins room and publishes processed video plus microphone',
      () async {
        await localMediaSession.start();
        final cameraSlot = localMediaSession.state.cameraTrack!;

        await subject.start();

        expect(transportController.state.isConnected, true);
        expect(roomBoundary.connectRequests, hasLength(1));
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
        expect(
          roomBoundary.publishedVideos.single,
          same(cameraSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.single,
          isNot(same(cameraSlot.rawTrack)),
        );
        expect(
          roomBoundary.publishedAudios.single,
          same(localMediaSession.state.microphoneTrack!.rawTrack),
        );
        expect(subject.state.publishedVideoTrackId, cameraSlot.id);
        expect(processingPipeline.activeMode, VirtualBackgroundMode.none);
      },
    );

    test(
      'emits publish sync diagnostics for processed video publication',
      () async {
        await localMediaSession.start();

        await subject.start();

        final publishSync = diagnostics.lastWhere(
          (event) =>
              event.eventName == 'teacher_presence_publish_sync_completed',
        );
        expect(publishSync.outcome, 'success');
        expect(publishSync.toData(), containsPair('video_action', 'published'));
        expect(
          publishSync.toData(),
          containsPair('active_processing_mode', 'none'),
        );
        expect(
          diagnostics.map((event) => event.eventName),
          contains('teacher_presence_publish_video_sync_completed'),
        );
      },
    );

    test(
      'authority renewal keeps published media alive without reconnect',
      () async {
        await localMediaSession.start();
        await subject.start();
        final publishedVideo = roomBoundary.publishedVideos.single;
        final publishedAudio = roomBoundary.publishedAudios.single;

        _timerWithDuration(transportTimers, const Duration(minutes: 29)).fire();
        await _flushAsync();

        expect(transportController.state.isConnected, true);
        expect(authoritySource.calls, 2);
        expect(roomBoundary.connectRequests, hasLength(1));
        expect(roomBoundary.disconnectCalls, 0);
        expect(roomBoundary.unpublishedVideos, isEmpty);
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(roomBoundary.publishedVideos, hasLength(1));
        expect(roomBoundary.publishedVideos.single, same(publishedVideo));
        expect(roomBoundary.publishedAudios, hasLength(1));
        expect(roomBoundary.publishedAudios.single, same(publishedAudio));
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      },
    );

    test('go-live survives connections that fail before one holds', () async {
      roomBoundary.connectScript.addAll([
        StateError('join timed out'),
        StateError('join timed out'),
        null,
      ]);
      await localMediaSession.start();
      final cameraSlot = localMediaSession.state.cameraTrack!;

      await subject.start();

      expect(roomBoundary.connectRequests, hasLength(3));
      expect(authoritySource.calls, 3);
      expect(transportController.state.isConnected, true);
      expect(transportController.state.reconnectAttempt, 0);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      expect(
        roomBoundary.publishedVideos.single,
        same(cameraSlot.processedTrack),
      );
      expect(roomBoundary.publishedAudios, hasLength(1));
    });

    test('go-live that never connects ends unpublished', () async {
      roomBoundary.connectScript.addAll(
        List<Object?>.generate(8, (_) => StateError('provider unreachable')),
      );
      await localMediaSession.start();

      await subject.start();

      expect(roomBoundary.connectRequests, hasLength(4));
      expect(transportController.state.isConnected, false);
      expect(
        transportController.state.failureReasonCode,
        startsWith('$liveClassroomTransportConnectFailedReasonPrefix.'),
      );
      expect(roomBoundary.publishedVideos, isEmpty);
      expect(roomBoundary.publishedAudios, isEmpty);
      expect(
        subject.state.phase,
        LiveClassroomTeacherPublishPhase.waitingForTransport,
      );
    });

    test('participant authority cannot publish teacher media', () async {
      authoritySource.role = LiveClassroomTransportAuthorityRole.participant;
      await localMediaSession.start();

      await subject.start();

      expect(transportController.state.isConnected, true);
      expect(transportController.state.hasHostAuthority, false);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_teacher_publish.host_required',
      );
      expect(roomBoundary.publishedVideos, isEmpty);
      expect(roomBoundary.publishedAudios, isEmpty);
    });

    test('unpublishes video and audio before disconnecting', () async {
      await localMediaSession.start();
      await subject.start();

      await subject.disconnect();

      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
      expect(roomBoundary.disconnectCalls, 1);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.unpublished);
    });

    test('reconnect republishes a FRESH camera track, not the dead one', () async {
      await localMediaSession.start();
      await subject.start();
      final deadSlot = localMediaSession.state.cameraTrack!;

      await subject.restoreAfterTransportReconnect();

      final freshSlot = localMediaSession.state.cameraTrack!;
      expect(
        freshSlot.rawTrack,
        isNot(same(deadSlot.rawTrack)),
        reason: 'the reconnect must re-acquire the camera, not reuse it',
      );
      expect(roomBoundary.publishedVideos.last, same(freshSlot.processedTrack));
      expect(
        roomBoundary.publishedVideos.last,
        isNot(same(deadSlot.processedTrack)),
        reason: 'the dead track must never reach the wire',
      );
      expect(subject.state.publishedVideoTrackId, freshSlot.id);
    });

    test('camera replacement republishes processed video only', () async {
      await localMediaSession.start();
      await subject.start();

      await localMediaSession.selectCamera('camera-2');
      final nextCameraSlot = localMediaSession.state.cameraTrack!;
      await subject.syncWithCurrentMedia();

      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.publishedVideos, hasLength(2));
      expect(
        roomBoundary.publishedVideos.last,
        same(nextCameraSlot.processedTrack),
      );
      expect(
        roomBoundary.publishedVideos.last,
        isNot(same(nextCameraSlot.rawTrack)),
      );
      expect(roomBoundary.publishedAudios, hasLength(1));
      expect(subject.state.publishedVideoTrackId, nextCameraSlot.id);
    });

    test(
      'pre-live blur preview track is published unchanged on live start',
      () async {
        await localMediaSession.start();
        final blurDriver = _FakeBackgroundBlurDriver();
        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(blurSupported: true),
              backgroundBlurProcessorFactory: () {
                return BackgroundBlurProcessor<_FakeTrack>(
                  configuration: teacherPresenceBackgroundBlurConfiguration,
                  driver: blurDriver,
                );
              },
              backgroundImageReplacementProcessorFactory: (asset) {
                return BackgroundImageReplacementProcessor<_FakeTrack>(
                  driver: _FakeBackgroundImageReplacementDriver(),
                  configuration: BackgroundImageReplacementConfiguration(
                    maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    asset: asset,
                  ),
                );
              },
            );

        await modeController.enableBackgroundBlur();
        final previewSlot = localMediaSession.state.cameraTrack!;

        await subject.start();

        expect(modeController.state.activeMode, VirtualBackgroundMode.blur);
        expect(
          roomBoundary.publishedVideos.single,
          same(previewSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.single.id,
          'blurred-raw-camera-1-1',
        );
        expect(captureDriver.cameraTracks, hasLength(1));
        expect(subject.state.publishedVideoTrackId, previewSlot.id);

        await modeController.disposeController();
      },
    );

    test(
      'pre-live background image preview track is published unchanged on live start',
      () async {
        await localMediaSession.start();
        final imageDriver = _FakeBackgroundImageReplacementDriver();
        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(
                blurSupported: true,
                imageSupported: true,
              ),
              backgroundBlurProcessorFactory: () {
                return BackgroundBlurProcessor<_FakeTrack>(
                  configuration: teacherPresenceBackgroundBlurConfiguration,
                  driver: _FakeBackgroundBlurDriver(),
                );
              },
              backgroundImageReplacementProcessorFactory: (asset) {
                return BackgroundImageReplacementProcessor<_FakeTrack>(
                  driver: imageDriver,
                  configuration: BackgroundImageReplacementConfiguration(
                    maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    asset: asset,
                  ),
                );
              },
            );

        await modeController.enableBackgroundImageReplacement(
          _backgroundAsset('studio-blue'),
        );
        final previewSlot = localMediaSession.state.cameraTrack!;

        await subject.start();

        expect(modeController.state.activeMode, VirtualBackgroundMode.image);
        expect(
          roomBoundary.publishedVideos.single,
          same(previewSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.single.id,
          'image-studio-blue-raw-camera-1-1',
        );
        expect(imageDriver.configurations.single.asset.id, 'studio-blue');
        expect(captureDriver.cameraTracks, hasLength(1));
        expect(subject.state.publishedVideoTrackId, previewSlot.id);

        await modeController.disposeController();
      },
    );

    test(
      'persistent image and blur keep publication; camera restores raw once without touching audio',
      () async {
        await localMediaSession.start();
        await subject.start();
        final microphoneSlot = localMediaSession.state.microphoneTrack!;
        final audioPublicationId = subject.state.audioPublicationId;
        final effectsDriver = _FakeVideoEffectsDriver();
        var processorCreations = 0;

        VideoEffectsProcessor<_FakeTrack> createEffectsProcessor(
          VirtualBackgroundMode mode, {
          BackgroundImageAsset? asset,
        }) {
          processorCreations += 1;
          return VideoEffectsProcessor<_FakeTrack>(
            driver: effectsDriver,
            configuration: VideoEffectsConfiguration(
              mode: mode,
              blurRadius: teacherPresenceBlurRadius,
              maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
              imageUrl: asset?.imageUrl,
              backgroundAssetId: asset?.id,
            ),
          );
        }

        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(
                blurSupported: true,
                imageSupported: true,
              ),
              backgroundBlurProcessorFactory: () =>
                  createEffectsProcessor(VirtualBackgroundMode.blur),
              backgroundImageReplacementProcessorFactory: (asset) =>
                  createEffectsProcessor(
                    VirtualBackgroundMode.image,
                    asset: asset,
                  ),
            );
        addTearDown(modeController.disposeController);

        await modeController.enableBackgroundBlur();
        await subject.syncWithCurrentMedia();
        final effectsSlot = localMediaSession.state.cameraTrack!;
        final effectsResult = processingPipeline.currentResult;
        final effectsPublicationId = subject.state.videoPublicationId;
        expect(roomBoundary.publishedVideos, hasLength(2));
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);

        for (final nextMode in [
          VirtualBackgroundMode.image,
          VirtualBackgroundMode.blur,
        ]) {
          switch (nextMode) {
            case VirtualBackgroundMode.image:
              await modeController.enableBackgroundImageReplacement(
                _backgroundAsset('studio-blue'),
              );
            case VirtualBackgroundMode.blur:
              await modeController.enableBackgroundBlur();
            case VirtualBackgroundMode.none:
            case VirtualBackgroundMode.unsupported:
              fail('Only active effects retain the processed publication.');
          }
          await subject.syncWithCurrentMedia();
          final currentSlot = localMediaSession.state.cameraTrack!;
          expect(currentSlot.id, effectsSlot.id);
          expect(currentSlot.rawTrack, same(effectsSlot.rawTrack));
          expect(currentSlot.processedTrack, same(effectsSlot.processedTrack));
          expect(currentSlot.processingMode, nextMode);
          expect(modeController.state.activeMode, nextMode);
          expect(processingPipeline.currentResult, same(effectsResult));
          expect(processingPipeline.activeProcessorCount, 1);
          expect(subject.state.publishedVideoTrackId, effectsSlot.id);
          expect(subject.state.videoPublicationId, effectsPublicationId);
          expect(roomBoundary.publishedVideos, hasLength(2));
          expect(
            roomBoundary.publishedVideos.last,
            same(effectsSlot.processedTrack),
          );
          expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
          expect(roomBoundary.publishedAudios, hasLength(1));
          expect(roomBoundary.unpublishedAudios, isEmpty);
          expect(effectsSlot.processedTrack.disposed, false);
          expect(effectsDriver.disposeProcessedTrackCalls, 0);
          expect(effectsDriver.disposeCalls, 0);
        }

        expect(effectsDriver.switchedModes, [
          VirtualBackgroundMode.image,
          VirtualBackgroundMode.blur,
        ]);
        expect(processorCreations, 1);
        expect(effectsDriver.initializeCalls, 1);
        expect(effectsDriver.processCalls, 1);
        expect(captureDriver.cameraTracks, hasLength(1));

        await modeController.disableBackgroundBlur();
        await subject.syncWithCurrentMedia();
        final rawSlot = localMediaSession.state.cameraTrack!;
        expect(rawSlot.id, isNot(effectsSlot.id));
        expect(rawSlot.rawTrack, same(effectsSlot.rawTrack));
        expect(rawSlot.processedTrack, same(rawSlot.rawTrack));
        expect(rawSlot.processingMode, VirtualBackgroundMode.none);
        expect(modeController.hasRestoredNone, isTrue);
        expect(processingPipeline.currentResult, isNot(same(effectsResult)));
        expect(processingPipeline.currentResult!.preservesRawTrackIdentity, true);
        expect(subject.state.publishedVideoTrackId, rawSlot.id);
        expect(subject.state.videoPublicationId, isNot(effectsPublicationId));
        expect(roomBoundary.publishedVideos, hasLength(3));
        expect(roomBoundary.publishedVideos.last, same(rawSlot.rawTrack));
        expect(roomBoundary.unpublishedVideos, [
          'video-publication-1',
          effectsPublicationId,
        ]);
        expect(effectsSlot.processedTrack.disposed, true);
        expect(rawSlot.rawTrack.disposed, false);
        expect(effectsDriver.disposeProcessedTrackCalls, 1);
        expect(effectsDriver.disposeCalls, 1);

        await modeController.disableBackgroundBlur();
        await subject.syncWithCurrentMedia();
        expect(localMediaSession.state.cameraTrack!.id, rawSlot.id);
        expect(roomBoundary.publishedVideos, hasLength(3));
        expect(roomBoundary.unpublishedVideos, hasLength(2));
        expect(captureDriver.cameraTracks, hasLength(1));
        expect(localMediaSession.state.microphoneTrack, same(microphoneSlot));
        expect(subject.state.audioPublicationId, audioPublicationId);
        expect(roomBoundary.publishedAudios, [microphoneSlot.rawTrack]);
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(microphoneSlot.rawTrack.disposed, false);
        expect(effectsDriver.disposeProcessedTrackCalls, 1);
        expect(effectsDriver.disposeCalls, 1);

        await subject.disposePublish();
        await localMediaSession.disposeSession();
        await processingPipeline.dispose();
        await modeController.disposeController();
        expect(effectsDriver.disposeProcessedTrackCalls, 1);
        expect(effectsDriver.disposeCalls, 1);
      },
    );

    test('background blur republishes the processed pipeline track', () async {
      await localMediaSession.start();
      await subject.start();
      final blurDriver = _FakeBackgroundBlurDriver();
      final modeController =
          VideoProcessingModeController<_FakeTrack, _FakeTrack>(
            localMediaSession: localMediaSession,
            videoProcessingPipeline: processingPipeline,
            capability: _videoProcessingCapability(blurSupported: true),
            backgroundBlurProcessorFactory: () {
              return BackgroundBlurProcessor<_FakeTrack>(
                configuration: teacherPresenceBackgroundBlurConfiguration,
                driver: blurDriver,
              );
            },
            backgroundImageReplacementProcessorFactory: (asset) {
              return BackgroundImageReplacementProcessor<_FakeTrack>(
                driver: _FakeBackgroundImageReplacementDriver(),
                configuration: BackgroundImageReplacementConfiguration(
                  maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                  asset: asset,
                ),
              );
            },
          );

      await modeController.enableBackgroundBlur();
      final blurredSlot = localMediaSession.state.cameraTrack!;
      await subject.syncWithCurrentMedia();

      expect(modeController.state.activeMode, VirtualBackgroundMode.blur);
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.publishedVideos, hasLength(2));
      expect(
        roomBoundary.publishedVideos.last,
        same(blurredSlot.processedTrack),
      );
      expect(roomBoundary.publishedVideos.last.id, 'blurred-raw-camera-1-1');
      expect(subject.state.publishedVideoTrackId, blurredSlot.id);

      await modeController.disposeController();
    });

    test(
      'background image replacement republishes the processed pipeline track',
      () async {
        await localMediaSession.start();
        await subject.start();
        final imageDriver = _FakeBackgroundImageReplacementDriver();
        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(
                blurSupported: true,
                imageSupported: true,
              ),
              backgroundBlurProcessorFactory: () {
                return BackgroundBlurProcessor<_FakeTrack>(
                  configuration: teacherPresenceBackgroundBlurConfiguration,
                  driver: _FakeBackgroundBlurDriver(),
                );
              },
              backgroundImageReplacementProcessorFactory: (asset) {
                return BackgroundImageReplacementProcessor<_FakeTrack>(
                  driver: imageDriver,
                  configuration: BackgroundImageReplacementConfiguration(
                    maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    asset: asset,
                  ),
                );
              },
            );

        await modeController.enableBackgroundImageReplacement(
          _backgroundAsset('studio-blue'),
        );
        final firstImageSlot = localMediaSession.state.cameraTrack!;
        await subject.syncWithCurrentMedia();
        await modeController.switchBackgroundImage(
          _backgroundAsset('library-green'),
        );
        final secondImageSlot = localMediaSession.state.cameraTrack!;
        await subject.syncWithCurrentMedia();

        expect(modeController.state.activeMode, VirtualBackgroundMode.image);
        expect(roomBoundary.unpublishedVideos, [
          'video-publication-1',
          'video-publication-2',
        ]);
        expect(roomBoundary.publishedVideos, hasLength(3));
        expect(
          roomBoundary.publishedVideos[1],
          same(firstImageSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos[1].id,
          'image-studio-blue-raw-camera-1-1',
        );
        expect(
          roomBoundary.publishedVideos.last,
          same(secondImageSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.last.id,
          'image-library-green-raw-camera-1-2',
        );
        expect(
          roomBoundary.publishedVideos.last,
          isNot(same(secondImageSlot.rawTrack)),
        );
        expect(imageDriver.configurations.map((config) => config.asset.id), [
          'studio-blue',
          'library-green',
        ]);
        expect(subject.state.publishedVideoTrackId, secondImageSlot.id);

        await modeController.disposeController();
      },
    );

    test('microphone replacement republishes audio only', () async {
      await localMediaSession.start();
      await subject.start();

      await localMediaSession.selectMicrophone('microphone-2');
      final nextMicrophoneSlot = localMediaSession.state.microphoneTrack!;
      await subject.syncWithCurrentMedia();

      expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
      expect(roomBoundary.publishedAudios, hasLength(2));
      expect(
        roomBoundary.publishedAudios.last,
        same(nextMicrophoneSlot.rawTrack),
      );
      expect(roomBoundary.publishedVideos, hasLength(1));
      expect(subject.state.publishedAudioTrackId, nextMicrophoneSlot.id);
    });

    test(
      'microphone mute and unmute update the published audio track',
      () async {
        await localMediaSession.start();
        await subject.start();

        await localMediaSession.setMicrophoneMuted(true);
        await subject.syncWithCurrentMedia();
        await localMediaSession.setMicrophoneMuted(false);
        await subject.syncWithCurrentMedia();

        expect(roomBoundary.publishedAudios, hasLength(1));
        expect(roomBoundary.microphoneMuteUpdates, [
          (publicationId: 'audio-publication-1', muted: false),
          (publicationId: 'audio-publication-1', muted: true),
          (publicationId: 'audio-publication-1', muted: false),
        ]);
      },
    );

    test(
      'ordinary video publish failure preserves published microphone',
      () async {
        await localMediaSession.start();
        await subject.start();
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        roomBoundary.disposeAudioOnUnpublish = true;
        await localMediaSession.selectCamera('camera-2');
        roomBoundary.publishVideoError = StateError(
          'ordinary SDK video failure',
        );

        await subject.syncWithCurrentMedia();

        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
        expect(
          subject.state.failureReasonCode,
          'live_classroom_teacher_publish.publish_failed',
        );
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(roomBoundary.publishedAudios, [microphone]);
        expect(microphone.disposed, false);
        expect(subject.state.audioPublicationId, 'audio-publication-1');
        expect(transportController.state.isConnected, true);
        expect(roomBoundary.disconnectCalls, 0);
        expect(diagnostics.last.outcome, 'failure');

        roomBoundary.publishVideoError = null;
        await subject.syncWithCurrentMedia();
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
        expect(roomBoundary.publishedAudios, [microphone]);
      },
    );

    test(
      'initial video failure still publishes the working microphone',
      () async {
        await localMediaSession.start();
        roomBoundary.publishVideoError = StateError(
          'ordinary SDK video failure',
        );
        await subject.start();
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
        expect(subject.state.hasPublishedVideo, false);
        expect(subject.state.hasPublishedAudio, true);
        expect(roomBoundary.publishedAudios, hasLength(1));
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(roomBoundary.disconnectCalls, 0);
      },
    );

    test('concurrent syncs await one initial video publication', () async {
      await localMediaSession.start();
      await transportController.connect();
      final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
      final started = roomBoundary.videoPublishStarted = Completer<void>();
      final first = subject.syncWithCurrentMedia();
      await started.future;
      final second = subject.syncWithCurrentMedia();
      final third = subject.syncWithCurrentMedia();
      await _flushAsync();
      expect(roomBoundary.videoPublishCalls, 1);
      barrier.complete();
      await Future.wait([first, second, third]);
      expect(roomBoundary.videoPublishCalls, 1);
      expect(roomBoundary.audioPublishCalls, 1);
      expect(roomBoundary.unpublishedVideos, isEmpty);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
    });

    test(
      'dispose owns late video publication and prevents audio start',
      () async {
        await localMediaSession.start();
        await transportController.connect();
        final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
        final started = roomBoundary.videoPublishStarted = Completer<void>();
        final sync = subject.syncWithCurrentMedia();
        await started.future;
        subject.dispose();
        final cleanup = subject.disposePublish();
        barrier.complete();
        await Future.wait([sync, cleanup]);
        expect(subject.mounted, false);
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(roomBoundary.audioPublishCalls, 0);
        expect(
          diagnostics.where((event) => event.outcome == 'success'),
          isEmpty,
        );
      },
    );

    test(
      'dispose owns late audio publication and cleans both tracks',
      () async {
        await localMediaSession.start();
        await transportController.connect();
        final barrier = roomBoundary.audioPublishBarrier = Completer<void>();
        final started = roomBoundary.audioPublishStarted = Completer<void>();
        final sync = subject.syncWithCurrentMedia();
        await started.future;
        subject.dispose();
        final cleanup = subject.disposePublish();
        barrier.complete();
        await Future.wait([sync, cleanup]);
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(roomBoundary.microphoneMuteUpdates, isEmpty);
      },
    );

    test('explicit unpublish invalidates pending video publication', () async {
      await localMediaSession.start();
      await transportController.connect();
      final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
      final started = roomBoundary.videoPublishStarted = Completer<void>();
      final sync = subject.syncWithCurrentMedia();
      await started.future;
      final unpublish = subject.unpublish();
      barrier.complete();
      await Future.wait([sync, unpublish]);
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.audioPublishCalls, 0);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.unpublished);
      expect(subject.state.hasAnyPublication, false);
    });

    test('host loss during pending video publish cleans late result', () async {
      await localMediaSession.start();
      await transportController.connect();
      final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
      final started = roomBoundary.videoPublishStarted = Completer<void>();
      final sync = subject.syncWithCurrentMedia();
      await started.future;
      authoritySource.role = LiveClassroomTransportAuthorityRole.participant;
      await transportController.reconnect();
      expect(transportController.state.hasHostAuthority, false);
      barrier.complete();
      await sync;
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.audioPublishCalls, 0);
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_teacher_publish.host_required',
      );
    });

    test(
      'camera off during pending publish cleans video and keeps audio',
      () async {
        await localMediaSession.start();
        await transportController.connect();
        final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
        final started = roomBoundary.videoPublishStarted = Completer<void>();
        final sync = subject.syncWithCurrentMedia();
        await started.future;
        await localMediaSession.setCameraEnabled(false);
        barrier.complete();
        await sync;
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(subject.state.hasPublishedVideo, false);
        expect(subject.state.hasPublishedAudio, true);
        expect(roomBoundary.publishedAudios, hasLength(1));
        expect(roomBoundary.disconnectCalls, 0);
      },
    );

    group('while the provider rebuilds its connection', () {
      setUp(() async {
        await localMediaSession.start();
        await subject.start();
        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.reconnecting,
        );
        await _flushAsync();
        expect(transportController.state.isProviderReconnecting, true);
      });

      Future<void> comesBack() async {
        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.reconnected,
        );
        await _flushAsync();
        await subject.settleAfterProviderReconnect();
      }

      test('a press unpublishes nothing and is done afterwards', () async {
        await localMediaSession.setMicrophoneMuted(true);
        await subject.syncWithCurrentMedia();

        expect(roomBoundary.unpublishedVideos, isEmpty);
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(subject.state.hasPublishedVideo, true);
        expect(subject.state.hasPublishedAudio, true);
        expect(
          subject.state.phase,
          LiveClassroomTeacherPublishPhase.waitingForTransport,
        );
        expect(subject.state.failureReasonCode, isNull);

        await comesBack();
        expect(roomBoundary.microphoneMuteUpdates.last, (
          publicationId: 'audio-publication-1',
          muted: true,
        ));
        expect(roomBoundary.publishedVideos, hasLength(1));
        expect(roomBoundary.publishedAudios, hasLength(1));
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      });

      test('nothing new is sent on the connection that is gone', () async {
        await localMediaSession.selectCamera('camera-2');
        await localMediaSession.selectMicrophone('microphone-2');
        await subject.syncWithCurrentMedia();

        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(roomBoundary.videoPublishCalls, 1);
        expect(roomBoundary.audioPublishCalls, 1);

        await comesBack();
        expect(roomBoundary.publishedVideos, hasLength(2));
        expect(
          roomBoundary.publishedVideos.last,
          same(localMediaSession.state.cameraTrack!.processedTrack),
        );
        expect(
          roomBoundary.publishedAudios.last,
          same(localMediaSession.state.microphoneTrack!.rawTrack),
        );
      });

      test('a camera that could not be taken down is taken later', () async {
        roomBoundary.unpublishVideoError = StateError('busy');
        await localMediaSession.setCameraEnabled(false);
        await localMediaSession.selectMicrophone('microphone-2');
        await subject.syncWithCurrentMedia();

        expect(subject.state.videoPublicationId, 'video-publication-1');
        expect(
          roomBoundary.unpublishedAudios,
          ['audio-publication-1'],
          reason: 'the microphone does not depend on the camera',
        );

        roomBoundary.unpublishVideoError = null;
        await comesBack();
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(subject.state.hasPublishedVideo, false);
        expect(subject.state.hasPublishedAudio, true);
      });

      test('a connection that is given up is torn down as before', () async {
        roomBoundary.connectScript.addAll([
          for (var rung = 0; rung < 4; rung += 1) StateError('unreachable'),
        ]);
        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.disconnected,
        );
        for (var turn = 0; turn < 8; turn += 1) {
          await _flushAsync();
        }
        expect(
          transportController.state.phase,
          LiveClassroomTransportPhase.failed,
        );

        await subject.syncWithCurrentMedia();

        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(subject.state.hasAnyPublication, false);
      });

      for (final (what, ends) in [('is opened', false), ('is not', true)]) {
        test('the camera she chose $what if the lesson '
            '${ends ? 'ends meanwhile' : 'goes on'}', () async {
          captureDriver.disposeCameraError = StateError('held');
          await localMediaSession.selectCamera('camera-2');
          captureDriver.disposeCameraError = null;
          expect(captureDriver.cameraTracks, hasLength(1));
          final barrier = roomBoundary.videoUnpublishBarrier =
              Completer<void>();

          final pressed = subject.syncWithCurrentMedia();
          await _flushAsync();
          final ended = ends ? subject.disconnect() : null;
          barrier.complete();
          await pressed;
          await ended;

          expect(captureDriver.cameraTracks, hasLength(ends ? 1 : 2));
        });
      }

      test('a lost camera she has turned off is still stopped', () async {
        roomBoundary.lostPublications.add('video-publication-1');
        roomBoundary.unpublishVideoError = StateError('busy');
        await localMediaSession.setCameraEnabled(false);
        await subject.syncWithCurrentMedia();
        expect(roomBoundary.unpublishedVideos, isEmpty);

        roomBoundary.unpublishVideoError = null;
        await comesBack();

        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(subject.state.hasPublishedVideo, false);
        expect(subject.state.hasPublishedAudio, true);
      });

      test('a lost microphone she has replaced is still stopped', () async {
        roomBoundary.lostPublications.add('audio-publication-1');
        roomBoundary.unpublishAudioError = StateError('busy');
        await localMediaSession.selectMicrophone('microphone-2');
        await subject.syncWithCurrentMedia();
        expect(roomBoundary.unpublishedAudios, isEmpty);

        roomBoundary.unpublishAudioError = null;
        await comesBack();

        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(
          roomBoundary.publishedAudios.last,
          same(localMediaSession.state.microphoneTrack!.rawTrack),
        );
        expect(subject.state.hasPublishedVideo, true);
      });

      test('what the provider lost goes out again, not away', () async {
        final camera = localMediaSession.state.cameraTrack!.processedTrack;
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        roomBoundary.lostPublications.addAll([
          'video-publication-1',
          'audio-publication-1',
        ]);

        await comesBack();

        expect(roomBoundary.unpublishedVideos, isEmpty);
        expect(roomBoundary.unpublishedAudios, isEmpty);
        expect(roomBoundary.publishedVideos, [camera, camera]);
        expect(roomBoundary.publishedAudios, [microphone, microphone]);
        expect(subject.state.videoPublicationId, 'video-publication-2');
        expect(subject.state.audioPublicationId, 'audio-publication-2');
      });
    });

    group('a sync the provider goes down under', () {
      setUp(() async {
        await localMediaSession.start();
        await subject.start();
      });

      Future<void> goesDown() async {
        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.reconnecting,
        );
        await _flushAsync();
        expect(transportController.state.isProviderReconnecting, true);
      }

      Future<void> comesBack() async {
        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.reconnected,
        );
        await _flushAsync();
        await subject.settleAfterProviderReconnect();
      }

      test('sends no camera on the connection that is gone', () async {
        await localMediaSession.selectCamera('camera-2');
        final barrier = roomBoundary.videoUnpublishBarrier = Completer<void>();
        final pressed = subject.syncWithCurrentMedia();
        await _flushAsync();
        await goesDown();
        barrier.complete();
        await pressed;

        expect(roomBoundary.videoPublishCalls, 1);
        await comesBack();
        expect(roomBoundary.videoPublishCalls, 2);
        expect(subject.state.hasPublishedVideo, true);
        expect(subject.state.hasPublishedAudio, true);
      });

      test('sends no microphone on the connection that is gone', () async {
        await localMediaSession.selectMicrophone('microphone-2');
        final barrier = roomBoundary.audioUnpublishBarrier = Completer<void>();
        final pressed = subject.syncWithCurrentMedia();
        await _flushAsync();
        await goesDown();
        barrier.complete();
        await pressed;

        expect(roomBoundary.audioPublishCalls, 1);
        await comesBack();
        expect(roomBoundary.audioPublishCalls, 2);
        expect(subject.state.hasPublishedVideo, true);
        expect(subject.state.hasPublishedAudio, true);
      });

      test('keeps a camera that got through just before', () async {
        await localMediaSession.selectCamera('camera-2');
        final barrier = roomBoundary.videoPublishBarrier = Completer<void>();
        final pressed = subject.syncWithCurrentMedia();
        await _flushAsync();
        await goesDown();
        barrier.complete();
        await pressed;

        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(subject.state.videoPublicationId, 'video-publication-2');
        await comesBack();
        expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
        expect(roomBoundary.publishedVideos, hasLength(2));
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      });

      test('keeps a microphone that got through just before', () async {
        await localMediaSession.selectMicrophone('microphone-2');
        final barrier = roomBoundary.audioPublishBarrier = Completer<void>();
        final pressed = subject.syncWithCurrentMedia();
        await _flushAsync();
        await goesDown();
        barrier.complete();
        await pressed;

        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(subject.state.audioPublicationId, 'audio-publication-2');
        await comesBack();
        expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
        expect(roomBoundary.publishedAudios, hasLength(2));
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      });
    });

    test('a publication that fails on its own is still a failure', () async {
      await localMediaSession.start();
      await subject.start();
      await subject.settleAfterProviderReconnect();
      roomBoundary.publishAudioError = StateError('audio publish failed');
      await localMediaSession.selectMicrophone('microphone-2');

      await subject.syncWithCurrentMedia();

      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_teacher_publish.publish_failed',
      );
    });

    test('a lesson that ends while the sound is opened again opens no camera',
        () async {
      await localMediaSession.start();
      await subject.start();
      localMediaSession.state.cameraTrack!.rawTrack.disposed = true;
      localMediaSession.state.microphoneTrack!.rawTrack.disposed = true;
      final barrier = captureDriver.microphoneCreateBarrier =
          Completer<void>();

      final syncing = subject.syncWithCurrentMedia();
      await _flushAsync();
      final ended = subject.disconnect();
      barrier.complete();
      await syncing;
      await ended;

      expect(captureDriver.microphoneTracks, hasLength(2));
      expect(captureDriver.cameraTracks, hasLength(1));
    });

    test('failed teardown retains video ownership for retry', () async {
      await localMediaSession.start();
      await subject.start();
      roomBoundary.unpublishVideoError = StateError(
        'temporary cleanup failure',
      );
      await subject.unpublish();
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(subject.state.videoPublicationId, 'video-publication-1');
      expect(subject.state.audioPublicationId, isNull);
      expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
      roomBoundary.unpublishVideoError = null;
      await subject.unpublish();
      expect(subject.state.hasAnyPublication, false);
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
    });

    test('cleans up partial publish after failure and recovers', () async {
      await localMediaSession.start();
      roomBoundary.publishAudioError = StateError('audio publish failed');

      await subject.start();

      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(
        subject.state.failureReasonCode,
        'live_classroom_teacher_publish.publish_failed',
      );
      expect(roomBoundary.publishedVideos, hasLength(1));
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);

      roomBoundary.publishAudioError = null;
      await subject.syncWithCurrentMedia();

      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
      expect(roomBoundary.publishedVideos, hasLength(2));
      expect(roomBoundary.publishedAudios, hasLength(1));
    });

    test(
      'publish failure routes PR.4 recovery once and guards recursion',
      () async {
        late LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>
        recovering;
        final recovery = _RecordingFailureRecovery(
          onRecover: () => recovering.syncWithCurrentMedia(),
        );
        recovering =
            LiveClassroomTeacherPublishController<_FakeTrack, _FakeTrack>(
              transportController: transportController,
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              publishBoundary: roomBoundary,
              enabled: true,
              failureRecoveryResolver: () => recovery,
            );
        addTearDown(recovering.disposePublish);

        await localMediaSession.start();
        roomBoundary.publishAudioError = StateError('audio publish failed');

        await recovering.start();

        expect(recovery.kinds, [
          LiveClassroomFailureKind.unexpectedPublishFailure,
        ]);
        expect(recovery.reasonCodes, [
          'live_classroom_teacher_publish.publish_failed',
        ]);
        expect(recovering.state.phase, LiveClassroomTeacherPublishPhase.failed);

        roomBoundary.publishAudioError = null;
        await recovering.syncWithCurrentMedia();

        expect(recovery.kinds, hasLength(1));
        expect(
          recovering.state.phase,
          LiveClassroomTeacherPublishPhase.published,
        );
      },
    );

    test('reconnects and republishes current processed media', () async {
      await localMediaSession.start();
      await subject.start();

      await subject.reconnect();

      expect(authoritySource.calls, 2);
      expect(roomBoundary.unpublishedVideos, ['video-publication-1']);
      expect(roomBoundary.unpublishedAudios, ['audio-publication-1']);
      expect(roomBoundary.publishedVideos, hasLength(2));
      expect(roomBoundary.publishedAudios, hasLength(2));
      expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);
    });

    test(
      'restores current processed media after transport reconnect without room recreation',
      () async {
        await localMediaSession.start();
        await subject.start();
        final blurDriver = _FakeBackgroundBlurDriver();
        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(blurSupported: true),
              backgroundBlurProcessorFactory: () {
                return BackgroundBlurProcessor<_FakeTrack>(
                  configuration: teacherPresenceBackgroundBlurConfiguration,
                  driver: blurDriver,
                );
              },
              backgroundImageReplacementProcessorFactory: (asset) {
                return BackgroundImageReplacementProcessor<_FakeTrack>(
                  driver: _FakeBackgroundImageReplacementDriver(),
                  configuration: BackgroundImageReplacementConfiguration(
                    maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    asset: asset,
                  ),
                );
              },
            );

        await modeController.enableBackgroundBlur();
        final blurredSlot = localMediaSession.state.cameraTrack!;
        await subject.syncWithCurrentMedia();

        await subject.restoreAfterTransportReconnect();

        expect(authoritySource.calls, 1);
        expect(roomBoundary.disconnectCalls, 0);
        expect(roomBoundary.publishedVideos, hasLength(3));
        expect(roomBoundary.publishedAudios, hasLength(2));
        final restoredSlot = localMediaSession.state.cameraTrack!;
        expect(
          roomBoundary.publishedVideos.last,
          same(restoredSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.last,
          isNot(same(blurredSlot.processedTrack)),
        );
        expect(roomBoundary.publishedVideos.last.id, startsWith('blurred-'));
        expect(subject.state.publishedVideoTrackId, restoredSlot.id);
        expect(subject.state.phase, LiveClassroomTeacherPublishPhase.published);

        await modeController.disposeController();
      },
    );

    for (final failReprocessing in [false, true]) {
      test(
        'T17 image reconnect ${failReprocessing ? 'keeps raw fallback and honest failure' : 'binds the effect to the fresh track'}',
        () async {
          await localMediaSession.start();
          final effectsDriver = _FakeVideoEffectsDriver();
          final asset = _backgroundAsset('reconnect-background');
          final modeController =
              VideoProcessingModeController<_FakeTrack, _FakeTrack>(
                localMediaSession: localMediaSession,
                videoProcessingPipeline: processingPipeline,
                capability: _videoProcessingCapability(
                  blurSupported: true,
                  imageSupported: true,
                ),
                backgroundBlurProcessorFactory: () {
                  return VideoEffectsProcessor<_FakeTrack>(
                    driver: effectsDriver,
                    configuration: VideoEffectsConfiguration(
                      mode: VirtualBackgroundMode.blur,
                      blurRadius: teacherPresenceBlurRadius,
                      maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    ),
                  );
                },
                backgroundImageReplacementProcessorFactory: (selected) {
                  return VideoEffectsProcessor<_FakeTrack>(
                    driver: effectsDriver,
                    configuration: VideoEffectsConfiguration(
                      mode: VirtualBackgroundMode.image,
                      blurRadius: teacherPresenceBlurRadius,
                      maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                      backgroundAssetId: selected.id,
                      imageUrl: selected.imageUrl,
                    ),
                  );
                },
                diagnosticsSink: diagnostics.add,
              );
          await modeController.enableBackgroundImageReplacement(asset);
          await subject.start();
          final oldCamera = localMediaSession.state.cameraTrack!;
          final microphone = localMediaSession.state.microphoneTrack!;
          expect(
            modeController.state.phase,
            VideoProcessingModePhase.imageReplacementEnabled,
          );
          expect(roomBoundary.publishedVideos, [oldCamera.processedTrack]);
          expect(roomBoundary.publishedAudios, [microphone.rawTrack]);

          final reflectedStates = <VideoProcessingModeState>[];
          final removeModeListener = modeController.addListener(
            reflectedStates.add,
            fireImmediately: false,
          );
          final reconnectController = LiveClassroomReconnectSessionController(
            role: LiveClassroomReconnectRole.teacher,
            restoreSession: subject.restoreAfterTransportReconnect,
            failureRecovery: (_) async {},
            observer: _NoopReconnectObserver(),
          );
          var previousTransportState = transportController.state;
          final removeTransportListener = transportController.addListener((
            next,
          ) {
            final previous = previousTransportState;
            previousTransportState = next;
            unawaited(
              reconnectController.observeTransportState(
                previous: previous,
                next: next,
              ),
            );
          }, fireImmediately: false);
          try {
            oldCamera.rawTrack.disposed = true;
            oldCamera.processedTrack.disposed = true;
            if (failReprocessing) {
              effectsDriver.processError = StateError(
                'injected image binding failure',
              );
            }
            diagnostics.clear();
            roomBoundary.emitTransportEvent(
              LiveClassroomTransportRoomEvent.disconnected,
            );
            await _flushAsync();
            await _flushAsync();

            final restored = localMediaSession.state.cameraTrack!;
            expect(restored.rawTrack, isNot(same(oldCamera.rawTrack)));
            expect(
              restored.processedTrack,
              isNot(same(oldCamera.processedTrack)),
            );
            expect(restored.rawTrack.disposed, false);
            expect(restored.processedTrack.disposed, false);
            expect(captureDriver.cameraTracks, hasLength(2));
            expect(effectsDriver.processCalls, 2);
            expect(processingPipeline.activeProcessorCount, 1);
            expect(localMediaSession.state.cameraEnabled, true);
            expect(localMediaSession.state.microphoneEnabled, true);
            expect(localMediaSession.state.microphoneTrack, same(microphone));
            expect(microphone.rawTrack.disposed, false);
            expect(captureDriver.microphoneTracks, hasLength(1));
            expect(roomBoundary.publishedVideos, hasLength(2));
            expect(
              roomBoundary.publishedVideos.last,
              same(restored.processedTrack),
            );
            expect(roomBoundary.publishedAudios, [
              microphone.rawTrack,
              microphone.rawTrack,
            ]);
            expect(subject.state.publishedVideoTrackId, restored.id);
            expect(
              subject.state.phase,
              LiveClassroomTeacherPublishPhase.published,
            );
            expect(
              reconnectController.state.phase,
              LiveClassroomReconnectPhase.restored,
            );
            expect(authoritySource.calls, 2);
            expect(roomBoundary.connectRequests, hasLength(2));
            expect(roomBoundary.disconnectCalls, 1);
            expect(
              roomBoundary.disposeCalls,
              0,
              reason: 'the same room boundary survives the reconnect',
            );
            expect(
              modeController.state.requestedMode,
              VirtualBackgroundMode.image,
            );
            expect(modeController.state.requestedBackgroundImageAsset, asset);

            if (failReprocessing) {
              expect(restored.processedTrack, same(restored.rawTrack));
              expect(restored.processingMode, VirtualBackgroundMode.none);
              expect(processingPipeline.activeMode, VirtualBackgroundMode.none);
              expect(
                modeController.state.phase,
                VideoProcessingModePhase.failed,
              );
              expect(
                modeController.state.activeMode,
                VirtualBackgroundMode.none,
              );
              expect(modeController.state.activeBackgroundImageAsset, isNull);
              expect(
                modeController.state.failureReasonCode,
                'video_processing_capability.background_image_replacement_runtime_failed',
              );
              expect(modeController.canRetryLastRequest, true);
              expect(
                reflectedStates.any((state) => state.isImageReplacementEnabled),
                false,
                reason:
                    'a failed fresh binding must never reuse old effect success',
              );
            } else {
              expect(restored.processedTrack, isNot(same(restored.rawTrack)));
              expect(restored.processingMode, VirtualBackgroundMode.image);
              expect(
                modeController.state.phase,
                VideoProcessingModePhase.imageReplacementEnabled,
              );
              expect(modeController.state.activeBackgroundImageAsset, asset);
              expect(modeController.state.failureReasonCode, isNull);
              expect(reflectedStates.last.activeMode, restored.processingMode);
            }
            final sync = diagnostics.lastWhere(
              (event) =>
                  event.eventName == 'teacher_presence_publish_sync_completed',
            );
            expect(
              sync.data['active_processing_mode'],
              failReprocessing ? 'none' : 'image',
            );

            await subject.syncWithCurrentMedia();
            await subject.syncWithCurrentMedia();
            expect(roomBoundary.publishedVideos, hasLength(2));
            expect(roomBoundary.publishedAudios, hasLength(2));
            expect(roomBoundary.connectRequests, hasLength(2));
            expect(roomBoundary.disposeCalls, 0);
          } finally {
            removeTransportListener();
            removeModeListener();
            await reconnectController.disposeController();
            await modeController.disposeController();
          }
        },
      );
    }

    test(
      'temporary transport disconnect restores processed teacher publish',
      () async {
        await localMediaSession.start();
        await subject.start();
        final blurDriver = _FakeBackgroundBlurDriver();
        final modeController =
            VideoProcessingModeController<_FakeTrack, _FakeTrack>(
              localMediaSession: localMediaSession,
              videoProcessingPipeline: processingPipeline,
              capability: _videoProcessingCapability(blurSupported: true),
              backgroundBlurProcessorFactory: () {
                return BackgroundBlurProcessor<_FakeTrack>(
                  configuration: teacherPresenceBackgroundBlurConfiguration,
                  driver: blurDriver,
                );
              },
              backgroundImageReplacementProcessorFactory: (asset) {
                return BackgroundImageReplacementProcessor<_FakeTrack>(
                  driver: _FakeBackgroundImageReplacementDriver(),
                  configuration: BackgroundImageReplacementConfiguration(
                    maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
                    asset: asset,
                  ),
                );
              },
            );
        await modeController.enableBackgroundBlur();
        final blurredSlot = localMediaSession.state.cameraTrack!;
        await subject.syncWithCurrentMedia();

        final reconnectController = LiveClassroomReconnectSessionController(
          role: LiveClassroomReconnectRole.teacher,
          restoreSession: subject.restoreAfterTransportReconnect,
          failureRecovery: (_) async {},
          observer: _NoopReconnectObserver(),
        );
        var previousTransportState = transportController.state;
        final removeListener = transportController.addListener((nextState) {
          final previous = previousTransportState;
          previousTransportState = nextState;
          unawaited(
            reconnectController.observeTransportState(
              previous: previous,
              next: nextState,
            ),
          );
        }, fireImmediately: false);

        roomBoundary.emitTransportEvent(
          LiveClassroomTransportRoomEvent.disconnected,
        );
        await _flushAsync();
        await _flushAsync();

        expect(authoritySource.calls, 2);
        expect(roomBoundary.connectRequests, hasLength(2));
        expect(roomBoundary.disconnectCalls, 1);
        expect(roomBoundary.publishedVideos, hasLength(3));
        expect(roomBoundary.publishedAudios, hasLength(2));
        final restoredSlot = localMediaSession.state.cameraTrack!;
        expect(
          roomBoundary.publishedVideos.last,
          same(restoredSlot.processedTrack),
        );
        expect(
          roomBoundary.publishedVideos.last,
          isNot(same(blurredSlot.processedTrack)),
        );
        expect(roomBoundary.publishedVideos.last.id, startsWith('blurred-'));
        expect(
          reconnectController.state.phase,
          LiveClassroomReconnectPhase.restored,
        );

        removeListener();
        await reconnectController.disposeController();
        await modeController.disposeController();
      },
    );

    test('production files do not introduce downstream media APIs', () {
      final source = [
        File(
          'lib/features/classrooms/application/live_classroom_teacher_publish_controller.dart',
        ),
        File(
          'lib/features/classrooms/data/live_classroom_teacher_publish_boundary.dart',
        ),
      ].map((file) => file.readAsStringSync()).join('\n');

      expect(source, isNot(contains('RemoteParticipant')));
      expect(source, isNot(contains('VideoTrackRenderer')));
      expect(source, isNot(contains('subscribe')));
      expect(source, isNot(contains('BackgroundBlur')));
      expect(source, isNot(contains('BackgroundImage')));
      expect(source, isNot(contains('Segmentation')));
      expect(source, isNot(contains('MediaPipe')));
      expect(source, isNot(contains('CapabilityDetector')));
    });
  });
}

VideoProcessingCapability _videoProcessingCapability({
  required bool blurSupported,
  bool imageSupported = false,
}) {
  return const VideoProcessingCapabilityDetector().detect(
    VideoProcessingRuntimeEnvironment(
      platform: VideoProcessingPlatform.flutterWeb,
      runtimeEffectsEnabled: true,
      verifiedSupportedModes: [
        VirtualBackgroundMode.none,
        if (blurSupported) VirtualBackgroundMode.blur,
        if (imageSupported) VirtualBackgroundMode.image,
      ],
    ),
  );
}

BackgroundImageAsset _backgroundAsset(String id) {
  return BackgroundImageAsset(
    id: id,
    imageUrl: 'https://cdn.aveli.test/backgrounds/$id.jpg',
  );
}

Future<void> _flushAsync() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

final class _NoopReconnectObserver
    implements LiveClassroomReconnectSessionObserver {
  @override
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {}
}

final class _ManualTimer implements Timer {
  _ManualTimer(this.duration, this._callback);

  final Duration duration;
  final void Function() _callback;
  bool _active = true;

  @override
  bool get isActive => _active;

  @override
  int get tick => 0;

  @override
  void cancel() {
    _active = false;
  }

  void fire() {
    if (!_active) return;
    _active = false;
    _callback();
  }
}

_ManualTimer _timerWithDuration(List<_ManualTimer> timers, Duration duration) {
  return timers.firstWhere((timer) => timer.duration == duration);
}

final class _RecordingFailureRecovery
    implements LiveClassroomFailureRecoveryCommands {
  _RecordingFailureRecovery({this.onRecover});

  final Future<void> Function()? onRecover;
  final List<LiveClassroomFailureKind> kinds = [];
  final List<String?> reasonCodes = [];

  @override
  Future<LiveClassroomFailureRecoveryRecord> recover(
    LiveClassroomFailureKind kind, {
    String? reasonCode,
    Object? error,
    StackTrace? stackTrace,
  }) async {
    kinds.add(kind);
    reasonCodes.add(reasonCode);
    await onRecover?.call();
    return LiveClassroomFailureRecoveryRecord(
      plan: LiveClassroomFailureRecoveryPolicy.planFor(kind),
      outcome: LiveClassroomFailureRecoveryOutcome.fallbackApplied,
      reasonCode: reasonCode,
    );
  }
}
