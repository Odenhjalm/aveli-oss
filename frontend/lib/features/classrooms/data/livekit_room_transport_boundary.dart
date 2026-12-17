import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;
// ignore: implementation_imports
import 'package:livekit_client/src/internal/events.dart'
    // ignore: invalid_use_of_internal_member
    show AudioPlaybackFailed;

import 'package:aveli/features/classrooms/data/live_classroom_learner_subscribe_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';

enum LiveClassroomTransportRoomEvent {
  reconnecting,
  reconnected,
  disconnected,

  displaced,
}

const liveClassroomRoomOptions = livekit.RoomOptions();

final class LiveClassroomTransportConnectRequest {
  const LiveClassroomTransportConnectRequest({
    required this.endpoint,
    required this.authorization,
  });

  final String endpoint;
  final String authorization;
}

abstract interface class LiveClassroomTransportRoomBoundary {
  Stream<LiveClassroomTransportRoomEvent> get events;

  Future<void> connect(LiveClassroomTransportConnectRequest request);

  Future<void> disconnect();

  Future<void> dispose();
}

typedef LiveClassroomTransportRoomBoundaryFactory =
    LiveClassroomTransportRoomBoundary Function();

typedef LiveKitRoomFactory = livekit.Room Function();

livekit.Room _newLiveClassroomRoom() =>
    livekit.Room(roomOptions: liveClassroomRoomOptions);

final class LiveKitRoomTransportBoundary
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomTeacherPublishRoomBoundary<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        >,
        LiveClassroomTeacherVideoBindingBoundary<livekit.LocalVideoTrack>,
        LiveClassroomTeacherPublicationPresenceBoundary,
        LiveClassroomLearnerSubscribeRoomBoundary<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        > {
  LiveKitRoomTransportBoundary({
    livekit.Room? room,
    LiveKitRoomFactory? roomFactory,
  }) : _roomFactory = roomFactory ?? _newLiveClassroomRoom,
       _room = room ?? (roomFactory ?? _newLiveClassroomRoom)();

  final LiveKitRoomFactory _roomFactory;

  livekit.Room _room;

  bool _connectInFlight = false;

  bool _roomRetired = false;

  @visibleForTesting
  livekit.RoomOptions get roomOptionsForTest => _room.roomOptions;
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  final StreamController<
    LiveClassroomLearnerSubscribeBoundaryEvent<
      livekit.RemoteVideoTrack,
      livekit.RemoteAudioTrack
    >
  >
  _learnerEvents =
      StreamController<
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >
      >.broadcast();
  final Map<String, livekit.LocalTrackPublication<livekit.LocalVideoTrack>>
  _videoPublications = {};
  final Map<String, livekit.LocalTrackPublication<livekit.LocalAudioTrack>>
  _audioPublications = {};

  final Set<livekit.LocalTrack> _takenBackTracks = Set.identity();
  livekit.EventsListener<livekit.RoomEvent>? _listener;
  bool _disposed = false;
  bool _disposeRequested = false;
  Future<void>? _disposeOperation;
  final Set<livekit.LocalVideoTrack> _publishingVideoTracks = {};
  bool _learnerSubscriptionActive = false;

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Stream<
    LiveClassroomLearnerSubscribeBoundaryEvent<
      livekit.RemoteVideoTrack,
      livekit.RemoteAudioTrack
    >
  >
  get learnerEvents => _learnerEvents.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {
    if (_roomRetired && !_disposed && !_disposeRequested) {
      _room = _roomFactory();
      _roomRetired = false;
    }
    _takenBackTracks.clear();
    _attachListener();
    final room = _room;
    _connectInFlight = true;
    try {
      await room.connect(
        request.endpoint,
        request.authorization,
        connectOptions: const livekit.ConnectOptions(autoSubscribe: false),
        fastConnectOptions: livekit.FastConnectOptions(),
      );
    } catch (_) {
      if (identical(room, _room) && !_disposed && !_disposeRequested) {
        _retireRoom();
      }
      rethrow;
    } finally {
      _connectInFlight = false;
    }
  }

  @override
  Future<void> disconnect() {
    if (_roomRetired) return Future<void>.value();
    return _room.disconnect();
  }

  void _retireRoom() {
    final room = _room;
    final listener = _listener;
    _listener = null;
    _roomRetired = true;
    _videoPublications.clear();
    _audioPublications.clear();
    unawaited(_closeRetiredRoom(room, listener));
  }

  Future<void> _closeRetiredRoom(
    livekit.Room room,
    livekit.EventsListener<livekit.RoomEvent>? listener,
  ) async {
    try {
      await listener?.dispose();
    } catch (_) {
    }
    try {
      await room.disconnect();
    } catch (_) {
    }
    try {
      await room.dispose();
    } catch (_) {
    }
  }

  @override
  Future<LiveClassroomPublishedTrack> publishProcessedVideoTrack(
    livekit.LocalVideoTrack track,
  ) async {
    if (_disposed || _disposeRequested || track.isDisposed) {
      throw const LiveKitVideoTrackBindingFailure('track_disposed');
    }
    final participant = _room.localParticipant;
    if (participant == null) {
      throw StateError('live_classroom_teacher_publish.room_not_connected');
    }
    if (!_publishingVideoTracks.add(track)) {
      throw const LiveKitVideoTrackBindingFailure('publication_pending');
    }
    try {
      return await LiveKitVideoTrackBinding.forTrack(
        track,
      ).withPublicationLease(() async {
        final publication = await participant.publishVideoTrack(track);
        _videoPublications[publication.sid] = publication;
        if (_disposeRequested) {
          await participant.removePublishedTrack(publication.sid);
          _videoPublications.remove(publication.sid);
          throw const LiveKitVideoTrackBindingFailure('boundary_disposed');
        }
        return LiveClassroomPublishedTrack(publicationId: publication.sid);
      });
    } finally {
      _publishingVideoTracks.remove(track);
    }
  }

  @override
  Future<void> syncPublishedVideoTrack(
    String publicationId,
    livekit.LocalVideoTrack track,
  ) async {
    final publication = _videoPublications[publicationId];
    if (_disposed ||
        _disposeRequested ||
        publication == null ||
        publication.isDisposed ||
        !identical(publication.track, track)) {
      throw const LiveKitVideoTrackBindingFailure('publication_not_current');
    }
    await LiveKitVideoTrackBinding.forTrack(track).bind(
      track.mediaStreamTrack,
      isCurrent: () =>
          !_disposed &&
          !_disposeRequested &&
          identical(_videoPublications[publicationId], publication) &&
          !publication.isDisposed,
    );
  }

  @override
  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(
    livekit.LocalAudioTrack track,
  ) async {
    final participant = _room.localParticipant;
    if (participant == null) {
      throw StateError('live_classroom_teacher_publish.room_not_connected');
    }
    final publication = await participant.publishAudioTrack(track);
    _audioPublications[publication.sid] = publication;
    return LiveClassroomPublishedTrack(publicationId: publication.sid);
  }

  @override
  Future<void> unpublishVideoTrack(String publicationId) async {
    final normalized = publicationId.trim();
    if (normalized.isEmpty) return;
    final track = _videoPublications[normalized]?.track;
    if (track != null) {
      final binding = LiveKitVideoTrackBinding.forTrack(track);
      await binding.settled;
      await binding.withPublicationLease(() => _takeBack(track));
    } else {
      await _room.localParticipant?.removePublishedTrack(normalized);
    }
    _videoPublications.remove(normalized);
  }

  @override
  Future<void> unpublishMicrophoneTrack(String publicationId) async {
    final normalized = publicationId.trim();
    if (normalized.isEmpty) return;
    final track = _audioPublications[normalized]?.track;
    if (track != null) {
      await _takeBack(track);
    } else {
      await _room.localParticipant?.removePublishedTrack(normalized);
    }
    _audioPublications.remove(normalized);
  }

  @override
  bool isPublished(String publicationId) {
    final publication =
        _videoPublications[publicationId] ?? _audioPublications[publicationId];
    return _publicationOf(publication?.track) != null;
  }

  livekit.LocalTrackPublication? _publicationOf(livekit.LocalTrack? track) {
    final participant = _room.localParticipant;
    if (track == null || participant == null) return null;
    for (final publication in participant.trackPublications.values) {
      if (identical(publication.track, track)) return publication;
    }
    return null;
  }

  Future<void> _takeBack(livekit.LocalTrack track) async {
    final publication = _publicationOf(track);
    if (publication != null) {
      await _room.localParticipant?.removePublishedTrack(publication.sid);
      return;
    }
    _takenBackTracks.add(track);
    if (!track.isDisposed) await track.dispose();
  }

  @override
  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  }) async {
    final publication = _audioPublications[publicationId.trim()];
    if (publication == null) return;
    if (muted) {
      await publication.mute(stopOnMute: false);
    } else {
      await publication.unmute(stopOnMute: false);
    }
  }

  @override
  Future<void> beginLearnerSubscription() async {
    if (_disposed) return;
    _learnerSubscriptionActive = true;
    _attachListener();
    await _subscribePresentParticipants();
  }

  Future<void> _subscribePresentParticipants() async {
    for (final participant in _room.remoteParticipants.values.toList()) {
      if (!_learnerSubscriptionActive) return;
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.participantConnected(participantId: participant.identity),
      );
      await _subscribeParticipantTracks(participant);
    }
  }

  @override
  Future<void> startRemoteAudioPlayback() => _room.startAudio();

  @override
  Future<void> endLearnerSubscription() async {
    _learnerSubscriptionActive = false;
    for (final participant in _room.remoteParticipants.values.toList()) {
      for (final publication in participant.trackPublications.values.toList()) {
        if (_isTeacherMediaPublication(publication)) {
          await publication.unsubscribe();
        }
      }
    }
  }

  @override
  Future<void> dispose() {
    if (_disposed) return Future<void>.value();
    final pending = _disposeOperation;
    if (pending != null) return pending;
    _disposeRequested = true;
    final operation = _disposeRoom();
    _disposeOperation = operation;
    return operation.whenComplete(() => _disposeOperation = null);
  }

  Future<void> _disposeRoom() async {
    _learnerSubscriptionActive = false;
    for (final track in _publishingVideoTracks.toList()) {
      await LiveKitVideoTrackBinding.forTrack(track).settled;
    }
    final tracks = _videoPublications.values
        .map((publication) => publication.track)
        .whereType<livekit.LocalVideoTrack>()
        .toSet()
        .toList();
    Future<void> disposeWithLeases(int index) async {
      if (index == tracks.length) {
        await _room.dispose();
        return;
      }
      final owner = LiveKitVideoTrackBinding.forTrack(tracks[index]);
      await owner.settled;
      await owner.withPublicationLease(() => disposeWithLeases(index + 1));
    }

    await disposeWithLeases(0);
    _videoPublications.clear();
    _audioPublications.clear();
    await _listener?.dispose();
    await _events.close();
    await _learnerEvents.close();
    _disposed = true;
  }

  void _attachListener() {
    if (_listener != null) return;
    final listener = _room.createListener();
    _listener = listener;
    listener.listen((event) {
      if (_disposed || _events.isClosed) return;
      if (!identical(listener, _listener)) return;
      if (event is livekit.RoomDisconnectedEvent && _connectInFlight) {
        return;
      }
      if (event is livekit.RoomReconnectingEvent) {
        _events.add(LiveClassroomTransportRoomEvent.reconnecting);
        return;
      }
      if (event is livekit.LocalTrackPublishedEvent) {
        final publication = event.publication;
        if (_takenBackTracks.remove(publication.track)) {
          unawaited(
            event.participant
                .removePublishedTrack(publication.sid)
                .catchError((_) {}),
          );
        }
        return;
      }
      if (event is livekit.RoomReconnectedEvent) {
        _events.add(LiveClassroomTransportRoomEvent.reconnected);
        if (_learnerSubscriptionActive) {
          unawaited(_subscribePresentParticipants().catchError((_) {}));
        }
        return;
      }
      if (event is livekit.RoomDisconnectedEvent) {
        _events.add(
          event.reason == livekit.DisconnectReason.duplicateIdentity
              ? LiveClassroomTransportRoomEvent.displaced
              : LiveClassroomTransportRoomEvent.disconnected,
        );
        return;
      }
      try {
        _handleLearnerRoomEvent(event);
      } catch (error, stackTrace) {
        if (!_disposed && !_learnerEvents.isClosed) {
          _learnerEvents.addError(error, stackTrace);
        }
      }
    });
  }

  void _handleLearnerRoomEvent(livekit.RoomEvent event) {
    if (!_learnerSubscriptionActive || _disposed || _learnerEvents.isClosed) {
      return;
    }
    if (event is livekit.AudioPlaybackStatusChanged) {
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.audioPlaybackStatusChanged(canPlayback: event.isPlaying),
      );
      return;
    }
    if (event is livekit.ParticipantConnectedEvent) {
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.participantConnected(participantId: event.participant.identity),
      );
      unawaited(
        _subscribeParticipantTracks(event.participant).catchError((_) {}),
      );
      return;
    }
    if (event is livekit.ParticipantDisconnectedEvent) {
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.participantDisconnected(participantId: event.participant.identity),
      );
      return;
    }
    if (event is livekit.TrackPublishedEvent) {
      unawaited(_subscribePublication(event.publication).catchError((_) {}));
      return;
    }
    if (event is livekit.TrackUnpublishedEvent) {
      _emitRemoteTrackRemoval(
        participantId: event.participant.identity,
        publication: event.publication,
      );
      return;
    }
    if (event is livekit.TrackSubscribedEvent) {
      _emitRemoteTrackSubscribed(event);
      return;
    }
    if (event is livekit.TrackUnsubscribedEvent) {
      _emitRemoteTrackRemoval(
        participantId: event.participant.identity,
        publication: event.publication,
      );
      return;
    }
    if (event is livekit.TrackMutedEvent) {
      _emitRemoteTrackMute(
        participant: event.participant,
        publication: event.publication,
        muted: true,
      );
      return;
    }
    if (event is livekit.TrackUnmutedEvent) {
      _emitRemoteTrackMute(
        participant: event.participant,
        publication: event.publication,
        muted: false,
      );
    }
  }

  Future<void> _subscribeParticipantTracks(
    livekit.RemoteParticipant participant,
  ) async {
    for (final publication in participant.trackPublications.values.toList()) {
      await _subscribePublication(publication);
    }
  }

  Future<void> _subscribePublication(
    livekit.RemoteTrackPublication publication,
  ) async {
    if (!_learnerSubscriptionActive ||
        !_isTeacherMediaPublication(publication)) {
      return;
    }
    await publication.subscribe();
  }

  void _emitRemoteTrackSubscribed(livekit.TrackSubscribedEvent event) {
    if (!_isTeacherMediaPublication(event.publication)) return;
    final trackId = _trackId(event.track, event.publication.sid);
    final participantId = event.participant.identity;
    if (event.track is livekit.RemoteVideoTrack) {
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.videoSubscribed(
          track: LiveClassroomRemoteTrackSnapshot<livekit.RemoteVideoTrack>(
            participantId: participantId,
            publicationId: event.publication.sid,
            trackId: trackId,
            track: event.track as livekit.RemoteVideoTrack,
            muted: event.publication.muted || event.track.muted,
          ),
        ),
      );
      return;
    }
    if (event.track is livekit.RemoteAudioTrack) {
      _reportRefusedPlayback(event.track);
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.audioSubscribed(
          track: LiveClassroomRemoteTrackSnapshot<livekit.RemoteAudioTrack>(
            participantId: participantId,
            publicationId: event.publication.sid,
            trackId: trackId,
            track: event.track as livekit.RemoteAudioTrack,
            muted: event.publication.muted || event.track.muted,
          ),
        ),
      );
    }
  }

  void _reportRefusedPlayback(livekit.Track track) {
    // ignore: invalid_use_of_internal_member
    track.events.on<AudioPlaybackFailed>((_) {
      if (!_learnerSubscriptionActive) return;
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.audioPlaybackStatusChanged(canPlayback: false),
      );
    });
  }

  void _emitRemoteTrackRemoval({
    required String participantId,
    required livekit.RemoteTrackPublication publication,
  }) {
    final kind = _remoteTrackKind(publication);
    if (kind == null) return;
    _emitLearnerEvent(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >.trackUnsubscribed(
        participantId: participantId,
        publicationId: publication.sid,
        kind: kind,
      ),
    );
  }

  void _emitRemoteTrackMute({
    required livekit.Participant participant,
    required livekit.TrackPublication publication,
    required bool muted,
  }) {
    if (participant is! livekit.RemoteParticipant ||
        publication is! livekit.RemoteTrackPublication) {
      return;
    }
    final kind = _remoteTrackKind(publication);
    if (kind == null) return;
    if (muted) {
      _emitLearnerEvent(
        LiveClassroomLearnerSubscribeBoundaryEvent<
          livekit.RemoteVideoTrack,
          livekit.RemoteAudioTrack
        >.trackMuted(
          participantId: participant.identity,
          publicationId: publication.sid,
          kind: kind,
        ),
      );
      return;
    }
    _emitLearnerEvent(
      LiveClassroomLearnerSubscribeBoundaryEvent<
        livekit.RemoteVideoTrack,
        livekit.RemoteAudioTrack
      >.trackUnmuted(
        participantId: participant.identity,
        publicationId: publication.sid,
        kind: kind,
      ),
    );
  }

  void _emitLearnerEvent(
    LiveClassroomLearnerSubscribeBoundaryEvent<
      livekit.RemoteVideoTrack,
      livekit.RemoteAudioTrack
    >
    event,
  ) {
    if (_disposed || _learnerEvents.isClosed) return;
    _learnerEvents.add(event);
  }

  bool _isTeacherMediaPublication(livekit.RemoteTrackPublication publication) {
    return _remoteTrackKind(publication) != null;
  }

  LiveClassroomRemoteTrackKind? _remoteTrackKind(
    livekit.RemoteTrackPublication publication,
  ) {
    if (publication.kind == livekit.TrackType.VIDEO &&
        publication.source == livekit.TrackSource.camera) {
      return LiveClassroomRemoteTrackKind.video;
    }
    if (publication.kind == livekit.TrackType.AUDIO &&
        publication.source == livekit.TrackSource.microphone) {
      return LiveClassroomRemoteTrackKind.audio;
    }
    return null;
  }

  String _trackId(livekit.Track track, String fallback) {
    final trackSid = track.sid?.trim();
    if (trackSid != null && trackSid.isNotEmpty) return trackSid;
    return fallback;
  }
}
