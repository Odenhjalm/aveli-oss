import 'video_effects_resource_preparation_stub.dart'
    if (dart.library.js_interop) 'video_effects_resource_preparation_web.dart'
    as implementation;

enum VideoEffectsPreparationPhase { ready, failed, cancelled, unsupported }

final class VideoEffectsPreparationResult {
  const VideoEffectsPreparationResult({
    required this.phase,
    required this.reasonCode,
    this.moduleReady = false,
    this.imageDecoded = false,
  });

  final VideoEffectsPreparationPhase phase;
  final String reasonCode;
  final bool moduleReady;
  final bool imageDecoded;
}

abstract interface class VideoEffectsResourcePreparation {
  Future<VideoEffectsPreparationResult> prepare({
    required String key,
    required String imageUrl,
  });

  void cancel();
  void dispose();
}

VideoEffectsResourcePreparation createVideoEffectsResourcePreparation() =>
    implementation.createVideoEffectsResourcePreparation();
