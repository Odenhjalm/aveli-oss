import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview_identity.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

void main() {
  test('ready resolved HLS token rotation keeps the same preview identity', () {
    final first = _lessonMedia(
      resolvedUrl:
          '/api/media/hls/asset-1/playlist?playlist_token=first&session=one',
    );
    final second = _lessonMedia(
      resolvedUrl:
          '/api/media/hls/asset-1/playlist?playlist_token=second&session=two',
    );

    expect(didLessonMediaPreviewIdentityChange([first], [second]), isFalse);
    expect(
      lessonMediaPreviewIdentityToken(first),
      lessonMediaPreviewIdentityToken(second),
    );
    expect(
      lessonMediaPreviewIdentityToken(first),
      isNot(contains('playlist_token')),
    );
    expect(
      lessonMediaPreviewIdentityToken(first),
      contains('lesson_media_id=lesson-media-1'),
    );
    expect(
      lessonMediaPreviewIdentityToken(first),
      contains('media_asset_id=asset-1'),
    );
  });

  test('unresolved to resolved media invalidates preview identity', () {
    final unresolved = _lessonMedia(resolvedUrl: null);
    final resolved = _lessonMedia(
      resolvedUrl: '/api/media/hls/asset-1/playlist?playlist_token=ready',
    );

    expect(
      didLessonMediaPreviewIdentityChange([unresolved], [resolved]),
      isTrue,
    );
    expect(lessonMediaPreviewIdentityToken(resolved), contains('hls'));
    expect(lessonMediaPreviewIdentityToken(resolved), contains('resolved'));
  });

  test('media asset changes invalidate preview identity', () {
    final first = _lessonMedia(
      mediaAssetId: 'asset-1',
      resolvedUrl: '/api/media/hls/asset-1/playlist?playlist_token=one',
    );
    final second = _lessonMedia(
      mediaAssetId: 'asset-2',
      resolvedUrl: '/api/media/hls/asset-2/playlist?playlist_token=two',
    );

    expect(didLessonMediaPreviewIdentityChange([first], [second]), isTrue);
  });

  test('display orientation changes invalidate preview identity', () {
    final first = _lessonMedia(
      resolvedUrl: '/api/media/hls/asset-1/playlist?playlist_token=one',
      displayOrientation: LessonVideoDisplayOrientation.landscape,
    );
    final second = _lessonMedia(
      resolvedUrl: '/api/media/hls/asset-1/playlist?playlist_token=two',
      displayOrientation: LessonVideoDisplayOrientation.portrait,
    );

    expect(didLessonMediaPreviewIdentityChange([first], [second]), isTrue);
  });

  test('unresolved media remains fail-closed in the identity contract', () {
    final unresolved = _lessonMedia(resolvedUrl: null);
    final identity = lessonMediaPreviewIdentityToken(unresolved);

    expect(unresolved.hasReadyResolvedMedia, isFalse);
    expect(identity, contains('playback_format=unresolved'));
    expect(identity, contains('resolved=unresolved'));
  });
}

StudioLessonMediaItem _lessonMedia({
  String lessonMediaId = 'lesson-media-1',
  String lessonId = 'lesson-1',
  String mediaAssetId = 'asset-1',
  String mediaType = 'video',
  String state = 'ready',
  String? resolvedUrl = '/api/media/hls/asset-1/playlist',
  LessonVideoDisplayOrientation? displayOrientation =
      LessonVideoDisplayOrientation.portrait,
}) {
  final media = resolvedUrl == null
      ? null
      : ResolvedMediaData(
          mediaId: mediaAssetId,
          state: 'ready',
          resolvedUrl: resolvedUrl,
        );
  return StudioLessonMediaItem(
    lessonMediaId: lessonMediaId,
    lessonId: lessonId,
    position: 1,
    mediaType: mediaType,
    state: state,
    previewReady: false,
    mediaAssetId: mediaAssetId,
    media: media,
    displayOrientation: displayOrientation,
  );
}
