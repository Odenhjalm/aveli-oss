import 'dart:async';
import 'live_background_runtime_repository_test.dart'
    show LiveBackgroundTestRepository;
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/background_blur_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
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

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async {
    return const [
      LocalMediaDevice(
        id: 'camera-1',
        label: 'Camera 1',
        kind: LocalMediaDeviceKind.camera,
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
    return _FakeTrack('microphone-1', deviceId);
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
  final List<_FakeTrack> processedTracks = [];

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
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {}
}

final class _FakeBackgroundImageReplacementDriver
    implements BackgroundImageReplacementTrackDriver<_FakeTrack> {
  Object? initializeError;
  Object? processError;
  Object? disposeError;
  Completer<void>? disposeBarrier;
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
    final error = initializeError;
    if (error != null) throw error;
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    if (processError != null) throw processError!;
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
    await disposeBarrier?.future;
    if (disposeError != null) throw disposeError!;
    disposedProcessedTracks.add(track);
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {}
}

void main() {
  group('LiveClassroomVideoEffectsController', () {
    late VideoProcessingPipeline<_FakeTrack, _FakeTrack> pipeline;
    late LocalMediaSession<_FakeTrack, _FakeTrack> localMediaSession;
    late _FakeBackgroundBlurDriver blurDriver;
    late _FakeBackgroundImageReplacementDriver imageDriver;
    late VideoProcessingModeController<_FakeTrack, _FakeTrack> modeController;
    late int publishSyncCalls;
    Future<void> Function()? beforeFailureFallback;

    setUp(() async {
      beforeFailureFallback = null;
      pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      localMediaSession = LocalMediaSession<_FakeTrack, _FakeTrack>(
        permissionGate: _FakePermissionGate(),
        driver: _FakeCaptureDriver(),
        videoProcessingPipeline: pipeline,
      );
      blurDriver = _FakeBackgroundBlurDriver();
      imageDriver = _FakeBackgroundImageReplacementDriver();
      modeController = VideoProcessingModeController<_FakeTrack, _FakeTrack>(
        localMediaSession: localMediaSession,
        videoProcessingPipeline: pipeline,
        capability: _capability(),
        beforeFailureFallback: () async => await beforeFailureFallback?.call(),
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
      );
      publishSyncCalls = 0;
      await localMediaSession.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
    });

    tearDown(() async {
      await modeController.disposeController();
      await localMediaSession.disposeSession();
    });

    for (final mode in [
      VirtualBackgroundMode.blur,
      VirtualBackgroundMode.image,
    ]) {
      test(
        'selected local ${mode.name} failure pauses before sync and never restores raw',
        () async {
          final pauseBarrier = Completer<void>();
          final operations = <String>[];
          final synchronizedTracks = <_FakeTrack?>[];
          final subject = _subject(
            modeController: modeController,
            localBackgroundSelected: () => true,
            pauseCamera: () async {
              operations.add('pause-start');
              await pauseBarrier.future;
              await localMediaSession.setCameraEnabled(false);
              operations.add('pause-complete');
            },
            syncPublishedMedia: () async {
              operations.add('sync');
              synchronizedTracks.add(
                localMediaSession.state.cameraTrack?.processedTrack,
              );
            },
          );
          if (mode == VirtualBackgroundMode.image) {
            await subject.enableBackgroundImageReplacement(_defaultAsset);
          } else {
            await subject.enableBackgroundBlur();
          }
          final raw = localMediaSession.state.cameraTrack!.rawTrack;
          final processed = localMediaSession.state.cameraTrack!.processedTrack;
          operations.clear();
          synchronizedTracks.clear();

          final recovery = subject.recoverObservedFailure(
            mode: mode,
            failure: LiveBackgroundFailure.frameStalled,
            isCurrent: () => localMediaSession.state.cameraEnabled,
          );
          await Future<void>.delayed(Duration.zero);
          expect(operations, ['pause-start']);
          expect(pipeline.activeMode, mode);
          expect(
            localMediaSession.state.cameraTrack!.processedTrack,
            same(processed),
          );
          expect(synchronizedTracks, isEmpty);
          pauseBarrier.complete();
          await recovery;

          expect(operations, ['pause-start', 'pause-complete', 'sync']);
          expect(synchronizedTracks, [null]);
          expect(localMediaSession.state.cameraEnabled, isFalse);
          expect(localMediaSession.state.cameraTrack, isNull);
          expect(raw.disposed, isTrue);
          expect(pipeline.activeMode, mode);
          expect(modeController.currentState.requestedMode, mode);
          subject.dispose();
        },
      );
    }

    test(
      'selected local pause failure cannot restore or publish raw',
      () async {
        final repository = _V2RecoveryRepository();
        final attempt = repository.beginAttempt(mode: 'image', stage: 'effect');
        final subject = _subject(
          modeController: modeController,
          localBackgroundSelected: () => true,
          pauseCamera: () async => throw StateError('capture cleanup rejected'),
          syncPublishedMedia: () async => publishSyncCalls++,
        );
        await subject.enableBackgroundImageReplacement(_defaultAsset);
        final processed = localMediaSession.state.cameraTrack!.processedTrack;
        await expectLater(
          subject.recoverObservedFailure(
            mode: VirtualBackgroundMode.image,
            failure: LiveBackgroundFailure.frameStalled,
            isCurrent: () => true,
            attempt: attempt,
          ),
          throwsA(
            isA<LiveBackgroundEffectFailure>().having(
              (error) => error.failure,
              'failure',
              LiveBackgroundFailure.cleanupFailed,
            ),
          ),
        );
        expect(publishSyncCalls, 1);
        expect(pipeline.activeMode, VirtualBackgroundMode.image);
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(processed),
        );
        expect(repository.events.last['failure'], 'cleanup_failed');
        expect(attempt.firstFailure!['failure'], 'frame_stalled');
        subject.dispose();
        repository.dispose();
      },
    );

    test(
      'selected local unpublish failure leaves camera paused without raw rollback',
      () async {
        var failSync = false;
        final subject = _subject(
          modeController: modeController,
          localBackgroundSelected: () => true,
          pauseCamera: () => localMediaSession.setCameraEnabled(false),
          syncPublishedMedia: () async {
            publishSyncCalls++;
            if (failSync) throw StateError('unpublish failed');
          },
        );
        await subject.enableBackgroundBlur();
        failSync = true;
        await expectLater(
          subject.recoverObservedFailure(
            mode: VirtualBackgroundMode.blur,
            failure: LiveBackgroundFailure.frameStalled,
            isCurrent: () => localMediaSession.state.cameraEnabled,
          ),
          throwsA(
            isA<LiveBackgroundEffectFailure>().having(
              (error) => error.failure,
              'failure',
              LiveBackgroundFailure.publishSync,
            ),
          ),
        );
        expect(publishSyncCalls, 2);
        expect(localMediaSession.state.cameraEnabled, isFalse);
        expect(localMediaSession.state.cameraTrack, isNull);
        expect(pipeline.activeMode, VirtualBackgroundMode.blur);
        expect(subject.canRetry, isTrue);
        subject.dispose();
      },
    );

    test('stale local failure cannot pause a newer camera request', () async {
      var pauseCalls = 0;
      final subject = _subject(
        modeController: modeController,
        localBackgroundSelected: () => true,
        pauseCamera: () async => pauseCalls++,
        syncPublishedMedia: () async => publishSyncCalls++,
      );
      await subject.enableBackgroundBlur();
      await subject.recoverObservedFailure(
        mode: VirtualBackgroundMode.blur,
        failure: LiveBackgroundFailure.frameStalled,
        isCurrent: () => false,
      );
      expect(pauseCalls, 0);
      expect(publishSyncCalls, 1);
      expect(localMediaSession.state.cameraEnabled, isTrue);
      subject.dispose();
    });

    test('ordinary web failure preserves the existing raw fallback', () async {
      var pauseCalls = 0;
      final subject = _subject(
        modeController: modeController,
        localBackgroundSelected: () => false,
        pauseCamera: () async => pauseCalls++,
        syncPublishedMedia: () async => publishSyncCalls++,
      );
      await subject.enableBackgroundBlur();
      final raw = localMediaSession.state.cameraTrack!.rawTrack;
      await subject.recoverObservedFailure(
        mode: VirtualBackgroundMode.blur,
        failure: LiveBackgroundFailure.frameStalled,
        isCurrent: () => true,
      );
      expect(pauseCalls, 0);
      expect(publishSyncCalls, 2);
      expect(localMediaSession.state.cameraEnabled, isTrue);
      expect(localMediaSession.state.cameraTrack!.processedTrack, same(raw));
      expect(raw.disposed, isFalse);
      subject.dispose();
    });

    test(
      'selected local activation failure pauses before None rollback and only syncs empty video',
      () async {
        final synchronizedTracks = <_FakeTrack?>[];
        final rawWasReprocessed = <bool>[];
        final originalSlot = localMediaSession.state.cameraTrack;
        final removeListener = localMediaSession.addListener((state) {
          final slot = state.cameraTrack;
          if (slot != null &&
              !identical(slot, originalSlot) &&
              slot.processingMode == VirtualBackgroundMode.none) {
            rawWasReprocessed.add(true);
          }
        }, fireImmediately: false);
        addTearDown(removeListener);
        final raw = localMediaSession.state.cameraTrack!.rawTrack;
        imageDriver.processError = StateError('local helper disconnected');
        final pauseBarrier = Completer<void>();
        beforeFailureFallback = () async {
          await pauseBarrier.future;
          await localMediaSession.setCameraEnabled(false);
        };
        final subject = _subject(
          modeController: modeController,
          localBackgroundSelected: () => true,
          pauseCamera: () => localMediaSession.setCameraEnabled(false),
          syncPublishedMedia: () async {
            synchronizedTracks.add(
              localMediaSession.state.cameraTrack?.processedTrack,
            );
          },
        );
        final activation = subject.enableBackgroundImageReplacement(
          _defaultAsset,
        );
        final expectation = expectLater(
          activation,
          throwsA(isA<LiveBackgroundEffectFailure>()),
        );
        await Future<void>.delayed(Duration.zero);
        expect(synchronizedTracks, isEmpty);
        pauseBarrier.complete();
        await expectation;
        expect(synchronizedTracks, [null]);
        expect(rawWasReprocessed, isEmpty);
        expect(raw.disposed, isTrue);
        expect(localMediaSession.state.cameraEnabled, isFalse);
        expect(localMediaSession.state.cameraTrack, isNull);
        expect(modeController.hasRestoredNone, isTrue);
        subject.dispose();
      },
    );

    test(
      'selected local activation pause failure prevents fallback publication',
      () async {
        imageDriver.processError = StateError('local helper disconnected');
        beforeFailureFallback = () async =>
            throw StateError('capture pause rejected');
        final subject = _subject(
          modeController: modeController,
          localBackgroundSelected: () => true,
          pauseCamera: () async => throw StateError('capture pause rejected'),
          syncPublishedMedia: () async => publishSyncCalls++,
        );
        await expectLater(
          subject.enableBackgroundImageReplacement(_defaultAsset),
          throwsA(
            isA<LiveBackgroundEffectFailure>().having(
              (error) => error.failure,
              'failure',
              LiveBackgroundFailure.cleanupFailed,
            ),
          ),
        );
        expect(publishSyncCalls, 0);
        expect(modeController.hasRestoredNone, isFalse);
        subject.dispose();
      },
    );

    test(
      'observed failure falls back through sole owner and preserves first error across publish failure',
      () async {
        final repository = _V2RecoveryRepository();
        var failPublish = false;
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls++;
            if (failPublish) throw StateError('publish');
          },
        );
        await subject.enableBackgroundImageReplacement(_defaultAsset);
        final raw = localMediaSession.state.cameraTrack!.rawTrack;
        final attempt = repository.beginAttempt(mode: 'image', stage: 'effect');
        failPublish = true;
        await expectLater(
          subject.recoverObservedFailure(
            mode: VirtualBackgroundMode.image,
            failure: LiveBackgroundFailure.frameStalled,
            isCurrent: () => true,
            attempt: attempt,
          ),
          throwsA(
            isA<LiveBackgroundEffectFailure>().having(
              (error) => error.failure,
              'failure',
              LiveBackgroundFailure.publishSync,
            ),
          ),
        );
        final failures = repository.events
            .where((event) => event['event'] == 'failed')
            .toList();
        expect(failures.map((event) => event['failure']), [
          'frame_stalled',
          'publish_sync',
        ]);
        for (final event in failures) {
          expect((event['first_failure'] as Map)['failure'], 'frame_stalled');
          expect(event['attempt_id'], attempt.id);
        }
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.failed,
        );
        expect(localMediaSession.state.cameraTrack!.processedTrack, same(raw));
        expect(raw.disposed, isFalse);
        expect(subject.canRetry, isTrue);
        failPublish = false;
        await subject.retryBackgroundImageReplacement(_defaultAsset);
        expect(
          modeController.currentState.activeMode,
          VirtualBackgroundMode.image,
        );
        expect(publishSyncCalls, 3);
        subject.dispose();
        repository.dispose();
      },
    );

    test(
      'original activation failure is recorded before fallback publication',
      () async {
        final repository = _V2RecoveryRepository();
        final attempt = repository.beginAttempt(mode: 'image', stage: 'effect');
        imageDriver.processError = StateError('unclassified processor failure');
        var firstSeenBeforePublication = false;
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            firstSeenBeforePublication = repository.events.any(
              (event) => event['event'] == 'failed',
            );
            throw StateError('second publish failure');
          },
        );
        await expectLater(
          subject.withDiagnosticAttempt(
            attempt,
            () => subject.enableBackgroundImageReplacement(_defaultAsset),
          ),
          throwsA(isA<LiveBackgroundEffectFailure>()),
        );
        expect(firstSeenBeforePublication, isTrue);
        final first = attempt.firstFailure!;
        expect(first['stage'], 'processor');
        expect(first['failure'], isNot('publish_sync'));
        final publish = repository.events.lastWhere(
          (event) => event['stage'] == 'publish',
        );
        expect(publish['first_failure'], first);
        subject.dispose();
        repository.dispose();
      },
    );

    test(
      'superseded output failure neither restores None nor republishes',
      () async {
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls++;
          },
        );
        await subject.enableBackgroundBlur();
        final output = localMediaSession.state.cameraTrack!.processedTrack;
        await subject.recoverObservedFailure(
          mode: VirtualBackgroundMode.blur,
          failure: LiveBackgroundFailure.frameStalled,
          isCurrent: () => false,
        );
        expect(publishSyncCalls, 1);
        expect(output.disposed, isFalse);
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(output),
        );
        subject.dispose();
      },
    );

    test('cleanup rejection cannot claim None or fallback success', () async {
      final repository = _V2RecoveryRepository();
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls++;
        },
      );
      await subject.enableBackgroundImageReplacement(_defaultAsset);
      final attempt = repository.beginAttempt(mode: 'image', stage: 'effect');
      final output = localMediaSession.state.cameraTrack!.processedTrack;
      imageDriver.disposeError = StateError('cleanup rejected');
      await expectLater(
        subject.recoverObservedFailure(
          mode: VirtualBackgroundMode.image,
          failure: LiveBackgroundFailure.frameStalled,
          isCurrent: () => true,
          attempt: attempt,
        ),
        throwsA(
          isA<LiveBackgroundEffectFailure>().having(
            (error) => error.failure,
            'failure',
            LiveBackgroundFailure.cleanupFailed,
          ),
        ),
      );
      expect(publishSyncCalls, 1);
      expect(output.disposed, isFalse);
      expect(modeController.hasRestoredNone, isFalse);
      expect(
        repository.events.any(
          (event) =>
              event['stage'] == 'fallback' && event['event'] == 'succeeded',
        ),
        isFalse,
      );
      final last = repository.events.last;
      expect(last['failure'], 'cleanup_failed');
      expect((last['first_failure'] as Map)['failure'], 'frame_stalled');
      imageDriver.disposeError = null;
      subject.dispose();
      repository.dispose();
    });

    test(
      'new intent during cleanup wins over stale recovery publication',
      () async {
        final repository = _V2RecoveryRepository();
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls++;
          },
        );
        await subject.enableBackgroundImageReplacement(_defaultAsset);
        final attempt = repository.beginAttempt(mode: 'image', stage: 'effect');
        final barrier = imageDriver.disposeBarrier = Completer<void>();
        var current = true;
        final recovery = subject.recoverObservedFailure(
          mode: VirtualBackgroundMode.image,
          failure: LiveBackgroundFailure.frameStalled,
          isCurrent: () => current,
          attempt: attempt,
        );
        await Future<void>.delayed(Duration.zero);
        current = false;
        final newer = modeController.enableBackgroundBlur();
        barrier.complete();
        await recovery;
        await newer;
        expect(publishSyncCalls, 1);
        expect(
          modeController.currentState.activeMode,
          VirtualBackgroundMode.none,
        );
        await modeController.enableBackgroundBlur();
        expect(
          modeController.currentState.activeMode,
          VirtualBackgroundMode.blur,
        );
        expect(
          repository.events.any(
            (event) =>
                event['stage'] == 'fallback' && event['event'] == 'succeeded',
          ),
          isFalse,
        );
        subject.dispose();
        repository.dispose();
      },
    );

    test('v2 spontaneous binding never reports observed output success', () {
      final repository = _V2RecoveryRepository();
      final observer = LiveBackgroundRebindDiagnostics(
        repository,
        isCurrent: () => true,
        explicitAttemptPending: () => false,
      );
      observer.observe(
        const VideoProcessingModeState(
          phase: VideoProcessingModePhase.enablingBlur,
          activeMode: VirtualBackgroundMode.none,
          requestedMode: VirtualBackgroundMode.blur,
        ),
      );
      observer.observe(
        const VideoProcessingModeState(
          phase: VideoProcessingModePhase.blurEnabled,
          activeMode: VirtualBackgroundMode.blur,
          requestedMode: VirtualBackgroundMode.blur,
        ),
      );
      expect(repository.events.map((event) => event['event']), [
        'started',
        'prepared',
      ]);
      observer.dispose();
      repository.dispose();
    });

    test(
      'spontaneous real camera bind emits one server failure pair',
      () async {
        await localMediaSession.setCameraEnabled(false);
        await modeController.enableBackgroundImageReplacement(
          const BackgroundImageAsset(id: 'asset', imageUrl: '/asset.jpg'),
        );
        final repository = LiveBackgroundTestRepository();
        final observer = LiveBackgroundRebindDiagnostics(
          repository,
          isCurrent: () => true,
          explicitAttemptPending: () => false,
        );
        final remove = modeController.addListener(
          observer.observe,
          fireImmediately: false,
        );
        imageDriver.processError = StateError('late-camera-processor-failure');
        await localMediaSession.setCameraEnabled(true);
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.failed,
        );
        expect(repository.events.map((event) => event['event']), [
          'started',
          'failed',
        ]);
        expect(repository.events.last['failure'], 'processor_init');
        expect(
          repository.events.map((event) => event['attempt_id']).toSet(),
          hasLength(1),
        );
        remove();
        observer.dispose();
      },
    );

    test(
      'recapture failure while publish sync waits cannot report success',
      () async {
        final diagnostics = <TeacherPresenceQualityDiagnostic>[];
        final syncEntered = Completer<void>();
        final syncRelease = Completer<void>();
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            syncEntered.complete();
            await syncRelease.future;
          },
          diagnosticsSink: diagnostics.add,
        );
        final activation = subject.enableBackgroundImageReplacement();
        final failed = expectLater(
          activation,
          throwsA(isA<LiveBackgroundEffectFailure>()),
        );
        await syncEntered.future;
        await localMediaSession.setCameraEnabled(false);
        imageDriver.processError = StateError('recapture-process-failure');
        await localMediaSession.setCameraEnabled(true);
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.failed,
        );
        syncRelease.complete();
        await failed;
        expect(diagnostics.single.outcome, 'failure');
        expect(
          diagnostics.where((event) => event.outcome == 'success'),
          isEmpty,
        );
      },
    );

    test(
      'disposed higher controller cannot publish after pending activation',
      () async {
        final barrier = Completer<void>();
        var current = true;
        final subject =
            LiveClassroomVideoEffectsController<_FakeTrack, _FakeTrack>(
              modeController: modeController,
              activeModeReader: () => modeController.currentState.activeMode,
              activeBackgroundImageAssetReader: () =>
                  modeController.currentState.activeBackgroundImageAsset,
              defaultBackgroundImageAsset: const BackgroundImageAsset(
                id: 'asset',
                imageUrl: '/asset.jpg',
              ),
              isCurrent: () => current,
              syncPublishedMedia: () async {
                publishSyncCalls++;
                await barrier.future;
              },
            );
        final activation = subject.enableBackgroundImageReplacement();
        final failed = expectLater(
          activation,
          throwsA(isA<TeacherPresenceAssetRequestSuperseded>()),
        );
        while (publishSyncCalls == 0) {
          await Future<void>.delayed(Duration.zero);
        }
        current = false;
        subject.dispose();
        barrier.complete();
        await failed;
        expect(publishSyncCalls, 1);
      },
    );

    test(
      'swallowed processor failure reports failure and real same-image retry succeeds',
      () async {
        final diagnostics = <TeacherPresenceQualityDiagnostic>[];
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
          diagnosticsSink: diagnostics.add,
        );
        imageDriver.initializeError = StateError('private-init-failure');
        await expectLater(
          subject.enableBackgroundImageReplacement(),
          throwsA(isA<LiveBackgroundEffectFailure>()),
        );
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.failed,
        );
        expect(diagnostics.last.outcome, 'failure');
        imageDriver.initializeError = null;
        await subject.retryBackgroundImageReplacement();
        expect(
          modeController.currentState.activeMode,
          VirtualBackgroundMode.image,
        );
        expect(imageDriver.configurations, hasLength(2));
        expect(diagnostics.last.outcome, 'success');
      },
    );

    test(
      'publish sync failure is recorded and retry syncs the unchanged successful processor',
      () async {
        final diagnostics = <TeacherPresenceQualityDiagnostic>[];
        var failSync = true;
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
            if (failSync) throw StateError('private-publish-failure');
          },
          diagnosticsSink: diagnostics.add,
        );
        await expectLater(
          subject.enableBackgroundImageReplacement(),
          throwsA(isA<LiveBackgroundEffectFailure>()),
        );
        expect(diagnostics.last.outcome, 'failure');
        expect(subject.canRetry, isTrue);
        failSync = false;
        await subject.retryBackgroundImageReplacement();
        expect(imageDriver.configurations, hasLength(1));
        expect(publishSyncCalls, 2);
        expect(diagnostics.last.outcome, 'success');
      },
    );

    test(
      'camera off is prepared and none clears the prepared processor',
      () async {
        final diagnostics = <TeacherPresenceQualityDiagnostic>[];
        await localMediaSession.setCameraEnabled(false);
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
          diagnosticsSink: diagnostics.add,
        );
        await subject.enableBackgroundImageReplacement();
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.prepared,
        );
        expect(
          modeController.currentState.activeMode,
          VirtualBackgroundMode.none,
        );
        expect(diagnostics.last.outcome, 'prepared');
        await subject.disableProcessing();
        expect(
          modeController.currentState.phase,
          VideoProcessingModePhase.none,
        );
        expect(pipeline.activeMode, VirtualBackgroundMode.none);
        expect(publishSyncCalls, 2);
      },
    );

    test('enables blur then syncs published media', () async {
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
      );
      final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

      await subject.enableBackgroundBlur();

      final slot = localMediaSession.state.cameraTrack!;
      expect(modeController.state.activeMode, VirtualBackgroundMode.blur);
      expect(pipeline.activeMode, VirtualBackgroundMode.blur);
      expect(slot.rawTrack, same(rawTrack));
      expect(slot.processedTrack.id, 'blurred-raw-camera-1-1');
      expect(slot.processedTrack, isNot(same(rawTrack)));
      expect(publishSyncCalls, 1);
    });

    test('emits activation diagnostics after publish sync completes', () async {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
        diagnosticsSink: diagnostics.add,
      );

      await subject.enableBackgroundBlur();

      expect(publishSyncCalls, 1);
      final activation = diagnostics.singleWhere(
        (event) =>
            event.eventName == 'teacher_presence_effect_activation_completed',
      );
      expect(activation.outcome, 'success');
      expect(activation.toData(), containsPair('requested_mode', 'blur'));
      expect(activation.toData(), containsPair('previous_active_mode', 'none'));
      expect(activation.toData(), containsPair('active_mode', 'blur'));
      expect(activation.toData(), containsPair('same_mode_request', false));
    });

    test('no-ops same active blur without processor or publish work', () async {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
        diagnosticsSink: diagnostics.add,
      );

      await subject.enableBackgroundBlur();
      final processedTrack =
          localMediaSession.state.cameraTrack!.processedTrack;
      await subject.enableBackgroundBlur();

      final activation = diagnostics.lastWhere(
        (event) =>
            event.eventName == 'teacher_presence_effect_activation_completed',
      );
      expect(activation.outcome, 'noop');
      expect(activation.toData(), containsPair('requested_mode', 'blur'));
      expect(activation.toData(), containsPair('previous_active_mode', 'blur'));
      expect(activation.toData(), containsPair('same_mode_request', true));
      expect(
        activation.toData(),
        containsPair('noop_reason', 'same_active_mode'),
      );
      expect(
        localMediaSession.state.cameraTrack!.processedTrack,
        same(processedTrack),
      );
      expect(blurDriver.processedTracks, hasLength(1));
      expect(publishSyncCalls, 1);
    });

    test(
      'enables image replacement with the canonical default asset',
      () async {
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );

        await subject.enableBackgroundImageReplacement();

        final slot = localMediaSession.state.cameraTrack!;
        expect(modeController.state.activeMode, VirtualBackgroundMode.image);
        expect(pipeline.activeMode, VirtualBackgroundMode.image);
        expect(slot.processedTrack.id, contains('image-aveli-default'));
        expect(imageDriver.configurations.single.asset, _defaultAsset);
        expect(publishSyncCalls, 1);
      },
    );

    test(
      'no-ops same active background asset without processor or publish work',
      () async {
        final diagnostics = <TeacherPresenceQualityDiagnostic>[];
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
          diagnosticsSink: diagnostics.add,
        );

        await subject.enableBackgroundImageReplacement();
        final firstProcessed =
            localMediaSession.state.cameraTrack!.processedTrack;
        await subject.enableBackgroundImageReplacement();

        final activation = diagnostics.lastWhere(
          (event) =>
              event.eventName == 'teacher_presence_effect_activation_completed',
        );
        expect(activation.outcome, 'noop');
        expect(activation.toData(), containsPair('requested_mode', 'image'));
        expect(
          activation.toData(),
          containsPair('previous_active_mode', 'image'),
        );
        expect(activation.toData(), containsPair('same_mode_request', true));
        expect(
          activation.toData(),
          containsPair('same_background_asset_request', true),
        );
        expect(
          activation.toData(),
          containsPair('noop_reason', 'same_active_background_asset'),
        );
        expect(
          localMediaSession.state.cameraTrack!.processedTrack,
          same(firstProcessed),
        );
        expect(imageDriver.configurations, hasLength(1));
        expect(imageDriver.processedTracks, hasLength(1));
        expect(publishSyncCalls, 1);
      },
    );

    test('same background mode with different asset still processes', () async {
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
      );

      await subject.enableBackgroundImageReplacement(
        _backgroundAsset('studio-blue'),
      );
      final firstProcessed =
          localMediaSession.state.cameraTrack!.processedTrack;
      await subject.enableBackgroundImageReplacement(
        _backgroundAsset('library-green'),
      );

      final secondProcessed =
          localMediaSession.state.cameraTrack!.processedTrack;
      expect(modeController.state.activeMode, VirtualBackgroundMode.image);
      expect(
        modeController.state.activeBackgroundImageAsset?.id,
        'library-green',
      );
      expect(secondProcessed, isNot(same(firstProcessed)));
      expect(imageDriver.configurations.map((config) => config.asset.id), [
        'studio-blue',
        'library-green',
      ]);
      expect(imageDriver.processedTracks, hasLength(2));
      expect(publishSyncCalls, 2);
    });

    test(
      'background image disable restores NoneProcessor and syncs published media',
      () async {
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );
        final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

        await subject.enableBackgroundImageReplacement();
        final imageTrack = localMediaSession.state.cameraTrack!.processedTrack;
        await subject.disableProcessing();

        final slot = localMediaSession.state.cameraTrack!;
        expect(modeController.state.activeMode, VirtualBackgroundMode.none);
        expect(pipeline.activeMode, VirtualBackgroundMode.none);
        expect(slot.processedTrack, same(rawTrack));
        expect(imageDriver.disposedProcessedTracks.single, same(imageTrack));
        expect(publishSyncCalls, 2);
      },
    );

    test(
      'disable restores NoneProcessor and keeps the session synced',
      () async {
        final subject = _subject(
          modeController: modeController,
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
          },
        );
        final rawTrack = localMediaSession.state.cameraTrack!.rawTrack;

        await subject.enableBackgroundBlur();
        await subject.disableProcessing();

        final slot = localMediaSession.state.cameraTrack!;
        expect(modeController.state.activeMode, VirtualBackgroundMode.none);
        expect(pipeline.activeMode, VirtualBackgroundMode.none);
        expect(slot.processedTrack, same(rawTrack));
        expect(publishSyncCalls, 2);
      },
    );

    test('rejects image replacement without a loadable asset URL', () async {
      final subject = _subject(
        modeController: modeController,
        syncPublishedMedia: () async {
          publishSyncCalls += 1;
        },
        defaultBackgroundImageAsset: const BackgroundImageAsset(
          id: 'broken',
          imageUrl: ' ',
        ),
      );

      expect(
        subject.enableBackgroundImageReplacement,
        throwsA(isA<ArgumentError>()),
      );
      expect(modeController.state.activeMode, VirtualBackgroundMode.none);
      expect(publishSyncCalls, 0);
    });
  });
}

const _defaultAsset = BackgroundImageAsset(
  id: 'aveli-default',
  imageUrl: '/backgrounds/aveli-live-classroom-default.jpg',
);

LiveClassroomVideoEffectsController<_FakeTrack, _FakeTrack> _subject({
  required VideoProcessingModeController<_FakeTrack, _FakeTrack> modeController,
  required Future<void> Function() syncPublishedMedia,
  BackgroundImageAsset defaultBackgroundImageAsset = _defaultAsset,
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  bool Function()? localBackgroundSelected,
  Future<void> Function()? pauseCamera,
}) {
  return LiveClassroomVideoEffectsController<_FakeTrack, _FakeTrack>(
    modeController: modeController,
    activeModeReader: () => modeController.state.activeMode,
    activeBackgroundImageAssetReader: () {
      return modeController.state.activeBackgroundImageAsset;
    },
    syncPublishedMedia: syncPublishedMedia,
    defaultBackgroundImageAsset: defaultBackgroundImageAsset,
    diagnosticsSink: diagnosticsSink,
    localBackgroundSelected: localBackgroundSelected,
    pauseCamera: pauseCamera,
  );
}

VideoProcessingCapability _capability() {
  return const VideoProcessingCapabilityDetector().detect(
    VideoProcessingRuntimeEnvironment(
      platform: VideoProcessingPlatform.flutterWeb,
      runtimeEffectsEnabled: true,
      verifiedSupportedModes: [
        VirtualBackgroundMode.none,
        VirtualBackgroundMode.blur,
        VirtualBackgroundMode.image,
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

class _V2RecoveryRepository extends LiveBackgroundTestRepository {
  @override
  bool get supportsDiagnosticsV2 => true;
  @override
  Future<void> sendDiagnosticV2(Map<String, Object?> event) async =>
      events.add(Map.of(event));
}
