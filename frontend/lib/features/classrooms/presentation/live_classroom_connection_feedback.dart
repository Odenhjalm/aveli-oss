import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_reconnect_session_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';

const liveClassroomTeacherConnectionFeedbackKey = ValueKey<String>(
  'live-classroom-teacher-connection-feedback',
);
const liveClassroomLearnerConnectionFeedbackKey = ValueKey<String>(
  'live-classroom-learner-connection-feedback',
);

const liveClassroomTeacherConnectionReloadKey = ValueKey<String>(
  'live-classroom-teacher-connection-reload',
);

const liveClassroomTeacherReloadLabel = 'Ladda om sidan';

final liveClassroomTeacherReloadProvider = Provider<VoidCallback?>((ref) {
  if (!kIsWeb) return null;
  return ref.watch(appVersionReloadProvider);
});

final liveClassroomTeacherMediaIsBackProvider = Provider.autoDispose
    .family<bool, String>((ref, classroomId) {
      final published = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId),
      );
      final media = ref.watch(liveKitLocalMediaSessionProvider);
      return published.hasPublishedVideo ==
              (media.cameraEnabled && media.cameras.isNotEmpty) &&
          published.hasPublishedAudio ==
              (media.microphoneEnabled && media.microphones.isNotEmpty);
    });

final liveClassroomLearnerMediaIsBackProvider = Provider.autoDispose
    .family<bool, String>(
      (ref, classroomId) => ref.watch(
        liveClassroomLearnerSubscribeControllerProvider(
          classroomId,
        ).select((state) => state.hasAnyRemoteTrack),
      ),
    );

enum LiveClassroomConnectionFeedbackAudience { teacher, learner }

class LiveClassroomConnectionFeedback extends ConsumerWidget {
  const LiveClassroomConnectionFeedback({
    super.key,
    required this.classroomId,
    required this.audience,
    this.padding = EdgeInsets.zero,
    this.recoveredVisibleDuration = const Duration(seconds: 4),
  });

  final String classroomId;
  final LiveClassroomConnectionFeedbackAudience audience;
  final EdgeInsetsGeometry padding;
  final Duration recoveredVisibleDuration;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = switch (audience) {
      LiveClassroomConnectionFeedbackAudience.teacher => ref.watch(
        liveClassroomTeacherPublishFeatureFlagProvider,
      ),
      LiveClassroomConnectionFeedbackAudience.learner => ref.watch(
        liveClassroomLearnerSubscribeFeatureFlagProvider,
      ),
    };
    if (!enabled) return const SizedBox.shrink();

    final state = switch (audience) {
      LiveClassroomConnectionFeedbackAudience.teacher => ref.watch(
        liveClassroomTeacherReconnectSessionControllerProvider(classroomId),
      ),
      LiveClassroomConnectionFeedbackAudience.learner => ref.watch(
        liveClassroomLearnerReconnectSessionControllerProvider(classroomId),
      ),
    };
    return LiveClassroomConnectionFeedbackSurface(
      state: state,
      audience: audience,
      mediaIsBack:
          state.phase != LiveClassroomReconnectPhase.restored ||
          ref.watch(switch (audience) {
            LiveClassroomConnectionFeedbackAudience.teacher =>
              liveClassroomTeacherMediaIsBackProvider(classroomId),
            LiveClassroomConnectionFeedbackAudience.learner =>
              liveClassroomLearnerMediaIsBackProvider(classroomId),
          }),
      padding: padding,
      recoveredVisibleDuration: recoveredVisibleDuration,
      onReload: audience == LiveClassroomConnectionFeedbackAudience.teacher
          ? ref.watch(liveClassroomTeacherReloadProvider)
          : null,
    );
  }
}

class LiveClassroomConnectionFeedbackSurface extends StatefulWidget {
  const LiveClassroomConnectionFeedbackSurface({
    super.key,
    required this.state,
    required this.audience,
    this.mediaIsBack = true,
    this.padding = EdgeInsets.zero,
    this.recoveredVisibleDuration = const Duration(seconds: 4),
    this.onReload,
  });

  final LiveClassroomReconnectSessionState state;
  final LiveClassroomConnectionFeedbackAudience audience;

  final bool mediaIsBack;
  final EdgeInsetsGeometry padding;
  final Duration recoveredVisibleDuration;

  final VoidCallback? onReload;

  @override
  State<LiveClassroomConnectionFeedbackSurface> createState() =>
      _LiveClassroomConnectionFeedbackSurfaceState();
}

class _LiveClassroomConnectionFeedbackSurfaceState
    extends State<LiveClassroomConnectionFeedbackSurface> {
  Timer? _recoveredTimer;
  bool _showRecovered = false;
  bool _reloadRequested = false;

  void _reload(VoidCallback reload) {
    if (_reloadRequested) return;
    setState(() => _reloadRequested = true);
    reload();
  }

  @override
  void initState() {
    super.initState();
    _syncRecoveredVisibility();
  }

  @override
  void didUpdateWidget(
    covariant LiveClassroomConnectionFeedbackSurface oldWidget,
  ) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.state.phase != widget.state.phase ||
        oldWidget.state.reconnectAttempt != widget.state.reconnectAttempt ||
        oldWidget.recoveredVisibleDuration != widget.recoveredVisibleDuration ||
        _showRecovered && widget.mediaIsBack && !oldWidget.mediaIsBack) {
      _syncRecoveredVisibility();
    }
  }

  void _syncRecoveredVisibility() {
    _recoveredTimer?.cancel();
    _showRecovered = widget.state.phase == LiveClassroomReconnectPhase.restored;
    if (!_showRecovered) return;
    _recoveredTimer = Timer(widget.recoveredVisibleDuration, () {
      if (!mounted) return;
      setState(() => _showRecovered = false);
    });
  }

  @override
  Widget build(BuildContext context) {
    final presentation = LiveClassroomConnectionFeedbackPresentation.from(
      state: widget.state,
      audience: widget.audience,
      showRecovered: _showRecovered,
      mediaIsBack: widget.mediaIsBack,
    );
    if (presentation == null) return const SizedBox.shrink();

    final theme = Theme.of(context);
    final accent = presentation.actionRequired
        ? theme.colorScheme.error
        : presentation.recovered
        ? theme.colorScheme.primary
        : theme.colorScheme.tertiary;
    final feedbackKey = switch (widget.audience) {
      LiveClassroomConnectionFeedbackAudience.teacher =>
        liveClassroomTeacherConnectionFeedbackKey,
      LiveClassroomConnectionFeedbackAudience.learner =>
        liveClassroomLearnerConnectionFeedbackKey,
    };

    final reload = widget.onReload;
    final reloadLabel = presentation.actionLabel;
    final status = Semantics(
      container: true,
      role: SemanticsRole.status,
      label: '${presentation.title}. ${presentation.message}',
      child: ExcludeSemantics(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(presentation.icon, color: accent, size: 19),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    presentation.title,
                    style: theme.textTheme.labelLarge?.copyWith(
                      fontWeight: FontWeight.w900,
                      height: 1.2,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    presentation.message,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurface.withValues(
                        alpha: 0.82,
                      ),
                      height: 1.35,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );

    return Padding(
      padding: widget.padding,
      child: DecoratedBox(
        key: feedbackKey,
        decoration: BoxDecoration(
          color: accent.withValues(alpha: 0.07),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: accent.withValues(alpha: 0.28)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 11),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              status,
              if (reload != null && reloadLabel != null) ...[
                const SizedBox(height: 10),
                Padding(
                  padding: const EdgeInsets.only(left: 29),
                  child: OutlinedButton.icon(
                    key: liveClassroomTeacherConnectionReloadKey,
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(48, 48),
                    ),
                    onPressed: _reloadRequested ? null : () => _reload(reload),
                    icon: const Icon(Icons.refresh, size: 18),
                    label: Text(reloadLabel),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _recoveredTimer?.cancel();
    super.dispose();
  }
}

class LiveClassroomConnectionFeedbackPresentation {
  const LiveClassroomConnectionFeedbackPresentation({
    required this.icon,
    required this.title,
    required this.message,
    required this.actionRequired,
    required this.recovered,
    this.actionLabel,
  });

  factory LiveClassroomConnectionFeedbackPresentation.reconnecting() {
    return const LiveClassroomConnectionFeedbackPresentation(
      icon: Icons.sync_rounded,
      title: 'Kontakten med klassrummet återställs',
      message:
          'Kontrollerar lektionens status – du kommer tillbaka automatiskt om den pågår.',
      actionRequired: false,
      recovered: false,
    );
  }

  factory LiveClassroomConnectionFeedbackPresentation.restoring() {
    return const LiveClassroomConnectionFeedbackPresentation(
      icon: Icons.hourglass_top_rounded,
      title: 'Du är nästan tillbaka',
      message: 'Din plats i lektionen återställs. Vänta en kort stund.',
      actionRequired: false,
      recovered: false,
    );
  }

  factory LiveClassroomConnectionFeedbackPresentation.restored(
    LiveClassroomConnectionFeedbackAudience audience,
  ) {
    return LiveClassroomConnectionFeedbackPresentation(
      icon: Icons.check_circle_outline_rounded,
      title: 'Du är tillbaka',
      message: switch (audience) {
        LiveClassroomConnectionFeedbackAudience.teacher =>
          'Du kan fortsätta undervisa.',
        LiveClassroomConnectionFeedbackAudience.learner =>
          'Du kan fortsätta följa lektionen.',
      },
      actionRequired: false,
      recovered: true,
    );
  }

  factory LiveClassroomConnectionFeedbackPresentation.failed(
    LiveClassroomConnectionFeedbackAudience audience,
  ) {
    return LiveClassroomConnectionFeedbackPresentation(
      icon: Icons.info_outline_rounded,
      title: switch (audience) {
        LiveClassroomConnectionFeedbackAudience.teacher => 'Du behöver gå in igen',
        LiveClassroomConnectionFeedbackAudience.learner =>
          'Kontakten med klassrummet bröts',
      },
      message: switch (audience) {
        LiveClassroomConnectionFeedbackAudience.teacher =>
          'Ladda om sidan så tas du in i klassrummet igen om lektionen pågår.',
        LiveClassroomConnectionFeedbackAudience.learner =>
          'Kontrollerar lektionens status. Du tas in igen om den fortfarande pågår.',
      },
      actionRequired:
          audience == LiveClassroomConnectionFeedbackAudience.teacher,
      recovered: false,
      actionLabel: audience == LiveClassroomConnectionFeedbackAudience.teacher
          ? liveClassroomTeacherReloadLabel
          : null,
    );
  }

  factory LiveClassroomConnectionFeedbackPresentation.displaced(
    LiveClassroomConnectionFeedbackAudience audience,
  ) {
    return LiveClassroomConnectionFeedbackPresentation(
      icon: Icons.devices_other_outlined,
      title: 'Lektionen visas i ett annat fönster',
      message: switch (audience) {
        LiveClassroomConnectionFeedbackAudience.teacher =>
          'Klassrummet är öppet i en annan flik eller på en annan enhet. Den här vyn står tillbaka så länge.',
        LiveClassroomConnectionFeedbackAudience.learner =>
          'Du är i klassrummet i en annan flik eller på en annan enhet. Den här vyn står tillbaka och tas in igen när du är här.',
      },
      actionRequired: false,
      recovered: false,
    );
  }

  static LiveClassroomConnectionFeedbackPresentation? from({
    required LiveClassroomReconnectSessionState state,
    required LiveClassroomConnectionFeedbackAudience audience,
    required bool showRecovered,
    bool mediaIsBack = true,
  }) {
    return switch (state.phase) {
      LiveClassroomReconnectPhase.reconnecting =>
        LiveClassroomConnectionFeedbackPresentation.reconnecting(),
      LiveClassroomReconnectPhase.restoring =>
        LiveClassroomConnectionFeedbackPresentation.restoring(),
      LiveClassroomReconnectPhase.restored when showRecovered =>
        mediaIsBack
            ? LiveClassroomConnectionFeedbackPresentation.restored(audience)
            : LiveClassroomConnectionFeedbackPresentation.restoring(),
      LiveClassroomReconnectPhase.failed =>
        LiveClassroomConnectionFeedbackPresentation.failed(audience),
      LiveClassroomReconnectPhase.displaced =>
        LiveClassroomConnectionFeedbackPresentation.displaced(audience),
      LiveClassroomReconnectPhase.idle ||
      LiveClassroomReconnectPhase.monitoring ||
      LiveClassroomReconnectPhase.restored ||
      LiveClassroomReconnectPhase.disposed => null,
    };
  }

  final IconData icon;
  final String title;
  final String message;
  final bool actionRequired;
  final bool recovered;

  final String? actionLabel;
}
