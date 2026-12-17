import 'dart:async';
import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id, this.deviceId);

  final String id;
  final String deviceId;
  bool muted = false;
  bool black = false;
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
    implements
        LocalMediaCaptureDriver<_FakeTrack, _FakeTrack>,
        LocalCameraBlackout<_FakeTrack>,
        LocalTrackLiveness {
  @override
  bool isStopped(Object track) => (track as _FakeTrack).disposed;

  List<LocalMediaDevice> devices = const [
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
  final List<String> cameraCreates = [];
  final List<String> microphoneCreates = [];
  final List<String> microphoneMutes = [];
  final List<String> microphoneUnmutes = [];
  Object? cameraCreateError;
  Object? microphoneCreateError;
  final Map<String, Completer<void>> microphoneCreateBarriers = {};
  Object? cameraDisposeError;
  Object? microphoneDisposeError;
  Completer<void>? cameraDisposeBarrier;
  Completer<void>? cameraDisposeStarted;
  final Map<_FakeTrack, int> cameraDisposeCalls = {};
  Object? blackoutError;

  @override
  void blackOutCamera(_FakeTrack track) {
    final error = blackoutError;
    if (error != null) throw error;
    track.black = true;
  }

  final Map<_FakeTrack, int> microphoneDisposeCalls = {};

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => devices;

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    cameraCreates.add(deviceId);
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
    microphoneCreates.add(deviceId);
    await microphoneCreateBarriers[deviceId]?.future;
    final error = microphoneCreateError;
    if (error != null) throw error;
    final track = _FakeTrack(
      'microphone-track-${microphoneTracks.length + 1}',
      deviceId,
    );
    microphoneTracks.add(track);
    return track;
  }

  @override
  Future<void> disposeCameraTrack(_FakeTrack track) async {
    cameraDisposeCalls.update(track, (count) => count + 1, ifAbsent: () => 1);
    final started = cameraDisposeStarted;
    if (started != null && !started.isCompleted) started.complete();
    await cameraDisposeBarrier?.future;
    final error = cameraDisposeError;
    if (error != null) throw error;
    track.disposed = true;
  }

  @override
  Future<void> disposeMicrophoneTrack(_FakeTrack track) async {
    microphoneDisposeCalls.update(
      track,
      (count) => count + 1,
      ifAbsent: () => 1,
    );
    final error = microphoneDisposeError;
    if (error != null) throw error;
    track.disposed = true;
  }

  @override
  Future<void> muteMicrophoneTrack(_FakeTrack track) async {
    track.muted = true;
    microphoneMutes.add(track.id);
  }

  @override
  Future<void> unmuteMicrophoneTrack(_FakeTrack track) async {
    track.muted = false;
    microphoneUnmutes.add(track.id);
  }
}

final class _RecordingProcessor
    implements VideoProcessor<_FakeTrack, _FakeTrack> {
  final List<VideoProcessingContext<_FakeTrack>> contexts = [];
  bool initialized = false;
  bool disposed = false;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.none;

  @override
  Future<void> initialize() async {
    initialized = true;
  }

  @override
  Future<VideoProcessorResult<_FakeTrack, _FakeTrack>> process(
    VideoProcessingContext<_FakeTrack> context,
  ) async {
    if (!initialized) {
      throw StateError('processor not initialized');
    }
    contexts.add(context);
    return VideoProcessorResult<_FakeTrack, _FakeTrack>(
      context: context,
      processedTrack: context.rawTrack,
      mode: mode,
      preservesRawTrackIdentity: true,
    );
  }

  @override
  Future<void> dispose() async {
    disposed = true;
  }
}

final class _ReplacingProcessor
    implements VideoProcessor<_FakeTrack, _FakeTrack> {
  final VirtualBackgroundMode processingMode;
  final List<_FakeTrack> processedTracks = [];
  bool initialized = false;
  Object? releaseError;
  Object? processError;
  Completer<void>? processBarrier;
  int releaseCalls = 0;

  final List<bool> cameraWasBlack = [];

  _ReplacingProcessor(this.processingMode);

  @override
  VirtualBackgroundMode get mode => processingMode;

  @override
  Future<void> initialize() async {
    initialized = true;
  }

  @override
  Future<VideoProcessorResult<_FakeTrack, _FakeTrack>> process(
    VideoProcessingContext<_FakeTrack> context,
  ) async {
    await processBarrier?.future;
    if (processError != null) throw processError!;
    final processed = _FakeTrack(
      'processed-${context.trackId}',
      context.deviceId,
    );
    processedTracks.add(processed);
    return VideoProcessorResult<_FakeTrack, _FakeTrack>(
      context: context,
      processedTrack: processed,
      mode: mode,
      preservesRawTrackIdentity: false,
      disposeProcessedTrack: (track) {
        releaseCalls += 1;
        cameraWasBlack.add(context.rawTrack.black);
        final error = releaseError;
        if (error != null) throw error;
        track.disposed = true;
      },
    );
  }

  @override
  Future<void> dispose() async {}
}

class _ScopedVideoTrack extends Fake implements livekit.LocalVideoTrack {
  bool disposed = false;
}

class _ScopedAudioTrack extends Fake implements livekit.LocalAudioTrack {
  bool disposed = false;
}

class _ScopedCaptureDriver
    implements
        LocalMediaCaptureDriver<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  final cameras = <_ScopedVideoTrack>[];
  final microphones = <_ScopedAudioTrack>[];

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
    LocalMediaDevice(
      id: 'camera',
      label: 'Camera',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'microphone',
      label: 'Microphone',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];

  @override
  Future<livekit.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) async {
    final track = _ScopedVideoTrack();
    cameras.add(track);
    return track;
  }

  @override
  Future<livekit.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) async {
    final track = _ScopedAudioTrack();
    microphones.add(track);
    return track;
  }

  @override
  Future<void> disposeCameraTrack(livekit.LocalVideoTrack track) async {
    (track as _ScopedVideoTrack).disposed = true;
  }

  @override
  Future<void> disposeMicrophoneTrack(livekit.LocalAudioTrack track) async {
    (track as _ScopedAudioTrack).disposed = true;
  }

  @override
  Future<void> muteMicrophoneTrack(livekit.LocalAudioTrack track) async {}

  @override
  Future<void> unmuteMicrophoneTrack(livekit.LocalAudioTrack track) async {}
}

class _ScopedDelayedProcessor
    implements
        VideoProcessor<livekit.LocalVideoTrack, livekit.LocalVideoTrack> {
  _ScopedDelayedProcessor({required this.fail});
  final bool fail;
  final entered = Completer<void>();
  final release = Completer<void>();
  final outputs = <_ScopedVideoTrack>[];
  bool disposed = false;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.image;

  @override
  Future<void> initialize() async {}

  @override
  Future<VideoProcessorResult<livekit.LocalVideoTrack, livekit.LocalVideoTrack>>
  process(VideoProcessingContext<livekit.LocalVideoTrack> context) async {
    entered.complete();
    await release.future;
    if (fail) throw StateError('delayed old-session processing failure');
    final output = _ScopedVideoTrack();
    outputs.add(output);
    return VideoProcessorResult(
      context: context,
      processedTrack: output,
      mode: mode,
      preservesRawTrackIdentity: false,
      disposeProcessedTrack: (track) {
        (track as _ScopedVideoTrack).disposed = true;
      },
    );
  }

  @override
  Future<void> dispose() async => disposed = true;
}

void main() {
  for (final transition in [
    (
      name: 'identity change',
      scope: const AuthSessionScope.authenticated(
        userId: 'teacher-2',
        generation: 2,
      ),
    ),
    (
      name: 'same identity new session',
      scope: const AuthSessionScope.authenticated(
        userId: 'teacher-1',
        generation: 2,
      ),
    ),
    (name: 'logout', scope: const AuthSessionScope.anonymous()),
  ]) {
    for (final fail in [false, true]) {
      test(
        'mounted media providers isolate ${transition.name} from late ${fail ? 'failure' : 'success'}',
        () async {
          final scope = StateProvider<AuthSessionScope>(
            (ref) => const AuthSessionScope.authenticated(
              userId: 'teacher-1',
              generation: 1,
            ),
          );
          final capture = _ScopedCaptureDriver();
          final container = ProviderContainer(
            overrides: [
              authSessionScopeProvider.overrideWith((ref) => ref.watch(scope)),
              localMediaPermissionGateProvider.overrideWithValue(
                _FakePermissionGate(),
              ),
              liveKitLocalMediaCaptureDriverProvider.overrideWithValue(capture),
            ],
          );
          final observed = <LiveKitLocalMediaSessionState>[];
          final listener = container.listen(
            liveKitLocalMediaSessionProvider,
            (_, next) => observed.add(next),
            fireImmediately: true,
          );
          final oldSession = container.read(
            liveKitLocalMediaSessionProvider.notifier,
          );
          final oldPipeline = container.read(
            liveKitVideoProcessingPipelineProvider,
          );
          final delayed = _ScopedDelayedProcessor(fail: fail);
          await oldPipeline.replaceProcessor(delayed);
          final starting = oldSession.start();
          await delayed.entered.future;
          final oldRaw = capture.cameras.single;
          try {
            container.read(scope.notifier).state = transition.scope;
            final nextSession = container.read(
              liveKitLocalMediaSessionProvider.notifier,
            );
            final nextPipeline = container.read(
              liveKitVideoProcessingPipelineProvider,
            );
            expect(nextSession, isNot(same(oldSession)));
            expect(nextPipeline, isNot(same(oldPipeline)));
            expect(oldSession.mounted, false);
            expect(nextSession.state.cameraTrack, isNull);
            expect(nextSession.state.failureReasonCode, isNull);
            expect(nextPipeline.activeMode, VirtualBackgroundMode.none);
            if (transition.scope.isAuthenticated) await nextSession.start();
            final nextCamera = nextSession.state.cameraTrack;
            final nextMicrophone = nextSession.state.microphoneTrack;
            observed.clear();

            delayed.release.complete();
            await starting;
            await oldPipeline.dispose();

            expect(oldRaw.disposed, true);
            expect(delayed.outputs.every((track) => track.disposed), true);
            expect(delayed.disposed, true);
            expect(oldPipeline.isDisposed, true);
            expect(nextPipeline.isDisposed, false);
            expect(nextSession.state.cameraTrack, same(nextCamera));
            expect(nextSession.state.microphoneTrack, same(nextMicrophone));
            expect(nextSession.state.failureReasonCode, isNull);
            expect(
              observed.every((state) => state.failureReasonCode == null),
              true,
            );
            if (nextCamera != null) {
              expect(nextCamera.rawTrack, isNot(same(oldRaw)));
              expect(
                (nextCamera.rawTrack as _ScopedVideoTrack).disposed,
                false,
              );
              expect(
                (nextMicrophone!.rawTrack as _ScopedAudioTrack).disposed,
                false,
              );
            }
            await nextSession.disposeSession();
            expect(nextPipeline.isDisposed, true);
          } finally {
            if (!delayed.release.isCompleted) delayed.release.complete();
            try {
              await starting;
            } finally {
              listener.close();
              container.dispose();
              await oldPipeline.dispose();
            }
          }
        },
      );
    }
  }

  group('LocalMediaSession', () {
    var allowRawCameraFallback = true;
    late _FakePermissionGate permissionGate;
    late _FakeCaptureDriver driver;
    late LocalMediaSession<_FakeTrack, _FakeTrack> session;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack>
    videoProcessingPipeline;

    setUp(() {
      allowRawCameraFallback = true;
      permissionGate = _FakePermissionGate();
      driver = _FakeCaptureDriver();
      videoProcessingPipeline = VideoProcessingPipeline.none<_FakeTrack>();
      session = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: permissionGate,
        driver: driver,
        videoProcessingPipeline: videoProcessingPipeline,
        allowRawCameraFallback: () => allowRawCameraFallback,
      );
    });

    tearDown(() async {
      await session.disposeSession();
    });

    for (final allowRaw in [false, true]) {
      test(
        'prepared effect capture failure obeys raw fallback policy $allowRaw',
        () async {
          allowRawCameraFallback = allowRaw;
          final processor = _ReplacingProcessor(VirtualBackgroundMode.image)
            ..processError = StateError('local engine unavailable');
          await videoProcessingPipeline.replaceProcessor(processor);
          await session.start();
          expect(session.state.cameraEnabled, allowRaw);
          expect(session.state.hasCameraTrack, allowRaw);
          expect(driver.cameraTracks.single.disposed, !allowRaw);
          expect(session.state.hasMicrophoneTrack, isTrue);
          expect(driver.microphoneTracks.single.disposed, isFalse);
          expect(
            session.state.failureReasonCode,
            allowRaw ? null : 'video_processing.pipeline_failed',
          );
          expect(
            videoProcessingPipeline.activeMode,
            allowRaw ? VirtualBackgroundMode.none : VirtualBackgroundMode.image,
          );
        },
      );
    }

    test('starts camera and microphone lifecycles with raw tracks', () async {
      await session.start();

      expect(session.state.phase, LocalMediaSessionPhase.ready);
      expect(session.state.cameras, hasLength(2));
      expect(session.state.microphones, hasLength(2));
      expect(session.state.selectedCameraId, 'camera-1');
      expect(session.state.selectedMicrophoneId, 'microphone-1');
      expect(session.state.cameraTrack?.rawTrack.id, 'camera-track-1');
      expect(session.state.cameraTrack?.processedTrack.id, 'camera-track-1');
      expect(
        session.state.cameraTrack?.processingMode,
        VirtualBackgroundMode.none,
      );
      expect(session.state.cameraTrack?.preservesRawTrackIdentity, true);
      expect(session.state.microphoneTrack?.rawTrack.id, 'microphone-track-1');
      expect(permissionGate.requests.single, (camera: true, microphone: true));
    });

    test(
      'genuine teardown stops the camera itself, so the light goes out',
      () async {
        await session.start();
        final cameraTrack = session.state.cameraTrack?.rawTrack;
        final microphoneTrack = session.state.microphoneTrack?.rawTrack;
        expect(cameraTrack, isNotNull);
        expect(cameraTrack!.disposed, isFalse);

        await session.disposeSession();

        expect(cameraTrack.disposed, isTrue);
        expect(microphoneTrack!.disposed, isTrue);
        expect(session.state.phase, LocalMediaSessionPhase.disposed);
      },
    );

    test('emits camera capture and processed slot diagnostics', () async {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      await session.disposeSession();
      videoProcessingPipeline = VideoProcessingPipeline.none<_FakeTrack>(
        diagnosticsSink: diagnostics.add,
      );
      session = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: permissionGate,
        driver: driver,
        videoProcessingPipeline: videoProcessingPipeline,
        diagnosticsSink: diagnostics.add,
      );

      await session.start(cameraEnabled: true, microphoneEnabled: false);

      expect(
        diagnostics.map((event) => event.eventName),
        containsAll([
          'teacher_presence_camera_capture_completed',
          'teacher_presence_processed_track_assigned',
          'teacher_presence_processor_process_completed',
        ]),
      );
      final assigned = diagnostics.firstWhere(
        (event) =>
            event.eventName == 'teacher_presence_processed_track_assigned',
      );
      expect(
        assigned.toData(),
        containsPair('boundary', 'processed_media_stream_track'),
      );
      expect(assigned.toData(), containsPair('processing_mode', 'none'));
    });

    test('start is idempotent once pre-live media is ready', () async {
      await session.start();
      final cameraSlot = session.state.cameraTrack!;
      final microphoneSlot = session.state.microphoneTrack!;
      final permissionRequests = List.of(permissionGate.requests);

      await session.start();

      expect(session.state.phase, LocalMediaSessionPhase.ready);
      expect(session.state.cameraTrack, same(cameraSlot));
      expect(
        session.state.cameraTrack?.processedTrack,
        same(cameraSlot.processedTrack),
      );
      expect(session.state.microphoneTrack, same(microphoneSlot));
      expect(driver.cameraCreates, ['camera-1']);
      expect(driver.microphoneCreates, ['microphone-1']);
      expect(permissionGate.requests, permissionRequests);
    });

    test('fails closed when camera permission is denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: false,
        microphoneGranted: true,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );

      await session.start();

      expect(session.state.phase, LocalMediaSessionPhase.permissionDenied);
      expect(
        session.state.failureReasonCode,
        'local_media_capture.camera_permission_denied',
      );
      expect(session.state.cameraTrack, isNull);
      expect(session.state.microphoneTrack, isNull);
      expect(driver.cameraCreates, isEmpty);
      expect(driver.microphoneCreates, isEmpty);
    });

    test('fails closed when microphone permission is denied', () async {
      permissionGate.decision = const LocalMediaPermissionDecision(
        cameraGranted: true,
        microphoneGranted: false,
        cameraPermanentlyDenied: false,
        microphonePermanentlyDenied: false,
      );

      await session.start();

      expect(session.state.phase, LocalMediaSessionPhase.permissionDenied);
      expect(
        session.state.failureReasonCode,
        'local_media_capture.microphone_permission_denied',
      );
      expect(session.state.cameraTrack, isNull);
      expect(session.state.microphoneTrack, isNull);
      expect(driver.cameraCreates, isEmpty);
      expect(driver.microphoneCreates, isEmpty);
    });

    test('switches camera and disposes the replaced track', () async {
      await session.start();
      final firstTrack = session.state.cameraTrack!.rawTrack;

      await session.selectCamera('camera-2');

      expect(session.state.phase, LocalMediaSessionPhase.ready);
      expect(session.state.selectedCameraId, 'camera-2');
      expect(session.state.cameraTrack?.deviceId, 'camera-2');
      expect(session.state.cameraTrack?.rawTrack.id, 'camera-track-2');
      expect(session.state.cameraTrack?.processedTrack.id, 'camera-track-2');
      expect(firstTrack.disposed, true);
      expect(driver.cameraCreates, ['camera-1', 'camera-2']);
    });

    test('switches microphone and disposes the replaced track', () async {
      await session.start();
      final firstTrack = session.state.microphoneTrack!.rawTrack;

      await session.selectMicrophone('microphone-2');

      expect(session.state.phase, LocalMediaSessionPhase.ready);
      expect(session.state.selectedMicrophoneId, 'microphone-2');
      expect(session.state.microphoneTrack?.deviceId, 'microphone-2');
      expect(session.state.microphoneTrack?.rawTrack.id, 'microphone-track-2');
      expect(firstTrack.disposed, true);
      expect(driver.microphoneCreates, ['microphone-1', 'microphone-2']);
    });

    test('disables and re-enables camera with track recreation', () async {
      await session.start();
      final firstTrack = session.state.cameraTrack!.rawTrack;

      await session.setCameraEnabled(false);

      expect(session.state.cameraEnabled, false);
      expect(session.state.cameraTrack, isNull);
      expect(firstTrack.disposed, true);

      await session.setCameraEnabled(true);

      expect(session.state.cameraEnabled, true);
      expect(session.state.cameraTrack?.rawTrack.id, 'camera-track-2');
      expect(session.state.cameraTrack?.processedTrack.id, 'camera-track-2');
      expect(driver.cameraCreates, ['camera-1', 'camera-1']);
    });

    test(
      'sends raw camera track through the video processing pipeline',
      () async {
        await session.disposeSession();
        final processor = _RecordingProcessor();
        videoProcessingPipeline =
            VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
              processor: processor,
            );
        session = LocalMediaSession<_FakeTrack, _FakeTrack>(
          permissionGate: permissionGate,
          driver: driver,
          videoProcessingPipeline: videoProcessingPipeline,
        );

        await session.start(cameraEnabled: true, microphoneEnabled: false);

        expect(processor.initialized, true);
        expect(processor.contexts, hasLength(1));
        expect(processor.contexts.single.trackId, 'local-camera-1');
        expect(processor.contexts.single.deviceId, 'camera-1');
        expect(processor.contexts.single.rawTrack.id, 'camera-track-1');
        expect(
          identical(
            session.state.cameraTrack?.rawTrack,
            session.state.cameraTrack?.processedTrack,
          ),
          true,
        );
      },
    );

    test(
      'reprocesses the current raw camera track without recreation',
      () async {
        await session.start(cameraEnabled: true, microphoneEnabled: false);
        final rawTrack = session.state.cameraTrack!.rawTrack;
        final originalSlotId = session.state.cameraTrack!.id;
        final processor = _ReplacingProcessor(VirtualBackgroundMode.blur);

        await videoProcessingPipeline.replaceProcessor(processor);
        await session.reprocessCameraTrack();

        expect(driver.cameraCreates, ['camera-1']);
        expect(session.state.phase, LocalMediaSessionPhase.ready);
        expect(session.state.cameraTrack?.id, isNot(originalSlotId));
        expect(session.state.cameraTrack?.rawTrack, same(rawTrack));
        expect(
          session.state.cameraTrack?.processedTrack.id,
          'processed-local-camera-2',
        );
        expect(
          session.state.cameraTrack?.processingMode,
          VirtualBackgroundMode.blur,
        );
        expect(session.state.cameraTrack?.preservesRawTrackIdentity, false);
      },
    );

    test('disables and re-enables microphone with track recreation', () async {
      await session.start();
      final firstTrack = session.state.microphoneTrack!.rawTrack;

      await session.setMicrophoneEnabled(false);

      expect(session.state.microphoneEnabled, false);
      expect(session.state.microphoneTrack, isNull);
      expect(firstTrack.disposed, true);

      await session.setMicrophoneEnabled(true);

      expect(session.state.microphoneEnabled, true);
      expect(session.state.microphoneTrack?.rawTrack.id, 'microphone-track-2');
      expect(driver.microphoneCreates, ['microphone-1', 'microphone-1']);
    });

    test('mutes and unmutes the active microphone track', () async {
      await session.start();
      final track = session.state.microphoneTrack!.rawTrack;

      await session.setMicrophoneMuted(true);

      expect(session.state.microphoneMuted, true);
      expect(track.muted, true);
      expect(driver.microphoneMutes, [track.id]);

      await session.setMicrophoneMuted(false);

      expect(session.state.microphoneMuted, false);
      expect(track.muted, false);
      expect(driver.microphoneUnmutes, [track.id]);
    });

    test('applies mute state to a recreated microphone track', () async {
      await session.start();

      await session.setMicrophoneMuted(true);
      await session.selectMicrophone('microphone-2');

      expect(session.state.microphoneMuted, true);
      expect(session.state.microphoneTrack?.rawTrack.muted, true);
      expect(driver.microphoneMutes, [
        'microphone-track-1',
        'microphone-track-2',
      ]);
    });

    test(
      'reports track creation failure without replacing ownership elsewhere',
      () async {
        await session.start();
        driver.cameraCreateError = StateError('camera unavailable');

        await session.selectCamera('camera-2');

        expect(session.state.phase, LocalMediaSessionPhase.failed);
        expect(
          session.state.failureReasonCode,
          'local_media_capture.camera_track_failed',
        );
        expect(session.state.cameraTrack, isNull);
        expect(session.state.microphoneTrack, isNotNull);
      },
    );

    test('disposes all local resources', () async {
      await session.start();
      final cameraTrack = session.state.cameraTrack!.rawTrack;
      final microphoneTrack = session.state.microphoneTrack!.rawTrack;

      await session.disposeSession();

      expect(session.state.phase, LocalMediaSessionPhase.disposed);
      expect(session.state.cameraTrack, isNull);
      expect(session.state.microphoneTrack, isNull);
      expect(cameraTrack.disposed, true);
      expect(microphoneTrack.disposed, true);
    });

    test(
      'failed camera cleanup still closes microphone and can retry',
      () async {
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        driver.cameraDisposeError = StateError('camera release rejected');
        await session.disposeSession();
        expect(session.state.phase, LocalMediaSessionPhase.failed);
        expect(camera.disposed, false);
        expect(microphone.disposed, true);
        expect(session.state.cameraTrack, isNull);
        expect(session.state.microphoneTrack, isNull);
        driver.cameraDisposeError = null;
        await session.disposeSession();
        expect(session.state.phase, LocalMediaSessionPhase.disposed);
        expect(camera.disposed, true);
        expect(driver.cameraDisposeCalls[camera], 2);
        expect(driver.microphoneDisposeCalls[microphone], 1);
      },
    );

    test(
      'failed microphone cleanup retains only its unfinished owner',
      () async {
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        driver.microphoneDisposeError = StateError(
          'microphone release rejected',
        );
        await session.disposeSession();
        expect(camera.disposed, true);
        expect(microphone.disposed, false);
        expect(session.state.phase, LocalMediaSessionPhase.failed);
        driver.microphoneDisposeError = null;
        await session.disposeSession();
        expect(microphone.disposed, true);
        expect(driver.cameraDisposeCalls[camera], 1);
        expect(driver.microphoneDisposeCalls[microphone], 2);
      },
    );

    test(
      'microphone cleanup does not wait for pending camera release',
      () async {
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        final barrier = driver.cameraDisposeBarrier = Completer<void>();
        final started = driver.cameraDisposeStarted = Completer<void>();
        final first = session.disposeSession();
        final duplicate = session.disposeSession();
        await started.future;
        await Future<void>.delayed(Duration.zero);
        expect(camera.disposed, false);
        expect(microphone.disposed, true);
        expect(driver.cameraDisposeCalls[camera], 1);
        barrier.complete();
        await Future.wait([first, duplicate]);
        expect(camera.disposed, true);
        expect(driver.cameraDisposeCalls[camera], 1);
        expect(driver.microphoneDisposeCalls[microphone], 1);
      },
    );

    test('camera replacement waits for successful prior cleanup', () async {
      await session.start();
      final camera = session.state.cameraTrack!.rawTrack;
      driver.cameraDisposeError = StateError('binding is still uncertain');
      await session.selectCamera('camera-2');
      expect(session.state.phase, LocalMediaSessionPhase.failed);
      expect(session.state.cameraTrack, isNull);
      expect(driver.cameraTracks, hasLength(1));
      expect(camera.disposed, false);
      driver.cameraDisposeError = null;
      await session.selectCamera('camera-2');
      expect(camera.disposed, true);
      expect(driver.cameraTracks, hasLength(2));
      expect(session.state.cameraTrack!.deviceId, 'camera-2');
      expect(session.state.phase, LocalMediaSessionPhase.ready);
      expect(driver.cameraDisposeCalls[camera], 2);
    });

    test(
      'repeated camera off retries retained cleanup without recapture',
      () async {
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        driver.cameraDisposeError = StateError('temporary release failure');
        await session.setCameraEnabled(false);
        expect(session.state.cameraEnabled, false);
        expect(session.state.cameraTrack, isNull);
        expect(camera.disposed, false);
        driver.cameraDisposeError = null;
        await session.setCameraEnabled(false);
        expect(camera.disposed, true);
        expect(session.state.phase, LocalMediaSessionPhase.ready);
        expect(driver.cameraTracks, hasLength(1));
        expect(driver.cameraDisposeCalls[camera], 2);
      },
    );

    test(
      'processor release failure retains camera while closing microphone',
      () async {
        final failingProcessor = _ReplacingProcessor(
          VirtualBackgroundMode.blur,
        );
        await videoProcessingPipeline.replaceProcessor(failingProcessor);
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        final processed = session.state.cameraTrack!.processedTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        failingProcessor.releaseError = StateError('sender still owns output');
        await session.disposeSession();
        expect(camera.disposed, false);
        expect(processed.disposed, false);
        expect(microphone.disposed, true);
        expect(videoProcessingPipeline.currentResult, isNotNull);
        failingProcessor.releaseError = null;
        await session.disposeSession();
        expect(camera.disposed, true);
        expect(processed.disposed, true);
        expect(failingProcessor.releaseCalls, 2);
        expect(driver.microphoneDisposeCalls[microphone], 1);
        expect(session.state.phase, LocalMediaSessionPhase.disposed);
      },
    );

    test(
      'notifier disposal retains failed release for an explicit retry',
      () async {
        await session.start();
        final camera = session.state.cameraTrack!.rawTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        driver.cameraDisposeError = StateError('pending native release');
        session.dispose();
        await session.disposeSession();
        expect(session.mounted, false);
        expect(microphone.disposed, true);
        expect(camera.disposed, false);
        driver.cameraDisposeError = null;
        await session.disposeSession();
        expect(camera.disposed, true);
        expect(driver.microphoneDisposeCalls[microphone], 1);
      },
    );

    group('a camera she has turned off', () {
      test('stays off when the session is started again', () async {
        await session.start();
        await session.setCameraEnabled(false);

        await session.start();

        expect(session.state.phase, LocalMediaSessionPhase.ready);
        expect(session.state.cameraEnabled, false);
        expect(session.state.cameraTrack, isNull);
        expect(session.state.hasMicrophoneTrack, true);
        expect(driver.cameraCreates, ['camera-1']);
        expect(permissionGate.requests, hasLength(1));
      });

      test('stays off when nothing is ready and all is opened anew', () async {
        await session.start();
        await session.setCameraEnabled(false);
        await session.setMicrophoneEnabled(false);

        await session.start();

        expect(session.state.phase, LocalMediaSessionPhase.ready);
        expect(session.state.cameraEnabled, false);
        expect(session.state.cameraTrack, isNull);
        expect(session.state.hasMicrophoneTrack, true);
        expect(driver.cameraCreates, ['camera-1']);
        expect(permissionGate.requests.last, (camera: false, microphone: true));
      });

      test('is started by whoever asks for it', () async {
        await session.start();
        await session.setCameraEnabled(false);

        await session.start(cameraEnabled: true);

        expect(session.state.cameraEnabled, true);
        expect(session.state.hasCameraTrack, true);
      });
    });

    group('an effect lets go of a camera that is', () {
      late _ReplacingProcessor processor;

      setUp(() async {
        processor = _ReplacingProcessor(VirtualBackgroundMode.blur);
        await videoProcessingPipeline.replaceProcessor(processor);
        await session.start();
      });

      test('black when she turns it off', () async {
        await session.setCameraEnabled(false);
        expect(processor.cameraWasBlack, [true]);
      });

      test('black when she switches camera', () async {
        await session.selectCamera('camera-2');
        expect(processor.cameraWasBlack, [true]);
        expect(session.state.cameraTrack!.rawTrack.black, false);
      });

      test('black when the session ends', () async {
        await session.disposeSession();
        expect(processor.cameraWasBlack, [true]);
      });

      test('still showing her when only the effect goes', () async {
        await videoProcessingPipeline.replaceProcessor(
          NoneProcessor<_FakeTrack>(),
        );
        await session.reprocessCameraTrack();
        expect(processor.cameraWasBlack, [false]);
        expect(session.state.cameraTrack!.rawTrack.black, false);
      });

      test('released all the same if it cannot be made black', () async {
        driver.blackoutError = StateError('gone');
        await session.setCameraEnabled(false);
        expect(processor.releaseCalls, 1);
        expect(driver.cameraTracks.single.disposed, true);
      });
    });

    test(
      'the driver of the app can black out a camera and tell a stopped track',
      () {
        const driver = LiveKitLocalMediaCaptureDriver();
        expect(driver, isA<LocalCameraBlackout<livekit.LocalVideoTrack>>());
        expect(driver, isA<LocalTrackLiveness>());
      },
    );

    group('a microphone she chooses while another is being opened', () {
      late Completer<void> slow;

      setUp(() async {
        await session.start();
        slow = driver.microphoneCreateBarriers['microphone-2'] =
            Completer<void>();
      });

      test('is the one that is kept', () async {
        final first = session.selectMicrophone('microphone-2');
        await Future<void>.delayed(Duration.zero);
        await session.selectMicrophone('microphone-1');
        slow.complete();
        await first;

        expect(session.state.microphoneTrack!.deviceId, 'microphone-1');
        expect(
          driver.microphoneTracks.where((track) => !track.disposed),
          [session.state.microphoneTrack!.rawTrack],
          reason: 'no other microphone may be left open',
        );
      });

      test('is kept also if the other could not be opened', () async {
        final first = session.selectMicrophone('microphone-2');
        await Future<void>.delayed(Duration.zero);
        await session.selectMicrophone('microphone-1');
        driver.microphoneCreateError = StateError('busy');
        slow.complete();
        await first;

        expect(session.state.phase, LocalMediaSessionPhase.ready);
        expect(session.state.failureReasonCode, isNull);
        expect(session.state.microphoneTrack!.deviceId, 'microphone-1');
      });

      test('and one that is turned off meanwhile is closed', () async {
        final first = session.selectMicrophone('microphone-2');
        await Future<void>.delayed(Duration.zero);
        await session.setMicrophoneEnabled(false);
        slow.complete();
        await first;

        expect(session.state.microphoneTrack, isNull);
        expect(driver.microphoneTracks.every((t) => t.disposed), true);
      });
    });

    test(
      'a microphone opened again does not hide why there is no camera',
      () async {
        await session.start();
        driver.cameraCreateError = StateError('camera unavailable');
        await session.selectCamera('camera-2');
        final reason = session.state.failureReasonCode;
        expect(reason, 'local_media_capture.camera_track_failed');
        session.state.microphoneTrack!.rawTrack.disposed = true;

        await session.reopenStoppedMicrophone();

        expect(session.state.microphoneTrack!.rawTrack.disposed, false);
        expect(session.state.phase, LocalMediaSessionPhase.failed);
        expect(session.state.failureReasonCode, reason);
      },
    );

    test('a camera goes black while an effect is still loading', () async {
      await session.start();
      final camera = session.state.cameraTrack!.rawTrack;
      final processor = _ReplacingProcessor(VirtualBackgroundMode.blur)
        ..processBarrier = Completer<void>();
      await videoProcessingPipeline.replaceProcessor(processor);
      final loading = session.reprocessCameraTrack();
      await Future<void>.delayed(Duration.zero);

      final turnedOff = session.setCameraEnabled(false);
      expect(camera.black, true);

      processor.processBarrier!.complete();
      await loading;
      await turnedOff;
      expect(camera.disposed, true);
      expect(session.state.cameraTrack, isNull);
      expect(session.state.phase, LocalMediaSessionPhase.ready);
    });

    test('capture handoff does not introduce downstream media APIs', () {
      final source = [
        File('lib/shared/media/capture/local_media_session.dart'),
        File('lib/shared/media/capture/local_media_permission_gate.dart'),
        File(
          'lib/shared/media/capture/livekit_local_media_capture_driver.dart',
        ),
      ].map((file) => file.readAsStringSync()).join('\n');

      expect(source, isNot(contains('Room(')));
      expect(source, isNot(contains('.connect(')));
      expect(source, isNot(contains('publish')));
      expect(source, isNot(contains('subscribe')));
      expect(source, isNot(contains('RemoteTrack')));
      expect(source, isNot(contains('VideoTrackRenderer')));
      expect(source, isNot(contains('BackgroundBlur')));
      expect(source, isNot(contains('BackgroundImage')));
      expect(source, isNot(contains('Segmentation')));
      expect(source, isNot(contains('MediaPipe')));
      expect(source, isNot(contains('TensorFlow')));
      expect(source, isNot(contains('CapabilityDetector')));
    });
  });
}
