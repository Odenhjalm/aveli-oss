import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';

const teacherLiveVideoSurfaceKey = ValueKey<String>(
  'teacher-live-video-surface',
);
const learnerTeacherVideoSurfaceKey = ValueKey<String>(
  'learner-teacher-video-surface',
);
const learnerVideoExpandAffordanceKey = ValueKey<String>(
  'learner-video-expand-affordance',
);
const learnerVideoFullScreenLensKey = ValueKey<String>(
  'learner-video-fullscreen-lens',
);
const learnerVideoFullScreenCollapseKey = ValueKey<String>(
  'learner-video-fullscreen-collapse',
);

const _lensBackdropColor = Color(0xFF071014);

class LearnerTeacherVideoLensStage extends StatefulWidget {
  const LearnerTeacherVideoLensStage({
    super.key,
    required this.videoSurface,
    required this.lensActive,
    this.roomOverlays = const <Widget>[],
    this.feedbackBand,
  });

  final Widget videoSurface;

  final bool lensActive;

  final List<Widget> roomOverlays;

  final Widget? feedbackBand;

  @override
  State<LearnerTeacherVideoLensStage> createState() =>
      _LearnerTeacherVideoLensStageState();
}

class _LearnerTeacherVideoLensStageState
    extends State<LearnerTeacherVideoLensStage> {
  final OverlayPortalController _lensController = OverlayPortalController();
  final GlobalKey _videoSubtreeKey = GlobalKey(
    debugLabel: 'learner-live-video-subtree',
  );
  bool _expanded = false;

  void _expand() {
    if (_expanded || !widget.lensActive) return;
    setState(() => _expanded = true);
    _lensController.show();
  }

  void _collapse() {
    if (!_expanded) return;
    setState(() => _expanded = false);
    _lensController.hide();
  }

  @override
  void didUpdateWidget(covariant LearnerTeacherVideoLensStage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_expanded && !widget.lensActive) {
      _expanded = false;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && !_expanded && _lensController.isShowing) {
          _lensController.hide();
        }
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final videoSubtree = KeyedSubtree(
      key: _videoSubtreeKey,
      child: widget.videoSurface,
    );
    return PopScope(
      canPop: !_expanded,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _collapse();
      },
      child: OverlayPortal(
        controller: _lensController,
        overlayChildBuilder: (context) => !_expanded
            ? const SizedBox.shrink()
            : LearnerVideoFullScreenLens(
                onCollapse: _collapse,
                videoSurface: videoSubtree,
                feedbackBand: widget.feedbackBand,
              ),
        child: GestureDetector(
          excludeFromSemantics: true,
          onTap: _expand,
          child: Stack(
            fit: StackFit.expand,
            children: [
              if (_expanded)
                const ColoredBox(color: _lensBackdropColor)
              else
                videoSubtree,
              ...widget.roomOverlays,
              if (widget.lensActive)
                Positioned(
                  top: 12,
                  right: 12,
                  child: LearnerVideoExpandAffordance(onExpand: _expand),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

@visibleForTesting
class LearnerVideoFullScreenLens extends StatelessWidget {
  const LearnerVideoFullScreenLens({
    super.key,
    required this.onCollapse,
    required this.videoSurface,
    this.feedbackBand,
  });

  final VoidCallback onCollapse;
  final Widget videoSurface;
  final Widget? feedbackBand;

  @override
  Widget build(BuildContext context) {
    final band = feedbackBand;
    return BlockSemantics(
      child: Semantics(
        container: true,
        explicitChildNodes: true,
        label: 'Lärarens bild i helskärm',
        child: Focus(
          autofocus: true,
          onKeyEvent: (node, event) {
            if (event is KeyDownEvent &&
                event.logicalKey == LogicalKeyboardKey.escape) {
              onCollapse();
              return KeyEventResult.handled;
            }
            return KeyEventResult.ignored;
          },
          child: ColoredBox(
            key: learnerVideoFullScreenLensKey,
            color: _lensBackdropColor,
            child: Stack(
              fit: StackFit.expand,
              children: [
                Positioned.fill(child: videoSurface),
                if (band != null)
                  Positioned(
                    left: 0,
                    right: 0,
                    bottom: 0,
                    child: SafeArea(top: false, child: band),
                  ),
                Positioned(
                  top: 0,
                  right: 0,
                  child: SafeArea(
                    bottom: false,
                    child: Padding(
                      padding: const EdgeInsets.all(8),
                      child: _LensDismissAffordance(onCollapse: onCollapse),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

@visibleForTesting
class LearnerVideoExpandAffordance extends StatelessWidget {
  const LearnerVideoExpandAffordance({super.key, required this.onExpand});

  final VoidCallback onExpand;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.55),
        shape: BoxShape.circle,
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      child: IconButton(
        key: learnerVideoExpandAffordanceKey,
        onPressed: onExpand,
        tooltip: 'Visa lärarens bild i helskärm',
        constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
        icon: const Icon(Icons.fullscreen_rounded, color: Colors.white),
      ),
    );
  }
}

class _LensDismissAffordance extends StatelessWidget {
  const _LensDismissAffordance({required this.onCollapse});

  final VoidCallback onCollapse;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.55),
        shape: BoxShape.circle,
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      child: IconButton(
        key: learnerVideoFullScreenCollapseKey,
        onPressed: onCollapse,
        tooltip: 'Stäng helskärm',
        constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
        icon: const Icon(Icons.fullscreen_exit_rounded, color: Colors.white),
      ),
    );
  }
}

class TeacherVideoSurface extends ConsumerWidget {
  const TeacherVideoSurface({super.key, this.classroomId});

  final String? classroomId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(liveClassroomTeacherPublishFeatureFlagProvider);
    if (!enabled) {
      return TeacherVideoSurfaceView<Object>(
        key: teacherLiveVideoSurfaceKey,
        processedTrack: null,
        cameraEnabled: true,
        unavailable: false,
        trackBuilder: (context, track) => const SizedBox.shrink(),
      );
    }

    final mediaState = ref.watch(liveKitLocalMediaSessionProvider);
    final diagnosticsSink = ref.watch(
      teacherPresenceQualityDiagnosticsSinkProvider,
    );
    final cameraTrack = mediaState.cameraTrack;
    final recoveryClassroomId = classroomId;
    final onRenderError = recoveryClassroomId == null
        ? null
        : liveClassroomRenderErrorRecoveryListener(
            () => ref.read(
              liveClassroomTeacherFailureRecoveryControllerProvider(
                recoveryClassroomId,
              ).notifier,
            ),
          );
    return TeacherVideoSurfaceView<livekit.LocalVideoTrack>(
      key: teacherLiveVideoSurfaceKey,
      processedTrack: cameraTrack?.processedTrack,
      processedTrackRevision: cameraTrack?.id,
      cameraEnabled: mediaState.cameraEnabled,
      unavailable: _teacherMediaUnavailable(mediaState.phase),
      onRenderError: onRenderError,
      trackBuilder: (context, track) {
        return buildLiveKitVideoTrackRenderer(
          context,
          track,
          mediaRevision: cameraTrack?.id,
          diagnosticsSink: diagnosticsSink,
          onRenderError: onRenderError,
        );
      },
    );
  }
}

class LearnerTeacherVideoSurface extends ConsumerWidget {
  const LearnerTeacherVideoSurface({super.key, required this.classroomId});

  final String classroomId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(liveClassroomLearnerSubscribeFeatureFlagProvider);
    if (!enabled) {
      return LearnerTeacherVideoSurfaceView<Object>(
        key: learnerTeacherVideoSurfaceKey,
        remoteTrack: null,
        remoteVideoMuted: false,
        teacherDisconnected: false,
        waitingForTeacher: true,
        unavailable: false,
        trackBuilder: (context, track) => const SizedBox.shrink(),
      );
    }

    final subscribeState = ref.watch(
      liveClassroomLearnerSubscribeControllerProvider(classroomId),
    );
    final video = subscribeState.remoteVideoTrack;
    final onRenderError = liveClassroomRenderErrorRecoveryListener(
      () => ref.read(
        liveClassroomLearnerFailureRecoveryControllerProvider(
          classroomId,
        ).notifier,
      ),
    );
    return LearnerTeacherVideoSurfaceView<livekit.RemoteVideoTrack>(
      key: learnerTeacherVideoSurfaceKey,
      remoteTrack: video?.track,
      remoteVideoMuted: video?.muted ?? false,
      teacherDisconnected: subscribeState.teacherDisconnected,
      waitingForTeacher: _learnerWaitingForTeacher(subscribeState.phase),
      unavailable: _learnerVideoUnavailable(subscribeState.phase),
      transportInterrupted: _learnerTransportInterrupted(subscribeState.phase),
      teacherVideoOverdue: subscribeState.teacherVideoOverdue,
      onRenderError: onRenderError,
      trackBuilder: (context, track) {
        return buildLiveKitVideoTrackRenderer(
          context,
          track,
          onRenderError: onRenderError,
        );
      },
    );
  }
}

@visibleForTesting
LiveVideoRenderErrorListener liveClassroomRenderErrorRecoveryListener(
  LiveClassroomFailureRecoveryCommands Function() resolveRecovery,
) {
  return (error, stackTrace) {
    try {
      unawaited(
        resolveRecovery().recover(
          LiveClassroomFailureKind.rendererTrackLoss,
          reasonCode: 'live_classroom_render.renderer_failed',
          error: error,
          stackTrace: stackTrace,
        ),
      );
    } catch (_) {
    }
  };
}

@visibleForTesting
class TeacherVideoSurfaceView<Track extends Object> extends StatelessWidget {
  const TeacherVideoSurfaceView({
    super.key,
    required this.processedTrack,
    this.processedTrackRevision,
    required this.cameraEnabled,
    required this.unavailable,
    required this.trackBuilder,
    this.onRenderError,
  });

  final Track? processedTrack;
  final Object? processedTrackRevision;
  final bool cameraEnabled;
  final bool unavailable;
  final LiveVideoTrackBuilder<Track> trackBuilder;
  final LiveVideoRenderErrorListener? onRenderError;

  @override
  Widget build(BuildContext context) {
    final state = teacherVideoSurfaceState(
      processedTrack: processedTrack,
      cameraEnabled: cameraEnabled,
      unavailable: unavailable,
    );
    return Semantics(
      container: true,
      role: SemanticsRole.status,
      label: _teacherVideoSemanticLabel(state),
      child: ExcludeSemantics(
        child: LiveVideoRenderer<Track>(
          track: processedTrack,
          trackRevision: processedTrackRevision,
          state: state,
          trackBuilder: trackBuilder,
          onRenderError: onRenderError,
        ),
      ),
    );
  }
}

@visibleForTesting
class LearnerTeacherVideoSurfaceView<Track extends Object>
    extends StatelessWidget {
  const LearnerTeacherVideoSurfaceView({
    super.key,
    required this.remoteTrack,
    required this.remoteVideoMuted,
    required this.teacherDisconnected,
    required this.waitingForTeacher,
    required this.unavailable,
    required this.trackBuilder,
    this.transportInterrupted = false,
    this.teacherVideoOverdue = false,
    this.onRenderError,
  });

  final Track? remoteTrack;
  final bool remoteVideoMuted;
  final bool teacherDisconnected;
  final bool waitingForTeacher;
  final bool unavailable;
  final bool transportInterrupted;
  final bool teacherVideoOverdue;
  final LiveVideoTrackBuilder<Track> trackBuilder;
  final LiveVideoRenderErrorListener? onRenderError;

  @override
  Widget build(BuildContext context) {
    final state = learnerTeacherVideoSurfaceState(
      remoteTrack: remoteTrack,
      remoteVideoMuted: remoteVideoMuted,
      teacherDisconnected: teacherDisconnected,
      waitingForTeacher: waitingForTeacher,
      unavailable: unavailable,
      transportInterrupted: transportInterrupted,
      teacherVideoOverdue: teacherVideoOverdue,
    );
    final presentation = LearnerTeacherVideoContinuityPresentation.from(state);
    final renderFailurePresentation =
        LearnerTeacherVideoContinuityPresentation.from(
          VideoSurfaceState.unavailable,
        );
    return Semantics(
      container: true,
      role: SemanticsRole.status,
      label: presentation.semanticLabel,
      child: ExcludeSemantics(
        child: LiveVideoRenderer<Track>(
          track: remoteTrack,
          state: state,
          placeholderTitle: presentation.placeholderTitle,
          placeholderMessage: presentation.placeholderMessage,
          renderFailureTitle: renderFailurePresentation.placeholderTitle,
          renderFailureMessage: renderFailurePresentation.placeholderMessage,
          trackBuilder: trackBuilder,
          onRenderError: onRenderError,
        ),
      ),
    );
  }
}

String _teacherVideoSemanticLabel(VideoSurfaceState state) {
  return switch (state) {
    VideoSurfaceState.rendering => 'Din kamera visas i klassrummet.',
    VideoSurfaceState.waiting => 'Din kamera förbereds.',
    VideoSurfaceState.overdue => 'Din kamera förbereds.',
    VideoSurfaceState.reconnecting => 'Din kamera är tillfälligt frånkopplad.',
    VideoSurfaceState.cameraOff => 'Din kamera är avstängd.',
    VideoSurfaceState.disconnected => 'Din kamera är tillfälligt frånkopplad.',
    VideoSurfaceState.unavailable => 'Din kamera är inte tillgänglig.',
  };
}

@visibleForTesting
class LearnerTeacherVideoContinuityPresentation {
  const LearnerTeacherVideoContinuityPresentation({
    required this.semanticLabel,
    required this.placeholderTitle,
    required this.placeholderMessage,
    required this.actionRequired,
  });

  factory LearnerTeacherVideoContinuityPresentation.from(
    VideoSurfaceState state,
  ) {
    return switch (state) {
      VideoSurfaceState.rendering =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Lärarens bild visas. Du kan fortsätta följa lektionen.',
          placeholderTitle: null,
          placeholderMessage: null,
          actionRequired: false,
        ),
      VideoSurfaceState.waiting =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Väntar på lärarens bild. Lektionen pågår. Stanna kvar.',
          placeholderTitle: 'Väntar på lärarens bild',
          placeholderMessage:
              'Lektionen pågår. Stanna kvar – bilden visas när den är tillgänglig.',
          actionRequired: false,
        ),
      VideoSurfaceState.overdue =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Vi kan inte se lärarens bild just nu. Lektionen pågår.',
          placeholderTitle: 'Vi kan inte se lärarens bild just nu',
          placeholderMessage:
              'Den borde ha kommit vid det här laget. Lektionen pågår – '
              'bilden visas om den kommer fram.',
          actionRequired: false,
        ),
      VideoSurfaceState.reconnecting =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Din anslutning tappades. Vi försöker koppla upp dig igen.',
          placeholderTitle: 'Din anslutning tappades',
          placeholderMessage:
              'Vi försöker koppla upp dig igen. Lektionen fortsätter under '
              'tiden.',
          actionRequired: false,
        ),
      VideoSurfaceState.cameraOff =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Lärarens kamera är avstängd. Lektionen pågår fortfarande.',
          placeholderTitle: 'Lärarens kamera är avstängd',
          placeholderMessage:
              'Lektionen pågår fortfarande. Du behöver inte göra något.',
          actionRequired: false,
        ),
      VideoSurfaceState.disconnected =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Läraren är tillfälligt borta. Lektionen är inte slut. Stanna kvar.',
          placeholderTitle: 'Läraren är tillfälligt borta',
          placeholderMessage:
              'Lektionen är inte slut. Stanna kvar – läraren kan komma tillbaka.',
          actionRequired: false,
        ),
      VideoSurfaceState.unavailable =>
        const LearnerTeacherVideoContinuityPresentation(
          semanticLabel:
              'Lärarens bild kan inte visas just nu. Lektionen är fortfarande igång.',
          placeholderTitle: 'Lärarens bild kan inte visas just nu',
          placeholderMessage:
              'Lektionen är fortfarande igång. Du behöver inte göra något.',
          actionRequired: false,
        ),
    };
  }

  final String semanticLabel;
  final String? placeholderTitle;
  final String? placeholderMessage;
  final bool actionRequired;
}

@visibleForTesting
VideoSurfaceState teacherVideoSurfaceState<Track extends Object>({
  required Track? processedTrack,
  required bool cameraEnabled,
  required bool unavailable,
}) {
  if (unavailable) return VideoSurfaceState.unavailable;
  if (!cameraEnabled) return VideoSurfaceState.cameraOff;
  if (processedTrack != null) return VideoSurfaceState.rendering;
  return VideoSurfaceState.waiting;
}

@visibleForTesting
VideoSurfaceState learnerTeacherVideoSurfaceState<Track extends Object>({
  required Track? remoteTrack,
  required bool remoteVideoMuted,
  required bool teacherDisconnected,
  required bool waitingForTeacher,
  required bool unavailable,
  bool transportInterrupted = false,
  bool teacherVideoOverdue = false,
}) {
  if (unavailable) return VideoSurfaceState.unavailable;
  if (teacherDisconnected) return VideoSurfaceState.disconnected;
  if (remoteTrack != null && !remoteVideoMuted) {
    return VideoSurfaceState.rendering;
  }
  if (transportInterrupted) return VideoSurfaceState.reconnecting;
  if (remoteVideoMuted || !waitingForTeacher) {
    return VideoSurfaceState.cameraOff;
  }
  return teacherVideoOverdue
      ? VideoSurfaceState.overdue
      : VideoSurfaceState.waiting;
}

bool _teacherMediaUnavailable(LocalMediaSessionPhase phase) {
  return switch (phase) {
    LocalMediaSessionPhase.permissionDenied ||
    LocalMediaSessionPhase.failed ||
    LocalMediaSessionPhase.disposed => true,
    _ => false,
  };
}

bool _learnerWaitingForTeacher(LiveClassroomLearnerSubscribePhase phase) {
  return switch (phase) {
    LiveClassroomLearnerSubscribePhase.idle ||
    LiveClassroomLearnerSubscribePhase.disabled ||
    LiveClassroomLearnerSubscribePhase.waitingForTransport ||
    LiveClassroomLearnerSubscribePhase.waitingForTeacher ||
    LiveClassroomLearnerSubscribePhase.subscribing ||
    LiveClassroomLearnerSubscribePhase.unsubscribing ||
    LiveClassroomLearnerSubscribePhase.unsubscribed => true,
    _ => false,
  };
}

bool _learnerTransportInterrupted(LiveClassroomLearnerSubscribePhase phase) {
  return phase == LiveClassroomLearnerSubscribePhase.waitingForTransport;
}

bool _learnerVideoUnavailable(LiveClassroomLearnerSubscribePhase phase) {
  return switch (phase) {
    LiveClassroomLearnerSubscribePhase.failed ||
    LiveClassroomLearnerSubscribePhase.disposed => true,
    _ => false,
  };
}
