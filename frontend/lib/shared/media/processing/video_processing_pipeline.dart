import 'dart:async';

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';

enum VirtualBackgroundMode { none, blur, image, unsupported }

final class VideoProcessingContext<RawTrack extends Object> {
  const VideoProcessingContext({
    required this.trackId,
    required this.deviceId,
    required this.rawTrack,
  });

  final String trackId;
  final String deviceId;
  final RawTrack rawTrack;
}

typedef DisposeProcessedVideoTrack<ProcessedTrack extends Object> =
    FutureOr<void> Function(ProcessedTrack track);

final class VideoProcessorResult<
  RawTrack extends Object,
  ProcessedTrack extends Object
> {
  VideoProcessorResult({
    required this.context,
    required this.processedTrack,
    required VirtualBackgroundMode mode,
    required this.preservesRawTrackIdentity,
    DisposeProcessedVideoTrack<ProcessedTrack>? disposeProcessedTrack,
  }) : _mode = mode,
       _disposeProcessedTrack = disposeProcessedTrack;

  final VideoProcessingContext<RawTrack> context;
  final ProcessedTrack processedTrack;
  VirtualBackgroundMode _mode;
  VirtualBackgroundMode get mode => _mode;
  final bool preservesRawTrackIdentity;

  final DisposeProcessedVideoTrack<ProcessedTrack>? _disposeProcessedTrack;
  bool _disposed = false;
  Future<void>? _pendingDispose;

  String get trackId => context.trackId;

  String get deviceId => context.deviceId;

  RawTrack get rawTrack => context.rawTrack;

  Future<void> disposeProcessedTrack() {
    if (_disposed) return Future<void>.value();
    final pending = _pendingDispose;
    if (pending != null) return pending;
    final operation = Future<void>.sync(() async {
      await _disposeProcessedTrack?.call(processedTrack);
      _disposed = true;
    });
    _pendingDispose = operation;
    return operation.whenComplete(() => _pendingDispose = null);
  }
}

abstract interface class VideoProcessor<
  RawTrack extends Object,
  ProcessedTrack extends Object
> {
  VirtualBackgroundMode get mode;

  Future<void> initialize();

  Future<VideoProcessorResult<RawTrack, ProcessedTrack>> process(
    VideoProcessingContext<RawTrack> context,
  );

  Future<void> dispose();
}

abstract interface class VideoProcessorCleanupStatus {
  bool get hasPendingCleanup;
}

abstract interface class SwitchableVideoProcessor<
  RawTrack extends Object,
  ProcessedTrack extends Object
>
    implements VideoProcessor<RawTrack, ProcessedTrack> {
  Future<void> switchTo(
    VirtualBackgroundMode mode, {
    String? imageUrl,
    String? backgroundAssetId,
  });
}

final class NoneProcessor<Track extends Object>
    implements VideoProcessor<Track, Track> {
  bool _initialized = false;
  bool _disposed = false;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.none;

  @override
  Future<void> initialize() async {
    if (_disposed) {
      throw StateError('NoneProcessor has been disposed.');
    }
    _initialized = true;
  }

  @override
  Future<VideoProcessorResult<Track, Track>> process(
    VideoProcessingContext<Track> context,
  ) async {
    if (_disposed) {
      throw StateError('NoneProcessor has been disposed.');
    }
    if (!_initialized) {
      throw StateError('NoneProcessor must be initialized before processing.');
    }
    return VideoProcessorResult<Track, Track>(
      context: context,
      processedTrack: context.rawTrack,
      mode: mode,
      preservesRawTrackIdentity: true,
    );
  }

  @override
  Future<void> dispose() async {
    _disposed = true;
    _initialized = false;
  }
}

final class VideoProcessingPipeline<
  RawTrack extends Object,
  ProcessedTrack extends Object
> {
  VideoProcessingPipeline({
    required VideoProcessor<RawTrack, ProcessedTrack> processor,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) : _activeProcessor = processor,
       _diagnosticsSink = diagnosticsSink;

  static VideoProcessingPipeline<Track, Track> none<Track extends Object>({
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) {
    return VideoProcessingPipeline<Track, Track>(
      processor: NoneProcessor<Track>(),
      diagnosticsSink: diagnosticsSink,
    );
  }

  VideoProcessor<RawTrack, ProcessedTrack> _activeProcessor;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  VideoProcessorResult<RawTrack, ProcessedTrack>? _currentResult;
  bool _activeProcessorInitialized = false;
  bool _disposed = false;
  Future<void>? _pendingOperation;

  VirtualBackgroundMode get activeMode => _activeProcessor.mode;

  int get activeProcessorCount => 1;

  bool get hasPendingCleanup {
    final processor = _activeProcessor;
    return processor is VideoProcessorCleanupStatus &&
        (processor as VideoProcessorCleanupStatus).hasPendingCleanup;
  }

  bool get isDisposed => _disposed;

  VideoProcessorResult<RawTrack, ProcessedTrack>? get currentResult {
    return _currentResult;
  }

  Future<VideoProcessorResult<RawTrack, ProcessedTrack>> process(
    VideoProcessingContext<RawTrack> context,
  ) => _serialize(() => _process(context));

  Future<VideoProcessorResult<RawTrack, ProcessedTrack>> _process(
    VideoProcessingContext<RawTrack> context,
  ) async {
    _throwIfDisposed();
    final stopwatch = Stopwatch()..start();
    await _ensureActiveProcessorInitialized();
    await _clearCurrentResult();
    try {
      final result = await _activeProcessor.process(context);
      _currentResult = result;
      _emit(
        'teacher_presence_processor_process_completed',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'track_id': context.trackId,
          'processor_mode': _modeName(_activeProcessor.mode),
          'result_mode': _modeName(result.mode),
          'preserves_raw_track_identity': result.preservesRawTrackIdentity,
        },
      );
      return result;
    } catch (error) {
      _currentResult = null;
      _emit(
        'teacher_presence_processor_process_failed',
        boundary: 'processor_execution',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          'track_id': context.trackId,
          'processor_mode': _modeName(_activeProcessor.mode),
          'failure_class': error.runtimeType.toString(),
        },
      );
      rethrow;
    }
  }

  Future<void> replaceProcessor(
    VideoProcessor<RawTrack, ProcessedTrack> processor,
  ) => _serialize(() => _replaceProcessor(processor));

  Future<void> _replaceProcessor(
    VideoProcessor<RawTrack, ProcessedTrack> processor,
  ) async {
    _throwIfDisposed();
    if (identical(processor, _activeProcessor)) return;
    final previousMode = _activeProcessor.mode;
    final nextMode = processor.mode;
    final stopwatch = Stopwatch()..start();
    await _clearCurrentResult();
    await _activeProcessor.dispose();
    _activeProcessor = processor;
    _activeProcessorInitialized = false;
    await _ensureActiveProcessorInitialized();
    _emit(
      'teacher_presence_processor_replaced',
      boundary: 'processor_selection',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'success',
      data: <String, Object?>{
        'previous_mode': _modeName(previousMode),
        'next_mode': _modeName(nextMode),
      },
    );
  }

  Future<bool> switchTo(
    VirtualBackgroundMode mode, {
    String? imageUrl,
    String? backgroundAssetId,
  }) => _serialize(
    () => _switchTo(
      mode,
      imageUrl: imageUrl,
      backgroundAssetId: backgroundAssetId,
    ),
  );

  Future<bool> _switchTo(
    VirtualBackgroundMode mode, {
    String? imageUrl,
    String? backgroundAssetId,
  }) async {
    _throwIfDisposed();
    final processor = _activeProcessor;
    if (processor is! SwitchableVideoProcessor<RawTrack, ProcessedTrack>) {
      return false;
    }
    await processor.switchTo(
      mode,
      imageUrl: imageUrl,
      backgroundAssetId: backgroundAssetId,
    );
    _currentResult?._mode = processor.mode;
    return true;
  }

  Future<void> clearProcessedTrack() => _serialize(_clearProcessedTrack);

  Future<void> _clearProcessedTrack() async {
    if (_disposed) return;
    await _clearCurrentResult();
  }

  Future<void> dispose() => _serialize(_dispose);

  Future<void> _dispose() async {
    if (_disposed) return;
    await _clearCurrentResult();
    await _activeProcessor.dispose();
    _activeProcessorInitialized = false;
    _disposed = true;
  }

  Future<T> _serialize<T>(Future<T> Function() operation) {
    final result = (_pendingOperation ?? Future<void>.value()).then(
      (_) => operation(),
    );
    late final Future<void> pending;
    void clearPending() {
      if (identical(_pendingOperation, pending)) _pendingOperation = null;
    }

    pending = result.then<void>(
      (_) => clearPending(),
      onError: (Object _, StackTrace _) => clearPending(),
    );
    _pendingOperation = pending;
    return result;
  }

  Future<void> _ensureActiveProcessorInitialized() async {
    if (_activeProcessorInitialized) return;
    final stopwatch = Stopwatch()..start();
    try {
      await _activeProcessor.initialize();
      _activeProcessorInitialized = true;
      _emit(
        'teacher_presence_processor_initialized',
        boundary: 'processor_init',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'processor_mode': _modeName(_activeProcessor.mode),
        },
      );
    } catch (error) {
      _emit(
        'teacher_presence_processor_initialization_failed',
        boundary: 'processor_init',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          'processor_mode': _modeName(_activeProcessor.mode),
          'failure_class': error.runtimeType.toString(),
        },
      );
      rethrow;
    }
  }

  Future<void> _clearCurrentResult() async {
    final result = _currentResult;
    if (result == null) return;
    await result.disposeProcessedTrack();
    if (identical(_currentResult, result)) _currentResult = null;
  }

  void _throwIfDisposed() {
    if (_disposed) {
      throw StateError('VideoProcessingPipeline has been disposed.');
    }
  }

  void _emit(
    String eventName, {
    required String boundary,
    required Map<String, Object?> data,
    int? durationMs,
    String outcome = 'mark',
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: eventName,
        boundary: boundary,
        durationMs: durationMs,
        outcome: outcome,
        data: data,
      ),
    );
  }
}

String _modeName(VirtualBackgroundMode mode) {
  return switch (mode) {
    VirtualBackgroundMode.none => 'none',
    VirtualBackgroundMode.blur => 'blur',
    VirtualBackgroundMode.image => 'image',
    VirtualBackgroundMode.unsupported => 'unsupported',
  };
}
