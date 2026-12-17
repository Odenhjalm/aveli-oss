import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/live_classroom_permission_recovery_controller.dart';

const liveClassroomPermissionRecoveryPanelKey = ValueKey<String>(
  'live-classroom-permission-recovery-panel',
);
const liveClassroomPermissionRecoveryTitleKey = ValueKey<String>(
  'live-classroom-permission-recovery-title',
);
const liveClassroomPermissionRecoveryMessageKey = ValueKey<String>(
  'live-classroom-permission-recovery-message',
);
const liveClassroomPermissionRecoveryRetryKey = ValueKey<String>(
  'live-classroom-permission-recovery-retry',
);

class LiveClassroomPermissionRecoveryPanel extends ConsumerStatefulWidget {
  const LiveClassroomPermissionRecoveryPanel({
    super.key,
    required this.classroomId,
  });

  final String classroomId;

  @override
  ConsumerState<LiveClassroomPermissionRecoveryPanel> createState() =>
      _LiveClassroomPermissionRecoveryPanelState();
}

class _LiveClassroomPermissionRecoveryPanelState
    extends ConsumerState<LiveClassroomPermissionRecoveryPanel> {
  bool _busy = false;

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(
      liveClassroomPermissionRecoveryViewStateProvider(widget.classroomId),
    );
    if (!state.visible) {
      return const SizedBox.shrink(
        key: liveClassroomPermissionRecoveryPanelKey,
      );
    }
    return LiveClassroomPermissionRecoveryPanelView(
      state: state,
      busy: _busy,
      onRetry: state.canRetry ? _retry : null,
    );
  }

  Future<void> _retry() async {
    if (_busy) return;
    final state = ref.read(
      liveClassroomPermissionRecoveryViewStateProvider(widget.classroomId),
    );
    setState(() {
      _busy = true;
    });
    try {
      final controller = ref.read(
        liveClassroomPermissionRecoveryControllerProvider(
          widget.classroomId,
        ).notifier,
      );
      switch (state.subject) {
        case LiveClassroomPermissionRecoverySubject.camera:
          await controller.retryCamera();
        case LiveClassroomPermissionRecoverySubject.microphone:
          await controller.retryMicrophone();
        case LiveClassroomPermissionRecoverySubject.none:
          break;
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }
}

@visibleForTesting
class LiveClassroomPermissionRecoveryPanelView extends StatelessWidget {
  const LiveClassroomPermissionRecoveryPanelView({
    super.key,
    required this.state,
    required this.busy,
    required this.onRetry,
  });

  final LiveClassroomPermissionRecoveryViewState state;
  final bool busy;
  final Future<void> Function()? onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accent = state.recovered
        ? Colors.greenAccent.shade100
        : theme.colorScheme.primary;
    final actionEnabled =
        state.canRetry && !busy && !state.busy && onRetry != null;
    return Semantics(
      container: true,
      explicitChildNodes: true,
      child: Align(
        alignment: Alignment.center,
        child: ConstrainedBox(
          key: liveClassroomPermissionRecoveryPanelKey,
          constraints: const BoxConstraints(maxWidth: 560),
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: Colors.black.withValues(alpha: 0.78),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: Colors.white.withValues(alpha: 0.28)),
            ),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  ExcludeSemantics(
                    child: Icon(_iconFor(state), color: accent, size: 22),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Semantics(
                          role: SemanticsRole.status,
                          label: '${state.title}. ${state.message}',
                          child: ExcludeSemantics(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  state.title,
                                  key: liveClassroomPermissionRecoveryTitleKey,
                                  style: theme.textTheme.titleSmall?.copyWith(
                                    color: Colors.white,
                                    fontWeight: FontWeight.w800,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  state.message,
                                  key:
                                      liveClassroomPermissionRecoveryMessageKey,
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    color: Colors.white.withValues(alpha: 0.9),
                                    height: 1.35,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                        if (state.canRetry && state.actionLabel != null) ...[
                          const SizedBox(height: 10),
                          TextButton.icon(
                            key: liveClassroomPermissionRecoveryRetryKey,
                            autofocus: actionEnabled,
                            style: TextButton.styleFrom(
                              foregroundColor: Colors.white,
                              minimumSize: const Size(48, 48),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 12,
                                vertical: 10,
                              ),
                            ),
                            onPressed: actionEnabled ? () => onRetry!() : null,
                            icon: busy || state.busy
                                ? const SizedBox(
                                    width: 16,
                                    height: 16,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                    ),
                                  )
                                : const Icon(Icons.refresh_rounded, size: 18),
                            label: Text(state.actionLabel!),
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  static IconData _iconFor(LiveClassroomPermissionRecoveryViewState state) {
    if (state.recovered) return Icons.check_circle_outline_rounded;
    return switch (state.subject) {
      LiveClassroomPermissionRecoverySubject.camera =>
        Icons.videocam_off_rounded,
      LiveClassroomPermissionRecoverySubject.microphone =>
        Icons.mic_off_rounded,
      LiveClassroomPermissionRecoverySubject.none => Icons.info_outline_rounded,
    };
  }
}
