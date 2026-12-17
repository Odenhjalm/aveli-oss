import 'package:equatable/equatable.dart';

import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class BackgroundImageAsset extends Equatable {
  const BackgroundImageAsset({
    required this.id,
    required this.imageUrl,
    this.description,
  });

  final String id;
  final String imageUrl;
  final String? description;

  bool get hasLoadableUrl => imageUrl.trim().isNotEmpty;

  @override
  List<Object?> get props => [id, imageUrl, description];
}

bool backgroundImageAssetRequestMatches(
  BackgroundImageAsset? activeAsset,
  BackgroundImageAsset requestedAsset,
) {
  return activeAsset != null &&
      activeAsset.id == requestedAsset.id &&
      activeAsset.imageUrl.trim() == requestedAsset.imageUrl.trim();
}

final class BackgroundImageReplacementConfiguration extends Equatable {
  const BackgroundImageReplacementConfiguration({
    required this.asset,
    required this.maxFramesPerSecond,
  });

  final BackgroundImageAsset asset;
  final int maxFramesPerSecond;

  @override
  List<Object?> get props => [asset, maxFramesPerSecond];
}

abstract interface class BackgroundImageReplacementTrackDriver<
  Track extends Object
> {
  bool get isSupported;

  Future<void> initialize(
    BackgroundImageReplacementConfiguration configuration,
  );

  Future<Track> processTrack(Track rawTrack);

  Future<void> disposeProcessedTrack(Track track);

  Future<void> dispose();
}

final class BackgroundImageReplacementProcessor<Track extends Object>
    implements VideoProcessor<Track, Track> {
  BackgroundImageReplacementProcessor({
    required BackgroundImageReplacementTrackDriver<Track> driver,
    required BackgroundImageReplacementConfiguration configuration,
  }) : _driver = driver,
       _configuration = configuration;

  final BackgroundImageReplacementTrackDriver<Track> _driver;
  final BackgroundImageReplacementConfiguration _configuration;

  bool _initialized = false;
  bool _disposed = false;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.image;

  @override
  Future<void> initialize() async {
    _throwIfDisposed();
    if (_initialized) return;
    if (!_driver.isSupported) {
      throw UnsupportedError(
        'Background image replacement is unsupported in this runtime.',
      );
    }
    if (!_configuration.asset.hasLoadableUrl) {
      throw ArgumentError.value(
        _configuration.asset.imageUrl,
        'asset.imageUrl',
        'Background image replacement requires a loadable image URL.',
      );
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
        'BackgroundImageReplacementProcessor must be initialized before '
        'processing.',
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
      throw StateError(
        'BackgroundImageReplacementProcessor has been disposed.',
      );
    }
  }
}
