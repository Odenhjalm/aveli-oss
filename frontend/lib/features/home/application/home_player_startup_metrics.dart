import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';

const _validDashboardReleaseReasons = <String>{
  'first_player_visible',
  'audio_no_ready_items',
  'audio_error',
  'timeout',
};

const kDashboardReleaseTimeout = Duration(seconds: 40);

@immutable
class HomePlayerStartupMetricsState {
  const HomePlayerStartupMetricsState({
    this.homeDashboardMountedAt,
    this.homeAudioSectionMountedAt,
    this.firstPlayerVisibleAt,
    this.firstReadyMediaId,
    this.readyQueueCount = 0,
    this.dashboardReleasedAt,
    this.dashboardReleaseReason,
  });

  final DateTime? homeDashboardMountedAt;
  final DateTime? homeAudioSectionMountedAt;
  final DateTime? firstPlayerVisibleAt;
  final String? firstReadyMediaId;
  final int readyQueueCount;
  final DateTime? dashboardReleasedAt;
  final String? dashboardReleaseReason;

  bool get isPlayerVisible => firstPlayerVisibleAt != null;

  bool get hasHomeDashboardMounted => homeDashboardMountedAt != null;

  bool get shouldRenderDashboardPayloads => dashboardReleasedAt != null;

  int? get elapsedFromDashboardMountMs =>
      _elapsedMs(homeDashboardMountedAt, firstPlayerVisibleAt);

  int? get elapsedFromAudioSectionMountMs =>
      _elapsedMs(homeAudioSectionMountedAt, firstPlayerVisibleAt);

  HomePlayerStartupMetricsState copyWith({
    DateTime? homeDashboardMountedAt,
    DateTime? homeAudioSectionMountedAt,
    DateTime? firstPlayerVisibleAt,
    String? firstReadyMediaId,
    int? readyQueueCount,
    DateTime? dashboardReleasedAt,
    String? dashboardReleaseReason,
  }) {
    return HomePlayerStartupMetricsState(
      homeDashboardMountedAt:
          homeDashboardMountedAt ?? this.homeDashboardMountedAt,
      homeAudioSectionMountedAt:
          homeAudioSectionMountedAt ?? this.homeAudioSectionMountedAt,
      firstPlayerVisibleAt: firstPlayerVisibleAt ?? this.firstPlayerVisibleAt,
      firstReadyMediaId: firstReadyMediaId ?? this.firstReadyMediaId,
      readyQueueCount: readyQueueCount ?? this.readyQueueCount,
      dashboardReleasedAt: dashboardReleasedAt ?? this.dashboardReleasedAt,
      dashboardReleaseReason:
          dashboardReleaseReason ?? this.dashboardReleaseReason,
    );
  }
}

@immutable
class HomeDashboardReleaseObservation {
  const HomeDashboardReleaseObservation({
    required this.hasCurrentEntry,
    required this.currentEntryMediaId,
    required this.readyQueueCount,
    required this.hasAudioRequestError,
    required this.hasAudioSnapshot,
    required this.audioSnapshotHasReadyItems,
  });

  final bool hasCurrentEntry;
  final String? currentEntryMediaId;
  final int readyQueueCount;
  final bool hasAudioRequestError;
  final bool hasAudioSnapshot;
  final bool audioSnapshotHasReadyItems;
}

int? _elapsedMs(DateTime? start, DateTime? end) {
  if (start == null || end == null) {
    return null;
  }
  return end.difference(start).inMilliseconds;
}

class HomePlayerStartupMetricsController
    extends Notifier<HomePlayerStartupMetricsState> {
  Timer? _releaseTimeoutTimer;

  @override
  HomePlayerStartupMetricsState build() {
    ref.onDispose(_cancelReleaseTimeout);
    return const HomePlayerStartupMetricsState();
  }

  void _cancelReleaseTimeout() {
    _releaseTimeoutTimer?.cancel();
    _releaseTimeoutTimer = null;
  }

  void _armReleaseTimeout() {
    _cancelReleaseTimeout();
    _releaseTimeoutTimer = Timer(kDashboardReleaseTimeout, () {
      _releaseTimeoutTimer = null;
      _releaseDashboardAfterAudioTerminal(reason: 'timeout');
    });
  }

  void startHomeDashboardMount({
    DateTime? mountedAt,
    String guardResult = 'unknown',
    bool? canEnterApp,
    String surfaceClass = 'home',
    bool visibleAfterGuard = false,
  }) {
    final resolvedMountedAt = mountedAt ?? DateTime.now();
    state = HomePlayerStartupMetricsState(
      homeDashboardMountedAt: resolvedMountedAt,
    );
    _armReleaseTimeout();
    BootLog.event(
      'boot.home_mount',
      {
        'mounted_at': resolvedMountedAt.toUtc().toIso8601String(),
        'guard_result': guardResult,
        'can_enter_app': canEnterApp,
        'surface_class': surfaceClass,
        'visible_after_guard': visibleAfterGuard,
      },
      phase: BootPhase.homeReady,
      owner: 'home_dashboard_page',
      outcome: 'mounted',
    );
  }

  void markHomeAudioSectionMounted({DateTime? mountedAt}) {
    if (state.homeAudioSectionMountedAt != null) {
      return;
    }
    final resolvedMountedAt = mountedAt ?? DateTime.now();
    state = state.copyWith(homeAudioSectionMountedAt: resolvedMountedAt);
    BootLog.event(
      'boot.home_audio.section_mounted',
      {
        'mounted_at': resolvedMountedAt.toUtc().toIso8601String(),
        'home_dashboard_to_audio_section_mount_ms': _elapsedMs(
          state.homeDashboardMountedAt,
          resolvedMountedAt,
        ),
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_section',
      outcome: 'mounted',
    );
  }

  void requestDashboardReleaseReevaluation(
    HomeDashboardReleaseObservation observation,
  ) {
    if (!state.hasHomeDashboardMounted) {
      return;
    }
    if (state.shouldRenderDashboardPayloads) {
      if (observation.hasCurrentEntry) {
        _recordFirstPlayerVisible(
          mediaId: observation.currentEntryMediaId,
          readyQueueCount: observation.readyQueueCount,
        );
      }
      return;
    }
    if (observation.hasCurrentEntry) {
      _releaseForFirstPlayerVisible(
        mediaId: observation.currentEntryMediaId,
        readyQueueCount: observation.readyQueueCount,
      );
      return;
    }
    if (observation.hasAudioRequestError) {
      _releaseDashboardAfterAudioTerminal(reason: 'audio_error');
      return;
    }
    if (observation.hasAudioSnapshot &&
        !observation.audioSnapshotHasReadyItems) {
      _releaseDashboardAfterAudioTerminal(reason: 'audio_no_ready_items');
    }
  }

  void _releaseForFirstPlayerVisible({
    required String? mediaId,
    required int readyQueueCount,
  }) {
    if (!state.hasHomeDashboardMounted ||
        state.isPlayerVisible ||
        state.dashboardReleasedAt != null) {
      return;
    }
    final visibleState = _recordFirstPlayerVisible(
      mediaId: mediaId,
      readyQueueCount: readyQueueCount,
    );
    if (visibleState == null) {
      return;
    }
    _completeDashboardRelease(
      baseState: visibleState,
      reason: 'first_player_visible',
    );
  }

  HomePlayerStartupMetricsState? _recordFirstPlayerVisible({
    required String? mediaId,
    required int readyQueueCount,
  }) {
    if (!state.hasHomeDashboardMounted || state.isPlayerVisible) {
      return null;
    }
    final isLate = state.dashboardReleasedAt != null;
    final visibleState = state.copyWith(
      firstPlayerVisibleAt: DateTime.now(),
      firstReadyMediaId: mediaId,
      readyQueueCount: readyQueueCount,
    );
    BootLog.event(
      'boot.first_player_visible',
      {
        'first_ready_media_id_present': mediaId?.isNotEmpty == true,
        'ready_queue_count': readyQueueCount,
        'home_dashboard_to_first_player_visible_ms':
            visibleState.elapsedFromDashboardMountMs,
        'home_audio_section_to_first_player_visible_ms':
            visibleState.elapsedFromAudioSectionMountMs,
        'late': isLate,
        if (isLate)
          'released_before_visible_reason': state.dashboardReleaseReason,
      },
      phase: BootPhase.homeReady,
      owner: 'home_player_startup_metrics',
      outcome: isLate ? 'visible_late' : 'visible',
    );
    if (isLate) {
      state = visibleState;
      return null;
    }
    return visibleState;
  }

  void _releaseDashboardAfterAudioTerminal({required String reason}) {
    assert(_validDashboardReleaseReasons.contains(reason));
    if (!state.hasHomeDashboardMounted || state.shouldRenderDashboardPayloads) {
      return;
    }
    _completeDashboardRelease(baseState: state, reason: reason);
  }

  void _completeDashboardRelease({
    required HomePlayerStartupMetricsState baseState,
    required String reason,
  }) {
    assert(_validDashboardReleaseReasons.contains(reason));
    if (!baseState.hasHomeDashboardMounted ||
        state.shouldRenderDashboardPayloads) {
      return;
    }
    _cancelReleaseTimeout();
    final releasedAt = DateTime.now();
    _emitDashboardRelease(reason: reason, releasedAt: releasedAt);
    state = baseState.copyWith(
      dashboardReleasedAt: releasedAt,
      dashboardReleaseReason: reason,
    );
  }

  void _emitDashboardRelease({required String reason, DateTime? releasedAt}) {
    final resolvedReleasedAt = releasedAt ?? DateTime.now();
    final reasonAllowed = _validDashboardReleaseReasons.contains(reason);
    BootLog.event(
      'boot.dashboard_release',
      {
        'release_reason': reason,
        'release_reason_allowed': reasonAllowed,
        'released_at': resolvedReleasedAt.toUtc().toIso8601String(),
      },
      phase: BootPhase.homeReady,
      owner: 'home_player_startup_metrics',
      outcome: 'released',
    );
    HomeEntryViewStartupTrace.dashboardRelease(
      reason: reason,
      reasonAllowed: reasonAllowed,
      releasedAt: resolvedReleasedAt,
    );
  }
}

final homePlayerStartupMetricsProvider =
    NotifierProvider<
      HomePlayerStartupMetricsController,
      HomePlayerStartupMetricsState
    >(HomePlayerStartupMetricsController.new);
