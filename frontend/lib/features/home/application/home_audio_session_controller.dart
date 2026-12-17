import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/shared/audio/home_audio_engine.dart';

typedef HomeAudioItem = HomeAudioFeedItem;

final homeAudioEngineFactoryProvider = Provider<HomeAudioEngineFactory>((ref) {
  return createHomeAudioEngine;
});

final homeAudioSessionRuntimeRegistryProvider =
    Provider<HomeAudioSessionRuntimeRegistry>((ref) {
      return HomeAudioSessionRuntimeRegistry();
    });

class HomeAudioSessionRuntimeRegistry {
  bool _isMounted = false;

  bool get isMounted => _isMounted;

  void markMounted() {
    _isMounted = true;
  }

  void markDisposed() {
    _isMounted = false;
  }
}

class HomeAudioQueueEntry extends Equatable {
  const HomeAudioQueueEntry({
    required this.index,
    required this.sessionKey,
    required this.title,
    required this.resolvedUrl,
    required this.mediaId,
  });

  final int index;
  final String sessionKey;
  final String title;
  final String resolvedUrl;
  final String? mediaId;

  @override
  List<Object?> get props => [index, sessionKey, title, resolvedUrl, mediaId];
}

class HomeAudioSessionState extends Equatable {
  const HomeAudioSessionState({
    this.queue = const <HomeAudioQueueEntry>[],
    this.stagedQueue = const <HomeAudioQueueEntry>[],
    this.hasStagedSnapshot = false,
    this.replacementAllowed = true,
    this.currentIndex,
    this.playbackWanted = false,
    this.volume = 1.0,
    this.lastNonZeroVolume = 1.0,
    this.position = Duration.zero,
    this.duration = Duration.zero,
    this.activeEpoch = 0,
    this.handledEndedEpoch = 0,
    this.isPlaying = false,
    this.isInitializing = false,
    this.errorMessage,
  });

  final List<HomeAudioQueueEntry> queue;
  final List<HomeAudioQueueEntry> stagedQueue;
  final bool hasStagedSnapshot;
  final bool replacementAllowed;
  final int? currentIndex;
  final bool playbackWanted;
  final double volume;
  final double lastNonZeroVolume;
  final Duration position;
  final Duration duration;
  final int activeEpoch;
  final int handledEndedEpoch;
  final bool isPlaying;
  final bool isInitializing;
  final String? errorMessage;

  HomeAudioQueueEntry? get currentEntry {
    final index = currentIndex;
    if (index == null || index < 0 || index >= queue.length) {
      return null;
    }
    return queue[index];
  }

  bool get hasQueue => queue.isNotEmpty;

  bool get canAdoptStagedQueue => replacementAllowed && hasStagedSnapshot;

  HomeAudioSessionState copyWith({
    List<HomeAudioQueueEntry>? queue,
    List<HomeAudioQueueEntry>? stagedQueue,
    bool? hasStagedSnapshot,
    bool? replacementAllowed,
    Object? currentIndex = _sentinel,
    bool? playbackWanted,
    double? volume,
    double? lastNonZeroVolume,
    Duration? position,
    Duration? duration,
    int? activeEpoch,
    int? handledEndedEpoch,
    bool? isPlaying,
    bool? isInitializing,
    Object? errorMessage = _sentinel,
  }) {
    return HomeAudioSessionState(
      queue: queue ?? this.queue,
      stagedQueue: stagedQueue ?? this.stagedQueue,
      hasStagedSnapshot: hasStagedSnapshot ?? this.hasStagedSnapshot,
      replacementAllowed: replacementAllowed ?? this.replacementAllowed,
      currentIndex: currentIndex == _sentinel
          ? this.currentIndex
          : currentIndex as int?,
      playbackWanted: playbackWanted ?? this.playbackWanted,
      volume: volume ?? this.volume,
      lastNonZeroVolume: lastNonZeroVolume ?? this.lastNonZeroVolume,
      position: position ?? this.position,
      duration: duration ?? this.duration,
      activeEpoch: activeEpoch ?? this.activeEpoch,
      handledEndedEpoch: handledEndedEpoch ?? this.handledEndedEpoch,
      isPlaying: isPlaying ?? this.isPlaying,
      isInitializing: isInitializing ?? this.isInitializing,
      errorMessage: errorMessage == _sentinel
          ? this.errorMessage
          : errorMessage as String?,
    );
  }

  @override
  List<Object?> get props => [
    queue,
    stagedQueue,
    hasStagedSnapshot,
    replacementAllowed,
    currentIndex,
    playbackWanted,
    volume,
    lastNonZeroVolume,
    position,
    duration,
    activeEpoch,
    handledEndedEpoch,
    isPlaying,
    isInitializing,
    errorMessage,
  ];
}

class HomeAudioSessionController extends Notifier<HomeAudioSessionState> {
  HomeAudioEngine? _engine;
  bool _disposed = false;
  int _sessionSeed = 0;
  int _completionEligibleEpoch = 0;

  int _autoRecoveredEpoch = -1;

  @override
  HomeAudioSessionState build() {
    _disposed = false;
    final registry = ref.read(homeAudioSessionRuntimeRegistryProvider);
    registry.markMounted();
    ref.onDispose(() {
      _disposed = true;
      registry.markDisposed();
      final engine = _engine;
      _engine = null;
      if (engine != null) {
        unawaited(engine.dispose());
      }
    });
    return const HomeAudioSessionState();
  }

  HomeAudioEngine _ensureEngine() {
    final existing = _engine;
    if (existing != null) {
      return existing;
    }
    final engine = ref.read(homeAudioEngineFactoryProvider)();
    engine.setCallbacks(
      HomeAudioEngineCallbacks(
        onDurationChanged: _onDurationChanged,
        onPositionChanged: _onPositionChanged,
        onPlaybackStateChanged: _onPlaybackStateChanged,
        onEnded: _onEnded,
        onError: _onError,
      ),
    );
    _engine = engine;
    BootLog.event(
      'boot.home_audio.engine_initialized',
      {
        'active_epoch': state.activeEpoch,
        'has_current_entry': state.currentEntry != null,
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_session_controller',
      outcome: 'initialized',
    );
    return engine;
  }

  Future<void> hydrateQueue(List<HomeAudioItem> items) async {
    final startedAt = DateTime.now();
    final candidate = _materializeQueue(_buildQueue(items));
    BootLog.event(
      'boot.queue_hydration',
      {
        'item_count': items.length,
        'ready_item_count': candidate.length,
        'existing_queue_count': state.queue.length,
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_session_controller',
      outcome: 'start',
    );
    if (_sameQueueContent(candidate, state.queue)) {
      if (state.hasStagedSnapshot || state.stagedQueue.isNotEmpty) {
        state = state.copyWith(
          stagedQueue: const <HomeAudioQueueEntry>[],
          hasStagedSnapshot: false,
        );
      }
      BootLog.event(
        'boot.queue_hydration',
        {
          'status': 'unchanged',
          'ready_queue_count': state.queue.length,
          'elapsed_ms': DateTime.now().difference(startedAt).inMilliseconds,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_session_controller',
        outcome: 'complete',
      );
      return;
    }
    if (_shouldStageQueueReplacement()) {
      _stageCandidate(candidate);
      BootLog.event(
        'boot.queue_hydration',
        {
          'status': 'staged',
          'ready_queue_count': state.queue.length,
          'staged_queue_count': candidate.length,
          'elapsed_ms': DateTime.now().difference(startedAt).inMilliseconds,
        },
        phase: BootPhase.homeReady,
        owner: 'home_audio_session_controller',
        outcome: 'complete',
      );
      return;
    }
    await _activateQueue(candidate);
    BootLog.event(
      'boot.queue_hydration',
      {
        'status': 'activated',
        'ready_queue_count': state.queue.length,
        'elapsed_ms': DateTime.now().difference(startedAt).inMilliseconds,
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_session_controller',
      outcome: 'complete',
    );
  }

  Future<void> selectIndex(int index) async {
    if (index < 0 || index >= state.queue.length) {
      return;
    }
    if (state.currentIndex == index) {
      return;
    }
    state = state.copyWith(currentIndex: index);
    await _loadCurrentIndex();
  }

  Future<void> reselectIndex(int index) async {
    if (index < 0 || index >= state.queue.length) {
      return;
    }
    state = state.copyWith(currentIndex: index);
    await _loadCurrentIndex();
  }

  Future<void> play() async {
    if (!state.hasQueue) {
      return;
    }
    state = state.copyWith(playbackWanted: true, errorMessage: null);
    if (state.isInitializing) {
      return;
    }
    await _engine?.play();
  }

  Future<void> pause() async {
    state = state.copyWith(playbackWanted: false);
    if (state.isInitializing) {
      return;
    }
    await _engine?.pause();
  }

  Future<void> toggle() async {
    if (state.isPlaying) {
      await pause();
      return;
    }
    await play();
  }

  Future<void> seek(Duration position) async {
    if (state.currentEntry == null) {
      return;
    }
    state = state.copyWith(position: position);
    if (position > Duration.zero) {
      _completionEligibleEpoch = state.activeEpoch;
    }
    await _engine?.seek(position);
  }

  Future<void> setVolume(double value) async {
    final clamped = value.clamp(0.0, 1.0).toDouble();
    final nextLastNonZeroVolume = clamped > 0
        ? clamped
        : (state.lastNonZeroVolume > 0 ? state.lastNonZeroVolume : 1.0);
    state = state.copyWith(
      volume: clamped,
      lastNonZeroVolume: nextLastNonZeroVolume,
    );
    await _engine?.setVolume(clamped);
  }

  Future<void> next() async {
    final index = state.currentIndex;
    if (index == null) {
      return;
    }
    await selectIndex(index + 1);
  }

  Future<void> prev() async {
    final index = state.currentIndex;
    if (index == null) {
      return;
    }
    await selectIndex(index - 1);
  }

  Future<void> adoptStagedQueue() async {
    if (!state.canAdoptStagedQueue) {
      return;
    }
    await _activateQueue(state.stagedQueue);
  }

  Future<void> resetSession({bool adoptStaged = true}) async {
    final stagedQueue = state.stagedQueue;
    final hasStagedSnapshot = state.hasStagedSnapshot;
    await _engine?.pause();
    if (_disposed) {
      return;
    }

    final epoch = state.activeEpoch + 1;
    _completionEligibleEpoch = 0;
    state = state.copyWith(
      queue: const <HomeAudioQueueEntry>[],
      currentIndex: null,
      playbackWanted: false,
      position: Duration.zero,
      duration: Duration.zero,
      activeEpoch: epoch,
      handledEndedEpoch: epoch,
      isPlaying: false,
      isInitializing: false,
      errorMessage: null,
      replacementAllowed: true,
      stagedQueue: stagedQueue,
      hasStagedSnapshot: hasStagedSnapshot,
    );

    if (adoptStaged) {
      await adoptStagedQueue();
    }
  }

  Future<void> _loadCurrentIndex() async {
    final entry = state.currentEntry;
    if (entry == null) {
      return;
    }
    final epoch = state.activeEpoch + 1;
    _completionEligibleEpoch = 0;
    state = state.copyWith(
      activeEpoch: epoch,
      position: Duration.zero,
      duration: Duration.zero,
      isPlaying: false,
      isInitializing: true,
      errorMessage: null,
    );
    try {
      final engine = _ensureEngine();
      await engine.setVolume(state.volume);
      await engine.load(entry.resolvedUrl);
      if (_disposed || state.activeEpoch != epoch) {
        return;
      }
      state = state.copyWith(isInitializing: false, errorMessage: null);
      if (state.playbackWanted) {
        await engine.play();
      }
    } catch (error) {
      if (_disposed || state.activeEpoch != epoch) {
        return;
      }
      _onError(error.toString());
    }
  }

  int appendQueueTail(List<HomeAudioItem> items) {
    final existing = state.queue;
    final knownMediaIds = <String>{
      for (final entry in existing)
        if (entry.mediaId != null) entry.mediaId!,
    };
    final seeds = _buildQueue(items);
    final appended = <HomeAudioQueueEntry>[];
    var nextIndex = existing.length;
    for (final seed in seeds) {
      final mediaId = seed.mediaId;
      if (mediaId == null || knownMediaIds.contains(mediaId)) {
        continue;
      }
      knownMediaIds.add(mediaId);
      appended.add(
        HomeAudioQueueEntry(
          index: nextIndex,
          sessionKey: 'home-audio-$_sessionSeed-$nextIndex',
          title: seed.title,
          resolvedUrl: seed.resolvedUrl,
          mediaId: mediaId,
        ),
      );
      nextIndex += 1;
    }
    if (appended.isEmpty) {
      return 0;
    }
    state = state.copyWith(
      queue: List<HomeAudioQueueEntry>.unmodifiable([...existing, ...appended]),
    );
    return appended.length;
  }

  List<_QueueSeed> _buildQueue(List<HomeAudioItem> items) {
    return items
        .where((item) => item.isReady)
        .map(
          (item) => _QueueSeed(
            title: item.title,
            resolvedUrl: item.media.resolvedUrl!,
            mediaId: item.media.mediaId,
          ),
        )
        .toList(growable: false);
  }

  List<HomeAudioQueueEntry> _materializeQueue(List<_QueueSeed> entries) {
    _sessionSeed += 1;
    final seed = _sessionSeed;
    return List<HomeAudioQueueEntry>.unmodifiable(
      entries.asMap().entries.map(
        (entry) => HomeAudioQueueEntry(
          index: entry.key,
          sessionKey: 'home-audio-$seed-${entry.key}',
          title: entry.value.title,
          resolvedUrl: entry.value.resolvedUrl,
          mediaId: entry.value.mediaId,
        ),
      ),
    );
  }

  Future<void> _activateQueue(List<HomeAudioQueueEntry> queue) async {
    if (queue.isEmpty) {
      state = state.copyWith(
        queue: const <HomeAudioQueueEntry>[],
        currentIndex: null,
        stagedQueue: const <HomeAudioQueueEntry>[],
        hasStagedSnapshot: false,
        replacementAllowed: true,
        position: Duration.zero,
        duration: Duration.zero,
        isPlaying: false,
        isInitializing: false,
        errorMessage: null,
      );
      return;
    }

    state = state.copyWith(
      queue: queue,
      currentIndex: 0,
      stagedQueue: const <HomeAudioQueueEntry>[],
      hasStagedSnapshot: false,
      replacementAllowed: false,
    );
    await _loadCurrentIndex();
  }

  void _stageCandidate(List<HomeAudioQueueEntry> candidate) {
    if (_sameQueueContent(candidate, state.queue)) {
      if (!state.hasStagedSnapshot && state.stagedQueue.isEmpty) {
        return;
      }
      state = state.copyWith(
        stagedQueue: const <HomeAudioQueueEntry>[],
        hasStagedSnapshot: false,
      );
      return;
    }
    if (state.hasStagedSnapshot &&
        _sameQueueContent(candidate, state.stagedQueue)) {
      return;
    }
    state = state.copyWith(stagedQueue: candidate, hasStagedSnapshot: true);
  }

  bool _shouldStageQueueReplacement() {
    return state.hasQueue &&
        (state.isPlaying || state.playbackWanted || state.isInitializing);
  }

  bool _sameQueueContent(
    List<HomeAudioQueueEntry> left,
    List<HomeAudioQueueEntry> right,
  ) {
    if (identical(left, right)) {
      return true;
    }
    if (left.length != right.length) {
      return false;
    }
    for (var index = 0; index < left.length; index += 1) {
      final leftEntry = left[index];
      final rightEntry = right[index];
      if (leftEntry.index != rightEntry.index ||
          leftEntry.title != rightEntry.title ||
          leftEntry.resolvedUrl != rightEntry.resolvedUrl ||
          leftEntry.mediaId != rightEntry.mediaId) {
        return false;
      }
    }
    return true;
  }

  void _onDurationChanged(Duration duration) {
    if (_disposed) {
      return;
    }
    state = state.copyWith(duration: duration.abs());
  }

  void _onPositionChanged(Duration position) {
    if (_disposed) {
      return;
    }
    if (!state.isInitializing && position > Duration.zero) {
      _completionEligibleEpoch = state.activeEpoch;
    }
    state = state.copyWith(position: position);
  }

  void _onPlaybackStateChanged(HomeAudioEnginePlaybackState playbackState) {
    if (_disposed) {
      return;
    }
    switch (playbackState) {
      case HomeAudioEnginePlaybackState.playing:
        state = state.copyWith(isPlaying: true, isInitializing: false);
        return;
      case HomeAudioEnginePlaybackState.paused:
      case HomeAudioEnginePlaybackState.stopped:
        state = state.copyWith(isPlaying: false, isInitializing: false);
        return;
      case HomeAudioEnginePlaybackState.completed:
        state = state.copyWith(
          isPlaying: false,
          isInitializing: false,
          position: Duration.zero,
        );
        return;
    }
  }

  void _onEnded() {
    if (_disposed) {
      return;
    }
    final epoch = state.activeEpoch;
    final currentIndex = state.currentIndex;
    if (currentIndex == null) {
      return;
    }
    if (state.isInitializing) {
      return;
    }
    if (_completionEligibleEpoch != epoch) {
      return;
    }
    if (state.handledEndedEpoch == epoch) {
      return;
    }

    state = state.copyWith(
      handledEndedEpoch: epoch,
      isPlaying: false,
      isInitializing: false,
      position: Duration.zero,
    );

    final nextIndex = currentIndex + 1;
    if (nextIndex >= state.queue.length) {
      return;
    }

    unawaited(selectIndex(nextIndex));
  }

  void _onError(String message) {
    if (_disposed) {
      return;
    }
    state = state.copyWith(
      isPlaying: false,
      isInitializing: false,
      playbackWanted: false,
      errorMessage: message,
    );
    _maybeAutoRecoverFromPlaybackError();
  }

  void _maybeAutoRecoverFromPlaybackError() {
    final epoch = state.activeEpoch;
    if (_autoRecoveredEpoch == epoch) {
      return;
    }
    _autoRecoveredEpoch = epoch;
    BootLog.event(
      'boot.home_audio.playback_error_recovery',
      <String, Object?>{
        'active_epoch': epoch,
        'queue_count': state.queue.length,
        'attempt': 1,
        'would_stage': _shouldStageQueueReplacement(),
        'playback_wanted': state.playbackWanted,
      },
      phase: BootPhase.homeReady,
      owner: 'home_audio_session_controller',
      outcome: 'start',
    );
    unawaited(ref.read(homeAudioProvider.notifier).refresh(silent: true));
  }
}

final homeAudioSessionControllerProvider =
    NotifierProvider<HomeAudioSessionController, HomeAudioSessionState>(
      HomeAudioSessionController.new,
    );

class _QueueSeed {
  const _QueueSeed({
    required this.title,
    required this.resolvedUrl,
    required this.mediaId,
  });

  final String title;
  final String resolvedUrl;
  final String? mediaId;
}

const _sentinel = Object();
