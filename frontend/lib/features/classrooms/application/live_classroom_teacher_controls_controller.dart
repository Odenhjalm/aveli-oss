import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';

typedef LiveClassroomTeacherControlsSync = Future<void> Function();
typedef LiveClassroomTeacherControlsLocalMediaStateReader<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
> = LocalMediaSessionState<CameraTrack, MicrophoneTrack> Function();

abstract interface class LiveClassroomTeacherControlCommands {
  Future<void> setCameraEnabled(bool enabled);

  Future<void> setMicrophoneMuted(bool muted);

  Future<void> switchCamera();

  Future<void> switchMicrophone();
}

final liveClassroomTeacherControlsStateProvider = Provider.autoDispose
    .family<LiveClassroomTeacherControlsState, String>((ref, classroomId) {
      final runtimeEnabled = ref.watch(
        liveClassroomTeacherPublishFeatureFlagProvider,
      );
      final localMediaState = ref.watch(liveKitLocalMediaSessionProvider);
      return LiveClassroomTeacherControlsState.fromLocalMedia(
        runtimeEnabled: runtimeEnabled,
        localMediaState: localMediaState,
      );
    });

final liveClassroomTeacherControlsControllerProvider = Provider.autoDispose
    .family<LiveClassroomTeacherControlCommands, String>((ref, classroomId) {
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      return LiveClassroomTeacherControlsController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        localMediaSession: localMediaSession,
        localMediaStateReader: () => ref.read(liveKitLocalMediaSessionProvider),
        syncPublishedMedia: publishController.syncWithCurrentMedia,
      );
    });

final class LiveClassroomTeacherControlsState extends Equatable {
  const LiveClassroomTeacherControlsState({
    required this.runtimeEnabled,
    required this.phase,
    required this.cameras,
    required this.microphones,
    required this.selectedCameraId,
    required this.selectedMicrophoneId,
    required this.cameraEnabled,
    required this.microphoneEnabled,
    required this.microphoneMuted,
    required this.hasCameraTrack,
    required this.hasMicrophoneTrack,
  });

  static LiveClassroomTeacherControlsState
  fromLocalMedia<CameraTrack extends Object, MicrophoneTrack extends Object>({
    required bool runtimeEnabled,
    required LocalMediaSessionState<CameraTrack, MicrophoneTrack>
    localMediaState,
  }) {
    return LiveClassroomTeacherControlsState(
      runtimeEnabled: runtimeEnabled,
      phase: localMediaState.phase,
      cameras: localMediaState.cameras,
      microphones: localMediaState.microphones,
      selectedCameraId: localMediaState.selectedCameraId,
      selectedMicrophoneId: localMediaState.selectedMicrophoneId,
      cameraEnabled: localMediaState.cameraEnabled,
      microphoneEnabled: localMediaState.microphoneEnabled,
      microphoneMuted: localMediaState.microphoneMuted,
      hasCameraTrack: localMediaState.hasCameraTrack,
      hasMicrophoneTrack: localMediaState.hasMicrophoneTrack,
    );
  }

  const LiveClassroomTeacherControlsState.disabled()
    : runtimeEnabled = false,
      phase = LocalMediaSessionPhase.idle,
      cameras = const <LocalMediaDevice>[],
      microphones = const <LocalMediaDevice>[],
      selectedCameraId = null,
      selectedMicrophoneId = null,
      cameraEnabled = true,
      microphoneEnabled = true,
      microphoneMuted = false,
      hasCameraTrack = false,
      hasMicrophoneTrack = false;

  final bool runtimeEnabled;
  final LocalMediaSessionPhase phase;
  final List<LocalMediaDevice> cameras;
  final List<LocalMediaDevice> microphones;
  final String? selectedCameraId;
  final String? selectedMicrophoneId;
  final bool cameraEnabled;
  final bool microphoneEnabled;
  final bool microphoneMuted;
  final bool hasCameraTrack;
  final bool hasMicrophoneTrack;

  bool get canControl {
    return runtimeEnabled && phase != LocalMediaSessionPhase.disposed;
  }

  bool get canSwitchCamera => canControl && cameras.length > 1;

  bool get canSwitchMicrophone => canControl && microphones.length > 1;

  bool get cameraActive => cameraEnabled && hasCameraTrack;

  bool get microphoneActive {
    return microphoneEnabled && hasMicrophoneTrack && !microphoneMuted;
  }

  LocalMediaDevice? get selectedCamera {
    return _selectedDevice(cameras, selectedCameraId);
  }

  LocalMediaDevice? get selectedMicrophone {
    return _selectedDevice(microphones, selectedMicrophoneId);
  }

  String get cameraStatusLabel => cameraActive ? 'Kamera på' : 'Kamera av';

  String get microphoneStatusLabel {
    return microphoneActive ? 'Mikrofon på' : 'Mikrofon av';
  }

  String get selectedCameraLabel => selectedCamera?.label ?? 'Ingen kamera';

  String get selectedMicrophoneLabel {
    return selectedMicrophone?.label ?? 'Ingen mikrofon';
  }

  @override
  List<Object?> get props => [
    runtimeEnabled,
    phase,
    cameras,
    microphones,
    selectedCameraId,
    selectedMicrophoneId,
    cameraEnabled,
    microphoneEnabled,
    microphoneMuted,
    hasCameraTrack,
    hasMicrophoneTrack,
  ];

  static LocalMediaDevice? _selectedDevice(
    List<LocalMediaDevice> devices,
    String? selectedId,
  ) {
    for (final device in devices) {
      if (device.id == selectedId) return device;
    }
    return null;
  }
}

class LiveClassroomTeacherControlsController<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    implements LiveClassroomTeacherControlCommands {
  const LiveClassroomTeacherControlsController({
    required LocalMediaSession<CameraTrack, MicrophoneTrack> localMediaSession,
    required LiveClassroomTeacherControlsLocalMediaStateReader<
      CameraTrack,
      MicrophoneTrack
    >
    localMediaStateReader,
    required LiveClassroomTeacherControlsSync syncPublishedMedia,
  }) : _localMediaSession = localMediaSession,
       _localMediaStateReader = localMediaStateReader,
       _syncPublishedMedia = syncPublishedMedia;

  final LocalMediaSession<CameraTrack, MicrophoneTrack> _localMediaSession;
  final LiveClassroomTeacherControlsLocalMediaStateReader<
    CameraTrack,
    MicrophoneTrack
  >
  _localMediaStateReader;
  final LiveClassroomTeacherControlsSync _syncPublishedMedia;

  @override
  Future<void> setCameraEnabled(bool enabled) {
    return _run(() {
      return _localMediaSession.setCameraEnabled(enabled);
    });
  }

  @override
  Future<void> setMicrophoneMuted(bool muted) {
    return _run(() {
      return _localMediaSession.setMicrophoneMuted(muted);
    });
  }

  @override
  Future<void> switchCamera() {
    return _run(() async {
      final localState = _localMediaStateReader();
      final nextCameraId = _nextDeviceId(
        localState.cameras,
        localState.selectedCameraId,
      );
      if (nextCameraId == null) return;
      await _localMediaSession.selectCamera(nextCameraId);
    });
  }

  @override
  Future<void> switchMicrophone() {
    return _run(() async {
      final localState = _localMediaStateReader();
      final nextMicrophoneId = _nextDeviceId(
        localState.microphones,
        localState.selectedMicrophoneId,
      );
      if (nextMicrophoneId == null) return;
      await _localMediaSession.selectMicrophone(nextMicrophoneId);
    });
  }

  Future<void> _run(Future<void> Function() action) async {
    try {
      await action();
    } finally {
      await _syncPublishedMedia();
    }
  }

  static String? _nextDeviceId(
    List<LocalMediaDevice> devices,
    String? selectedDeviceId,
  ) {
    if (devices.length < 2) return null;
    final currentIndex = devices.indexWhere(
      (device) => device.id == selectedDeviceId,
    );
    if (currentIndex < 0) return devices.first.id;
    return devices[(currentIndex + 1) % devices.length].id;
  }
}
