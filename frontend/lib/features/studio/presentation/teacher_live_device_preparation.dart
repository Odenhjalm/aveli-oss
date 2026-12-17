import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as lk;

import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_preflight_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

const teacherLiveDevicePreparationWorkspaceKey = ValueKey<String>(
  'teacher-live-device-preparation-workspace',
);
const teacherPresenceWorkspaceKey = ValueKey<String>(
  'teacher-presence-workspace',
);
const teacherPresenceWorkspaceTitleKey = ValueKey<String>(
  'teacher-presence-workspace-title',
);
const teacherPresenceWorkspaceContextKey = ValueKey<String>(
  'teacher-presence-workspace-context',
);
const teacherPresenceModeSelectorKey = ValueKey<String>(
  'teacher-presence-mode-selector',
);
const teacherPresenceProcessedPreviewKey = ValueKey<String>(
  'teacher-presence-processed-preview',
);
const teacherPresenceLearnerVisibleLabelKey = ValueKey<String>(
  'teacher-presence-learner-visible-label',
);
const teacherPresenceExplanationKey = ValueKey<String>(
  'teacher-presence-explanation',
);
const teacherPresenceReservedModesKey = ValueKey<String>(
  'teacher-presence-reserved-modes',
);
const teacherLiveCameraPreviewKey = ValueKey<String>(
  'teacher-live-camera-preview',
);
const teacherLiveStagePreviewKey = ValueKey<String>(
  'teacher-live-stage-preview',
);
const teacherRecordingPreviewEdgeKey = ValueKey<String>(
  'teacher-recording-preview-edge',
);
const teacherLiveCameraSelectKey = ValueKey<String>(
  'teacher-live-camera-select',
);
const teacherLiveMicrophoneSelectKey = ValueKey<String>(
  'teacher-live-microphone-select',
);
const teacherLiveSpeakerSelectKey = ValueKey<String>(
  'teacher-live-speaker-select',
);
const teacherLiveCameraToggleKey = ValueKey<String>(
  'teacher-live-camera-toggle',
);
const teacherLiveMicrophoneToggleKey = ValueKey<String>(
  'teacher-live-microphone-toggle',
);
const teacherLiveDeviceRetryKey = ValueKey<String>('teacher-live-device-retry');

final teacherLiveDevicePreparationControllerProvider =
    Provider.autoDispose<TeacherLiveDevicePreparationController>((ref) {
      return LiveTeacherLiveDevicePreparationController(
        localMediaSession: ref.watch(liveKitLocalMediaSessionProvider.notifier),
        localMediaStateReader: () => ref.read(liveKitLocalMediaSessionProvider),
      );
    });

enum TeacherLiveDeviceKind { camera, microphone, speaker }

@immutable
class TeacherLiveDevice {
  const TeacherLiveDevice({
    required this.id,
    required this.label,
    required this.kind,
  });

  factory TeacherLiveDevice.fromLocalMediaDevice(LocalMediaDevice device) {
    return TeacherLiveDevice(
      id: device.id,
      label: device.label,
      kind: switch (device.kind) {
        LocalMediaDeviceKind.camera => TeacherLiveDeviceKind.camera,
        LocalMediaDeviceKind.microphone => TeacherLiveDeviceKind.microphone,
      },
    );
  }

  final String id;
  final String label;
  final TeacherLiveDeviceKind kind;
}

@immutable
class TeacherLiveDevicePreparationSnapshot {
  const TeacherLiveDevicePreparationSnapshot({
    required this.cameras,
    required this.microphones,
    required this.speakers,
    required this.selectedCameraId,
    required this.selectedMicrophoneId,
    required this.selectedSpeakerId,
    required this.cameraEnabled,
    required this.microphoneMuted,
    required this.previewActive,
  });

  factory TeacherLiveDevicePreparationSnapshot.fromLocalMediaState(
    LiveKitLocalMediaSessionState state, {
    List<TeacherLiveDevice> speakers = const <TeacherLiveDevice>[],
    String? selectedSpeakerId,
  }) {
    return TeacherLiveDevicePreparationSnapshot(
      cameras: state.cameras
          .map(TeacherLiveDevice.fromLocalMediaDevice)
          .toList(growable: false),
      microphones: state.microphones
          .map(TeacherLiveDevice.fromLocalMediaDevice)
          .toList(growable: false),
      speakers: speakers,
      selectedCameraId: state.selectedCameraId,
      selectedMicrophoneId: state.selectedMicrophoneId,
      selectedSpeakerId: selectedSpeakerId,
      cameraEnabled: state.cameraEnabled,
      microphoneMuted: state.microphoneMuted,
      previewActive: state.cameraTrack != null,
    );
  }

  final List<TeacherLiveDevice> cameras;
  final List<TeacherLiveDevice> microphones;
  final List<TeacherLiveDevice> speakers;
  final String? selectedCameraId;
  final String? selectedMicrophoneId;
  final String? selectedSpeakerId;
  final bool cameraEnabled;
  final bool microphoneMuted;
  final bool previewActive;

  TeacherLiveDevice? selectedCamera() =>
      _selectedDevice(cameras, selectedCameraId);

  TeacherLiveDevice? selectedMicrophone() =>
      _selectedDevice(microphones, selectedMicrophoneId);

  TeacherLiveDevice? selectedSpeaker() =>
      _selectedDevice(speakers, selectedSpeakerId);

  static TeacherLiveDevice? _selectedDevice(
    List<TeacherLiveDevice> devices,
    String? id,
  ) {
    if (id == null || id.trim().isEmpty) {
      return devices.isEmpty ? null : devices.first;
    }
    for (final device in devices) {
      if (device.id == id) {
        return device;
      }
    }
    return devices.isEmpty ? null : devices.first;
  }
}

abstract class TeacherLiveDevicePreparationController {
  Future<TeacherLiveDevicePreparationSnapshot> start();

  Future<TeacherLiveDevicePreparationSnapshot> selectCamera(String deviceId);

  Future<TeacherLiveDevicePreparationSnapshot> selectMicrophone(
    String deviceId,
  );

  Future<TeacherLiveDevicePreparationSnapshot> selectSpeaker(String deviceId);

  Future<TeacherLiveDevicePreparationSnapshot> setCameraEnabled(bool enabled);

  Future<TeacherLiveDevicePreparationSnapshot> setMicrophoneMuted(bool muted);

  Future<void> dispose();
}

class TeacherLiveDevicePermissionException implements Exception {
  const TeacherLiveDevicePermissionException();
}

class TeacherLiveDeviceUnavailableException implements Exception {
  const TeacherLiveDeviceUnavailableException();
}

class LiveTeacherLiveDevicePreparationController
    implements TeacherLiveDevicePreparationController {
  LiveTeacherLiveDevicePreparationController({
    required LiveKitLocalMediaSession localMediaSession,
    required LiveKitLocalMediaSessionState Function() localMediaStateReader,
  }) : _localMediaSession = localMediaSession,
       _localMediaStateReader = localMediaStateReader;

  final LiveKitLocalMediaSession _localMediaSession;
  final LiveKitLocalMediaSessionState Function() _localMediaStateReader;
  List<TeacherLiveDevice> _speakers = const <TeacherLiveDevice>[];
  String? _selectedSpeakerId;

  @override
  Future<TeacherLiveDevicePreparationSnapshot> start() async {
    await _localMediaSession.start();
    await _loadSpeakersBestEffort();
    final snapshot = _snapshot();
    _observe(
      'teacher_live_camera_preview_started',
      outcome: snapshot.previewActive ? 'success' : 'partial',
      data: _counts(snapshot),
    );
    if (!snapshot.previewActive) {
      _observe(
        'teacher_live_preview_unavailable',
        outcome: 'partial',
        severity: ObservabilitySeverity.warning,
        data: _counts(snapshot),
      );
    }
    return snapshot;
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectCamera(
    String deviceId,
  ) async {
    await _localMediaSession.selectCamera(deviceId);
    final snapshot = _snapshot();
    _observe('teacher_live_camera_changed', data: _counts(snapshot));
    return snapshot;
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectMicrophone(
    String deviceId,
  ) async {
    await _localMediaSession.selectMicrophone(deviceId);
    final snapshot = _snapshot();
    _observe('teacher_live_microphone_changed', data: _counts(snapshot));
    return snapshot;
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectSpeaker(
    String deviceId,
  ) async {
    _selectedSpeakerId = deviceId;
    final speaker = await _matchingSpeaker(deviceId);
    if (speaker != null) {
      await lk.Hardware.instance.selectAudioOutput(speaker);
    }
    final snapshot = _snapshot();
    _observe('teacher_live_speaker_changed', data: _counts(snapshot));
    return snapshot;
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> setCameraEnabled(
    bool enabled,
  ) async {
    await _localMediaSession.setCameraEnabled(enabled);
    final snapshot = _snapshot();
    _observe('teacher_live_camera_preview_started', data: _counts(snapshot));
    return snapshot;
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> setMicrophoneMuted(
    bool muted,
  ) async {
    await _localMediaSession.setMicrophoneMuted(muted);
    return _snapshot();
  }

  @override
  Future<void> dispose() async {}

  Future<void> _loadSpeakersBestEffort() async {
    try {
      final devices = await lk.Hardware.instance.enumerateDevices();
      _speakers = devices
          .where((device) => device.kind == 'audiooutput')
          .map(_mapSpeaker)
          .toList(growable: false);
      _selectedSpeakerId = _selectedDeviceId(_speakers, _selectedSpeakerId);
    } catch (_) {
      _speakers = const <TeacherLiveDevice>[];
      _selectedSpeakerId = null;
    }
  }

  Future<lk.MediaDevice?> _matchingSpeaker(String deviceId) async {
    try {
      final devices = await lk.Hardware.instance.enumerateDevices();
      for (final device in devices) {
        if (device.kind == 'audiooutput' && device.deviceId == deviceId) {
          return device;
        }
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  TeacherLiveDevice _mapSpeaker(lk.MediaDevice device) {
    final label = device.label.trim();
    return TeacherLiveDevice(
      id: device.deviceId,
      label: label.isNotEmpty ? label : 'Högtalare',
      kind: TeacherLiveDeviceKind.speaker,
    );
  }

  String? _selectedDeviceId(List<TeacherLiveDevice> devices, String? current) {
    if (current != null && devices.any((device) => device.id == current)) {
      return current;
    }
    return devices.isEmpty ? null : devices.first.id;
  }

  TeacherLiveDevicePreparationSnapshot _snapshot() {
    return TeacherLiveDevicePreparationSnapshot.fromLocalMediaState(
      _localMediaStateReader(),
      speakers: _speakers,
      selectedSpeakerId: _selectedSpeakerId,
    );
  }

  Map<String, Object?> _counts(TeacherLiveDevicePreparationSnapshot snapshot) {
    return <String, Object?>{
      'camera_count': snapshot.cameras.length,
      'microphone_count': snapshot.microphones.length,
      'speaker_count': snapshot.speakers.length,
      'camera_enabled': snapshot.cameraEnabled,
      'microphone_muted': snapshot.microphoneMuted,
      'preview_active': snapshot.previewActive,
    };
  }

  void _observe(
    String eventName, {
    Map<String, Object?> data = const <String, Object?>{},
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
  }) {
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_device_preparation',
      owner: 'teacher_live_device_preparation',
      outcome: outcome,
      severity: severity,
      data: data,
    );
  }
}

class TeacherLiveDevicePreparationWorkspace extends ConsumerStatefulWidget {
  const TeacherLiveDevicePreparationWorkspace({
    super.key,
    required this.classroomId,
    required this.backendReadinessLabel,
    required this.backendReadinessHelp,
    this.recordingEdge,
  });

  final String classroomId;
  final String backendReadinessLabel;
  final String backendReadinessHelp;
  final Widget? recordingEdge;

  @override
  ConsumerState<TeacherLiveDevicePreparationWorkspace> createState() =>
      _TeacherLiveDevicePreparationWorkspaceState();
}

class _TeacherLiveDevicePreparationWorkspaceState
    extends ConsumerState<TeacherLiveDevicePreparationWorkspace>
    with
        WidgetsBindingObserver,
        LiveClassroomReloadGuardOwner<TeacherLiveDevicePreparationWorkspace> {
  LiveClassroomPreflightController? _preflight;
  bool _reloadFailed = false;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_loading || _busyAction != null) LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _preflight?.onVisibilityChanged(state == AppLifecycleState.resumed);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Future<void> _reloadApp(LiveClassroomPreflightController controller) async {
    final guard = reloadGuard;
    if (!mounted ||
        !identical(controller, _preflight) ||
        ref
                .read(
                  liveClassroomPreflightControllerProvider(widget.classroomId),
                )
                .version !=
            AppVersionStatus.available) {
      return;
    }
    final ticket = guard?.beginReload();
    if (ticket == null) return;
    final reload = ref.read(appVersionReloadProvider);
    _reloadFailed = false;
    try {
      await controller.cancelForReload();
      if (!mounted ||
          !identical(controller, _preflight) ||
          !identical(
            controller,
            ref.read(
              liveClassroomPreflightControllerProvider(
                widget.classroomId,
              ).notifier,
            ),
          ) ||
          !ticket.isCurrent) {
        controller.resumeAfterReloadAbort();
        return;
      }
      reload();
    } catch (_) {
      controller.resumeAfterReloadAbort();
      if (mounted) setState(() => _reloadFailed = true);
    } finally {
      ticket.finish();
    }
  }

  Widget _versionPanel(
    LiveClassroomPreflightState state,
    LiveClassroomPreflightController controller,
  ) {
    final surface = state.surface.valueOrNull;
    if (surface == null) return const SizedBox.shrink();
    final guard = reloadGuard;
    Widget buildPanel() {
      final blockers = guard?.blockers ?? {LiveClassroomReloadBlocker.unknown};
      final deferred =
          blockers.contains(LiveClassroomReloadBlocker.live) ||
              blockers.contains(LiveClassroomReloadBlocker.recording)
          ? 'version.defer_live'
          : blockers.contains(LiveClassroomReloadBlocker.draft)
          ? 'version.defer_unsaved'
          : blockers.isNotEmpty
          ? 'version.defer_busy'
          : null;
      final updating = guard?.updating ?? false;
      final status = updating
          ? 'version.updating'
          : _reloadFailed
          ? 'version.reload_failed'
          : 'version.${state.version.name}';
      return Padding(
        key: const ValueKey('teacher-live-version-panel'),
        padding: const EdgeInsets.only(top: 16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              surface.text('version.title'),
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Semantics(
              liveRegion: true,
              child: Text(
                surface.text(status),
                key: const ValueKey('teacher-live-version-status'),
              ),
            ),
            Semantics(
              liveRegion: true,
              child: Text(
                surface.text(
                  'observation.${state.observation == LiveClassroomEffectObservationPhase.cameraOff ? 'camera_off' : state.observation.name}',
                ),
                key: const ValueKey('teacher-live-effect-observation'),
              ),
            ),
            if (state.version == AppVersionStatus.available && deferred != null)
              Text(
                surface.text(deferred),
                key: const ValueKey('teacher-live-version-deferred'),
              ),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton(
                  key: const ValueKey('teacher-live-check-version'),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size(48, 48),
                  ),
                  onPressed:
                      updating || state.version == AppVersionStatus.checking
                      ? null
                      : controller.checkVersion,
                  child: Text(surface.action('check_version')),
                ),
                if (state.version == AppVersionStatus.available)
                  FilledButton(
                    key: const ValueKey('teacher-live-update-app'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(48, 48),
                    ),
                    onPressed: guard?.canReload == true
                        ? () => _reloadApp(controller)
                        : null,
                    child: Text(surface.action('update_app')),
                  ),
                if (state.surface.hasError)
                  OutlinedButton(
                    onPressed: updating ? null : controller.retrySurface,
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(48, 48),
                    ),
                    child: Text(surface.action('retry_preflight_surface')),
                  ),
              ],
            ),
          ],
        ),
      );
    }

    return guard == null
        ? buildPanel()
        : ListenableBuilder(listenable: guard, builder: (_, _) => buildPanel());
  }

  TeacherLiveDevicePreparationSnapshot? _snapshot;
  bool _startRequested = false;
  bool _loading = true;
  String? _busyAction;
  String? _errorMessage;

  @override
  Widget build(BuildContext context) {
    final preflightProvider = liveClassroomPreflightControllerProvider(
      widget.classroomId,
    );
    final preflightState = ref.watch(preflightProvider);
    final preflight = ref.watch(preflightProvider.notifier);
    if (!identical(preflight, _preflight)) {
      _preflight = preflight;
      scheduleMicrotask(() {
        if (mounted && identical(_preflight, preflight)) {
          unawaited(preflight.initialize());
        }
      });
    }
    final controller = ref.watch(
      teacherLiveDevicePreparationControllerProvider,
    );
    final mediaState = ref.watch(liveKitLocalMediaSessionProvider);
    final snapshot =
        _snapshot ??
        TeacherLiveDevicePreparationSnapshot.fromLocalMediaState(mediaState);
    if (!_startRequested) {
      _startRequested = true;
      Future.microtask(() => _load(controller));
    }

    final theme = Theme.of(context);
    return FocusTraversalGroup(
      policy: ReadingOrderTraversalPolicy(),
      child: GlassCard(
        key: teacherLiveDevicePreparationWorkspaceKey,
        padding: const EdgeInsets.all(22),
        opacity: 0.14,
        borderColor: Colors.white.withValues(alpha: 0.14),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final wide =
                constraints.maxWidth >= 720 &&
                !_teacherPreparationUsesLargeText(context);
            final preview = _TeacherLiveStagePreviewPanel(
              snapshot: snapshot,
              loading: _loading,
              errorMessage: _errorMessage ?? _mediaErrorMessage(mediaState),
              onRetry: () => _load(controller),
              recordingEdge: widget.recordingEdge,
            );
            final presenceWorkspace = _TeacherPresenceWorkspace(
              classroomId: widget.classroomId,
              child: preview,
            );
            final controls = _DeviceControlsPanel(
              snapshot: snapshot,
              loading: _loading,
              busyAction: _busyAction,
              backendReadinessLabel: widget.backendReadinessLabel,
              backendReadinessHelp: widget.backendReadinessHelp,
              onCameraChanged: (deviceId) =>
                  _run('camera', () => controller.selectCamera(deviceId)),
              onMicrophoneChanged: (deviceId) => _run(
                'microphone',
                () => controller.selectMicrophone(deviceId),
              ),
              onSpeakerChanged: (deviceId) =>
                  _run('speaker', () => controller.selectSpeaker(deviceId)),
              onCameraToggled: (enabled) => _run(
                'camera_toggle',
                () => controller.setCameraEnabled(enabled),
              ),
              onMicrophoneToggled: (muted) => _run(
                'microphone_toggle',
                () => controller.setMicrophoneMuted(muted),
              ),
            );
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      Icons.video_camera_front_outlined,
                      color: theme.colorScheme.primary,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Liveförberedelse',
                        style: theme.textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  'Förbered hur klassrummet ska uppleva dig innan undervisningen börjar.',
                  style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                ),
                _versionPanel(preflightState, preflight),
                const SizedBox(height: 18),
                if (wide)
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(flex: 3, child: presenceWorkspace),
                      const SizedBox(width: 18),
                      Expanded(flex: 2, child: controls),
                    ],
                  )
                else
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      presenceWorkspace,
                      const SizedBox(height: 16),
                      controls,
                    ],
                  ),
              ],
            );
          },
        ),
      ),
    );
  }

  Future<void> _load(TeacherLiveDevicePreparationController controller) =>
      withReloadOperation(() => _loadOwned(controller));

  Future<void> _loadOwned(
    TeacherLiveDevicePreparationController controller,
  ) async {
    if (!mounted) {
      return;
    }
    setState(() {
      _loading = true;
      _errorMessage = null;
      _busyAction = null;
    });
    try {
      final snapshot = await controller.start();
      if (!mounted) {
        return;
      }
      setState(() {
        _snapshot = snapshot;
        _loading = false;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _loading = false;
        _errorMessage = _safeErrorMessage(error);
      });
      _observeStage(
        'teacher_live_stage_preview_unavailable',
        outcome: 'failure',
        severity: ObservabilitySeverity.warning,
        data: <String, Object?>{
          'failure_class': AveliObservability.failureClass(error),
        },
      );
    }
  }

  Future<void> _run(
    String action,
    Future<TeacherLiveDevicePreparationSnapshot> Function() operation,
  ) => withReloadOperation(() => _runOwned(action, operation));

  Future<void> _runOwned(
    String action,
    Future<TeacherLiveDevicePreparationSnapshot> Function() operation,
  ) async {
    if (!mounted) {
      return;
    }
    setState(() {
      _busyAction = action;
      _errorMessage = null;
    });
    try {
      final snapshot = await operation();
      if (!mounted) {
        return;
      }
      setState(() {
        _snapshot = snapshot;
        _busyAction = null;
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _busyAction = null;
        _errorMessage = _safeErrorMessage(error);
      });
      _observeStage(
        'teacher_live_stage_preview_unavailable',
        outcome: 'failure',
        severity: ObservabilitySeverity.warning,
        data: <String, Object?>{
          'failure_class': AveliObservability.failureClass(error),
        },
      );
    }
  }

  String? _mediaErrorMessage(LiveKitLocalMediaSessionState state) {
    return switch (state.phase) {
      LocalMediaSessionPhase.permissionDenied =>
        'Ge Aveli tillåtelse till kamera och mikrofon för att öppna förhandsvisningen.',
      LocalMediaSessionPhase.failed =>
        'Förhandsvisningen kunde inte öppnas. Kontrollera kamera och mikrofon och försök igen.',
      _ => null,
    };
  }

  String _safeErrorMessage(Object error) {
    if (error is TeacherLiveDevicePermissionException) {
      return 'Ge Aveli tillåtelse till kamera och mikrofon för att öppna förhandsvisningen.';
    }
    return 'Förhandsvisningen kunde inte öppnas. Kontrollera kamera och mikrofon och försök igen.';
  }

  void _observeStage(
    String eventName, {
    Map<String, Object?> data = const <String, Object?>{},
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
  }) {
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_teacher_stage',
      owner: 'teacher_live_stage',
      outcome: outcome,
      severity: severity,
      data: data,
    );
  }
}

class _TeacherPresenceWorkspace extends StatelessWidget {
  const _TeacherPresenceWorkspace({
    required this.classroomId,
    required this.child,
  });

  final String classroomId;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: teacherPresenceWorkspaceKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.badge_outlined,
                  size: 20,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Lärarnärvaro',
                    key: teacherPresenceWorkspaceTitleKey,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Text(
              'Visuell identitet inför live.',
              key: teacherPresenceWorkspaceContextKey,
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.4,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
              ),
            ),
            const SizedBox(height: 14),
            _TeacherPresenceModeSection(classroomId: classroomId),
            const SizedBox(height: 14),
            child,
            const SizedBox(height: 10),
            Text(
              'Förhandsvisningen visar hur du kommer att se ut i livelektionen.',
              key: teacherPresenceExplanationKey,
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.4,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherPresenceModeSection extends StatelessWidget {
  const _TeacherPresenceModeSection({required this.classroomId});

  final String classroomId;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      key: teacherPresenceModeSelectorKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Närvaroläge',
          style: theme.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        const SizedBox(height: 8),
        LiveClassroomVideoEffectsControls(
          classroomId: classroomId,
          presentation:
              LiveClassroomVideoEffectsControlsPresentation.presenceSelector,
        ),
        const SizedBox(height: 10),
        const _ReservedPresenceModes(),
      ],
    );
  }
}

class _ReservedPresenceModes extends StatelessWidget {
  const _ReservedPresenceModes();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const modes = ['Närvarobild', 'AI-närvaro', 'Avatar', 'Offlinenärvaro'];
    return Wrap(
      key: teacherPresenceReservedModesKey,
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final mode in modes)
          DecoratedBox(
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.04),
              borderRadius: BorderRadius.circular(999),
              border: Border.all(color: Colors.white.withValues(alpha: 0.10)),
            ),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              child: Text(
                '$mode · inte tillgänglig',
                style: theme.textTheme.labelSmall?.copyWith(
                  color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ),
      ],
    );
  }
}

class _TeacherLiveStagePreviewPanel extends StatelessWidget {
  const _TeacherLiveStagePreviewPanel({
    required this.snapshot,
    required this.loading,
    required this.errorMessage,
    required this.onRetry,
    this.recordingEdge,
  });

  final TeacherLiveDevicePreparationSnapshot snapshot;
  final bool loading;
  final String? errorMessage;
  final VoidCallback onRetry;
  final Widget? recordingEdge;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final content = _previewContent(context);
    final largeText = _teacherPreparationUsesLargeText(context);
    final semanticLabel = loading
        ? 'Förhandsvisningen öppnas.'
        : errorMessage != null
        ? '$errorMessage Åtgärd krävs.'
        : !snapshot.cameraEnabled
        ? 'Förhandsvisning. Kameran är avstängd.'
        : !snapshot.previewActive
        ? 'Förhandsvisning. Ingen kamera är vald.'
        : 'Förhandsvisningen är klar.';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          container: true,
          explicitChildNodes: true,
          role: SemanticsRole.status,
          label: semanticLabel,
          child: AspectRatio(
            aspectRatio: largeText ? 1.25 : 16 / 9,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(18),
              child: DecoratedBox(
                key: teacherLiveCameraPreviewKey,
                decoration: BoxDecoration(
                  color: Colors.black.withValues(alpha: 0.72),
                ),
                child: KeyedSubtree(
                  key: teacherLiveStagePreviewKey,
                  child: ColoredBox(
                    color: const Color(0xFF071014),
                    child: content,
                  ),
                ),
              ),
            ),
          ),
        ),
        if (recordingEdge != null)
          KeyedSubtree(
            key: teacherRecordingPreviewEdgeKey,
            child: recordingEdge!,
          ),
        const SizedBox(height: 10),
        Text(
          'Det eleverna kommer att se när livelektionen börjar.',
          key: teacherPresenceLearnerVisibleLabelKey,
          style: theme.textTheme.bodySmall?.copyWith(
            height: 1.4,
            color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
          ),
        ),
      ],
    );
  }

  Widget _previewContent(BuildContext context) {
    final theme = Theme.of(context);
    if (loading) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 28,
              height: 28,
              child: CircularProgressIndicator(strokeWidth: 3),
            ),
            const SizedBox(height: 12),
            Text(
              'Förhandsvisningen öppnas.',
              style: theme.textTheme.bodyMedium?.copyWith(color: Colors.white),
            ),
          ],
        ),
      );
    }
    if (errorMessage != null) {
      return _PreviewMessage(
        icon: Icons.no_photography_outlined,
        title: errorMessage!,
        action: TextButton(
          key: teacherLiveDeviceRetryKey,
          autofocus: true,
          onPressed: onRetry,
          style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
          child: const Text('Försök igen'),
        ),
      );
    }
    return Stack(
      fit: StackFit.expand,
      children: [
        _ProcessedPreviewSurface(
          key: teacherPresenceProcessedPreviewKey,
          snapshot: snapshot,
          child: const TeacherVideoSurface(),
        ),
        const Align(
          alignment: Alignment.bottomLeft,
          child: Padding(
            padding: EdgeInsets.all(12),
            child: _StageBadge(
              icon: Icons.visibility_outlined,
              label: 'Förhandsvisning',
            ),
          ),
        ),
      ],
    );
  }
}

class _ProcessedPreviewSurface extends StatelessWidget {
  const _ProcessedPreviewSurface({
    super.key,
    required this.snapshot,
    required this.child,
  });

  final TeacherLiveDevicePreparationSnapshot snapshot;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Positioned.fill(child: _cameraContent());
  }

  Widget _cameraContent() {
    if (!snapshot.cameraEnabled) {
      return const _StageCameraPlaceholder(
        icon: Icons.videocam_off_outlined,
        title: 'Kameran är avstängd.',
      );
    }
    if (!snapshot.previewActive) {
      return const _StageCameraPlaceholder(
        icon: Icons.videocam_off_outlined,
        title: 'Ingen kamera är vald.',
      );
    }
    return child;
  }
}

class _StageCameraPlaceholder extends StatelessWidget {
  const _StageCameraPlaceholder({required this.icon, required this.title});

  final IconData icon;
  final String title;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ColoredBox(
      color: Colors.black.withValues(alpha: 0.62),
      child: Center(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, color: Colors.white.withValues(alpha: 0.9), size: 34),
              const SizedBox(height: 10),
              Text(
                title,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: Colors.white,
                  fontWeight: FontWeight.w700,
                  height: 1.35,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StageBadge extends StatelessWidget {
  const _StageBadge({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.68),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 15, color: Colors.white),
            const SizedBox(width: 6),
            Flexible(
              child: Text(
                label,
                maxLines: _teacherPreparationUsesLargeText(context) ? 2 : 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: Colors.white,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _PreviewMessage extends StatelessWidget {
  const _PreviewMessage({required this.icon, required this.title, this.action});

  final IconData icon;
  final String title;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(18),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 42, color: Colors.white.withValues(alpha: 0.82)),
            const SizedBox(height: 12),
            Text(
              title,
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: Colors.white,
                height: 1.45,
                fontWeight: FontWeight.w700,
              ),
            ),
            if (action != null) ...[const SizedBox(height: 10), action!],
          ],
        ),
      ),
    );
  }
}

class _DeviceControlsPanel extends StatelessWidget {
  const _DeviceControlsPanel({
    required this.snapshot,
    required this.loading,
    required this.busyAction,
    required this.backendReadinessLabel,
    required this.backendReadinessHelp,
    required this.onCameraChanged,
    required this.onMicrophoneChanged,
    required this.onSpeakerChanged,
    required this.onCameraToggled,
    required this.onMicrophoneToggled,
  });

  final TeacherLiveDevicePreparationSnapshot snapshot;
  final bool loading;
  final String? busyAction;
  final String backendReadinessLabel;
  final String backendReadinessHelp;
  final ValueChanged<String> onCameraChanged;
  final ValueChanged<String> onMicrophoneChanged;
  final ValueChanged<String> onSpeakerChanged;
  final ValueChanged<bool> onCameraToggled;
  final ValueChanged<bool> onMicrophoneToggled;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Förberedelse',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 12),
            _BackendReadinessBadge(
              label: backendReadinessLabel,
              help: backendReadinessHelp,
            ),
            const SizedBox(height: 16),
            Divider(color: Colors.white.withValues(alpha: 0.12)),
            const SizedBox(height: 14),
            Text(
              'Enheter',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 12),
            _DeviceDropdown(
              key: teacherLiveCameraSelectKey,
              label: 'Kamera',
              value: snapshot.selectedCameraId,
              devices: snapshot.cameras,
              enabled: !loading && busyAction == null,
              onChanged: onCameraChanged,
            ),
            const SizedBox(height: 12),
            _DeviceDropdown(
              key: teacherLiveMicrophoneSelectKey,
              label: 'Mikrofon',
              value: snapshot.selectedMicrophoneId,
              devices: snapshot.microphones,
              enabled: !loading && busyAction == null,
              onChanged: onMicrophoneChanged,
            ),
            const SizedBox(height: 12),
            _DeviceDropdown(
              key: teacherLiveSpeakerSelectKey,
              label: 'Högtalare',
              value: snapshot.selectedSpeakerId,
              devices: snapshot.speakers,
              enabled: !loading && busyAction == null,
              onChanged: onSpeakerChanged,
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                _PreparationToggleButton(
                  key: teacherLiveCameraToggleKey,
                  icon: snapshot.cameraEnabled
                      ? Icons.videocam_outlined
                      : Icons.videocam_off_outlined,
                  label: snapshot.cameraEnabled
                      ? 'Stäng av kamera'
                      : 'Sätt på kamera',
                  toggled: snapshot.cameraEnabled,
                  busy: busyAction == 'camera_toggle',
                  enabled: !loading && busyAction == null,
                  onPressed: () => onCameraToggled(!snapshot.cameraEnabled),
                ),
                _PreparationToggleButton(
                  key: teacherLiveMicrophoneToggleKey,
                  icon: snapshot.microphoneMuted
                      ? Icons.mic_off_outlined
                      : Icons.mic_none_outlined,
                  label: snapshot.microphoneMuted
                      ? 'Slå på mikrofon'
                      : 'Stäng av mikrofon',
                  toggled: !snapshot.microphoneMuted,
                  busy: busyAction == 'microphone_toggle',
                  enabled: !loading && busyAction == null,
                  onPressed: () =>
                      onMicrophoneToggled(!snapshot.microphoneMuted),
                ),
              ],
            ),
            const SizedBox(height: 16),
            _SelectedDeviceSummary(snapshot: snapshot),
          ],
        ),
      ),
    );
  }
}

class _BackendReadinessBadge extends StatelessWidget {
  const _BackendReadinessBadge({required this.label, required this.help});

  final String label;
  final String help;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: theme.colorScheme.primary.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              style: theme.textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 4),
            Text(help, style: theme.textTheme.bodySmall?.copyWith(height: 1.4)),
          ],
        ),
      ),
    );
  }
}

class _DeviceDropdown extends StatelessWidget {
  const _DeviceDropdown({
    super.key,
    required this.label,
    required this.value,
    required this.devices,
    required this.enabled,
    required this.onChanged,
  });

  final String label;
  final String? value;
  final List<TeacherLiveDevice> devices;
  final bool enabled;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    return DropdownButtonFormField<String>(
      initialValue: _safeValue,
      isExpanded: true,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
      ),
      items: devices
          .map(
            (device) => DropdownMenuItem<String>(
              value: device.id,
              child: Text(device.label, overflow: TextOverflow.ellipsis),
            ),
          )
          .toList(growable: false),
      onChanged: enabled && devices.isNotEmpty
          ? (next) {
              if (next != null) {
                onChanged(next);
              }
            }
          : null,
      disabledHint: Text(
        devices.isEmpty ? 'Ingen enhet hittades' : _labelForValue,
        overflow: TextOverflow.ellipsis,
      ),
    );
  }

  String? get _safeValue {
    if (devices.any((device) => device.id == value)) {
      return value;
    }
    return devices.isEmpty ? null : devices.first.id;
  }

  String get _labelForValue {
    final id = _safeValue;
    if (id == null) {
      return 'Ingen enhet hittades';
    }
    return devices.firstWhere((device) => device.id == id).label;
  }
}

class _PreparationToggleButton extends StatelessWidget {
  const _PreparationToggleButton({
    super.key,
    required this.icon,
    required this.label,
    required this.toggled,
    required this.busy,
    required this.enabled,
    required this.onPressed,
  });

  final IconData icon;
  final String label;
  final bool toggled;
  final bool busy;
  final bool enabled;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      toggled: toggled,
      enabled: enabled,
      value: busy
          ? 'Ändras'
          : toggled
          ? 'På'
          : 'Av',
      child: OutlinedButton.icon(
        onPressed: enabled ? onPressed : null,
        style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
        icon: busy
            ? const SizedBox(
                width: 18,
                height: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : Icon(icon),
        label: Text(label),
      ),
    );
  }
}

class _SelectedDeviceSummary extends StatelessWidget {
  const _SelectedDeviceSummary({required this.snapshot});

  final TeacherLiveDevicePreparationSnapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Valt just nu',
          style: theme.textTheme.labelLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        const SizedBox(height: 8),
        _SummaryLine(
          icon: Icons.videocam_outlined,
          label: 'Kamera',
          value: snapshot.selectedCamera()?.label ?? 'Ingen kamera vald',
        ),
        _SummaryLine(
          icon: Icons.mic_none_outlined,
          label: 'Mikrofon',
          value: snapshot.selectedMicrophone()?.label ?? 'Ingen mikrofon vald',
        ),
        _SummaryLine(
          icon: Icons.volume_up_outlined,
          label: 'Högtalare',
          value: snapshot.selectedSpeaker()?.label ?? 'Ingen högtalare vald',
        ),
      ],
    );
  }
}

class _SummaryLine extends StatelessWidget {
  const _SummaryLine({
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Row(
        children: [
          Icon(icon, size: 18, color: theme.colorScheme.primary),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '$label: $value',
              maxLines: _teacherPreparationUsesLargeText(context) ? null : 1,
              overflow: _teacherPreparationUsesLargeText(context)
                  ? TextOverflow.visible
                  : TextOverflow.ellipsis,
              style: theme.textTheme.bodySmall?.copyWith(height: 1.35),
            ),
          ),
        ],
      ),
    );
  }
}

bool _teacherPreparationUsesLargeText(BuildContext context) {
  return MediaQuery.textScalerOf(context).scale(14) >= 22.4;
}
