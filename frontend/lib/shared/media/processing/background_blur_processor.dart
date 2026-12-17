import 'package:equatable/equatable.dart';

import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class BackgroundBlurConfiguration extends Equatable {
  const BackgroundBlurConfiguration({
    required this.blurRadius,
    required this.maxFramesPerSecond,
  });

  final int blurRadius;
  final int maxFramesPerSecond;

  @override
  List<Object?> get props => [blurRadius, maxFramesPerSecond];
}

abstract interface class BackgroundBlurTrackDriver<Track extends Object> {
  bool get isSupported;

  Future<void> initialize(BackgroundBlurConfiguration configuration);

  Future<Track> processTrack(Track rawTrack);

  Future<void> disposeProcessedTrack(Track track);

  Future<void> dispose();
}

final class BackgroundBlurProcessor<Track extends Object>
    implements VideoProcessor<Track, Track> {
  BackgroundBlurProcessor({
    required BackgroundBlurTrackDriver<Track> driver,
    required BackgroundBlurConfiguration configuration,
  }) : _driver = driver,
       _configuration = configuration;

  final BackgroundBlurTrackDriver<Track> _driver;
  final BackgroundBlurConfiguration _configuration;

  bool _initialized = false;
  bool _disposed = false;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.blur;

  @override
  Future<void> initialize() async {
    _throwIfDisposed();
    if (_initialized) return;
    if (!_driver.isSupported) {
      throw UnsupportedError('Background blur is unsupported in this runtime.');
    }
    await _driver.initialize(_configuration);
    _initialized = true;
  }

  @override
  Future<VideoProcessorResult<Track, Track>> process(
    VideoProcessingContext<Track> context,
  ) async {
    _throwIfDisposed();
    if (!_initialized) {
      throw StateError(
        'BackgroundBlurProcessor must be initialized before processing.',
      );
    }
    final processedTrack = await _driver.processTrack(context.rawTrack);
    return VideoProcessorResult<Track, Track>(
      context: context,
      processedTrack: processedTrack,
      mode: mode,
      preservesRawTrackIdentity: false,
      disposeProcessedTrack: _driver.disposeProcessedTrack,
    );
  }

  @override
  Future<void> dispose() async {
    if (_disposed) return;
    _disposed = true;
    _initialized = false;
    await _driver.dispose();
  }

  void _throwIfDisposed() {
    if (_disposed) {
      throw StateError('BackgroundBlurProcessor has been disposed.');
    }
  }
}
