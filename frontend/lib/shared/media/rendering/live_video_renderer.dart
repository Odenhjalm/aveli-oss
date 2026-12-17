import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/observability/unhandled_error_reporter.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';

const liveVideoRendererViewportKey = ValueKey<String>(
  'live-video-renderer-viewport',
);
const liveVideoTrackRendererKey = ValueKey<String>('live-video-track-renderer');
const liveKitVideoTrackRendererKey = ValueKey<String>(
  'livekit-video-track-renderer',
);
const liveVideoPlaceholderKey = ValueKey<String>('live-video-placeholder');

enum VideoSurfaceState {
  waiting,

  overdue,
  rendering,
  cameraOff,
  disconnected,

  reconnecting,
  unavailable,
}

typedef LiveVideoTrackBuilder<Track extends Object> =
    Widget Function(BuildContext context, Track track);

typedef LiveVideoRenderErrorListener =
    void Function(Object error, StackTrace stackTrace);

class LiveVideoRenderer<Track extends Object> extends StatelessWidget {
  const LiveVideoRenderer({
    super.key,
    required this.track,
    required this.state,
    required this.trackBuilder,
    this.trackRevision,
    this.overlay,
    this.placeholderTitle,
    this.placeholderMessage,
    this.renderFailureTitle,
    this.renderFailureMessage,
    this.onRenderError,
  });

  final Track? track;
  final VideoSurfaceState state;
  final LiveVideoTrackBuilder<Track> trackBuilder;
  final Object? trackRevision;
  final Widget? overlay;
  final String? placeholderTitle;
  final String? placeholderMessage;
  final String? renderFailureTitle;
  final String? renderFailureMessage;
  final LiveVideoRenderErrorListener? onRenderError;

  @override
  Widget build(BuildContext context) {
    final activeTrack = track;
    final rendersTrack =
        activeTrack != null && state == VideoSurfaceState.rendering;
    final effectiveState = rendersTrack ? state : _fallbackState(state);

    return ClipRect(
      key: liveVideoRendererViewportKey,
      child: SizedBox.expand(
        child: Stack(
          fit: StackFit.expand,
          children: [
            if (rendersTrack)
              Positioned.fill(
                child: KeyedSubtree(
                  key: liveVideoTrackRendererKey,
                  child: LiveVideoTrackRenderBoundary(
                    key: ObjectKey(activeTrack),
                    trackRevision: trackRevision,
                    onRenderError: onRenderError,
                    fallbackTitle: renderFailureTitle,
                    fallbackMessage: renderFailureMessage,
                    childBuilder: (context) =>
                        trackBuilder(context, activeTrack),
                  ),
                ),
              )
            else
              Positioned.fill(
                child: VideoSurfacePlaceholder(
                  state: effectiveState,
                  title: placeholderTitle,
                  message: placeholderMessage,
                ),
              ),
            if (overlay != null)
              Positioned.fill(child: IgnorePointer(child: overlay)),
          ],
        ),
      ),
    );
  }

  VideoSurfaceState _fallbackState(VideoSurfaceState state) {
    return state == VideoSurfaceState.rendering
        ? VideoSurfaceState.waiting
        : state;
  }
}

class LiveVideoTrackRenderBoundary extends StatefulWidget {
  const LiveVideoTrackRenderBoundary({
    super.key,
    required this.childBuilder,
    this.trackRevision,
    this.onRenderError,
    this.fallbackTitle,
    this.fallbackMessage,
  });

  final WidgetBuilder childBuilder;
  final Object? trackRevision;
  final LiveVideoRenderErrorListener? onRenderError;
  final String? fallbackTitle;
  final String? fallbackMessage;

  @override
  State<LiveVideoTrackRenderBoundary> createState() =>
      _LiveVideoTrackRenderBoundaryState();
}

class _LiveVideoTrackRenderBoundaryState
    extends State<LiveVideoTrackRenderBoundary> {
  var _failed = false;
  var _reported = false;

  @override
  void didUpdateWidget(covariant LiveVideoTrackRenderBoundary oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.trackRevision != oldWidget.trackRevision) {
      _failed = false;
      _reported = false;
    }
  }

  Widget get _fallback => VideoSurfacePlaceholder(
    state: VideoSurfaceState.unavailable,
    title: widget.fallbackTitle,
    message: widget.fallbackMessage,
  );

  @override
  Widget build(BuildContext context) {
    if (_failed) {
      return _fallback;
    }
    try {
      return widget.childBuilder(context);
    } catch (error, stackTrace) {
      _failed = true;
      _scheduleRenderErrorReport(error, stackTrace);
      return _fallback;
    }
  }

  void _scheduleRenderErrorReport(Object error, StackTrace stackTrace) {
    if (_reported) return;
    _reported = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      reportUnhandledError(
        source: 'live_video.render_boundary',
        error: error,
        stackTrace: stackTrace,
      );
      final listener = widget.onRenderError;
      if (listener == null) return;
      try {
        listener(error, stackTrace);
      } catch (_) {
      }
    });
  }
}

class LiveKitVideoRenderer extends StatelessWidget {
  const LiveKitVideoRenderer({
    super.key,
    required this.track,
    required this.state,
    this.overlay,
    this.placeholderTitle,
    this.placeholderMessage,
  });

  final livekit.VideoTrack? track;
  final VideoSurfaceState state;
  final Widget? overlay;
  final String? placeholderTitle;
  final String? placeholderMessage;

  @override
  Widget build(BuildContext context) {
    return LiveVideoRenderer<livekit.VideoTrack>(
      track: track,
      state: state,
      overlay: overlay,
      placeholderTitle: placeholderTitle,
      placeholderMessage: placeholderMessage,
      trackBuilder: buildLiveKitVideoTrackRenderer,
    );
  }
}

Widget buildLiveKitVideoTrackRenderer(
  BuildContext context,
  livekit.VideoTrack track, {
  Object? mediaRevision,
  TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  LiveVideoRenderErrorListener? onRenderError,
}) {
  if (track is livekit.LocalVideoTrack) {
    return _LiveKitLocalProcessedVideoTrackRenderer(
      track: track,
      mediaRevision: mediaRevision,
      diagnosticsSink: diagnosticsSink,
      onRenderError: onRenderError,
      key: liveKitVideoTrackRendererKey,
      fit: livekit.VideoViewFit.cover,
    );
  }
  return livekit.VideoTrackRenderer(
    track,
    key: liveKitVideoTrackRendererKey,
    fit: livekit.VideoViewFit.cover,
    renderMode: livekit.VideoRenderMode.auto,
  );
}

class _LiveKitLocalProcessedVideoTrackRenderer extends StatefulWidget {
  const _LiveKitLocalProcessedVideoTrackRenderer({
    super.key,
    required this.track,
    this.mediaRevision,
    this.diagnosticsSink,
    this.onRenderError,
    required this.fit,
  });

  final livekit.LocalVideoTrack track;
  final Object? mediaRevision;
  final TeacherPresenceQualityDiagnosticsSink? diagnosticsSink;
  final LiveVideoRenderErrorListener? onRenderError;
  final livekit.VideoViewFit fit;

  @override
  State<_LiveKitLocalProcessedVideoTrackRenderer> createState() =>
      _LiveKitLocalProcessedVideoTrackRendererState();
}

class _LiveKitLocalProcessedVideoTrackRendererState
    extends State<_LiveKitLocalProcessedVideoTrackRenderer> {
  rtc.RTCVideoRenderer? _renderer;
  rtc.MediaStream? _attachedStream;
  livekit.EventsListener<livekit.TrackEvent>? _listener;
  var _rendererReady = false;
  var _renderFailed = false;
  var _renderFailureReported = false;
  var _attachGeneration = 0;
  var _coalescedAttachCount = 0;
  String? _attachedBindingToken;
  String? _pendingAttachBindingToken;

  @override
  void initState() {
    super.initState();
    unawaited(_initializeRenderer());
  }

  @override
  void didUpdateWidget(
    covariant _LiveKitLocalProcessedVideoTrackRenderer oldWidget,
  ) {
    super.didUpdateWidget(oldWidget);
    if (!identical(widget.track, oldWidget.track)) {
      unawaited(_listener?.dispose());
      _listener = null;
      _renderFailed = false;
      _renderFailureReported = false;
      _listenToTrack();
      unawaited(_guardedAttach('track_changed'));
      return;
    }
    if (widget.mediaRevision != oldWidget.mediaRevision) {
      final retryInitialization = _renderFailed && _renderer == null;
      _renderFailed = false;
      _renderFailureReported = false;
      if (retryInitialization) {
        unawaited(_initializeRenderer());
        return;
      }
      unawaited(_guardedAttach('media_revision_changed'));
    }
  }

  @override
  void dispose() {
    _attachGeneration += 1;
    final listener = _listener;
    _listener = null;
    unawaited(listener?.dispose());
    final renderer = _renderer;
    _renderer = null;
    final attachedStream = _attachedStream;
    _attachedStream = null;
    _attachedBindingToken = null;
    _pendingAttachBindingToken = null;
    renderer?.srcObject = null;
    unawaited(attachedStream?.dispose());
    unawaited(renderer?.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_renderFailed) {
      return const VideoSurfacePlaceholder(
        state: VideoSurfaceState.unavailable,
      );
    }
    final renderer = _renderer;
    if (!_rendererReady || renderer == null) {
      return const SizedBox.shrink();
    }
    try {
      return rtc.RTCVideoView(
        renderer,
        mirror: _shouldMirror(),
        filterQuality: FilterQuality.medium,
        objectFit: _objectFit(widget.fit),
      );
    } catch (error, stackTrace) {
      _renderFailed = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _reportRenderFailure(error, stackTrace);
      });
      return const VideoSurfacePlaceholder(
        state: VideoSurfaceState.unavailable,
      );
    }
  }

  Future<void> _initializeRenderer() async {
    final stopwatch = Stopwatch()..start();
    try {
      final renderer = rtc.RTCVideoRenderer();
      await renderer.initialize();
      if (!mounted) {
        await renderer.dispose();
        return;
      }
      _renderer = renderer;
      _listenToTrack();
      await _attachCurrentMediaTrack(reason: 'renderer_initialized');
      if (!mounted) return;
      setState(() {
        _rendererReady = true;
      });
    } catch (error, stackTrace) {
      _failRendering(error, stackTrace);
      return;
    }
    _emit(
      'teacher_presence_preview_renderer_initialized',
      boundary: 'teacher_preview_renderer',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'success',
      data: <String, Object?>{
        'media_revision': widget.mediaRevision?.toString(),
        'track_source': widget.track.source.name,
      },
    );
  }

  void _listenToTrack() {
    _listener = widget.track.createListener()
      ..on<livekit.TrackProcessorUpdateEvent>((_) {
        unawaited(_guardedAttach('track_processor_update'));
      });
  }

  Future<void> _guardedAttach(String reason) async {
    try {
      await _attachCurrentMediaTrack(reason: reason);
      if (mounted && _renderer != null && !_rendererReady) {
        setState(() => _rendererReady = true);
      }
    } catch (error, stackTrace) {
      _failRendering(error, stackTrace);
    }
  }

  void _failRendering(Object error, StackTrace stackTrace) {
    _reportRenderFailure(error, stackTrace);
    if (!_renderFailed && mounted) {
      setState(() {
        _renderFailed = true;
      });
    } else {
      _renderFailed = true;
    }
  }

  void _reportRenderFailure(Object error, StackTrace stackTrace) {
    if (_renderFailureReported) return;
    _renderFailureReported = true;
    reportUnhandledError(
      source: 'live_video.local_track_renderer',
      error: error,
      stackTrace: stackTrace,
    );
    final listener = widget.onRenderError;
    if (listener == null) return;
    try {
      listener(error, stackTrace);
    } catch (_) {
    }
  }

  Future<void> _attachCurrentMediaTrack({required String reason}) async {
    final renderer = _renderer;
    if (!mounted || renderer == null) return;
    final bindingToken = _currentBindingToken();
    if (_attachedBindingToken == bindingToken) {
      _emitAttachCoalesced(reason: reason, coalescedReason: 'already_attached');
      return;
    }
    if (_pendingAttachBindingToken == bindingToken) {
      _emitAttachCoalesced(
        reason: reason,
        coalescedReason: 'attach_in_progress',
      );
      return;
    }
    _pendingAttachBindingToken = bindingToken;
    final stopwatch = Stopwatch()..start();
    final generation = _attachGeneration + 1;
    _attachGeneration = generation;
    rtc.MediaStream? stream;
    try {
      stream = await rtc.createLocalMediaStream(
        'aveli-video-renderer-${widget.track.mediaStreamTrack.id ?? generation}',
      );
      await stream.addTrack(widget.track.mediaStreamTrack);
      if (!mounted ||
          generation != _attachGeneration ||
          renderer != _renderer) {
        if (_pendingAttachBindingToken == bindingToken) {
          _pendingAttachBindingToken = null;
        }
        await stream.dispose();
        return;
      }
    } catch (_) {
      if (_pendingAttachBindingToken == bindingToken) {
        _pendingAttachBindingToken = null;
      }
      await stream?.dispose();
      rethrow;
    }
    final previousStream = _attachedStream;
    _attachedStream = stream;
    _attachedBindingToken = bindingToken;
    if (_pendingAttachBindingToken == bindingToken) {
      _pendingAttachBindingToken = null;
    }
    renderer.srcObject = stream;
    unawaited(previousStream?.dispose());
    _emit(
      'teacher_presence_preview_track_attached',
      boundary: 'preview_rebind',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'success',
      data: <String, Object?>{
        'reason': reason,
        'media_revision': widget.mediaRevision?.toString(),
        'attach_generation': generation,
        'track_source': widget.track.source.name,
        'frame_stats_source': 'media_stream_track_settings',
        ...teacherPresenceTrackSettingsData(
          widget.track.mediaStreamTrack.getSettings(),
          prefix: 'preview',
        ),
      },
    );
  }

  String _currentBindingToken() {
    final mediaTrack = widget.track.mediaStreamTrack;
    return '${identityHashCode(mediaTrack)}:${widget.mediaRevision ?? 'base'}';
  }

  void _emitAttachCoalesced({
    required String reason,
    required String coalescedReason,
  }) {
    _coalescedAttachCount += 1;
    _emit(
      'teacher_presence_preview_attach_coalesced',
      boundary: 'preview_rebind',
      outcome: 'noop',
      data: <String, Object?>{
        'reason': reason,
        'coalesced_reason': coalescedReason,
        'media_revision': widget.mediaRevision?.toString(),
        'coalesced_attach_count': _coalescedAttachCount,
        'track_source': widget.track.source.name,
      },
    );
  }

  bool _shouldMirror() {
    if (widget.track.source == livekit.TrackSource.screenShareVideo) {
      return false;
    }
    final settings = widget.track.mediaStreamTrack.getSettings();
    final facingMode = settings['facingMode'];
    if (facingMode != null) {
      return facingMode == 'user';
    }
    final options = widget.track.currentOptions;
    if (options is livekit.CameraCaptureOptions) {
      return options.cameraPosition == livekit.CameraPosition.front;
    }
    return false;
  }

  rtc.RTCVideoViewObjectFit _objectFit(livekit.VideoViewFit fit) {
    return switch (fit) {
      livekit.VideoViewFit.cover =>
        rtc.RTCVideoViewObjectFit.RTCVideoViewObjectFitCover,
      livekit.VideoViewFit.contain =>
        rtc.RTCVideoViewObjectFit.RTCVideoViewObjectFitContain,
    };
  }

  void _emit(
    String eventName, {
    required String boundary,
    required Map<String, Object?> data,
    int? durationMs,
    String outcome = 'mark',
  }) {
    widget.diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: eventName,
        boundary: boundary,
        durationMs: durationMs,
        outcome: outcome,
        data: data,
      ),
    );
  }
}

class VideoSurfacePlaceholder extends StatelessWidget {
  const VideoSurfacePlaceholder({
    super.key,
    required this.state,
    this.title,
    this.message,
  });

  final VideoSurfaceState state;
  final String? title;
  final String? message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ColoredBox(
      key: liveVideoPlaceholderKey,
      color: const Color(0xFF071014),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final resolvedMessage = message?.trim();
          final hasMessage =
              resolvedMessage != null && resolvedMessage.isNotEmpty;
          final usesLargeText =
              MediaQuery.textScalerOf(context).scale(1) >= 1.4;
          final tightlyConstrained = constraints.maxHeight < 120;
          final compact =
              usesLargeText ||
              (hasMessage && constraints.maxHeight < 240) ||
              constraints.maxHeight < 96 ||
              constraints.maxWidth < 220;
          final iconSize = compact ? 22.0 : 34.0;
          final gap = compact ? 7.0 : 10.0;
          final padding = usesLargeText ? 4.0 : (compact ? 8.0 : 16.0);
          final labelStyle = theme.textTheme.bodyMedium?.copyWith(
            color: Colors.white.withValues(alpha: 0.86),
            fontWeight: FontWeight.w800,
            height: 1.2,
          );
          final copy = Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: compact
                ? CrossAxisAlignment.start
                : CrossAxisAlignment.center,
            children: [
              Text(
                title ?? _labelForState(state),
                textAlign: compact ? TextAlign.start : TextAlign.center,
                maxLines: tightlyConstrained ? 1 : 3,
                overflow: TextOverflow.ellipsis,
                style: labelStyle,
              ),
              if (hasMessage) ...[
                SizedBox(height: compact ? 4 : 6),
                Text(
                  resolvedMessage,
                  textAlign: compact ? TextAlign.start : TextAlign.center,
                  maxLines: tightlyConstrained ? 2 : (compact ? 4 : 3),
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: Colors.white.withValues(alpha: 0.72),
                    height: 1.3,
                  ),
                ),
              ],
            ],
          );

          return Center(
            child: Padding(
              padding: EdgeInsets.all(padding),
              child: compact
                  ? Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          _iconForState(state),
                          color: Colors.white.withValues(alpha: 0.78),
                          size: iconSize,
                        ),
                        SizedBox(width: gap),
                        Flexible(child: copy),
                      ],
                    )
                  : Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          _iconForState(state),
                          color: Colors.white.withValues(alpha: 0.78),
                          size: iconSize,
                        ),
                        SizedBox(height: gap),
                        copy,
                      ],
                    ),
            ),
          );
        },
      ),
    );
  }

  IconData _iconForState(VideoSurfaceState state) {
    return switch (state) {
      VideoSurfaceState.waiting => Icons.videocam_outlined,
      VideoSurfaceState.overdue => Icons.refresh_outlined,
      VideoSurfaceState.rendering => Icons.videocam_outlined,
      VideoSurfaceState.cameraOff => Icons.videocam_off_outlined,
      VideoSurfaceState.disconnected => Icons.signal_wifi_off_outlined,
      VideoSurfaceState.reconnecting => Icons.wifi_tethering_off_outlined,
      VideoSurfaceState.unavailable => Icons.no_photography_outlined,
    };
  }

  String _labelForState(VideoSurfaceState state) {
    return switch (state) {
      VideoSurfaceState.waiting => 'Väntar på video',
      VideoSurfaceState.overdue => 'Videon har inte kommit fram',
      VideoSurfaceState.rendering => 'Väntar på video',
      VideoSurfaceState.cameraOff => 'Kameran är avstängd',
      VideoSurfaceState.disconnected => 'Läraren är frånkopplad',
      VideoSurfaceState.reconnecting => 'Din anslutning tappades',
      VideoSurfaceState.unavailable => 'Video är inte tillgänglig',
    };
  }
}
