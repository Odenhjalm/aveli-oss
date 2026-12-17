// ignore_for_file: invalid_use_of_internal_member, implementation_imports

import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as lk;
import 'package:livekit_client/src/core/signal_client.dart';
import 'package:livekit_client/src/proto/livekit_models.pb.dart' as pb;
import 'package:livekit_client/src/proto/livekit_rtc.pb.dart' as rpc;

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_controls_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_connection_feedback.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

import 'live_classroom_effect_publication_ownership_test.dart'
    show Authority, Capture, EngineProbe, Permission, RoomProbe, nativeBoundary;

const _classroom = 'classroom-1';

Future<void> _settle() async {
  for (var turn = 0; turn < 40; turn += 1) {
    await Future<void>.delayed(Duration.zero);
  }
}

class _Engine extends EngineProbe {
  final _signal = SignalClient(
    (uri, {options, headers}) async => throw StateError('fixture_offline'),
  );

  @override
  SignalClient get signalClient => _signal;

  bool failNext = false;

  Completer<void>? cutOffNext;

  @override
  Future<pb.TrackInfo> addTrack(rpc.AddTrackRequest req) async {
    if (failNext) {
      failNext = false;
      throw lk.TrackPublishException();
    }
    final cutOff = cutOffNext;
    if (cutOff != null) {
      cutOffNext = null;
      await cutOff.future;
      throw lk.TrackPublishException();
    }
    return super.addTrack(req);
  }
}

class _Room extends RoomProbe {
  final _engine = _Engine();

  @override
  _Engine get engine => _engine;

  @override
  lk.EventsListener<lk.RoomEvent> createListener({bool synchronized = false}) =>
      lk.EventsListener<lk.RoomEvent>(events, synchronized: synchronized);

  @override
  Future<void> connect(
    String url,
    String token, {
    lk.ConnectOptions? connectOptions,
    lk.RoomOptions? roomOptions,
    lk.FastConnectOptions? fastConnectOptions,
  }) async {
    if (unreachable) throw StateError('fixture_unreachable');
  }

  bool unreachable = false;

  @override
  Future<void> disconnect() async {}

  Future<void> isGone() async {
    await localParticipant!.unpublishAllTracks();
    events.emit(
      lk.RoomDisconnectedEvent(reason: lk.DisconnectReason.disconnected),
    );
    await _settle();
  }

  @override
  Future<bool> dispose() async => true;
}

class _Devices extends Capture implements LocalTrackLiveness {
  @override
  bool isStopped(Object track) =>
      const LiveKitLocalMediaCaptureDriver().isStopped(track);

  bool cameraIsHeld = false;

  bool cameraIsBusy = false;
  bool microphoneIsBusy = false;
  int camerasOpened = 0;

  @override
  Future<lk.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) async {
    if (microphoneIsBusy) throw StateError('fixture_microphone_busy');
    return super.createMicrophoneTrack(deviceId: deviceId);
  }

  @override
  Future<lk.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) async {
    if (cameraIsBusy) throw StateError('fixture_camera_busy');
    camerasOpened += 1;
    return super.createCameraTrack(deviceId: deviceId);
  }

  @override
  Future<void> disposeCameraTrack(lk.LocalVideoTrack t) async {
    if (cameraIsHeld && t.sender != null && !t.isDisposed) {
      throw StateError('fixture_binding_rejected');
    }
    await super.disposeCameraTrack(t);
  }

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
    LocalMediaDevice(id: 'c1', label: '', kind: LocalMediaDeviceKind.camera),
    LocalMediaDevice(id: 'c2', label: '', kind: LocalMediaDeviceKind.camera),
    LocalMediaDevice(
      id: 'm1',
      label: '',
      kind: LocalMediaDeviceKind.microphone,
    ),
    LocalMediaDevice(
      id: 'm2',
      label: '',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];

  @override
  Future<void> muteMicrophoneTrack(lk.LocalAudioTrack t) =>
      t.mute(stopOnMute: false);

  @override
  Future<void> unmuteMicrophoneTrack(lk.LocalAudioTrack t) =>
      t.unmute(stopOnMute: false);
}

class _Lesson {
  final room = _Room();
  final devices = _Devices();
  final pipeline = VideoProcessingPipeline.none<lk.LocalVideoTrack>();
  late final boundary = LiveKitRoomTransportBoundary(
    roomFactory: () => room,
  );

  final ladderPause = Completer<void>();
  late final transport = LiveClassroomTransportController(
    classroomId: _classroom,
    authoritySource: Authority(),
    roomBoundary: boundary,
    enabled: true,
    delay: (_) => ladderPause.future,
  );
  late final session = LiveKitLocalMediaSession(
    permissionGate: Permission(),
    driver: devices,
    videoProcessingPipeline: pipeline,
  );
  late final ProviderContainer container = ProviderContainer(
    overrides: [
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'http://127.0.0.1:1',
          subscriptionsEnabled: false,
        ),
      ),
      liveClassroomRuntimeActivationProvider.overrideWithValue(true),
      liveClassroomTransportSessionProvider(_classroom).overrideWith(
        (ref) => LiveClassroomTransportSession(controller: transport),
      ),
      liveKitVideoProcessingPipelineProvider.overrideWith((ref) => pipeline),
      liveKitLocalMediaSessionProvider.overrideWith((ref) => session),
      liveClassroomTeacherFailureRecoveryControllerProvider(
        _classroom,
      ).overrideWith(
        (ref) => LiveClassroomFailureRecoveryController(
          localMediaSession: session,
          localMediaStateReader: () =>
              ref.read(liveKitLocalMediaSessionProvider),
          syncPublishedMedia: () => publish.syncWithCurrentMedia(),
        ),
      ),
    ],
  );

  LiveClassroomTeacherPublishController<lk.LocalVideoTrack, lk.LocalAudioTrack>
  get publish => container.read(
    liveClassroomTeacherPublishControllerProvider(_classroom).notifier,
  );

  LiveClassroomTeacherPublishState get published =>
      container.read(liveClassroomTeacherPublishControllerProvider(_classroom));

  LiveClassroomTeacherControlCommands get controls => container.read(
    liveClassroomTeacherControlsControllerProvider(_classroom),
  );

  Future<void> goLive() async {
    container
      ..listen(
        liveClassroomTeacherReconnectSessionControllerProvider(_classroom),
        (_, _) {},
      )
      ..listen(
        liveClassroomTeacherControlsControllerProvider(_classroom),
        (_, _) {},
      );
    room.localParticipant = await lk.LocalParticipant.createFromInfo(
      room: room,
      info: pb.ParticipantInfo(sid: 'PA_teacher', identity: 'teacher'),
    );
    await session.start();
    await publish.start();
    expect(published.phase, LiveClassroomTeacherPublishPhase.published);
    expectOnAir(cameras: 1, microphones: 1);
  }

  Future<void> restart({Future<void> Function()? meanwhile}) async {
    room.events.emit(const lk.RoomReconnectingEvent());
    await _settle();
    expect(transport.state.phase, LiveClassroomTransportPhase.reconnecting);
    await meanwhile?.call();
    await room.localParticipant!.rePublishAllTracks();
    room.events.emit(const lk.RoomReconnectedEvent());
    await _settle();
    expect(transport.state.phase, LiveClassroomTransportPhase.connected);
  }

  Iterable<lk.LocalTrackPublication> get _publications =>
      room.localParticipant!.trackPublications.values;

  lk.LocalTrack publishedTrack(lk.TrackType kind) =>
      _publications.singleWhere((p) => p.kind == kind).track!;

  void expectOnAir({required int cameras, required int microphones}) {
    expect(
      _publications.where((p) => p.kind == lk.TrackType.VIDEO),
      hasLength(cameras),
      reason: 'cameras on the air',
    );
    expect(
      _publications.where((p) => p.kind == lk.TrackType.AUDIO),
      hasLength(microphones),
      reason: 'microphones on the air',
    );
    for (final publication in _publications) {
      expect(
        publication.track!.isDisposed,
        isFalse,
        reason: '${publication.kind} on the air has been stopped',
      );
    }
    if (cameras == 1) {
      expect(
        publishedTrack(lk.TrackType.VIDEO),
        same(session.state.cameraTrack!.rawTrack),
      );
    }
    if (microphones == 1) {
      expect(
        publishedTrack(lk.TrackType.AUDIO),
        same(session.state.microphoneTrack!.rawTrack),
      );
    }
  }

  bool get mediaIsBack =>
      container.read(liveClassroomTeacherMediaIsBackProvider(_classroom));

  Future<void> start() => container
      .read(liveClassroomTeacherRuntimeControllerProvider(_classroom))
      .start();

  Future<void> close() async {
    await publish.disposePublish();
    container.dispose();
    await _settle();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Lesson lesson;

  setUp(() async {
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(
      const MethodChannel('FlutterWebRTC.Method'),
      nativeBoundary,
    );
    messenger.setMockMethodCallHandler(
      const MethodChannel('FlutterWebRTC.Event'),
      (_) async => null,
    );
    lesson = _Lesson();
    await lesson.goLive();
  });

  tearDown(() => lesson.close());

  group('after the provider has restarted the connection', () {
    test('camera off leaves no camera on the air', () async {
      await lesson.restart();
      lesson.expectOnAir(cameras: 1, microphones: 1);

      await lesson.controls.setCameraEnabled(false);

      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('a switched camera replaces the old one', () async {
      await lesson.restart();

      await lesson.controls.switchCamera();

      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('a switched microphone replaces the old one', () async {
      await lesson.restart();

      await lesson.controls.switchMicrophone();

      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('several restarts change nothing about that', () async {
      await lesson.restart();
      await lesson.controls.switchCamera();
      await lesson.restart();
      await lesson.restart();
      await lesson.controls.switchCamera();
      await lesson.controls.switchMicrophone();
      lesson.expectOnAir(cameras: 1, microphones: 1);

      await lesson.controls.setCameraEnabled(false);
      lesson.expectOnAir(cameras: 0, microphones: 1);
    });
  });

  group('a press while the provider restarts the connection', () {
    test('on the microphone button keeps the teacher on the air', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      final microphone = lesson.publishedTrack(lk.TrackType.AUDIO);

      await lesson.restart(
        meanwhile: () => lesson.controls.setMicrophoneMuted(true),
      );

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(lesson.publishedTrack(lk.TrackType.VIDEO), same(camera));
      expect(lesson.publishedTrack(lk.TrackType.AUDIO), same(microphone));
      expect(microphone.muted, isTrue);
      expect(lesson.published.microphoneMuted, isTrue);
      expect(
        lesson.published.phase,
        LiveClassroomTeacherPublishPhase.published,
      );

      await lesson.controls.setMicrophoneMuted(false);
      expect(microphone.muted, isFalse);
      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('that turns the camera off takes it down at once', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);

      await lesson.restart(
        meanwhile: () async {
          await lesson.controls.setCameraEnabled(false);
          expect(camera.isDisposed, isTrue);
          lesson.expectOnAir(cameras: 0, microphones: 1);
        },
      );

      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('that turns it off as the SDK puts it back holds too', () async {
      final peer = lesson.room.engine.publisher.pc;
      final senders = peer.ownedSenders.length;

      lesson.room.events.emit(const lk.RoomReconnectingEvent());
      await _settle();
      final barrier = peer.addBarrier = Completer<void>();
      final republishing = lesson.room.localParticipant!.rePublishAllTracks();
      await _settle();
      expect(peer.ownedSenders.length, greaterThan(senders));

      await lesson.controls.setCameraEnabled(false);
      peer.addBarrier = null;
      barrier.complete();
      await republishing;
      await _settle();
      lesson.expectOnAir(cameras: 0, microphones: 1);

      lesson.room.events.emit(const lk.RoomReconnectedEvent());
      await _settle();
      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('that turns off a camera an effect holds still stops it', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      lesson.devices.cameraIsHeld = true;

      await lesson.restart(
        meanwhile: () async {
          await lesson.controls.setCameraEnabled(false);
          expect(
            lesson.session.state.failureReasonCode,
            'local_media_capture.camera_dispose_failed',
          );
          expect(camera.isDisposed, isTrue);
        },
      );

      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('and does so while the SDK is putting it back', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      lesson.devices.cameraIsHeld = true;
      final peer = lesson.room.engine.publisher.pc;

      lesson.room.events.emit(const lk.RoomReconnectingEvent());
      await _settle();
      final barrier = peer.addBarrier = Completer<void>();
      final republishing = lesson.room.localParticipant!.rePublishAllTracks();
      await _settle();
      await lesson.controls.setCameraEnabled(false);
      expect(camera.isDisposed, isTrue);

      peer.addBarrier = null;
      barrier.complete();
      await republishing;
      lesson.room.events.emit(const lk.RoomReconnectedEvent());
      await _settle();
      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('that switches a camera an effect holds opens the new one', () async {
      final before = lesson.publishedTrack(lk.TrackType.VIDEO);
      lesson.devices.cameraIsHeld = true;

      await lesson.restart(
        meanwhile: () async {
          await lesson.controls.switchCamera();
          expect(before.isDisposed, isTrue);
          expect(lesson.session.state.cameraTrack!.deviceId, 'c2');
          expect(lesson.session.state.failureReasonCode, isNull);
        },
      );

      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('and no later restart opens a camera by itself', () async {
      lesson.devices.cameraIsHeld = true;
      await lesson.restart(meanwhile: () => lesson.controls.switchCamera());
      lesson.devices
        ..cameraIsHeld = false
        ..cameraIsBusy = true;
      await lesson.controls.switchCamera();
      lesson.expectOnAir(cameras: 0, microphones: 1);
      lesson.devices.cameraIsBusy = false;

      await lesson.restart();

      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('nor one she was left without before the restart', () async {
      lesson.devices.cameraIsHeld = true;
      await lesson.controls.switchCamera();
      expect(
        lesson.session.state.failureReasonCode,
        'local_media_capture.camera_dispose_failed',
      );
      lesson.expectOnAir(cameras: 0, microphones: 1);

      await lesson.restart(
        meanwhile: () => lesson.publish.syncWithCurrentMedia(),
      );

      lesson.expectOnAir(cameras: 0, microphones: 1);
    });

    test('that switches camera puts the new one on the air', () async {
      final before = lesson.publishedTrack(lk.TrackType.VIDEO);

      await lesson.restart(meanwhile: () => lesson.controls.switchCamera());

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(lesson.devices.camerasOpened, 2, reason: 'one per choice');
      expect(lesson.publishedTrack(lk.TrackType.VIDEO), isNot(same(before)));
    });

    test('that switches microphone puts the new one on the air', () async {
      final before = lesson.publishedTrack(lk.TrackType.AUDIO);

      await lesson.restart(meanwhile: () => lesson.controls.switchMicrophone());

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(lesson.publishedTrack(lk.TrackType.AUDIO), isNot(same(before)));
    });

    test('off and on again ends with a live camera', () async {
      await lesson.restart(
        meanwhile: () async {
          await lesson.controls.setCameraEnabled(false);
          await lesson.controls.setCameraEnabled(true);
        },
      );

      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('that ends the lesson still ends it', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      final microphone = lesson.publishedTrack(lk.TrackType.AUDIO);
      lesson.room.events.emit(const lk.RoomReconnectingEvent());
      await _settle();

      await lesson.publish.disconnect();

      expect(camera.isDisposed, isTrue);
      expect(microphone.isDisposed, isTrue);
      expect(
        lesson.transport.state.phase,
        LiveClassroomTransportPhase.disconnected,
      );
    });
  });

  group('a restart that cuts off the publishing itself', () {
    test('puts back what the SDK lost in a second restart', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      final microphone = lesson.publishedTrack(lk.TrackType.AUDIO);

      lesson.room.events.emit(const lk.RoomReconnectingEvent());
      final gaveUp = lesson.room.engine.cutOffNext = Completer<void>();
      final first = expectLater(
        lesson.room.localParticipant!.rePublishAllTracks(),
        throwsA(isA<lk.TrackPublishException>()),
      );
      await _settle();
      expect(lesson.room.localParticipant!.trackPublications, isEmpty);
      await lesson.restart();

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(lesson.publishedTrack(lk.TrackType.VIDEO), same(camera));
      expect(lesson.publishedTrack(lk.TrackType.AUDIO), same(microphone));

      gaveUp.complete();
      await first;
      lesson.expectOnAir(cameras: 1, microphones: 1);
    });

    test('and then is given up leaves what still runs running', () async {
      final microphone = lesson.publishedTrack(lk.TrackType.AUDIO);
      lesson.room.events.emit(const lk.RoomReconnectingEvent());
      final gaveUp = lesson.room.engine.cutOffNext = Completer<void>();
      final republish = expectLater(
        lesson.room.localParticipant!.rePublishAllTracks(),
        throwsA(isA<lk.TrackPublishException>()),
      );
      await _settle();
      gaveUp.complete();
      await republish;

      await lesson.room.isGone();
      expect(lesson.transport.state.reconnectAttempt, 1);
      await lesson.controls.setMicrophoneMuted(true);
      expect(microphone.isDisposed, isFalse);
      await lesson.controls.setMicrophoneMuted(false);

      lesson.ladderPause.complete();
      await _settle();
      expect(
        lesson.transport.state.phase,
        LiveClassroomTransportPhase.connected,
      );
      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(lesson.publishedTrack(lk.TrackType.AUDIO), same(microphone));
    });

    test('leaves nothing on its way for the next connection', () async {
      final camera = lesson.session.state.cameraTrack!.rawTrack;
      final id = lesson.published.videoPublicationId!;
      lesson.room.localParticipant!.trackPublications.clear();
      await lesson.boundary.unpublishVideoTrack(id);

      await lesson.boundary.connect(
        const LiveClassroomTransportConnectRequest(
          endpoint: 'ws://127.0.0.1/unused',
          authorization: 'non-secret-fixture',
        ),
      );
      await lesson.room.localParticipant!.publishVideoTrack(camera);
      await _settle();

      expect(
        lesson.room.localParticipant!.videoTrackPublications,
        hasLength(1),
        reason: 'taken back from the connection before this one',
      );
    });

    test('a microphone it cut off does not take the camera with it', () async {
      final gaveUp = lesson.room.engine.cutOffNext = Completer<void>();
      final pressed = lesson.controls.switchMicrophone();
      await _settle();

      await lesson.restart();
      gaveUp.complete();
      await pressed;
      await _settle();

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(
        lesson.published.phase,
        LiveClassroomTeacherPublishPhase.published,
      );
    });

    test('a camera it cut off comes on the air afterwards', () async {
      final phases = <LiveClassroomTeacherPublishPhase>{};
      lesson.container.listen(
        liveClassroomTeacherPublishControllerProvider(_classroom),
        (_, next) => phases.add(next.phase),
      );
      final gaveUp = lesson.room.engine.cutOffNext = Completer<void>();
      final pressed = lesson.controls.switchCamera();
      await _settle();

      await lesson.restart();
      gaveUp.complete();
      await pressed;
      await _settle();

      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(
        lesson.published.phase,
        LiveClassroomTeacherPublishPhase.published,
      );
      expect(phases, isNot(contains(LiveClassroomTeacherPublishPhase.failed)));
    });
  });

  group('a connection the app makes anew', () {
    test('has a camera and a microphone that run', () async {
      final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
      final microphone = lesson.publishedTrack(lk.TrackType.AUDIO);

      await lesson.room.isGone();
      expect(lesson.transport.state.reconnectAttempt, 1);
      lesson.ladderPause.complete();
      await _settle();

      expect(camera.isDisposed, isTrue);
      expect(microphone.isDisposed, isTrue);
      lesson.expectOnAir(cameras: 1, microphones: 1);
      expect(
        lesson.published.phase,
        LiveClassroomTeacherPublishPhase.published,
      );
      expect(lesson.mediaIsBack, isTrue);
    });

    for (final missing in ['camera', 'microphone']) {
      test('is not called back if her $missing is not', () async {
        final camera = missing == 'camera';
        lesson.devices
          ..cameraIsBusy = camera
          ..microphoneIsBusy = !camera;

        await lesson.room.isGone();
        lesson.ladderPause.complete();
        await _settle();

        lesson.expectOnAir(
          cameras: camera ? 0 : 1,
          microphones: camera ? 1 : 0,
        );
        expect(lesson.mediaIsBack, isFalse);
      });
    }

    test('keeps the microphone muted and the camera off', () async {
      await lesson.controls.setMicrophoneMuted(true);
      await lesson.controls.setCameraEnabled(false);

      await lesson.room.isGone();
      lesson.ladderPause.complete();
      await _settle();

      lesson.expectOnAir(cameras: 0, microphones: 1);
      expect(lesson.publishedTrack(lk.TrackType.AUDIO).muted, isTrue);
      expect(lesson.devices.camerasOpened, 1);
      expect(lesson.mediaIsBack, isTrue, reason: 'that is how she had it');
    });

    for (final cameraOn in [true, false]) {
      test('Retry restores the previous camera state with the camera '
          '${cameraOn ? 'on' : 'off'}', () async {
        if (!cameraOn) await lesson.controls.setCameraEnabled(false);
        lesson.room.unreachable = true;
        await lesson.room.isGone();
        lesson.ladderPause.complete();
        await _settle();
        expect(
          lesson.transport.state.phase,
          LiveClassroomTransportPhase.failed,
        );

        lesson.room.unreachable = false;
        await lesson.start();
        await _settle();

        lesson.expectOnAir(cameras: cameraOn ? 1 : 0, microphones: 1);
        expect(
          lesson.published.phase,
          LiveClassroomTeacherPublishPhase.published,
        );
      });
    }
  });

  test('the apps hide a camera by disabling it', () async {
    final camera = lesson.publishedTrack(lk.TrackType.VIDEO);
    expect(camera.mediaStreamTrack.enabled, isTrue);

    const LiveKitLocalMediaCaptureDriver().blackOutCamera(
      camera as lk.LocalVideoTrack,
    );

    expect(camera.mediaStreamTrack.enabled, isFalse);
  });

  test(
    'a publication that failed is tried again with tracks that run',
    () async {
      lesson.room.engine.failNext = true;

      await lesson.controls.switchMicrophone();
      await _settle();

      lesson.expectOnAir(cameras: 1, microphones: 1);
    },
  );
}
