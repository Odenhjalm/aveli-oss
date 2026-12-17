part of 'studio_repository.dart';

const Duration _canonicalUploadTimeout = Duration(minutes: 10);

Future<void> putCanonicalUploadBytes(
  ApiClient client, {
  required StudioLessonMediaUploadTarget upload,
  required Object data,
  required int contentLength,
  required String contentType,
  void Function(UploadProgress progress)? onProgress,
  CancelToken? cancelToken,
}) async {
  if (upload.uploadEndpoint.isEmpty || upload.uploadSessionId.isEmpty) {
    throw StateError('Incomplete studio media upload URL response.');
  }
  if (upload.assetState != 'pending_upload') {
    throw StateError(
      'Studio media upload-url returnerade ogiltigt asset_state.',
    );
  }
  if (upload.uploadMethod.toUpperCase() != 'PUT') {
    throw StateError(
      'Studio media upload-url returnerade ogiltig upload_method.',
    );
  }
  final directUpload = upload.isDirectUploadEndpoint;
  final uploadHeaders = <String, Object?>{
    if (directUpload) ...upload.uploadHeaders,
    if (!directUpload) 'X-Aveli-Upload-Session': upload.uploadSessionId,
    if (data is Stream) Headers.contentLengthHeader: contentLength,
  };
  await client.raw.request<Object?>(
    upload.uploadEndpoint,
    data: data,
    options: Options(
      method: upload.uploadMethod,
      contentType: contentType,
      headers: uploadHeaders,
      sendTimeout: _canonicalUploadTimeout,
      receiveTimeout: _canonicalUploadTimeout,
      extra: directUpload ? const {'skipAuth': true} : null,
    ),
    cancelToken: cancelToken,
    onSendProgress: (sent, total) {
      if (onProgress == null) return;
      final resolvedTotal = total > 0 ? total : contentLength;
      if (resolvedTotal <= 0) {
        throw StateError('Upload progress is missing the total byte count.');
      }
      onProgress(UploadProgress(sent: sent, total: resolvedTotal));
    },
  );
}

Future<String> completeCanonicalUpload(
  ApiClient client, {
  required String mediaAssetId,
  required String completionEndpoint,
  required String label,
}) async {
  final response = await client.raw.post<Object?>(
    completionEndpoint,
    data: const {},
  );
  String field(String name) {
    final value = StudioRepository._requiredResponseField(
      response.data,
      name,
      label,
    );
    if (value is String && value.isNotEmpty) return value;
    throw StateError('$label field "$name" must be a non-empty string');
  }

  if (field('media_asset_id') != mediaAssetId) {
    throw StateError(
      'Studio upload completion returned the wrong media_asset_id.',
    );
  }
  final assetState = field('asset_state');
  if (assetState != 'uploaded') {
    throw StateError(
      'Studio media upload-completion returnerade ogiltigt asset_state.',
    );
  }
  return assetState;
}

class _StudioLessonMediaScope {
  const _StudioLessonMediaScope(this._client);

  final ApiClient _client;

  Future<StudioLessonMediaPreviewBatch> fetchLessonMediaPreviews(
    List<String> lessonMediaIds,
  ) async {
    if (lessonMediaIds case []) {
      throw StateError(
        'Lesson media preview batch requires at least one lesson media id.',
      );
    }

    final items = <StudioLessonMediaPreviewItem>[];
    for (final lessonMediaId in lessonMediaIds) {
      if (lessonMediaId.isEmpty) {
        throw StateError('Lesson media previews returned an empty id key.');
      }
      final response = await _client.raw.get<Object?>(
        '/api/media-placements/$lessonMediaId',
      );
      final placement = await _attachPipelineStatusToMediaItem(
        StudioLessonMediaItem.fromPlacementResponse(response.data),
      );
      items.add(StudioLessonMediaPreviewItem.fromLessonMediaItem(placement));
    }
    return StudioLessonMediaPreviewBatch(items: items);
  }

  Future<List<StudioLessonMediaItem>> fetchLessonMediaPlacements(
    List<String> lessonMediaIds,
  ) async {
    if (lessonMediaIds case []) {
      return const <StudioLessonMediaItem>[];
    }

    final items = <StudioLessonMediaItem>[];
    for (final lessonMediaId in lessonMediaIds) {
      if (lessonMediaId.isEmpty) {
        throw StateError(
          'Lesson media placement read requires a non-empty id.',
        );
      }
      final response = await _client.raw.get<Object?>(
        '/api/media-placements/$lessonMediaId',
      );
      final item = StudioLessonMediaItem.fromPlacementResponse(response.data);
      items.add(await _attachPipelineStatusToMediaItem(item));
    }
    items.sort((a, b) => a.position.compareTo(b.position));
    return items;
  }

  Future<List<StudioLessonMediaItem>> listLessonMediaPlacements(
    String lessonId,
  ) async {
    final stopwatch = Stopwatch()..start();
    logLessonMediaLatencyTrace(
      boundary: 'frontend_media_placements_poll_start',
      lessonId: lessonId,
    );
    final response = await _client.raw.get<Object?>(
      '/api/lessons/$lessonId/media-placements',
    );
    final rows = StudioRepository._requiredResponseListField(
      response.data,
      'items',
      'Studio lesson media placement list',
    );
    final items = <StudioLessonMediaItem>[];
    for (final row in rows) {
      final item = StudioLessonMediaItem.fromResponse(row);
      items.add(await _attachPipelineStatusToMediaItem(item));
    }
    items.sort((a, b) => a.position.compareTo(b.position));
    StudioLessonMediaItem? firstReady;
    for (final item in items) {
      if (item.hasReadyResolvedMedia) {
        firstReady = item;
        break;
      }
    }
    logLessonMediaLatencyTrace(
      boundary: 'frontend_media_placements_poll_end',
      lessonId: lessonId,
      mediaAssetId: firstReady?.mediaAssetId,
      lessonMediaId: firstReady?.lessonMediaId,
      mediaType: firstReady?.mediaType,
      assetState: firstReady?.assetState,
      pipelineStage: firstReady?.pipelineStage,
      readyResolved: firstReady != null,
      elapsedMs: stopwatch.elapsedMilliseconds,
      fields: {'item_count': items.length},
    );
    return items;
  }

  Future<StudioLessonMediaItem> updateLessonMediaDisplayOrientation({
    required String lessonMediaId,
    required LessonVideoDisplayOrientation displayOrientation,
  }) async {
    final normalizedLessonMediaId = lessonMediaId.trim();
    if (normalizedLessonMediaId.isEmpty) {
      throw StateError('Lesson media orientation update requires an id.');
    }
    final response = await _client.raw.patch<Object?>(
      '/api/media-placements/$normalizedLessonMediaId',
      data: <String, Object?>{
        'display_orientation': displayOrientation.wireValue,
      },
    );
    return StudioLessonMediaItem.fromPlacementResponse(response.data);
  }

  Future<MediaPipelineStatus> fetchMediaPipelineStatus(
    String mediaAssetId,
  ) async {
    final normalizedMediaAssetId = mediaAssetId.trim();
    if (normalizedMediaAssetId.isEmpty) {
      throw StateError('Media pipeline status requires a media asset id.');
    }
    final response = await _client.raw.get<Object?>(
      '/api/media-assets/$normalizedMediaAssetId/pipeline-status',
    );
    final status = MediaPipelineStatus.fromResponse(response.data);
    if (status.mediaAssetId != normalizedMediaAssetId) {
      throw StateError(
        'Media pipeline status returned the wrong media_asset_id.',
      );
    }
    return status;
  }

  Future<StudioLessonMediaItem> uploadLessonMedia({
    required String lessonId,
    required Uint8List data,
    required String filename,
    required String contentType,
    required String mediaType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) async {
    final uploadTargetStopwatch = Stopwatch()..start();
    logLessonMediaLatencyTrace(
      boundary: 'frontend_upload_url_request_start',
      lessonId: lessonId,
      mediaType: mediaType,
      bytes: data.length,
    );
    final upload = await _requestLessonMediaUploadTarget(
      filename: filename,
      mimeType: contentType,
      sizeBytes: data.length,
      mediaType: mediaType,
      lessonId: lessonId,
    );
    logLessonMediaLatencyTrace(
      boundary: 'frontend_upload_url_request_end',
      lessonId: lessonId,
      mediaAssetId: upload.mediaAssetId,
      uploadSessionId: upload.uploadSessionId,
      mediaType: mediaType,
      assetState: upload.assetState,
      elapsedMs: uploadTargetStopwatch.elapsedMilliseconds,
      bytes: data.length,
    );
    final directUpload = upload.isDirectUploadEndpoint;
    final storagePutStopwatch = Stopwatch()..start();
    logLessonMediaLatencyTrace(
      boundary: 'frontend_storage_put_start',
      lessonId: lessonId,
      mediaAssetId: upload.mediaAssetId,
      uploadSessionId: upload.uploadSessionId,
      mediaType: mediaType,
      bytes: data.length,
      fields: {'direct_upload': directUpload},
    );
    await putCanonicalUploadBytes(
      _client,
      upload: upload,
      data: data,
      contentLength: data.length,
      contentType: contentType,
      onProgress: onProgress,
      cancelToken: cancelToken,
    );
    logLessonMediaLatencyTrace(
      boundary: 'frontend_storage_put_end',
      lessonId: lessonId,
      mediaAssetId: upload.mediaAssetId,
      uploadSessionId: upload.uploadSessionId,
      mediaType: mediaType,
      elapsedMs: storagePutStopwatch.elapsedMilliseconds,
      bytes: data.length,
      fields: {'direct_upload': directUpload},
    );

    await _completeLessonMediaUpload(
      lessonId: lessonId,
      mediaAssetId: upload.mediaAssetId,
      uploadSessionId: upload.uploadSessionId,
      completionEndpoint: upload.completionEndpoint,
    );
    return _createLessonMediaPlacement(
      lessonId: lessonId,
      mediaAssetId: upload.mediaAssetId,
      uploadSessionId: upload.uploadSessionId,
      filename: filename,
    );
  }

  Future<void> _completeLessonMediaUpload({
    required String lessonId,
    required String mediaAssetId,
    required String uploadSessionId,
    required String completionEndpoint,
  }) async {
    final stopwatch = Stopwatch()..start();
    logLessonMediaLatencyTrace(
      boundary: 'frontend_completion_request_start',
      lessonId: lessonId,
      mediaAssetId: mediaAssetId,
      uploadSessionId: uploadSessionId,
    );
    final assetState = await completeCanonicalUpload(
      _client,
      mediaAssetId: mediaAssetId,
      completionEndpoint: completionEndpoint,
      label: 'Studio lesson media upload-completion',
    );
    logLessonMediaLatencyTrace(
      boundary: 'frontend_completion_request_end',
      lessonId: lessonId,
      mediaAssetId: mediaAssetId,
      uploadSessionId: uploadSessionId,
      assetState: assetState,
      elapsedMs: stopwatch.elapsedMilliseconds,
    );
  }

  Future<StudioLessonMediaItem> _createLessonMediaPlacement({
    required String lessonId,
    required String mediaAssetId,
    required String uploadSessionId,
    required String filename,
  }) async {
    final stopwatch = Stopwatch()..start();
    logLessonMediaLatencyTrace(
      boundary: 'frontend_placement_create_start',
      lessonId: lessonId,
      mediaAssetId: mediaAssetId,
      uploadSessionId: uploadSessionId,
    );
    final response = await _client.raw.post<Object?>(
      '/api/lessons/$lessonId/media-placements',
      data: {'media_asset_id': mediaAssetId},
    );
    final item = StudioLessonMediaItem.fromPlacementResponse(response.data);
    logLessonMediaLatencyTrace(
      boundary: 'frontend_placement_create_end',
      lessonId: lessonId,
      mediaAssetId: mediaAssetId,
      lessonMediaId: item.lessonMediaId,
      uploadSessionId: uploadSessionId,
      mediaType: item.mediaType,
      assetState: item.assetState,
      pipelineStage: item.pipelineStage,
      readyResolved: item.hasReadyResolvedMedia,
      elapsedMs: stopwatch.elapsedMilliseconds,
    );
    return _attachPipelineStatusToMediaItem(item);
  }

  Future<void> deleteLessonMedia(
    String lessonId,
    String lessonMediaId, {
    bool deleteAll = false,
  }) async {
    final path = deleteAll
        ? '/api/media-placements/$lessonMediaId/delete-all'
        : '/api/media-placements/$lessonMediaId';
    await _client.delete(path);
  }

  Future<void> reorderLessonMedia(
    String lessonId,
    List<String> orderedMediaIds,
  ) async {
    await _client.patch(
      '/api/lessons/$lessonId/media-placements/reorder',
      body: {'lesson_media_ids': orderedMediaIds},
    );
  }

  Future<StudioLessonMediaUploadTarget> _requestLessonMediaUploadTarget({
    required String filename,
    required String mimeType,
    required int sizeBytes,
    required String mediaType,
    required String lessonId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/lessons/$lessonId/media-assets/upload-url',
      data: {
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
        'media_type': mediaType,
      },
    );
    return StudioLessonMediaUploadTarget.fromResponse(response.data);
  }

  Future<StudioLessonMediaItem> _attachPipelineStatusToMediaItem(
    StudioLessonMediaItem item,
  ) async {
    if (item.mediaType != 'audio') {
      return item;
    }
    final mediaAssetId = item.mediaAssetId?.trim();
    if (mediaAssetId == null || mediaAssetId.isEmpty) {
      return item;
    }
    final assetState = item.assetState;
    if (assetState != 'uploaded' &&
        assetState != 'processing' &&
        assetState != 'failed') {
      return item;
    }
    try {
      final status = await fetchMediaPipelineStatus(mediaAssetId);
      return item.copyWith(
        state: status.assetState == 'failed' ? 'failed' : item.state,
        pipelineStage: status.pipelineStage,
      );
    } on DioException {
      return item;
    } on StateError {
      return item;
    }
  }
}

class _StudioExerciseMediaScope {
  const _StudioExerciseMediaScope(this._client);

  final ApiClient _client;
  static const Duration _directUploadTimeout = Duration(minutes: 10);

  String _requiredResponseStringField(
    Object? payload,
    String field,
    String label,
  ) {
    final value = StudioRepository._requiredResponseField(
      payload,
      field,
      label,
    );
    if (value is String && value.isNotEmpty) {
      return value;
    }
    throw StateError('$label field "$field" must be a non-empty string');
  }

  Future<List<StudioExerciseMediaItem>> listExerciseMedia(
    String exerciseId,
  ) async {
    final response = await _client.raw.get<Object?>(
      '/api/exercises/$exerciseId/media-placements',
    );
    final items = StudioRepository._requiredResponseListField(
      response.data,
      'items',
      'Studio exercise media list',
    );
    final media = items
        .map(StudioExerciseMediaItem.fromResponse)
        .toList(growable: false);
    media.sort((a, b) => a.position.compareTo(b.position));
    return media;
  }

  Future<List<StudioExerciseMediaItem>> fetchExerciseMediaPlacements(
    List<String> exerciseMediaIds,
  ) async {
    if (exerciseMediaIds case []) {
      return const <StudioExerciseMediaItem>[];
    }

    final items = <StudioExerciseMediaItem>[];
    for (final exerciseMediaId in exerciseMediaIds) {
      if (exerciseMediaId.isEmpty) {
        throw StateError(
          'Exercise media placement read requires a non-empty id.',
        );
      }
      final response = await _client.raw.get<Object?>(
        '/api/exercise-media-placements/$exerciseMediaId',
      );
      items.add(StudioExerciseMediaItem.fromResponse(response.data));
    }
    items.sort((a, b) => a.position.compareTo(b.position));
    return items;
  }

  Future<StudioExerciseMediaItem> uploadExerciseMedia({
    required String exerciseId,
    required Uint8List data,
    required String filename,
    required String contentType,
    required String mediaType,
    void Function(UploadProgress progress)? onProgress,
    CancelToken? cancelToken,
  }) async {
    final upload = await _requestExerciseMediaUploadTarget(
      filename: filename,
      mimeType: contentType,
      sizeBytes: data.length,
      mediaType: mediaType,
      exerciseId: exerciseId,
    );
    if (upload.uploadEndpoint.isEmpty || upload.uploadSessionId.isEmpty) {
      throw StateError('Incomplete exercise media upload URL response.');
    }
    if (upload.assetState != 'pending_upload') {
      throw StateError(
        'Exercise media upload-url returnerade ogiltigt asset_state.',
      );
    }
    if (upload.uploadMethod.toUpperCase() != 'PUT') {
      throw StateError(
        'Exercise media upload-url returnerade ogiltig upload_method.',
      );
    }

    final directUpload = upload.isDirectUploadEndpoint;
    final uploadHeaders = <String, Object?>{
      if (directUpload) ...upload.uploadHeaders,
      if (!directUpload) 'X-Aveli-Upload-Session': upload.uploadSessionId,
    };
    await _client.raw.request<Object?>(
      upload.uploadEndpoint,
      data: data,
      options: Options(
        method: upload.uploadMethod,
        contentType: contentType,
        headers: uploadHeaders,
        sendTimeout: _directUploadTimeout,
        receiveTimeout: _directUploadTimeout,
        extra: directUpload ? const {'skipAuth': true} : null,
      ),
      cancelToken: cancelToken,
      onSendProgress: (sent, total) {
        if (onProgress == null) return;
        if (total <= 0) {
          throw StateError('Upload progress is missing the total byte count.');
        }
        onProgress(UploadProgress(sent: sent, total: total));
      },
    );

    await _completeExerciseMediaUpload(
      mediaAssetId: upload.mediaAssetId,
      completionEndpoint: upload.completionEndpoint,
    );
    return _createExerciseMediaPlacement(
      exerciseId: exerciseId,
      mediaAssetId: upload.mediaAssetId,
    );
  }

  Future<void> _completeExerciseMediaUpload({
    required String mediaAssetId,
    required String completionEndpoint,
  }) async {
    final response = await _client.raw.post<Object?>(
      completionEndpoint,
      data: const {},
    );
    final completedMediaAssetId = _requiredResponseStringField(
      response.data,
      'media_asset_id',
      'Studio exercise media upload-completion',
    );
    if (completedMediaAssetId != mediaAssetId) {
      throw StateError(
        'Exercise upload completion returned the wrong media_asset_id.',
      );
    }
    final assetState = _requiredResponseStringField(
      response.data,
      'asset_state',
      'Studio exercise media upload-completion',
    );
    if (assetState != 'uploaded') {
      throw StateError(
        'Exercise media upload-completion returnerade ogiltigt asset_state.',
      );
    }
  }

  Future<StudioExerciseMediaItem> _createExerciseMediaPlacement({
    required String exerciseId,
    required String mediaAssetId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/exercises/$exerciseId/media-placements',
      data: {'media_asset_id': mediaAssetId},
    );
    return StudioExerciseMediaItem.fromResponse(response.data);
  }

  Future<void> deleteExerciseMedia(String exerciseMediaId) async {
    await _client.delete('/api/exercise-media-placements/$exerciseMediaId');
  }

  Future<List<StudioExerciseMediaItem>> reorderExerciseMedia(
    String exerciseId,
    List<String> orderedMediaIds,
  ) async {
    final response = await _client.raw.patch<Object?>(
      '/api/exercises/$exerciseId/media-placements/reorder',
      data: <String, Object?>{
        'items': [
          for (var index = 0; index < orderedMediaIds.length; index += 1)
            {
              'exercise_media_id': orderedMediaIds[index],
              'position': index + 1,
            },
        ],
      },
    );
    final items = StudioRepository._requiredResponseListField(
      response.data,
      'items',
      'Studio exercise media reorder',
    );
    return items
        .map(StudioExerciseMediaItem.fromResponse)
        .toList(growable: false);
  }

  Future<StudioLessonMediaUploadTarget> _requestExerciseMediaUploadTarget({
    required String filename,
    required String mimeType,
    required int sizeBytes,
    required String mediaType,
    required String exerciseId,
  }) async {
    final response = await _client.raw.post<Object?>(
      '/api/exercises/$exerciseId/media-assets/upload-url',
      data: {
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
        'media_type': mediaType,
      },
    );
    return StudioLessonMediaUploadTarget.fromResponse(response.data);
  }
}

class UploadProgress {
  const UploadProgress({required this.sent, required this.total});

  final int sent;
  final int total;

  double get fraction => total == 0 ? 0 : sent / total;
}
