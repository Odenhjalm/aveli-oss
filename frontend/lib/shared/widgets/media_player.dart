import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:media_kit/media_kit.dart' as mk;
import 'package:media_kit_video/media_kit_video.dart';
import 'package:video_player/video_player.dart';

import 'package:aveli/shared/media/runtime/media_arbitration_claim_handle.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/media/runtime/media_kit_lazy_initializer.dart';

import '../utils/lesson_video_display_orientation.dart';
import '../utils/media_kit_support.dart';
import '../utils/video_playback_source.dart';
import 'glass_card.dart';
import 'inline_audio_player.dart';
import 'lesson_video_shell.dart';

export 'inline_audio_player.dart';

class _StopInlinePlaybackIntent extends Intent {
  const _StopInlinePlaybackIntent();
}

@visibleForTesting
class VideoSurfaceTapTarget extends StatelessWidget {
  const VideoSurfaceTapTarget({
    super.key,
    required this.child,
    required this.onActivate,
    required this.semanticLabel,
    required this.semanticHint,
    this.focusNode,
    this.onStop,
  });

  final Widget child;
  final VoidCallback onActivate;
  final String semanticLabel;
  final String semanticHint;
  final FocusNode? focusNode;
  final VoidCallback? onStop;

  @override
  Widget build(BuildContext context) {
    final stop = onStop;
    final shortcuts = <ShortcutActivator, Intent>{
      const SingleActivator(LogicalKeyboardKey.space): const ActivateIntent(),
      const SingleActivator(LogicalKeyboardKey.enter): const ActivateIntent(),
      if (stop != null)
        const SingleActivator(LogicalKeyboardKey.keyS):
            const _StopInlinePlaybackIntent(),
    };
    final actions = <Type, Action<Intent>>{
      ActivateIntent: CallbackAction<ActivateIntent>(
        onInvoke: (_) {
          onActivate();
          return null;
        },
      ),
      if (stop != null)
        _StopInlinePlaybackIntent: CallbackAction<_StopInlinePlaybackIntent>(
          onInvoke: (_) {
            stop();
            return null;
          },
        ),
    };
    return FocusableActionDetector(
      focusNode: focusNode,
      shortcuts: shortcuts,
      actions: actions,
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        child: Semantics(
          button: true,
          label: semanticLabel,
          hint: semanticHint,
          onTap: onActivate,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: onActivate,
            child: child,
          ),
        ),
      ),
    );
  }
}

@visibleForTesting
abstract class InlinePlaybackHandle {
  bool get isPlaying;
  Future<void> play();
  Future<void> pause();
  Future<void> seekToStart();
}

@visibleForTesting
Future<bool> toggleInlinePlayback(InlinePlaybackHandle handle) async {
  if (handle.isPlaying) {
    await handle.pause();
  } else {
    await handle.play();
  }
  return handle.isPlaying;
}

@visibleForTesting
Future<bool> stopInlinePlayback(InlinePlaybackHandle handle) async {
  await handle.pause();
  await handle.seekToStart();
  return handle.isPlaying;
}

enum InlineVideoControlChrome { hidden, playPause, playPauseAndStop }

enum InlineVideoControlsMode { custom, home, lesson, editor }

@visibleForTesting
class InlineVideoControlsConfig {
  const InlineVideoControlsConfig({
    required this.minimalUi,
    required this.controlChrome,
  });

  final bool minimalUi;
  final InlineVideoControlChrome controlChrome;
}

InlineVideoControlsConfig resolveInlineVideoControls({
  required InlineVideoControlsMode controlsMode,
  required bool minimalUi,
  required InlineVideoControlChrome controlChrome,
}) {
  switch (controlsMode) {
    case InlineVideoControlsMode.home:
      return const InlineVideoControlsConfig(
        minimalUi: true,
        controlChrome: InlineVideoControlChrome.hidden,
      );
    case InlineVideoControlsMode.lesson:
    case InlineVideoControlsMode.editor:
      return const InlineVideoControlsConfig(
        minimalUi: true,
        controlChrome: InlineVideoControlChrome.playPauseAndStop,
      );
    case InlineVideoControlsMode.custom:
      return InlineVideoControlsConfig(
        minimalUi: minimalUi,
        controlChrome: controlChrome,
      );
  }
}

@immutable
class VideoPlaybackState {
  VideoPlaybackState({
    required this.mediaId,
    required this.url,
    required this.title,
    required this.controlsMode,
    required this.controlChrome,
    required this.minimalUi,
    this.displayOrientation = LessonVideoDisplayOrientation.landscape,
  }) {
    if (mediaId.isEmpty) {
      throw ArgumentError.value(mediaId, 'mediaId', 'must not be empty');
    }
    if (url.isEmpty) {
      throw ArgumentError.value(url, 'url', 'must not be empty');
    }
  }

  final String mediaId;
  final String url;
  final String title;
  final InlineVideoControlsMode controlsMode;
  final InlineVideoControlChrome controlChrome;
  final bool minimalUi;
  final LessonVideoDisplayOrientation displayOrientation;
}

VideoPlaybackState createVideoPlaybackState({
  required String mediaId,
  required String url,
  required String title,
  required InlineVideoControlsMode controlsMode,
  required InlineVideoControlChrome controlChrome,
  required bool minimalUi,
  LessonVideoDisplayOrientation displayOrientation =
      LessonVideoDisplayOrientation.landscape,
}) {
  return VideoPlaybackState(
    mediaId: mediaId,
    url: url,
    title: title,
    controlsMode: controlsMode,
    controlChrome: controlChrome,
    minimalUi: minimalUi,
    displayOrientation: displayOrientation,
  );
}

class _MediaKitPlaybackHandle implements InlinePlaybackHandle {
  _MediaKitPlaybackHandle(this._player);

  final mk.Player _player;

  @override
  bool get isPlaying => _player.state.playing;

  @override
  Future<void> play() => _player.play();

  @override
  Future<void> pause() => _player.pause();

  @override
  Future<void> seekToStart() => _player.seek(Duration.zero);
}

class _VideoPlayerPlaybackHandle implements InlinePlaybackHandle {
  _VideoPlayerPlaybackHandle(this._controller);

  final VideoPlayerController _controller;

  @override
  bool get isPlaying => _controller.value.isPlaying;

  @override
  Future<void> play() => _controller.play();

  @override
  Future<void> pause() => _controller.pause();

  @override
  Future<void> seekToStart() => _controller.seekTo(Duration.zero);
}

Future<void> showMediaPlayerSheet(
  BuildContext context, {
  required String kind,
  required String url,
  String? title,
  Future<void> Function()? onDownload,
  Duration? durationHint,
}) async {
  if (kind != 'audio' && kind != 'video') {
    return;
  }

  await showModalBottomSheet<void>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (sheetContext) {
      Future<void> Function()? downloadAction;
      if (onDownload != null) {
        downloadAction = () async {
          Navigator.of(sheetContext).maybePop();
          await onDownload();
        };
      }
      final padding = EdgeInsets.fromLTRB(
        16,
        20,
        16,
        16 + MediaQuery.of(sheetContext).viewPadding.bottom,
      );
      return SafeArea(
        child: SingleChildScrollView(
          padding: padding,
          child: kind == 'audio'
              ? InlineAudioPlayer(
                  url: url,
                  title: title,
                  durationHint: durationHint,
                  onDownload: downloadAction,
                  mediaPlaybackDomain: MediaPlaybackDomain.inlineMedia,
                )
              : Builder(
                  builder: (context) {
                    final playback = createVideoPlaybackState(
                      mediaId: 'sheet-video-${url.hashCode}',
                      url: url,
                      title: title ?? '',
                      controlsMode: InlineVideoControlsMode.custom,
                      controlChrome: InlineVideoControlChrome.hidden,
                      minimalUi: false,
                    );
                    return InlineVideoPlayer(
                      playback: playback,
                      onDownload: downloadAction,
                      mediaPlaybackDomain: MediaPlaybackDomain.inlineMedia,
                    );
                  },
                ),
        ),
      );
    },
  );
}

class InlineVideoPlayer extends StatefulWidget {
  const InlineVideoPlayer({
    super.key,
    required this.playback,
    this.onDownload,
    this.onPlaybackStateChanged,
    this.autoPlay = false,
    this.mediaPlaybackDomain = MediaPlaybackDomain.inlineMedia,
    this.mediaPlaybackClaimId,
    @visibleForTesting this.forceVideoPlayerForTesting = false,
  });

  final VideoPlaybackState playback;
  final Future<void> Function()? onDownload;
  final ValueChanged<bool>? onPlaybackStateChanged;
  final bool autoPlay;
  final MediaPlaybackDomain mediaPlaybackDomain;
  final String? mediaPlaybackClaimId;
  final bool forceVideoPlayerForTesting;

  @override
  State<InlineVideoPlayer> createState() => _InlineVideoPlayerState();
}

class _InlineVideoPlayerState extends State<InlineVideoPlayer> {
  static const BorderRadius _borderRadius = BorderRadius.all(
    Radius.circular(16),
  );
  static const Duration _activationTimeout = Duration(seconds: 12);
  late final bool _useMediaKit;
  VideoPlayerController? _videoController;
  mk.Player? _player;
  VideoController? _mediaVideoController;
  late final MediaArbitrationClaimHandle _claim;
  StreamSubscription<bool>? _mediaPlayingSub;
  Timer? _activationTimer;
  final FocusNode _surfaceFocusNode = FocusNode(
    debugLabel: 'inline_video_surface',
  );
  bool _mediaKitPlaying = false;
  bool _activated = false;
  bool _initializing = false;
  bool _timedOut = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _useMediaKit = mediaKitVideoEnabled() && !widget.forceVideoPlayerForTesting;
    _claim = MediaArbitrationClaimHandle(
      id: _claimId(),
      domain: widget.mediaPlaybackDomain,
      owner: 'InlineVideoPlayer',
    );
    _scheduleAutoActivate();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _claim.bind(context);
  }

  @override
  void didUpdateWidget(covariant InlineVideoPlayer oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.playback.url != oldWidget.playback.url ||
        widget.playback.mediaId != oldWidget.playback.mediaId) {
      setState(() {
        _resetControllers();
        _claim.update(
          id: _claimId(),
          domain: widget.mediaPlaybackDomain,
          owner: 'InlineVideoPlayer',
        );
        _activated = false;
        _initializing = false;
        _error = null;
        _timedOut = false;
      });
      _scheduleAutoActivate();
      return;
    }
    if (widget.mediaPlaybackDomain != oldWidget.mediaPlaybackDomain ||
        widget.mediaPlaybackClaimId != oldWidget.mediaPlaybackClaimId) {
      _claim.update(
        id: _claimId(),
        domain: widget.mediaPlaybackDomain,
        owner: 'InlineVideoPlayer',
      );
    }
    if (widget.autoPlay && !oldWidget.autoPlay) {
      _scheduleAutoActivate();
    }
  }

  String _claimId() {
    return widget.mediaPlaybackClaimId?.trim().isNotEmpty == true
        ? widget.mediaPlaybackClaimId!.trim()
        : mediaPlaybackClaimId(
            domain: widget.mediaPlaybackDomain,
            source: widget.playback.url,
            mediaId: widget.playback.mediaId,
          );
  }

  void _scheduleAutoActivate() {
    if (!widget.autoPlay) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (!_activated && !_initializing) {
        _activate();
      }
    });
  }

  void _emitPlaybackState(bool isPlaying) {
    _claim.setActive(isPlaying);
    widget.onPlaybackStateChanged?.call(isPlaying);
  }

  void _startActivationTimeout() {
    _activationTimer?.cancel();
    _activationTimer = Timer(_activationTimeout, () {
      _activationTimer = null;
      if (!mounted) return;
      if (_initializing) {
        setState(() {
          _initializing = false;
          _timedOut = true;
        });
      }
    });
  }

  void _clearActivationTimeout() {
    _activationTimer?.cancel();
    _activationTimer = null;
  }

  void _activate() {
    if (_initializing) return;
    final hasRecoverableError = (_activated && _error != null) || _timedOut;
    if (_activated && !hasRecoverableError) return;
    if (hasRecoverableError) {
      _resetControllers();
    }
    final source = resolveVideoPlaybackSource(
      widget.playback.url,
      rejectRawStorageVideoFallback: true,
    );
    if (source == null) {
      setState(() {
        _activated = true;
        _initializing = false;
        _error = 'Videons URL är ogiltig.';
        _timedOut = false;
        _mediaKitPlaying = false;
      });
      _emitPlaybackState(false);
      return;
    }
    if (source.isHls && !supportsHlsPlayback()) {
      setState(() {
        _activated = true;
        _initializing = false;
        _error = 'Videon stöds inte på den här plattformen.';
        _timedOut = false;
        _mediaKitPlaying = false;
      });
      _emitPlaybackState(false);
      return;
    }
    setState(() {
      _activated = true;
      _initializing = true;
      _error = null;
      _timedOut = false;
      _mediaKitPlaying = false;
    });
    _startActivationTimeout();
    if (_useMediaKit) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_activated || !_initializing) return;
        unawaited(_prepareMediaKitPlayer(source.uri));
      });
    } else {
      _videoController = VideoPlayerController.networkUrl(
        source.uri,
        formatHint: source.formatHint,
      );
      unawaited(_initVideoPlayer());
    }
  }

  void _handleRetry() {
    _resetControllers();
    setState(() {
      _activated = false;
      _initializing = false;
      _error = null;
      _timedOut = false;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _activate();
    });
  }

  void _resetControllers() {
    _clearActivationTimeout();
    _emitPlaybackState(false);
    final video = _videoController;
    _videoController = null;
    if (video != null) {
      unawaited(video.dispose());
    }
    final playingSub = _mediaPlayingSub;
    _mediaPlayingSub = null;
    if (playingSub != null) {
      unawaited(playingSub.cancel());
    }
    final player = _player;
    _player = null;
    _mediaVideoController = null;
    if (player != null) {
      unawaited(player.dispose());
    }
  }

  Future<void> _prepareMediaKitPlayer(Uri playbackUri) async {
    try {
      ensureMediaKitInitializedForPlayback();
      if (!mounted) return;
      final player = mk.Player();
      final config = mediaKitVideoConfiguration();
      final controller = config != null
          ? VideoController(player, configuration: config)
          : VideoController(player);
      _player = player;
      _mediaVideoController = controller;
      _listenToMediaKitStreams();
      await _initMediaKit(playbackUri);
    } catch (error) {
      if (!mounted) return;
      _clearActivationTimeout();
      _emitPlaybackState(false);
      setState(() {
        _initializing = false;
        _error = 'Videon kunde inte laddas.';
        _timedOut = false;
      });
    }
  }

  Future<void> _initVideoPlayer() async {
    final controller = _videoController;
    if (controller == null) return;
    try {
      await controller.initialize();
      await controller.setLooping(true);
      await controller.play();
      _emitPlaybackState(true);
      if (!mounted) return;
      _clearActivationTimeout();
      setState(() {
        _initializing = false;
        _error = null;
        _timedOut = false;
      });
    } catch (error) {
      if (!mounted) return;
      _clearActivationTimeout();
      _emitPlaybackState(false);
      setState(() {
        _error = 'Videon kunde inte startas.';
        _initializing = false;
        _timedOut = false;
      });
    }
  }

  Future<void> _initMediaKit(Uri playbackUri) async {
    final player = _player;
    final controller = _mediaVideoController;
    if (player == null || controller == null) return;
    try {
      await player.open(mk.Media(playbackUri.toString()), play: true);
      await player.setPlaylistMode(mk.PlaylistMode.loop);
      await controller.waitUntilFirstFrameRendered;
      _emitPlaybackState(player.state.playing);
      if (!mounted) return;
      _clearActivationTimeout();
      setState(() {
        _initializing = false;
        _error = null;
        _timedOut = false;
        _mediaKitPlaying = player.state.playing;
      });
    } catch (error) {
      if (!mounted) return;
      _clearActivationTimeout();
      _emitPlaybackState(false);
      setState(() {
        _error = 'Videon kunde inte startas.';
        _initializing = false;
        _timedOut = false;
      });
    }
  }

  void _listenToMediaKitStreams() {
    final player = _player;
    if (player == null) return;
    _mediaPlayingSub = player.stream.playing.listen((playing) {
      if (!identical(player, _player)) return;
      _emitPlaybackState(playing);
      if (!mounted) return;
      setState(() => _mediaKitPlaying = playing);
    });
  }

  @override
  void dispose() {
    _resetControllers();
    _claim.dispose();
    _surfaceFocusNode.dispose();
    super.dispose();
  }

  String _surfaceLabel() {
    final title = widget.playback.title;
    if (title.isEmpty) return 'Videospelare';
    return 'Videospelare: $title';
  }

  String _surfaceHint() {
    if (_timedOut || _error != null) {
      return 'Tryck för att försöka starta videon igen.';
    }
    if (_initializing) {
      return 'Videon laddas just nu.';
    }
    final playing = _isCurrentlyPlaying();
    return playing
        ? 'Tryck för att pausa videon.'
        : 'Tryck för att spela videon.';
  }

  bool get _showsControlOverlay =>
      _resolvedControls.controlChrome != InlineVideoControlChrome.hidden;

  bool get _showsStopButton =>
      _resolvedControls.controlChrome ==
      InlineVideoControlChrome.playPauseAndStop;

  InlineVideoControlsConfig get _resolvedControls => resolveInlineVideoControls(
    controlsMode: widget.playback.controlsMode,
    minimalUi: widget.playback.minimalUi,
    controlChrome: widget.playback.controlChrome,
  );

  bool _isCurrentlyPlaying() {
    if (!_activated || _initializing || _timedOut || _error != null) {
      return false;
    }
    if (_useMediaKit) {
      final player = _player;
      if (player != null) {
        return player.state.playing;
      }
      return _mediaKitPlaying;
    }
    final controller = _videoController;
    if (controller == null || !controller.value.isInitialized) return false;
    return controller.value.isPlaying;
  }

  void _handleSurfaceToggle() {
    if (!_activated) {
      _activate();
      return;
    }
    if (_timedOut || _error != null) {
      _handleRetry();
      return;
    }
    if (_initializing) return;
    unawaited(_togglePlayback());
  }

  void _handleControlToggle() {
    if (_initializing || !_activated) return;
    if (_timedOut || _error != null) {
      _handleRetry();
      return;
    }
    unawaited(_togglePlayback());
  }

  void _handleControlStop() {
    if (_initializing || !_activated || _timedOut || _error != null) return;
    unawaited(_stopPlayback());
  }

  Future<void> _togglePlayback() async {
    if (_useMediaKit) {
      final player = _player;
      if (player == null) return;
      final handle = _MediaKitPlaybackHandle(player);
      try {
        final playing = await toggleInlinePlayback(handle);
        if (!mounted || !identical(player, _player)) return;
        setState(() {
          _mediaKitPlaying = playing;
          _error = null;
        });
        _emitPlaybackState(playing);
      } catch (error) {
        if (!mounted) return;
        _emitPlaybackState(false);
        setState(() => _error = 'Videouppspelningen misslyckades.');
      }
      return;
    }

    final controller = _videoController;
    if (controller == null || !controller.value.isInitialized) return;
    final handle = _VideoPlayerPlaybackHandle(controller);
    try {
      await toggleInlinePlayback(handle);
      _emitPlaybackState(controller.value.isPlaying);
      if (!mounted || !identical(controller, _videoController)) return;
      setState(() => _error = null);
    } catch (error) {
      if (!mounted) return;
      _emitPlaybackState(false);
      setState(() => _error = 'Videouppspelningen misslyckades.');
    }
  }

  Future<void> _stopPlayback() async {
    if (_useMediaKit) {
      final player = _player;
      if (player == null) return;
      final handle = _MediaKitPlaybackHandle(player);
      try {
        await stopInlinePlayback(handle);
        if (!mounted || !identical(player, _player)) return;
        setState(() {
          _mediaKitPlaying = false;
          _error = null;
        });
        _emitPlaybackState(false);
      } catch (error) {
        if (!mounted) return;
        _emitPlaybackState(false);
        setState(() => _error = 'Videon kunde inte stoppas.');
      }
      return;
    }

    final controller = _videoController;
    if (controller == null || !controller.value.isInitialized) return;
    final handle = _VideoPlayerPlaybackHandle(controller);
    try {
      await stopInlinePlayback(handle);
      _emitPlaybackState(false);
      if (!mounted || !identical(controller, _videoController)) return;
      setState(() => _error = null);
    } catch (error) {
      if (!mounted) return;
      _emitPlaybackState(false);
      setState(() => _error = 'Videon kunde inte stoppas.');
    }
  }

  Widget _wrapSurfaceInteraction(Widget child) {
    return VideoSurfaceTapTarget(
      focusNode: _surfaceFocusNode,
      semanticLabel: _surfaceLabel(),
      semanticHint: _surfaceHint(),
      onActivate: _handleSurfaceToggle,
      onStop: _showsStopButton ? _handleControlStop : null,
      child: child,
    );
  }

  Widget _buildActivePlayerSurface(BuildContext context) {
    final playerSurface = _useMediaKit
        ? _buildMediaKitPlayer()
        : _buildVideoPlayer(context);
    if (!_showsControlOverlay) return playerSurface;
    return Stack(
      fit: StackFit.expand,
      children: [
        playerSurface,
        Positioned(
          right: 12,
          bottom: 12,
          child: InlineVideoControlOverlay(
            isPlaying: _isCurrentlyPlaying(),
            showStopButton: _showsStopButton,
            onToggle: _handleControlToggle,
            onStop: _handleControlStop,
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!_activated) {
      final theme = Theme.of(context);
      return _wrapWithBorder(
        _wrapSurfaceInteraction(
          AspectRatio(
            aspectRatio: widget.playback.displayOrientation.aspectRatio,
            child: Center(
              child: _resolvedControls.minimalUi
                  ? Icon(
                      Icons.play_arrow_rounded,
                      size: 44,
                      color: theme.colorScheme.onSurface.withValues(
                        alpha: 0.70,
                      ),
                    )
                  : Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.play_arrow_rounded,
                          size: 46,
                          color: theme.colorScheme.onSurface.withValues(
                            alpha: 0.72,
                          ),
                        ),
                        const SizedBox(height: 10),
                        Text(
                          'Spela video',
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
            ),
          ),
        ),
      );
    }

    if (_initializing) {
      final theme = Theme.of(context);
      return _wrapWithBorder(
        _wrapSurfaceInteraction(
          AspectRatio(
            aspectRatio: widget.playback.displayOrientation.aspectRatio,
            child: Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const CircularProgressIndicator(),
                  const SizedBox(height: 12),
                  Text('Laddar ström...', style: theme.textTheme.bodyMedium),
                ],
              ),
            ),
          ),
        ),
      );
    }

    if (_timedOut) {
      final theme = Theme.of(context);
      final canPop = Navigator.of(context).canPop();
      return _wrapWithBorder(
        _wrapSurfaceInteraction(
          AspectRatio(
            aspectRatio: widget.playback.displayOrientation.aspectRatio,
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    Icons.wifi_off_rounded,
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                  const SizedBox(height: 12),
                  Text(
                    'Ingen aktiv ström just nu.',
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium,
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Sändningen har inte startat eller är offline.',
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodySmall,
                  ),
                  if (canPop) ...[
                    const SizedBox(height: 4),
                    TextButton(
                      onPressed: () => Navigator.of(context).maybePop(),
                      child: const Text('Tillbaka'),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      );
    }

    if (_error != null) {
      final theme = Theme.of(context);
      final canPop = Navigator.of(context).canPop();
      return _wrapWithBorder(
        _wrapSurfaceInteraction(
          AspectRatio(
            aspectRatio: widget.playback.displayOrientation.aspectRatio,
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    _error!,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: theme.colorScheme.error,
                    ),
                  ),
                  if (canPop) ...[
                    const SizedBox(height: 4),
                    TextButton(
                      onPressed: () => Navigator.of(context).maybePop(),
                      child: const Text('Tillbaka'),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      );
    }

    return _wrapWithBorder(
      _wrapSurfaceInteraction(_buildActivePlayerSurface(context)),
    );
  }

  Widget _buildVideoPlayer(BuildContext context) {
    final controller = _videoController;
    if (controller == null) {
      final theme = Theme.of(context);
      return AspectRatio(
        aspectRatio: widget.playback.displayOrientation.aspectRatio,
        child: Center(
          child: Text(
            'Videokontroller saknas.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
            ),
            textAlign: TextAlign.center,
          ),
        ),
      );
    }

    return ValueListenableBuilder<VideoPlayerValue>(
      valueListenable: controller,
      builder: (context, value, child) {
        if (value.hasError) {
          final theme = Theme.of(context);
          return AspectRatio(
            aspectRatio: 16 / 9,
            child: Center(
              child: Text(
                'Videofel: ${value.errorDescription}',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.error,
                ),
                textAlign: TextAlign.center,
              ),
            ),
          );
        }
        return LessonVideoShell(
          displayOrientation: widget.playback.displayOrientation,
          child: LessonVideoControllerSurface(
            controller: controller,
            displayOrientation: widget.playback.displayOrientation,
          ),
        );
      },
    );
  }

  Widget _buildMediaKitPlayer() {
    final controller = _mediaVideoController;
    return LessonVideoShell(
      displayOrientation: widget.playback.displayOrientation,
      child: controller != null
          ? Video(controller: controller, fit: BoxFit.contain)
          : const SizedBox.shrink(),
    );
  }

  Widget _wrapWithBorder(Widget child) {
    return ClipRRect(borderRadius: _borderRadius, child: child);
  }
}

@visibleForTesting
class InlineVideoControlOverlay extends StatelessWidget {
  const InlineVideoControlOverlay({
    super.key,
    required this.isPlaying,
    required this.showStopButton,
    required this.onToggle,
    required this.onStop,
  });

  final bool isPlaying;
  final bool showStopButton;
  final VoidCallback onToggle;
  final VoidCallback onStop;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final iconColor = theme.colorScheme.onSurface;
    return FocusTraversalGroup(
      child: GlassCard(
        padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 2),
        opacity: 0.2,
        sigmaX: 10,
        sigmaY: 10,
        borderRadius: BorderRadius.circular(999),
        borderColor: Colors.white.withValues(alpha: 0.24),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            IconButton(
              tooltip: isPlaying ? 'Pausa' : 'Spela',
              visualDensity: VisualDensity.compact,
              onPressed: onToggle,
              icon: Icon(
                isPlaying ? Icons.pause_rounded : Icons.play_arrow_rounded,
                color: iconColor,
              ),
            ),
            if (showStopButton)
              IconButton(
                tooltip: 'Stoppa',
                visualDensity: VisualDensity.compact,
                onPressed: onStop,
                icon: Icon(Icons.stop_rounded, color: iconColor),
              ),
          ],
        ),
      ),
    );
  }
}
