import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';

final ambientMediaAudioRuntimeBridgeProvider =
    NotifierProvider<AmbientMediaAudioRuntimeBridge, void>(
      AmbientMediaAudioRuntimeBridge.new,
    );

class AmbientMediaAudioRuntimeBridge extends Notifier<void> {
  bool _bridgeDisposed = false;

  @override
  void build() {
    _bridgeDisposed = false;
    ref.onDispose(() {
      _bridgeDisposed = true;
    });

    ref.listen<AmbientMediaRuntimeState>(ambientMediaRuntimeStateProvider, (
      previous,
      next,
    ) {
      if (!ref.read(homeAudioSessionRuntimeRegistryProvider).isMounted) {
        return;
      }
      if (next.shouldDispose) {
        unawaited(_disposeAmbientHomeAudioSession(ref, () => _bridgeDisposed));
        return;
      }
      if (!next.canPlayAmbient) {
        unawaited(_pauseAmbientHomeAudioSession(ref));
      }
    });
  }
}

Future<void> _pauseAmbientHomeAudioSession(Ref ref) async {
  await ref.read(homeAudioSessionControllerProvider.notifier).pause();
}

Future<void> _disposeAmbientHomeAudioSession(
  Ref ref,
  bool Function() bridgeDisposed,
) async {
  final controller = ref.read(homeAudioSessionControllerProvider.notifier);
  await controller.resetSession(adoptStaged: false);
  if (bridgeDisposed()) {
    return;
  }
  ref.invalidate(homeAudioSessionControllerProvider);
}
