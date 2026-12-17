import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/features/studio/application/studio_upload_queue.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

class _MockStudioRepository extends Mock implements StudioRepository {}

StudioLessonMediaItem _media({
  String lessonMediaId = 'lesson-media-1',
  String lessonId = 'lesson-1',
  String mediaAssetId = 'media-1',
  String mediaType = 'audio',
  String state = 'uploaded',
  String? pipelineStage,
  ResolvedMediaData? media,
}) {
  return StudioLessonMediaItem(
    lessonMediaId: lessonMediaId,
    lessonId: lessonId,
    position: 1,
    mediaType: mediaType,
    state: state,
    previewReady: media != null,
    mediaAssetId: mediaAssetId,
    pipelineStage: pipelineStage,
    media: media,
  );
}

void _stubUpload(_MockStudioRepository repo, StudioLessonMediaItem media) {
  when(
    () => repo.uploadLessonMedia(
      lessonId: any(named: 'lessonId'),
      data: any(named: 'data'),
      filename: any(named: 'filename'),
      contentType: any(named: 'contentType'),
      mediaType: any(named: 'mediaType'),
      cancelToken: any(named: 'cancelToken'),
      onProgress: any(named: 'onProgress'),
    ),
  ).thenAnswer((_) async => media);
}

void _enqueueVideo(UploadQueueNotifier queue) {
  queue.enqueueUpload(
    courseId: 'course-1',
    lessonId: 'lesson-1',
    data: Uint8List.fromList([1, 2, 3]),
    filename: 'lesson.mp4',
    contentType: 'video/mp4',
    mediaType: 'video',
  );
}

Future<void> _flushQueue() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

void main() {
  setUpAll(() {
    registerFallbackValue(Uint8List(0));
    registerFallbackValue(CancelToken());
  });

  test(
    'audio upload queue polls placement until ready before success',
    () async {
      final repo = _MockStudioRepository();
      final pollCompleter = Completer<List<StudioLessonMediaItem>>();

      when(
        () => repo.uploadLessonMedia(
          lessonId: any(named: 'lessonId'),
          data: any(named: 'data'),
          filename: any(named: 'filename'),
          contentType: any(named: 'contentType'),
          mediaType: any(named: 'mediaType'),
          cancelToken: any(named: 'cancelToken'),
          onProgress: any(named: 'onProgress'),
        ),
      ).thenAnswer(
        (_) async => const StudioLessonMediaItem(
          lessonMediaId: 'lesson-media-1',
          lessonId: 'lesson-1',
          position: 1,
          mediaType: 'audio',
          state: 'uploaded',
          previewReady: false,
          mediaAssetId: 'media-1',
          pipelineStage: 'uploaded',
        ),
      );
      when(
        () => repo.fetchLessonMediaPlacements(['lesson-media-1']),
      ).thenAnswer((_) => pollCompleter.future);

      final queue = UploadQueueNotifier(repo);
      addTearDown(queue.dispose);

      queue.enqueueUpload(
        courseId: 'course-1',
        lessonId: 'lesson-1',
        data: Uint8List.fromList([1, 2, 3]),
        filename: 'source.wav',
        contentType: 'audio/wav',
        mediaType: 'audio',
      );

      await Future<void>.delayed(Duration.zero);
      await Future<void>.delayed(Duration.zero);

      expect(queue.state.single.status, UploadJobStatus.processing);
      expect(queue.state.single.uploadedMedia?.state, 'uploaded');
      expect(queue.state.single.uploadedMedia?.pipelineStage, 'uploaded');

      pollCompleter.complete([
        const StudioLessonMediaItem(
          lessonMediaId: 'lesson-media-1',
          lessonId: 'lesson-1',
          position: 1,
          mediaType: 'audio',
          state: 'ready',
          previewReady: true,
          mediaAssetId: 'media-1',
          media: ResolvedMediaData(
            mediaId: 'media-1',
            state: 'ready',
            resolvedUrl: 'https://cdn.test/playback.mp3',
          ),
        ),
      ]);
      await Future<void>.delayed(Duration.zero);

      expect(queue.state.single.status, UploadJobStatus.success);
      expect(queue.state.single.uploadedMedia?.hasReadyResolvedMedia, isTrue);
    },
  );

  test('failed audio pipeline state is terminal in upload queue', () async {
    final repo = _MockStudioRepository();

    when(
      () => repo.uploadLessonMedia(
        lessonId: any(named: 'lessonId'),
        data: any(named: 'data'),
        filename: any(named: 'filename'),
        contentType: any(named: 'contentType'),
        mediaType: any(named: 'mediaType'),
        cancelToken: any(named: 'cancelToken'),
        onProgress: any(named: 'onProgress'),
      ),
    ).thenAnswer(
      (_) async => const StudioLessonMediaItem(
        lessonMediaId: 'lesson-media-1',
        lessonId: 'lesson-1',
        position: 1,
        mediaType: 'audio',
        state: 'uploaded',
        previewReady: false,
        mediaAssetId: 'media-1',
        pipelineStage: 'uploaded',
      ),
    );
    when(() => repo.fetchLessonMediaPlacements(['lesson-media-1'])).thenAnswer(
      (_) async => const [
        StudioLessonMediaItem(
          lessonMediaId: 'lesson-media-1',
          lessonId: 'lesson-1',
          position: 1,
          mediaType: 'audio',
          state: 'failed',
          previewReady: false,
          mediaAssetId: 'media-1',
          pipelineStage: 'failed',
        ),
      ],
    );

    final queue = UploadQueueNotifier(repo);
    addTearDown(queue.dispose);

    queue.enqueueUpload(
      courseId: 'course-1',
      lessonId: 'lesson-1',
      data: Uint8List.fromList([1, 2, 3]),
      filename: 'source.wav',
      contentType: 'audio/wav',
      mediaType: 'audio',
    );

    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);

    expect(queue.state.single.status, UploadJobStatus.failed);
    expect(queue.state.single.uploadedMedia?.state, 'failed');
    expect(
      () => queue.retryUpload(queue.state.single.id),
      throwsA(isA<StateError>()),
    );
  });

  group('video upload queue pipeline readiness', () {
    test('video uploaded remains processing after placement poll', () async {
      final repo = _MockStudioRepository();
      final uploaded = _media(
        lessonMediaId: 'lesson-media-video',
        mediaAssetId: 'media-video',
        mediaType: 'video',
        state: 'uploaded',
        pipelineStage: 'uploaded',
      );
      _stubUpload(repo, uploaded);
      when(
        () => repo.fetchLessonMediaPlacements(['lesson-media-video']),
      ).thenAnswer((_) async => [uploaded]);

      final queue = UploadQueueNotifier(repo);
      addTearDown(queue.dispose);

      _enqueueVideo(queue);
      await _flushQueue();

      expect(queue.state.single.status, UploadJobStatus.processing);
      expect(queue.state.single.uploadedMedia?.state, 'uploaded');
      verify(
        () => repo.fetchLessonMediaPlacements(['lesson-media-video']),
      ).called(1);
    });

    test('video processing remains processing after placement poll', () async {
      final repo = _MockStudioRepository();
      final processing = _media(
        lessonMediaId: 'lesson-media-video',
        mediaAssetId: 'media-video',
        mediaType: 'video',
        state: 'processing',
        pipelineStage: 'transcoding',
      );
      _stubUpload(repo, processing);
      when(
        () => repo.fetchLessonMediaPlacements(['lesson-media-video']),
      ).thenAnswer((_) async => [processing]);

      final queue = UploadQueueNotifier(repo);
      addTearDown(queue.dispose);

      _enqueueVideo(queue);
      await _flushQueue();

      expect(queue.state.single.status, UploadJobStatus.processing);
      expect(queue.state.single.uploadedMedia?.state, 'processing');
      expect(queue.state.single.uploadedMedia?.pipelineStage, 'transcoding');
    });

    test(
      'video ready with resolved media succeeds after placement poll',
      () async {
        final repo = _MockStudioRepository();
        final uploaded = _media(
          lessonMediaId: 'lesson-media-video',
          mediaAssetId: 'media-video',
          mediaType: 'video',
          state: 'uploaded',
          pipelineStage: 'uploaded',
        );
        final ready = _media(
          lessonMediaId: 'lesson-media-video',
          mediaAssetId: 'media-video',
          mediaType: 'video',
          state: 'ready',
          media: const ResolvedMediaData(
            mediaId: 'media-video',
            state: 'ready',
            resolvedUrl: 'https://cdn.test/video.mp4',
          ),
        );
        _stubUpload(repo, uploaded);
        when(
          () => repo.fetchLessonMediaPlacements(['lesson-media-video']),
        ).thenAnswer((_) async => [ready]);

        final queue = UploadQueueNotifier(repo);
        addTearDown(queue.dispose);

        _enqueueVideo(queue);
        await _flushQueue();

        expect(queue.state.single.status, UploadJobStatus.success);
        expect(queue.state.single.uploadedMedia?.hasReadyResolvedMedia, isTrue);
      },
    );

    test('video failed placement marks queue failed', () async {
      final repo = _MockStudioRepository();
      final uploaded = _media(
        lessonMediaId: 'lesson-media-video',
        mediaAssetId: 'media-video',
        mediaType: 'video',
        state: 'uploaded',
        pipelineStage: 'uploaded',
      );
      final failed = _media(
        lessonMediaId: 'lesson-media-video',
        mediaAssetId: 'media-video',
        mediaType: 'video',
        state: 'failed',
        pipelineStage: 'failed',
      );
      _stubUpload(repo, uploaded);
      when(
        () => repo.fetchLessonMediaPlacements(['lesson-media-video']),
      ).thenAnswer((_) async => [failed]);

      final queue = UploadQueueNotifier(repo);
      addTearDown(queue.dispose);

      _enqueueVideo(queue);
      await _flushQueue();

      expect(queue.state.single.status, UploadJobStatus.failed);
      expect(queue.state.single.uploadedMedia?.state, 'failed');
      expect(
        () => queue.retryUpload(queue.state.single.id),
        throwsA(isA<StateError>()),
      );
    });
  });
}
