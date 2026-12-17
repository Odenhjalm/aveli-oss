import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'video_effects_resource_preparation.dart';

VideoEffectsResourcePreparation createVideoEffectsResourcePreparation() =>
    _WebResourcePreparation();

final class _WebResourcePreparation implements VideoEffectsResourcePreparation {
  JSObject? _handle;
  bool _disposed = false;

  @override
  Future<VideoEffectsPreparationResult> prepare({
    required String key,
    required String imageUrl,
  }) async {
    if (_disposed) return _cancelled;
    try {
      final bridge = globalContext.getProperty<JSObject?>(
        'AveliLiveKitBackgroundBlur'.toJS,
      );
      if (bridge == null) {
        return const VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.unsupported,
          reasonCode: 'video_effects_preparation.unsupported',
        );
      }
      final handle = _handle ??= bridge.callMethod<JSObject>(
        'createResourcePreparation'.toJS,
      );
      final options = <String, String>{
        'key': key,
        'imageUrl': imageUrl,
      }.jsify();
      final value = await handle
          .callMethod<JSPromise<JSObject>>('prepare'.toJS, options)
          .toDart;
      if (_disposed) return _cancelled;
      final phaseName = value.getProperty<JSString>('phase'.toJS).toDart;
      final phase = VideoEffectsPreparationPhase.values.firstWhere(
        (value) => value.name == phaseName,
        orElse: () => VideoEffectsPreparationPhase.failed,
      );
      return VideoEffectsPreparationResult(
        phase: phase,
        reasonCode: value.getProperty<JSString>('reasonCode'.toJS).toDart,
        moduleReady: value.getProperty<JSBoolean>('moduleReady'.toJS).toDart,
        imageDecoded: value.getProperty<JSBoolean>('imageDecoded'.toJS).toDart,
      );
    } catch (_) {
      return _disposed
          ? _cancelled
          : const VideoEffectsPreparationResult(
              phase: VideoEffectsPreparationPhase.failed,
              reasonCode: 'video_effects_preparation.bridge_failed',
            );
    }
  }

  static const _cancelled = VideoEffectsPreparationResult(
    phase: VideoEffectsPreparationPhase.cancelled,
    reasonCode: 'video_effects_preparation.cancelled',
  );

  @override
  void cancel() {
    try {
      _handle?.callMethod<JSAny?>('cancel'.toJS);
    } catch (_) {}
  }

  @override
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    try {
      _handle?.callMethod<JSAny?>('dispose'.toJS);
    } catch (_) {}
    _handle = null;
  }
}
