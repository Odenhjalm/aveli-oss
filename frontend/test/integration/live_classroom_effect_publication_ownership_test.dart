// ignore_for_file: invalid_use_of_internal_member

import 'dart:async';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:flutter_webrtc/src/native/rtc_rtp_sender_impl.dart';
import 'package:livekit_client/livekit_client.dart' as lk;
import 'package:livekit_client/src/core/engine.dart';
import 'package:livekit_client/src/core/transport.dart';
import 'package:livekit_client/src/proto/livekit_models.pb.dart' as pb;
import 'package:livekit_client/src/proto/livekit_rtc.pb.dart' as rpc;
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';

const asset = BackgroundImageAsset(
  id: 'fixture-image',
  imageUrl: '/fixture.jpg',
);
final calls = <MethodCall>[];
int captures = 0;
String? failSender;
Completer<void>? senderBarrier;
int replaceCalls = 0;
final failReplaceCalls = <int>{};
void Function(MethodCall)? onReplace;
Future<Object?> nativeBoundary(MethodCall call) async {
  calls.add(call);
  switch (call.method) {
    case 'getUserMedia':
      final constraints = (call.arguments as Map)['constraints'] as Map;
      final video =
          constraints['video'] != false && constraints['video'] != null;
      final kind = video ? 'video' : 'audio';
      final id = '$kind-${++captures}';
      return {
        'streamId': 'stream-$id',
        'audioTracks': video
            ? []
            : [
                {'id': id, 'label': id, 'kind': kind, 'enabled': true},
              ],
        'videoTracks': video
            ? [
                {
                  'id': id,
                  'label': id,
                  'kind': kind,
                  'enabled': true,
                  'settings': {'width': 640, 'height': 480},
                },
              ]
            : [],
      };
    case 'rtpSenderSetParameters':
      return {'result': true};
    case 'rtpSenderReplaceTrack':
      final callIndex = ++replaceCalls;
      onReplace?.call(call);
      if (senderBarrier != null) await senderBarrier!.future;
      if ((call.arguments as Map)['rtpSenderId'] == failSender ||
          failReplaceCalls.contains(callIndex)) {
        throw PlatformException(code: 'fixture_replacement_failure');
      }
      return null;
    case 'getStats':
      return {'stats': []};
    case 'getRtpReceiverCapabilities':
      return {'codecs': [], 'headerExtensions': [], 'fecMechanisms': []};
    default:
      return null;
  }
}

class Dtmf extends Fake implements rtc.RTCDTMFSender {}

class Transceiver extends Fake implements rtc.RTCRtpTransceiver {
  Transceiver(this.sender);
  @override
  final rtc.RTCRtpSender sender;
}

class Peer extends Fake implements rtc.RTCPeerConnection {
  int removes = 0;
  Completer<void>? addBarrier;
  final ownedSenders = <RTCRtpSenderNative>[];
  @override
  Future<rtc.RTCRtpTransceiver> addTransceiver({
    rtc.MediaStreamTrack? track,
    rtc.RTCRtpMediaType? kind,
    rtc.RTCRtpTransceiverInit? init,
  }) async {
    final sender = RTCRtpSenderNative(
      'sender-${ownedSenders.length}',
      track,
      Dtmf(),
      rtc.RTCRtpParameters(encodings: init?.sendEncodings),
      false,
      'fixture-peer',
    );
    ownedSenders.add(sender);
    if (addBarrier != null) await addBarrier!.future;
    return Transceiver(sender);
  }

  @override
  Future<bool> removeTrack(rtc.RTCRtpSender sender) async {
    removes++;
    return true;
  }
}

class TransportProbe extends Fake implements Transport {
  @override
  final Peer pc = Peer();
}

class EngineProbe extends Fake implements Engine {
  @override
  final TransportProbe publisher = TransportProbe();
  @override
  bool get isClosed => false;
  @override
  List<pb.Codec> get enabledPublishCodecs => [pb.Codec(mime: 'video/vp8')];
  int publications = 0;
  int negotiations = 0;
  bool failNextVideo = false;
  @override
  Future<pb.TrackInfo> addTrack(rpc.AddTrackRequest req) async {
    if (failNextVideo && req.type == pb.TrackType.VIDEO) {
      failNextVideo = false;
      throw StateError('fixture_publish_failure');
    }
    return pb.TrackInfo(
      sid: 'publication-${++publications}',
      type: req.type,
      source: req.source,
      name: req.name,
    );
  }

  @override
  Future<void> negotiate({bool? iceRestart}) async {
    negotiations++;
  }
}

class RoomProbe extends Fake implements lk.Room {
  @override
  final EngineProbe engine = EngineProbe();
  @override
  final roomOptions = const lk.RoomOptions();
  @override
  final events = lk.EventsEmitter<lk.RoomEvent>();
  @override
  lk.LocalParticipant? localParticipant;
  @override
  get e2eeManager => null;
  Future<void> applyAudioSpeakerSettings() async {}
}

class Permission implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async => const LocalMediaPermissionDecision.granted();
}

class Capture
    implements LocalMediaCaptureDriver<lk.LocalVideoTrack, lk.LocalAudioTrack> {
  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
    LocalMediaDevice(
      id: 'cam',
      label: 'fixture',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'mic',
      label: 'fixture',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];
  @override
  Future<lk.LocalVideoTrack> createCameraTrack({required String deviceId}) =>
      lk.LocalVideoTrack.createCameraTrack();
  @override
  Future<lk.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) => lk.LocalAudioTrack.create();
  @override
  Future<void> disposeCameraTrack(lk.LocalVideoTrack t) async {
    await t.dispose();
  }

  @override
  Future<void> disposeMicrophoneTrack(lk.LocalAudioTrack t) async {
    await t.dispose();
  }

  @override
  Future<void> muteMicrophoneTrack(lk.LocalAudioTrack t) async {}
  @override
  Future<void> unmuteMicrophoneTrack(lk.LocalAudioTrack t) async {}
}

class Authority implements LiveClassroomTransportAuthoritySource {
  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String id,
  ) async => LiveClassroomTransportCredentials(
    endpoint: 'ws://127.0.0.1/unused',
    authorization: 'non-secret-fixture',
    expiresAt: DateTime.utc(2099),
    role: LiveClassroomTransportAuthorityRole.host,
  );
}

class Signaling implements LiveClassroomTransportRoomBoundary {
  final stream = StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  @override
  Stream<LiveClassroomTransportRoomEvent> get events => stream.stream;
  @override
  Future<void> connect(LiveClassroomTransportConnectRequest r) async {}
  @override
  Future<void> disconnect() async {}
  @override
  Future<void> dispose() async {
    await stream.close();
  }
}

class OutputTrack extends Fake implements rtc.MediaStreamTrack {
  OutputTrack(this.id);
  @override
  final String id;
  int stops = 0;
  @override
  String get kind => 'video';
  @override
  bool enabled = true;
  @override
  Map<String, dynamic> getSettings() => {'width': 640, 'height': 480};
  @override
  Future<void> stop() async {
    stops++;
  }
}

class Processor implements lk.TrackProcessor<lk.ProcessorOptions> {
  Processor(this.output);
  final OutputTrack output;
  @override
  String get name => 'controlled-output';
  @override
  rtc.MediaStreamTrack? get processedTrack => output;
  @override
  Future<void> init(lk.ProcessorOptions options) async {}
  @override
  Future<void> restart(lk.ProcessorOptions options) async {}
  @override
  Future<void> destroy() async {
    await output.stop();
  }

  @override
  Future<void> onPublish(lk.Room room) async {}
  @override
  Future<void> onUnpublish() async {}
}

class EffectsDriver
    implements
        VideoEffectsTrackDriver<lk.LocalVideoTrack>,
        VideoEffectsDriverCleanupStatus {
  bool fail = false;
  lk.LocalVideoTrack? raw;
  rtc.MediaStreamTrack? original;
  OutputTrack? output;
  @override
  bool get hasPendingCleanup =>
      raw != null &&
      LiveKitVideoTrackBinding.forTrack(raw!).hasPendingOperation;
  @override
  bool get isSupported => true;
  @override
  Future<void> initialize(VideoEffectsConfiguration config) async {}
  @override
  Future<lk.LocalVideoTrack> processTrack(lk.LocalVideoTrack track) async {
    if (fail) throw StateError('fixture_processor_init');
    raw = track;
    original = track.mediaStreamTrack;
    output = OutputTrack('processed-${original!.id}');
    await track.setProcessor(Processor(output!));
    await LiveKitVideoTrackBinding.forTrack(track).bind(track.mediaStreamTrack);
    return track;
  }

  @override
  Future<void> switchTo(VideoEffectsConfiguration config) async {
    if (fail) throw StateError('fixture_processor_switch');
  }

  @override
  Future<void> disposeProcessedTrack(lk.LocalVideoTrack track) async {
    if (identical(raw, track)) {
      if (!track.isDisposed) {
        await LiveKitVideoTrackBinding.forTrack(
          track,
        ).bind(original!, waitForOwnership: true, deadline: null);
      }
      await track.stopProcessor();
      track.setProcessedTrack(original!);
      raw = null;
    }
  }

  @override
  Future<void> dispose() async {
    if (raw != null) await disposeProcessedTrack(raw!);
  }
}

class Rig {
  final room = RoomProbe();
  final signaling = Signaling();
  final driver = EffectsDriver();
  final pipeline = VideoProcessingPipeline.none<lk.LocalVideoTrack>();
  late final session =
      LocalMediaSession<lk.LocalVideoTrack, lk.LocalAudioTrack>(
        permissionGate: Permission(),
        driver: Capture(),
        videoProcessingPipeline: pipeline,
      );
  late final boundary = LiveKitRoomTransportBoundary(room: room);
  late final transport = LiveClassroomTransportController(
    classroomId: 'fixture',
    authoritySource: Authority(),
    roomBoundary: signaling,
    enabled: true,
  );
  late final publish =
      LiveClassroomTeacherPublishController<
        lk.LocalVideoTrack,
        lk.LocalAudioTrack
      >(
        transportController: transport,
        localMediaSession: session,
        videoProcessingPipeline: pipeline,
        publishBoundary: boundary,
        enabled: true,
      );
  late final mode =
      VideoProcessingModeController<lk.LocalVideoTrack, lk.LocalAudioTrack>(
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
        backgroundBlurProcessorFactory: () =>
            processor(VirtualBackgroundMode.blur),
        backgroundImageReplacementProcessorFactory: (a) =>
            processor(VirtualBackgroundMode.image),
      );
  VideoEffectsProcessor<lk.LocalVideoTrack> processor(
    VirtualBackgroundMode m,
  ) => VideoEffectsProcessor(
    driver: driver,
    configuration: VideoEffectsConfiguration(
      mode: m,
      blurRadius: 10,
      maxFramesPerSecond: 24,
      imageUrl: asset.imageUrl,
      backgroundAssetId: asset.id,
    ),
  );
  late final effects =
      LiveClassroomVideoEffectsController<
        lk.LocalVideoTrack,
        lk.LocalAudioTrack
      >(
        modeController: mode,
        activeModeReader: () => mode.currentState.activeMode,
        activeBackgroundImageAssetReader: () =>
            mode.currentState.activeBackgroundImageAsset,
        syncPublishedMedia: () async {
          await publish.syncWithCurrentMedia();
          if (publish.state.phase == LiveClassroomTeacherPublishPhase.failed) {
            throw StateError('publish_failed');
          }
        },
        defaultBackgroundImageAsset: asset,
      );
  Future<void> capture() async {
    room.localParticipant = await lk.LocalParticipant.createFromInfo(
      room: room,
      info: pb.ParticipantInfo(sid: 'fixture', identity: 'fixture'),
    );
    await session.start();
  }

  Future<void> start() async {
    await capture();
    await publish.start();
    expect(publish.state.phase, LiveClassroomTeacherPublishPhase.published);
  }

  Future<void> close() async {
    effects.dispose();
    await mode.disposeController();
    await publish.disposePublish();
    await session.disposeSession();
    await transport.disposeTransport();
    await room.localParticipant!.dispose();
    await room.events.dispose();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    calls.clear();
    captures = 0;
    failSender = null;
    senderBarrier = null;
    replaceCalls = 0;
    failReplaceCalls.clear();
    onReplace = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('FlutterWebRTC.Method'),
          nativeBoundary,
        );
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('FlutterWebRTC.Event'),
          (_) async => null,
        );
  });
  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('FlutterWebRTC.Method'),
          null,
        );
  });
  test(
    'actual app to SDK effect keeps publication, camera, microphone and sender',
    () async {
      final rig = Rig();
      await rig.start();
      final video = rig.session.state.cameraTrack!.rawTrack;
      final mic = rig.session.state.microphoneTrack!.rawTrack;
      final sid = rig.publish.state.videoPublicationId;
      final audioSid = rig.publish.state.audioPublicationId;
      await rig.effects.enableBackgroundImageReplacement(asset);
      expect(video.isDisposed, isFalse);
      expect(mic.isDisposed, isFalse);
      expect(rig.driver.output!.stops, 0);
      expect(rig.publish.state.videoPublicationId, sid);
      expect(rig.publish.state.audioPublicationId, audioSid);
      expect(video.sender!.track, same(rig.driver.output));
      expect(calls.where((c) => c.method == 'trackDispose'), isEmpty);
      expect(
        rig.mode.currentState.phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      await rig.effects.enableBackgroundBlur();
      final replacesBeforeCamera = replaceCalls;
      await rig.effects.disableProcessing();
      final camera = rig.session.state.cameraTrack!;
      expect(camera.rawTrack, same(video));
      expect(camera.processedTrack, same(video));
      expect(rig.pipeline.currentResult!.preservesRawTrackIdentity, isTrue);
      expect(rig.mode.hasRestoredNone, isTrue);
      expect(video.sender!.track, same(video.mediaStreamTrack));
      expect(rig.driver.output!.stops, 1);
      expect(replaceCalls, replacesBeforeCamera + 1);
      expect(video.isDisposed, isFalse);
      expect(mic.isDisposed, isFalse);
      expect(rig.publish.state.videoPublicationId, sid);
      expect(rig.publish.state.audioPublicationId, audioSid);
      expect(rig.room.engine.publications, 2);
      await rig.effects.disableProcessing();
      expect(rig.session.state.cameraTrack, same(camera));
      expect(replaceCalls, replacesBeforeCamera + 1);
      expect(rig.publish.state.videoPublicationId, sid);
      await rig.close();
    },
  );
  test(
    'failed sender replacement during camera choice retains ownership and reports failure',
    () async {
      final rig = Rig();
      await rig.start();
      await rig.effects.enableBackgroundBlur();
      final video = rig.session.state.cameraTrack!.rawTrack;
      final microphone = rig.session.state.microphoneTrack!.rawTrack;
      final raw = rig.driver.original!;
      final output = rig.driver.output!;
      final videoSid = rig.publish.state.videoPublicationId;
      final audioSid = rig.publish.state.audioPublicationId;
      final publications = rig.room.engine.publications;
      final failingReplace = replaceCalls + 1;
      failReplaceCalls.add(failingReplace);
      var publicationCountAtFailure = -1;
      var outputStopsAtFailure = -1;
      rtc.MediaStreamTrack? senderTrackAtFailure;
      onReplace = (_) {
        if (replaceCalls == failingReplace) {
          publicationCountAtFailure = rig.room.engine.publications;
          outputStopsAtFailure = output.stops;
          senderTrackAtFailure = video.sender!.track;
        }
      };

      await expectLater(rig.effects.disableProcessing(), throwsA(anything));

      expect(publicationCountAtFailure, publications);
      expect(outputStopsAtFailure, 0);
      expect(senderTrackAtFailure, same(output));
      expect(rig.room.engine.publications, publications);
      expect(video.isDisposed, isFalse);
      expect(microphone.isDisposed, isFalse);
      expect(rig.publish.state.videoPublicationId, videoSid);
      expect(rig.publish.state.audioPublicationId, audioSid);
      expect(rig.mode.currentState.phase, VideoProcessingModePhase.failed);
      expect(
        rig.mode.currentState.failureReasonCode,
        'video_processing_capability.background_blur_runtime_failed',
      );
      expect(rig.mode.hasRestoredNone, isTrue);
      expect(rig.session.state.cameraTrack!.processedTrack, same(video));
      expect(video.sender!.track, same(raw));
      expect(output.stops, 1);
      await rig.close();
    },
  );
  test(
    'actual app to SDK failed initial processor preserves raw camera and explicit retry',
    () async {
      final rig = Rig();
      await rig.start();
      final video = rig.session.state.cameraTrack!.rawTrack;
      final mic = rig.session.state.microphoneTrack!.rawTrack;
      final raw = video.mediaStreamTrack;
      final sid = rig.publish.state.videoPublicationId;
      rig.driver.fail = true;
      await expectLater(
        rig.effects.enableBackgroundImageReplacement(asset),
        throwsA(anything),
      );
      expect(video.isDisposed, isFalse);
      expect(mic.isDisposed, isFalse);
      expect(video.sender!.track, same(raw));
      expect(calls.where((c) => c.method == 'trackDispose'), isEmpty);
      expect(rig.publish.state.videoPublicationId, sid);
      rig.driver.fail = false;
      await rig.effects.enableBackgroundImageReplacement(asset);
      expect(
        rig.mode.currentState.phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      expect(video.sender!.track, same(rig.driver.output));
      await rig.close();
    },
  );
  test(
    'actual SDK video publish exception preserves already published microphone',
    () async {
      final rig = Rig();
      await rig.start();
      final mic = rig.session.state.microphoneTrack!.rawTrack;
      final audioSid = rig.publish.state.audioPublicationId;
      await rig.session.setCameraEnabled(false);
      await rig.publish.syncWithCurrentMedia();
      await rig.session.setCameraEnabled(true);
      rig.room.engine.failNextVideo = true;
      await rig.publish.syncWithCurrentMedia();
      expect(rig.publish.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(mic.isDisposed, isFalse);
      expect(rig.publish.state.audioPublicationId, audioSid);
      expect(rig.transport.state.isConnected, isTrue);
      await rig.publish.syncWithCurrentMedia();
      expect(rig.publish.state.hasPublishedVideo, isTrue);
      await rig.close();
    },
  );
  test(
    'initial SDK addTransceiver lease prevents releasing its captured output',
    () async {
      final rig = Rig();
      await rig.capture();
      await rig.effects.enableBackgroundImageReplacement(asset);
      final video = rig.session.state.cameraTrack!.rawTrack;
      final output = rig.driver.output!;
      final peer = rig.room.engine.publisher.pc;
      peer.addBarrier = Completer<void>();
      final starting = rig.publish.start();
      for (var i = 0; i < 30 && peer.ownedSenders.isEmpty; i++) {
        await Future<void>.delayed(Duration.zero);
      }
      expect(peer.ownedSenders, isNotEmpty);
      expect(
        LiveKitVideoTrackBinding.forTrack(video).hasPendingOperation,
        isTrue,
      );
      await expectLater(
        rig.boundary.publishProcessedVideoTrack(video),
        throwsA(
          isA<LiveKitVideoTrackBindingFailure>().having(
            (error) => error.reason,
            'reason',
            'publication_pending',
          ),
        ),
      );
      var cleared = false;
      final clearing = rig.pipeline.clearProcessedTrack().then(
        (_) => cleared = true,
      );
      await Future<void>.delayed(Duration.zero);
      expect(cleared, isFalse);
      expect(output.stops, 0);
      expect(rig.pipeline.currentResult, isNotNull);
      peer.addBarrier!.complete();
      await starting;
      peer.addBarrier = null;
      await clearing;
      expect(output.stops, 1);
      expect(video.isDisposed, isFalse);
      await rig.close();
    },
  );
  test(
    'controller dispose during initial SDK publish cleans late video without publishing audio',
    () async {
      final rig = Rig();
      await rig.capture();
      final peer = rig.room.engine.publisher.pc;
      peer.addBarrier = Completer<void>();
      final starting = rig.publish.start();
      for (var i = 0; i < 30 && peer.ownedSenders.isEmpty; i++) {
        await Future<void>.delayed(Duration.zero);
      }
      final closing = rig.publish.disposePublish();
      peer.addBarrier!.complete();
      await starting;
      await closing;
      expect(rig.room.engine.publications, 1);
      expect(rig.room.localParticipant!.trackPublications, isEmpty);
      peer.addBarrier = null;
      await rig.close();
    },
  );
  test(
    'actual SDK initial video failure still publishes a usable microphone',
    () async {
      final rig = Rig();
      await rig.capture();
      final mic = rig.session.state.microphoneTrack!.rawTrack;
      rig.room.engine.failNextVideo = true;
      await rig.publish.start();
      expect(rig.publish.state.phase, LiveClassroomTeacherPublishPhase.failed);
      expect(rig.publish.state.hasPublishedVideo, isFalse);
      expect(rig.publish.state.hasPublishedAudio, isTrue);
      expect(mic.isDisposed, isFalse);
      await rig.publish.syncWithCurrentMedia();
      expect(
        rig.publish.state.phase,
        LiveClassroomTeacherPublishPhase.published,
      );
      await rig.close();
    },
  );
  test(
    'actual app failed effect switch preserves media and can change image and mode again',
    () async {
      final rig = Rig();
      await rig.start();
      await rig.effects.enableBackgroundImageReplacement(asset);
      final video = rig.session.state.cameraTrack!.rawTrack;
      final mic = rig.session.state.microphoneTrack!.rawTrack;
      final sid = rig.publish.state.videoPublicationId;
      rig.driver.fail = true;
      await expectLater(rig.effects.enableBackgroundBlur(), throwsA(anything));
      expect(video.isDisposed, isFalse);
      expect(mic.isDisposed, isFalse);
      expect(rig.publish.state.videoPublicationId, sid);
      rig.driver.fail = false;
      const other = BackgroundImageAsset(id: 'other', imageUrl: '/other.jpg');
      await rig.effects.enableBackgroundImageReplacement(other);
      expect(
        rig.mode.currentState.phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      expect(rig.mode.currentState.activeBackgroundImageAsset, other);
      await rig.effects.enableBackgroundBlur();
      await rig.effects.disableProcessing();
      expect(rig.mode.currentState.activeMode, VirtualBackgroundMode.none);
      expect(video.isDisposed, isFalse);
      expect(mic.isDisposed, isFalse);
      await rig.close();
    },
  );
}
