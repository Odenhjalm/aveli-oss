import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class AutomaticMaskTrialSelection {
  const AutomaticMaskTrialSelection({
    required this.candidateVersion,
    required this.classroomId,
    required this.expiresAtMs,
  });

  static const supportedVersion = 'rf-memory-web-v1';
  final String candidateVersion;
  final String classroomId;
  final int expiresAtMs;

  bool isCurrent([DateTime? now]) =>
      candidateVersion == supportedVersion &&
      classroomId.isNotEmpty &&
      expiresAtMs > (now ?? DateTime.now()).millisecondsSinceEpoch;
}

final class VideoEffectsConfiguration {
  const VideoEffectsConfiguration({
    required this.mode,
    required this.blurRadius,
    required this.maxFramesPerSecond,
    this.imageUrl,
    this.backgroundAssetId,
    this.automaticMaskTrial,
  });

  final VirtualBackgroundMode mode;
  final int blurRadius;
  final int maxFramesPerSecond;
  final String? imageUrl;
  final String? backgroundAssetId;
  final AutomaticMaskTrialSelection? automaticMaskTrial;

  void validate() {
    if (mode == VirtualBackgroundMode.unsupported) {
      throw UnsupportedError('Unsupported video effects mode.');
    }
    if (automaticMaskTrial != null && !automaticMaskTrial!.isCurrent()) {
      throw StateError('automatic_mask_trial_expired');
    }
    if (mode == VirtualBackgroundMode.image &&
        (imageUrl == null || imageUrl!.trim().isEmpty)) {
      throw ArgumentError('Background image requires a loadable image URL.');
    }
  }
}

abstract interface class VideoEffectsTrackDriver<Track extends Object> {
  bool get isSupported;
  Future<void> initialize(VideoEffectsConfiguration configuration);
  Future<Track> processTrack(Track rawTrack);
  Future<void> switchTo(VideoEffectsConfiguration configuration);
  Future<void> disposeProcessedTrack(Track track);
  Future<void> dispose();
}

abstract interface class VideoEffectsDriverCleanupStatus {
  bool get hasPendingCleanup;
}

final class VideoEffectsProcessor<Track extends Object>
    implements
        SwitchableVideoProcessor<Track, Track>,
        VideoProcessorCleanupStatus {
  VideoEffectsProcessor({
    required VideoEffectsTrackDriver<Track> driver,
    required VideoEffectsConfiguration configuration,
  }) : _driver = driver,
       _configuration = configuration;

  final VideoEffectsTrackDriver<Track> _driver;
  VideoEffectsConfiguration _configuration;
  bool _initialized = false;
  bool _disposed = false;

  @override
  bool get hasPendingCleanup {
    final driver = _driver;
    return driver is VideoEffectsDriverCleanupStatus &&
        (driver as VideoEffectsDriverCleanupStatus).hasPendingCleanup;
  }

  @override
  VirtualBackgroundMode get mode => _configuration.mode;

  @override
  Future<void> initialize() async {
    _throwIfDisposed();
    if (_initialized) return;
    _configuration.validate();
    if (!_driver.isSupported) {
      throw UnsupportedError('Video effects are unsupported in this runtime.');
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
      throw StateError('VideoEffectsProcessor must be initialized.');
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
  Future<void> switchTo(
    VirtualBackgroundMode mode, {
    String? imageUrl,
    String? backgroundAssetId,
  }) async {
    _throwIfDisposed();
    if (!_initialized) {
      throw StateError('VideoEffectsProcessor must be initialized.');
    }
    final next = VideoEffectsConfiguration(
      mode: mode,
      blurRadius: _configuration.blurRadius,
      maxFramesPerSecond: _configuration.maxFramesPerSecond,
      imageUrl: mode == VirtualBackgroundMode.image ? imageUrl : null,
      backgroundAssetId: mode == VirtualBackgroundMode.image
          ? backgroundAssetId
          : null,
      automaticMaskTrial: _configuration.automaticMaskTrial,
    );
    next.validate();
    await _driver.switchTo(next);
    _configuration = next;
  }

  @override
  Future<void> dispose() async {
    if (_disposed) return;
    await _driver.dispose();
    _disposed = true;
    _initialized = false;
  }

  void _throwIfDisposed() {
    if (_disposed) throw StateError('VideoEffectsProcessor has been disposed.');
  }
}
