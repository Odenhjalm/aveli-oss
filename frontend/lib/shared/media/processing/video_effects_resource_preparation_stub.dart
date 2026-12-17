import 'video_effects_resource_preparation.dart';

VideoEffectsResourcePreparation createVideoEffectsResourcePreparation() =>
    _UnsupportedResourcePreparation();

final class _UnsupportedResourcePreparation
    implements VideoEffectsResourcePreparation {
  bool _disposed = false;

  @override
  Future<VideoEffectsPreparationResult> prepare({
    required String key,
    required String imageUrl,
  }) async => VideoEffectsPreparationResult(
    phase: _disposed
        ? VideoEffectsPreparationPhase.cancelled
        : VideoEffectsPreparationPhase.unsupported,
    reasonCode: _disposed
        ? 'video_effects_preparation.cancelled'
        : 'video_effects_preparation.unsupported',
  );

  @override
  void cancel() {}

  @override
  void dispose() => _disposed = true;
}
