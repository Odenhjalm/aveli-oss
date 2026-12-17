import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:flutter_webrtc/src/native/rtc_rtp_sender_impl.dart';
import 'package:livekit_client/src/track/local/video.dart'
    show SimulcastTrackInfo;
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';

import '../integration/live_classroom_effect_publication_ownership_test.dart'
    as f;

Matcher reason(String value) => isA<LiveKitVideoTrackBindingFailure>().having(
  (failure) => failure.reason,
  'reason',
  value,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    f.calls.clear();
    f.captures = 0;
    f.failSender = null;
    f.senderBarrier = null;
    f.replaceCalls = 0;
    f.failReplaceCalls.clear();
    f.onReplace = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('FlutterWebRTC.Method'),
          f.nativeBoundary,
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
    'bind awaits primary and actual exposed backup before completion',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final target = f.OutputTrack('target');
      final backup = RTCRtpSenderNative(
        'backup',
        previous,
        f.Dtmf(),
        rtc.RTCRtpParameters(),
        false,
        'fixture-peer',
      );
      track.simulcastCodecs['h264'] = SimulcastTrackInfo(
        codec: 'h264',
        mediaStreamTrack: previous,
        sender: backup,
      );
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      f.senderBarrier = Completer<void>();
      bool done = false;
      final operation = owner.bind(target).then((_) => done = true);
      await Future<void>.delayed(Duration.zero);
      expect(done, isFalse);
      expect(backup.track, same(previous));
      f.senderBarrier!.complete();
      await operation;
      f.senderBarrier = null;
      expect(track.sender!.track, same(target));
      expect(backup.track, same(target));
      expect(track.simulcastCodecs['h264']!.mediaStreamTrack, same(target));
      expect(f.replaceCalls, 2);
      await owner.bind(previous);
      await rig.close();
    },
  );
  test(
    'partial rejection compensates every attempted sender before next bind',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final target = f.OutputTrack('target');
      final backup = RTCRtpSenderNative(
        'backup',
        previous,
        f.Dtmf(),
        rtc.RTCRtpParameters(),
        false,
        'fixture-peer',
      );
      track.simulcastCodecs['h264'] = SimulcastTrackInfo(
        codec: 'h264',
        mediaStreamTrack: previous,
        sender: backup,
      );
      f.failReplaceCalls.add(2);
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      await expectLater(
        owner.bind(target),
        throwsA(reason('binding_rejected')),
      );
      expect(track.sender!.track, same(previous));
      expect(backup.track, same(previous));
      expect(f.replaceCalls, 4);
      f.failReplaceCalls.clear();
      await owner.bind(target);
      expect(backup.track, same(target));
      await owner.bind(previous);
      await rig.close();
    },
  );
  test(
    'rollback rejection remains explicit and reachable for a later raw bind',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final backup = RTCRtpSenderNative(
        'backup',
        previous,
        f.Dtmf(),
        rtc.RTCRtpParameters(),
        false,
        'fixture-peer',
      );
      track.simulcastCodecs['h264'] = SimulcastTrackInfo(
        codec: 'h264',
        mediaStreamTrack: previous,
        sender: backup,
      );
      f.failReplaceCalls.addAll([2, 4]);
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      final target = f.OutputTrack('target');
      await expectLater(
        owner.bind(target),
        throwsA(reason('binding_rollback_failed')),
      );
      expect(track.sender!.track, same(target));
      expect(backup.track, same(previous));
      expect(target.stops, 0);
      f.failReplaceCalls.clear();
      await owner.bind(previous);
      expect(track.sender!.track, same(previous));
      await rig.close();
    },
  );
  test('deadline retains writer until late settlement and rollback', () async {
    final rig = f.Rig();
    await rig.start();
    final track = rig.session.state.cameraTrack!.rawTrack;
    final previous = track.mediaStreamTrack;
    final owner = LiveKitVideoTrackBinding.forTrack(track);
    f.senderBarrier = Completer<void>();
    final target = f.OutputTrack('target');
    await expectLater(
      owner.bind(target, deadline: const Duration(milliseconds: 10)),
      throwsA(reason('binding_timeout')),
    );
    expect(owner.hasPendingOperation, isTrue);
    await expectLater(owner.bind(previous), throwsA(reason('binding_pending')));
    expect(target.stops, 0);
    f.senderBarrier!.complete();
    await owner.settled;
    f.senderBarrier = null;
    expect(owner.hasPendingOperation, isFalse);
    expect(track.sender!.track, same(previous));
    expect(f.replaceCalls, 2);
    await owner.bind(target);
    await owner.bind(previous);
    await rig.close();
  });
  test(
    'scope cancellation during sender await rolls back without success',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      f.senderBarrier = Completer<void>();
      var current = true;
      final result = expectLater(
        owner.bind(f.OutputTrack('target'), isCurrent: () => current),
        throwsA(reason('binding_superseded')),
      );
      await Future<void>.delayed(Duration.zero);
      current = false;
      f.senderBarrier!.complete();
      await result;
      f.senderBarrier = null;
      expect(track.sender!.track, same(previous));
      expect(track.isDisposed, isFalse);
      await rig.close();
    },
  );
  test(
    'backup pending addTransceiver rejects release and later retries safely',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final info = SimulcastTrackInfo(
        codec: 'h264',
        mediaStreamTrack: previous,
      );
      track.simulcastCodecs['h264'] = info;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      final target = f.OutputTrack('target');
      await expectLater(
        owner.bind(target),
        throwsA(reason('sender_not_settled')),
      );
      expect(f.replaceCalls, 0);
      info.sender = RTCRtpSenderNative(
        'backup',
        previous,
        f.Dtmf(),
        rtc.RTCRtpParameters(),
        false,
        'fixture-peer',
      );
      await owner.bind(target);
      expect(info.sender!.track, same(target));
      await owner.bind(previous);
      await rig.close();
    },
  );
  test(
    'backup exposed during primary await is included before success',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final target = f.OutputTrack('target');
      final backup = RTCRtpSenderNative(
        'backup',
        previous,
        f.Dtmf(),
        rtc.RTCRtpParameters(),
        false,
        'fixture-peer',
      );
      f.onReplace = (_) {
        f.onReplace = null;
        track.simulcastCodecs['h264'] = SimulcastTrackInfo(
          codec: 'h264',
          mediaStreamTrack: previous,
          sender: backup,
        );
      };
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      await owner.bind(target);
      expect(backup.track, same(target));
      expect(f.replaceCalls, 2);
      await owner.bind(previous);
      await rig.close();
    },
  );
  test(
    'production capture teardown waits actual pending replacement settlement',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      f.senderBarrier = Completer<void>();
      await expectLater(
        owner.bind(
          f.OutputTrack('target'),
          deadline: const Duration(milliseconds: 10),
        ),
        throwsA(reason('binding_timeout')),
      );
      bool disposed = false;
      final closing = const LiveKitLocalMediaCaptureDriver()
          .disposeCameraTrack(track)
          .then((_) => disposed = true);
      await Future<void>.delayed(Duration.zero);
      expect(disposed, isFalse);
      expect(track.isDisposed, isFalse);
      f.senderBarrier!.complete();
      await closing;
      f.senderBarrier = null;
      expect(track.isDisposed, isTrue);
      await rig.close();
    },
  );
  test(
    'release callback keeps publication excluded until real cleanup settles',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      final releasing = Completer<void>();
      var entered = false;
      final operation = owner.bind(
        track.mediaStreamTrack,
        onAccepted: () async {
          entered = true;
          await releasing.future;
        },
      );
      await Future<void>.delayed(Duration.zero);
      expect(entered, isTrue);
      await expectLater(
        owner.withPublicationLease(() async {}),
        throwsA(reason('binding_pending')),
      );
      releasing.complete();
      await operation;
      expect(owner.hasPendingOperation, isFalse);
      await rig.close();
    },
  );
  test(
    'release failure keeps caller lease reachable and permits explicit retry',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      final output = f.OutputTrack('old');
      var releases = 0;
      Future<void> release() async {
        releases++;
        if (releases == 1) throw StateError('destroy_failed');
        await output.stop();
      }

      await expectLater(
        owner.bind(track.mediaStreamTrack, onAccepted: release),
        throwsStateError,
      );
      expect(output.stops, 0);
      await owner.bind(track.mediaStreamTrack, onAccepted: release);
      expect(output.stops, 1);
      expect(releases, 2);
      await rig.close();
    },
  );
  test(
    'new writer remains excluded while rollback itself is waiting',
    () async {
      final rig = f.Rig();
      await rig.start();
      final track = rig.session.state.cameraTrack!.rawTrack;
      final previous = track.mediaStreamTrack;
      final owner = LiveKitVideoTrackBinding.forTrack(track);
      var current = true;
      final rollback = Completer<void>();
      f.onReplace = (_) {
        if (f.replaceCalls == 1) {
          current = false;
        } else if (f.replaceCalls == 2) {
          f.senderBarrier = rollback;
        }
      };
      final operation = expectLater(
        owner.bind(f.OutputTrack('target'), isCurrent: () => current),
        throwsA(reason('binding_superseded')),
      );
      for (var i = 0; i < 20 && f.replaceCalls < 2; i++) {
        await Future<void>.delayed(Duration.zero);
      }
      expect(f.replaceCalls, 2);
      expect(owner.hasPendingOperation, isTrue);
      await expectLater(
        owner.bind(previous),
        throwsA(reason('binding_pending')),
      );
      rollback.complete();
      await operation;
      f.senderBarrier = null;
      f.onReplace = null;
      expect(track.sender!.track, same(previous));
      await rig.close();
    },
  );
}
