import 'dart:async';
import 'dart:convert';

import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

const _asset = BackgroundImageAsset(id: 'studio', imageUrl: '/studio.png');

void main() {
  test('camera immediately after capture preserves the raw track', () async {
    final harness = _Harness();
    addTearDown(harness.dispose);
    await harness.session.start(cameraEnabled: true, microphoneEnabled: false);

    final camera = harness.session.state.cameraTrack!;
    await harness.controller.disableBackgroundBlur();
    expect(harness.session.state.cameraTrack, same(camera));
    expect(camera.processedTrack, same(camera.rawTrack));
    expect(harness.pipeline.currentResult!.preservesRawTrackIdentity, isTrue);
    expect(harness.controller.hasRestoredNone, isTrue);
    expect(harness.drivers, isEmpty);
  });

  for (final activateEffects in [false, true]) {
    test(
      activateEffects
          ? 'completed effects dispose outside their creation zone'
          : 'unused effects dispose outside their creation zone',
      () async {
        final fake = FakeAsync();
        late final _Harness harness;
        var activationCompleted = false;

        fake.run((clock) {
          harness = _Harness();
          if (activateEffects) {
            unawaited(() async {
              await harness.session.start(
                cameraEnabled: true,
                microphoneEnabled: false,
              );
              await harness.enable(VirtualBackgroundMode.blur);
              activationCompleted = true;
            }());
          }
          clock.flushMicrotasks();
        });

        var disposalCompleted = false;
        final disposal = harness.dispose().whenComplete(() {
          disposalCompleted = true;
        });

        try {
          expect(activationCompleted, activateEffects);
          await disposal.timeout(const Duration(seconds: 1));
          expect(harness.pipeline.isDisposed, isTrue);
          expect(
            harness.controller.state.phase,
            VideoProcessingModePhase.disposed,
          );
          if (activateEffects) {
            expect(harness.drivers.single.disposeCalls, 1);
            expect(harness.drivers.single.disposedBindings, 1);
          }
        } finally {
          for (var attempt = 0; !disposalCompleted && attempt < 8; attempt++) {
            fake.flushMicrotasks();
            await Future<void>.delayed(Duration.zero);
          }
          await disposal.timeout(const Duration(seconds: 1));
        }
      },
    );
  }

  for (final firstMode in [
    VirtualBackgroundMode.blur,
    VirtualBackgroundMode.image,
  ]) {
    test(
      'explicit camera after ${firstMode.name} restores raw track',
      () async {
        final harness = _Harness();
        addTearDown(harness.dispose);
        await harness.session.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );
        await harness.enable(firstMode);
        final effectSlot = harness.session.state.cameraTrack!;
        final effectTrack = effectSlot.processedTrack;

        if (firstMode == VirtualBackgroundMode.blur) {
          await harness.controller.disableBackgroundBlur();
        } else {
          await harness.controller.disableBackgroundImageReplacement();
        }

        final camera = harness.session.state.cameraTrack!;
        expect(camera.rawTrack, same(effectSlot.rawTrack));
        expect(camera.processedTrack, same(camera.rawTrack));
        expect(camera.processedTrack, isNot(same(effectTrack)));
        expect(
          harness.pipeline.currentResult!.preservesRawTrackIdentity,
          isTrue,
        );
        expect(harness.controller.hasRestoredNone, isTrue);
        expect(harness.drivers.single.disposedBindings, 1);
        expect(harness.drivers.single.disposeCalls, 1);
      },
    );

    test(
      'persistent effects retain the result and slot from ${firstMode.name}',
      () async {
        final harness = _Harness();
        addTearDown(harness.dispose);
        await harness.session.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );
        await harness.enable(firstMode);
        final slot = harness.session.state.cameraTrack!;
        final result = harness.pipeline.currentResult;
        final phases = <VideoProcessingModePhase>[];
        final removeListener = harness.controller.addListener(
          (state) => phases.add(state.phase),
          fireImmediately: false,
        );
        addTearDown(removeListener);

        await harness.enable(
          firstMode == VirtualBackgroundMode.blur
              ? VirtualBackgroundMode.image
              : VirtualBackgroundMode.blur,
        );
        await harness.enable(firstMode);

        expect(harness.pipeline.currentResult, same(result));
        expect(harness.session.state.cameraTrack!.id, slot.id);
        expect(
          harness.session.state.cameraTrack!.processedTrack,
          same(slot.processedTrack),
        );
        expect(harness.session.state.cameraTrack!.processingMode, firstMode);
        expect(harness.pipeline.activeMode, firstMode);
        expect(harness.drivers, hasLength(1));
        expect(harness.drivers.single.bindCalls, 1);
        expect(harness.drivers.single.switchCalls, 2);
        expect(harness.drivers.single.disposedBindings, 0);
        expect(harness.drivers.single.disposeCalls, 0);
        expect(
          phases,
          firstMode == VirtualBackgroundMode.blur
              ? [
                  VideoProcessingModePhase.enablingImageReplacement,
                  VideoProcessingModePhase.imageReplacementEnabled,
                  VideoProcessingModePhase.enablingBlur,
                  VideoProcessingModePhase.blurEnabled,
                ]
              : [
                  VideoProcessingModePhase.enablingBlur,
                  VideoProcessingModePhase.blurEnabled,
                  VideoProcessingModePhase.enablingImageReplacement,
                  VideoProcessingModePhase.imageReplacementEnabled,
                ],
        );
      },
    );
  }

  test(
    'camera choice releases the effect and a new camera stays raw',
    () async {
      final harness = _Harness();
      addTearDown(harness.dispose);
      await harness.session.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      await harness.enable(VirtualBackgroundMode.blur);
      final slot = harness.session.state.cameraTrack!;
      await harness.controller.disableBackgroundBlur();
      final camera = harness.session.state.cameraTrack!;
      expect(harness.pipeline.activeMode, VirtualBackgroundMode.none);
      expect(camera.id, isNot(slot.id));
      expect(camera.rawTrack, same(slot.rawTrack));
      expect(camera.processedTrack, same(camera.rawTrack));
      expect(harness.drivers.single.disposedBindings, 1);
      expect(harness.drivers.single.disposeCalls, 1);

      await harness.session.selectCamera('camera-2');
      final replacement = harness.session.state.cameraTrack!;
      expect(replacement.rawTrack, isNot(same(slot.rawTrack)));
      expect(replacement.processedTrack, same(replacement.rawTrack));
      expect(harness.drivers, hasLength(1));
      expect(harness.drivers.single.boundModes, [VirtualBackgroundMode.blur]);
      expect(harness.drivers.single.disposedBindings, 1);
      await harness.enable(VirtualBackgroundMode.image);
      expect(
        harness.session.state.cameraTrack!.processedTrack,
        isNot(same(replacement.processedTrack)),
      );
      expect(harness.drivers, hasLength(2));
      expect(harness.drivers.last.boundModes, [VirtualBackgroundMode.image]);
      expect(harness.drivers.last.bindCalls, 1);
      await harness.dispose();
      expect(harness.drivers.first.disposeCalls, 1);
      expect(harness.drivers.last.disposeCalls, 1);
      expect(harness.drivers.last.disposedBindings, 1);
    },
  );

  test('camera choice before capture releases the prepared effect', () async {
    final harness = _Harness();
    addTearDown(harness.dispose);
    await harness.enable(VirtualBackgroundMode.image);
    await harness.enable(VirtualBackgroundMode.blur);
    await harness.controller.disableBackgroundBlur();
    expect(harness.drivers, hasLength(1));
    expect(harness.drivers.single.bindCalls, 0);
    expect(harness.drivers.single.disposeCalls, 1);
    await harness.session.start(cameraEnabled: true, microphoneEnabled: false);
    expect(
      harness.session.state.cameraTrack!.processedTrack,
      same(harness.session.state.cameraTrack!.rawTrack),
    );
    expect(harness.drivers.single.boundModes, isEmpty);
    await harness.enable(VirtualBackgroundMode.image);
    expect(harness.drivers, hasLength(2));
    expect(harness.drivers.last.bindCalls, 1);
  });

  test(
    'failed image switch disposes through the pipeline and restores none',
    () async {
      final harness = _Harness();
      addTearDown(harness.dispose);
      await harness.session.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      await harness.enable(VirtualBackgroundMode.blur);
      harness.drivers.single.failNextSwitch = true;
      await harness.enable(VirtualBackgroundMode.image);
      expect(harness.controller.state.phase, VideoProcessingModePhase.failed);
      expect(harness.pipeline.activeMode, VirtualBackgroundMode.none);
      expect(
        harness.session.state.cameraTrack!.processedTrack,
        same(harness.session.state.cameraTrack!.rawTrack),
      );
      expect(harness.drivers.single.disposedBindings, 1);
      expect(harness.drivers.single.disposeCalls, 1);
    },
  );

  test(
    'rapid effect choices wait for the preceding transformer update',
    () async {
      final harness = _Harness();
      addTearDown(harness.dispose);
      await harness.session.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      await harness.enable(VirtualBackgroundMode.blur);
      final driver = harness.drivers.single;
      driver.blockNextSwitch = Completer<void>();
      final image = harness.enable(VirtualBackgroundMode.image);
      await driver.switchEntered.future;
      final blur = harness.enable(VirtualBackgroundMode.blur);
      expect(driver.switchCalls, 1);
      driver.blockNextSwitch!.complete();
      await Future.wait([image, blur]);
      expect(driver.maxConcurrentSwitches, 1);
      expect(harness.controller.state.activeMode, VirtualBackgroundMode.blur);
      expect(driver.bindCalls, 1);
    },
  );

  test(
    'controller disposal waits for the live switch and releases it once',
    () async {
      final harness = _Harness();
      addTearDown(harness.dispose);
      await harness.session.start(
        cameraEnabled: true,
        microphoneEnabled: false,
      );
      await harness.enable(VirtualBackgroundMode.blur);
      final driver = harness.drivers.single;
      driver.blockNextSwitch = Completer<void>();
      final image = harness.enable(VirtualBackgroundMode.image);
      await driver.switchEntered.future;
      final disposal = harness.controller.disposeController();
      expect(driver.disposeCalls, 0);
      driver.blockNextSwitch!.complete();
      await Future.wait([image, disposal]);
      expect(harness.controller.state.phase, VideoProcessingModePhase.disposed);
      expect(driver.disposedBindings, 1);
      expect(driver.disposeCalls, 1);
    },
  );

  test(
    'records both switch directions with replacement and persistent ownership',
    () async {
      final samples = <String, Object?>{};
      for (final persistent in [false, true]) {
        final harness = _Harness(persistent: persistent);
        addTearDown(harness.dispose);
        await harness.session.start(
          cameraEnabled: true,
          microphoneEnabled: false,
        );
        await harness.enable(VirtualBackgroundMode.blur);
        harness.diagnostics.clear();
        await harness.enable(VirtualBackgroundMode.image);
        await harness.enable(VirtualBackgroundMode.blur);
        final switches = harness.diagnostics
            .where(
              (event) =>
                  event.eventName == 'teacher_presence_mode_switch_completed',
            )
            .toList();
        expect(switches, hasLength(2));
        final bindings = harness.drivers.fold<int>(
          0,
          (sum, driver) => sum + driver.bindCalls,
        );
        final disposedBindings = harness.drivers.fold<int>(
          0,
          (sum, driver) => sum + driver.disposedBindings,
        );
        expect(bindings, persistent ? 1 : 3);
        expect(disposedBindings, persistent ? 0 : 2);
        samples[persistent ? 'persistent' : 'replacement'] = {
          'blur_to_image_ms': switches[0].durationMs,
          'image_to_blur_ms': switches[1].durationMs,
          'bindings_including_first': bindings,
          'disposed_bindings_on_switches': disposedBindings,
        };
      }
      // ignore: avoid_print
      print('VE2A_CONTROLLER_HARNESS ${jsonEncode(samples)}');
    },
  );
}

class _Track {}

class _PermissionGate implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async => const LocalMediaPermissionDecision.granted();
}

class _CaptureDriver implements LocalMediaCaptureDriver<_Track, _Track> {
  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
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
  ];
  @override
  Future<_Track> createCameraTrack({required String deviceId}) async =>
      _Track();
  @override
  Future<_Track> createMicrophoneTrack({required String deviceId}) async =>
      _Track();
  @override
  Future<void> disposeCameraTrack(_Track track) async {}
  @override
  Future<void> disposeMicrophoneTrack(_Track track) async {}
  @override
  Future<void> muteMicrophoneTrack(_Track track) async {}
  @override
  Future<void> unmuteMicrophoneTrack(_Track track) async {}
}

class _EffectsDriver implements VideoEffectsTrackDriver<_Track> {
  late VideoEffectsConfiguration configuration;
  int bindCalls = 0;
  int switchCalls = 0;
  int disposedBindings = 0;
  int disposeCalls = 0;
  int concurrentSwitches = 0;
  int maxConcurrentSwitches = 0;
  bool failNextSwitch = false;
  _Track? bound;
  Completer<void>? blockNextSwitch;
  final switchEntered = Completer<void>();
  final boundModes = <VirtualBackgroundMode>[];

  @override
  bool get isSupported => true;
  @override
  Future<void> initialize(VideoEffectsConfiguration configuration) async {
    this.configuration = configuration;
  }

  @override
  Future<_Track> processTrack(_Track rawTrack) async {
    bindCalls++;
    boundModes.add(configuration.mode);
    return bound = _Track();
  }

  @override
  Future<void> switchTo(VideoEffectsConfiguration configuration) async {
    switchCalls++;
    concurrentSwitches++;
    if (concurrentSwitches > maxConcurrentSwitches) {
      maxConcurrentSwitches = concurrentSwitches;
    }
    if (!switchEntered.isCompleted) switchEntered.complete();
    try {
      final block = blockNextSwitch;
      if (block != null) {
        await block.future;
        blockNextSwitch = null;
      }
      if (failNextSwitch) {
        failNextSwitch = false;
        throw StateError('background image load failed');
      }
      this.configuration = configuration;
    } finally {
      concurrentSwitches--;
    }
  }

  @override
  Future<void> disposeProcessedTrack(_Track track) async {
    if (bound == null) return;
    disposedBindings++;
    bound = null;
  }

  @override
  Future<void> dispose() async {
    disposeCalls++;
    if (bound != null) await disposeProcessedTrack(bound!);
  }
}

class _ReplacementProcessor implements VideoProcessor<_Track, _Track> {
  _ReplacementProcessor(this.inner);
  final VideoEffectsProcessor<_Track> inner;
  @override
  VirtualBackgroundMode get mode => inner.mode;
  @override
  Future<void> initialize() => inner.initialize();
  @override
  Future<VideoProcessorResult<_Track, _Track>> process(
    VideoProcessingContext<_Track> context,
  ) => inner.process(context);
  @override
  Future<void> dispose() => inner.dispose();
}

class _Harness {
  _Harness({this.persistent = true}) {
    pipeline = VideoProcessingPipeline.none<_Track>(
      diagnosticsSink: diagnostics.add,
    );
    session = LocalMediaSession<_Track, _Track>(
      permissionGate: _PermissionGate(),
      driver: _CaptureDriver(),
      videoProcessingPipeline: pipeline,
    );
    controller = VideoProcessingModeController<_Track, _Track>(
      localMediaSession: session,
      videoProcessingPipeline: pipeline,
      capability: const VideoProcessingCapabilityDetector().detect(
        VideoProcessingRuntimeEnvironment(
          platform: VideoProcessingPlatform.flutterWeb,
          runtimeEffectsEnabled: true,
          verifiedSupportedModes: [
            VirtualBackgroundMode.none,
            VirtualBackgroundMode.blur,
            VirtualBackgroundMode.image,
          ],
        ),
      ),
      backgroundBlurProcessorFactory: () => create(VirtualBackgroundMode.blur),
      backgroundImageReplacementProcessorFactory: (asset) =>
          create(VirtualBackgroundMode.image, asset: asset),
      diagnosticsSink: diagnostics.add,
    );
  }
  final bool persistent;
  final drivers = <_EffectsDriver>[];
  final diagnostics = <TeacherPresenceQualityDiagnostic>[];
  late final VideoProcessingPipeline<_Track, _Track> pipeline;
  late final LocalMediaSession<_Track, _Track> session;
  late final VideoProcessingModeController<_Track, _Track> controller;

  VideoProcessor<_Track, _Track> create(
    VirtualBackgroundMode mode, {
    BackgroundImageAsset? asset,
  }) {
    final driver = _EffectsDriver();
    drivers.add(driver);
    final processor = VideoEffectsProcessor<_Track>(
      driver: driver,
      configuration: VideoEffectsConfiguration(
        mode: mode,
        blurRadius: teacherPresenceBlurRadius,
        maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
        imageUrl: asset?.imageUrl,
        backgroundAssetId: asset?.id,
      ),
    );
    return persistent ? processor : _ReplacementProcessor(processor);
  }

  Future<void> enable(VirtualBackgroundMode mode) =>
      mode == VirtualBackgroundMode.blur
      ? controller.enableBackgroundBlur()
      : controller.enableBackgroundImageReplacement(_asset);
  Future<void> dispose() async {
    await controller.disposeController();
    await session.disposeSession();
    await pipeline.dispose();
  }
}
