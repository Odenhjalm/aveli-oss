import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';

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
        label: 'Microphone',
        kind: LocalMediaDeviceKind.microphone,
      ),
    ];
  }

  @override
  Future<_FakeTrack> createCameraTrack({required String deviceId}) async {
    final track = _FakeTrack('raw-camera-${cameraTracks.length + 1}', deviceId);
    cameraTracks.add(track);
    return track;
  }

  @override
  Future<_FakeTrack> createMicrophoneTrack({required String deviceId}) async {
    final track = _FakeTrack('microphone-1', deviceId);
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

final class _FakeBackgroundBlurDriver
    implements BackgroundBlurTrackDriver<_FakeTrack> {
  bool supported = true;
  bool failProcessing = false;
  int initializeCalls = 0;
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedProcessedTracks = [];

  @override
  bool get isSupported => supported;

  @override
  Future<void> initialize(BackgroundBlurConfiguration configuration) async {
    initializeCalls += 1;
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    if (failProcessing) {
      throw StateError('blur runtime failure');
    }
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
  bool supported = true;
  bool failProcessing = false;
  Object? processError;
  Completer<void>? initializeEntered;
  Completer<void>? initializeBarrier;
  Completer<void>? processEntered;
  Completer<void>? processBarrier;
  bool failImageLoad = false;
  int initializeCalls = 0;
  final List<BackgroundImageReplacementConfiguration> configurations = [];
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedProcessedTracks = [];

  @override
  bool get isSupported => supported;

  @override
  Future<void> initialize(
    BackgroundImageReplacementConfiguration configuration,
  ) async {
    initializeCalls += 1;
    configurations.add(configuration);
    if (initializeEntered != null && !initializeEntered!.isCompleted) {
      initializeEntered!.complete();
    }
    await initializeBarrier?.future;
    if (failImageLoad) {
      throw StateError('background image failed to load');
    }
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    if (processEntered != null && !processEntered!.isCompleted) {
      processEntered!.complete();
    }
    await processBarrier?.future;
    if (processError != null) throw processError!;
    if (failProcessing) {
      throw StateError('image replacement runtime failure');
    }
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

void main() {
  group('teacherPresenceMaxFramesPerSecondFor', () {
    test('a current owner trial selection raises the limit to 30', () {
      final selection = AutomaticMaskTrialSelection(
        candidateVersion: AutomaticMaskTrialSelection.supportedVersion,
        classroomId: 'classroom-1',
        expiresAtMs: DateTime.now().millisecondsSinceEpoch + 60000,
      );
      expect(
        teacherPresenceMaxFramesPerSecondFor(selection, 24),
        automaticMaskTrialMaxFramesPerSecond,
      );
      expect(automaticMaskTrialMaxFramesPerSecond, 30);
    });

    test('no selection, expired or foreign version keeps the ordinary limit', () {
      expect(teacherPresenceMaxFramesPerSecondFor(null, 24), 24);
      final expired = AutomaticMaskTrialSelection(
        candidateVersion: AutomaticMaskTrialSelection.supportedVersion,
        classroomId: 'classroom-1',
        expiresAtMs: DateTime.now().millisecondsSinceEpoch - 1,
      );
      expect(teacherPresenceMaxFramesPerSecondFor(expired, 24), 24);
      final foreign = AutomaticMaskTrialSelection(
        candidateVersion: 'other',
        classroomId: 'classroom-1',
        expiresAtMs: DateTime.now().millisecondsSinceEpoch + 60000,
      );
      expect(teacherPresenceMaxFramesPerSecondFor(foreign, 24), 24);
    });
  });

  group('VideoProcessingModeController', () {
    late _FakeCaptureDriver captureDriver;
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
    late List<({VirtualBackgroundMode mode, String? reasonCode})>
    runtimeFailures;

    setUp(() {
      captureDriver = _FakeCaptureDriver();
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: _FakePermissionGate(),
        driver: captureDriver,
        videoProcessingPipeline: pipeline,
      );
      runtimeFailures = [];
    });

    tearDown(() async {
      await localMediaSession.disposeSession();
    });

    for (final mode in [
      VirtualBackgroundMode.blur,
      VirtualBackgroundMode.image,
    ]) {
      test(
        'awaits camera safety policy before $mode failure fallback',
        () async {
          final entered = Completer<void>();
          final release = Completer<void>();
          final subject = _controller(
            localMediaSession: localMediaSession,
            pipeline: pipeline,
            capability: _capability(blurSupported: true, imageSupported: true),
            blurDriver: _FakeBackgroundBlurDriver()..failProcessing = true,
            imageDriver: _FakeBackgroundImageReplacementDriver()
              ..failProcessing = true,
            runtimeFailures: runtimeFailures,
            beforeFailureFallback: () async {
              entered.complete();
              await release.future;
              await localMediaSession.setCameraEnabled(false);
            },
          );
          await localMediaSession.start();
          final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
          final activation = mode == VirtualBackgroundMode.blur
              ? subject.enableBackgroundBlur()
              : subject.enableBackgroundImageReplacement(_asset('chosen'));
          await entered.future;
          expect(pipeline.activeMode, mode);
          expect(localMediaSession.state.cameraEnabled, isTrue);
          release.complete();
          await activation;
          expect(pipeline.activeMode, VirtualBackgroundMode.none);
          expect(localMediaSession.state.cameraTrack, isNull);
          expect(localMediaSession.state.cameraEnabled, isFalse);
          expect(
            localMediaSession.state.microphoneTrack!.rawTrack,
            same(microphone),
          );
          expect(microphone.disposed, isFalse);
          expect(subject.currentState.requestedMode, mode);
          expect(subject.currentState.phase, VideoProcessingModePhase.failed);
          await subject.disposeController();
        },
      );
    }

    test('failed camera safety policy prevents raw fallback', () async {
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true, imageSupported: true),
        blurDriver: _FakeBackgroundBlurDriver()..failProcessing = true,
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
        beforeFailureFallback: () async {
          throw StateError('camera release failed');
        },
      );
      await localMediaSession.start();
      await expectLater(subject.enableBackgroundBlur(), throwsStateError);
      expect(pipeline.activeMode, VirtualBackgroundMode.blur);
      await localMediaSession.setCameraEnabled(false);
      await subject.disposeController();
    });

    test(
      'observed stall restores raw camera and keeps microphone and retry intent',
      () async {
        final image = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: image,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: true,
        );
        final raw = localMediaSession.state.cameraTrack!.rawTrack;
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        await subject.enableBackgroundImageReplacement(_asset('chosen'));
        final processed = localMediaSession.state.cameraTrack!.processedTrack;
        var sawBeforeRelease = false;
        final changed = await subject.reportObservedFailure(
          mode: VirtualBackgroundMode.image,
          reasonCode:
              'video_processing_capability.background_image_replacement_runtime_failed',
          isCurrent: () => true,
          beforeFallback: () {
            sawBeforeRelease = !processed.disposed;
          },
        );
        expect(changed, isTrue);
        expect(sawBeforeRelease, isTrue);
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          subject.currentState.requestedBackgroundImageAsset?.id,
          'chosen',
        );
        expect(localMediaSession.state.cameraTrack!.processedTrack, same(raw));
        expect(raw.disposed, isFalse);
        expect(microphone.disposed, isFalse);
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        expect(processed.disposed, isTrue);
        expect(subject.canRetryLastRequest, isTrue);
        await subject.retryLastRequest();
        expect(subject.currentState.activeMode, VirtualBackgroundMode.image);
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        await subject.disposeController();
      },
    );

    test(
      'stale observation and wrong mode cannot retire current output',
      () async {
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: _FakeBackgroundImageReplacementDriver(),
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: true,
        );
        await subject.enableBackgroundBlur();
        final processed = localMediaSession.state.cameraTrack!.processedTrack;
        expect(
          await subject.reportObservedFailure(
            mode: VirtualBackgroundMode.blur,
            reasonCode: 'stalled',
            isCurrent: () => false,
          ),
          isFalse,
        );
        expect(
          await subject.reportObservedFailure(
            mode: VirtualBackgroundMode.image,
            reasonCode: 'stalled',
            isCurrent: () => true,
          ),
          isFalse,
        );
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(processed),
        );
        expect(processed.disposed, isFalse);
        await subject.disposeController();
      },
    );

    test(
      'failure observer runs before rollback and cannot throw into media',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: true,
        );
        driver.failProcessing = true;
        var observed = 0;
        await subject.withFailureObserver((_) {
          observed++;
          throw StateError('observer');
        }, () => subject.enableBackgroundImageReplacement(_asset('fails')));
        expect(observed, 1);
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(localMediaSession.state.cameraTrack!.rawTrack),
        );
        await subject.disposeController();
      },
    );

    test(
      'camera-off image stays prepared until an actual track is bound',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: false,
          microphoneEnabled: true,
        );
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        expect(subject.currentState.phase, VideoProcessingModePhase.prepared);
        expect(subject.currentState.activeMode, VirtualBackgroundMode.none);
        expect(
          subject.currentState.requestedBackgroundImageAsset?.id,
          'selected',
        );
        expect(driver.processedTracks, isEmpty);
        await localMediaSession.setCameraEnabled(true);
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(subject.currentState.activeBackgroundImageAsset?.id, 'selected');
        expect(
          localMediaSession.state.cameraTrack!.processingMode,
          VirtualBackgroundMode.image,
        );
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        await localMediaSession.setCameraEnabled(false);
        expect(subject.currentState.phase, VideoProcessingModePhase.prepared);
        expect(subject.currentState.activeMode, VirtualBackgroundMode.none);
        await localMediaSession.setCameraEnabled(true);
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(driver.processedTracks, hasLength(2));
        await subject.disposeController();
      },
    );

    test(
      'camera-on image failure preserves raw camera and microphone then retries',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: false,
          microphoneEnabled: true,
        );
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        driver.failProcessing = true;
        await localMediaSession.setCameraEnabled(true);
        final raw = captureDriver.cameraTracks.single;
        expect(raw.disposed, false);
        expect(microphone.disposed, false);
        expect(localMediaSession.state.cameraTrack!.processedTrack, same(raw));
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        expect(localMediaSession.state.phase, LocalMediaSessionPhase.ready);
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(subject.currentState.activeMode, VirtualBackgroundMode.none);
        expect(subject.canRetryLastRequest, true);
        driver.failProcessing = false;
        await Future.wait([
          subject.retryLastRequest(),
          subject.retryLastRequest(),
          subject.retryLastRequest(),
        ]);
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(driver.initializeCalls, 2);
        expect(captureDriver.cameraTracks.single, same(raw));
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        await subject.disposeController();
      },
    );

    test(
      'camera replacement reflects actual bind and safely reports processor failure',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start();
        final microphone = localMediaSession.state.microphoneTrack!.rawTrack;
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        await localMediaSession.selectCamera('camera-2');
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(localMediaSession.state.cameraTrack!.deviceId, 'camera-2');
        driver.failProcessing = true;
        await localMediaSession.selectCamera('camera-1');
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          localMediaSession.state.cameraTrack!.processingMode,
          VirtualBackgroundMode.none,
        );
        expect(captureDriver.cameraTracks.last.disposed, false);
        expect(
          localMediaSession.state.microphoneTrack!.rawTrack,
          same(microphone),
        );
        expect(microphone.disposed, false);
        await subject.disableBackgroundImageReplacement();
        expect(subject.currentState.phase, VideoProcessingModePhase.none);
        expect(subject.currentState.requestedMode, VirtualBackgroundMode.none);
        expect(subject.canRetryLastRequest, false);
        await subject.disposeController();
      },
    );

    test(
      'camera-on cached module failure preserves its non-retryable reason',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: false,
          microphoneEnabled: true,
        );
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        driver.processError = StateError('module_reload_required');
        await localMediaSession.setCameraEnabled(true);
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          subject.currentState.failureReasonCode,
          'video_processing_capability.module_reload_required',
        );
        expect(subject.canRetryLastRequest, false);
        expect(captureDriver.cameraTracks.single.disposed, false);
        expect(captureDriver.microphoneTracks.single.disposed, false);
        expect(
          localMediaSession.state.cameraTrack!.processingMode,
          VirtualBackgroundMode.none,
        );
        await subject.retryLastRequest();
        expect(driver.initializeCalls, 1);
        await subject.disposeController();
      },
    );

    test(
      'leaving during initial camera processing never starts a late microphone',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver()
          ..processEntered = Completer<void>()
          ..processBarrier = Completer<void>();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        final starting = localMediaSession.start();
        await driver.processEntered!.future;
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.enablingImageReplacement,
        );
        final leaving = localMediaSession.disposeSession();
        driver.processBarrier!.complete();
        await Future.wait([starting, leaving]);
        expect(localMediaSession.state.phase, LocalMediaSessionPhase.disposed);
        expect(localMediaSession.state.cameraTrack, isNull);
        expect(localMediaSession.state.microphoneTrack, isNull);
        expect(captureDriver.cameraTracks.single.disposed, true);
        expect(captureDriver.microphoneTracks, isEmpty);
        expect(driver.processedTracks.single.disposed, true);
        await subject.disposeController();
      },
    );

    for (final fail in [false, true]) {
      test(
        'leaving during camera-on processing releases late tracks (failure=$fail)',
        () async {
          final driver = _FakeBackgroundImageReplacementDriver()
            ..processEntered = Completer<void>()
            ..processBarrier = Completer<void>()
            ..failProcessing = fail;
          final subject = _controller(
            localMediaSession: localMediaSession,
            pipeline: pipeline,
            capability: _capability(blurSupported: true, imageSupported: true),
            blurDriver: _FakeBackgroundBlurDriver(),
            imageDriver: driver,
            runtimeFailures: runtimeFailures,
          );
          await localMediaSession.start(
            cameraEnabled: false,
            microphoneEnabled: true,
          );
          await subject.enableBackgroundImageReplacement(_asset('selected'));
          final starting = localMediaSession.setCameraEnabled(true);
          await driver.processEntered!.future;
          final leaving = localMediaSession.disposeSession();
          driver.processBarrier!.complete();
          await Future.wait([starting, leaving]);
          expect(
            localMediaSession.state.phase,
            LocalMediaSessionPhase.disposed,
          );
          expect(localMediaSession.state.cameraTrack, isNull);
          expect(localMediaSession.state.microphoneTrack, isNull);
          expect(
            captureDriver.cameraTracks.every((track) => track.disposed),
            true,
          );
          expect(
            captureDriver.microphoneTracks.every((track) => track.disposed),
            true,
          );
          expect(driver.processedTracks.every((track) => track.disposed), true);
          expect(pipeline.isDisposed, true);
          await subject.disposeController();
        },
      );
    }

    test(
      'disposed mode never reports a late initializer failure into another scope',
      () async {
        final driver = _FakeBackgroundImageReplacementDriver()
          ..initializeEntered = Completer<void>()
          ..initializeBarrier = Completer<void>()
          ..failImageLoad = true;
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start();
        final pending = subject.enableBackgroundImageReplacement(
          _asset('old-session'),
        );
        await driver.initializeEntered!.future;
        subject.dispose();
        driver.initializeBarrier!.complete();
        await pending;
        await Future<void>.delayed(Duration.zero);
        expect(runtimeFailures, isEmpty);
        expect(subject.mounted, false);
        expect(pipeline.activeMode, VirtualBackgroundMode.none);
      },
    );

    test(
      'retry clears real capability failure and reads current gates and refreshed URL',
      () async {
        final enabled = StateProvider<bool>((ref) => true);
        final container = ProviderContainer(
          overrides: [
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.anonymous(),
            ),
            videoProcessingRuntimeEffectsFeatureFlagProvider.overrideWith(
              (ref) => ref.watch(enabled),
            ),
            videoProcessingRuntimeEnvironmentProvider.overrideWith((ref) {
              final failure = ref.watch(
                videoProcessingRuntimeInitializationFailureProvider,
              );
              return VideoProcessingRuntimeEnvironment(
                platform: VideoProcessingPlatform.flutterWeb,
                runtimeEffectsEnabled: ref.watch(
                  videoProcessingRuntimeEffectsFeatureFlagProvider,
                ),
                runtimeInitializationSucceeded: failure == null,
                runtimeFailureMode: failure?.mode,
                runtimeFailureReasonCode: failure?.reasonCode,
                verifiedSupportedModes: const [
                  VirtualBackgroundMode.none,
                  VirtualBackgroundMode.blur,
                  VirtualBackgroundMode.image,
                ],
              );
            }),
          ],
        );
        addTearDown(container.dispose);
        final driver = _FakeBackgroundImageReplacementDriver()
          ..failImageLoad = true;
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: container.read(videoProcessingCapabilityProvider),
          capabilityReader: () =>
              container.read(videoProcessingCapabilityProvider),
          runtimeFailureReporter: (mode, reason) {
            if (reason == null &&
                container
                        .read(
                          videoProcessingRuntimeInitializationFailureProvider,
                        )
                        ?.mode !=
                    mode) {
              return;
            }
            container
                .read(
                  videoProcessingRuntimeInitializationFailureProvider.notifier,
                )
                .state = reason == null
                ? null
                : VideoProcessingRuntimeInitializationFailure(
                    mode: mode,
                    reasonCode: reason,
                  );
          },
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: driver,
          runtimeFailures: runtimeFailures,
        );
        final subscription = container.listen(
          videoProcessingCapabilityProvider,
          (_, next) => subject.updateCapability(next),
        );
        addTearDown(subscription.close);
        await localMediaSession.start();
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .capabilityFor(VirtualBackgroundMode.image)
              .supportLevel,
          VideoProcessingSupportLevel.failedRuntimeInitialization,
        );
        expect(subject.canRetryLastRequest, true);
        await subject.enableBackgroundBlur();
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.blurEnabled,
        );
        expect(
          container
              .read(videoProcessingRuntimeInitializationFailureProvider)
              ?.mode,
          VirtualBackgroundMode.image,
        );
        await subject.enableBackgroundImageReplacement(_asset('another'));
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          subject.currentState.requestedBackgroundImageAsset?.id,
          'another',
        );
        expect(subject.canRetryLastRequest, true);
        container.read(enabled.notifier).state = false;
        expect(subject.canRetryLastRequest, false);
        await subject.retryLastRequest();
        expect(driver.initializeCalls, 2);
        expect(
          container.read(videoProcessingRuntimeInitializationFailureProvider),
          isNotNull,
        );
        container.read(enabled.notifier).state = true;
        driver.failImageLoad = false;
        const refreshed = BackgroundImageAsset(
          id: 'selected',
          imageUrl: 'https://cdn.aveli.test/backgrounds/selected.jpg?v=2',
        );
        await subject.retryLastRequest(imageAsset: refreshed);
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(driver.configurations.last.asset, refreshed);
        expect(
          container.read(videoProcessingRuntimeInitializationFailureProvider),
          isNull,
        );
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .supportsMode(VirtualBackgroundMode.image),
          true,
        );
        await subject.disposeController();
      },
    );

    for (final route in [
      'same image',
      'other image',
      'blur',
      'blur then none',
    ]) {
      test('explicit image choice recovers after failure via $route', () async {
        final container = ProviderContainer(
          overrides: [
            authSessionScopeProvider.overrideWithValue(
              const AuthSessionScope.anonymous(),
            ),
            videoProcessingRuntimeEnvironmentProvider.overrideWith((ref) {
              final failure = ref.watch(
                videoProcessingRuntimeInitializationFailureProvider,
              );
              return VideoProcessingRuntimeEnvironment(
                platform: VideoProcessingPlatform.flutterWeb,
                runtimeEffectsEnabled: true,
                runtimeInitializationSucceeded: failure == null,
                runtimeFailureMode: failure?.mode,
                runtimeFailureReasonCode: failure?.reasonCode,
                verifiedSupportedModes: const [
                  VirtualBackgroundMode.none,
                  VirtualBackgroundMode.blur,
                  VirtualBackgroundMode.image,
                ],
              );
            }),
          ],
        );
        addTearDown(container.dispose);
        final imageDriver = _FakeBackgroundImageReplacementDriver()
          ..failImageLoad = true;
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: container.read(videoProcessingCapabilityProvider),
          capabilityReader: () =>
              container.read(videoProcessingCapabilityProvider),
          runtimeFailureReporter: (mode, reason) {
            final failure = container.read(
              videoProcessingRuntimeInitializationFailureProvider,
            );
            if (reason == null && failure?.mode != mode) return;
            container
                .read(
                  videoProcessingRuntimeInitializationFailureProvider.notifier,
                )
                .state = reason == null
                ? null
                : VideoProcessingRuntimeInitializationFailure(
                    mode: mode,
                    reasonCode: reason,
                  );
          },
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: imageDriver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start();
        final rawCamera = captureDriver.cameraTracks.single;
        final microphone = captureDriver.microphoneTracks.single;
        await subject.enableBackgroundImageReplacement(_asset('selected'));
        expect(subject.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .supportsMode(VirtualBackgroundMode.image),
          false,
        );
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .canAttemptMode(VirtualBackgroundMode.image),
          true,
        );

        if (route.startsWith('blur')) {
          await subject.enableBackgroundBlur();
          expect(
            subject.currentState.phase,
            VideoProcessingModePhase.blurEnabled,
          );
        }
        if (route == 'blur then none') {
          await subject.disableBackgroundBlur();
          expect(subject.currentState.phase, VideoProcessingModePhase.none);
        }
        expect(
          container
              .read(videoProcessingRuntimeInitializationFailureProvider)
              ?.mode,
          VirtualBackgroundMode.image,
        );
        expect(imageDriver.initializeCalls, 1);
        imageDriver.failImageLoad = false;
        final selected = _asset(route == 'same image' ? 'selected' : 'another');
        await subject.enableBackgroundImageReplacement(selected);
        expect(
          subject.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(subject.currentState.activeBackgroundImageAsset, selected);
        expect(imageDriver.initializeCalls, 2);
        expect(
          container.read(videoProcessingRuntimeInitializationFailureProvider),
          isNull,
        );
        expect(captureDriver.cameraTracks, [rawCamera]);
        expect(captureDriver.microphoneTracks, [microphone]);
        expect(rawCamera.disposed, false);
        expect(microphone.disposed, false);
        await subject.disposeController();
      });
    }

    test('enables and disables blur through the canonical pipeline', () async {
      final blurDriver = _FakeBackgroundBlurDriver();
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true),
        blurDriver: blurDriver,
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
      );
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.enableBackgroundBlur();

      expect(subject.state.phase, VideoProcessingModePhase.blurEnabled);
      expect(subject.state.activeMode, VirtualBackgroundMode.blur);
      expect(pipeline.activeMode, VirtualBackgroundMode.blur);
      expect(localMediaSession.state.phase, LocalMediaSessionPhase.ready);
      expect(localMediaSession.state.cameraTrack?.rawTrack, same(rawTrack));
      expect(
        localMediaSession.state.cameraTrack?.processedTrack.id,
        'blurred-raw-camera-1-1',
      );
      expect(captureDriver.cameraTracks, hasLength(1));
      expect(runtimeFailures.single.reasonCode, isNull);

      await subject.disableBackgroundBlur();

      expect(subject.state.phase, VideoProcessingModePhase.none);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(
        localMediaSession.state.cameraTrack?.processedTrack,
        same(rawTrack),
      );
      expect(blurDriver.disposedProcessedTracks.single.disposed, true);

      await subject.disposeController();
    });

    test('emits mode switch diagnostics after blur activation', () async {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true),
        blurDriver: _FakeBackgroundBlurDriver(),
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
        diagnosticsSink: diagnostics.add,
      );
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );

      await subject.enableBackgroundBlur();

      final modeSwitch = diagnostics.lastWhere(
        (event) => event.eventName == 'teacher_presence_mode_switch_completed',
      );
      expect(modeSwitch.outcome, 'success');
      expect(modeSwitch.toData(), containsPair('requested_mode', 'blur'));
      expect(modeSwitch.toData(), containsPair('active_mode', 'blur'));

      await subject.disposeController();
    });

    test('fails closed when blur capability is unsupported', () async {
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: false),
        blurDriver: _FakeBackgroundBlurDriver(),
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
      );

      await subject.enableBackgroundBlur();

      expect(subject.state.phase, VideoProcessingModePhase.unsupported);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(runtimeFailures, isEmpty);

      await subject.disposeController();
    });

    test('falls back to NoneProcessor after runtime blur failure', () async {
      final blurDriver = _FakeBackgroundBlurDriver()..failProcessing = true;
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true),
        blurDriver: blurDriver,
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
      );
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.enableBackgroundBlur();

      expect(subject.state.phase, VideoProcessingModePhase.failed);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(
        subject.state.failureReasonCode,
        'video_processing_capability.background_blur_runtime_failed',
      );
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(localMediaSession.state.phase, LocalMediaSessionPhase.ready);
      expect(
        localMediaSession.state.cameraTrack?.processedTrack,
        same(rawTrack),
      );
      expect(
        runtimeFailures.single.reasonCode,
        subject.state.failureReasonCode,
      );

      await subject.disposeController();
    });

    test(
      'enables and disables image replacement through the pipeline',
      () async {
        final imageDriver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: imageDriver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );
        final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

        await subject.enableBackgroundImageReplacement(_asset('studio-blue'));

        expect(
          subject.state.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(subject.state.activeMode, VirtualBackgroundMode.image);
        expect(subject.state.isImageReplacementEnabled, true);
        expect(pipeline.activeMode, VirtualBackgroundMode.image);
        expect(localMediaSession.state.cameraTrack?.rawTrack, same(rawTrack));
        expect(
          localMediaSession.state.cameraTrack?.processedTrack.id,
          'image-studio-blue-raw-camera-1-1',
        );
        expect(imageDriver.configurations.single.asset.id, 'studio-blue');
        expect(runtimeFailures.single, (
          mode: VirtualBackgroundMode.image,
          reasonCode: null,
        ));

        await subject.disableBackgroundImageReplacement();

        expect(subject.state.phase, VideoProcessingModePhase.none);
        expect(subject.state.activeMode, VirtualBackgroundMode.none);
        expect(pipeline.activeMode, VirtualBackgroundMode.none);
        expect(
          localMediaSession.state.cameraTrack?.processedTrack,
          same(rawTrack),
        );
        expect(imageDriver.disposedProcessedTracks.single.disposed, true);

        await subject.disposeController();
      },
    );

    test(
      'no-ops repeated image replacement for the same active asset',
      () async {
        final imageDriver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: imageDriver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );

        await subject.enableBackgroundImageReplacement(_asset('studio-blue'));
        final firstProcessed =
            localMediaSession.state.cameraTrack!.processedTrack;
        await subject.enableBackgroundImageReplacement(
          _asset('studio-blue', description: 'Updated display label'),
        );

        expect(subject.state.activeMode, VirtualBackgroundMode.image);
        expect(subject.state.activeBackgroundImageAsset?.id, 'studio-blue');
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(firstProcessed),
        );
        expect(imageDriver.initializeCalls, 1);
        expect(imageDriver.configurations, hasLength(1));
        expect(imageDriver.processedTracks, hasLength(1));
        expect(imageDriver.disposedProcessedTracks, isEmpty);
        expect(runtimeFailures, hasLength(1));

        await subject.disposeController();
      },
    );

    test(
      'switches background image without changing capture ownership',
      () async {
        final imageDriver = _FakeBackgroundImageReplacementDriver();
        final subject = _controller(
          localMediaSession: localMediaSession,
          pipeline: pipeline,
          capability: _capability(blurSupported: true, imageSupported: true),
          blurDriver: _FakeBackgroundBlurDriver(),
          imageDriver: imageDriver,
          runtimeFailures: runtimeFailures,
        );
        await localMediaSession.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );
        final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

        await subject.enableBackgroundImageReplacement(_asset('studio-blue'));
        final firstProcessed =
            localMediaSession.state.cameraTrack!.processedTrack;
        await subject.switchBackgroundImage(_asset('library-green'));
        final secondProcessed =
            localMediaSession.state.cameraTrack!.processedTrack;

        expect(subject.state.activeMode, VirtualBackgroundMode.image);
        expect(localMediaSession.state.cameraTrack?.rawTrack, same(rawTrack));
        expect(firstProcessed.id, 'image-studio-blue-raw-camera-1-1');
        expect(secondProcessed.id, 'image-library-green-raw-camera-1-2');
        expect(imageDriver.configurations.map((config) => config.asset.id), [
          'studio-blue',
          'library-green',
        ]);
        expect(
          imageDriver.disposedProcessedTracks.single,
          same(firstProcessed),
        );
        expect(captureDriver.cameraTracks, hasLength(1));

        await subject.disposeController();
      },
    );

    test('fails closed when image capability is unsupported', () async {
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true, imageSupported: false),
        blurDriver: _FakeBackgroundBlurDriver(),
        imageDriver: _FakeBackgroundImageReplacementDriver(),
        runtimeFailures: runtimeFailures,
      );

      await subject.enableBackgroundImageReplacement(_asset('studio-blue'));

      expect(subject.state.phase, VideoProcessingModePhase.unsupported);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(runtimeFailures, isEmpty);

      await subject.disposeController();
    });

    test('falls back to NoneProcessor after image load failure', () async {
      final imageDriver = _FakeBackgroundImageReplacementDriver()
        ..failImageLoad = true;
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true, imageSupported: true),
        blurDriver: _FakeBackgroundBlurDriver(),
        imageDriver: imageDriver,
        runtimeFailures: runtimeFailures,
      );
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.enableBackgroundImageReplacement(_asset('broken'));

      expect(subject.state.phase, VideoProcessingModePhase.failed);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(
        subject.state.failureReasonCode,
        'video_processing_capability.background_image_replacement_image_load_failed',
      );
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(
        localMediaSession.state.cameraTrack?.processedTrack,
        same(rawTrack),
      );
      expect(runtimeFailures.single, (
        mode: VirtualBackgroundMode.image,
        reasonCode: subject.state.failureReasonCode,
      ));

      final recoveredCapability = _capability(
        blurSupported: true,
        imageSupported: false,
      );
      expect(
        recoveredCapability.supportsMode(VirtualBackgroundMode.blur),
        true,
      );

      await subject.disposeController();
    });

    test('falls back to NoneProcessor after image runtime failure', () async {
      final imageDriver = _FakeBackgroundImageReplacementDriver()
        ..failProcessing = true;
      final subject = _controller(
        localMediaSession: localMediaSession,
        pipeline: pipeline,
        capability: _capability(blurSupported: true, imageSupported: true),
        blurDriver: _FakeBackgroundBlurDriver(),
        imageDriver: imageDriver,
        runtimeFailures: runtimeFailures,
      );
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.enableBackgroundImageReplacement(_asset('studio-blue'));

      expect(subject.state.phase, VideoProcessingModePhase.failed);
      expect(subject.state.activeMode, VirtualBackgroundMode.none);
      expect(
        subject.state.failureReasonCode,
        'video_processing_capability.background_image_replacement_runtime_failed',
      );
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(
        localMediaSession.state.cameraTrack?.processedTrack,
        same(rawTrack),
      );
      expect(runtimeFailures.single, (
        mode: VirtualBackgroundMode.image,
        reasonCode: subject.state.failureReasonCode,
      ));

      await subject.disposeController();
    });
  });
}

VideoProcessingModeController<_FakeTrack, _FakeTrack> _controller({
  required LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession,
  required VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline,
  required VideoProcessingCapability capability,
  required _FakeBackgroundBlurDriver blurDriver,
  required _FakeBackgroundImageReplacementDriver imageDriver,
  required List<({VirtualBackgroundMode mode, String? reasonCode})>
  runtimeFailures,
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  VideoProcessingCapability Function()? capabilityReader,
  VideoProcessingRuntimeFailureReporter? runtimeFailureReporter,
  Future<void> Function()? beforeFailureFallback,
}) {
  return VideoProcessingModeController<_FakeTrack, _FakeTrack>(
    localMediaSession: localMediaSession,
    videoProcessingPipeline: pipeline,
    capability: capability,
    backgroundBlurProcessorFactory: () {
      return BackgroundBlurProcessor<_FakeTrack>(
        configuration: teacherPresenceBackgroundBlurConfiguration,
        driver: blurDriver,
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
    capabilityReader: capabilityReader,
    beforeFailureFallback: beforeFailureFallback,
    runtimeFailureReporter: (mode, reasonCode) {
      runtimeFailureReporter?.call(mode, reasonCode);
      runtimeFailures.add((mode: mode, reasonCode: reasonCode));
    },
    diagnosticsSink: diagnosticsSink,
  );
}

VideoProcessingCapability _capability({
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

BackgroundImageAsset _asset(String id, {String? description}) {
  return BackgroundImageAsset(
    id: id,
    imageUrl: 'https://cdn.aveli.test/backgrounds/$id.jpg',
    description: description,
  );
}
