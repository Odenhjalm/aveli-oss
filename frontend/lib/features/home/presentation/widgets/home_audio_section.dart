import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/inline_audio_player.dart';

const double _homeAudioLogoColumnWidth = 92;
const double _homeAudioLogoColumnGap = 10;
const double _homeAudioTrackListInset =
    _homeAudioLogoColumnWidth + _homeAudioLogoColumnGap;
const double _homeAudioTrackListMaxHeight = 240;

class HomeAudioSection extends ConsumerStatefulWidget {
  const HomeAudioSection({super.key});

  @override
  ConsumerState<HomeAudioSection> createState() => _HomeAudioSectionState();
}

class _HomeAudioSectionState extends ConsumerState<HomeAudioSection> {
  ProviderSubscription<AsyncValue<HomeAudioState>>? _audioSub;
  ProviderSubscription<HomeAudioSessionState>? _sessionSub;
  ProviderSubscription<AmbientMediaRuntimeState>? _runtimeSub;
  final ScrollController _trackListScrollController = ScrollController();
  bool _trackListExpanded = false;

  bool _emptySnapshotSelfHealScheduled = false;

  @override
  void initState() {
    super.initState();
    final mountedAt = DateTime.now();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) {
        return;
      }
      ref
          .read(homePlayerStartupMetricsProvider.notifier)
          .markHomeAudioSectionMounted(mountedAt: mountedAt);
      _audioSub = ref.listenManual<AsyncValue<HomeAudioState>>(
        homeAudioProvider,
        (previous, next) {
          final snapshot = next.valueOrNull;
          if (snapshot == null) {
            return;
          }
          unawaited(
            ref
                .read(homeAudioSessionControllerProvider.notifier)
                .hydrateQueue(snapshot.items),
          );
          _maybeScheduleEmptySnapshotSelfHeal(snapshot);
        },
        fireImmediately: true,
      );
    });
    _sessionSub = ref.listenManual<HomeAudioSessionState>(
      homeAudioSessionControllerProvider,
      (previous, next) {
        if (next.queue.isNotEmpty) {
          return;
        }
        _maybeRehydrateEmptyQueue(previousQueueCount: previous?.queue.length);
      },
    );
    _runtimeSub = ref.listenManual<AmbientMediaRuntimeState>(
      ambientMediaRuntimeStateProvider,
      (previous, next) {
        if (previous == null || !previous.shouldDispose || next.shouldDispose) {
          return;
        }
        if (ref.read(homeAudioSessionControllerProvider).queue.isNotEmpty) {
          return;
        }
        _maybeRehydrateEmptyQueue(previousQueueCount: 0);
      },
    );
  }

  void _maybeRehydrateEmptyQueue({required int? previousQueueCount}) {
    if (ref.read(ambientMediaRuntimeStateProvider).shouldDispose) {
      return;
    }
    final snapshot = ref.read(homeAudioProvider).valueOrNull;
    if (snapshot == null || !snapshot.items.any((item) => item.isReady)) {
      return;
    }
    BootLog.event(
      'boot.home_audio.queue_rehydrated_after_reset',
      <String, Object?>{
        'previous_queue_count': previousQueueCount ?? 0,
        'ready_item_count': snapshot.items
            .where((item) => item.isReady)
            .length,
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_section',
      outcome: 'start',
    );
    unawaited(
      ref
          .read(homeAudioSessionControllerProvider.notifier)
          .hydrateQueue(snapshot.items),
    );
  }

  void _maybeScheduleEmptySnapshotSelfHeal(HomeAudioState snapshot) {
    if (_emptySnapshotSelfHealScheduled) {
      return;
    }
    if (snapshot.items.isEmpty) {
      return;
    }
    if (snapshot.items.any((item) => item.isReady)) {
      return;
    }
    _emptySnapshotSelfHealScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) {
        return;
      }
      BootLog.event(
        'boot.home_audio.empty_snapshot_self_heal',
        <String, Object?>{
          'item_count': snapshot.items.length,
          'ready_item_count': 0,
          'attempt': 1,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_section',
        outcome: 'start',
      );
      unawaited(ref.read(homeAudioProvider.notifier).refresh(silent: true));
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void dispose() {
    _audioSub?.close();
    _sessionSub?.close();
    _runtimeSub?.close();
    _trackListScrollController.dispose();
    super.dispose();
  }

  void _retryPlayback(
    HomeAudioSessionController controller,
    HomeAudioSessionState sessionState,
  ) {
    final currentIndex = sessionState.currentIndex;
    unawaited(() async {
      await ref.read(homeAudioProvider.notifier).refresh();
      if (!mounted || currentIndex == null) {
        return;
      }
      await controller.reselectIndex(currentIndex);
    }());
  }

  void _toggleTrackList(List<HomeAudioQueueEntry> queue) {
    if (queue.isEmpty) {
      return;
    }
    final willExpand = !_trackListExpanded;
    setState(() {
      _trackListExpanded = willExpand;
    });
    if (willExpand) {
      unawaited(ref.read(homeAudioProvider.notifier).refresh(silent: true));
    }
  }

  @override
  Widget build(BuildContext context) {
    final asyncState = ref.watch(homeAudioProvider);
    final sessionState = ref.watch(homeAudioSessionControllerProvider);
    final controller = ref.read(homeAudioSessionControllerProvider.notifier);

    if (!sessionState.hasQueue && asyncState.valueOrNull == null) {
      if (asyncState.isLoading) {
        return const _HomeAudioPendingCard();
      }
      return _HomeAudioErrorCard(
        onRetry: () => ref.read(homeAudioProvider.notifier).refresh(),
      );
    }

    final queue = sessionState.queue;
    final selectedEntry = sessionState.currentEntry;
    final logoSet = asyncState.valueOrNull?.homeplayerLogo;
    final logoUrl = _trackListExpanded
        ? logoSet?.open.resolvedUrl
        : logoSet?.closed.resolvedUrl;
    final theme = Theme.of(context);

    return GlassCard(
      padding: const EdgeInsets.fromLTRB(10, 8, 10, 8),
      opacity: 0.14,
      sigmaX: 5,
      sigmaY: 5,
      borderColor: theme.colorScheme.primary.withValues(alpha: 0.18),
      child: Column(
        key: const ValueKey('home-audio-section'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              SizedBox(
                width: _homeAudioLogoColumnWidth,
                child: Center(
                  child: MouseRegion(
                    key: const ValueKey('home-audio-logo'),
                    cursor: queue.isEmpty
                        ? MouseCursor.defer
                        : SystemMouseCursors.click,
                    child: GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      onTap: queue.isEmpty
                          ? null
                          : () => _toggleTrackList(queue),
                      child: Semantics(
                        button: queue.isNotEmpty,
                        toggled: _trackListExpanded,
                        label: 'Home-spelare',
                        child: SizedBox(
                          width: _homeAudioLogoColumnWidth,
                          height: 72,
                          child: logoUrl == null
                              ? const SizedBox.shrink()
                              : Image.network(
                                  logoUrl,
                                  fit: BoxFit.contain,
                                  alignment: Alignment.center,
                                  filterQuality: FilterQuality.high,
                                  gaplessPlayback: true,
                                  errorBuilder: (context, error, stackTrace) =>
                                      const SizedBox.shrink(),
                                ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: _homeAudioLogoColumnGap),
              Expanded(
                child: selectedEntry != null
                    ? InlineAudioPlayerView(
                        key: const ValueKey('home-audio-player-view'),
                        position: sessionState.position,
                        duration: sessionState.duration,
                        volume: sessionState.volume,
                        isPlaying: sessionState.isPlaying,
                        isInitializing: sessionState.isInitializing,
                        errorMessage: sessionState.errorMessage,
                        title: selectedEntry.title,
                        compact: true,
                        homePlayerUi: true,
                        onTogglePlayPause: () => controller.toggle(),
                        onSeek: (position) => controller.seek(position),
                        onVolumeChanged: (value) => controller.setVolume(value),
                        onRetry: () => _retryPlayback(controller, sessionState),
                      )
                    : (asyncState.valueOrNull != null && queue.isEmpty)
                    ? _HomeAudioEmptyQueueSurface(
                        onRetry: () =>
                            ref.read(homeAudioProvider.notifier).refresh(),
                      )
                    : const SizedBox(height: 34),
              ),
              const SizedBox(width: 2),
              IconButton(
                key: const ValueKey('home-audio-track-list-toggle'),
                onPressed: queue.isEmpty ? null : () => _toggleTrackList(queue),
                icon: Icon(
                  _trackListExpanded
                      ? Icons.keyboard_arrow_up_rounded
                      : Icons.keyboard_arrow_down_rounded,
                  size: 18,
                ),
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
              ),
            ],
          ),
          AnimatedSwitcher(
            duration: const Duration(milliseconds: 180),
            switchInCurve: Curves.easeOut,
            switchOutCurve: Curves.easeIn,
            child: _trackListExpanded && queue.isNotEmpty
                ? Padding(
                    padding: const EdgeInsets.only(
                      top: 6,
                      left: _homeAudioTrackListInset,
                    ),
                    child: Container(
                      key: const ValueKey('home-audio-track-list'),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.18),
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(
                          color: theme.colorScheme.onSurface.withValues(
                            alpha: 0.06,
                          ),
                        ),
                      ),
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(
                          maxHeight: _homeAudioTrackListMaxHeight,
                        ),
                        child: Scrollbar(
                          controller: _trackListScrollController,
                          thumbVisibility: queue.length > 4,
                          child: ListView.separated(
                            key: const ValueKey('home-audio-track-list-scroll'),
                            controller: _trackListScrollController,
                            primary: false,
                            shrinkWrap: true,
                            padding: EdgeInsets.zero,
                            itemCount: queue.length,
                            separatorBuilder: (context, index) => Divider(
                              height: 1,
                              color: theme.colorScheme.onSurface.withValues(
                                alpha: 0.05,
                              ),
                            ),
                            itemBuilder: (context, index) {
                              final entry = queue[index];
                              return _HomeAudioTrackRow(
                                entry: entry,
                                selected:
                                    (selectedEntry?.index ?? -1) == entry.index,
                                onTap: () =>
                                    controller.selectIndex(entry.index),
                              );
                            },
                          ),
                        ),
                      ),
                    ),
                  )
                : const SizedBox.shrink(
                    key: ValueKey('home-audio-track-list-hidden'),
                  ),
          ),
        ],
      ),
    );
  }
}

class _HomeAudioEmptyQueueSurface extends StatelessWidget {
  const _HomeAudioEmptyQueueSurface({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SizedBox(
      key: const ValueKey('home-audio-empty-surface'),
      height: 34,
      child: Row(
        children: [
          Expanded(
            child: Text(
              'Hemspelaren har inget att spela just nu',
              key: const ValueKey('home-audio-empty-title'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurface.withValues(alpha: 0.66),
              ),
            ),
          ),
          IconButton(
            key: const ValueKey('home-audio-empty-retry-button'),
            onPressed: onRetry,
            tooltip: 'Försök igen',
            icon: const Icon(Icons.refresh_rounded, size: 18),
            visualDensity: VisualDensity.compact,
            padding: EdgeInsets.zero,
            constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
          ),
        ],
      ),
    );
  }
}

class _HomeAudioPendingCard extends StatelessWidget {
  const _HomeAudioPendingCard();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final primary = theme.colorScheme.primary;
    return GlassCard(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      opacity: 0.16,
      sigmaX: 5,
      sigmaY: 5,
      borderColor: primary.withValues(alpha: 0.18),
      child: SizedBox(
        key: const ValueKey('home-audio-pending-surface'),
        height: 72,
        child: Row(
          children: [
            SizedBox(
              width: 42,
              height: 42,
              child: CircularProgressIndicator(
                key: const ValueKey('home-audio-pending-progress'),
                strokeWidth: 3,
                color: primary.withValues(alpha: 0.82),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Förbereder hemspelaren',
                    key: const ValueKey('home-audio-pending-title'),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: theme.colorScheme.onSurface.withValues(alpha: 0.9),
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(999),
                    child: LinearProgressIndicator(
                      key: const ValueKey('home-audio-pending-bar'),
                      minHeight: 4,
                      color: primary.withValues(alpha: 0.42),
                      backgroundColor: theme.colorScheme.onSurface.withValues(
                        alpha: 0.08,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _HomeAudioErrorCard extends StatelessWidget {
  const _HomeAudioErrorCard({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.fromLTRB(18, 18, 18, 18),
      opacity: 0.14,
      sigmaX: 5,
      sigmaY: 5,
      borderColor: theme.colorScheme.error.withValues(alpha: 0.18),
      child: Column(
        key: const ValueKey('home-audio-error'),
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                Icons.error_outline_rounded,
                size: 20,
                color: theme.colorScheme.error.withValues(alpha: 0.82),
              ),
              const SizedBox(width: 12),
              IconButton(
                key: const ValueKey('home-audio-retry-button'),
                onPressed: onRetry,
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.refresh_rounded),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _HomeAudioTrackRow extends StatelessWidget {
  const _HomeAudioTrackRow({
    required this.entry,
    required this.selected,
    required this.onTap,
  });

  final HomeAudioQueueEntry entry;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      label: entry.title,
      button: true,
      selected: selected,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          key: ValueKey('home-audio-track-${entry.index}'),
          onTap: onTap,
          borderRadius: BorderRadius.circular(16),
          child: Ink(
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              color: selected
                  ? theme.colorScheme.onSurface.withValues(alpha: 0.06)
                  : Colors.transparent,
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  entry.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
                    color: theme.colorScheme.onSurface.withValues(
                      alpha: selected ? 0.90 : 0.72,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
