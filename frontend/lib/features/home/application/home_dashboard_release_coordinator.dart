import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';

final homeDashboardReleaseCoordinatorProvider = Provider<void>((ref) {
  var disposed = false;
  ref.onDispose(() {
    disposed = true;
  });

  void requestReevaluation() {
    final audioState = ref.read(homeAudioProvider);
    final audioSnapshot = audioState.valueOrNull;
    final sessionState = ref.read(homeAudioSessionControllerProvider);
    final currentEntry = sessionState.currentEntry;

    ref
        .read(homePlayerStartupMetricsProvider.notifier)
        .requestDashboardReleaseReevaluation(
          HomeDashboardReleaseObservation(
            hasCurrentEntry: currentEntry != null,
            currentEntryMediaId: currentEntry?.mediaId,
            readyQueueCount: sessionState.queue.length,
            hasAudioRequestError: audioState.hasError,
            hasAudioSnapshot: audioSnapshot != null,
            audioSnapshotHasReadyItems:
                audioSnapshot?.items.any((item) => item.isReady) ?? false,
          ),
        );
  }

  void scheduleReevaluation() {
    scheduleMicrotask(() {
      if (disposed) {
        return;
      }
      requestReevaluation();
    });
  }

  ref.listen<HomePlayerStartupMetricsState>(
    homePlayerStartupMetricsProvider,
    (previous, next) => scheduleReevaluation(),
    fireImmediately: true,
  );
  ref.listen<AsyncValue<HomeAudioState>>(
    homeAudioProvider,
    (previous, next) => scheduleReevaluation(),
    fireImmediately: true,
  );
  ref.listen<HomeAudioSessionState>(
    homeAudioSessionControllerProvider,
    (previous, next) => scheduleReevaluation(),
    fireImmediately: true,
  );
});
