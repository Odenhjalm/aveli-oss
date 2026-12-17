import 'package:flutter_riverpod/flutter_riverpod.dart';

enum AmbientPlaybackPermission { allowed, suspended, suppressed, disposed }

enum MediaPlaybackDomain {
  authBoundary,
  studioEditorAdminBoundary,
  liveClassroom,
  lessonVideo,
  lessonAudio,
  inlineMedia,
  coursePreviewMedia,
  editorPreviewMedia,
  ambientSession,
}

extension MediaPlaybackDomainPriority on MediaPlaybackDomain {
  int get priorityRank {
    switch (this) {
      case MediaPlaybackDomain.authBoundary:
        return 0;
      case MediaPlaybackDomain.studioEditorAdminBoundary:
        return 10;
      case MediaPlaybackDomain.liveClassroom:
        return 20;
      case MediaPlaybackDomain.lessonVideo:
      case MediaPlaybackDomain.lessonAudio:
        return 30;
      case MediaPlaybackDomain.inlineMedia:
      case MediaPlaybackDomain.coursePreviewMedia:
      case MediaPlaybackDomain.editorPreviewMedia:
        return 40;
      case MediaPlaybackDomain.ambientSession:
        return 50;
    }
  }

  AmbientPlaybackPermission get ambientPermission {
    switch (this) {
      case MediaPlaybackDomain.authBoundary:
        return AmbientPlaybackPermission.disposed;
      case MediaPlaybackDomain.studioEditorAdminBoundary:
        return AmbientPlaybackPermission.suppressed;
      case MediaPlaybackDomain.liveClassroom:
      case MediaPlaybackDomain.lessonVideo:
      case MediaPlaybackDomain.lessonAudio:
      case MediaPlaybackDomain.inlineMedia:
      case MediaPlaybackDomain.coursePreviewMedia:
      case MediaPlaybackDomain.editorPreviewMedia:
        return AmbientPlaybackPermission.suspended;
      case MediaPlaybackDomain.ambientSession:
        return AmbientPlaybackPermission.allowed;
    }
  }
}

class MediaPlaybackClaim {
  const MediaPlaybackClaim({
    required this.id,
    required this.domain,
    required this.sequence,
    this.owner,
  });

  final String id;
  final MediaPlaybackDomain domain;
  final int sequence;
  final String? owner;

  @override
  bool operator ==(Object other) {
    return other is MediaPlaybackClaim &&
        other.id == id &&
        other.domain == domain &&
        other.sequence == sequence &&
        other.owner == owner;
  }

  @override
  int get hashCode => Object.hash(id, domain, sequence, owner);
}

class MediaArbitrationState {
  const MediaArbitrationState({
    this.claims = const <String, MediaPlaybackClaim>{},
  });

  final Map<String, MediaPlaybackClaim> claims;

  MediaPlaybackClaim? get activeClaim {
    MediaPlaybackClaim? winner;
    for (final claim in claims.values) {
      if (winner == null) {
        winner = claim;
        continue;
      }
      final claimRank = claim.domain.priorityRank;
      final winnerRank = winner.domain.priorityRank;
      if (claimRank < winnerRank ||
          (claimRank == winnerRank && claim.sequence < winner.sequence)) {
        winner = claim;
      }
    }
    return winner;
  }

  AmbientPlaybackPermission get ambientPermission {
    return activeClaim?.domain.ambientPermission ??
        AmbientPlaybackPermission.allowed;
  }

  bool get ambientMayPlay =>
      ambientPermission == AmbientPlaybackPermission.allowed;

  bool get ambientIsSuspended =>
      ambientPermission == AmbientPlaybackPermission.suspended;

  bool get ambientIsSuppressed =>
      ambientPermission == AmbientPlaybackPermission.suppressed;

  bool get ambientShouldDispose =>
      ambientPermission == AmbientPlaybackPermission.disposed;

  MediaArbitrationState copyWith({Map<String, MediaPlaybackClaim>? claims}) {
    return MediaArbitrationState(claims: claims ?? this.claims);
  }
}

final mediaArbitrationControllerProvider =
    NotifierProvider<MediaArbitrationController, MediaArbitrationState>(
      MediaArbitrationController.new,
    );

class MediaArbitrationController extends Notifier<MediaArbitrationState> {
  int _sequence = 0;

  @override
  MediaArbitrationState build() {
    return const MediaArbitrationState();
  }

  MediaPlaybackClaim acquireClaim({
    required String id,
    required MediaPlaybackDomain domain,
    String? owner,
  }) {
    _sequence += 1;
    final claim = MediaPlaybackClaim(
      id: id,
      domain: domain,
      sequence: _sequence,
      owner: owner,
    );
    final claims = Map<String, MediaPlaybackClaim>.of(state.claims);
    claims[id] = claim;
    state = state.copyWith(claims: Map.unmodifiable(claims));
    return claim;
  }

  void releaseClaim(String id) {
    if (!state.claims.containsKey(id)) {
      return;
    }
    final claims = Map<String, MediaPlaybackClaim>.of(state.claims)..remove(id);
    state = state.copyWith(claims: Map.unmodifiable(claims));
  }

  void releaseClaimsForOwner(String owner) {
    final claims = Map<String, MediaPlaybackClaim>.of(state.claims)
      ..removeWhere((_, claim) => claim.owner == owner);
    if (claims.length == state.claims.length) {
      return;
    }
    state = state.copyWith(claims: Map.unmodifiable(claims));
  }

  void clearClaims() {
    if (state.claims.isEmpty) {
      return;
    }
    state = const MediaArbitrationState();
  }
}
