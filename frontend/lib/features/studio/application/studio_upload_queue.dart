import 'dart:async';
import 'dart:math' as math;

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import '../data/studio_repository.dart';
import '../data/studio_models.dart';

enum UploadJobStatus {
  pending,
  uploading,
  processing,
  success,
  failed,
  cancelled,
}

class UploadJob {
  const UploadJob({
    required this.id,
    required this.courseId,
    required this.lessonId,
    required this.filename,
    this.displayName,
    required this.contentType,
    required this.mediaType,
    required this.data,
    required this.createdAt,
    this.status = UploadJobStatus.pending,
    this.progress = 0,
    this.attempts = 0,
    this.maxAttempts = 3,
    this.error,
    this.scheduledAt,
    this.uploadedMedia,
  });

  final String id;
  final String courseId;
  final String lessonId;
  final String filename;
  final String? displayName;
  final String contentType;
  final String mediaType;
  final Uint8List data;
  final DateTime createdAt;
  final UploadJobStatus status;
  final double progress;
  final int attempts;
  final int maxAttempts;
  final String? error;
  final DateTime? scheduledAt;
  final StudioLessonMediaItem? uploadedMedia;

  bool get hasData => data.isNotEmpty;

  UploadJob copyWith({
    UploadJobStatus? status,
    double? progress,
    int? attempts,
    int? maxAttempts,
    String? error,
    bool clearError = false,
    Uint8List? data,
    bool clearData = false,
    DateTime? scheduledAt,
    StudioLessonMediaItem? uploadedMedia,
    bool clearUploadedMedia = false,
  }) {
    return UploadJob(
      id: id,
      courseId: courseId,
      lessonId: lessonId,
      filename: filename,
      displayName: displayName,
      contentType: contentType,
      mediaType: mediaType,
      data: clearData ? Uint8List(0) : (data ?? this.data),
      createdAt: createdAt,
      status: status ?? this.status,
      progress: progress ?? this.progress,
      attempts: attempts ?? this.attempts,
      maxAttempts: maxAttempts ?? this.maxAttempts,
      error: clearError ? null : (error ?? this.error),
      scheduledAt: scheduledAt,
      uploadedMedia: clearUploadedMedia
          ? null
          : (uploadedMedia ?? this.uploadedMedia),
    );
  }
}

class UploadQueueNotifier extends StateNotifier<List<UploadJob>> {
  UploadQueueNotifier(this._repo) : super(const []);

  final StudioRepository _repo;
  final Map<String, CancelToken> _activeTokens = {};
  final Map<String, Timer> _pipelinePollTimers = {};
  Timer? _scheduledTimer;
  bool _isProcessing = false;
  bool _disposed = false;
  static const _uuid = Uuid();
  static const _pipelinePollInterval = Duration(seconds: 5);

  String enqueueUpload({
    required String courseId,
    required String lessonId,
    required Uint8List data,
    required String filename,
    String? displayName,
    required String contentType,
    required String mediaType,
  }) {
    if (_disposed) {
      throw StateError('Upload queue is not available');
    }
    if (data.isEmpty) {
      throw StateError('Filinnehållet är tomt för $filename.');
    }
    if (kDebugMode) {
      debugPrint(
        'enqueueUpload: lesson=$lessonId filename=$filename bytes=${data.length} contentType=$contentType',
      );
    }
    final id = _uuid.v4();
    final job = UploadJob(
      id: id,
      courseId: courseId,
      lessonId: lessonId,
      filename: filename,
      displayName: displayName,
      contentType: contentType,
      mediaType: mediaType,
      data: data,
      createdAt: DateTime.now(),
    );
    state = [...state, job];
    _processQueue();
    _trimHistory();
    return id;
  }

  void cancelUpload(String id) {
    if (_disposed) return;
    _cancelPipelinePolling(id);
    final token = _activeTokens[id];
    if (token != null && !token.isCancelled) {
      token.cancel('cancelled-by-user');
      return;
    }
    _updateJob(
      id,
      (job) => job.copyWith(status: UploadJobStatus.cancelled, clearData: true),
    );
  }

  void retryUpload(String id) {
    if (_disposed) return;
    _cancelPipelinePolling(id);
    _updateJob(id, (job) {
      if (_isTerminalPipelineFailure(job)) {
        throw StateError('Failed media processing is terminal.');
      }
      final resetJob = job.copyWith(
        status: UploadJobStatus.pending,
        progress: 0,
        attempts: 0,
        clearError: true,
        scheduledAt: null,
        clearUploadedMedia: true,
      );
      if (!resetJob.hasData) {
        throw StateError('Upload data not available for retry.');
      }
      return resetJob;
    });
    _processQueue();
  }

  void removeJob(String id) {
    if (_disposed) return;
    _cancelPipelinePolling(id);
    state = state.where((job) => job.id != id).toList(growable: false);
  }

  Future<void> _processQueue() async {
    if (_disposed || _isProcessing) return;
    final job = _nextReadyJob();
    if (job == null) return;
    _isProcessing = true;
    try {
      await _runJob(job);
    } finally {
      _isProcessing = false;
      if (!_disposed) {
        _processQueue();
      }
    }
  }

  UploadJob? _nextReadyJob() {
    final now = DateTime.now();
    UploadJob? candidate;
    Duration? earliestDelay;

    for (final job in state) {
      if (job.status != UploadJobStatus.pending) continue;
      if (job.scheduledAt == null || !job.scheduledAt!.isAfter(now)) {
        candidate = job;
        break;
      } else {
        final delay = job.scheduledAt!.difference(now);
        if (earliestDelay == null || delay < earliestDelay) {
          earliestDelay = delay;
        }
      }
    }

    if (candidate != null) {
      _scheduledTimer?.cancel();
      _scheduledTimer = null;
      return candidate;
    }

    if (earliestDelay != null) {
      _scheduledTimer?.cancel();
      _scheduledTimer = Timer(earliestDelay, () {
        _scheduledTimer = null;
        if (!_disposed) {
          _processQueue();
        }
      });
    }
    return null;
  }

  Future<void> _runJob(UploadJob job) async {
    final token = CancelToken();
    _activeTokens[job.id] = token;

    _updateJob(
      job.id,
      (current) => current.copyWith(
        status: UploadJobStatus.uploading,
        progress: 0,
        attempts: current.attempts + 1,
        clearError: true,
        scheduledAt: null,
      ),
    );

    try {
      final uploadedMedia = await _repo.uploadLessonMedia(
        lessonId: job.lessonId,
        data: job.data,
        filename: job.filename,
        contentType: job.contentType,
        mediaType: job.mediaType,
        cancelToken: token,
        onProgress: (progress) {
          final fraction = progress.fraction.clamp(0.0, 1.0);
          _updateJob(job.id, (current) => current.copyWith(progress: fraction));
        },
      );

      if (_isTerminalPlacementFailure(uploadedMedia)) {
        _updateJob(
          job.id,
          (current) => current.copyWith(
            status: UploadJobStatus.failed,
            progress: 1,
            error: 'Bearbetningen misslyckades.',
            clearData: true,
            scheduledAt: null,
            uploadedMedia: uploadedMedia,
          ),
        );
      } else if (_requiresAudioPipelinePolling(uploadedMedia)) {
        _updateJob(
          job.id,
          (current) => current.copyWith(
            status: UploadJobStatus.processing,
            progress: 1,
            clearData: true,
            scheduledAt: null,
            uploadedMedia: uploadedMedia,
          ),
        );
        _startPipelinePolling(job.id);
      } else {
        _updateJob(
          job.id,
          (current) => current.copyWith(
            status: UploadJobStatus.success,
            progress: 1,
            clearData: true,
            scheduledAt: null,
            uploadedMedia: uploadedMedia,
          ),
        );
      }
    } on DioException catch (e) {
      if (CancelToken.isCancel(e) || token.isCancelled) {
        _updateJob(
          job.id,
          (current) => current.copyWith(
            status: UploadJobStatus.cancelled,
            clearData: true,
            error: 'Avbruten',
          ),
        );
      } else {
        final friendly = _friendlyErrorMessage(e);
        _handleFailure(job.id, friendly, statusCode: e.response?.statusCode);
      }
    } catch (e) {
      _handleFailure(job.id, e.toString());
    } finally {
      _activeTokens.remove(job.id);
    }
  }

  bool _requiresAudioPipelinePolling(StudioLessonMediaItem media) {
    if (media.mediaType == 'audio') {
      return media.isPendingPipelineState;
    }
    if (media.mediaType == 'video') {
      return !media.hasReadyResolvedMedia && !media.isFailedPipelineState;
    }
    return false;
  }

  bool _isTerminalPlacementFailure(StudioLessonMediaItem media) {
    return (media.mediaType == 'audio' || media.mediaType == 'video') &&
        media.isFailedPipelineState;
  }

  bool _isTerminalPipelineFailure(UploadJob job) {
    final media = job.uploadedMedia;
    return media != null && _isTerminalPlacementFailure(media);
  }

  void _startPipelinePolling(String jobId) {
    _cancelPipelinePolling(jobId);
    unawaited(_pollPipelineStatus(jobId));
    _pipelinePollTimers[jobId] = Timer.periodic(_pipelinePollInterval, (_) {
      unawaited(_pollPipelineStatus(jobId));
    });
  }

  void _cancelPipelinePolling(String jobId) {
    _pipelinePollTimers.remove(jobId)?.cancel();
  }

  Future<void> _pollPipelineStatus(String jobId) async {
    if (_disposed) return;
    final job = _jobById(jobId);
    if (job == null || job.status != UploadJobStatus.processing) {
      _cancelPipelinePolling(jobId);
      return;
    }
    final lessonMediaId = job.uploadedMedia?.lessonMediaId.trim();
    if (lessonMediaId == null || lessonMediaId.isEmpty) {
      _cancelPipelinePolling(jobId);
      _updateJob(
        jobId,
        (current) => current.copyWith(
          status: UploadJobStatus.failed,
          error: 'Kanonisk mediaidentitet saknas.',
        ),
      );
      return;
    }

    try {
      final placements = await _repo.fetchLessonMediaPlacements([
        lessonMediaId,
      ]);
      if (_disposed) return;
      if (placements.isEmpty) {
        return;
      }
      final media = placements.first;
      if (_isTerminalPlacementFailure(media)) {
        _cancelPipelinePolling(jobId);
        _updateJob(
          jobId,
          (current) => current.copyWith(
            status: UploadJobStatus.failed,
            error: 'Bearbetningen misslyckades.',
            uploadedMedia: media,
          ),
        );
        return;
      }
      if (media.hasReadyResolvedMedia) {
        _cancelPipelinePolling(jobId);
        _updateJob(
          jobId,
          (current) => current.copyWith(
            status: UploadJobStatus.success,
            clearError: true,
            uploadedMedia: media,
          ),
        );
        return;
      }
      _updateJob(jobId, (current) => current.copyWith(uploadedMedia: media));
    } catch (error) {
      if (kDebugMode) {
        debugPrint('media pipeline polling failed: job=$jobId error=$error');
      }
    }
  }

  void _handleFailure(String jobId, String message, {int? statusCode}) {
    if (_disposed) return;
    final job = _jobById(jobId);
    if (job == null) return;

    if (kDebugMode) {
      debugPrint(
        'upload failure: job=$jobId status=$statusCode message=$message attempts=${job.attempts}',
      );
    }

    final normalizedMessage = switch (statusCode) {
      401 =>
        'Sessionen har gått ut. Logga in igen för att fortsätta ladda upp.',
      403 => 'Du har inte behörighet att ladda upp till den här lektionen.',
      422 =>
        'Uppladdningen kunde inte valideras. Kontrollera filen och försök igen.',
      _ => message,
    };

    if (statusCode == 401) {
      _updateJob(
        jobId,
        (current) => current.copyWith(
          status: UploadJobStatus.failed,
          error: normalizedMessage,
          clearData: true,
        ),
      );
      return;
    }
    if (statusCode == 403 || statusCode == 422) {
      _updateJob(
        jobId,
        (current) => current.copyWith(
          status: UploadJobStatus.failed,
          error: normalizedMessage,
        ),
      );
      return;
    }
    if (job.attempts >= job.maxAttempts) {
      _updateJob(
        jobId,
        (current) => current.copyWith(
          status: UploadJobStatus.failed,
          error: normalizedMessage,
        ),
      );
      return;
    }
    final computed = math.pow(2, job.attempts).toInt();
    final backoffSeconds = switch (computed) {
      < 1 => 1,
      > 30 => 30,
      _ => computed,
    };
    final scheduledAt = DateTime.now().add(Duration(seconds: backoffSeconds));
    _updateJob(
      jobId,
      (current) => current.copyWith(
        status: UploadJobStatus.pending,
        progress: 0,
        error: normalizedMessage,
        scheduledAt: scheduledAt,
      ),
    );
    Future.delayed(Duration(seconds: backoffSeconds), () {
      if (!_disposed) {
        _processQueue();
      }
    });
  }

  String _friendlyErrorMessage(DioException error) {
    final status = error.response?.statusCode;
    if (kDebugMode) {
      debugPrint(
        'upload error raw status=$status data=${error.response?.data}',
      );
    }
    if (status == 401) {
      return 'Sessionen har gått ut. Logga in igen för att fortsätta.';
    }
    if (status == 403) {
      return 'Du har inte behörighet att ladda upp till den här lektionen.';
    }
    if (status == 422) {
      return 'Uppladdningen kunde inte valideras. Kontrollera filen och försök igen.';
    }
    if (status != null && status >= 500) {
      return 'Serverfel. Försök igen senare.';
    }
    return 'Något gick fel. Försök igen.';
  }

  void _updateJob(String id, UploadJob Function(UploadJob) updater) {
    if (_disposed) return;
    final index = state.indexWhere((job) => job.id == id);
    if (index == -1) return;
    final updated = updater(state[index]);
    final newList = [...state];
    newList[index] = updated;
    state = newList;
  }

  void _trimHistory() {
    if (_disposed) return;
    final threshold = DateTime.now().subtract(const Duration(minutes: 10));
    state = state
        .where((job) {
          if (job.status == UploadJobStatus.success ||
              job.status == UploadJobStatus.cancelled) {
            return job.createdAt.isAfter(threshold);
          }
          return true;
        })
        .toList(growable: false);
  }

  @override
  void dispose() {
    if (_disposed) {
      return;
    }
    _disposed = true;
    for (final token in _activeTokens.values) {
      if (!token.isCancelled) {
        token.cancel('disposed');
      }
    }
    _activeTokens.clear();
    for (final timer in _pipelinePollTimers.values) {
      timer.cancel();
    }
    _pipelinePollTimers.clear();
    _scheduledTimer?.cancel();
    super.dispose();
  }

  UploadJob? _jobById(String id) {
    for (final job in state) {
      if (job.id == id) return job;
    }
    return null;
  }
}
