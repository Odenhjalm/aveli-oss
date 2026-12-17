@TestOn('browser')
library;

import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:dart_webrtc/dart_webrtc.dart' as dart_rtc;
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:livekit_client/livekit_client.dart' as livekit;
import 'package:web/web.dart' as web;
import 'package:aveli/shared/media/processing/livekit_video_effects_driver_web.dart';
import 'package:aveli/shared/media/processing/livekit_video_sender_platform.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';

@JS('eval')
external JSAny? _eval(JSString code);

const _configuration = VideoEffectsConfiguration(
  mode: VirtualBackgroundMode.image,
  blurRadius: 10,
  maxFramesPerSecond: 24,
  imageUrl: '/controlled-image',
);

JSObject get _fixture =>
    globalContext.getProperty<JSObject>('ownedFixture'.toJS);
int _count(String key) => _fixture.getProperty<JSNumber>(key.toJS).toDartInt;
void _script(String code) => _eval(code.toJS);

final class _Harness {
  _Harness({VideoEffectsObservationSink? observationSink})
    : driver = LiveKitWebVideoEffectsTrackDriver(
        observationSink: observationSink,
      );
  final LiveKitWebVideoEffectsTrackDriver driver;
  late livekit.LocalVideoTrack track;
  late rtc.MediaStreamTrack raw;
  late rtc.RTCPeerConnection peer;
  Future<void> start() async {
    track = await livekit.LocalVideoTrack.createCameraTrack();
    raw = track.mediaStreamTrack;
    peer = await rtc.createPeerConnection({'iceServers': <Object>[]});
    track.transceiver = await peer.addTransceiver(track: raw);
    _fixture.setProperty(
      'sender'.toJS,
      (track.sender as dynamic).jsRtpSender as web.RTCRtpSender,
    );
    await driver.initialize(_configuration);
  }

  Future<void> close() async {
    await driver.dispose();
    await peer.close();
    await track.dispose();
    _script('ownedFixture.cleanup()');
  }
}

final class _Permission implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async => const LocalMediaPermissionDecision.granted();
}

final class _Capture extends Fake
    implements
        LocalMediaCaptureDriver<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        >,
        LocalCameraBlackout<livekit.LocalVideoTrack> {
  _Capture(this.track);
  final livekit.LocalVideoTrack track;
  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
    LocalMediaDevice(
      id: 'synthetic',
      label: 'synthetic',
      kind: LocalMediaDeviceKind.camera,
    ),
  ];
  @override
  Future<livekit.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) async => track;
  @override
  void blackOutCamera(livekit.LocalVideoTrack track) =>
      const LiveKitLocalMediaCaptureDriver().blackOutCamera(track);
  @override
  Future<void> disposeCameraTrack(livekit.LocalVideoTrack track) =>
      const LiveKitLocalMediaCaptureDriver().disposeCameraTrack(track);
}

Future<
  ({
    VideoProcessingPipeline<livekit.LocalVideoTrack, livekit.LocalVideoTrack>
    pipeline,
    LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack> session,
    VideoProcessingModeController<
      livekit.LocalVideoTrack,
      livekit.LocalAudioTrack
    >
    mode,
    LiveClassroomVideoEffectsController<
      livekit.LocalVideoTrack,
      livekit.LocalAudioTrack
    >
    effects,
    List<String> syncs,
  })
>
_modeHarness(_Harness h) async {
  final pipeline = VideoProcessingPipeline.none<livekit.LocalVideoTrack>();
  final session =
      LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack>(
        permissionGate: _Permission(),
        driver: _Capture(h.track),
        videoProcessingPipeline: pipeline,
      );
  await session.start(cameraEnabled: true, microphoneEnabled: false);
  final capability = const VideoProcessingCapabilityDetector().detect(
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
  var first = true;
  VideoEffectsProcessor<livekit.LocalVideoTrack> processor() {
    final driver = first ? h.driver : LiveKitWebVideoEffectsTrackDriver();
    first = false;
    return VideoEffectsProcessor(driver: driver, configuration: _configuration);
  }

  final mode =
      VideoProcessingModeController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        localMediaSession: session,
        videoProcessingPipeline: pipeline,
        capability: capability,
        backgroundBlurProcessorFactory: processor,
        backgroundImageReplacementProcessorFactory: (_) => processor(),
      );
  final syncs = <String>[];
  final effects =
      LiveClassroomVideoEffectsController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        modeController: mode,
        activeModeReader: () => mode.currentState.activeMode,
        activeBackgroundImageAssetReader: () =>
            mode.currentState.activeBackgroundImageAsset,
        syncPublishedMedia: () async {
          syncs.add('sync');
        },
        defaultBackgroundImageAsset: const BackgroundImageAsset(
          id: 'controlled',
          imageUrl: '/controlled-image',
        ),
      );
  return (
    pipeline: pipeline,
    session: session,
    mode: mode,
    effects: effects,
    syncs: syncs,
  );
}

void main() {
  setUp(() {
    _script(r'''
      globalThis.ownedFixture = {
        outputs: [], destroyCalls: 0, creates: 0, destroyFailures: 0,
        createStream() {
          const canvas=document.createElement('canvas');canvas.width=64;canvas.height=64;
          const ctx=canvas.getContext('2d');ctx.fillStyle='green';ctx.fillRect(0,0,64,64);
          return canvas.captureStream(5);
        },
        cleanup() {for(const s of [this.rawStream,...this.outputs])for(const t of s.getTracks())t.stop();}
      };
      const f=ownedFixture;f.rawStream=f.createStream();
      f.savedGetUserMedia=navigator.mediaDevices.getUserMedia;
      navigator.mediaDevices.getUserMedia=async()=>f.rawStream;
      f.create=async(raw,options)=>{
        f.lastOptions=options;
        f.creates++;const stream=f.createStream();f.outputs.push(stream);
        const output=stream.getVideoTracks()[0];
        return {processedTrack:output,switchTo:async(options)=>{f.lastOptions=options;if(f.failSwitch)throw Error('controlled_switch_failure');},destroy:async()=>{
          f.destroyCalls++;if(f.onDestroy)f.onDestroy();
          if(f.sender.track!==f.rawStream.getVideoTracks()[0])throw Error('released_before_raw_ack');
          if(f.destroyFailures>0){f.destroyFailures--;throw Error('controlled_destroy_failure');}
          output.stop();
        }};
      };
      globalThis.AveliLiveKitBackgroundBlur={isSupported:()=>true,diagnosticsJson:()=> '{}',create:f.create,createImageReplacement:f.create};
      f.hold=()=>{const original=f.sender.replaceTrack.bind(f.sender);f.originalReplace=original;
        f.sender.replaceTrack=track=>new Promise((resolve,reject)=>{
          f.release=async()=>{f.sender.replaceTrack=original;try{await original(track);resolve();}catch(e){reject(e);}};
        });
      };
    ''');
  });
  tearDown(() {
    _script(
      'navigator.mediaDevices.getUserMedia=ownedFixture.savedGetUserMedia;ownedFixture.cleanup();delete globalThis.AveliLiveKitBackgroundBlur;',
    );
  });
  test(
    'owner candidate preparation and options retain the bounded backend choice',
    () async {
      _script('''
      AveliLiveKitBackgroundBlur.prepareAutomaticMaskTrial=async grant=>{ownedFixture.prepared=grant;};
      AveliLiveKitBackgroundBlur.cancelAutomaticMaskPreparation=()=>{ownedFixture.cancelled=true;};
      AveliLiveKitBackgroundBlur.revokeAutomaticMaskTrial=()=>{ownedFixture.revoked=true;};
    ''');
      final selection = AutomaticMaskTrialSelection(
        candidateVersion: 'rf-memory-web-v1',
        classroomId: '20000000-0000-4000-8000-000000000001',
        expiresAtMs: DateTime.now().millisecondsSinceEpoch + 60000,
      );
      await prepareAutomaticMaskTrial(selection);
      final prepared = _fixture.getProperty<JSObject>('prepared'.toJS);
      expect(
        prepared.getProperty<JSString>('candidateVersion'.toJS).toDart,
        'rf-memory-web-v1',
      );
      expect(
        prepared.getProperty<JSNumber>('expiresAtMs'.toJS).toDartInt,
        selection.expiresAtMs,
      );
      final h = _Harness();
      await h.start();
      await h.driver.initialize(
        VideoEffectsConfiguration(
          mode: VirtualBackgroundMode.blur,
          blurRadius: 10,
          maxFramesPerSecond: 24,
          automaticMaskTrial: selection,
        ),
      );
      await h.driver.processTrack(h.track);
      final options = _fixture
          .getProperty<JSObject>('lastOptions'.toJS)
          .getProperty<JSObject>('automaticMaskTrial'.toJS);
      expect(
        options.getProperty<JSString>('classroomId'.toJS).toDart,
        selection.classroomId,
      );
      expect(
        options.getProperty<JSNumber>('expiresAtMs'.toJS).toDartInt,
        selection.expiresAtMs,
      );
      cancelAutomaticMaskPreparation();
      revokeAutomaticMaskTrial();
      expect(_fixture.getProperty<JSBoolean>('cancelled'.toJS).toDart, isTrue);
      expect(_fixture.getProperty<JSBoolean>('revoked'.toJS).toDart, isTrue);
      await h.close();
    },
  );
  test(
    'actual Dart bridge observations retain wrapper identity and frozen frame age',
    () async {
      final events = <VideoEffectsObservation>[];
      final h = _Harness(observationSink: events.add);
      await h.start();
      await h.driver.processTrack(h.track);
      _script("""
      ownedFixture.emit=extra=>{const o=ownedFixture.lastOptions;o.onObservation({kind:'frame',stage:'output',reasonCode:null,configurationGeneration:o.observationGeneration,mode:o.mode,ageMs:3200,frameSequence:2,maskSequence:1,...extra});};
      ownedFixture.emit({});
    """);
      expect(events, hasLength(1));
      final first = events.single;
      expect(
        first.identity.inputGeneration,
        videoEffectsObservationInputGeneration(h.track),
      );
      expect(
        videoEffectsObservationNow() - first.occurredAt,
        greaterThanOrEqualTo(const Duration(milliseconds: 3200)),
      );
      await h.driver.switchTo(
        const VideoEffectsConfiguration(
          mode: VirtualBackgroundMode.blur,
          blurRadius: 10,
          maxFramesPerSecond: 24,
        ),
      );
      _script(
        'ownedFixture.emit({configurationGeneration:${first.identity.configurationGeneration}})',
      );
      expect(events, hasLength(1));
      _script(
        "ownedFixture.emit({reasonCode:'arbitrary_message'});ownedFixture.emit({ageMs:-1});ownedFixture.emit({maskSequence:0});",
      );
      expect(events, hasLength(1));
      _script('ownedFixture.emit({})');
      expect(events, hasLength(2));
      expect(
        events.last.identity.processorGeneration,
        first.identity.processorGeneration,
      );
      expect(
        events.last.identity.configurationGeneration,
        greaterThan(first.identity.configurationGeneration),
      );
      expect(events.last.identity.mode, VirtualBackgroundMode.blur);
      await h.close();
      _script('ownedFixture.emit({})');
      expect(events, hasLength(2));
    },
  );

  test(
    'a failed create retains late native cleanup ownership until explicit disposal settles',
    () async {
      final h = _Harness();
      await h.start();
      _script("""
      AveliLiveKitBackgroundBlur.createImageReplacement=()=>{
        ownedFixture.creates++;
        const p=Promise.reject(Error('effect_start_timeout'));
        p.cleanup=new Promise(resolve=>ownedFixture.releaseCleanup=resolve);
        p.cancel=()=>{};p.retryCleanup=()=>p.cleanup;return p;
      };
    """);
      await expectLater(h.driver.processTrack(h.track), throwsA(anything));
      expect(h.driver.hasPendingCleanup, isTrue);
      var done = false;
      final disposal = h.driver
          .disposeProcessedTrack(h.track)
          .then((_) => done = true);
      await Future<void>.delayed(const Duration(milliseconds: 5));
      expect(done, isFalse);
      expect(_count('creates'), 1);
      _script('ownedFixture.releaseCleanup()');
      await disposal;
      expect(h.driver.hasPendingCleanup, isFalse);
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'live',
      );
      await h.close();
    },
  );

  test(
    'rejected native cleanup keeps the create owner reachable for retry',
    () async {
      final h = _Harness();
      await h.start();
      _script("""
      AveliLiveKitBackgroundBlur.createImageReplacement=()=>{
        ownedFixture.creates++;
        const p=Promise.reject(Error('init_failed'));
        p.cleanup=Promise.reject(Error('cleanup_failed'));p.cancel=()=>{};
        p.retryCleanup=async()=>{ownedFixture.destroyCalls++;};return p;
      };
    """);
      await expectLater(h.driver.processTrack(h.track), throwsA(anything));
      expect(h.driver.hasPendingCleanup, isTrue);
      await h.driver.disposeProcessedTrack(h.track);
      expect(h.driver.hasPendingCleanup, isFalse);
      expect(_count('destroyCalls'), 1);
      expect(_count('creates'), 1);
      await h.close();
    },
  );

  test(
    'dispose after retired binding acknowledgement cannot allocate another processor',
    () async {
      final h = _Harness();
      await h.start();
      await h.driver.processTrack(h.track);
      final replacement = await livekit.LocalVideoTrack.createCameraTrack();
      Future<void>? disposal;
      _fixture.setProperty(
        'onDestroy'.toJS,
        (() {
          disposal ??= h.driver.dispose();
        }).toJS,
      );
      await expectLater(h.driver.processTrack(replacement), throwsA(anything));
      await disposal;
      expect(_count('creates'), 1);
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'live',
      );
      await h.close();
      await replacement.dispose();
    },
  );

  test(
    'actual web driver binds native sender before active and raw before output destroy',
    () async {
      final h = _Harness();
      await h.start();
      await h.driver.processTrack(h.track);
      final output = h.track.mediaStreamTrack;
      expect(sameLiveKitMediaTrack(output, h.raw), isFalse);
      expect(liveKitVideoSenderHasTrack(h.track.sender!, output), isTrue);
      await h.driver.disposeProcessedTrack(h.track);
      expect(liveKitVideoSenderHasTrack(h.track.sender!, h.raw), isTrue);
      expect(sameLiveKitMediaTrack(h.track.mediaStreamTrack, h.raw), isTrue);
      expect(
        (output as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'ended',
      );
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'live',
      );
      expect(h.track.isDisposed, isFalse);
      expect(_count('destroyCalls'), 1);
      await h.close();
    },
  );
  test(
    'actual bridge destroy rejection retains handle for explicit cleanup retry',
    () async {
      final h = _Harness();
      await h.start();
      await h.driver.processTrack(h.track);
      final output = h.track.mediaStreamTrack as dart_rtc.MediaStreamTrackWeb;
      _script('ownedFixture.destroyFailures=1');
      await expectLater(
        h.driver.disposeProcessedTrack(h.track),
        throwsA(anything),
      );
      expect(output.jsTrack.readyState, 'live');
      expect(_count('destroyCalls'), 1);
      expect(_count('creates'), 1);
      await h.driver.disposeProcessedTrack(h.track);
      expect(output.jsTrack.readyState, 'ended');
      expect(_count('destroyCalls'), 2);
      expect(_count('creates'), 1);
      await h.close();
    },
  );
  test(
    'reused wrapper and effect switch re-acknowledge actual native sender',
    () async {
      final h = _Harness();
      await h.start();
      await h.driver.processTrack(h.track);
      final output = h.track.mediaStreamTrack;
      await replaceLiveKitVideoSenderTrack(h.track.sender!, h.raw);
      await h.driver.processTrack(h.track);
      expect(liveKitVideoSenderHasTrack(h.track.sender!, output), isTrue);
      await replaceLiveKitVideoSenderTrack(h.track.sender!, h.raw);
      await h.driver.switchTo(
        const VideoEffectsConfiguration(
          mode: VirtualBackgroundMode.blur,
          blurRadius: 10,
          maxFramesPerSecond: 24,
        ),
      );
      expect(liveKitVideoSenderHasTrack(h.track.sender!, output), isTrue);
      expect(_count('creates'), 1);
      await h.close();
    },
  );
  test(
    'dispose during actual native replacement waits rollback before output release',
    () async {
      final h = _Harness();
      await h.start();
      _script('ownedFixture.hold()');
      final processing = expectLater(
        h.driver.processTrack(h.track),
        throwsA(anything),
      );
      for (
        var i = 0;
        i < 30 && !_fixture.hasProperty('release'.toJS).toDart;
        i++
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 1));
      }
      expect(_fixture.hasProperty('release'.toJS).toDart, isTrue);
      var disposed = false;
      final disposal = h.driver.dispose().then((_) => disposed = true);
      await Future<void>.delayed(const Duration(milliseconds: 10));
      expect(disposed, isFalse);
      expect(_count('destroyCalls'), 0);
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await processing;
      await disposal;
      expect(_count('destroyCalls'), 1);
      expect(liveKitVideoSenderHasTrack(h.track.sender!, h.raw), isTrue);
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'live',
      );
      await h.close();
    },
  );
  test(
    'native deadline retains output and final disposal resumes after late rollback',
    () async {
      final h = _Harness();
      await h.start();
      _script('ownedFixture.hold()');
      await expectLater(
        h.driver.processTrack(h.track),
        throwsA(isA<LiveKitVideoTrackBindingFailure>()),
      );
      final output = h.track.mediaStreamTrack as dart_rtc.MediaStreamTrackWeb;
      final owner = LiveKitVideoTrackBinding.forTrack(h.track);
      expect(owner.hasPendingOperation, isTrue);
      expect(_count('destroyCalls'), 0);
      expect(output.jsTrack.readyState, 'live');
      var disposed = false;
      final disposal = h.driver.dispose().then((_) => disposed = true);
      await Future<void>.delayed(const Duration(milliseconds: 10));
      expect(disposed, isFalse);
      expect(_count('destroyCalls'), 0);
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await owner.settled;
      await disposal;
      expect(_count('destroyCalls'), 1);
      expect(output.jsTrack.readyState, 'ended');
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'live',
      );
      await h.close();
    },
  );
  test(
    'malformed bridge output with failed destroy retains the handle for retry',
    () async {
      final h = _Harness();
      await h.start();
      _script(r'''
      ownedFixture.destroyFailures=2;
      AveliLiveKitBackgroundBlur.createImageReplacement=async()=>({processedTrack:null,destroy:async()=>{
        ownedFixture.destroyCalls++;
        if(ownedFixture.destroyFailures-->0)throw Error('controlled_destroy_failure');
      }});
    ''');
      await expectLater(h.driver.processTrack(h.track), throwsA(anything));
      expect(_count('destroyCalls'), 2);
      await h.driver.dispose();
      expect(_count('destroyCalls'), 3);
      await h.close();
    },
  );
  test(
    'mode deadline is visible while autoDispose finishes after late native settlement',
    () async {
      final h = _Harness();
      await h.start();
      final pipeline = VideoProcessingPipeline.none<livekit.LocalVideoTrack>();
      final session =
          LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack>(
            permissionGate: _Permission(),
            driver: _Capture(h.track),
            videoProcessingPipeline: pipeline,
          );
      await session.start(cameraEnabled: true, microphoneEnabled: false);
      final capability = const VideoProcessingCapabilityDetector().detect(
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
      final mode =
          VideoProcessingModeController<
            livekit.LocalVideoTrack,
            livekit.LocalAudioTrack
          >(
            localMediaSession: session,
            videoProcessingPipeline: pipeline,
            capability: capability,
            backgroundBlurProcessorFactory: () => VideoEffectsProcessor(
              driver: h.driver,
              configuration: _configuration,
            ),
            backgroundImageReplacementProcessorFactory: (_) =>
                VideoEffectsProcessor(
                  driver: h.driver,
                  configuration: _configuration,
                ),
          );
      _script('ownedFixture.hold()');
      final elapsed = Stopwatch()..start();
      await mode.enableBackgroundImageReplacement(
        const BackgroundImageAsset(
          id: 'controlled',
          imageUrl: '/controlled-image',
        ),
      );
      expect(mode.currentState.phase, VideoProcessingModePhase.failed);
      expect(
        elapsed.elapsedMilliseconds,
        lessThan(6000),
      ); // 5 s logical deadline, scheduler allowance.
      expect(pipeline.hasPendingCleanup, isTrue);
      expect(h.track.isDisposed, isFalse);
      expect(_count('destroyCalls'), 0);
      mode.dispose();
      session.dispose();
      Object? pipelineError;
      final finalCleanup = pipeline.dispose().catchError((Object error) {
        pipelineError = error;
      });
      await Future<void>.delayed(const Duration(milliseconds: 10));
      expect(h.track.isDisposed, isFalse);
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await finalCleanup;
      for (var i = 0; i < 100 && !h.track.isDisposed; i++) {
        await Future<void>.delayed(const Duration(milliseconds: 1));
      }
      expect(pipelineError, isNull);
      expect(pipeline.isDisposed, isTrue);
      expect(h.track.isDisposed, isTrue);
      expect(_count('destroyCalls'), 1);
      expect(
        (h.raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
        'ended',
      );
      await h.close();
    },
  );
  test(
    'retry, another image, blur and None fail fast while native cleanup is pending, then retry works',
    () async {
      final h = _Harness();
      await h.start();
      final m = await _modeHarness(h);
      _script('ownedFixture.hold()');
      await expectLater(
        m.effects.enableBackgroundImageReplacement(),
        throwsA(anything),
      );
      expect(m.mode.currentState.phase, VideoProcessingModePhase.failed);
      final owner = LiveKitVideoTrackBinding.forTrack(h.track);
      expect(owner.hasPendingOperation, isTrue);
      for (final attempt in <Future<void> Function()>[
        () => m.effects.retryBackgroundImageReplacement(),
        () => m.effects.enableBackgroundImageReplacement(),
        () => m.effects.enableBackgroundImageReplacement(
          const BackgroundImageAsset(id: 'other', imageUrl: '/other'),
        ),
        m.effects.enableBackgroundBlur,
        m.effects.disableProcessing,
      ]) {
        final timer = Stopwatch()..start();
        await expectLater(attempt(), throwsA(anything));
        expect(timer.elapsedMilliseconds, lessThan(250));
        expect(m.mode.currentState.phase, VideoProcessingModePhase.failed);
      }
      expect(_count('creates'), 1);
      expect(_count('destroyCalls'), 0);
      expect(m.syncs, isEmpty);
      expect(h.track.isDisposed, isFalse);
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await owner.settled;
      for (
        var i = 0;
        i < 100 && m.pipeline.activeMode != VirtualBackgroundMode.none;
        i++
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 1));
      }
      await Future<void>.delayed(const Duration(milliseconds: 10));
      await m.effects.enableBackgroundImageReplacement();
      expect(
        m.mode.currentState.phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      expect(_count('creates'), 2);
      expect(m.syncs, hasLength(1));
      m.effects.dispose();
      await m.mode.disposeController();
      await m.session.disposeSession();
      await h.close();
    },
  );
  test(
    'fast switch failure followed by a newly pending raw fallback is logically bounded',
    () async {
      final h = _Harness();
      await h.start();
      final m = await _modeHarness(h);
      await m.effects.enableBackgroundImageReplacement();
      _script(r'''
      ownedFixture.failSwitch=true;ownedFixture.hold();
    ''');
      final timer = Stopwatch()..start();
      await expectLater(m.effects.enableBackgroundBlur(), throwsA(anything));
      expect(timer.elapsedMilliseconds, lessThan(6000));
      expect(m.mode.currentState.phase, VideoProcessingModePhase.failed);
      expect(_count('destroyCalls'), 0);
      expect(h.track.isDisposed, isFalse);
      final quick = Stopwatch()..start();
      await expectLater(m.effects.disableProcessing(), throwsA(anything));
      expect(quick.elapsedMilliseconds, lessThan(250));
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      _script('ownedFixture.failSwitch=false');
      await Future<void>.delayed(const Duration(milliseconds: 20));
      await m.effects.enableBackgroundImageReplacement();
      expect(
        m.mode.currentState.phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      m.effects.dispose();
      await m.mode.disposeController();
      await m.session.disposeSession();
      await h.close();
    },
  );
  test(
    'a normal second mode choice queues during first native bind and is retained',
    () async {
      final h = _Harness();
      await h.start();
      final m = await _modeHarness(h);
      _script('ownedFixture.hold()');
      final image = m.mode.enableBackgroundImageReplacement(
        const BackgroundImageAsset(
          id: 'controlled',
          imageUrl: '/controlled-image',
        ),
      );
      for (
        var i = 0;
        i < 100 && !_fixture.hasProperty('release'.toJS).toDart;
        i++
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 1));
      }
      expect(_fixture.hasProperty('release'.toJS).toDart, isTrue);
      final blur = m.mode.enableBackgroundBlur();
      expect(
        m.mode.currentState.phase,
        VideoProcessingModePhase.enablingImageReplacement,
      );
      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await image;
      await blur;
      expect(m.mode.currentState.phase, VideoProcessingModePhase.blurEnabled);
      expect(_count('creates'), 1);
      m.effects.dispose();
      await m.mode.disposeController();
      await m.session.disposeSession();
      await h.close();
    },
  );
  group('what the sender is given', () {
    void listenToSender() => _script(r'''
      (() => {
        const f = ownedFixture, replace = f.sender.replaceTrack.bind(f.sender);
        f.given = []; f.tracks = [];
        f.sender.replaceTrack = track => {
          const camera = track === f.rawStream.getVideoTracks()[0];
          f.given.push(!track ? 'nothing' : !track.enabled ? 'black'
              : camera ? 'camera' : 'effect');
          f.tracks.push(track);
          return replace(track);
        };
        f.running = () => f.tracks.filter(t => t && t.readyState === 'live').length;
      })();
    ''');
    List<String> given() => [
      for (final value
          in _fixture.getProperty<JSArray<JSString>>('given'.toJS).toDart)
        value.toDart,
    ];
    const image = BackgroundImageAsset(
      id: 'controlled',
      imageUrl: '/controlled-image',
    );

    late _Harness h;
    late dynamic m;

    setUp(() async {
      h = _Harness();
      await h.start();
      m = await _modeHarness(h);
    });

    tearDown(() async {
      m.effects.dispose();
      await m.mode.disposeController();
      await m.session.disposeSession();
      await h.close();
    });

    test('is the camera when she only takes the effect off', () async {
      await m.mode.enableBackgroundImageReplacement(image);
      listenToSender();

      await m.mode.disableBackgroundImageReplacement();

      expect(given(), ['camera']);
    });

    test('is nothing to see when she turns the camera off', () async {
      await m.mode.enableBackgroundImageReplacement(image);
      listenToSender();

      await m.session.setCameraEnabled(false);

      expect(given(), isNotEmpty);
      expect(given(), everyElement('black'));
      expect(_count('destroyCalls'), 1, reason: 'the effect was let go');
      expect(
        _fixture.callMethod<JSNumber>('running'.toJS).toDartInt,
        0,
        reason: 'nothing may keep the camera on',
      );
    });

    for (final effect in [false, true]) {
      test('can still be taken away from the learners, '
          '${effect ? 'with' : 'without'} an effect', () async {
        if (effect) await m.mode.enableBackgroundImageReplacement(image);
        await m.session.setCameraEnabled(false);

        await h.peer.removeTrack(h.track.sender!);

        expect(
          await h.track.transceiver!.getDirection(),
          rtc.TransceiverDirection.RecvOnly,
        );
      });
    }

    test('is nothing to see while an effect is still loading', () async {
      _script(r'''
        (() => {
          const f = ownedFixture, create = f.create;
          const held = async (...a) => {
            await new Promise(resolve => { f.loaded = resolve; });
            f.cameraWhileLoading = f.rawStream.getVideoTracks()[0].enabled;
            return create(...a);
          };
          AveliLiveKitBackgroundBlur.create = held;
          AveliLiveKitBackgroundBlur.createImageReplacement = held;
        })();
      ''');
      listenToSender();
      final loading = m.mode.enableBackgroundImageReplacement(image);
      for (
        var i = 0;
        i < 100 && !_fixture.hasProperty('loaded'.toJS).toDart;
        i++
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 1));
      }

      final off = m.session.setCameraEnabled(false);
      expect(given(), ['black'], reason: 'not when the effect has loaded');
      _fixture.callMethod<JSAny?>('loaded'.toJS);
      await loading;
      await off;

      expect(
        _fixture.getProperty<JSBoolean>('cameraWhileLoading'.toJS).toDart,
        isTrue,
      );
      expect(given(), everyElement('black'));
      expect(m.mode.currentState.phase, VideoProcessingModePhase.prepared);
    });

    for (final (what, answer) in [
      ('refuses it', "Promise.reject(new Error('controlled_refusal'))"),
      ('never answers', 'new Promise(() => {})'),
    ]) {
      test('leaves nothing running or showing if it $what', () async {
        _script('''
          (() => {
            const f = ownedFixture, replace = f.sender.replaceTrack.bind(f.sender);
            f.sender.replaceTrack = track => {
              f.sender.replaceTrack = replace;
              f.copy = track;
              return $answer;
            };
            f.copyRuns = () => f.copy.readyState === 'live';
          })();
        ''');
        bool copyRuns() =>
            _fixture.callMethod<JSBoolean>('copyRuns'.toJS).toDart;

        LiveKitVideoTrackBinding.forTrack(h.track).goDark();
        final waited = Stopwatch()..start();
        while (copyRuns() && waited.elapsed < const Duration(seconds: 7)) {
          await Future<void>.delayed(const Duration(milliseconds: 50));
        }

        expect(copyRuns(), isFalse, reason: 'it would keep the camera on');
        expect(h.raw.enabled, isFalse, reason: 'the sender still has it');
      });
    }

    test('is nothing to see if it is held up by something earlier', () async {
      await m.mode.enableBackgroundImageReplacement(image);
      _script('ownedFixture.hold()');
      final earlier = m.mode.disableBackgroundImageReplacement();
      await Future<void>.delayed(const Duration(milliseconds: 5));
      expect(h.raw.enabled, isTrue);

      final off = m.session.setCameraEnabled(false);
      expect(h.raw.enabled, isFalse, reason: 'the sender cannot be reached');

      await (_fixture.callMethod<JSPromise<JSAny?>>('release'.toJS)).toDart;
      await earlier;
      await off;
      expect(m.session.state.cameraTrack, isNull);
      expect(h.track.isDisposed, isTrue);
    });

    test('is nothing to see if she is being published meanwhile', () async {
      final binding = LiveKitVideoTrackBinding.forTrack(h.track);
      final sender = h.track.transceiver;
      h.track.transceiver = null;
      listenToSender();

      final publishing = binding.withPublicationLease(() async {
        await Future<void>.delayed(const Duration(milliseconds: 5));
        h.track.transceiver = sender;
      });
      binding.goDark();
      expect(given(), isEmpty, reason: 'there is no sender yet');
      await publishing;
      await binding.settled;

      expect(h.raw.enabled, isFalse);
    });
  });
}
