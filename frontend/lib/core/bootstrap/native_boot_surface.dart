import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:video_player/video_player.dart';

import 'boot_palette.dart';
import 'effects_policy.dart';

class NativeBootSurface extends StatefulWidget {
  const NativeBootSurface({
    super.key,
    required this.application,
    required this.destinationPainted,
    required this.failed,
    this.effectsPolicy = EffectsPolicy.full,
  });

  final ValueListenable<Widget?> application;
  final ValueListenable<bool> destinationPainted;
  final ValueListenable<bool> failed;
  final EffectsPolicy effectsPolicy;

  @override
  State<NativeBootSurface> createState() => _NativeBootSurfaceState();
}

enum _Phase { opening, holding, finishing, still, fading, revealed }

class _NativeBootSurfaceState extends State<NativeBootSurface>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  static const _holdAt = Duration(milliseconds: 1100);
  static const _clockDeadline = Duration(seconds: 2);
  static const _fadeDuration = Duration(milliseconds: 150);
  late final AnimationController _breath;
  VideoPlayerController? _video;
  Future<void>? _pauseAtHold;
  Timer? _watchdog;
  Timer? _stallTimer;
  Timer? _destinationDeadline;
  Brightness? _filmBrightness;
  Duration _lastPosition = Duration.zero;
  _Phase _phase = _Phase.opening;
  bool _attempted = false;
  bool _showTexture = false;
  bool _complete = false;
  bool _reducedMotion = false;
  bool _stalled = false;
  bool _hostPainted = false;

  bool get _canPlay =>
      const bool.fromEnvironment('USE_CUSTOM_BOOT_VIDEO') &&
      !kIsWeb &&
      switch (defaultTargetPlatform) {
        TargetPlatform.iOS ||
        TargetPlatform.android ||
        TargetPlatform.macOS => true,
        _ => false,
      };
  bool get _playingPhase =>
      _phase == _Phase.opening || _phase == _Phase.finishing;

  @override
  void initState() {
    super.initState();
    _breath = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1250),
    );
    WidgetsBinding.instance.addObserver(this);
    widget.destinationPainted.addListener(_destinationChanged);
    widget.failed.addListener(_failureChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _hostPainted = true;
      _destinationChanged();
    });
    _stallTimer = Timer(const Duration(seconds: 60), () {
      if (mounted && !widget.destinationPainted.value && !widget.failed.value) {
        setState(() => _stalled = true);
      }
    });
  }

  @override
  void didUpdateWidget(covariant NativeBootSurface oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.destinationPainted != oldWidget.destinationPainted) {
      oldWidget.destinationPainted.removeListener(_destinationChanged);
      widget.destinationPainted.addListener(_destinationChanged);
      _destinationChanged();
    }
    if (widget.failed != oldWidget.failed) {
      oldWidget.failed.removeListener(_failureChanged);
      widget.failed.addListener(_failureChanged);
      _failureChanged();
    }
    if (widget.effectsPolicy == EffectsPolicy.safe) _useStill();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final brightness = MediaQuery.platformBrightnessOf(context);
    _reducedMotion = MediaQuery.disableAnimationsOf(context);
    if (_reducedMotion ||
        !_canPlay ||
        widget.effectsPolicy == EffectsPolicy.safe ||
        widget.failed.value ||
        (_filmBrightness != null && _filmBrightness != brightness)) {
      _useStill();
      return;
    }
    if (_attempted || !_playingPhase) return;
    _attempted = true;
    _filmBrightness = brightness;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _playingPhase) unawaited(_startVideo(brightness));
    });
  }

  void _armWatchdog() {
    _watchdog?.cancel();
    _watchdog = Timer(_clockDeadline, () {
      if (mounted && _playingPhase && !_complete) _useStill();
    });
  }

  Future<void> _startVideo(Brightness brightness) async {
    _armWatchdog();
    final video = VideoPlayerController.asset(
      BootPalette.videoAsset(brightness),
      videoPlayerOptions: VideoPlayerOptions(mixWithOthers: true),
    );
    _video = video;
    video.addListener(_videoChanged);
    try {
      await video.setVolume(0);
      if (!mounted || _video != video) return;
      await video.initialize();
      if (!mounted || _video != video) return;
      await video.play();
    } catch (error) {
      if (mounted && _video == video) _mediaFailed(error);
    }
  }

  void _videoChanged() {
    final video = _video;
    if (video == null || _phase == _Phase.fading || _phase == _Phase.revealed) {
      return;
    }
    final value = video.value;
    if (value.hasError) {
      _useStill();
      return;
    }
    if (value.position > _lastPosition) {
      _lastPosition = value.position;
      _showTexture = true;
      if (_playingPhase) _armWatchdog();
    }
    if (value.isCompleted) {
      _complete = true;
      _watchdog?.cancel();
      if (widget.destinationPainted.value) _fade();
    } else if (_phase == _Phase.opening &&
        !widget.destinationPainted.value &&
        value.position >= _holdAt &&
        value.position < const Duration(milliseconds: 1500)) {
      _phase = _Phase.holding;
      _watchdog?.cancel();
      _breath.repeat(reverse: true);
      _pauseAtHold = _pause(video);
    }
    if (mounted) setState(() {});
  }

  Future<void> _pause(VideoPlayerController video) async {
    try {
      await video.pause();
    } catch (error) {
      if (mounted && _video == video) _mediaFailed(error);
    }
  }

  void _destinationChanged() {
    if (!mounted || !widget.destinationPainted.value || widget.failed.value) {
      return;
    }
    if (_phase == _Phase.revealed || _phase == _Phase.fading) return;
    _stallTimer?.cancel();
    _destinationDeadline ??= Timer(const Duration(seconds: 5), _fade);
    if (_phase == _Phase.still || _complete) {
      _fade();
      return;
    }
    if (_phase == _Phase.holding) {
      _phase = _Phase.finishing;
      _armWatchdog();
      unawaited(_resumeFromHold());
    } else if (_phase == _Phase.opening) {
      _phase = _Phase.finishing;
    }
  }

  Future<void> _resumeFromHold() async {
    final video = _video;
    if (video == null) return;
    try {
      await _pauseAtHold;
      if (!mounted || _video != video || _phase != _Phase.finishing) return;
      await _breath
          .animateBack(
            0,
            duration: const Duration(milliseconds: 120),
            curve: Curves.easeOut,
          )
          .orCancel;
      if (mounted && _video == video && _phase == _Phase.finishing) {
        await video.play();
      }
    } on TickerCanceled {
    } catch (error) {
      if (mounted && _video == video) _mediaFailed(error);
    }
  }

  void _mediaFailed(Object error) {
    if (kDebugMode) {
      debugPrint('[BOOT] decorative_video_unavailable=${error.runtimeType}');
    }
    _useStill();
  }

  void _failureChanged() {
    if (widget.failed.value) {
      _stallTimer?.cancel();
      _useStill();
    }
    if (mounted) setState(() {});
  }

  void _useStill() {
    if (_phase == _Phase.revealed || _phase == _Phase.fading) return;
    _watchdog?.cancel();
    _breath.stop();
    if (_showTexture &&
        widget.destinationPainted.value &&
        !widget.failed.value) {
      _fade();
      return;
    }
    _releaseVideo();
    _phase = _Phase.still;
    if (mounted) setState(() {});
    if (widget.destinationPainted.value && !widget.failed.value) _fade();
  }

  void _fade() {
    if (!_hostPainted ||
        _phase == _Phase.fading ||
        _phase == _Phase.revealed ||
        widget.failed.value) {
      return;
    }
    _watchdog?.cancel();
    _stallTimer?.cancel();
    _destinationDeadline?.cancel();
    _breath.stop();
    if (_reducedMotion) {
      _reveal();
      return;
    }
    setState(() => _phase = _Phase.fading);
  }

  void _reveal() {
    _releaseVideo();
    _breath.stop();
    setState(() => _phase = _Phase.revealed);
  }

  void _releaseVideo() {
    final video = _video;
    _video = null;
    _showTexture = false;
    if (video != null) {
      video.removeListener(_videoChanged);
      unawaited(_disposeVideo(video));
    }
  }

  Future<void> _disposeVideo(VideoPlayerController video) async {
    try {
      await video.dispose();
    } catch (error) {
      if (kDebugMode) {
        debugPrint('[BOOT] decorative_video_disposal=${error.runtimeType}');
      }
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed && mounted) _useStill();
  }

  @override
  void dispose() {
    widget.destinationPainted.removeListener(_destinationChanged);
    widget.failed.removeListener(_failureChanged);
    WidgetsBinding.instance.removeObserver(this);
    _watchdog?.cancel();
    _stallTimer?.cancel();
    _destinationDeadline?.cancel();
    _releaseVideo();
    _breath.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final covered = _phase != _Phase.revealed;
    return Directionality(
      textDirection: TextDirection.ltr,
      child: Stack(
        fit: StackFit.expand,
        children: [
          ExcludeSemantics(
            excluding: covered,
            child: ExcludeFocus(
              excluding: covered,
              child: IgnorePointer(
                ignoring: covered,
                child: ValueListenableBuilder<Widget?>(
                  valueListenable: widget.application,
                  builder: (context, application, _) =>
                      application ?? const SizedBox.expand(),
                ),
              ),
            ),
          ),
          if (covered)
            AnimatedOpacity(
              opacity: _phase == _Phase.fading ? 0 : 1,
              duration: _fadeDuration,
              onEnd: () {
                if (_phase == _Phase.fading) _reveal();
              },
              child: _overlay(context),
            ),
        ],
      ),
    );
  }

  Widget _overlay(BuildContext context) {
    final brightness = MediaQuery.platformBrightnessOf(context);
    final video = _video;
    final status = widget.failed.value
        ? 'Det gick inte att starta Aveli. Stäng appen och öppna den igen.'
        : _stalled
        ? 'Starten tar längre tid än vanligt. Stäng appen och öppna den igen om den inte kommer vidare.'
        : null;
    return ColoredBox(
      color: BootPalette.background(brightness),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final extent = math.min(
            BootPalette.logoSize * 1.9 / .92,
            math.min(constraints.maxWidth, constraints.maxHeight),
          );
          final art = SizedBox.square(
            dimension: extent,
            child: AnimatedBuilder(
              animation: _breath,
              child: Stack(
                fit: StackFit.expand,
                children: [
                  if (video != null &&
                      (video.value.isInitialized || _showTexture))
                    ExcludeSemantics(child: VideoPlayer(video)),
                  AnimatedOpacity(
                    opacity: _showTexture ? 0 : 1,
                    duration: const Duration(milliseconds: 80),
                    child: Image.asset(
                      'assets/brand/aveli-boot-start-${brightness.name}.png',
                      fit: BoxFit.contain,
                      filterQuality: FilterQuality.medium,
                      excludeFromSemantics: true,
                    ),
                  ),
                  DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: RadialGradient(
                        colors: [
                          BootPalette.background(brightness).withAlpha(0),
                          BootPalette.background(brightness),
                        ],
                        stops: const [.72, 1],
                      ),
                    ),
                  ),
                ],
              ),
              builder: (context, child) {
                final scale =
                    1 + .005 * Curves.easeInOut.transform(_breath.value);
                return Transform.scale(
                  scaleX: scale,
                  scaleY: 1 / scale,
                  child: child,
                );
              },
            ),
          );
          if (status == null) {
            return Semantics(
              label: 'Aveli startar',
              child: Center(child: art),
            );
          }
          return Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  art,
                  Semantics(
                    liveRegion: true,
                    child: Text(
                      status,
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        inherit: false,
                        color: brightness == Brightness.dark
                            ? const Color(0xFFF4F6FA)
                            : const Color(0xFF253047),
                        fontSize: 16,
                        height: 1.5,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}
