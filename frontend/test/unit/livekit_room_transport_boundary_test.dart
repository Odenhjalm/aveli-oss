import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:livekit_client/livekit_client.dart' as livekit;
// ignore_for_file: implementation_imports, invalid_use_of_internal_member
import 'package:livekit_client/src/core/engine.dart';
import 'package:livekit_client/src/core/signal_client.dart';
import 'package:livekit_client/src/internal/events.dart'
    show
        AudioPlaybackFailed,
        EngineFullRestartingEvent,
        EngineJoinResponseEvent,
        EngineRestartedEvent;
import 'package:livekit_client/src/proto/livekit_models.pb.dart' as pb;
import 'package:livekit_client/src/proto/livekit_rtc.pb.dart' as rpc;
import 'package:livekit_client/src/support/websocket.dart';

import 'package:aveli/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';


final class _ScriptedRoom extends livekit.Room {
  _ScriptedRoom({this.connectError})
    : super(roomOptions: liveClassroomRoomOptions);

  Object? connectError;
  final List<String> authorizations = [];
  int disconnectCalls = 0;

  Completer<void>? disconnectGate;

  void announce(livekit.DisconnectReason reason) {
    events.emit(livekit.RoomDisconnectedEvent(reason: reason));
  }

  @override
  Future<void> connect(
    String url,
    String token, {
    livekit.ConnectOptions? connectOptions,
    livekit.RoomOptions? roomOptions,
    livekit.FastConnectOptions? fastConnectOptions,
  }) async {
    authorizations.add(token);
    final error = connectError;
    if (error != null) {
      announce(livekit.DisconnectReason.joinFailure);
      throw error;
    }
  }

  @override
  Future<void> disconnect() async {
    disconnectCalls += 1;
    await disconnectGate?.future;
  }
}

final class _MediaTrack extends Fake implements rtc.MediaStreamTrack {
  _MediaTrack(this.id);

  @override
  final String id;

  @override
  String get kind => 'audio';

  @override
  bool enabled = true;

  @override
  Future<void> stop() async {}
}

final class _MediaStream extends Fake implements rtc.MediaStream {
  @override
  String get id => 'PA_teacher|TR_audio';
}

Future<livekit.RemoteAudioTrack> _subscribeTeacherAudio(
  livekit.Room room,
  String sid,
) async {
  final created = await livekit.RemoteParticipant.createFromInfo(
    room: room,
    info: pb.ParticipantInfo(
      sid: 'PA_teacher',
      identity: 'teacher-1',
      tracks: [
        pb.TrackInfo(
          sid: sid,
          type: pb.TrackType.AUDIO,
          source: pb.TrackSource.MICROPHONE,
        ),
      ],
    ),
  );
  addTearDown(created.participant.dispose);
  await created.participant.addSubscribedMediaTrack(
    _MediaTrack(sid),
    _MediaStream(),
    sid,
  );
  return created.newPublications.single.track! as livekit.RemoteAudioTrack;
}

final class _Socket extends LiveKitWebSocket {
  _Socket(this.sent);

  final List<rpc.SignalRequest> sent;

  @override
  void send(List<int> data) => sent.add(rpc.SignalRequest.fromBuffer(data));
}

final class _RealRoom {
  final List<rpc.SignalRequest> sent = [];
  late final SignalClient signal = SignalClient(
    (uri, {options, headers}) async => _Socket(sent),
  );
  late final livekit.Room room = livekit.Room(
    engine: Engine(
      connectOptions: const livekit.ConnectOptions(autoSubscribe: false),
      roomOptions: liveClassroomRoomOptions,
      signalClient: signal,
    ),
  );

  Future<void> join(List<String> teacherTracks) async {
    await signal.connect(
      'ws://provider.invalid',
      'token',
      connectOptions: const livekit.ConnectOptions(autoSubscribe: false),
      roomOptions: liveClassroomRoomOptions,
    );
    room.engine.events.emit(
      EngineJoinResponseEvent(
        response: rpc.JoinResponse(
          room: pb.Room(name: 'room', sid: 'RM_1'),
          participant: pb.ParticipantInfo(
            sid: 'PA_learner',
            identity: 'learner-1',
          ),
          otherParticipants: [
            pb.ParticipantInfo(
              sid: 'PA_teacher',
              identity: 'teacher-1',
              tracks: [
                for (final sid in teacherTracks)
                  sid.startsWith('TR_audio')
                      ? pb.TrackInfo(
                          sid: sid,
                          type: pb.TrackType.AUDIO,
                          source: pb.TrackSource.MICROPHONE,
                        )
                      : pb.TrackInfo(
                          sid: sid,
                          type: pb.TrackType.VIDEO,
                          source: pb.TrackSource.CAMERA,
                        ),
              ],
            ),
          ],
        ),
      ),
    );
    await _settle();
  }

  Future<void> restart(List<String> teacherTracks) async {
    room.engine.events.emit(const EngineFullRestartingEvent());
    await _settle();
    await join(teacherTracks);
    room.engine.events.emit(const EngineRestartedEvent());
    await _settle();
  }

  List<String> takeSubscribed() {
    final sids = [
      for (final request in sent)
        if (request.hasSubscription() && request.subscription.subscribe)
          ...request.subscription.trackSids,
    ];
    sent.clear();
    return sids;
  }
}

LiveClassroomTransportConnectRequest _request(String authorization) {
  return LiveClassroomTransportConnectRequest(
    endpoint: 'wss://provider.invalid',
    authorization: authorization,
  );
}

Future<void> _settle() async {
  for (var turn = 0; turn < 10; turn += 1) {
    await Future<void>.delayed(Duration.zero);
  }
}

void main() {
  late List<_ScriptedRoom> rooms;
  late List<Object?> nextConnectErrors;

  LiveKitRoomTransportBoundary boundaryUnderTest() {
    return LiveKitRoomTransportBoundary(
      roomFactory: () {
        final room = _ScriptedRoom(
          connectError: nextConnectErrors.isEmpty
              ? null
              : nextConnectErrors.removeAt(0),
        );
        rooms.add(room);
        return room;
      },
    );
  }

  setUp(() {
    rooms = [];
    nextConnectErrors = [];
  });

  test('a failed connect reports through its error only', () async {
    nextConnectErrors = [StateError('join timed out')];
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);
    final seen = <LiveClassroomTransportRoomEvent>[];
    final subscription = boundary.events.listen(seen.add);
    addTearDown(subscription.cancel);

    await expectLater(
      boundary.connect(_request('first')),
      throwsA(isA<StateError>()),
    );
    rooms.single.announce(livekit.DisconnectReason.disconnected);
    await _settle();

    expect(seen, isEmpty);
  });

  test('disconnect after a failed connect does not wait for the SDK', () async {
    nextConnectErrors = [StateError('join timed out')];
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);
    final stall = Completer<void>();
    addTearDown(() {
      if (!stall.isCompleted) stall.complete();
    });

    await expectLater(
      boundary.connect(_request('first')),
      throwsA(isA<StateError>()),
    );
    rooms.single.disconnectGate = stall;

    await boundary.disconnect().timeout(const Duration(milliseconds: 200));
  });

  test('a failed room is closed and the next connect gets a new one', () async {
    nextConnectErrors = [StateError('join timed out')];
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);

    await expectLater(
      boundary.connect(_request('first')),
      throwsA(isA<StateError>()),
    );
    await _settle();

    final failed = rooms.single;
    expect(failed.disconnectCalls, 1);
    expect(failed.isDisposed, isTrue);

    await boundary.connect(_request('second'));

    expect(rooms, hasLength(2));
    expect(rooms.first.authorizations, ['first']);
    expect(rooms.last.authorizations, ['second']);
    expect(rooms.last.isDisposed, isFalse);
  });

  test('every failed attempt is retired, not only the first', () async {
    nextConnectErrors = [StateError('one'), StateError('two')];
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);

    for (final authorization in ['a', 'b']) {
      await expectLater(
        boundary.connect(_request(authorization)),
        throwsA(isA<StateError>()),
      );
    }
    await boundary.connect(_request('c'));
    await _settle();

    expect(rooms, hasLength(3));
    expect(rooms[0].isDisposed, isTrue);
    expect(rooms[1].isDisposed, isTrue);
    expect(rooms[2].authorizations, ['c']);
    expect(rooms[2].isDisposed, isFalse);
  });

  test(
    'a retired room cannot speak for the connection that replaced it',
    () async {
      nextConnectErrors = [StateError('join timed out')];
      final boundary = boundaryUnderTest();
      addTearDown(boundary.dispose);
      final seen = <LiveClassroomTransportRoomEvent>[];
      final subscription = boundary.events.listen(seen.add);
      addTearDown(subscription.cancel);

      await expectLater(
        boundary.connect(_request('first')),
        throwsA(isA<StateError>()),
      );
      final failed = rooms.single;
      final stall = Completer<void>();
      failed.disconnectGate = stall;
      await boundary.connect(_request('second'));

      failed.announce(livekit.DisconnectReason.disconnected);
      await _settle();
      expect(seen, isEmpty);

      stall.complete();
    },
  );

  test(
    'a connected room is kept and its loss is a transport disconnect',
    () async {
      final boundary = boundaryUnderTest();
      addTearDown(boundary.dispose);
      final seen = <LiveClassroomTransportRoomEvent>[];
      final subscription = boundary.events.listen(seen.add);
      addTearDown(subscription.cancel);

      await boundary.connect(_request('first'));
      rooms.single.announce(livekit.DisconnectReason.disconnected);
      await _settle();
      expect(seen, [LiveClassroomTransportRoomEvent.disconnected]);

      rooms.single.announce(livekit.DisconnectReason.duplicateIdentity);
      await _settle();
      expect(seen.last, LiveClassroomTransportRoomEvent.displaced);

      await boundary.disconnect();
      await boundary.connect(_request('second'));

      expect(rooms, hasLength(1));
      expect(rooms.single.disconnectCalls, 1);
      expect(rooms.single.authorizations, ['first', 'second']);
    },
  );

  group('after the SDK has restarted the whole connection', () {
    late _RealRoom provider;
    late LiveKitRoomTransportBoundary boundary;
    late List<String> teacherPresence;

    setUp(() {
      provider = _RealRoom();
      boundary = LiveKitRoomTransportBoundary(room: provider.room);
      teacherPresence = [];
      final subscription = boundary.learnerEvents.listen((event) {
        switch (event.type) {
          case LiveClassroomLearnerSubscribeBoundaryEventType
              .participantConnected:
            teacherPresence.add('here ${event.participantId}');
          case LiveClassroomLearnerSubscribeBoundaryEventType
              .participantDisconnected:
            teacherPresence.add('gone ${event.participantId}');
          default:
        }
      });
      addTearDown(subscription.cancel);
      addTearDown(provider.room.events.dispose);
    });

    test('the learner asks for the teacher again', () async {
      await provider.join(['TR_audio1', 'TR_video1']);
      await boundary.beginLearnerSubscription();
      await _settle();
      expect(provider.takeSubscribed(), ['TR_audio1', 'TR_video1']);
      expect(teacherPresence, ['here teacher-1']);

      await provider.restart(['TR_audio2', 'TR_video2']);

      expect(provider.takeSubscribed(), ['TR_audio2', 'TR_video2']);
      expect(teacherPresence, [
        'here teacher-1',
        'gone teacher-1',
        'here teacher-1',
      ]);

      await provider.restart(['TR_audio3', 'TR_video3']);
      expect(provider.takeSubscribed(), ['TR_audio3', 'TR_video3']);
    });

    test('one who is not subscribed asks for nothing', () async {
      await provider.join(['TR_audio1']);
      await boundary.beginLearnerSubscription();
      await boundary.endLearnerSubscription();
      await _settle();
      provider.takeSubscribed();
      teacherPresence.clear();

      await provider.restart(['TR_audio2']);

      expect(provider.takeSubscribed(), isEmpty);
      expect(teacherPresence, isEmpty);
    });
  });

  test('every refused sound is reported, not only the first', () async {
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);
    final reports = <String>[];
    final subscription = boundary.learnerEvents.listen((event) {
      switch (event.type) {
        case LiveClassroomLearnerSubscribeBoundaryEventType.trackSubscribed:
          reports.add('subscribed ${event.publicationId}');
        case LiveClassroomLearnerSubscribeBoundaryEventType
            .audioPlaybackStatusChanged:
          reports.add(event.canPlaybackAudio! ? 'plays' : 'refused');
        default:
      }
    });
    addTearDown(subscription.cancel);
    await boundary.connect(_request('first'));
    await boundary.beginLearnerSubscription();

    for (final sid in ['TR_first', 'TR_second']) {
      final track = await _subscribeTeacherAudio(rooms.single, sid);
      track.events.emit(AudioPlaybackFailed(track: track));
      await _settle();
    }
    await _subscribeTeacherAudio(rooms.single, 'TR_third');
    await _settle();

    final first = reports.indexOf('subscribed TR_first');
    final second = reports.indexOf('subscribed TR_second');
    final third = reports.indexOf('subscribed TR_third');
    expect(first, 0);
    expect(reports.sublist(first + 1, second).toSet(), {'refused'});
    expect(reports.sublist(second + 1, third).toSet(), {'refused'});
    expect(reports.sublist(third + 1), isEmpty);
  });

  test('a refusal after the learner has left is not reported', () async {
    final boundary = boundaryUnderTest();
    addTearDown(boundary.dispose);
    await boundary.connect(_request('first'));
    await boundary.beginLearnerSubscription();
    final track = await _subscribeTeacherAudio(rooms.single, 'TR_first');
    await _settle();
    await boundary.endLearnerSubscription();

    final types = <LiveClassroomLearnerSubscribeBoundaryEventType>[];
    final subscription = boundary.learnerEvents.listen((e) => types.add(e.type));
    addTearDown(subscription.cancel);
    track.events.emit(AudioPlaybackFailed(track: track));
    await _settle();

    expect(
      types,
      isNot(
        contains(
          LiveClassroomLearnerSubscribeBoundaryEventType
              .audioPlaybackStatusChanged,
        ),
      ),
    );
  });

  test('the default room is still built with the ratified options', () {
    final boundary = LiveKitRoomTransportBoundary();
    addTearDown(boundary.dispose);

    expect(
      boundary.roomOptionsForTest.stopLocalTrackOnUnpublish,
      liveClassroomRoomOptions.stopLocalTrackOnUnpublish,
    );
  });
}
