import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/live_classroom_teacher_controls_controller.dart';

const teacherLiveControlsSurfaceKey = ValueKey<String>(
  'teacher-live-controls-surface',
);
const teacherLiveControlsCameraToggleKey = ValueKey<String>(
  'teacher-live-controls-camera-toggle',
);
const teacherLiveControlsCameraSwitchKey = ValueKey<String>(
  'teacher-live-controls-camera-switch',
);
const teacherLiveControlsMicrophoneToggleKey = ValueKey<String>(
  'teacher-live-controls-microphone-toggle',
);
const teacherLiveControlsMicrophoneSwitchKey = ValueKey<String>(
  'teacher-live-controls-microphone-switch',
);
const teacherLiveControlsDeviceMenuKey = ValueKey<String>(
  'teacher-live-controls-device-menu',
);
const teacherLiveControlsFeedbackKey = ValueKey<String>(
  'teacher-live-controls-feedback',
);

class TeacherLiveControls extends ConsumerStatefulWidget {
  const TeacherLiveControls({super.key, required this.classroomId});

  final String classroomId;

  @override
  ConsumerState<TeacherLiveControls> createState() =>
      _TeacherLiveControlsState();
}

class _TeacherLiveControlsState extends ConsumerState<TeacherLiveControls> {
  String? _busyAction;
  String? _feedbackMessage;

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(
      liveClassroomTeacherControlsStateProvider(widget.classroomId),
    );
    if (!state.runtimeEnabled) {
      return const SizedBox.shrink(key: teacherLiveControlsSurfaceKey);
    }
    return TeacherLiveControlsSurfaceView(
      state: state,
      busyAction: _busyAction,
      feedbackMessage: _feedbackMessage,
      onCameraToggle: state.canControl
          ? () {
              return _run(
                'camera-toggle',
                () => ref
                    .read(
                      liveClassroomTeacherControlsControllerProvider(
                        widget.classroomId,
                      ),
                    )
                    .setCameraEnabled(!state.cameraEnabled),
              );
            }
          : null,
      onCameraSwitch: state.canSwitchCamera
          ? () {
              return _run(
                'camera-switch',
                () => ref
                    .read(
                      liveClassroomTeacherControlsControllerProvider(
                        widget.classroomId,
                      ),
                    )
                    .switchCamera(),
              );
            }
          : null,
      onMicrophoneToggle: state.canControl
          ? () {
              return _run(
                'microphone-toggle',
                () => ref
                    .read(
                      liveClassroomTeacherControlsControllerProvider(
                        widget.classroomId,
                      ),
                    )
                    .setMicrophoneMuted(!state.microphoneMuted),
              );
            }
          : null,
      onMicrophoneSwitch: state.canSwitchMicrophone
          ? () {
              return _run(
                'microphone-switch',
                () => ref
                    .read(
                      liveClassroomTeacherControlsControllerProvider(
                        widget.classroomId,
                      ),
                    )
                    .switchMicrophone(),
              );
            }
          : null,
    );
  }

  Future<void> _run(String action, Future<void> Function() operation) async {
    if (_busyAction != null) return;
    setState(() {
      _busyAction = action;
    });
    String? failureMessage;
    try {
      await operation();
    } catch (_) {
      failureMessage = switch (action) {
        'camera-toggle' =>
          'Kameran kunde inte ändras. Din tidigare inställning är kvar.',
        'camera-switch' =>
          'Kameran kunde inte bytas. Den valda kameran är kvar.',
        'microphone-toggle' =>
          'Mikrofonen kunde inte ändras. Din tidigare inställning är kvar.',
        'microphone-switch' =>
          'Mikrofonen kunde inte bytas. Den valda mikrofonen är kvar.',
        _ => 'Inställningen kunde inte ändras. Försök igen.',
      };
    } finally {
      if (mounted) {
        setState(() {
          _busyAction = null;
          _feedbackMessage = failureMessage;
        });
      }
    }
  }
}

@visibleForTesting
class TeacherLiveControlsSurfaceView extends StatelessWidget {
  const TeacherLiveControlsSurfaceView({
    super.key,
    required this.state,
    required this.busyAction,
    required this.feedbackMessage,
    required this.onCameraToggle,
    required this.onCameraSwitch,
    required this.onMicrophoneToggle,
    required this.onMicrophoneSwitch,
  });

  final LiveClassroomTeacherControlsState state;
  final String? busyAction;
  final String? feedbackMessage;
  final Future<void> Function()? onCameraToggle;
  final Future<void> Function()? onCameraSwitch;
  final Future<void> Function()? onMicrophoneToggle;
  final Future<void> Function()? onMicrophoneSwitch;

  bool get _busy => busyAction != null;

  @override
  Widget build(BuildContext context) {
    final feedback = feedbackMessage ?? _availabilityMessage(state);
    return DecoratedBox(
      key: teacherLiveControlsSurfaceKey,
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.72),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Wrap(
              alignment: WrapAlignment.center,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 6,
              runSpacing: 6,
              children: [
                _PrimaryControlButton(
                  key: teacherLiveControlsCameraToggleKey,
                  tooltip: state.canControl
                      ? state.cameraEnabled
                            ? 'Stäng av kamera'
                            : 'Slå på kamera'
                      : 'Kameran är inte tillgänglig just nu',
                  icon: state.cameraActive
                      ? Icons.videocam_rounded
                      : Icons.videocam_off_rounded,
                  label: _cameraControlLabel(state),
                  active: state.cameraActive,
                  busy: busyAction == 'camera-toggle',
                  onPressed: _busy || onCameraToggle == null
                      ? null
                      : () => onCameraToggle!(),
                ),
                _PrimaryControlButton(
                  key: teacherLiveControlsMicrophoneToggleKey,
                  tooltip: state.canControl
                      ? state.microphoneMuted
                            ? 'Slå på mikrofon'
                            : 'Stäng av mikrofon'
                      : 'Mikrofonen är inte tillgänglig just nu',
                  icon: state.microphoneActive
                      ? Icons.mic_rounded
                      : Icons.mic_off_rounded,
                  label: _microphoneControlLabel(state),
                  active: state.microphoneActive,
                  busy: busyAction == 'microphone-toggle',
                  onPressed: _busy || onMicrophoneToggle == null
                      ? null
                      : () => onMicrophoneToggle!(),
                ),
                if (state.canSwitchCamera || state.canSwitchMicrophone)
                  _DeviceSwitchMenu(
                    key: teacherLiveControlsDeviceMenuKey,
                    state: state,
                    busyAction: busyAction,
                    enabled: !_busy,
                    onCameraSwitch: onCameraSwitch,
                    onMicrophoneSwitch: onMicrophoneSwitch,
                  ),
              ],
            ),
            if (feedback != null) ...[
              const SizedBox(height: 6),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8),
                child: Semantics(
                  role: SemanticsRole.status,
                  label: feedback,
                  child: ExcludeSemantics(
                    child: Text(
                      feedback,
                      key: teacherLiveControlsFeedbackKey,
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        color: Colors.white.withValues(alpha: 0.9),
                        height: 1.3,
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

String _cameraControlLabel(LiveClassroomTeacherControlsState state) {
  if (!state.canControl) return 'Kamera väntar';
  if (!state.cameraEnabled) return 'Kamera av';
  if (!state.hasCameraTrack) return 'Kamera saknas';
  return 'Kamera på';
}

String _microphoneControlLabel(LiveClassroomTeacherControlsState state) {
  if (!state.canControl) return 'Mikrofon väntar';
  if (!state.microphoneEnabled || !state.hasMicrophoneTrack) {
    return 'Mikrofon saknas';
  }
  return state.microphoneMuted ? 'Mikrofon av' : 'Mikrofon på';
}

String? _availabilityMessage(LiveClassroomTeacherControlsState state) {
  if (!state.canControl) {
    return 'Kamera och mikrofon är inte tillgängliga just nu.';
  }
  final missing = <String>[
    if (state.cameraEnabled && !state.hasCameraTrack)
      'Kameran är inte tillgänglig.',
    if (state.microphoneEnabled && !state.hasMicrophoneTrack)
      'Mikrofonen är inte tillgänglig.',
  ];
  return missing.isEmpty ? null : missing.join(' ');
}

class _PrimaryControlButton extends StatelessWidget {
  const _PrimaryControlButton({
    super.key,
    required this.tooltip,
    required this.icon,
    required this.label,
    required this.active,
    required this.busy,
    required this.onPressed,
  });

  final String tooltip;
  final IconData icon;
  final String label;
  final bool active;
  final bool busy;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final color = active ? Colors.white : Colors.white.withValues(alpha: 0.9);
    return Semantics(
      button: true,
      toggled: active,
      enabled: onPressed != null,
      value: busy ? 'Ändras' : label,
      child: Tooltip(
        message: tooltip,
        child: TextButton.icon(
          onPressed: onPressed,
          style:
              TextButton.styleFrom(
                foregroundColor: color,
                disabledForegroundColor: Colors.white.withValues(alpha: 0.62),
                backgroundColor: Colors.white.withValues(
                  alpha: active ? 0.16 : 0.07,
                ),
                minimumSize: const Size(104, 48),
                padding: const EdgeInsets.symmetric(
                  horizontal: 13,
                  vertical: 10,
                ),
                shape: const StadiumBorder(),
              ).copyWith(
                overlayColor: WidgetStateProperty.resolveWith((states) {
                  if (states.contains(WidgetState.focused)) {
                    return Colors.white.withValues(alpha: 0.22);
                  }
                  return null;
                }),
                side: WidgetStateProperty.resolveWith((states) {
                  final focused = states.contains(WidgetState.focused);
                  return BorderSide(
                    color: Colors.white.withValues(
                      alpha: focused ? 0.9 : (active ? 0.3 : 0.2),
                    ),
                    width: focused ? 2 : 1,
                  );
                }),
              ),
          icon: busy
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Icon(icon, size: 20),
          label: Text(
            busy ? 'Ändrar…' : label,
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
        ),
      ),
    );
  }
}

enum _DeviceSwitchAction { camera, microphone }

class _DeviceSwitchMenu extends StatelessWidget {
  const _DeviceSwitchMenu({
    super.key,
    required this.state,
    required this.busyAction,
    required this.enabled,
    required this.onCameraSwitch,
    required this.onMicrophoneSwitch,
  });

  final LiveClassroomTeacherControlsState state;
  final String? busyAction;
  final bool enabled;
  final Future<void> Function()? onCameraSwitch;
  final Future<void> Function()? onMicrophoneSwitch;

  @override
  Widget build(BuildContext context) {
    final busy =
        busyAction == 'camera-switch' || busyAction == 'microphone-switch';
    return PopupMenuButton<_DeviceSwitchAction>(
      enabled: enabled,
      tooltip: 'Byt kamera eller mikrofon',
      onSelected: (action) {
        switch (action) {
          case _DeviceSwitchAction.camera:
            onCameraSwitch?.call();
          case _DeviceSwitchAction.microphone:
            onMicrophoneSwitch?.call();
        }
      },
      itemBuilder: (context) => [
        if (state.canSwitchCamera)
          PopupMenuItem<_DeviceSwitchAction>(
            key: teacherLiveControlsCameraSwitchKey,
            value: _DeviceSwitchAction.camera,
            child: ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.cameraswitch_outlined),
              title: const Text('Byt kamera'),
              subtitle: Text(state.selectedCameraLabel),
            ),
          ),
        if (state.canSwitchMicrophone)
          PopupMenuItem<_DeviceSwitchAction>(
            key: teacherLiveControlsMicrophoneSwitchKey,
            value: _DeviceSwitchAction.microphone,
            child: ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.headset_mic_outlined),
              title: const Text('Byt mikrofon'),
              subtitle: Text(state.selectedMicrophoneLabel),
            ),
          ),
      ],
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 48),
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.06),
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 13),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (busy)
                  const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                else
                  const Icon(Icons.tune_rounded, size: 20),
                const SizedBox(width: 7),
                Text(
                  busy ? 'Byter…' : 'Byt enhet',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
