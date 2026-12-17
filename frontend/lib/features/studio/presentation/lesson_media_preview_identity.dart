import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/shared/utils/media_playback_identity.dart';

bool didLessonMediaPreviewIdentityChange(
  List<StudioLessonMediaItem> previousMedia,
  List<StudioLessonMediaItem> nextMedia,
) {
  final previousIdentities = _lessonMediaPreviewIdentitiesById(previousMedia);
  final nextIdentities = _lessonMediaPreviewIdentitiesById(nextMedia);
  if (previousIdentities.length != nextIdentities.length) return true;
  for (final entry in nextIdentities.entries) {
    if (previousIdentities[entry.key] != entry.value) {
      return true;
    }
  }
  return false;
}

String lessonMediaPreviewIdentityToken(StudioLessonMediaItem media) {
  final resolved = media.hasReadyResolvedMedia;
  return stableCanonicalMediaIdentity(
    placementId: media.lessonMediaId,
    placementFieldName: 'lesson_media_id',
    mediaAssetId: media.mediaAssetId ?? media.media?.mediaId,
    assetState: media.assetState,
    mediaType: media.mediaType,
    resolved: resolved,
    resolvedUrl: resolved ? media.media?.resolvedUrl : null,
    displayOrientation: media.displayOrientation?.wireValue,
  );
}

String lessonMediaPlaybackIdentity(StudioLessonMediaItem media) {
  return lessonMediaPreviewIdentityToken(media);
}

Map<String, String> _lessonMediaPreviewIdentitiesById(
  List<StudioLessonMediaItem> mediaItems,
) {
  final identities = <String, String>{};
  for (var index = 0; index < mediaItems.length; index += 1) {
    final media = mediaItems[index];
    final placementId = media.lessonMediaId.trim();
    final key = placementId.isEmpty ? '#$index' : placementId;
    identities[key] = lessonMediaPreviewIdentityToken(media);
  }
  return identities;
}
