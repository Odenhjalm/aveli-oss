enum LiveClassroomRemoteTrackKind { video, audio }

enum LiveClassroomLearnerSubscribeBoundaryEventType {
  participantConnected,
  participantDisconnected,
  trackSubscribed,
  trackUnsubscribed,
  trackMuted,
  trackUnmuted,

  audioPlaybackStatusChanged,
}

final class LiveClassroomRemoteTrackSnapshot<Track extends Object> {
  const LiveClassroomRemoteTrackSnapshot({
    required this.participantId,
    required this.publicationId,
    required this.trackId,
    required this.track,
    required this.muted,
  });

  final String participantId;
  final String publicationId;
  final String trackId;
  final Track track;
  final bool muted;

  LiveClassroomRemoteTrackSnapshot<Track> copyWith({bool? muted}) {
    return LiveClassroomRemoteTrackSnapshot<Track>(
      participantId: participantId,
      publicationId: publicationId,
      trackId: trackId,
      track: track,
      muted: muted ?? this.muted,
    );
  }
}

final class LiveClassroomLearnerSubscribeBoundaryEvent<
  VideoTrack extends Object,
  AudioTrack extends Object
> {
  const LiveClassroomLearnerSubscribeBoundaryEvent._({
    required this.type,
    required this.participantId,
    this.kind,
    this.publicationId,
    this.videoTrack,
    this.audioTrack,
    this.canPlaybackAudio,
  });

  factory LiveClassroomLearnerSubscribeBoundaryEvent.participantConnected({
    required String participantId,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.participantConnected,
      participantId: participantId,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.participantDisconnected({
    required String participantId,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType
          .participantDisconnected,
      participantId: participantId,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.videoSubscribed({
    required LiveClassroomRemoteTrackSnapshot<VideoTrack> track,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.trackSubscribed,
      participantId: track.participantId,
      kind: LiveClassroomRemoteTrackKind.video,
      publicationId: track.publicationId,
      videoTrack: track,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.audioSubscribed({
    required LiveClassroomRemoteTrackSnapshot<AudioTrack> track,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.trackSubscribed,
      participantId: track.participantId,
      kind: LiveClassroomRemoteTrackKind.audio,
      publicationId: track.publicationId,
      audioTrack: track,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.trackUnsubscribed({
    required String participantId,
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.trackUnsubscribed,
      participantId: participantId,
      kind: kind,
      publicationId: publicationId,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.trackMuted({
    required String participantId,
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.trackMuted,
      participantId: participantId,
      kind: kind,
      publicationId: publicationId,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.trackUnmuted({
    required String participantId,
    required String publicationId,
    required LiveClassroomRemoteTrackKind kind,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType.trackUnmuted,
      participantId: participantId,
      kind: kind,
      publicationId: publicationId,
    );
  }

  factory LiveClassroomLearnerSubscribeBoundaryEvent.audioPlaybackStatusChanged({
    required bool canPlayback,
  }) {
    return LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>._(
      type: LiveClassroomLearnerSubscribeBoundaryEventType
          .audioPlaybackStatusChanged,
      participantId: '',
      canPlaybackAudio: canPlayback,
    );
  }

  final LiveClassroomLearnerSubscribeBoundaryEventType type;
  final String participantId;
  final LiveClassroomRemoteTrackKind? kind;
  final String? publicationId;
  final LiveClassroomRemoteTrackSnapshot<VideoTrack>? videoTrack;
  final LiveClassroomRemoteTrackSnapshot<AudioTrack>? audioTrack;

  final bool? canPlaybackAudio;
}

abstract interface class LiveClassroomLearnerSubscribeRoomBoundary<
  VideoTrack extends Object,
  AudioTrack extends Object
> {
  Stream<LiveClassroomLearnerSubscribeBoundaryEvent<VideoTrack, AudioTrack>>
  get learnerEvents;

  Future<void> beginLearnerSubscription();

  Future<void> endLearnerSubscription();

  Future<void> startRemoteAudioPlayback();
}
