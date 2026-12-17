final class LiveClassroomPublishedTrack {
  const LiveClassroomPublishedTrack({required this.publicationId});

  final String publicationId;
}

abstract interface class LiveClassroomTeacherVideoBindingBoundary<
  VideoTrack extends Object
> {
  Future<void> syncPublishedVideoTrack(String publicationId, VideoTrack track);
}

abstract interface class LiveClassroomTeacherPublicationPresenceBoundary {
  bool isPublished(String publicationId);
}

abstract interface class LiveClassroomTeacherPublishRoomBoundary<
  VideoTrack extends Object,
  AudioTrack extends Object
> {
  Future<LiveClassroomPublishedTrack> publishProcessedVideoTrack(
    VideoTrack track,
  );

  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(AudioTrack track);

  Future<void> unpublishVideoTrack(String publicationId);

  Future<void> unpublishMicrophoneTrack(String publicationId);

  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  });
}
