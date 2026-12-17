import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';

void main() {
  test(
    'listLessonMedia reads placement-owned list including detached media',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final items = await repo.listLessonMedia('lesson-1');

      expect(items.map((item) => item.lessonMediaId), [
        'lesson-media-1',
        'lesson-media-2',
      ]);
      expect(items.first.position, 1);
      expect(items.first.mediaType, 'document');
      expect(items.first.originalName, isNull);
      expect(items.first.media?.mediaId, 'media-1');
      expect(items.first.media?.state, 'ready');
      expect(
        items.first.media?.resolvedUrl,
        'https://cdn.example.test/guide.pdf',
      );
      expect(items.last.position, 2);
      expect(items.last.mediaType, 'video');
      expect(items.last.state, 'processing');
      expect(
        items.last.displayOrientation,
        LessonVideoDisplayOrientation.landscape,
      );
      expect(items.last.media, isNull);

      final contentRequests = harness.adapter.requestsFor(
        '/studio/lessons/lesson-1/content',
      );
      expect(contentRequests, isEmpty);
      final placementListRequests = harness.adapter.requestsFor(
        '/api/lessons/lesson-1/media-placements',
      );
      expect(placementListRequests, hasLength(1));
      expect(placementListRequests.single.method, 'GET');
      expect(
        harness.adapter.requestsFor('/api/media-placements/lesson-media-1'),
        isEmpty,
      );
      expect(
        harness.adapter.requestsFor('/api/media-placements/lesson-media-2'),
        isEmpty,
      );
      expect(
        harness.adapter.requestsFor('/api/lesson-media/lesson-1'),
        isEmpty,
      );
    },
  );

  test(
    'uploadLessonMedia uploads directly to signed storage endpoint',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final uploaded = await repo.uploadLessonMedia(
        lessonId: 'lesson-1',
        data: Uint8List.fromList(List<int>.generate(16, (index) => index)),
        filename: 'guide.pdf',
        contentType: 'application/pdf',
        mediaType: 'document',
      );

      expect(uploaded.lessonMediaId, 'lesson-media-1');
      expect(uploaded.mediaType, 'document');
      expect(uploaded.media?.mediaId, 'media-1');
      expect(
        uploaded.media?.resolvedUrl,
        'https://cdn.example.test/guide.pdf?token=studio',
      );

      final uploadTargetRequests = harness.adapter.requestsFor(
        '/api/lessons/lesson-1/media-assets/upload-url',
      );
      final completeRequests = harness.adapter.requestsFor(
        '/api/media-assets/media-1/upload-completion',
      );
      final placementRequests = harness.adapter.requestsFor(
        '/api/lessons/lesson-1/media-placements',
      );

      expect(uploadTargetRequests, hasLength(1));
      expect(completeRequests, hasLength(1));
      expect(placementRequests, hasLength(1));
      final directUploadRequests = harness.adapter.requestsFor(
        'https://storage.example.test/direct/media-1?token=signed',
      );
      expect(directUploadRequests, hasLength(1));
      expect(directUploadRequests.single.method, 'PUT');
      expect(directUploadRequests.single.contentType, 'application/pdf');
      expect(
        directUploadRequests.single.sendTimeout,
        const Duration(minutes: 10),
      );
      expect(
        directUploadRequests.single.receiveTimeout,
        const Duration(minutes: 10),
      );
      expect(
        directUploadRequests.single.headers.containsKey('Authorization'),
        isFalse,
      );
      expect(
        directUploadRequests.single.headers.containsKey(
          'X-Aveli-Upload-Session',
        ),
        isFalse,
      );
      expect(directUploadRequests.single.headers['x-upsert'], 'false');
      expect(
        directUploadRequests.single.headers['cache-control'],
        'max-age=3600',
      );
      expect(
        harness.adapter.requestsFor('/api/media-assets/media-1/upload-bytes'),
        isEmpty,
      );

      final uploadPayload = Map<String, dynamic>.from(
        uploadTargetRequests.single.data as Map,
      );
      expect(uploadPayload, {
        'filename': 'guide.pdf',
        'mime_type': 'application/pdf',
        'size_bytes': 16,
        'media_type': 'document',
      });

      expect(
        Map<String, dynamic>.from(completeRequests.single.data as Map),
        <String, dynamic>{},
      );
      expect(Map<String, dynamic>.from(placementRequests.single.data as Map), {
        'media_asset_id': 'media-1',
      });
    },
  );

  test('fetchLessonMediaPreviews uses canonical placement reads', () async {
    final harness = await _Harness.create();
    final repo = StudioRepository(client: harness.client);

    final previews = await repo.fetchLessonMediaPreviews(['lesson-media-1']);
    final preview = previews.itemFor('lesson-media-1');

    expect(preview, isNotNull);
    expect(preview?.previewUrl, 'https://cdn.example.test/guide.pdf');

    final requests = harness.adapter.requestsFor(
      '/api/media-placements/lesson-media-1',
    );
    expect(requests, hasLength(1));
    expect(requests.single.method, 'GET');
  });

  test(
    'updateLessonMediaDisplayOrientation uses closed canonical PATCH',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final updated = await repo.updateLessonMediaDisplayOrientation(
        lessonMediaId: 'lesson-media-2',
        displayOrientation: LessonVideoDisplayOrientation.portrait,
      );

      expect(updated.lessonMediaId, 'lesson-media-2');
      expect(updated.mediaType, 'video');
      expect(
        updated.displayOrientation,
        LessonVideoDisplayOrientation.portrait,
      );
      expect(updated.media, isNull);

      final requests = harness.adapter.requestsFor(
        '/api/media-placements/lesson-media-2',
      );
      expect(requests, hasLength(1));
      expect(requests.single.method, 'PATCH');
      expect(Map<String, dynamic>.from(requests.single.data as Map), {
        'display_orientation': 'portrait',
      });
      expect((requests.single.data as Map).containsKey('media'), isFalse);
      expect((requests.single.data as Map).containsKey('lesson_id'), isFalse);
    },
  );

  test('audio placement reads attach backend pipeline stage', () async {
    final harness = await _Harness.create();
    final repo = StudioRepository(client: harness.client);

    final items = await repo.fetchLessonMediaPlacements(['lesson-media-audio']);

    expect(items, hasLength(1));
    expect(items.single.state, 'processing');
    expect(items.single.pipelineStage, 'transcoding');
    expect(items.single.media, isNull);
    expect(
      harness.adapter.requestsFor('/api/media-placements/lesson-media-audio'),
      hasLength(1),
    );
    expect(
      harness.adapter.requestsFor(
        '/api/media-assets/media-audio/pipeline-status',
      ),
      hasLength(1),
    );
  });

  test('pipeline status response rejects URL and storage path leaks', () {
    expect(
      () => MediaPipelineStatus.fromResponse({
        'media_asset_id': 'media-audio',
        'asset_state': 'processing',
        'pipeline_stage': 'transcoding',
        'attempts': 1,
        'resolved_url': 'https://cdn.example.test/audio.mp3',
        'next_retry_at': null,
        'last_event': null,
        'failure': null,
        'observability': {
          'ledger_present': true,
          'source': 'durable_event_ledger',
        },
      }),
      throwsA(isA<StateError>()),
    );
  });

  test('placement response treats non-ready media as absent playback', () {
    final item = StudioLessonMediaItem.fromPlacementResponse({
      'lesson_media_id': 'lesson-media-audio',
      'lesson_id': 'lesson-1',
      'media_asset_id': 'media-audio',
      'position': 1,
      'media_type': 'audio',
      'asset_state': 'uploaded',
      'media': {
        'media_id': 'media-audio',
        'state': 'uploaded',
        'resolved_url': 'https://cdn.example.test/source.wav',
      },
    });

    expect(item.state, 'uploaded');
    expect(item.previewReady, isFalse);
    expect(item.media, isNull);

    final preview = StudioLessonMediaPreviewItem.fromPlacementResponse(
      'lesson-media-audio',
      {
        'lesson_media_id': 'lesson-media-audio',
        'lesson_id': 'lesson-1',
        'media_asset_id': 'media-audio',
        'position': 1,
        'media_type': 'audio',
        'asset_state': 'processing',
        'media': {
          'media_id': 'media-audio',
          'state': 'processing',
          'resolved_url': 'https://cdn.example.test/source.wav',
        },
      },
    );

    expect(preview.assetState, 'processing');
    expect(preview.authoritativeEditorReady, isFalse);
    expect(preview.previewUrl, isNull);
    expect(preview.failureReason, isNull);
  });

  test('deleteLessonMedia uses canonical placement delete', () async {
    final harness = await _Harness.create();
    final repo = StudioRepository(client: harness.client);

    await repo.deleteLessonMedia('lesson-1', 'lesson-media-1');

    final requests = harness.adapter.requestsFor(
      '/api/media-placements/lesson-media-1',
    );
    expect(requests, hasLength(1));
    expect(requests.single.method, 'DELETE');
    expect(requests.single.data, isNull);
    expect(
      harness.adapter.requestsFor('/api/lesson-media/lesson-1/lesson-media-1'),
      isEmpty,
    );
    expect(
      harness.adapter.requestsFor(
        '/api/media-placements/lesson-media-1/delete-all',
      ),
      isEmpty,
    );
  });

  test('deleteLessonMedia can explicitly use canonical delete-all', () async {
    final harness = await _Harness.create();
    final repo = StudioRepository(client: harness.client);

    await repo.deleteLessonMedia('lesson-1', 'lesson-media-1', deleteAll: true);

    final requests = harness.adapter.requestsFor(
      '/api/media-placements/lesson-media-1/delete-all',
    );
    expect(requests, hasLength(1));
    expect(requests.single.method, 'DELETE');
    expect(
      harness.adapter.requestsFor('/api/media-placements/lesson-media-1'),
      isEmpty,
    );
  });

  test('reorderLessonMedia uses canonical placement reorder', () async {
    final harness = await _Harness.create();
    final repo = StudioRepository(client: harness.client);

    await repo.reorderLessonMedia('lesson-1', [
      'lesson-media-2',
      'lesson-media-1',
    ]);

    final requests = harness.adapter.requestsFor(
      '/api/lessons/lesson-1/media-placements/reorder',
    );
    expect(requests, hasLength(1));
    expect(requests.single.method, 'PATCH');
    expect(Map<String, dynamic>.from(requests.single.data as Map), {
      'lesson_media_ids': ['lesson-media-2', 'lesson-media-1'],
    });
    expect(
      (requests.single.data as Map).containsKey('display_orientation'),
      isFalse,
    );
    expect(
      harness.adapter.requestsFor('/api/lesson-media/lesson-1/reorder'),
      isEmpty,
    );
  });

  test(
    'uploadExerciseMedia uses exercise-scoped upload and placement routes',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final uploaded = await repo.uploadExerciseMedia(
        exerciseId: 'exercise-1',
        data: Uint8List.fromList(List<int>.generate(12, (index) => index)),
        filename: 'exercise-guide.pdf',
        contentType: 'application/pdf',
        mediaType: 'document',
      );

      expect(uploaded.exerciseMediaId, 'exercise-media-1');
      expect(uploaded.exerciseId, 'exercise-1');
      expect(uploaded.mediaType, 'document');
      expect(
        uploaded.media?.resolvedUrl,
        'https://cdn.example.test/exercise.pdf',
      );

      final uploadTargetRequests = harness.adapter.requestsFor(
        '/api/exercises/exercise-1/media-assets/upload-url',
      );
      final placementRequests = harness.adapter.requestsFor(
        '/api/exercises/exercise-1/media-placements',
      );
      expect(uploadTargetRequests, hasLength(1));
      expect(placementRequests, hasLength(1));
      expect(
        harness.adapter.requestsFor('/api/lessons/exercise-1/media-placements'),
        isEmpty,
      );
      expect(
        Map<String, dynamic>.from(uploadTargetRequests.single.data as Map),
        {
          'filename': 'exercise-guide.pdf',
          'mime_type': 'application/pdf',
          'size_bytes': 12,
          'media_type': 'document',
        },
      );
      expect(Map<String, dynamic>.from(placementRequests.single.data as Map), {
        'media_asset_id': 'exercise-media-asset-1',
      });
    },
  );

  test(
    'exercise media list/read/reorder/delete use exercise_media_id only',
    () async {
      final harness = await _Harness.create();
      final repo = StudioRepository(client: harness.client);

      final listed = await repo.listExerciseMedia('exercise-1');
      final fetched = await repo.fetchExerciseMediaPlacements([
        'exercise-media-1',
      ]);
      await repo.reorderExerciseMedia('exercise-1', [
        'exercise-media-2',
        'exercise-media-1',
      ]);
      await repo.deleteExerciseMedia('exercise-media-1');

      expect(listed.map((item) => item.exerciseMediaId), [
        'exercise-media-1',
        'exercise-media-2',
      ]);
      expect(fetched.single.exerciseMediaId, 'exercise-media-1');
      expect(fetched.single.mediaAssetId, isNull);
      expect(
        harness.adapter.requestsFor(
          '/api/exercises/exercise-1/media-placements',
        ),
        hasLength(1),
      );
      expect(
        harness.adapter.requestsFor(
          '/api/exercise-media-placements/exercise-media-1',
        ),
        hasLength(2),
      );
      final reorderRequests = harness.adapter.requestsFor(
        '/api/exercises/exercise-1/media-placements/reorder',
      );
      expect(reorderRequests, hasLength(1));
      expect(Map<String, dynamic>.from(reorderRequests.single.data as Map), {
        'items': [
          {'exercise_media_id': 'exercise-media-2', 'position': 1},
          {'exercise_media_id': 'exercise-media-1', 'position': 2},
        ],
      });
      final deleteRequests = harness.adapter.requestsFor(
        '/api/exercise-media-placements/exercise-media-1',
      );
      expect(deleteRequests.last.method, 'DELETE');
      expect(
        harness.adapter.recordedPathContaining(
          '/api/media-placements/exercise-media',
        ),
        isFalse,
      );
    },
  );

  test('exercise media model rejects lesson_media_id leakage', () {
    expect(
      () => StudioExerciseMediaItem.fromResponse({
        'exercise_media_id': 'exercise-media-1',
        'lesson_media_id': 'lesson-media-1',
        'exercise_id': 'exercise-1',
        'position': 1,
        'media_type': 'image',
        'asset_state': 'ready',
        'media': null,
      }),
      throwsA(isA<StateError>()),
    );
  });
}

class _Harness {
  _Harness({required this.client, required this.adapter});

  final ApiClient client;
  final _RecordingAdapter adapter;

  static Future<_Harness> create() async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: _jwtWithExpSeconds(4102444800),
      refreshToken: 'rt-1',
    );

    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter((options) {
      if (options.path == '/studio/lessons/lesson-1/content') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'lesson_id': 'lesson-1',
            'content_document': {
              'schema_version': 'lesson_document_v1',
              'blocks': <Object?>[],
            },
            'media': [
              {
                'lesson_media_id': 'lesson-media-stale',
                'media_asset_id': 'media-stale',
                'position': 99,
                'media_type': 'video',
                'state': 'ready',
              },
            ],
          },
          headers: {
            'etag': ['"content-v1"'],
          },
        );
      }
      if (options.path == '/api/lessons/lesson-1/media-assets/upload-url') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'media_asset_id': 'media-1',
            'asset_state': 'pending_upload',
            'upload_session_id': 'upload-session-1',
            'upload_endpoint':
                'https://storage.example.test/direct/media-1?token=signed',
            'upload_method': 'PUT',
            'upload_headers': {
              'content-type': 'application/pdf',
              'cache-control': 'max-age=3600',
              'x-upsert': 'false',
            },
            'expires_at': DateTime.now().toUtc().toIso8601String(),
            'completion_endpoint':
                '/api/media-assets/media-1/upload-completion',
          },
        );
      }
      if (options.path ==
          'https://storage.example.test/direct/media-1?token=signed') {
        return _jsonResponse(statusCode: 200, body: {'uploaded': true});
      }
      if (options.path == '/api/media-assets/media-1/upload-completion') {
        return _jsonResponse(
          statusCode: 200,
          body: {'media_asset_id': 'media-1', 'asset_state': 'uploaded'},
        );
      }
      if (options.path == '/api/lessons/lesson-1/media-placements') {
        if (options.method.toUpperCase() == 'GET') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'items': [
                {
                  'lesson_media_id': 'lesson-media-2',
                  'lesson_id': 'lesson-1',
                  'media_asset_id': 'media-2',
                  'position': 2,
                  'media_type': 'video',
                  'display_orientation': 'landscape',
                  'state': 'processing',
                  'preview_ready': false,
                  'media': null,
                },
                {
                  'lesson_media_id': 'lesson-media-1',
                  'lesson_id': 'lesson-1',
                  'media_asset_id': 'media-1',
                  'position': 1,
                  'media_type': 'document',
                  'state': 'ready',
                  'preview_ready': true,
                  'media': {
                    'media_id': 'media-1',
                    'state': 'ready',
                    'resolved_url': 'https://cdn.example.test/guide.pdf',
                  },
                },
              ],
            },
          );
        }
        return _jsonResponse(
          statusCode: 200,
          body: {
            'lesson_media_id': 'lesson-media-1',
            'lesson_id': 'lesson-1',
            'media_asset_id': 'media-1',
            'position': 1,
            'media_type': 'document',
            'asset_state': 'ready',
            'media': {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.example.test/guide.pdf?token=studio',
            },
          },
        );
      }
      if (options.path == '/api/media-placements/lesson-media-1/delete-all') {
        return _jsonResponse(statusCode: 200, body: {'deleted': true});
      }
      if (options.path == '/api/media-placements/lesson-media-1') {
        if (options.method.toUpperCase() == 'DELETE') {
          return _jsonResponse(statusCode: 200, body: {'deleted': true});
        }
        return _jsonResponse(
          statusCode: 200,
          body: {
            'lesson_media_id': 'lesson-media-1',
            'lesson_id': 'lesson-1',
            'media_asset_id': 'media-1',
            'position': 1,
            'media_type': 'document',
            'asset_state': 'ready',
            'media': {
              'media_id': 'media-1',
              'state': 'ready',
              'resolved_url': 'https://cdn.example.test/guide.pdf',
            },
          },
        );
      }
      if (options.path == '/api/media-placements/lesson-media-2') {
        if (options.method.toUpperCase() == 'PATCH') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'lesson_media_id': 'lesson-media-2',
              'lesson_id': 'lesson-1',
              'media_asset_id': 'media-2',
              'position': 2,
              'media_type': 'video',
              'display_orientation': 'portrait',
              'asset_state': 'ready',
            },
          );
        }
        return _jsonResponse(
          statusCode: 200,
          body: {
            'lesson_media_id': 'lesson-media-2',
            'lesson_id': 'lesson-1',
            'media_asset_id': 'media-2',
            'position': 2,
            'media_type': 'video',
            'display_orientation': 'landscape',
            'asset_state': 'processing',
            'media': null,
          },
        );
      }
      if (options.path == '/api/media-placements/lesson-media-audio') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'lesson_media_id': 'lesson-media-audio',
            'lesson_id': 'lesson-1',
            'media_asset_id': 'media-audio',
            'position': 3,
            'media_type': 'audio',
            'asset_state': 'processing',
            'media': null,
          },
        );
      }
      if (options.path == '/api/media-assets/media-audio/pipeline-status') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'media_asset_id': 'media-audio',
            'asset_state': 'processing',
            'pipeline_stage': 'transcoding',
            'attempts': 1,
            'next_retry_at': null,
            'last_event': {
              'event_type': 'transcode_started',
              'occurred_at': '2026-05-02T12:00:00Z',
            },
            'failure': null,
            'observability': {
              'ledger_present': true,
              'source': 'durable_event_ledger',
            },
          },
        );
      }
      if (options.path == '/api/lessons/lesson-1/media-placements/reorder') {
        return _jsonResponse(statusCode: 200, body: {'ok': true});
      }
      if (options.path == '/api/exercises/exercise-1/media-assets/upload-url') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'media_asset_id': 'exercise-media-asset-1',
            'asset_state': 'pending_upload',
            'upload_session_id': 'exercise-upload-session-1',
            'upload_endpoint':
                'https://storage.example.test/direct/exercise-media-asset-1?token=signed',
            'upload_method': 'PUT',
            'upload_headers': {
              'content-type': 'application/pdf',
              'cache-control': 'max-age=3600',
              'x-upsert': 'false',
            },
            'expires_at': DateTime.now().toUtc().toIso8601String(),
            'completion_endpoint':
                '/api/media-assets/exercise-media-asset-1/upload-completion',
          },
        );
      }
      if (options.path ==
          'https://storage.example.test/direct/exercise-media-asset-1?token=signed') {
        return _jsonResponse(statusCode: 200, body: {'uploaded': true});
      }
      if (options.path ==
          '/api/media-assets/exercise-media-asset-1/upload-completion') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'media_asset_id': 'exercise-media-asset-1',
            'asset_state': 'uploaded',
          },
        );
      }
      if (options.path == '/api/exercises/exercise-1/media-placements') {
        if (options.method.toUpperCase() == 'POST') {
          return _jsonResponse(
            statusCode: 200,
            body: {
              'exercise_media_id': 'exercise-media-1',
              'exercise_id': 'exercise-1',
              'position': 1,
              'media_type': 'document',
              'asset_state': 'ready',
              'media': {
                'media_id': 'exercise-media-asset-1',
                'state': 'ready',
                'resolved_url': 'https://cdn.example.test/exercise.pdf',
              },
            },
          );
        }
        return _jsonResponse(
          statusCode: 200,
          body: {
            'items': [
              {
                'exercise_media_id': 'exercise-media-2',
                'exercise_id': 'exercise-1',
                'position': 2,
                'media_type': 'image',
                'asset_state': 'ready',
                'media': null,
              },
              {
                'exercise_media_id': 'exercise-media-1',
                'exercise_id': 'exercise-1',
                'position': 1,
                'media_type': 'document',
                'asset_state': 'ready',
                'media': null,
              },
            ],
          },
        );
      }
      if (options.path == '/api/exercise-media-placements/exercise-media-1') {
        if (options.method.toUpperCase() == 'DELETE') {
          return _jsonResponse(statusCode: 200, body: {'deleted': true});
        }
        return _jsonResponse(
          statusCode: 200,
          body: {
            'exercise_media_id': 'exercise-media-1',
            'exercise_id': 'exercise-1',
            'position': 1,
            'media_type': 'document',
            'asset_state': 'ready',
            'media': null,
          },
        );
      }
      if (options.path ==
          '/api/exercises/exercise-1/media-placements/reorder') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'items': [
              {
                'exercise_media_id': 'exercise-media-2',
                'exercise_id': 'exercise-1',
                'position': 1,
                'media_type': 'image',
                'asset_state': 'ready',
                'media': null,
              },
              {
                'exercise_media_id': 'exercise-media-1',
                'exercise_id': 'exercise-1',
                'position': 2,
                'media_type': 'document',
                'asset_state': 'ready',
                'media': null,
              },
            ],
          },
        );
      }
      return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
    });
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }
}

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, dynamic> body,
  Map<String, List<String>> headers = const <String, List<String>>{},
}) {
  return ResponseBody.fromString(
    json.encode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
      ...headers,
    },
  );
}

String _jwtWithExpSeconds(int expSeconds) {
  final header = base64Url.encode(utf8.encode(json.encode({'alg': 'HS256'})));
  final payload = base64Url.encode(
    utf8.encode(json.encode({'exp': expSeconds})),
  );
  return '$header.$payload.signature';
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  bool recordedPathContaining(String value) {
    return _requests.any((request) => request.path.contains(value));
  }

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
        contentType:
            (options.contentType ??
                    options.headers[Headers.contentTypeHeader]?.toString() ??
                    '')
                .toString(),
        headers: Map<String, Object?>.from(options.headers),
        data: options.data,
        sendTimeout: options.sendTimeout,
        receiveTimeout: options.receiveTimeout,
      ),
    );
    return _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({
    required this.path,
    required this.method,
    required this.contentType,
    required this.headers,
    required this.data,
    required this.sendTimeout,
    required this.receiveTimeout,
  });

  final String path;
  final String method;
  final String contentType;
  final Map<String, Object?> headers;
  final Object? data;
  final Duration? sendTimeout;
  final Duration? receiveTimeout;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return Map<String, String>.from(_values);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }

  @override
  Future<bool> containsKey({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values.containsKey(key);
  }
}
